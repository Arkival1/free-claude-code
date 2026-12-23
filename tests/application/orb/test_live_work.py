"""What the side panel tells the owner: what JARVIS does, what he thinks, and whether he is done or needs him
(docs/superpowers/specs/2026-12-23-side-panel-design.md)."""

import json
import threading

import pytest

from free_claude_code.application.orb.live_work import (
    LiveWork,
    needs_owner,
    plain_step,
)


# ---------- done, or does he need the owner? ----------
@pytest.mark.parametrize(
    ("reply", "said"),
    [
        ("Shall I press Join?", "Shall I press Join?"),
        # Real answers of a small model:
        (
            'The page is open. I see the "Join" button on the right side of the screen. Shall I press it for you?',
            "Shall I press it for you?",
        ),
        ("The owner has confirmed. Shall I press Join now?", "Shall I press Join now?"),
        (
            "I've already opened Google. Shall I continue exploring the search results or save this information?",
            "Shall I continue exploring the search results or save this information?",
        ),
        ("I found three lamps, sir. **Which one do you want?**", None),
        ("Which of these do you want, sir?\n\n1. A red lamp\n2. A blue lamp", None),
        ("Your calendar is empty. When should it start? And for how long?", None),
        ("1. Which colour do you want?\n2. How big should yours be?", None),
        ('"May I use ikea.com?"', None),
        ("Red or blue?", None),
        ("Do you mean the game, or the band?\nI know both.", None),
        (
            "I have two questions:\n- Which colour do you want?\n- How big should yours be?",
            "Which colour do you want? How big should yours be?",
        ),
    ],
)
def test_he_asks_the_owner_something(reply, said):
    state, sentence = needs_owner(reply)
    assert state == "asks"
    assert "?" in sentence and "*" not in sentence
    assert said is None or sentence == said


def test_two_questions_are_both_shown():
    assert needs_owner(
        "Your calendar is empty. When should it start? And for how long?"
    ) == ("asks", "When should it start? And for how long?")


@pytest.mark.parametrize(
    "reply",
    [
        "Reddit wants you to sign in. Please sign in yourself, then tell me when you are done.",
        "The page asks if I am a person. Tick the box yourself, sir, and tell me when it is done.",
        "I can only read on this website, sir. Say “you can use this website” if I may click there.",
        'If you want me to click there, tell me "you can use this website".',
        "Tell me which one you want.",
        "Let me know which lamp I should open.",
        "I need your permission to post this.",
        "I still need more details about the song.",
        "You need to log in first.",
        "Only you can press Buy, sir.",
        "I am waiting for your answer.",
        # Real answers of a small model, about "the owner":
        'I can only read the page on example.com, not interact with it. I need the owner to say "May I use example.com?" first.',
        "The owner needs to decide whether to press the Join button.",
        "Before proceeding, I'll ask the owner if they wish to join or if they'd like to explore the post instead.",
        "The basket is ready. Please confirm the size.",
        "Choose one and I will open it.",
    ],
)
def test_he_needs_the_owner_to_do_or_say_something(reply):
    state, sentence = needs_owner(reply)
    assert state == "needs" and sentence and sentence in reply


def test_the_first_thing_he_needs_is_shown():
    assert needs_owner("Sign in there yourself, sir. Tell me when you are done.") == (
        "needs",
        "Sign in there yourself, sir.",
    )


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "Done, sir.",
        "Your browser is open on YouTube.",
        "I saved it in your notes. Is there anything else I can help you with, sir?",
        "Reddit is open. What would you like me to do next?",
        "All done! Anything else?",
        "How can I help you today?",
        "I wrote the note. Let me know if you need anything else.",
        "The lamp costs £12. Let me know if you want more details!",
        "Saved. If you want to change it, just let me know.",
        "Feel free to ask me anything.",
        "Tell me if you want more.",
        "The page is open. Tell me when you need more help.",
        # A question he only read or talks about:
        "What is a black hole? It is a place in space where nothing gets out.",
        'The page now shows a link to "How do I make a tilemap?".',
        'The first post is called "How do I make a tilemap?"',
        "The newest posts:\n- What is the best lamp?\n- Is Godot good for 3D?\nThe first one has 200 comments.",
        "The page asks visitors: “Are you 18?” I went back, sir.",
        "This is what people ask most:\n- How do you bake bread?\n- Why do you need yeast?",
        "Two answers to your questions:\n- Do you need a permit?\n- Yes, above two metres.",
        "> Which lamp do you want?\nThat is what the shop says.",
        # Only how something is done:
        "To bake it, you need to add two eggs and stir.",
        "You have three new messages, sir.",
        "Ohm's law says that the current is the voltage divided by the resistance.",
        "The owner's notes are up to date.",
    ],
)
def test_he_is_simply_done(reply):
    assert needs_owner(reply) == ("", "")


def test_a_very_long_question_is_cut():
    state, sentence = needs_owner("Do you want " + "very " * 200 + "much?")
    assert state == "asks" and len(sentence) <= 300


# ---------- what he does, in plain words ----------
@pytest.mark.parametrize(
    ("tool", "arguments", "words"),
    [
        ("web_search", {"query": "red  lamp"}, "Searching the web for “red lamp”"),
        (
            "jarvis-clean-v3__web_search",
            {"query": "red lamp"},
            "Searching the web for “red lamp”",
        ),
        (
            "browser_open_yours",
            {"address": "https://www.reddit.com/r/godot/"},
            "Opening reddit.com/r/godot in your browser",
        ),
        ("browser_open_yours", {}, "Opening your browser"),
        ("browser_open", {"address_or_search": "red lamp"}, "Opening “red lamp”"),
        ("browser_open", {"address_or_search": "Mr. Bean"}, "Opening “Mr. Bean”"),
        ("desktop_screenshot", {}, "Looking at your screen"),
        ("desktop_click_named", {"name": "Join"}, "Clicking “Join”"),
        (
            "desktop_type_into",
            {"name": "Search", "text": "lamp"},
            "Typing “lamp” into “Search”",
        ),
        ("desktop_type_into", {"text": "lamp"}, "Typing “lamp”"),
        ("memory_recall", {"query": "lamp"}, "Looking in your notes for “lamp”"),
        ("load_tools", {"names": ["a"]}, "Picking the right tools"),
        # One that has no words of its own is still readable.
        ("godot_new_project", {"name": "Tower"}, "Working on the Godot project"),
        ("site_check", {"site": "shop"}, "Working on the website “shop”"),
        ("some_new_tool", {"x": 1}, "Using some new tool"),
        ("", {}, "Using a tool"),
    ],
)
def test_what_he_does_in_plain_words(tool, arguments, words):
    assert plain_step(tool, arguments) == words


@pytest.mark.parametrize("value", [None, 7, ["a"], {"a": 1}, "", "   "])
def test_odd_arguments_never_break_the_words(value):
    words = plain_step("web_search", {"query": value})
    assert words.startswith("Searching the web") and "None" not in words


def test_long_words_are_cut():
    words = plain_step("web_search", {"query": "lamp " * 80})
    assert len(words) < 100 and words.endswith("…”")


def test_every_tool_of_jarvis_has_words_without_blanks_left_in():
    from free_claude_code.application.orb.live_work import STEP_WORDS

    for tool in STEP_WORDS:
        for arguments in ({}, {"anything": "x"}):
            words = plain_step(tool, arguments)
            assert words[0].isupper() and "{" not in words and "“”" not in words
            assert words == words.strip() and "  " not in words


# ---------- the steps of the answer being made ----------
class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        self.now += 1
        return self.now


def test_before_the_first_message_he_is_ready():
    snap = LiveWork(Clock()).snapshot()
    assert snap["state"] == "ready" and snap["steps"] == [] and snap["now"] == ""


def test_his_steps_with_the_thought_before_each():
    work = LiveWork(Clock())
    work.begins("open reddit")
    assert work.snapshot()["now"] == "Reading your message"
    work.step()
    work.hears("The owner wants", "")
    snap = work.snapshot()
    assert snap["state"] == "working" and snap["text"] == "open reddit"
    assert snap["now"] == "Thinking"
    assert snap["steps"][-1]["thought"] == "The owner wants"
    work.hears("The owner wants Reddit.", "")
    work.does("browser_open_yours", {"address": "reddit.com"})
    snap = work.snapshot()
    assert snap["now"] == "Opening reddit.com in your browser"
    work.did("")
    work.step()
    assert work.snapshot()["now"] == "Reading what came of it"
    work.hears("", "Reddit is")
    assert work.snapshot()["now"] == "Writing his answer"
    assert work.snapshot()["steps"][-1]["said"] == "Reddit is"
    work.ends("done")
    snap = work.snapshot()
    assert snap["state"] == "done" and snap["now"] == ""
    assert [s["thought"] for s in snap["steps"]] == ["The owner wants Reddit.", ""]
    assert snap["steps"][0]["did"] == [
        {"what": "Opening reddit.com in your browser", "ok": True, "why": ""}
    ]
    assert snap["started"] < snap["steps"][0]["at"] < snap["ended"]


def test_something_that_did_not_work_says_why():
    work = LiveWork(Clock())
    work.begins("click join")
    work.step()
    work.does("desktop_click_named", {"name": "Join"})
    work.did("The JARVIS Orb is in front.  " + "x" * 900)
    did = work.snapshot()["steps"][0]["did"][0]
    assert did["ok"] is False and did["why"].startswith("The JARVIS Orb is in front. x")
    assert len(did["why"]) <= 240


def test_while_a_tool_runs_it_is_not_yet_good_or_bad():
    work = LiveWork(Clock())
    work.begins("look")
    work.step()
    work.does("desktop_screenshot", {})
    before = work.snapshot()
    work.did("")
    assert (
        before["steps"][0]["did"][0]["ok"] is None
    )  # what the page got stays as it was
    assert work.snapshot()["steps"][0]["did"][0]["ok"] is True


@pytest.mark.parametrize(
    ("tool", "clicked", "before", "after"),
    [
        (
            "jarvis-clean-v3__browser_click",
            "r/lamps",
            "Clicking on the page",
            "Clicking “r/lamps” on the page",
        ),
        ("web_click", "Pricing", "Following a link", "Following the link “Pricing”"),
        ("browser_click", None, "Clicking on the page", "Clicking on the page"),
        ("browser_click", {"x": 1}, "Clicking on the page", "Clicking on the page"),
        ("desktop_click", "x", "Clicking on your screen", "Clicking on your screen"),
    ],
)
def test_what_he_clicked_is_told_too(tool, clicked, before, after):
    """He clicks by number; what stands there comes with the answer of the tool."""
    work = LiveWork(Clock())
    work.begins("find the lamps")
    work.step()
    work.does(tool, {"number": 7})
    assert work.snapshot()["steps"][0]["did"][0]["what"] == before
    work.did("", clicked)
    assert work.snapshot()["steps"][0]["did"][0]["what"] == after


def test_nothing_breaks_before_his_first_step():
    work = LiveWork(Clock())
    work.hears("a thought", "")
    work.does("web_search", {})
    work.did("no internet")
    assert work.snapshot()["steps"] == []


def test_an_empty_piece_is_no_thought_yet():
    work = LiveWork(Clock())
    work.begins("x")
    work.step()
    work.hears("", "")
    assert work.snapshot()["now"] == "Reading your message"


def test_the_next_message_starts_afresh():
    work = LiveWork(Clock())
    work.begins("one")
    work.step()
    work.hears("thought", "")
    work.ends("needs", "Please sign in.")
    assert work.snapshot()["asks"] == "Please sign in."
    work.begins("two")
    snap = work.snapshot()
    assert snap["state"] == "working" and snap["asks"] == "" and snap["steps"] == []
    assert snap["ended"] is None and snap["text"] == "two"


def test_a_long_thought_shows_its_end_while_he_has_it_and_stays_small_after():
    work = LiveWork(Clock())
    work.begins("think")
    work.step()
    work.hears("start " + "x " * 9000 + "end", "")
    live = work.snapshot()["steps"][0]["thought"]
    assert live.endswith("end") and len(live) <= 4001 and live.startswith("…")
    work.step()
    old = work.snapshot()["steps"][0]["thought"]
    assert old.startswith("start x") and old.endswith("…") and len(old) <= 1201
    work.hears("start " + "x " * 9000 + "end", "")
    work.ends("done")
    assert work.snapshot()["steps"][1]["thought"] == old


def test_a_long_answer_goes_on_growing_while_he_writes_it():
    work = LiveWork(Clock())
    work.begins("write it all down")
    work.step()
    work.hears("", "start " + "x " * 9000 + "end")
    live = work.snapshot()["steps"][0]["said"]
    assert live.endswith("end") and len(live) <= 4001 and live.startswith("…")


def test_very_many_steps_stay_small():
    work = LiveWork(Clock())
    work.begins("long")
    for n in range(300):
        work.step()
        work.hears("thought " * 400, "")
        work.does("web_search", {"query": f"{n}"})
        work.did("")
    snap = work.snapshot()
    assert len(snap["steps"]) == 40 and snap["count"] == 300
    assert snap["steps"][-1]["did"][0]["what"] == "Searching the web for “299”"
    assert len(json.dumps(snap)) < 80_000
    kept = work.kept()  # the newest 20
    assert len(kept) == 20 and kept[-1]["did"] == snap["steps"][-1]["did"]


def test_what_the_chat_keeps_of_it():
    """Under an answer: "What he did and thought". Steps in which nothing happened are left out."""
    work = LiveWork(Clock())
    work.begins("x")
    work.step()
    work.hears("Look first.", "")
    work.does("desktop_screenshot", {})
    work.did("")
    work.step()
    work.step()
    work.hears("I see it.", "Your screen shows Godot, sir.")
    work.ends("done")
    kept = work.kept()
    assert [s["thought"] for s in kept] == ["Look first.", "I see it."]
    assert kept[1]["said"] == ""  # that is the answer itself: it stands above it
    assert kept[0]["did"][0]["what"] == "Looking at your screen"
    json.dumps(kept)


def test_a_line_of_its_own_for_side_jobs():
    work = LiveWork(Clock())
    work.begins("x")
    work.busy_with("Looking in your notes")
    assert work.snapshot()["now"] == "Looking in your notes"


def test_reading_it_while_he_works_never_breaks():
    work = LiveWork()
    work.begins("x")
    problems: list[Exception] = []
    stop = threading.Event()

    def read() -> None:
        while not stop.is_set():
            try:
                json.dumps(work.snapshot())
            except Exception as exc:
                problems.append(exc)
                return

    readers = [threading.Thread(target=read) for _ in range(3)]
    for reader in readers:
        reader.start()
    for n in range(3000):
        work.step()
        work.hears(f"thought {n}", f"word {n}")
        work.does("web_search", {"query": str(n)})
        work.did("no" * (n % 2))
    stop.set()
    for reader in readers:
        reader.join()
    assert not problems
