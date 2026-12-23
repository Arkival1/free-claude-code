"""The side panel: the chat, what JARVIS does and thinks, and whether he is done or needs the owner, in a window that
stays on top (docs/superpowers/specs/2026-12-23-side-panel-design.md).

The page and the panel are the real ones; the test says what the server answers.
"""

import time

import pytest
from playwright.sync_api import BrowserContext, Page, expect

from .orb_support import done, job, stage, step

__all__ = ["stage"]


def panels(context: BrowserContext) -> list[Page]:
    return [p for p in context.pages if p.url == "about:blank"]


def test_he_sees_what_jarvis_does_and_thinks_while_he_works(stage):
    side = stage.opens("open reddit")
    stage.works(
        step("The owner wants Reddit.", did=[done("Opening reddit.com")]),
        step("I see the front page. Now"),
    )
    word = side.locator("#sideWord")
    expect(word).to_have_text("Working")
    expect(side.locator("#sideTime")).to_contain_text("1:1")
    expect(side.locator("#sideTime")).to_contain_text("step 2")
    chat = side.locator("#sideLog")
    expect(chat).to_contain_text("open reddit")
    expect(chat).to_contain_text("The owner wants Reddit.")
    expect(chat).to_contain_text("Opening reddit.com")
    expect(chat).to_contain_text("I see the front page. Now")
    # Word by word.
    stage.works(
        step("The owner wants Reddit.", did=[done("Opening reddit.com")]),
        step("I see the front page. Now I look for the search box."),
    )
    expect(chat).to_contain_text("Now I look for the search box.")


@pytest.mark.parametrize(
    ("state", "word", "asks", "shown"),
    [
        ("done", "Done", "", None),
        ("asks", "He asks you something", "Which lamp do you want?", None),
        ("needs", "He needs you", "Please sign in yourself.", None),
        ("unfinished", "Not finished", "", "go on"),
        ("stopped", "Stopped", "", None),
        ("problem", "Something went wrong", "Could not reach Magnitude", None),
    ],
)
def test_done_or_needs_him_is_plain_to_see(stage, state, word, asks, shown):
    side = stage.opens()
    stage.works(step("Hm"))
    expect(side.locator("#sideWord")).to_have_text("Working")
    working = side.locator("header").evaluate(
        "e => getComputedStyle(e).backgroundColor"
    )
    stage.ends(state, "This is his answer.", asks)
    expect(side.locator("#sideWord")).to_have_text(word)
    expect(side.locator("#sideTime")).to_contain_text("took 6:12")
    expect(side.locator("#sideLog")).to_contain_text("This is his answer.")
    now = side.locator("header").evaluate("e => getComputedStyle(e).backgroundColor")
    assert now != working
    line = side.locator("#sideAsk")
    if asks or shown:
        expect(line).to_contain_text(asks or shown)
    else:
        expect(line).to_be_hidden()
    expect(side.locator("#sideStop")).to_be_hidden()


def test_done_and_needs_him_never_look_the_same(stage):
    side = stage.opens()
    stage.ends("done", "Yes, sir.")
    colours = {}
    for state in ("working", "done", "needs", "stopped", "problem"):
        stage.live = {**stage.live, "state": state, "started": time.time()}
        expect(side.locator("body")).to_have_attribute("data-state", state)
        colours[state] = side.locator("header").evaluate(
            "e => getComputedStyle(e).backgroundColor"
        )
    assert len(set(colours.values())) == 5, colours


def test_it_flashes_when_he_is_done_but_not_when_it_just_opened(stage):
    side = stage.opens()
    body = side.locator("body")
    expect(body).to_have_attribute("data-state", "working")
    expect(body).not_to_have_class("new")
    stage.ends("done", "Yes, sir.")
    expect(body).to_have_class("new")
    side.close()
    with stage.page.context.expect_page() as found:
        stage.page.locator("#sideBtn").click()
    body = found.value.locator("body")
    expect(body).to_have_attribute("data-state", "done")
    expect(body).not_to_have_class("new")


def test_its_window_has_the_name_of_the_orb(stage):
    """JARVIS knows the panel by it. Edge and Chrome give it the Orb's name anyway, Opera takes the page's own."""
    assert stage.opens().title() == stage.page.title() == "JARVIS Orb"


def test_open_the_orb(stage):
    side = stage.opens()
    stage.page.evaluate("() => { window.focus = () => { window.up = true; }; }")
    side.get_by_role("button", name="Open the Orb").click()
    assert stage.page.evaluate("() => window.up")


def test_the_steps_of_the_last_message_make_room(stage):
    side = stage.opens()
    stage.works(step("One"), step("Two"), step("Three"))
    expect(side.locator("#sideLog > .work .step")).to_have_count(3)
    stage.works(step("A new thought"), since=1)
    expect(side.locator("#sideLog > .work .step")).to_have_count(1)
    expect(side.locator("#sideLog > .work .thought")).to_have_text("A new thought")


def test_he_tells_jarvis_what_to_do_next_from_the_panel(stage):
    side = stage.opens("open reddit")
    stage.works(step("Hm"))
    stage.ends("asks", "Which community, sir?", "Which community, sir?")
    expect(side.locator("#sideWord")).to_have_text("He asks you something")
    box = side.locator("#sideText")
    box.fill("the one about")
    box.press("Shift+Enter")  # a new line, not yet sent
    box.type("Godot")
    box.press("Enter")
    expect(box).to_have_value("")
    side.wait_for_timeout(200)
    assert stage.sent == ["open reddit", "the one about\nGodot"]
    # The Orb itself shows it too.
    expect(stage.page.locator("#log")).to_contain_text("the one about\nGodot")
    side.locator("#sideText").fill("another")
    stage.works(step("Hm"))
    expect(side.locator("#sideWord")).to_have_text("Working")


def test_what_he_types_while_jarvis_works_is_kept(stage):
    side = stage.opens()
    stage.works(step("Hm"))
    expect(side.locator("#sideWord")).to_have_text("Working")
    box = side.locator("#sideText")
    box.fill("and then the news")
    box.press("Enter")
    expect(side.locator("#sideNote")).to_contain_text("Your text is kept")
    expect(box).to_have_value("and then the news")
    assert stage.sent == ["open reddit"]
    stage.ends("done", "Reddit is open, sir.")
    expect(side.locator("#sideWord")).to_have_text("Done")
    expect(side.locator("#sideNote")).to_have_text("")
    side.get_by_role("button", name="Send").click()
    expect(box).to_have_value("")
    side.wait_for_timeout(200)
    assert stage.sent == ["open reddit", "and then the news"]


def test_stop_from_the_panel(stage):
    side = stage.opens()
    stage.works(step("Hm"))
    stop = side.locator("#sideStop")
    expect(stop).to_be_visible()
    stop.click()
    expect(stop).to_have_text("Stopping...")
    expect(stop).to_be_disabled()
    side.wait_for_timeout(200)
    assert stage.stops == 1
    stage.ends("stopped", "Stopped, sir.")
    expect(side.locator("#sideWord")).to_have_text("Stopped")
    stage.works(step("Hm"))
    expect(stop).to_have_text("Stop")
    expect(stop).to_be_enabled()


def test_a_step_that_did_not_work_says_why(stage):
    side = stage.opens()
    stage.works(
        step(
            "Press Join.",
            did=[
                done("Looking at your screen"),
                done("Clicking “Join”", False, "On reddit.com he asks first."),
                done("Reading the page", None),
            ],
        )
    )
    row = side.locator(".did.no")
    expect(row).to_contain_text("Clicking “Join”")
    expect(row).to_contain_text("On reddit.com he asks first.")
    expect(side.locator(".did.ok")).to_have_text("Looking at your screen")
    expect(side.locator(".did.now")).to_have_text("Reading the page")


# ---------- opening and closing ----------
def test_closing_it_turns_it_off_and_the_button_brings_it_back(stage):
    side = stage.opens("one")
    stage.ends("done", "Yes, sir.")
    button = stage.page.locator("#sideBtn")
    expect(button).to_have_attribute("aria-pressed", "true")
    side.close()
    expect(button).to_have_attribute("aria-pressed", "false")
    stage.page.locator("#text").fill("two")
    stage.page.locator("#text").press("Enter")
    stage.page.wait_for_timeout(500)
    assert stage.sent == ["one", "two"] and not panels(stage.page.context)
    with stage.page.context.expect_page() as found:
        button.click()
    expect(found.value.locator("#sideLog")).to_contain_text("one")
    expect(button).to_have_attribute("aria-pressed", "true")
    # Pressed again: closed, and off.
    button.click()
    expect(button).to_have_attribute("aria-pressed", "false")
    assert not panels(stage.page.context)


def test_reloading_the_orb_does_not_turn_it_off(stage):
    stage.opens("one")
    stage.ends("done", "Yes, sir.")
    stage.page.reload()
    stage.page.wait_for_timeout(300)
    assert not panels(stage.page.context)
    stage.page.locator("#text").fill("two")
    with stage.page.context.expect_page() as found:
        stage.page.locator("#text").press("Enter")
    expect(found.value.locator("#sideLog")).to_contain_text("one")


def test_the_button_turns_it_on_for_later_too(stage):
    stage.opens("one").close()
    stage.ends("done", "Yes, sir.")
    with stage.page.context.expect_page():
        stage.page.locator("#sideBtn").click()
    stage.page.reload()
    stage.page.locator("#text").fill("two")
    with stage.page.context.expect_page():
        stage.page.locator("#text").press("Enter")


@pytest.mark.parametrize("first", ["the Orb", "the panel"])
def test_closing_the_orb_is_not_a_no_to_the_panel(stage, first):
    """The browser closes both, in either order."""
    side = stage.opens("one")
    leave = "() => { window.dispatchEvent(new Event('pagehide')); }"
    if first == "the Orb":
        stage.page.evaluate(leave)
        side.close()
    else:
        side.close()
        stage.page.evaluate(leave)
    stage.page.wait_for_timeout(1100)  # later than "at the same time"
    stage.ends("done", "Yes, sir.")
    stage.page.reload()
    stage.page.locator("#text").fill("two")
    with stage.page.context.expect_page():
        stage.page.locator("#text").press("Enter")


def test_it_comes_back_as_big_as_he_made_it(page, stage):
    page.add_init_script(
        """const open = documentPictureInPicture.requestWindow.bind(documentPictureInPicture);
        documentPictureInPicture.requestWindow = (size) => { window.asked = size; return open(size); };"""
    )
    side = stage.opens()
    stage.ends("done", "Yes, sir.")
    side.set_viewport_size({"width": 410, "height": 555})
    side.wait_for_timeout(200)
    side.close()
    page.reload()
    with page.context.expect_page():
        page.locator("#sideBtn").click()
    asked = page.evaluate("() => window.asked")
    assert (asked["width"], asked["height"]) == (410, 555)


def test_it_goes_on_while_the_orb_itself_stands_still(page, stage):
    """Minimised or covered, the Orb's own clock hardly runs."""
    page.add_init_script("window.setInterval = () => 0")
    side = stage.opens()
    work = side.locator("#sideLog > .work")
    for thought in ("One thing", "And another"):
        side.wait_for_timeout(1100)
        stage.works(step(thought))
        expect(work).to_contain_text(thought)


def test_a_browser_that_cannot_do_it_has_no_button(page, stage):
    page.add_init_script("delete window.documentPictureInPicture")
    page.goto(f"{stage.base}/orb")
    expect(page.locator("#sideBtn")).to_be_hidden()
    page.locator("#text").fill("hello")
    page.locator("#text").press("Enter")
    page.wait_for_timeout(300)
    assert stage.sent == ["hello"]


def test_a_message_goes_out_even_if_the_window_is_refused(page, stage):
    page.add_init_script(
        "documentPictureInPicture.requestWindow = () => Promise.reject(new Error('no'))"
    )
    page.goto(f"{stage.base}/orb")
    page.locator("#text").fill("hello")
    page.locator("#text").press("Enter")
    page.wait_for_timeout(300)
    assert stage.sent == ["hello"] and not panels(page.context)
    expect(page.locator("#sideBtn")).to_have_attribute("aria-pressed", "false")
    # He asks for it himself: then he is told why it does not come.
    page.locator("#sideBtn").click()
    expect(page.locator("#caption")).to_have_text(
        "The browser did not open the side panel: no"
    )


# ---------- the rest of what he wants to see ----------
def test_running_jobs_and_what_jarvis_wants_to_use(stage):
    side = stage.opens()
    stage.ends("done", "I started the research, sir.")
    stage.tasks = [job()]
    jobs = side.locator("#sideJobs")
    expect(jobs).to_contain_text("Research: lamps")
    expect(jobs).to_contain_text("25%")
    expect(side.locator("#sideWord")).to_have_text("Still working")
    expect(side.locator("#sideAsk")).to_contain_text("Research: lamps")
    stage.tasks[0]["status"] = "waiting"
    expect(side.locator("#sideWord")).to_have_text("He needs you")
    stage.tasks = []
    stage.pending = [{"id": "p1", "api": "Weather", "sends": "Leeds"}]
    expect(jobs).to_contain_text("JARVIS wants to use Weather", timeout=8000)
    expect(side.locator("#sideWord")).to_have_text("He needs you")
    side.get_by_role("button", name="Allow once").click()
    expect(jobs).not_to_contain_text("Weather")
    assert stage.decided == [{"id": "p1", "decision": "once"}]


RESEARCH = {"id": "r", "title": "Research", "started": 150, "updated": 300}
EARLIER = {"id": "s", "title": "Study", "started": 20, "updated": 300}


@pytest.mark.parametrize(
    ("live", "tasks", "pending", "now", "word", "small", "ask"),
    [
        # his answer came after 100 seconds, and the job he began with it ran on until 300
        ({}, [{**RESEARCH, "status": "done"}], [], 310, "Done", "took 3:20 · at", ""),
        (
            {},
            [{**RESEARCH, "status": "running", "overall": 25.4}],
            [],
            310,
            "Still working",
            "3:30",
            "Research · 25%",
        ),
        (
            {},
            [
                {**RESEARCH, "id": "a", "status": "running"},
                {**RESEARCH, "status": "waiting", "detail": "Sign in"},
            ],
            [],
            310,
            "He needs you",
            "took",
            "Research: Sign in",
        ),
        # what he studies on his own, or began for an earlier message
        ({}, [{**EARLIER, "status": "running"}], [], 310, "Done", "took 1:40", ""),
        ({}, [{**EARLIER, "status": "failed"}], [], 310, "Done", "took 1:40", ""),
        # reported a moment after his answer, and much later
        (
            {},
            [{**RESEARCH, "started": 204, "status": "running"}],
            [],
            310,
            "Still working",
            "3:30",
            "Research",
        ),
        (
            {},
            [{**RESEARCH, "started": 260, "status": "running"}],
            [],
            310,
            "Done",
            "took",
            "",
        ),
        # no news for half an hour: its program is gone
        ({}, [{**RESEARCH, "status": "running"}], [], 2200, "Done", "took", ""),
        # what failed stays failed
        (
            {},
            [{**RESEARCH, "status": "failed", "detail": "No internet"}],
            [],
            2200,
            "Something went wrong",
            "took 3:20",
            "Research: No internet",
        ),
        # he wants to use an API, whatever else he does
        (
            {"state": "working", "ended": None, "count": 3, "now": "Thinking"},
            [],
            [{"id": 1}],
            150,
            "He needs you",
            "0:50 · step 3 · Thinking",
            "",
        ),
    ],
)
def test_what_the_top_line_says(
    stage, live, tasks, pending, now, word, small, ask
) -> None:
    stage.page.goto(f"{stage.base}/orb")
    done = {"state": "done", "started": 100, "ended": 200, "asks": "", "count": 0}
    line = stage.page.evaluate(
        "([live, tasks, pending, now]) => FCCSidePanel.headline(live, tasks, pending, now)",
        [{**done, "now": "", **live}, tasks, pending, now],
    )
    assert (line["word"], line["ask"]) == (word, ask)
    assert line["small"].startswith(small)


def test_buttons_stay_under_his_mouse_while_nothing_changed(stage):
    side = stage.opens("ask gemini")
    stage.works(step("Hm"))
    stage.pending = [{"id": "p1", "api": "Gemini", "sends": "a question"}]
    button = side.get_by_role("button", name="Allow once")
    expect(button).to_be_visible(timeout=9000)
    button.evaluate("(b) => { b.ownerDocument.defaultView.first = b; }")
    side.wait_for_timeout(5500)  # it is asked every few seconds
    assert side.evaluate("() => window.first.isConnected")
    stage.pending = []
    expect(button).to_have_count(0, timeout=9000)


def test_a_job_of_this_message_that_failed_is_not_done(stage):
    side = stage.opens("research lamps")
    stage.ends("done", "I started the research, sir.")
    stage.tasks = [job()]
    expect(side.locator("#sideWord")).to_have_text("Still working")
    stage.tasks = [job("failed", detail="No internet.")]
    expect(side.locator("#sideWord")).to_have_text("Something went wrong")
    expect(side.locator("#sideAsk")).to_have_text("Research: lamps: No internet.")
    stage.tasks = []  # a quarter of an hour later its card is gone, but it still failed
    side.wait_for_timeout(1500)
    expect(side.locator("#sideWord")).to_have_text("Something went wrong")


def test_a_job_that_is_ready_after_a_newer_message_is_shown(stage):
    side = stage.opens("research lamps")
    stage.ends("done", "I started the research, sir.")
    stage.tasks = [job()]
    expect(side.locator("#sideWord")).to_have_text("Still working")
    stage.live = {**stage.live, "started": time.time(), "ended": time.time()}
    stage.tasks = [job(started=time.time() - 900)]  # of the message before
    expect(side.locator("#sideWord")).to_have_text("Done")
    stage.tasks = [job("done", started=time.time() - 900, overall=100.0)]
    card = side.locator("#sideJobs .task.done")
    expect(card).to_contain_text("Research: lamps")
    expect(card).to_contain_text("done")
    stage.tasks = [
        job("done", id="old", title="Old one", started=time.time() - 990),
        *(job(id=f"j{n}", started=time.time() - 900) for n in range(3)),
    ]
    expect(side.locator("#sideJobs .task")).to_have_count(3)  # what runs goes first
    expect(side.locator("#sideJobs")).not_to_contain_text("Old one")


def test_a_job_he_took_away_is_no_longer_worked_on(stage):
    side = stage.opens("study lamps")
    stage.ends("done", "I began the study, sir.")
    stage.tasks = [job()]
    expect(side.locator("#sideWord")).to_have_text("Still working")
    stage.tasks = []
    expect(side.locator("#sideWord")).to_have_text("Done")
    expect(side.locator("#sideJobs .task")).to_have_count(0)


def test_what_he_did_and_thought_stays_under_his_answer(stage):
    side = stage.opens()
    stage.ends(
        "done",
        "Reddit is open, sir.",
        steps=[step("He wants Reddit.", did=[done("Opening reddit.com")])],
        tools=["browser_open"],
    )
    for chat in (side.locator("#sideLog"), stage.page.locator("#log")):
        fold = chat.locator("details").last
        expect(fold.locator("summary")).to_have_text("What he did and thought (1 step)")
        expect(fold.get_by_text("He wants Reddit.")).to_be_hidden()
        fold.locator("summary").click()
        expect(fold.get_by_text("He wants Reddit.")).to_be_visible()
        expect(fold).to_contain_text("Opening reddit.com")


def test_words_from_a_page_are_only_words(stage):
    """What JARVIS read can hold anything: it is shown as text, never run."""
    side = stage.opens()
    evil = '<img src=x onerror="window.opened=1"><b>bold</b>'
    stage.works(step(evil, did=[done(evil, False, evil)]))
    expect(side.locator("#sideLog")).to_contain_text("<b>bold</b>")
    stage.ends("needs", evil, evil)
    expect(side.locator("#sideAsk")).to_contain_text("<b>bold</b>")
    assert side.locator("img").count() == 0
    assert side.evaluate("window.opened") is None
    assert stage.page.evaluate("window.opened") is None


def test_he_can_read_back_while_new_words_come(stage):
    side = stage.opens()
    for n in range(30):
        stage.says(who="jarvis", text=f"Answer number {n}.\nWith two lines.")
    stage.works(step("Word one."))
    chat = side.locator("#sideLog")
    expect(chat).to_contain_text("Word one.")
    bottom = "e => e.scrollHeight - e.scrollTop - e.clientHeight"
    assert chat.evaluate(bottom) < 5  # the newest is in view
    chat.evaluate("e => { e.scrollTop = 40; }")
    stage.works(step("Word one. Word two."))
    expect(chat).to_contain_text("Word two.")
    assert abs(chat.evaluate("e => e.scrollTop") - 40) < 5
    chat.evaluate("e => { e.scrollTop = e.scrollHeight; }")
    stage.works(step("Word one. Word two. " + "More words. " * 80))
    expect(chat).to_contain_text("More words.")
    assert chat.evaluate(bottom) < 5


def test_his_newest_step_stays_in_view_when_a_job_or_a_question_comes_up(stage):
    side = stage.opens()
    for n in range(12):
        stage.says(who="jarvis", text=f"Answer number {n}.\nWith two lines.")
    stage.works(step("Word one.", did=[done("Clicking “Join”", None)]))
    last = side.locator(".did.now")
    expect(last).to_be_in_viewport(ratio=0.9)
    stage.tasks = [job(id=f"j{n}") for n in range(2)]
    expect(side.locator("#sideJobs")).to_contain_text("Research: lamps")
    expect(last).to_be_in_viewport(ratio=0.9)
    side.set_viewport_size({"width": 340, "height": 480})  # he makes it smaller
    expect(last).to_be_in_viewport(ratio=0.9)
    stage.pending = [{"id": "p1", "api": "Weather", "sends": "Leeds"}]
    expect(side.get_by_role("button", name="Allow once")).to_be_visible(timeout=8000)
    expect(last).to_be_in_viewport(ratio=0.9)


@pytest.mark.parametrize("width", [280, 340, 520])
def test_nothing_sticks_out_at_the_side(stage, width):
    side = stage.opens()
    side.set_viewport_size({"width": width, "height": 600})
    long = "https://example.com/" + "averylongword" * 20
    stage.works(step(long, said=long, did=[done(long, False, long)]))
    expect(side.locator("#sideLog")).to_contain_text("averylongword")
    stage.tasks = [
        job(title=long, step_name=long, detail=long, log=[long], overall=None)
    ]
    expect(side.locator("#sideJobs")).to_contain_text("averylongword")
    wide = side.evaluate(
        "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
    )
    assert wide[0] <= wide[1]
    for name in ("Send", "Stop", "Open the Orb"):
        spot = side.get_by_role("button", name=name, exact=True).bounding_box()
        assert spot and spot["x"] >= 0 and spot["x"] + spot["width"] <= width
        assert spot["y"] + spot["height"] <= 600


def test_it_says_so_when_fcc_is_gone_and_when_it_is_back(stage):
    side = stage.opens()
    stage.ends("done", "Yes, sir.")
    expect(side.locator("#sideWord")).to_have_text("Done")
    stage.down = True
    expect(side.locator("#sideWord")).to_have_text("FCC is not answering", timeout=9000)
    stage.down = False
    expect(side.locator("#sideWord")).to_have_text("Done")


def test_an_answer_he_reads_is_one_he_can_answer_at_once(stage):
    """The Orb types its answer out (and may speak it): the owner need not wait for that."""
    side = stage.opens("one")
    stage.ends("asks", "Which one? " + "Let me list them all. " * 40, "Which one?")
    expect(side.locator("#sideWord")).to_have_text("He asks you something")
    side.locator("#sideText").fill("the red one")
    side.locator("#sideText").press("Enter")
    side.wait_for_timeout(200)
    assert stage.sent == ["one", "the red one"]


def test_a_new_message_never_looks_done_before_it_began(stage):
    side = stage.opens("one")
    stage.ends("done", "Yes, sir.")
    expect(side.locator("#sideWord")).to_have_text("Done")
    side.evaluate(
        """() => {
            window.seen = [];
            new MutationObserver(() => window.seen.push(document.body.dataset.state))
                .observe(document.body, { attributeFilter: ["data-state"] });
        }"""
    )
    side.locator("#sideText").fill("two")
    side.locator("#sideText").press("Enter")
    side.wait_for_timeout(2300)  # the server has not begun with it yet
    assert side.evaluate("() => window.seen") == ["working"]


def test_late_news_of_the_last_message_is_not_shown(stage):
    side = stage.opens("one")
    stage.works(step("My first thought"))
    work = side.locator("#sideLog > .work")
    expect(work).to_contain_text("My first thought")
    stage.late = []
    side.wait_for_timeout(1200)
    assert stage.late
    stage.ends("done", "Yes, sir.")
    expect(stage.page.locator("#caption")).to_have_text("Yes, sir.")
    stage.page.locator("#text").fill("two")
    stage.page.locator("#text").press("Enter")
    expect(work).not_to_contain_text("My first thought")
    assert stage.sent == ["one", "two"]
    stage.let_go()
    side.wait_for_timeout(300)
    expect(work).to_contain_text("Sending your message")
    expect(work).not_to_contain_text("My first thought")


def test_the_orb_shows_his_thoughts_too(stage):
    stage.opens("open reddit")
    stage.works(
        step("The owner wants Reddit.", did=[done("Opening reddit.com")]),
        step("I see the front page."),
    )
    log = stage.page.locator("#log")
    expect(log).to_contain_text("Opening reddit.com")
    expect(log).to_contain_text("I see the front page.")


def test_the_orb_draws_slowly_while_he_is_elsewhere(stage):
    """With the panel open the browser goes on drawing a minimised Orb: that takes from the model."""
    stage.opens()
    count = """() => new Promise((done) => {
      const real = CanvasRenderingContext2D.prototype.clearRect; let n = 0;
      const fill = CanvasRenderingContext2D.prototype.fillRect;
      const drawn = new Set();
      for (const name of ['clearRect', 'fillRect'])
        CanvasRenderingContext2D.prototype[name] = function (...a) { drawn.add(performance.now()); return (name === 'clearRect' ? real : fill).apply(this, a); };
      setTimeout(() => { CanvasRenderingContext2D.prototype.clearRect = real; CanvasRenderingContext2D.prototype.fillRect = fill;
        const times = [...drawn].sort((a, b) => a - b); for (let i = 0; i < times.length; i++) if (!i || times[i] - times[i - 1] > 10) n++; done(n); }, 1500);
    })"""
    here = stage.page.evaluate(count)
    stage.page.evaluate("document.hasFocus = () => false")
    stage.page.wait_for_timeout(5300)  # not at once: he may still look at it
    away = stage.page.evaluate(count)
    assert here > 20 and away <= 9, (here, away)
