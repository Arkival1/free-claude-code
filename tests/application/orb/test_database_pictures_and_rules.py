"""JARVIS 3.11 support in the Orb: the owner's Database pictures shown in the chat, and the
background-only web rule in the autopilot and the Orb's own guides (owner's plan, 2026-12-14)."""

import random
from pathlib import Path
from typing import Any

import pytest

from free_claude_code.application.orb.autopilot import HANDS, RULES, allowed_alone
from free_claude_code.application.orb.brain import MAX_SHOWN_PICTURES, SHOWN_TOOLS
from free_claude_code.application.orb.studio import bundled_skills
from free_claude_code.application.orb.toolbox import ALWAYS_TOOL_PATTERNS

from .test_orb import FakeLmStudio, make_brain, tool_call

PICTURE = "data:image/jpeg;base64,/9j/AAAA"
SKILLS = (
    Path(__file__).resolve().parents[3] / "src/free_claude_code/application/orb/skills"
)


def _cases(name: str, count: int) -> list[Any]:
    base = sum(ord(c) for c in name) * 7919
    return [pytest.param(base + i, id=f"{name}-{i}") for i in range(count)]


class PictureBox:
    """A toolbox whose Database search finds the owner's screenshots."""

    def __init__(self, pictures_for: dict[str, int]):
        self.pictures_for = pictures_for
        self.called: list[str] = []

    def tools(self) -> list[dict[str, Any]]:
        return [
            {"name": n, "description": f"does {n}", "inputSchema": {"type": "object"}}
            for n in (
                "database_search",
                "database_read",
                "desktop_screenshot",
                "web_search",
            )
        ]

    def has(self, suffix: str) -> str | None:
        return next(
            (t["name"] for t in self.tools() if t["name"].endswith(suffix)), None
        )

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        return self.call_rich(name, arguments)[0]

    def call_rich(self, name: str, arguments: dict[str, Any]) -> tuple[str, list[str]]:
        self.called.append(name)
        count = self.pictures_for.get(name, 0)
        return f"results from {name}", [f"{PICTURE}{name}{i}" for i in range(count)]


def test_screenshots_found_in_the_database_are_shown_to_the_owner():
    box = PictureBox({"database_search": 2, "desktop_screenshot": 1})
    lm = FakeLmStudio(
        [
            tool_call("database_search", {"query": "website colours"}, "a"),
            tool_call("desktop_screenshot", {}, "b"),
            {"content": "Your screenshot shows the colours, sir."},
        ]
    )
    reply = make_brain(lm, box).ask("find my screenshot about website colours")
    assert reply.pictures == [
        f"{PICTURE}database_search0",
        f"{PICTURE}database_search1",
    ]
    assert not any(
        "desktop_screenshot" in p for p in reply.pictures
    )  # his own screen is not "found"


def test_they_stay_in_the_chat_under_the_newest_answers():
    """The page draws the chat from the server's: without them there the pictures went away after a moment."""
    box = PictureBox({"database_search": 1})
    turns = 7
    lm = FakeLmStudio(
        [
            answer
            for n in range(turns)
            for answer in (
                tool_call("database_search", {"query": f"recipe {n}"}, f"c{n}"),
                {"content": f"Here is recipe {n}, sir."},
            )
        ]
    )
    brain = make_brain(lm, box)
    for n in range(turns):
        brain.ask(f"show me recipe number {n} please")
    his = [m for m in brain.log if m["who"] == "jarvis"]
    shown = [f"{PICTURE}database_search0"]
    assert [m.get("pictures") for m in his] == [None, None, *[shown] * 5]
    assert "pictures" not in brain.log[0]  # what the owner said


def test_the_same_picture_is_shown_once():
    box = PictureBox({"database_search": 1, "database_read": 1})
    lm = FakeLmStudio(
        [
            tool_call("database_search", {"query": "recipes"}, "a"),
            tool_call("database_read", {"file": "db:a.png"}, "b"),
            tool_call("database_search", {"query": "nan's onion soup card"}, "c"),
            {"content": "Here it is, sir."},
        ]
    )
    shown = make_brain(lm, box).ask("show me my recipes").pictures
    assert shown == [f"{PICTURE}database_search0", f"{PICTURE}database_read0"]


def _picture_words(request: dict[str, Any]) -> list[str]:
    return [
        part["text"]
        for m in request["messages"]
        if isinstance(m.get("content"), list)
        for part in m["content"]
        if part.get("type") == "text" and part["text"].startswith("Here is the")
    ]


def test_his_own_photo_is_not_given_as_the_screen():
    """ "Show me my recipes": told "Here is the screen, before you click", a small model tried to zoom in and click."""
    box = PictureBox({"database_search": 1, "desktop_screenshot": 1})
    lm = FakeLmStudio(
        [
            tool_call("database_search", {"query": "recipes"}, "a"),
            {"content": "Nan's onion soup, sir."},
            tool_call("desktop_screenshot", {}, "b"),
            {"content": "Notepad is open."},
        ]
    )
    brain = make_brain(lm, box)
    brain.ask("show me my recipes")
    (words,) = _picture_words(lm.requests[1])
    assert words.startswith("Here is the owner's own picture from database_search")
    assert "He sees it in the chat too" in words
    assert "click" not in words and "screen" not in words.replace("the screen", "", 1)
    brain.ask("what is on my screen?")
    (words,) = _picture_words(lm.requests[-1])
    assert "Before you click" in words
    # The older one shrinks to a line that says how to see it again.
    assert any(
        "database_search shows it again" in str(m.get("content"))
        for m in lm.requests[-1]["messages"]
    )


def test_the_owner_sees_the_pictures_even_when_the_model_cannot():
    box = PictureBox({"database_read": 1})
    lm = FakeLmStudio(
        [
            tool_call("database_read", {"file": "db:Screenshots/a.png"}, "a"),
            {"content": "Here it is."},
        ]
    )
    brain = make_brain(lm, box)
    brain.vision = False
    assert brain.ask("show me that screenshot").pictures == [f"{PICTURE}database_read0"]


@pytest.mark.parametrize("seed", _cases("shown-pictures", 60))
def test_never_more_than_a_few_pictures_and_each_turn_starts_clean(seed: int):
    r = random.Random(seed)
    box = PictureBox(
        {"database_search": r.randint(0, 6), "database_read": r.randint(0, 3)}
    )
    calls = [
        tool_call(
            r.choice(["database_search", "database_read", "web_search"]),
            {"query": "x"},
            f"c{i}",
        )
        for i in range(r.randint(0, 4))
    ]
    lm = FakeLmStudio([*calls, {"content": "Done, sir."}, {"content": "And again."}])
    brain = make_brain(lm, box)
    first = brain.ask("search my database")
    assert len(first.pictures) <= MAX_SHOWN_PICTURES
    assert all(p.startswith("data:image/") for p in first.pictures)
    second = brain.ask("thanks")
    assert second.pictures == []


def test_only_the_database_tools_show_pictures():
    assert SHOWN_TOOLS == ("database_search", "database_read")


# ---------- the background-only web rule ----------
def test_the_autopilot_reads_the_web_in_the_background_only():
    assert "web_search" in RULES and "never open websites" in RULES
    assert "browser_search" not in RULES and "address bar" not in RULES
    assert {"browser_dom_fill", "browser_dom_click"} <= set(
        HANDS
    )  # an older JARVIS's page tools stay fenced
    assert allowed_alone("database_search") and allowed_alone("web_open")


def test_the_database_is_offered_every_time():
    assert "database_search" in ALWAYS_TOOL_PATTERNS


@pytest.mark.parametrize(
    "name",
    ["browser_search", "jarvis_browser_open", "browser_dom_open"],
)
def test_no_orb_guide_sends_jarvis_to_an_old_website_tool(name: str):
    for path in SKILLS.glob("*.md"):
        assert name not in path.read_text(encoding="utf-8"), path.name
    assert name not in RULES


def test_the_orb_guides_open_the_owners_links_on_his_screen():
    """The owner, 2026-12-17: "When I give it links it can open them", "he can open and interact with
    websites that I send or if I tell him to go on the web", "give him the ability to scroll"."""
    text = bundled_skills()
    for needed in (
        "browser_open",
        "browser_scroll",
        "to_text",
        "browser_click",
        "browser_open_yours",
        "never buy or pay",
        "ask first",
        "Never type a password",
    ):
        assert needed in text, needed
    assert "Never open websites on the owner's screen" not in text
    assert "browser_open" not in RULES  # studying alone stays in the background


def test_the_orb_guides_tell_the_website_rule():
    """The owner (2026-12-22): "on Reddit or something else like Reddit like ig or facebook he can click go to
    communities search up stuff but on webpages he can only read unless I tell him he can use the website"."""
    text = " ".join(bundled_skills().split())
    for needed in (
        "On websites you only READ",
        "On Reddit, Instagram, Facebook and the like, and search engines, you also press, type, search and go to "
        "communities",
        '"May I use ikea.com?"',
        'browser_open("words site:ikea.com")',
        "are you a person",
    ):
        assert needed in text, needed


def test_the_orb_guides_name_web_search():
    """The owner: "add a skill called web search it just gathers info for me or itself no test no quiz",
    "make sure he can save notes when on websearch" (JARVIS 3.12.1)."""
    guide = (SKILLS / "06_mouse_and_search.md").read_text(encoding="utf-8")
    for needed in (
        "search_the_web(question)",
        "save_note=true",
        "search_the_web_save()",
        "never a test or quiz",
    ):
        assert needed in guide, needed


def test_the_orb_guides_name_the_new_tools():
    text = bundled_skills()
    for needed in (
        "database_search",
        "web_search",
        "study_video",
        "godot_new_project",
        "obsidian_tidy",
    ):
        assert needed in text, needed
