"""The same opening every request (docs/superpowers/specs/2026-12-18-orb-speed-design.md).

Magnitude and LM Studio reuse what they already read only while the start of the request stays
the same. Measured on the real Magnitude: an Orb message reread ~5,000 tokens every time because
the system message carried the time, the tool hint and the memory note, and the tool list changed
per message. Now the system message never changes, per-message context rides in a note in front
of the owner's words (stored exactly as sent), and the offered tools stay the same.

Measured again (Qwen 3.5 is a hybrid model: a change anywhere in the tool list rereads everything
after it, the whole chat included): a kit that grew each message still reread it all (0 and 2,048
reused); the same tools each message reused 95-98% (3.0 s, 8.1 s, 2.2 s instead of 24.5, 21.5, 12.7).
So the kit grows only when the owner's words need a tool (a link, his own browser) or JARVIS loads
one with load_tools. The tool finder's picks ride in the note, and one not offered yet is named
with "load it with load_tools first".
"""

import json
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

from free_claude_code.application.orb import OrbBrain
from free_claude_code.application.orb.brain import KIT_CAP, LINK_TOOLS
from tests.application.orb.test_web_and_live import (
    JARVIS_312,
    LMS,
    FakeJarvis,
    Model,
    call,
)

PIC = "data:image/jpeg;base64,UElD"
TOOLS = [
    *JARVIS_312,
    "tool_finder",
    "web_search",
    "godot_new_project",
    "godot_check",
    "jarvis_status",
    "desktop_click",
]


class Finder(FakeJarvis):
    """tool_finder suggests a different tool for each kind of message, like the real one."""

    def call_rich(
        self, name: str, arguments: Mapping[str, Any]
    ) -> tuple[str, list[str]]:
        if name == "tool_finder":
            self.calls.append((name, dict(arguments)))
            asked = str(arguments.get("request", ""))
            tool = "godot_new_project" if "godot" in asked else "web_search"
            return json.dumps(
                {"found": [{"tool": tool, "example": f"{tool}(...)"}]}
            ), []
        return super().call_rich(name, arguments)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 18, 9, 0)

    def __call__(self) -> datetime:
        return self.now

    def later(self, minutes: int = 7) -> None:
        self.now += timedelta(minutes=minutes)


def brain_with(model: Model, jarvis: FakeJarvis, clock: Clock) -> OrbBrain:
    brain = OrbBrain(
        base_url=LMS,
        toolbox=jarvis,
        skills="You are JARVIS.",
        http=model.client(),
        clock=clock,
        starter=lambda: False,
    )
    brain.resumed = True
    brain.live_view = False  # pictures are tested on their own
    return brain


def names(request: dict[str, Any]) -> list[str]:
    return [t["function"]["name"] for t in request.get("tools") or []]


def last_user_text(request: dict[str, Any]) -> str:
    content = [m for m in request["messages"] if m["role"] == "user"][-1]["content"]
    if isinstance(content, list):
        return next(p["text"] for p in content if p.get("type") == "text")
    return content


def test_the_system_message_never_changes_between_messages() -> None:
    model, clock = Model(), Clock()
    brain = brain_with(model, Finder(TOOLS), clock)
    brain.ask("search the web for coyote time")
    clock.later()
    brain.memory_note = "The owner likes tea."
    brain.ask("now make a godot project for it")
    first, second = model.requests[0], model.requests[-1]
    assert first["messages"][0] == second["messages"][0]
    system = first["messages"][0]["content"]
    assert "09:00" not in system and "Tools that fit" not in system


def test_later_messages_offer_the_same_tools_and_name_new_ones_to_load() -> None:
    model, clock = Model(), Clock()
    brain = brain_with(model, Finder(TOOLS), clock)
    brain.ask("search the web for coyote time")
    brain.ask("now make a godot project for it")
    one, two = names(model.requests[0]), names(model.requests[-1])
    assert "godot_new_project" not in one
    assert two == one  # the same tools, so nothing is read again
    note = last_user_text(model.requests[-1])
    assert "godot_new_project" in note
    assert "not offered yet: load it with load_tools first" in note
    assert "not offered yet" not in last_user_text(model.requests[0])


def test_a_link_then_his_own_browser_add_their_tools_at_the_end() -> None:
    model = Model()
    brain = brain_with(model, Finder(TOOLS), Clock())
    brain.ask("make a godot project")
    brain.ask("Open https://peps.python.org/pep-0008/")
    brain.ask("now open https://mail.example.com in my browser")
    one, two, three = (names(r) for r in model.requests)
    assert "browser_open" not in one and "browser_open_yours" not in two
    assert two == [*one, *(n for n in LINK_TOOLS if n not in one)]
    assert three == [*two, "browser_open_yours"]


class SureFinder(Finder):
    """JARVIS 3.14: "go on ig" goes to his own window, and the finder is sure of it."""

    def call_rich(
        self, name: str, arguments: Mapping[str, Any]
    ) -> tuple[str, list[str]]:
        asked = str(arguments.get("request", ""))
        if name == "tool_finder" and " ig" in asked:
            pick = {
                "tool": "browser_look" if "like" in asked else "browser_open",
                "example": 'browser_open(address_or_search="instagram.com")',
                "sure": "maybe" not in asked,
            }
            return json.dumps({"found": [pick]}), []
        return super().call_rich(name, arguments)


@pytest.mark.parametrize("said", ["go on ig and find lamps", "like that post on ig"])
def test_a_website_he_names_brings_the_window_tools_at_once(said: str) -> None:
    """He says "go on ig", not https://www.instagram.com/: no hunting for tools."""
    model = Model()
    brain = brain_with(model, SureFinder(TOOLS), Clock())
    brain.ask("make a godot project")
    brain.ask(said)
    one, two = (names(r) for r in model.requests)
    assert "browser_open" not in one
    assert two == [*one, *LINK_TOOLS]
    note = last_user_text(model.requests[-1])
    assert 'browser_open(address_or_search="instagram.com")' in note
    assert "not offered yet" not in note


def test_a_website_named_in_the_first_message_brings_them_too() -> None:
    model = Model()
    brain_with(model, SureFinder(TOOLS), Clock()).ask("go on ig and find lamps")
    assert set(LINK_TOOLS) <= set(names(model.requests[0]))


def test_a_pick_he_is_not_sure_of_is_only_named() -> None:
    model = Model()
    brain = brain_with(model, SureFinder(TOOLS), Clock())
    brain.ask("make a godot project")
    brain.ask("maybe go on ig")
    one, two = (names(r) for r in model.requests)
    assert two == one  # nothing is read again for a guess
    assert "not offered yet" in last_user_text(model.requests[-1])


def test_a_loaded_tool_stays_offered_at_the_end() -> None:
    model = Model(
        [call("load_tools", {"names": ["godot_check"]}), {"content": "Ready."}]
    )
    brain = brain_with(model, Finder(TOOLS), Clock())
    brain.ask("search the web for coyote time")
    brain.ask("thanks")
    first, loaded, later = (names(r) for r in model.requests)
    assert "godot_check" not in first
    assert loaded == [*first, "godot_check"]
    assert later == loaded


class SmallContext(Model):
    """LM Studio first loaded the model with too little context, then with enough."""

    context = 2048

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v0/models"):
            entry = {"id": "qwen", "type": "vlm", "state": "loaded"}
            entry["loaded_context_length"] = self.context
            return httpx.Response(200, json={"data": [entry]})
        return super().handler(request)


def test_a_message_refused_for_a_small_context_keeps_the_memory_for_the_retry() -> None:
    model = SmallContext()
    brain = brain_with(model, Finder(TOOLS), Clock())
    brain.memory_note = "The owner likes tea."
    with pytest.raises(RuntimeError, match="too little"):
        brain.ask("make a godot project")
    model.context = 50_000
    brain.ask("make a godot project")
    assert "The owner likes tea." in last_user_text(model.requests[-1])


def test_ten_turns_keep_the_first_opening() -> None:
    model, clock = Model(), Clock()
    brain = brain_with(model, Finder(TOOLS), clock)
    for n in range(10):
        brain.ask(
            ["godot scene", "web news", "how are you", "click it"][n % 4] + f" {n}"
        )
        clock.later(3)
    system, tools = model.requests[0]["messages"][0], names(model.requests[0])
    for request in model.requests[1:]:
        assert request["messages"][0] == system
        assert names(request) == tools


def test_time_hint_memory_ride_in_the_owners_message_as_sent() -> None:
    model, clock = Model(), Clock()
    brain = brain_with(model, Finder(TOOLS), clock)
    brain.memory_note = "The owner likes tea."
    brain.ask("make a godot project")
    sent = last_user_text(model.requests[0])
    assert sent.startswith("(Note for JARVIS:")
    assert "Friday 18 December 2026, 09:00" in sent
    assert "Tools that fit" in sent and "godot_new_project" in sent
    assert "The owner likes tea." in sent
    assert sent.endswith("make a godot project")
    clock.later()
    brain.ask("thanks, and the weather?")
    stored = next(m for m in model.requests[-1]["messages"] if m["role"] == "user")
    assert (
        stored["content"] == sent
    )  # kept exactly as sent: the next request starts the same
    assert "The owner likes tea." not in last_user_text(
        model.requests[-1]
    )  # memory goes once


def test_the_chat_log_shows_only_the_owners_words() -> None:
    model, clock = Model(), Clock()
    brain = brain_with(model, Finder(TOOLS), clock)
    brain.ask("make a godot project")
    said = [e["text"] for e in brain.log if e.get("who") == "you"]
    assert said == ["make a godot project"]


def test_an_image_message_carries_the_note_in_its_text() -> None:
    model, clock = Model(), Clock()
    brain = brain_with(model, Finder(TOOLS), clock)
    brain.ask("what is this?", images=[PIC])
    content = [m for m in model.requests[0]["messages"] if m["role"] == "user"][-1][
        "content"
    ]
    assert content[0]["type"] == "text"
    assert content[0]["text"].startswith("(Note for JARVIS:")
    assert content[0]["text"].endswith("what is this?")
    assert content[1] == {"type": "image_url", "image_url": {"url": PIC}}


def test_new_chat_keeps_the_kit_until_the_cap() -> None:
    model, clock = Model(), Clock()
    brain = brain_with(model, Finder(TOOLS), clock)
    brain.ask("make a godot project")
    kit = names(model.requests[0])
    brain.new_conversation()
    brain.ask("hello again")
    assert names(model.requests[-1]) == kit
    brain._kit = [f"tool_{n}" for n in range(KIT_CAP + 1)]
    brain.new_conversation()
    assert brain._kit == []


def test_owners_browser_refused_when_not_asked() -> None:
    model = Model(
        [
            {"content": "Opened."},
            call("browser_open_yours", {"address": "https://x.io"}),
            {"content": "Done."},
        ]
    )
    jarvis = Finder(TOOLS)
    brain = brain_with(model, jarvis, Clock())
    brain.ask("open https://mail.example.com in my browser")
    assert "browser_open_yours" in names(model.requests[0])
    brain.ask("now open https://x.io")
    assert "browser_open_yours" in names(model.requests[1])  # the kit keeps it...
    answer = next(m for m in brain.history if m.get("role") == "tool")["content"]
    assert (
        answer.startswith("NOT RUN") and "browser_open" in answer
    )  # ...but it is refused
    assert not [n for n, _ in jarvis.calls if n == "browser_open_yours"]


def test_link_note_and_background_refusal_without_removing_tools() -> None:
    model = Model(
        [
            {"content": "Found it."},
            call(
                "web_open", {"address_or_search": "https://peps.python.org/pep-0008/"}
            ),
            {"content": "Opened."},
        ]
    )
    jarvis = Finder([*TOOLS, "website_read"])
    brain = brain_with(model, jarvis, Clock())
    brain.ask("open the web and look up the python style guide")
    assert "web_open" in names(model.requests[0])
    brain.ask("Open https://peps.python.org/pep-0008/")
    assert "web_open" in names(
        model.requests[1]
    )  # not removed: the opening stays the same
    assert "open it with browser_open" in last_user_text(model.requests[1])
    refusal = [m for m in brain.history if m.get("role") == "tool"][-1]["content"]
    assert refusal.startswith("NOT RUN") and "browser_open(" in refusal


def test_saving_a_web_search_is_not_a_search() -> None:
    """search_the_web_save (JARVIS 3.12.1) only saves the last findings: the search guard never
    counts or refuses it, even after the message's web searches are used up."""
    from free_claude_code.application.orb.brain import search_refusal

    searched: list[tuple[str, set[str]]] = [("search_the_web", {"coyote", "time"})]
    save = {"function": {"name": "search_the_web_save", "arguments": "{}"}}
    assert search_refusal(save, "search_the_web_save", searched, 1) == ""
    assert searched == [("search_the_web", {"coyote", "time"})]
    again = {
        "function": {
            "name": "search_the_web",
            "arguments": '{"question": "coyote time"}',
        }
    }
    assert search_refusal(again, "search_the_web", searched, 3).startswith("NOT RUN")


def test_after_older_talk_is_saved_the_memory_rides_again_at_once() -> None:
    """The memory used to sit in every request's system message. Now it rides in a message, so when
    older talk is saved to Obsidian and dropped, the memory (with the summary of what was dropped)
    goes with the first message kept: the very next request has it, and it is not sent twice."""
    model, clock = Model(), Clock()
    brain = brain_with(model, Finder(TOOLS), clock)
    brain.memory_note = "The owner likes tea."
    for n in range(4):
        brain.ask(f"tell me about godot scene {n}")
    assert brain._compact_older_turns(force=True)
    first = brain.history[0]
    text = (
        first["content"]
        if isinstance(first["content"], str)
        else first["content"][0]["text"]
    )
    assert first["role"] == "user"
    assert (
        "The owner likes tea." in text and "Memory from earlier conversations" in text
    )
    brain.ask("and the next one?")
    assert "The owner likes tea." not in last_user_text(model.requests[-1])  # not twice
    assert "The owner likes tea." in json.dumps(model.requests[-1]["messages"])
