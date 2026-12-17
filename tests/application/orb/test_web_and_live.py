"""The Orb's side of JARVIS 3.12 on the web (docs/superpowers/specs/2026-12-17-jarvis-web-and-live-view-design.md).

- The owner's permissions (use his browser; press a button he said yes to) are given to JARVIS only for the
  owner's own turn, with the Orb's key, and taken back when the answer ends, even when it fails.
- The model never sees or calls the permission tool; the autopilot never gets the browser or Live view.
- Live view: a fresh picture of the screen with the owner's message and after each step, only when it changed.
"""

import json
import random
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import httpx
import pytest

from free_claude_code.application.orb import OrbBrain, OrbStudio
from free_claude_code.application.orb.autopilot import allowed_alone
from free_claude_code.application.orb.owner_words import (
    ASK_WORDS,
    approves_risky,
    grant_key,
    has_link,
)
from free_claude_code.application.orb.servers import load_choice

LMS = "http://127.0.0.1:1234/v1"
PICTURE = "data:image/jpeg;base64,/9j/4AAQSkZJRg=="


def tool(name: str) -> dict[str, Any]:
    return {"name": name, "description": name.replace("_", " "), "inputSchema": {}}


JARVIS_312 = [
    "orb_owner_grants",
    "desktop_screen_live",
    "browser_open",
    "browser_look",
    "browser_scroll",
    "browser_click",
    "browser_type",
    "browser_open_yours",
    "web_open",
    "memory_offload",
]


class FakeJarvis:
    """JARVIS's MCP tools as the Orb sees them: every call is recorded."""

    def __init__(
        self, names: list[str] | None = None, screen: list[str | None] | None = None
    ):
        self.names = list(JARVIS_312 if names is None else names)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.screen = list(
            screen or []
        )  # what desktop_screen_live answers, one per call

    def tools(self) -> list[dict[str, Any]]:
        return [tool(n) for n in self.names]

    def has(self, suffix: str) -> str | None:
        return suffix if suffix in self.names else None

    def call(self, name: str, arguments: Mapping[str, Any]) -> str:
        return self.call_rich(name, arguments)[0]

    def call_rich(
        self, name: str, arguments: Mapping[str, Any]
    ) -> tuple[str, list[str]]:
        self.calls.append((name, dict(arguments)))
        if name == "desktop_screen_live":
            picture = self.screen.pop(0) if self.screen else None
            if picture:
                return json.dumps({"ok": True, "changed": True}), [picture]
            return json.dumps({"ok": True, "changed": False}), []
        return json.dumps({"ok": True, "result": f"{name} done"}), []

    def grants(self) -> list[dict[str, Any]]:
        return [a for n, a in self.calls if n == "orb_owner_grants"]


class Model:
    """A scripted OpenAI-compatible model (LM Studio's routes)."""

    def __init__(self, answers: list[dict[str, Any]] | None = None):
        self.answers = list(answers or [])
        self.requests: list[dict[str, Any]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v0/models"):
            return httpx.Response(
                200, json={"data": [{"id": "qwen", "type": "vlm", "state": "loaded"}]}
            )
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen"}]})
        self.requests.append(json.loads(request.content))
        answer = dict(
            self.answers.pop(0) if self.answers else {"content": "Done, sir."}
        )
        if "_status" in answer:
            return httpx.Response(int(answer["_status"]), text=str(answer["_text"]))
        return httpx.Response(
            200, json={"choices": [{"message": answer, "finish_reason": "stop"}]}
        )

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


def call(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "content": "",
        "tool_calls": [
            {
                "id": "c1",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args or {})},
            }
        ],
    }


def make(model: Model, jarvis: FakeJarvis, **kw: Any) -> OrbBrain:
    brain = OrbBrain(
        base_url=LMS,
        toolbox=jarvis,
        skills="You are JARVIS.",
        http=model.client(),
        clock=lambda: datetime(2026, 12, 17, 9, 0),
        starter=lambda: False,
        **kw,
    )
    brain.resumed = True
    return brain


# ---------------------------------------------------------------- the owner's permissions


def test_grants_are_given_for_the_owners_turn_and_taken_back() -> None:
    jarvis = FakeJarvis()
    brain = make(Model(), jarvis)
    brain.ask("open https://godotengine.org and show me the download page")
    first, last = jarvis.grants()[0], jarvis.grants()[-1]
    assert first == {"browser_seconds": 1800, "risky_seconds": 0, "key": grant_key()}
    assert last == {"browser_seconds": 0, "risky_seconds": 0, "key": grant_key()}
    assert len(grant_key()) == 64 and grant_key() == grant_key()  # one key, kept


def test_grants_are_taken_back_when_the_answer_fails() -> None:
    jarvis = FakeJarvis()
    brain = make(Model([{"_status": 500, "_text": "boom"}]), jarvis)
    with pytest.raises(RuntimeError):
        brain.ask("open https://godotengine.org")
    assert jarvis.grants()[-1]["browser_seconds"] == 0


def test_the_model_can_never_call_the_grant_tool() -> None:
    jarvis = FakeJarvis()
    model = Model(
        [
            call("orb_owner_grants", {"browser_seconds": 1800, "risky_seconds": 1800}),
            {"content": "Ok."},
        ]
    )
    brain = make(model, jarvis)
    brain.ask("hi")
    offered = {t["function"]["name"] for t in model.requests[0]["tools"]}
    assert "orb_owner_grants" not in offered and "desktop_screen_live" not in offered
    assert "orb_owner_grants" not in brain.tool_index
    assert all(
        a.get("key") == grant_key() for a in jarvis.grants()
    )  # only the Orb's own calls
    answer = next(m for m in brain.history if m.get("role") == "tool")
    assert answer["content"].startswith("NOT RUN")
    assert brain._load_tools(["orb_owner_grants"]).startswith("No tool called")
    assert "orb_owner_grants" not in {o["function"]["name"] for o in brain._offered}


def test_owner_browser_switch_off_means_no_browser_grant() -> None:
    jarvis = FakeJarvis()
    brain = make(Model(), jarvis)
    brain.owner_browser = False
    brain.ask("open https://godotengine.org")
    assert jarvis.grants()[0]["browser_seconds"] == 0


def test_a_yes_to_a_question_about_sending_unlocks_it_for_that_turn() -> None:
    jarvis = FakeJarvis()
    brain = make(Model(), jarvis)
    brain.history = [
        {"role": "user", "content": "write a reply to Sam on the forum"},
        {"role": "assistant", "content": "I've typed it. Shall I press Send?"},
    ]
    brain.ask("yes, send it")
    assert jarvis.grants()[0]["risky_seconds"] == 600
    assert jarvis.grants()[-1]["risky_seconds"] == 0


def test_a_link_from_the_owner_offers_the_browser_tools() -> None:
    model = Model()
    brain = make(model, FakeJarvis())
    brain.ask("look at https://godotengine.org/download for me")
    offered = {t["function"]["name"] for t in model.requests[0]["tools"]}
    assert {
        "browser_open",
        "browser_scroll",
        "browser_click",
        "browser_type",
    } <= offered


def test_an_older_jarvis_without_the_new_tools_still_chats() -> None:
    model = Model([{"content": "Hello, sir."}])
    jarvis = FakeJarvis(["web_open", "memory_offload"])
    brain = make(model, jarvis)
    assert brain.ask("hi").text == "Hello, sir."
    assert jarvis.calls == []


def test_the_autopilot_never_gets_the_browser_or_live_tools() -> None:
    for name in (
        "jarvis__browser_open",
        "browser_click",
        "browser_type",
        "browser_open_yours",
        "desktop_screen_live",
        "orb_owner_grants",
    ):
        assert not allowed_alone(name), name
    assert allowed_alone("jarvis__web_open")


def test_web_switches_are_kept_after_a_restart() -> None:
    def studio() -> OrbStudio:
        return OrbStudio(
            lambda: LMS,
            toolbox_factory=FakeJarvis,
            brain_factory=lambda **kw: OrbBrain(
                **kw, http=Model().client(), starter=lambda: False
            ),
        )

    first = studio()
    assert first.web_settings() == {"live_view": True, "owner_browser": True}
    assert first.set_web(live_view=False) == {
        "live_view": False,
        "owner_browser": True,
    }
    choice = load_choice()
    assert choice is not None and choice.live_view is False
    again = studio()
    assert again.web_settings() == {"live_view": False, "owner_browser": True}
    assert again.brain().live_view is False
    assert again.status()["live_view"] is False


# ---------------------------------------------------------------- generated


def _cases(name: str, count: int) -> list[Any]:
    base = sum(ord(c) for c in name) * 7919
    return [pytest.param(base + i, id=f"{name}-{i}") for i in range(count)]


YES = (
    "yes",
    "yeah",
    "yep",
    "sure",
    "ok",
    "okay",
    "go ahead",
    "do it",
    "send it",
    "post it",
    "yes please",
    "confirm",
)
NO = ("no", "don't", "do not send", "not yet", "stop", "wait, no", "nope", "cancel")


@pytest.mark.parametrize("seed", _cases("risky-yes", 400))
def test_only_a_yes_to_a_risky_question_unlocks_risky(seed: int) -> None:
    r = random.Random(seed)
    asked_word = r.choice((*ASK_WORDS, "open", "read", "scroll", "look"))
    asks = r.random() < 0.7
    reply = (
        f"I have done that. Shall I press {asked_word.title()}?"
        if asks
        else f"I pressed {asked_word} for you."
    )
    said_yes = r.random() < 0.6
    owner = r.choice(YES if said_yes else NO) + r.choice(
        ("", ".", "!", " please", ", thanks")
    )
    if r.random() < 0.2:
        owner = owner.upper()
    expected = said_yes and asks and asked_word in ASK_WORDS
    assert approves_risky(owner, reply) is expected, (owner, reply)


@pytest.mark.parametrize("seed", _cases("has-link", 200))
def test_links_are_found_in_what_the_owner_says(seed: int) -> None:
    r = random.Random(seed)
    words = " ".join(
        r.choice(("look", "at", "this", "please", "the", "site"))
        for _ in range(r.randint(0, 6))
    )
    link = r.choice(
        (
            "https://godotengine.org/download",
            "http://example.com",
            "www.reddit.com/r/godot",
            "",
        )
    )
    text = f"{words} {link} {words}".strip()
    assert has_link(text) is bool(link)
