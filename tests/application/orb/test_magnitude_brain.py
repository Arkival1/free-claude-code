"""JARVIS's brain on Magnitude (docs.magnitude.dev) as well as LM Studio.

The fake below answers the way Magnitude 0.3.36 really did when it was run for these tests:
its model list carries context_length, input_modalities, supported_parameters and reasoning
efforts; a model id that isn't installed gives model_not_found; a conversation that is too long
gives "prompt is too long: N tokens leave no generation capacity in a 32768-token context";
reasoning_effort "none" switches Qwen 3.5's thinking off (its /no_think does not).
"""

import json
import random
import re
import threading
import time
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from free_claude_code.application.orb import OrbBrain, OrbStudio
from free_claude_code.application.orb import brain as brain_mod
from free_claude_code.application.orb.autopilot import _set_thinking
from free_claude_code.application.orb.brain import (
    DECIDE_NOW,
    ContextFull,
    context_from_error,
    plain_lmstudio_error,
)
from free_claude_code.application.orb.servers import (
    LM_STUDIO,
    MAGNITUDE,
    MAGNITUDE_URL,
    THINK_OFF,
    BrainChoice,
    choice_path,
    clean_choice,
    is_loopback,
    launch,
    load_choice,
    model_size,
    save_choice,
    server_name,
    start_magnitude,
)
from tests.api.support import create_test_app

MAG = MAGNITUDE_URL
LMS = "http://127.0.0.1:1234/v1"
BIG = "local:qwen4-35b-a3b-abliterated-ud-iq4_xs:0129a39bb3b6"
SMALL = "local:qwen3.5-4b-q4_k_m:5c1e2d3f4a5b"
EMBED = "local:text-embedding-nomic-embed-text-v1.5:77aa88bb99cc"
PICTURE = "data:image/png;base64,iVBORw0KGgo="


def mag_entry(
    model_id: str,
    name: str,
    *,
    context: int = 262144,
    image: bool = True,
    think: bool = True,
    tools: bool = True,
) -> dict[str, Any]:
    params = ["max_tokens"]
    params += ["tools", "tool_choice"] if tools else []
    params += ["reasoning", "reasoning_effort"] if think else []
    entry: dict[str, Any] = {
        "id": model_id,
        "object": "model",
        "created": 0,
        "owned_by": "folder",
        "name": name,
        "context_length": context,
        "architecture": {
            "input_modalities": ["text", "image"] if image else ["text"],
            "output_modalities": ["text"],
        },
        "supported_parameters": params,
    }
    if think:
        entry["reasoning"] = {
            "supported_efforts": ["none", "high"],
            "default_effort": "high",
            "default_enabled": True,
            "mandatory": False,
        }
    return entry


class FakeServers:
    """Magnitude (port 10100) and LM Studio (port 1234) on one transport, answers scripted."""

    def __init__(
        self,
        answers: list[dict[str, Any]] | None = None,
        *,
        magnitude: list[dict[str, Any]] | None = None,
        down: set[str] | None = None,
    ) -> None:
        self.answers = list(answers or [])
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.paths: list[str] = []
        self.magnitude = (
            magnitude
            if magnitude is not None
            else [
                mag_entry(SMALL, "Qwen3.5 4B"),
                mag_entry(BIG, "Qwen4 35B A3B Abliterated"),
                mag_entry(EMBED, "Nomic Embed Text"),
            ]
        )
        self.down = set(down or ())
        self._lock = threading.Lock()

    def handler(self, request: httpx.Request) -> httpx.Response:
        server = MAGNITUDE if request.url.port == 10100 else LM_STUDIO
        path = request.url.path
        with self._lock:
            self.paths.append(f"{server} {request.method} {path}")
        if server in self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if server == MAGNITUDE:
            if path == "/health":
                return httpx.Response(200, json={"state": {"_tag": "Ready"}})
            if path == "/inference/v1/models":
                return httpx.Response(
                    200, json={"object": "list", "data": self.magnitude}
                )
            if path != "/inference/v1/chat/completions":
                return httpx.Response(404, text="Not found")
        else:
            if path == "/api/v0/models":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "qwen3.5-4b",
                                "type": "llm",
                                "state": "loaded",
                                "loaded_context_length": 50000,
                            }
                        ]
                    },
                )
            if path == "/v1/models":
                return httpx.Response(200, json={"data": [{"id": "qwen3.5-4b"}]})
        body = json.loads(request.content)
        with self._lock:
            self.requests.append((server, body))
            answer = dict(self.answers.pop(0) if self.answers else {"content": "ok"})
        if "_status" in answer:
            return httpx.Response(int(answer["_status"]), text=str(answer["_text"]))
        finish = answer.pop("_finish", "stop")
        return httpx.Response(
            200, json={"choices": [{"message": answer, "finish_reason": finish}]}
        )

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))

    def last(self) -> dict[str, Any]:
        return self.requests[-1][1]


class NoTools:
    def tools(self) -> list[dict[str, Any]]:
        return []

    def has(self, name: str) -> None:
        return None

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        return "ERROR: none"


def make(fake: FakeServers, base_url: str = MAG, **kw: Any) -> OrbBrain:
    brain = OrbBrain(
        base_url=base_url,
        toolbox=kw.pop("toolbox", NoTools()),
        skills="You are JARVIS.",
        http=fake.client(),
        clock=lambda: datetime(2026, 12, 17, 9, 0),
        starter=kw.pop("starter", lambda: False),
        servers=kw.pop("servers", {LM_STUDIO: LMS, MAGNITUDE: MAG}),
        **kw,
    )
    brain.resumed = True
    return brain


def studio_for(fake: FakeServers, configured: str = LMS) -> OrbStudio:
    def factory(**kw: Any) -> OrbBrain:
        brain = OrbBrain(**kw, http=fake.client(), starter=lambda: False)
        brain.resumed = True
        return brain

    return OrbStudio(lambda: configured, toolbox_factory=NoTools, brain_factory=factory)


# ---------------------------------------------------------------- which server, which model


def test_magnitude_addresses_are_told_apart_from_lm_studio() -> None:
    assert server_name(MAG) == MAGNITUDE
    assert server_name("http://localhost:10100/inference/v1/") == MAGNITUDE
    assert server_name("http://127.0.0.1:9999/inference/v1") == MAGNITUDE  # moved port
    assert server_name(LMS) == LM_STUDIO
    assert server_name("http://localhost:1234/v1") == LM_STUDIO
    assert server_name("http://[::1]:99999999/v1") == LM_STUDIO  # bad port: no crash


def test_until_the_owner_picks_the_biggest_magnitude_model_is_used() -> None:
    fake = (
        FakeServers()
    )  # Magnitude lists LM Studio's 4B first (it finds LM Studio's files)
    brain = make(fake)
    assert brain.current_model() == BIG
    assert not any("/api/v0/" in p for p in fake.paths)  # LM Studio's API is not asked


def test_what_magnitude_says_about_a_model_is_learned() -> None:
    fake = FakeServers(
        magnitude=[
            mag_entry(BIG, "Qwen4 35B"),
            mag_entry(SMALL, "Qwen3.5 4B", context=32768, image=False, think=False),
        ]
    )
    brain = make(fake)
    models = brain.list_models()
    assert [m["id"] for m in models] == [BIG, SMALL]
    assert models[0]["name"] == "Qwen4 35B"
    brain.model = BIG
    assert (
        brain.context_size() == 50_000
    )  # 262K listed: the orb's own 50K keeps it quick
    assert brain.thinking_switch(BIG) == THINK_OFF
    brain.model = SMALL
    assert brain.context_size() == 32768
    assert brain.thinking_switch(SMALL) == {}
    assert brain._vision_of == {BIG: True, SMALL: False}


def test_embedding_models_are_never_offered_as_the_brain() -> None:
    brain = make(FakeServers())
    assert EMBED not in [m["id"] for m in brain.list_models()]


# ---------------------------------------------------------------- thinking


def test_simple_messages_skip_thinking_and_bigger_jobs_think() -> None:
    fake = FakeServers([{"content": "Hello, sir."}, {"content": "Because..."}])
    brain = make(fake, model=BIG)
    brain.ask("hi")
    assert fake.last()["reasoning_effort"] == "none"
    brain.ask("explain why my Godot build failed, step by step")
    assert "reasoning_effort" not in fake.last()


def test_the_owners_thinking_choice_wins() -> None:
    fake = FakeServers()
    brain = make(fake, model=BIG)
    brain.set_thinking("off")
    brain.ask("explain why the sky is blue in depth")
    assert fake.last()["reasoning_effort"] == "none"
    brain.set_thinking("on")
    brain.ask("hi")
    assert "reasoning_effort" not in fake.last()
    brain.set_thinking("max")  # not a choice: back to auto
    assert brain.think == "auto"


def test_memory_summaries_for_obsidian_never_think() -> None:
    fake = FakeServers([{"content": "## Facts about the owner\n- Likes gold."}])
    brain = make(fake, model=BIG)
    summary = brain._summarise_text("owner: my favourite colour is gold")
    assert summary.startswith("## Facts")
    assert fake.last()["reasoning_effort"] == "none"


def test_an_answer_now_nudge_switches_thinking_off() -> None:
    fake = FakeServers(
        [
            {
                "content": "",
                "reasoning_content": "Let me consider which tool fits this request.",
                "_finish": "length",
            },
            {"content": "Here is the plan, sir."},
        ]
    )
    brain = make(fake, model=BIG)
    reply = brain.ask("plan my Godot platformer in depth")
    first, second = (body for _, body in fake.requests)
    assert "reasoning_effort" not in first  # a bigger job: it may think
    assert second["reasoning_effort"] == "none"
    assert second["messages"][-1]["content"] == DECIDE_NOW
    assert reply.text == "Here is the plan, sir."


def test_lm_studio_requests_are_left_exactly_as_before() -> None:
    fake = FakeServers()
    brain = make(fake, base_url=LMS)
    brain.ask("hi")
    server, body = fake.requests[-1]
    assert server == LM_STUDIO and body["model"] == "qwen3.5-4b"
    assert "reasoning_effort" not in body  # LM Studio's own Think switch decides


# ---------------------------------------------------------------- pictures


def test_a_model_magnitude_says_cannot_see_is_not_sent_pictures() -> None:
    fake = FakeServers(magnitude=[mag_entry(BIG, "Qwen4 35B", image=False)])
    brain = make(fake)
    brain.ask("what is on my screen?", images=[PICTURE])
    user = next(m for m in fake.last()["messages"] if m["role"] == "user")
    assert isinstance(user["content"], str)


def test_a_model_that_sees_gets_the_picture() -> None:
    fake = FakeServers(magnitude=[mag_entry(BIG, "Qwen4 35B", image=True)])
    brain = make(fake)
    brain.ask("what is on my screen?", images=[PICTURE])
    user = next(m for m in fake.last()["messages"] if m["role"] == "user")
    assert any(part.get("type") == "image_url" for part in user["content"])


def test_switching_models_forgets_the_old_models_picture_limit() -> None:
    brain = make(FakeServers(), base_url=LMS)
    brain.vision = False
    brain.use(MAGNITUDE, BIG)
    assert (brain.base_url, brain.model, brain.vision) == (MAG, BIG, None)
    brain.use(LM_STUDIO, None)
    assert (brain.server, brain.model) == (LM_STUDIO, None)
    brain.use("Ollama", "x")  # not a server the orb knows: the server stays
    assert brain.server == LM_STUDIO and brain.model == "x"


# ---------------------------------------------------------------- memory full, errors, starting


def test_a_too_long_error_teaches_the_real_context_size() -> None:
    text = json.dumps(
        {
            "error": {
                "message": "prompt is too long: 72905 tokens leave no generation "
                "capacity in a 32768-token context",
                "code": "context_length_exceeded",
            }
        }
    )
    fake = FakeServers([{"_status": 400, "_text": text}])
    brain = make(fake, model=BIG)
    with pytest.raises(ContextFull):
        brain._post({"model": BIG, "messages": [{"role": "user", "content": "x"}]})
    assert brain.context_size() == 32768


def test_magnitude_errors_are_one_plain_line() -> None:
    text = (
        '{"error":{"message":"Model \'local:gone:1\' is not installed. Currently '
        'loaded: local:x. Available models: local:x.","code":"model_not_found"}}'
    )
    brain = make(FakeServers([{"_status": 400, "_text": text}]), model="local:gone:1")
    with pytest.raises(RuntimeError, match=r"^Magnitude does not have the model"):
        brain.ask("hi")
    assert plain_lmstudio_error(418, "teapot").startswith("LM Studio answered 418")
    assert plain_lmstudio_error(418, "teapot", MAGNITUDE).startswith(
        "Magnitude answered 418"
    )


# The owner's laptop, 2026-12-18 (16 GB, the 35B model): the Orb showed this raw.
MEMORY_SHORTAGE = (
    '{"error":{"message":"Not enough system memory right now. This model needs 3.7 GB of '
    "system memory and 3.2 GB is available. Quit apps you aren't using, or choose a smaller "
    'model.","type":"model_error","param":"model","code":"memory_shortage"}}'
)


def test_magnitude_short_of_memory_is_said_plainly_with_its_numbers() -> None:
    brain = make(FakeServers([{"_status": 409, "_text": MEMORY_SHORTAGE}]), model=BIG)
    with pytest.raises(RuntimeError) as caught:
        brain.ask("hi")
    said = str(caught.value)
    assert said.startswith(
        "Magnitude can't load the model: your laptop doesn't have enough free memory"
    )
    assert "needs 3.7 GB, 3.2 GB is free" in said
    assert "LM Studio" in said  # its model may still be holding memory
    assert "Magnitude answered 409" not in said


@pytest.mark.parametrize(
    "text",
    [
        '{"error":{"code":"memory_shortage","message":"Not enough memory."}}',
        "Not enough system memory right now.",
        "out of memory",
    ],
)
def test_any_magnitude_memory_shortage_gets_the_plain_line(text: str) -> None:
    said = plain_lmstudio_error(409, text, MAGNITUDE)
    assert said.startswith(
        "Magnitude can't load the model: your laptop doesn't have enough free memory"
    )
    assert (
        "{" not in said.split("(Magnitude said")[0]
    )  # no placeholder left without numbers


def test_when_magnitude_is_closed_the_owner_is_told_to_open_magnitude() -> None:
    brain = make(FakeServers(down={MAGNITUDE}))
    with pytest.raises(RuntimeError) as caught:
        brain.ask("hi")
    assert str(caught.value).startswith(f"Could not reach Magnitude at {MAG}")
    assert "Open Magnitude" in str(caught.value)
    assert "LM Studio" not in str(caught.value)


def test_magnitude_is_opened_not_lm_studio_when_it_is_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeServers([{"content": "Ready, sir."}], down={MAGNITUDE})
    opened: list[str] = []

    def open_magnitude(url: str) -> bool:
        opened.append(url)
        fake.down.discard(MAGNITUDE)
        return True

    monkeypatch.setattr(brain_mod, "start_magnitude", open_magnitude)
    monkeypatch.setattr(brain_mod, "start_lmstudio", lambda: opened.append("lms"))
    brain = make(fake, starter=None)
    assert brain.ask("hi").text == "Ready, sir."
    assert opened == [MAG]


def test_start_magnitude_waits_until_it_answers() -> None:
    ran: list[list[str]] = []
    checks = iter([False, False, True])
    assert start_magnitude(
        MAG,
        commands=lambda: [["magnitude", "app", "open"]],
        ready=lambda url: next(checks),
        run=ran.append,
        sleep=lambda s: None,
    )
    assert ran == [["magnitude", "app", "open"]]
    assert not start_magnitude(MAG, commands=list, sleep=lambda s: None)
    assert not start_magnitude(  # it never answers: give up, don't hang
        MAG,
        commands=lambda: [["magnitude", "app", "open"]],
        ready=lambda url: False,
        run=ran.append,
        wait=6,
        sleep=lambda s: None,
    )

    def run(command: list[str]) -> None:
        if command[0] == "missing":
            raise FileNotFoundError(command[0])
        ran.append(command)

    ran.clear()
    assert start_magnitude(  # a way that can't run is skipped for the next one
        MAG,
        commands=lambda: [["missing"], ["Magnitude.exe"]],
        ready=lambda url: True,
        run=run,
        sleep=lambda s: None,
    )
    assert ran == [["Magnitude.exe"]]


def test_launch_starts_a_real_program_and_keeps_hold_of_it() -> None:
    import sys

    from free_claude_code.application.orb import servers

    launch([sys.executable, "-c", "pass"])
    process = servers._LAUNCHED[-1]
    assert process.wait(timeout=30) == 0


# ---------------------------------------------------------------- the settings list


def test_the_settings_list_shows_both_servers() -> None:
    brain = make(FakeServers(), base_url=LMS)
    models = brain.all_models()
    assert [(m["server"], m["id"]) for m in models] == [
        (LM_STUDIO, "qwen3.5-4b"),
        (MAGNITUDE, SMALL),
        (MAGNITUDE, BIG),
    ]
    assert models[2]["name"] == "Qwen4 35B A3B Abliterated"


def test_a_closed_server_is_left_out_and_never_started_for_the_list() -> None:
    started: list[str] = []
    brain = make(
        FakeServers(down={MAGNITUDE}),
        base_url=LMS,
        starter=lambda: started.append("x") or False,
    )
    assert [m["server"] for m in brain.all_models()] == [LM_STUDIO]
    assert started == []


def test_no_server_answering_says_so() -> None:
    brain = make(FakeServers(down={MAGNITUDE, LM_STUDIO}), base_url=LMS)
    with pytest.raises(RuntimeError, match="LM Studio and Magnitude did not answer"):
        brain.all_models()


# ---------------------------------------------------------------- the studio keeps the pick


def test_the_studio_offers_magnitude_next_to_lm_studio() -> None:
    assert studio_for(FakeServers()).server_urls() == {LM_STUDIO: LMS, MAGNITUDE: MAG}
    pointed = studio_for(
        FakeServers(), configured="http://127.0.0.1:10100/inference/v1/"
    )
    assert pointed.server_urls() == {MAGNITUDE: MAG}
    assert pointed.brain().server == MAGNITUDE


def test_a_picked_magnitude_model_is_kept_for_the_next_start() -> None:
    fake = FakeServers()
    studio = studio_for(fake)
    studio.brain().all_models()  # the owner opened the settings list
    studio.set_model(BIG, MAGNITUDE)
    saved = json.loads(choice_path().read_text(encoding="utf-8"))
    assert (
        saved
        == {
            "server": MAGNITUDE,
            "model": BIG,
            "think": "auto",
            "base_url": MAG,
            "think_off": THINK_OFF,
            "in_use": BIG,
            "live_view": True,  # JARVIS 3.12's switches are kept with the pick (on by default)
            "owner_browser": True,
            "free_other": True,
            "auto_recall": True,  # 6.15: "Use my notes automatically" (on by default)
            "web_sites": [],  # 6.17: the websites JARVIS may always use
        }
    )
    brain = studio_for(fake).brain()  # FCC restarted
    assert (brain.server, brain.model, brain.base_url) == (MAGNITUDE, BIG, MAG)


def test_loaded_model_goes_back_to_lm_studio() -> None:
    studio = studio_for(FakeServers())
    studio.set_model(BIG, MAGNITUDE)
    studio.set_model(None)
    brain = studio.brain()
    assert (brain.server, brain.model) == (LM_STUDIO, None)
    choice = load_choice()
    assert choice is not None and (choice.server, choice.model) == (LM_STUDIO, "")


def test_changing_only_thinking_keeps_the_model() -> None:
    studio = studio_for(FakeServers())
    studio.set_model(BIG, MAGNITUDE)
    studio.set_model(None, None, "off")
    assert (studio.brain().model, studio.brain().think) == (BIG, "off")
    choice = load_choice()
    assert choice is not None and (choice.model, choice.think) == (BIG, "off")
    assert studio.status()["server"] == MAGNITUDE and studio.status()["think"] == "off"


def test_jarvis_is_told_which_model_each_answer_used() -> None:
    studio = studio_for(
        FakeServers([{"content": "Hi."}]),
        configured="http://127.0.0.1:10100/inference/v1",
    )
    studio.ask("hi")
    choice = load_choice()
    assert choice is not None
    assert (choice.server, choice.model, choice.in_use) == (MAGNITUDE, "", BIG)
    assert choice.base_url == MAG and choice.think_off == THINK_OFF


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        "[]",
        "null",
        '{"server": 5, "model": ["x"], "think": {}, "base_url": "https://evil.example/v1"}',
        "\ufeff" + json.dumps({"server": "LM Studio", "model": "\x00bad"}),
    ],
)
def test_a_broken_choice_file_never_stops_the_orb(text: str) -> None:
    choice_path().parent.mkdir(parents=True, exist_ok=True)
    choice_path().write_text(text, encoding="utf-8")
    brain = studio_for(FakeServers()).brain()
    assert brain.server == LM_STUDIO and brain.base_url == LMS


# ---------------------------------------------------------------- routes and the autopilot


def test_the_routes_list_both_servers_and_take_a_server_and_thinking() -> None:
    app = create_test_app()
    app.state.orb_studio = studio_for(FakeServers())
    app.state.orb_owner_token = "owner"
    client = TestClient(
        app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
        headers={"x-orb-owner": "owner"},
    )
    listed = client.get("/orb/api/models").json()
    assert listed["server"] == LM_STUDIO and listed["think"] == "auto"
    assert {m["server"] for m in listed["models"]} == {LM_STUDIO, MAGNITUDE}
    picked = client.post(
        "/orb/api/model", json={"model": BIG, "server": MAGNITUDE, "think": "off"}
    )
    assert picked.json() == {
        "model": BIG,
        "server": MAGNITUDE,
        "think": "off",
        "free_other": True,
    }
    assert client.post("/orb/api/model", json={"server": "Ollama"}).status_code == 422
    assert client.post("/orb/api/model", json={"think": "max"}).status_code == 422


def test_the_autopilot_uses_the_same_thinking_switch() -> None:
    brain = make(FakeServers(), model=BIG)
    brain.list_models()
    body: dict[str, Any] = {"model": BIG}
    _set_thinking(brain, body, False)
    assert body["reasoning_effort"] == "none"
    body = {"model": BIG}
    _set_thinking(brain, body)  # auto, a normal job: it may think
    assert "reasoning_effort" not in body
    stand_in = SimpleNamespace(base_url=LMS)
    body = {"model": "m"}
    _set_thinking(stand_in, body, False)  # an older brain: left alone, no error
    assert body == {"model": "m"}


# ---------------------------------------------------------------- generated properties


def _cases(name: str, count: int) -> list[Any]:
    base = sum(ord(c) for c in name) * 7919
    return [pytest.param(base + i, id=f"{name}-{i}") for i in range(count)]


def _junk(r: random.Random, n: int) -> str:
    alphabet = "abcXYZ019 -_:./\\@#\n\t\x00\u00e9\u4e2d\U0001f600{}[]\"'"
    return "".join(r.choice(alphabet) for _ in range(n))


@pytest.mark.parametrize("seed", _cases("model-size", 400))
def test_model_size_reads_the_parameter_count_and_never_the_hash(seed: int) -> None:
    r = random.Random(seed)
    size = r.choice([0.8, 2, 4, 7, 9, 14, 20, 24, 27, 32, 35, 70, 120, 235])
    active = r.choice([1, 3, 5, 10, 22])
    family = r.choice(["qwen3.5", "qwen4", "gemma-4", "gpt-oss", "mistral-small"])
    shown = f"{size:g}"
    model_id = f"local:{family}-{shown}{r.choice('bB')}"
    if r.random() < 0.5:
        model_id += (
            f"-a{active}b"  # a mixture of experts: the active part is not the size
        )
    model_id += f"-{r.choice(['q4_k_m', 'ud-iq4_xs', 'iq2_m'])}:{r.randbytes(6).hex()}"
    assert model_size({"id": model_id}) == float(shown)
    name = f"{family.title()} {shown}B" + (f" A{active}B" if r.random() < 0.5 else "")
    assert model_size({"name": name, "id": "local:x:abcdef123456"}) == float(shown)
    assert model_size({"name": _junk(r, r.randint(0, 40))}) >= 0.0  # never raises


@pytest.mark.parametrize("seed", _cases("choice", 400))
def test_any_choice_file_is_cleaned_into_something_safe(seed: int) -> None:
    r = random.Random(seed)
    values = [
        None,
        5,
        [],
        {},
        _junk(r, r.randint(0, 30)),
        LM_STUDIO,
        MAGNITUDE,
        "auto",
        "off",
        "on",
        BIG,
        "x" * 400,
        MAG,
        "https://api.example.com/v1",
        "http://10.0.0.5:10100/inference/v1",
        THINK_OFF,
        {"reasoning_effort": "high"},
        {"reasoning_effort": "none", "x": 1},
        ["ikea.com", "www.eBay.co.uk", "amazon", "*", 7, None, "two words"],
        [_junk(r, r.randint(0, 30)) for _ in range(r.randint(1, 80))],
    ]
    keys = ["server", "model", "think", "base_url", "think_off", "in_use", "extra"]
    data = {k: r.choice(values) for k in [*keys, "web_sites"] if r.random() < 0.8}
    choice = clean_choice(data if r.random() < 0.9 else r.choice(values))
    assert choice.server in (LM_STUDIO, MAGNITUDE)
    assert choice.think in ("auto", "off", "on")
    assert choice.base_url == "" or is_loopback(choice.base_url)  # never off this PC
    assert choice.think_off in ({}, THINK_OFF)  # nothing else is ever sent to a model
    assert len(choice.web_sites) <= 50
    assert all(re.fullmatch(r"\*|[a-z0-9.-]+", site) for site in choice.web_sites)
    for model in (choice.model, choice.in_use):
        assert len(model) <= 300 and not any(ord(c) < 32 for c in model)
    assert clean_choice(choice.as_json()) == choice  # what is saved reads back the same


@pytest.mark.parametrize("seed", _cases("loopback", 300))
def test_only_addresses_on_this_pc_count_as_local(seed: int) -> None:
    r = random.Random(seed)
    host = r.choice(
        [
            "127.0.0.1",
            "localhost",
            "[::1]",
            "10.0.0.2",
            "example.com",
            "127.0.0.1.evil.com",
        ]
    )
    scheme = r.choice(["http", "https", "ftp", ""])
    url = f"{scheme}://{host}:{r.randint(1, 65535)}/{_junk(r, r.randint(0, 8))}"
    local = scheme == "http" and host in ("127.0.0.1", "localhost", "[::1]")
    assert is_loopback(url) == local


@pytest.mark.parametrize("seed", _cases("ctx-error", 300))
def test_the_real_context_size_is_read_from_any_too_long_error(seed: int) -> None:
    r = random.Random(seed)
    size = r.choice([4096, 8192, 32768, 65536, 131072, 262144])
    tokens = r.randint(size + 1, size * 3)
    text = (
        f"{_junk(r, r.randint(0, 20))}prompt is too long: {tokens} tokens leave no "
        f"generation capacity in a {size}-token context{_junk(r, r.randint(0, 20))}"
    )
    assert context_from_error(text) == size
    assert context_from_error(_junk(r, r.randint(0, 60)).replace("token", "")) is None


@pytest.mark.parametrize("seed", _cases("mag-error", 300))
def test_every_magnitude_error_becomes_one_short_plain_line(seed: int) -> None:
    r = random.Random(seed)
    raw = r.choice(
        [
            "Model 'local:gone:1' is not installed. Currently loaded: local:x.",
            "Model 'loaded' not found: no model is currently loaded, and 2 models",
            "prompt is too long: 72905 tokens leave no generation capacity in a 32768-token context",
            "failed to allocate 2.1 GiB: out of memory",
            "error loading model: bad magic",
            _junk(r, r.randint(1, 300)),
        ]
    )
    status = r.choice([400, 404, 500, 503])
    out = plain_lmstudio_error(status, raw * r.randint(1, 5), MAGNITUDE)
    assert out.startswith("Magnitude") or out.startswith("The conversation")
    # LM Studio is named only as something to close when memory is short (a model loaded there holds it)
    memory = "out of memory" in raw
    assert "LM Studio" not in out or (
        memory and "If LM Studio is open, close it" in out
    )
    assert len(out) < 700


@pytest.mark.parametrize("seed", _cases("think-body", 300))
def test_thinking_is_only_ever_switched_off_with_the_known_switch(seed: int) -> None:
    r = random.Random(seed)
    entry = mag_entry(BIG, "Qwen4 35B", think=r.random() < 0.5, tools=r.random() < 0.8)
    if r.random() < 0.3:
        entry["reasoning"] = r.choice([None, [], {"supported_efforts": ["high"]}, "x"])
    if r.random() < 0.2:
        entry["supported_parameters"] = r.choice([None, "reasoning_effort", {}])
    brain = make(FakeServers(magnitude=[entry]))
    brain.list_models()
    brain.set_thinking(r.choice(["auto", "off", "on", "junk"]))
    brain.effort_level = r.choice(["simple", "normal", "complex"])
    body: dict[str, Any] = {"model": BIG, "messages": []}
    brain.apply_thinking(body, brain.wants_thinking(r.random() < 0.7))
    extra = set(body) - {"model", "messages"}
    assert extra <= {"reasoning_effort"}
    if extra:
        assert body["reasoning_effort"] == "none"
        assert brain.thinking_switch(BIG) == THINK_OFF


# ---------------------------------------------------------------- stress


def test_the_choice_file_is_never_seen_half_written() -> None:
    """Many threads save picks while others read: a reader gets an old or a new pick, never
    a broken file (the save is a write-then-rename)."""
    stop = threading.Event()
    bad: list[str] = []

    def reader() -> None:
        while not stop.is_set():
            try:
                text = choice_path().read_text(encoding="utf-8")
            except FileNotFoundError:
                continue
            try:
                json.loads(text)
            except ValueError:
                bad.append(text[:80])

    def writer(n: int) -> None:
        for i in range(60):
            save_choice(
                BrainChoice(MAGNITUDE, f"local:model-{n}-{i}:{'ab' * 3}", in_use=BIG)
            )

    readers = [threading.Thread(target=reader) for _ in range(4)]
    for t in readers:
        t.start()
    writers = [threading.Thread(target=writer, args=(n,)) for n in range(8)]
    for t in writers:
        t.start()
    for t in writers:
        t.join()
    stop.set()
    for t in readers:
        t.join()
    assert bad == []
    assert load_choice() is not None


def test_crafted_names_and_errors_are_read_quickly() -> None:
    nasty = [
        "1" * 200_000 + "b",
        "1." * 100_000 + "b",
        ("9b" * 50_000) + "x",
        "-token context " * 50_000,
        "1" * 100_000 + "-token context",
    ]
    started = time.perf_counter()
    for text in nasty:
        model_size({"name": text})
        context_from_error(text)
        plain_lmstudio_error(400, text, MAGNITUDE)
        server_name(text)
    assert time.perf_counter() - started < 5.0


def test_many_messages_at_once_keep_one_model_and_one_server() -> None:
    fake = FakeServers()
    studio = studio_for(fake)
    studio.set_model(BIG, MAGNITUDE)
    errors: list[str] = []

    def talk(n: int) -> None:
        try:
            studio.ask(f"hi {n}")
        except RuntimeError as exc:
            errors.append(repr(exc))

    threads = [threading.Thread(target=talk, args=(n,)) for n in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert {server for server, _ in fake.requests} == {MAGNITUDE}
    assert {body["model"] for _, body in fake.requests} == {BIG}
    choice = load_choice()
    assert choice is not None and re.fullmatch(r"local:qwen4.*", choice.in_use)
