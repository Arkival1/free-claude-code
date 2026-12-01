"""AI helpers give advice only and refuse private details; APIs need the owner's OK."""

import json

import httpx
import pytest

from free_claude_code.application.orb.advisor import ToolCatalog
from free_claude_code.application.orb.apis import (
    ApiError,
    ApiLibrary,
    parse_public_apis,
    trim,
)
from free_claude_code.application.orb.helpers import (
    AiHelpers,
    HelperError,
    openai_sender,
    privacy_problem,
    public_https,
)

PUBLIC = lambda host: ["140.82.112.21"]  # noqa: E731 - every host looks public in these tests
CATALOG = ToolCatalog(
    [{"name": "memory_offload", "description": "Save a note to long-term memory."}]
)


def test_privacy_filter_stops_private_details():
    assert privacy_problem("Which tool turns a video into notes?") is None
    assert "file path" in str(privacy_problem(r"Read C:\Users\Spawn\notes.md please"))
    assert "email" in str(privacy_problem("email me at someone@example.com"))
    assert "phone" in str(privacy_problem("call +44 7700 900123"))
    assert "key or password" in str(
        privacy_problem("my key is sk-abcdefghijklmnopqrstu")
    )
    assert "key or password" in str(privacy_problem("password: hunter2"))
    assert "too long" in str(privacy_problem("x" * 1600))


def test_public_https_refuses_local_and_private_addresses():
    assert (
        public_https("https://models.github.ai/inference/", PUBLIC)
        == "https://models.github.ai/inference"
    )
    for bad in ("http://example.org", "https://user:pw@example.org"):
        with pytest.raises(ValueError):
            public_https(bad, PUBLIC)
    for ip in ("127.0.0.1", "10.0.0.5", "192.168.1.2", "169.254.169.254"):
        with pytest.raises(ValueError, match="not a public"):
            public_https("https://sneaky.example", lambda host, ip=ip: [ip])


def test_openai_sender_lets_the_advisor_look_up_tools_and_advise():
    seen = []

    def server(request):
        body = json.loads(request.content)
        seen.append(body)
        assert request.headers["authorization"] == "Bearer secret"
        if body["messages"][-1]["role"] == "tool":
            return httpx.Response(
                200, json={"choices": [{"message": {"content": "Use memory_offload."}}]}
            )
        call = {
            "id": "c1",
            "type": "function",
            "function": {"name": "search_tools", "arguments": '{"query": "save note"}'},
        }
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]}
        )

    http = httpx.Client(transport=httpx.MockTransport(server))
    helpers = AiHelpers.__new__(AiHelpers)
    from free_claude_code.application.orb.advisor import Advisor

    advice = Advisor(
        openai_sender("https://models.github.ai/inference", "secret", http),
        model="openai/gpt-4.1-mini",
    ).advise("How do I save a note?", CATALOG)
    assert "Use memory_offload." in advice and helpers is not None
    assert seen[0]["tools"][0]["function"]["name"] == "search_tools"
    assert seen[1]["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "c1",
        "content": "memory_offload: Save a note to long-term memory.",
    }


def test_helpers_fall_back_compare_respect_local_only_and_never_show_keys(tmp_path):
    def gateway():  # FCC's own /v1/messages: the first helper's provider is out of credit
        def send(body):
            if body["model"] == "groq/llama":
                raise RuntimeError("429 out of free credit")
            return {
                "content": [{"type": "text", "text": f"advice from {body['model']}"}]
            }

        return send

    h = AiHelpers(tmp_path, gateway, resolve=PUBLIC)
    with pytest.raises(ValueError, match="needs its key"):
        h.add("Direct", "m", base_url="https://api.example.org")
    h.add("Groq", "groq/llama")
    h.add("Gemini", "gemini/flash")
    h.add("Local", "lmstudio/qwen")
    h.add(
        "GitHub Models",
        "openai/gpt-4.1-mini",
        base_url="https://models.github.ai/inference",
        key="ghp_secret",
    )
    shown = json.dumps(h.public())
    assert "ghp_secret" not in shown and '"has_key": true' in shown
    got = h.ask("Which tool saves a note?", CATALOG, local_only=False)
    assert (
        got["answers"][0]["helper"] == "Gemini"
        and "out of free credit" in got["failed"][0]
    )
    both = h.ask("Which tool saves a note?", CATALOG, local_only=False, compare=True)
    assert [a["helper"] for a in both["answers"]] == ["Gemini", "Local"]
    local = h.ask("Which tool saves a note?", CATALOG, local_only=True)
    assert [a["helper"] for a in local["answers"]] == ["Local"]
    with pytest.raises(HelperError, match="Not sent"):
        h.ask("read C:\\Users\\me\\diary.md", CATALOG, local_only=False)
    log = (tmp_path / "orb_ai_log.jsonl").read_text().splitlines()
    assert len(log) == 3 and "diary" not in "".join(log)
    assert (
        AiHelpers(tmp_path, gateway).public()["helpers"][3]["has_key"] is True
    )  # kept after a restart


def library(tmp_path, handler, **kw):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return ApiLibrary(tmp_path, http=http, resolve=PUBLIC, sleep=lambda s: None, **kw)


def test_api_calls_need_the_owners_ok_unless_always_allowed(tmp_path):
    hits = []

    def handler(request):
        hits.append(str(request.url))
        return httpx.Response(
            200, json={"hits": [{"title": f"story {i}"} for i in range(30)]}
        )

    lib = library(tmp_path, handler)
    first = lib.call("news", {"q": "home batteries"})
    assert first["needs_ok"] and first["sends"] == "q=home batteries" and not hits
    assert lib.pending_list()[0]["api"] == "news"
    waiting = lib.call("news", {"q": "home batteries"}, first["needs_ok"])
    assert waiting["status"] == "waiting"
    lib.decide(first["needs_ok"], "once")
    done = lib.call("news", {"q": "home batteries"}, first["needs_ok"])
    assert hits == [
        "https://hn.algolia.com/api/v1/search?query=home%20batteries&tags=story&hitsPerPage=10"
    ]
    assert len(done["answer"]["hits"]) == 10  # trimmed for a small model
    again = lib.call("news", {"q": "home batteries"}, first["needs_ok"])
    assert again.get("needs_ok")  # "once" means once
    lib.decide(again["needs_ok"], "always")
    assert "answer" in lib.call("news", {"q": "solar"})  # always allowed now
    refused = lib.call("dictionary", {"word": "inverter"})
    lib.decide(refused["needs_ok"], "no")
    assert (
        "Refused"
        in lib.call("dictionary", {"word": "inverter"}, refused["needs_ok"])["next"]
    )


def test_api_inputs_keys_and_hosts_are_checked(tmp_path):
    lib = library(tmp_path, lambda r: httpx.Response(200, json={"ok": 1}))
    with pytest.raises(ApiError, match="plain words"):
        lib.call("news", {"q": "https://evil.example/?x=1&y=<script>"})
    with pytest.raises(ApiError, match="needs a key"):
        lib.configure("guardian", enabled=True) and lib.call("guardian", {"q": "x"})
    lib.configure("guardian", key="k123", always=True)
    out = lib.call("guardian", {"q": "solar"})
    assert out["answer"] == {"ok": 1}
    assert "k123" not in json.dumps(lib.listing())
    with pytest.raises(ApiError, match="braces"):
        lib.add_custom("Mine", "https://api.example.org/search")
    lib.add_custom(
        "Mine", "https://api.example.org/search?q={q}", key="abc", key_param="token"
    )
    assert (
        next(a for a in lib.listing()["apis"] if a["api"] == "mine")["custom"] is True
    )
    with pytest.raises(ApiError):
        lib.configure("nope", enabled=True)


def test_weather_is_two_calls_and_slow_down_is_reported(tmp_path):
    def handler(request):
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "name": "Manchester",
                            "country": "UK",
                            "latitude": 53.5,
                            "longitude": -2.2,
                        }
                    ]
                },
            )
        if request.url.host == "api.open-meteo.com":
            return httpx.Response(200, json={"current": {"temperature_2m": 9.1}})
        return httpx.Response(429)

    lib = library(tmp_path, handler)
    lib.configure("weather", always=True)
    out = lib.call("weather", {"place": "Manchester"})
    assert (
        out["answer"]["place"] == "Manchester, UK"
        and out["answer"]["forecast"]["current"]["temperature_2m"] == 9.1
    )
    lib.configure("dictionary", always=True)
    with pytest.raises(ApiError, match="slow down"):
        lib.call("dictionary", {"word": "volt"})


def test_finding_apis_in_githubs_public_apis_list(tmp_path):
    readme = (
        "### Weather\n| API | Description | Auth | HTTPS | CORS |\n|---|---|---|---|---|\n"
        "| [Open-Meteo](https://open-meteo.com/) | Global weather forecast API | No | Yes | Yes |\n"
        "| [Storm](https://storm.example/docs) | Storm tracking | `apiKey` | Yes | No |\n"
        "### Sports\n| [Football](https://football.example) | Football scores | No | Yes | No |\n"
    )
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(200, text=readme)

    lib = library(tmp_path, handler)
    found = lib.find("weather forecast")["found"]
    assert [f["name"] for f in found] == ["Open-Meteo", "Storm"] and found[1][
        "auth"
    ] == "apiKey"
    lib.find("football")
    assert calls == ["raw.githubusercontent.com"]  # cached for a week
    assert parse_public_apis(readme)[2]["category"] == "Sports"
    assert trim({"a": "x" * 900})["a"] == "x" * 400
