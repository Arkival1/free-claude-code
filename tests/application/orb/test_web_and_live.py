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
from free_claude_code.application.orb.brain import OLD_SCREEN, may_repeat
from free_claude_code.application.orb.owner_words import (
    ASK_WORDS,
    approves_risky,
    grant_key,
    has_link,
    links_in,
    same_page,
    wants_own_browser,
)
from free_claude_code.application.orb.servers import choice_path, load_choice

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


def test_the_owners_own_spellings_of_yes_count() -> None:
    # He writes "yeas build it", "yea": JARVIS asked him again.
    ask = "Shall I delete Cafe website colours and its notes?"
    for said in ("yea", "yeas", "Yeas delete it", "yess", "yeh", "ye", "yh do it"):
        assert approves_risky(said, ask), said
    for said in ("yeas but wait", "yesterday's one?", "year 2", "yell", "yea no"):
        assert not approves_risky(said, ask), said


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


def test_the_owners_link_opens_on_his_screen_not_in_the_background() -> None:
    """The real chat on Magnitude: "Open <link> and scroll down" went to web_open (background). The
    owner: "When I give it links it can open them". 6.15: the background readers stay offered (the
    tool list never changes, so nothing is reread); the note says to open his link on his screen,
    and reading it in the background is refused (the next test)."""
    model = Model()
    jarvis = FakeJarvis([*JARVIS_312, "website_read", "web_click", "web_search"])
    make(model, jarvis).ask("Open https://peps.python.org/pep-0008/ and scroll down")
    offered = {t["function"]["name"] for t in model.requests[0]["tools"]}
    assert "browser_open" in offered
    sent = model.requests[0]["messages"][-1]["content"]
    assert "The owner sent a link: open it with browser_open, on his screen." in sent


def test_reading_the_owners_link_in_the_background_is_turned_round() -> None:
    model = Model(
        [
            call("web_open", {"address_or_search": "https://peps.python.org/pep-0008"}),
            call("website_read", {"url": "peps.python.org/pep-0008/"}),
            {"content": "Opened."},
        ]
    )
    jarvis = FakeJarvis([*JARVIS_312, "website_read"])
    brain = make(model, jarvis)
    brain.ask("Open https://peps.python.org/pep-0008/ and scroll down")
    assert not [n for n, _ in jarvis.calls if n in ("web_open", "website_read")]
    answers = [m["content"] for m in brain.history if m.get("role") == "tool"]
    assert len(answers) == 2
    assert all("NOT RUN" in a and "browser_open" in a for a in answers)


def test_other_pages_and_other_turns_still_read_in_the_background() -> None:
    model = Model(
        [
            call("website_read", {"url": "https://docs.python.org/3/"}),
            {"content": "Read it."},
            call("web_open", {"address_or_search": "python style guide"}),
            {"content": "Found it."},
        ]
    )
    jarvis = FakeJarvis([*JARVIS_312, "website_read"])
    brain = make(model, jarvis)
    brain.ask("Open https://peps.python.org/pep-0008/ and compare it with the docs")
    brain.ask("now open the python style guide on the web, in the background")
    assert [n for n, _ in jarvis.calls if n in ("web_open", "website_read")] == [
        "website_read",
        "web_open",
    ]
    offered = {t["function"]["name"] for t in model.requests[-1]["tools"]}
    assert (
        "web_open" in offered
    )  # no link in that message: the background tools are back


def test_the_refusal_names_the_link_that_was_tried() -> None:
    model = Model(
        [
            call("website_read", {"url": "https://www.godotengine.org/download#linux"}),
            {"content": "Opening it."},
        ]
    )
    brain = make(model, FakeJarvis([*JARVIS_312, "website_read"]))
    brain.ask(
        "compare https://peps.python.org/pep-0008/ with https://godotengine.org/download/"
    )
    answer = next(m["content"] for m in brain.history if m.get("role") == "tool")
    assert 'browser_open("https://godotengine.org/download/")' in answer


@pytest.mark.parametrize(
    "text,links",
    [
        (
            "Open https://peps.python.org/pep-0008/.",
            ["https://peps.python.org/pep-0008/"],
        ),
        ("see (https://a.io/x) and www.b.org!", ["https://a.io/x", "www.b.org"]),
        ("no link here, just words.", []),
        ('"https://c.dev/q?a=1"', ["https://c.dev/q?a=1"]),
    ],
)
def test_links_in_the_owners_message(text: str, links: list[str]) -> None:
    assert links_in(text) == links


@pytest.mark.parametrize(
    "address,same",
    [
        ("https://peps.python.org/pep-0008/", True),
        ("http://peps.python.org/pep-0008", True),
        ("peps.python.org/pep-0008/#indentation", True),
        ("https://www.peps.python.org/pep-0008", True),
        ("HTTPS://PEPS.PYTHON.ORG/PEP-0008/", True),
        ("https://peps.python.org/pep-0009/", False),
        ("https://peps.python.org/", False),
        ("python style guide", False),
        ("", False),
    ],
)
def test_the_same_page_whatever_way_it_is_written(address: str, same: bool) -> None:
    assert same_page(address, ["https://peps.python.org/pep-0008/"]) is same


def test_a_plain_link_opens_in_his_own_window_not_the_owners_browser() -> None:
    """The real chat on Magnitude: "Open <link> and scroll down" went to browser_open_yours. The
    design: his own window first; the owner's browser only when the owner asks for it."""
    model = Model()
    make(model, FakeJarvis()).ask(
        "Open https://peps.python.org/pep-0008/ and scroll down"
    )
    offered = {t["function"]["name"] for t in model.requests[0]["tools"]}
    assert "browser_open" in offered and "browser_open_yours" not in offered


def test_the_owners_browser_is_offered_when_he_asks_for_it() -> None:
    model = Model()
    make(model, FakeJarvis()).ask("open https://mail.example.com in my browser")
    offered = {t["function"]["name"] for t in model.requests[0]["tools"]}
    assert "browser_open_yours" in offered


@pytest.mark.parametrize(
    "text,wanted",
    [
        ("open it in my browser", True),
        ("When I give it links it can open them on my browser", True),
        ("use my Chrome for this", True),
        ("open my edge and go to youtube", True),
        ("it needs me logged in", True),
        ("the site where I'm signed in", True),
        ("check my account page on https://x.io", True),
        ("Open https://peps.python.org/pep-0008/ and scroll down", False),
        ("go on the web and find godot tilemaps", False),
        ("what's my name", False),
        ("browser games for kids", False),
    ],
)
def test_wants_own_browser(text: str, wanted: bool) -> None:
    assert wants_own_browser(text) is wanted


def test_an_older_jarvis_keeps_reading_links_in_the_background() -> None:
    model = Model(
        [
            call(
                "web_open", {"address_or_search": "https://peps.python.org/pep-0008/"}
            ),
            {"content": "Read it."},
        ]
    )
    jarvis = FakeJarvis(["web_open", "memory_offload"])  # no browser_open: JARVIS 3.11
    make(model, jarvis).ask("Open https://peps.python.org/pep-0008/")
    assert [n for n, _ in jarvis.calls] == ["web_open"]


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
    fresh = {"live_view": True, "owner_browser": True, "web_sites": []}
    assert first.web_settings() == fresh
    assert first.set_web(live_view=False) == {**fresh, "live_view": False}
    # The websites he may always use: JARVIS reads them from the same file.
    sites = first.set_web(web_sites=["https://www.ikea.com/gb", "two words"])
    assert sites["web_sites"] == ["ikea.com"]
    choice = load_choice()
    assert choice is not None and choice.live_view is False
    saved = json.loads(choice_path().read_text(encoding="utf-8"))
    assert saved["web_sites"] == ["ikea.com"]
    again = studio()
    kept = {"live_view": False, "owner_browser": True, "web_sites": ["ikea.com"]}
    assert again.web_settings() == kept
    assert again.brain().live_view is False
    assert again.brain().web_sites == ["ikea.com"]
    assert again.status()["live_view"] is False
    again.set_web(live_view=True)  # the other switches leave the list alone
    assert again.web_settings()["web_sites"] == ["ikea.com"]
    assert again.set_web(web_sites=[])["web_sites"] == []
    assert studio().web_settings()["web_sites"] == []


def test_scrolling_down_again_and_again_is_not_a_loop() -> None:
    """The owner: "the last time I used him he didn't scroll". Each scroll moves the page on."""
    model = Model(
        [
            call("browser_scroll", {"direction": "down", "pages": 1}),
            call("browser_scroll", {"direction": "down", "pages": 1}),
            call("browser_scroll", {"direction": "down", "pages": 1}),
            {"content": "Found it: 79 characters."},
        ]
    )
    jarvis = FakeJarvis()
    make(model, jarvis).ask("scroll down until you find the line length")
    assert [n for n, _ in jarvis.calls].count("browser_scroll") == 3


@pytest.mark.parametrize(
    "name,repeats",
    [
        ("browser_scroll", True),
        ("jarvis__desktop_scroll_image", True),
        ("browser_look", True),
        ("site_look", True),
        ("desktop_screenshot", True),
        ("job_status", True),
        ("weather_lookup", False),  # "look" only as a whole word
        ("browser_click", False),
        ("web_open", False),
    ],
)
def test_which_calls_may_repeat(name: str, repeats: bool) -> None:
    assert may_repeat(name) is repeats


@pytest.mark.parametrize(
    "name,key,repeats",
    [
        ("browser_key", "PageDown", True),
        ("jarvis__browser_key", "Page Down", True),
        ("browser_key", "Tab", True),
        ("browser_key", "ArrowRight", True),
        ("desktop_hotkey", "page_down", True),
        ("desktop_hotkey", "next_field", True),
        ("desktop_hotkey", "back", True),
        ("desktop_hotkey", "zoom_in", True),
        ("desktop_press", "right", True),
        ("browser_key", "Enter", False),  # it may send
        ("desktop_hotkey", "enter", False),
        ("desktop_hotkey", "paste", False),
        ("desktop_press", "space", False),
        ("desktop_type_text", "back", False),  # his words, no key
        ("desktop_click_named", "back", False),
    ],
)
def test_keys_that_move_on_may_be_pressed_again(
    name: str, key: str, repeats: bool
) -> None:
    """Two boxes further, three pages down, back twice."""
    assert may_repeat(name, json.dumps({"name": key})) is repeats
    model = Model([call(name, {"name": key})] * 3 + [{"content": "Done."}])
    jarvis = FakeJarvis([*JARVIS_312, name])
    make(model, jarvis).ask("three times please")
    assert len([n for n, _ in jarvis.calls if n == name]) == (3 if repeats else 1)


def test_the_same_click_again_and_again_is_still_stopped() -> None:
    model = Model(
        [call("browser_click", {"number": 4}) for _ in range(4)]
        + [{"content": "It did not work."}]
    )
    jarvis = FakeJarvis()
    make(model, jarvis).ask("press it")
    assert [n for n, _ in jarvis.calls].count("browser_click") == 1


# ---------------------------------------------------------------- Live view

OWNER_PIC = "data:image/jpeg;base64,T1dORVI="
PIC1 = "data:image/jpeg;base64,UElDMQ=="
PIC2 = "data:image/jpeg;base64,UElDMg=="
PIC3 = "data:image/jpeg;base64,UElDMw=="


def pictures(request: dict[str, Any]) -> list[str]:
    return [
        part["image_url"]["url"]
        for m in request["messages"]
        if isinstance(m.get("content"), list)
        for part in m["content"]
        if isinstance(part, dict) and part.get("type") == "image_url"
    ]


def live_calls(jarvis: FakeJarvis) -> list[dict[str, Any]]:
    return [a for n, a in jarvis.calls if n == "desktop_screen_live"]


def test_live_view_sends_a_picture_with_the_owners_message() -> None:
    model, jarvis = Model(), FakeJarvis(screen=[PIC1])
    make(model, jarvis).ask("what am I doing wrong here?")
    assert pictures(model.requests[0]) == [PIC1]
    assert live_calls(jarvis)[0] == {
        "force": True
    }  # no picture yet in the talk: always one


def test_live_view_sends_a_new_picture_after_a_step_only_when_the_screen_changed() -> (
    None
):
    model = Model(
        [
            call("web_open", {"address_or_search": "godot"}),
            call("web_open", {"address_or_search": "godot signals"}),
            {"content": "Done."},
        ]
    )
    jarvis = FakeJarvis(
        screen=[PIC1, None, PIC2]
    )  # start, unchanged after step 1, changed after step 2
    make(model, jarvis).ask("look up godot signals while I work")
    assert [pictures(r) for r in model.requests] == [[PIC1], [PIC1], [PIC2]]
    assert live_calls(jarvis) == [{"force": True}, {"force": False}, {"force": False}]


def test_only_the_newest_live_picture_stays() -> None:
    model = Model(
        [
            call("web_open", {"address_or_search": "godot"}),
            call("web_open", {"address_or_search": "godot signals"}),
            {"content": "Done."},
        ]
    )
    jarvis = FakeJarvis(screen=[PIC1, PIC2, PIC3])
    make(model, jarvis).ask("watch me work")
    last = model.requests[-1]["messages"]
    assert pictures(model.requests[-1]) == [PIC3]
    old = [m["content"] for m in last if m.get("content") == OLD_SCREEN]
    assert len(old) == 2  # the two older live pictures shrank to the short note
    assert not any(
        "live view" in str(m.get("content"))
        for m in last
        if m.get("content") == OLD_SCREEN
    )


def test_live_view_off_sends_none() -> None:
    model, jarvis = Model(), FakeJarvis(screen=[PIC1])
    brain = make(model, jarvis)
    brain.live_view = False
    brain.ask("hi")
    assert live_calls(jarvis) == [] and pictures(model.requests[0]) == []


def test_owner_pictures_win_over_live_view() -> None:
    model, jarvis = Model(), FakeJarvis(screen=[PIC1])
    make(model, jarvis).ask("what do you think?", images=[OWNER_PIC])
    assert pictures(model.requests[0]) == [OWNER_PIC]
    assert live_calls(jarvis) == []


def test_owner_picture_is_kept_through_the_steps_of_that_answer() -> None:
    model = Model(
        [
            call("web_open", {"address_or_search": "godot tilemap"}),
            {"content": "That's a TileMap layer."},
        ]
    )
    jarvis = FakeJarvis(screen=[PIC1, PIC2])
    make(model, jarvis).ask("what is this?", images=[OWNER_PIC])
    assert [pictures(r) for r in model.requests] == [[OWNER_PIC], [OWNER_PIC]]
    assert live_calls(jarvis) == []  # his picture is the one being asked about


def test_live_view_comes_back_on_the_next_message() -> None:
    model = Model([{"content": "A TileMap."}, {"content": "Yes."}])
    jarvis = FakeJarvis(screen=[PIC1])
    brain = make(model, jarvis)
    brain.ask("what is this?", images=[OWNER_PIC])
    brain.ask("and is my screen ok?")
    assert pictures(model.requests[1]) == [PIC1]


def test_a_model_that_cannot_see_gets_no_live_pictures() -> None:
    model, jarvis = Model(), FakeJarvis(screen=[PIC1])
    brain = make(model, jarvis)
    brain.vision = False
    brain.ask("hi")
    assert live_calls(jarvis) == [] and pictures(model.requests[0]) == []


def test_a_step_that_brought_its_own_picture_takes_no_live_one() -> None:
    class PictureTools(FakeJarvis):
        def call_rich(
            self, name: str, arguments: Mapping[str, Any]
        ) -> tuple[str, list[str]]:
            if name == "browser_open":
                self.calls.append((name, dict(arguments)))
                return json.dumps({"ok": True}), [PIC2]
            return super().call_rich(name, arguments)

    model = Model(
        [
            call("browser_open", {"address_or_search": "https://godotengine.org"}),
            {"content": "There."},
        ]
    )
    jarvis = PictureTools(screen=[PIC1, PIC1])
    make(model, jarvis).ask("open https://godotengine.org")
    assert (
        len(live_calls(jarvis)) == 1
    )  # only at the start: his window's picture is the live one
    assert pictures(model.requests[1]) == [PIC2]


def test_live_view_never_reaches_the_advisor() -> None:
    asked: list[str] = []
    model = Model(
        [
            call("ask_advisor", {"question": "is this Godot code right?"}),
            {"content": "Ok."},
        ]
    )
    brain = make(model, FakeJarvis(screen=[PIC1, PIC1]))
    brain.advise_fn = lambda question: asked.append(question) or "Looks fine."
    brain.ask("check my code")
    assert asked and all("data:image" not in q for q in asked)


@pytest.mark.parametrize(
    "asked,said,counts",
    [
        # As a real small model asked it, and the owner's own ways to say yes to that.
        (
            'I see the "Join" button on the right. Shall I press it for you?',
            "join it",
            True,
        ),
        (
            'I see the "Join" button on the right. Shall I press it for you?',
            "yes",
            True,
        ),
        (
            'The "Join" button is clearly visible, below the "How do I make a tilemap?" link. '
            "It appears to be the primary call to action on this page.\n\n"
            "Shall I press that button for you?",
            "yes",
            True,
        ),
        ("There is a Join button. It is grey. Shall I click on it?", "yes", True),
        ("I see Follow. Shall I press the button?", "yes", True),
        ("There is a Follow button. Do you want me to do that?", "ok", True),
        ('I see a "Like" button. Shall I press it?', "yes", True),
        ("Shall I follow them?", "follow them", True),
        ("Shall I join r/godot?", "Join it please", True),
        ("Shall I press Delete?", "delete that", True),
        ("Shall I press Upvote?", "ok upvote it", True),
        ("Shall I press Like?", "like it", True),
        ("Shall I press Report?", "report him", True),
        ("Shall I press Subscribe?", "subscribe to them", True),
        ("Shall I press Send?", "click it", True),
        # Not a yes to it.
        ("Shall I press Delete?", "join it", False),
        ("Would you like me to press Delete?", "like it", False),
        ("I can't share it here. Shall I press Delete?", "share it", False),
        ("There is a Join button. Shall I read you the rules first?", "yes", False),
        ("Shall I press Delete?", "share it", False),
        ("Shall I press Post?", "like it", False),
        ("Shall I press Leave?", "leave it", False),
        (
            "I joined r/godot. The page has a list. Shall I open it for you?",
            "yes",
            False,
        ),
        ("I joined it. There is a link to the rules. Shall I press it?", "yes", False),
        (
            "The Join button is grey. Next is a tab. Shall I click on that?",
            "yes",
            False,
        ),
        ("There is a Join button. I can sum it up. Shall I do that?", "yes", False),
        ("Shall I press Delete?", "leave it", False),
        ("Shall I press Post?", "like it, but make it shorter", False),
        ("Shall I press Join?", "don't join it", False),
        ("Shall I join r/godot?", "join them both in one picture", False),
        ("Shall I press Post?", "post ideas for tomorrow", False),
        ("I see a Join button.", "join it", False),  # an order is no yes to a question
    ],
)
def test_ways_to_say_yes_to_pressing(asked: str, said: str, counts: bool) -> None:
    assert approves_risky(said, asked) is counts


# Buttons JARVIS asks about first (his owner_rules.py), besides the everyday ones.
ALSO_ASKED = [
    "Leave",
    "Leave community",
    "Leave r/godot",
    "Joined",
    "Quote",
    "Mute u/spam",
    "Unmute @sam",
    "Accept",
    "Accept invite",
    "Confirm",
    "Confirm booking",
    "Log out",
    "Logout",
    "Sign out",
    "sign-in",
    "Unblock",
    "Unfriend",
    "Unsubscribe",
    "Remove",
    "Remove follower",
    "Submit",
    "Invite",
    "Request to join",
    "Send_message",
    "Add as friend",
    "Approve",
    "Reserve",
    "Give Award",
    "Restrict",
    "Ban",
    "Endorse",
    "Deactivate",
    "Requested",
    "Going",
    "Interested",
    "Love",
    "Care",
    "Haha",
    "Wow",
    "Sad",
    "Angry",
    "Book",
    "Book now",
    "Easy apply",
    "Apply now",
    "Shut down",
    "Restart",
    "Update and restart",
    "Empty Recycle Bin",
]


@pytest.mark.parametrize("button", ALSO_ASKED)
def test_a_yes_to_every_button_he_asks_about(button: str) -> None:
    """Also when he asks before he tries: then no tool of his has said yet what to ask."""
    for asked in (
        f"Shall I press {button}?",
        f'I see the "{button}" button. Shall I press it?',
    ):
        assert approves_risky("yes", asked), asked
        assert not approves_risky("yes", asked.replace("?", ".")), asked


@pytest.mark.parametrize(
    "asked,counts",
    [
        ("Shall I leave r/godot?", True),
        ("Do you want me to leave the community?", True),
        ("Shall I mute him?", True),
        ("Shall I accept the friend request?", True),
        ("Shall I log you out?", True),
        ("Shall I submit the form?", True),
        ("Shall I restart your PC?", True),
        ("Shall I shut the computer down?", True),
        ("Shall I empty the Recycle Bin?", True),
        ("Shall I restart the game?", False),
        ("Would you love to see more?", False),
        ("Shall I click on the one about going to Rome?", False),
        ("Shall I press Back, or are you interested in this one?", False),
        ("Shall I leave it at that?", False),
        ("Shall I leave the page open?", False),
        ("Shall I mute the video?", False),
        ("Shall I accept only the necessary cookies?", False),
        ("Shall I press Next?", False),
        ("Would you like a button there?", False),
        ("Would you like the red button bigger? I can do it.", False),
        ("Shall I remove the line from your note?", False),
        ("I left the group. Shall I press on with the list?", False),
    ],
)
def test_a_yes_in_other_words(asked: str, counts: bool) -> None:
    assert approves_risky("yes", asked) is counts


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
