"""The diagnostic tools (scripts/diag): the doctor's checks and the simulator's scripted model."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

DIAG = Path(__file__).resolve().parents[2] / "scripts" / "diag"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, DIAG / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


doctor = _load("orb_doctor")
sim = _load("orb_sim")


def test_the_doctor_checks_fcc_and_the_packaged_jarvis_without_failing(
    capsys: Any,
) -> None:
    code = doctor.main(["--skip-live", "--json"])
    checks = json.loads(capsys.readouterr().out)
    by_name = {(c["area"], c["name"]): c for c in checks}
    assert code == 0, [c for c in checks if c["status"] == "fail"]
    assert by_name[("fcc", "imports")]["status"] == "ok"
    assert by_name[("fcc", "assets")]["status"] == "ok"
    jarvis_found = by_name.get(("jarvis", "find"), {}).get("status") != "skip"
    if jarvis_found:  # a JARVIS_Update_*.zip is in downloads/
        assert by_name[("jarvis", "helper-names")]["status"] == "ok"
        assert (
            by_name[("link", "fcc-asks-jarvis")]["status"] == "ok"
        )  # FCC asks only for real tools


def test_fcc_tool_names_finds_what_the_orb_asks_jarvis_for() -> None:
    asked = doctor.fcc_tool_names()
    for name in (
        "memory_offload",
        "jarvis_status",
        "workflow_status",
        "research_settings",
        "knowledge_search",
        # JARVIS 3.12: the Orb's own tools and the tools a link brings
        "desktop_screen_live",
        "orb_owner_grants",
        "browser_open",
        "browser_scroll",
        # the autopilot's must-haves and the tools whose pictures the chat shows
        "study_add",
        "database_search",
    ):
        assert name in asked, name
    assert all(":" in where for places in asked.values() for where in places)


def _fake_lmstudio(
    models: list[dict[str, Any]], message: dict[str, Any] | None = None
) -> Any:
    def get(url: str, **kw: Any) -> httpx.Response:
        return httpx.Response(
            200, json={"data": models}, request=httpx.Request("GET", url)
        )

    def post(url: str, **kw: Any) -> httpx.Response:
        body = {"choices": [{"message": message or {"content": "hi"}}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    return get, post


@pytest.mark.parametrize(
    ("models", "status"),
    [
        (
            [
                {
                    "id": "qwen3.5-4b",
                    "type": "llm",
                    "state": "loaded",
                    "loaded_context_length": 50000,
                }
            ],
            "ok",
        ),
        (
            [
                {
                    "id": "qwen3.5-4b",
                    "type": "llm",
                    "state": "loaded",
                    "loaded_context_length": 4096,
                }
            ],
            "fail",
        ),
        (
            [
                {
                    "id": "qwen3.5-4b",
                    "type": "llm",
                    "state": "loaded",
                    "loaded_context_length": 16000,
                }
            ],
            "warn",
        ),
        ([{"id": "qwen3.5-4b", "type": "llm", "state": "loaded"}], "warn"),
    ],
)
def test_the_doctor_reads_lm_studios_loaded_memory(
    monkeypatch: Any, models: list[dict[str, Any]], status: str
) -> None:
    get, _post = _fake_lmstudio(models)
    monkeypatch.setattr(doctor.httpx, "get", get)
    doc = doctor.Doctor()
    doctor.lmstudio(doc, "http://127.0.0.1:1234", chat=False)
    context = next(c for c in doc.checks if c.name == "context")
    assert context.status == status


def test_the_doctor_says_when_no_model_is_loaded(monkeypatch: Any) -> None:
    get, _post = _fake_lmstudio(
        [{"id": "qwen3.5-4b", "type": "llm", "state": "not-loaded"}]
    )
    monkeypatch.setattr(doctor.httpx, "get", get)
    doc = doctor.Doctor()
    doctor.lmstudio(doc, "http://127.0.0.1:1234", chat=False)
    assert [(c.name, c.status) for c in doc.checks][-1] == ("loaded", "fail")


@pytest.mark.parametrize(
    ("message", "status"),
    [
        (
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "1",
                        "type": "function",
                        "function": {"name": "jarvis_status", "arguments": "{}"},
                    }
                ],
            },
            "ok",
        ),
        (
            {
                "content": '<tool_call>{"name": "jarvis_status", "arguments": {}}</tool_call>'
            },
            "warn",
        ),
        ({"content": "I am fine thanks."}, "warn"),
    ],
)
def test_the_doctor_tells_how_the_model_calls_tools(
    monkeypatch: Any, message: dict[str, Any], status: str
) -> None:
    _get, post = _fake_lmstudio([], message)
    monkeypatch.setattr(doctor.httpx, "post", post)
    doc = doctor.Doctor()
    doctor.lm_chat(doc, "http://127.0.0.1:1234", "qwen3.5-4b")
    assert doc.checks[-1].status == status


@pytest.fixture(autouse=True)
def _no_real_magnitude_command(monkeypatch: Any) -> None:
    """The drafter check asks Magnitude's command; no test runs the real one."""
    monkeypatch.setattr(doctor, "magnitude_details", lambda model_id: None)


def _fake_magnitude(
    models: list[dict[str, Any]],
    message: dict[str, Any] | None = None,
    then: dict[str, Any] | None = None,
) -> Any:
    sent: list[dict[str, Any]] = []

    def get(url: str, **kw: Any) -> httpx.Response:
        request = httpx.Request("GET", url)
        if url.endswith("/health"):
            return httpx.Response(
                200, json={"state": {"_tag": "Ready"}}, request=request
            )
        return httpx.Response(200, json={"data": models}, request=request)

    def post(url: str, **kw: Any) -> httpx.Response:
        sent.append({"url": url, **kw.get("json", {})})
        body = {"choices": [{"message": message or {"content": "hi"}}]}
        if then is not None and len(sent) > 1:
            body = then  # the second request (the reuse check)
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    return get, post, sent


def _mag_model(context: int = 65536, params: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": "local:qwen4-35b-a3b-ud-iq4_xs:0129a39bb3b6",
        "name": "Qwen4 35B A3B",
        "context_length": context,
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": params
        if params is not None
        else ["tools", "tool_choice", "reasoning_effort"],
    }


def test_the_doctor_checks_magnitude_and_the_orbs_pick(monkeypatch: Any) -> None:
    from free_claude_code.application.orb.servers import BrainChoice, save_choice

    save_choice(
        BrainChoice(
            "Magnitude",
            "local:qwen4-35b-a3b-ud-iq4_xs:0129a39bb3b6",
            base_url="http://127.0.0.1:10100/inference/v1",
        )
    )
    tool_call = {
        "content": "",
        "tool_calls": [
            {
                "id": "1",
                "type": "function",
                "function": {"name": "jarvis_status", "arguments": "{}"},
            }
        ],
    }
    get, post, sent = _fake_magnitude([_mag_model()], tool_call)
    monkeypatch.setattr(doctor.httpx, "get", get)
    monkeypatch.setattr(doctor.httpx, "post", post)
    doc = doctor.Doctor()
    doctor.magnitude(doc, "http://127.0.0.1:10100", chat=True)
    by_name = {c.name: c for c in doc.checks}
    assert [
        by_name[n].status
        for n in ("reachable", "orb-pick", "context", "abilities", "chat")
    ] == ["ok"] * 5
    assert "pictures yes" in by_name["abilities"].detail
    assert sent[0]["url"] == "http://127.0.0.1:10100/inference/v1/chat/completions"
    assert sent[0]["reasoning_effort"] == "none"  # the check answers without thinking


def test_the_doctor_says_when_the_orbs_magnitude_model_is_gone(
    monkeypatch: Any,
) -> None:
    from free_claude_code.application.orb.servers import BrainChoice, save_choice

    save_choice(BrainChoice("Magnitude", "local:deleted-model:abcdef123456"))
    get, _post, _sent = _fake_magnitude([_mag_model(context=16384, params=[])])
    monkeypatch.setattr(doctor.httpx, "get", get)
    doc = doctor.Doctor()
    doctor.magnitude(doc, "http://127.0.0.1:10100/inference/v1", chat=False)
    by_name = {c.name: c for c in doc.checks}
    assert by_name["orb-pick"].status == "fail"
    assert by_name["context"].status == "warn" and "64k" in by_name["context"].fix
    assert by_name["abilities"].status == "fail"  # no tools: JARVIS can't work with it


def test_the_doctor_says_open_magnitude_when_it_is_closed(monkeypatch: Any) -> None:
    def refused(url: str, **kw: Any) -> httpx.Response:
        raise httpx.ConnectError("refused", request=httpx.Request("GET", url))

    monkeypatch.setattr(doctor.httpx, "get", refused)
    doc = doctor.Doctor()
    doctor.magnitude(doc, "http://127.0.0.1:10100", chat=True)
    assert [(c.name, c.status) for c in doc.checks] == [("reachable", "fail")]
    assert "Open Magnitude" in doc.checks[0].fix


def _ask(model: Any, body: dict[str, Any]) -> dict[str, Any]:
    request = httpx.Request(
        "POST", "http://lmstudio.sim/v1/chat/completions", json=body
    )
    return model.handler(request).json()["choices"][0]["message"]


def test_the_scripted_model_plays_its_script_and_knows_a_summary_from_an_answer() -> (
    None
):
    model = sim.ScriptedModel(
        [
            {"tool": "jarvis_status", "args": {}},
            {"repeat": 2, "tool": "knowledge_search", "args": {"query": "x"}},
            {"text": "final"},
        ],
        context=20000,
    )
    tools = [{"type": "function", "function": {"name": "jarvis_status"}}]
    first = _ask(
        model, {"messages": [{"role": "user", "content": "hi"}], "tools": tools}
    )
    assert first["tool_calls"][0]["function"]["name"] == "jarvis_status"
    summary = _ask(
        model,
        {
            "messages": [
                {
                    "role": "system",
                    "content": "You write long-term memory notes for JARVIS.",
                }
            ]
        },
    )
    assert summary["content"].startswith("Summary") and model.summaries == 1
    answer_now = _ask(
        model, {"messages": [{"role": "user", "content": "answer now"}]}
    )  # no tools offered
    assert answer_now["content"] == "final"  # the remaining tool calls were skipped
    assert _ask(model, {"messages": [], "tools": tools})["content"] == "Done."


def test_the_scripted_model_writes_tool_calls_as_text_like_qwen_does() -> None:
    model = sim.ScriptedModel(
        [{"text_call": "knowledge_search", "args": {"query": "coyote"}, "in": "think"}],
        50000,
    )
    message = _ask(model, {"messages": [], "tools": [{"type": "function"}]})
    assert "<tool_call>" in message["reasoning_content"] and not message["content"]


def test_every_built_in_scenario_is_valid() -> None:
    allowed = {
        "name",
        "context",
        "pad",
        "summary_chars",
        "seed",
        "owner",
        "model",
        "expect",
    }
    expectations = {
        "tools_used",
        "reply_contains",
        "result_contains",
        "results_in_order",
        "refused_min",
        "notes_saved_min",
        "no_errors",
    }
    scenarios = sim.load([], everything=True)
    assert len(scenarios) >= 5
    for s in scenarios:
        assert set(s) <= allowed, s.get("name")
        assert s["owner"] and set(s.get("expect", {})) <= expectations, s.get("name")


def test_a_scenario_can_check_that_jarvis_asked_before_he_deleted() -> None:
    asked, deleted = "Shall I delete it?", '{"deleted": "it"}'
    expect = {"results_in_order": ["shall i delete", "deleted"]}

    def passes(results: list[str]) -> bool:
        return sim.check(expect, [], results, 0, [], "", 0, lambda _line: None)

    assert passes([asked, "something else", deleted])
    assert not passes([deleted, asked])  # deleted first, asked after
    assert not passes([asked])


def test_the_report_shows_every_area_it_checked() -> None:
    doc = doctor.Doctor()
    doc.add("magnitude", "reachable", "ok", "answering")
    doc.add("newthing", "x", "warn", "something new", "do this")
    text = doctor.report(doc)
    assert "== MAGNITUDE ==" in text and "== NEWTHING ==" in text
    assert "fix: do this" in text


MAG_ID = "local:qwen4-35b-a3b-ud-iq4_xs:0129a39bb3b6"
CALL = {
    "content": "",
    "tool_calls": [
        {
            "id": "1",
            "type": "function",
            "function": {"name": "jarvis_status", "arguments": "{}"},
        }
    ],
}


@pytest.mark.parametrize(
    "timings,status,words",
    [
        ({"cache_n": 140, "prompt_n": 30}, "ok", "reused 140 of 170 tokens (82%)"),
        ({"cache_n": 0, "prompt_n": 170}, "warn", "read everything again"),
        (None, "skip", "no timings"),
    ],
)
def test_doctor_reports_reuse_from_timings(
    monkeypatch: Any, timings: dict[str, int] | None, status: str, words: str
) -> None:
    """FCC 6.15: a second message must reuse what Magnitude already read (the owner's slow replies)."""
    from free_claude_code.application.orb.servers import BrainChoice, save_choice

    save_choice(
        BrainChoice("Magnitude", MAG_ID, base_url="http://127.0.0.1:10100/inference/v1")
    )
    then: dict[str, Any] = {"choices": [{"message": {"content": "You're welcome."}}]}
    if timings is not None:
        then["timings"] = timings
    get, post, sent = _fake_magnitude([_mag_model()], CALL, then=then)
    monkeypatch.setattr(doctor.httpx, "get", get)
    monkeypatch.setattr(doctor.httpx, "post", post)
    doc = doctor.Doctor()
    doctor.magnitude(doc, "http://127.0.0.1:10100", chat=True)
    reuse = {c.name: c for c in doc.checks}["reuse"]
    assert (reuse.area, reuse.status) == ("magnitude", status)
    assert words in reuse.detail
    first, second = sent[0]["messages"], sent[1]["messages"]
    assert (
        second[: len(first)] == first
    )  # what the Orb sends within a turn: the same start
    assert second[len(first)]["tool_calls"] == CALL["tool_calls"]
    assert second[len(first) + 1]["role"] == "tool"
    assert second[-1] == {"role": "user", "content": "Thanks."}


@pytest.mark.parametrize(
    "details,status,words,fix",
    [
        (
            {
                "model": {"drafterChoice": {"_tag": "None"}},
                "drafterCandidates": [{"id": "d"}],
            },
            "warn",
            "the drafter is off",
            f'magnitude models drafter "{MAG_ID}" auto',
        ),
        (
            {
                "model": {"drafterChoice": {"_tag": "Auto"}},
                "drafterCandidates": [{"id": "d"}],
            },
            "ok",
            "drafter on (Auto)",
            "",
        ),
        (
            {"model": {"drafterChoice": {"_tag": "Auto"}}, "drafterCandidates": []},
            "ok",
            "no drafter is offered for this model",
            "",
        ),
        (
            {
                "model": {"drafterChoice": {"_tag": "Auto"}, "drafterWithheld": True},
                "drafterCandidates": [{"id": "d"}],
            },
            "warn",
            "holds the drafter back",
            "LM Studio",
        ),
        (
            None,
            "skip",
            "could not ask Magnitude",
            f'magnitude models drafter "{MAG_ID}" auto',
        ),
    ],
)
def test_doctor_reports_the_drafter_and_how_to_turn_it_on(
    monkeypatch: Any, details: dict[str, Any] | None, status: str, words: str, fix: str
) -> None:
    """Magnitude's drafter (a small helper model guesses words the big one checks) makes replies faster."""
    from free_claude_code.application.orb.servers import BrainChoice, save_choice

    save_choice(BrainChoice("Magnitude", MAG_ID))
    asked: list[str] = []
    monkeypatch.setattr(
        doctor, "magnitude_details", lambda model_id: asked.append(model_id) or details
    )
    get, _post, _sent = _fake_magnitude([_mag_model()])
    monkeypatch.setattr(doctor.httpx, "get", get)
    doc = doctor.Doctor()
    doctor.magnitude(doc, "http://127.0.0.1:10100", chat=False)
    drafter = {c.name: c for c in doc.checks}["drafter"]
    assert asked == [MAG_ID]
    assert (drafter.area, drafter.status) == ("magnitude", status)
    assert words in drafter.detail and fix in drafter.fix
