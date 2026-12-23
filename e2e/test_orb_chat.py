"""The chat in the Orb itself, with the side panel beside it: Stop, a message while he still talks, what stays."""

import io
import wave

import pytest
from playwright.sync_api import Page, expect

from .orb_support import Stage, done, stage, step

__all__ = ["stage"]

PIXEL = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQ"
    "DwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def silence(seconds: int) -> bytes:
    data = io.BytesIO()
    with wave.open(data, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(1)
        sound.setframerate(8000)
        sound.writeframes(b"\x80" * 8000 * seconds)
    return data.getvalue()


@pytest.fixture
def speaking(page: Page, stage: Stage) -> Stage:
    """His own voice is ready, and every sentence takes him half a minute."""
    voice = {"ready": True, "voices": ["jarvis"]}
    page.route("**/orb/api/voice", lambda route: route.fulfill(json=voice))
    page.route("**/orb/api/voice/settings", lambda route: route.fulfill(json=voice))
    page.route(
        "**/orb/api/speak",
        lambda route: route.fulfill(body=silence(30), content_type="audio/wav"),
    )
    return stage


def types(stage: Stage, text: str) -> None:
    stage.page.locator("#text").fill(text)
    stage.page.locator("#text").press("Enter")


def test_stop_in_the_orb_itself(stage):
    stage.opens()
    stage.works(step("Hm"))
    stop = stage.page.locator("#log .stopBtn")
    expect(stage.page.locator("#log")).to_contain_text("Working · 1:1")
    stop.click()
    expect(stop).to_have_text("Stopping...")
    stage.page.wait_for_timeout(200)
    assert stage.stops == 1
    stage.ends("stopped", "Stopped, sir.")
    expect(stop).to_be_hidden()
    expect(stage.page.locator("#log")).to_contain_text("Stopped, sir.")


def test_a_new_message_goes_while_he_still_talks(speaking):
    speaking.opens("one")
    with speaking.page.expect_response("**/orb/api/speak"):
        speaking.ends("done", "It is a long story, sir. It begins in Leeds.")
    speaking.page.wait_for_timeout(300)
    types(speaking, "two")
    speaking.page.wait_for_timeout(300)
    assert speaking.sent == ["one", "two"]
    expect(speaking.page.locator("#caption")).to_have_text("")


def test_a_new_message_goes_while_his_answer_is_still_typed_out(stage):
    stage.opens("one")
    caption = stage.page.locator("#caption")
    stage.ends("done", "It is a long story, sir. " * 200)
    expect(caption).to_contain_text("It is a long story")
    types(stage, "two")
    stage.page.wait_for_timeout(300)
    assert stage.sent == ["one", "two"]
    expect(caption).to_have_text("")


def test_a_click_on_the_orb_ends_his_talk_and_nothing_stays_stuck(speaking):
    """The words he was saying were waited for without end: every later message was kept back."""
    said = [{"id": 1, "text": "First of all, sir."}]
    speaking.page.route(
        "**/orb/api/inbox?*",
        lambda route: route.fulfill(
            json={
                "items": [
                    i for i in said if i["id"] > int(route.request.url.split("=")[-1])
                ]
            }
        ),
    )
    with speaking.page.expect_response("**/orb/api/speak"):
        speaking.page.goto(f"{speaking.base}/orb")
    speaking.page.wait_for_timeout(400)
    speaking.page.locator("#core").click()
    said.append({"id": 2, "text": "And another thing, sir."})
    expect(speaking.page.locator("#caption")).to_have_text("And another thing, sir.")
    speaking.page.wait_for_timeout(400)
    speaking.page.locator("#core").click()
    types(speaking, "hello")
    speaking.page.wait_for_timeout(300)
    assert speaking.sent == ["hello"]


def test_what_went_wrong_stays_in_the_chat(stage):
    side = stage.opens("hello")
    stage.says(who="err", text="Problem: Magnitude is closed.")
    stage.live = {**stage.live, "state": "problem", "asks": "Magnitude is closed."}
    stage.waiting.fulfill(status=503, json={"detail": "Magnitude is closed."})
    expect(side.locator("#sideWord")).to_have_text("Something went wrong")
    expect(side.locator("#sideAsk")).to_have_text("Magnitude is closed.")
    stage.says(who="note", text="Something new in the chat.")
    for chat in (stage.page.locator("#log"), side.locator("#sideLog")):
        expect(chat).to_contain_text("Something new in the chat.")
        expect(chat.get_by_text("Problem: Magnitude is closed.")).to_have_count(1)
        expect(chat.get_by_text("hello", exact=True)).to_have_count(1)


def test_a_message_that_never_reached_him_is_told_in_the_panel_too(stage):
    side = stage.opens("hello")
    stage.waiting.fulfill(status=422, json={"detail": "That text is too long."})
    expect(side.locator("#sideWord")).to_have_text("Ready")
    side.wait_for_timeout(1200)
    expect(side.locator("#sideNote")).to_have_text("Problem: That text is too long.")
    log = stage.page.locator("#log")
    expect(log).to_contain_text("Problem: That text is too long.")
    types(stage, "again")
    expect(log).not_to_contain_text("Problem:")
    expect(side.locator("#sideNote")).to_have_text("")


def test_when_fcc_dies_the_orb_does_not_say_working_for_ever(stage):
    side = stage.opens("hello")
    stage.works(step("Hm"))
    log = stage.page.locator("#log")
    expect(log).to_contain_text("Working")
    stage.down = True
    stage.waiting.abort()
    expect(log).to_contain_text("Problem:")
    expect(side.locator("#sideWord")).to_have_text("FCC is not answering", timeout=9000)
    expect(log).not_to_contain_text("Working")
    expect(log.locator(".stopBtn")).to_be_hidden()


def test_the_chat_shows_its_end_when_it_is_opened_again(stage):
    stage.page.goto(f"{stage.base}/orb")
    stage.page.locator("#chatHide").click()
    for n in range(30):
        stage.says(who="jarvis", text=f"Answer number {n}.\nWith two lines.")
    expect(stage.page.locator("#log")).to_contain_text("Answer number 29.")
    left = stage.page.evaluate(
        """() => {
            document.querySelector("#chatBtn").click();
            const box = document.querySelector("#log");
            return box.scrollHeight - box.scrollTop - box.clientHeight;
        }"""
    )
    assert left < 2
    expect(stage.page.get_by_text("Answer number 29.")).to_be_in_viewport()


def test_the_owners_own_pictures_stay_in_the_chat(stage):
    side = stage.opens("show me my screenshot")
    stage.ends("done", "Here it is, sir.", pictures=[PIXEL, "https://evil.example/x"])
    for chat in (stage.page.locator("#log"), side.locator("#sideLog")):
        expect(chat.locator("img.pic")).to_have_count(1)
    stage.says(who="note", text="Something new in the chat.")
    expect(stage.page.locator("#log")).to_contain_text("Something new")
    expect(stage.page.locator("#log img.pic")).to_have_count(1)


def test_a_message_from_the_gold_orb_shows_here_too(stage):
    stage.page.goto(f"{stage.base}/orb")
    log = stage.page.locator("#log")
    expect(log).to_contain_text("Talk or type here.")
    stage.says(who="you", text="said to the gold orb")
    stage.works(step("He wants a lamp.", did=[done("Searching the web")]))
    expect(log).to_contain_text("said to the gold orb")
    expect(log).to_contain_text("He wants a lamp.")
    expect(log.locator(".stopBtn")).to_be_visible()
    stage.ends("done", "I found three, sir.")
    expect(log).to_contain_text("I found three, sir.")
    expect(log).not_to_contain_text("He wants a lamp.")


def test_an_opened_part_stays_open_when_something_new_comes(stage):
    stage.opens("one")
    stage.ends("done", "Yes, sir.", steps=[step("I think so.")])
    log = stage.page.locator("#log")
    log.locator("summary").click()
    expect(log.get_by_text("I think so.")).to_be_visible()
    stage.says(who="note", text="Something new in the chat.")
    expect(log).to_contain_text("Something new")
    expect(log.get_by_text("I think so.")).to_be_visible()


def test_a_new_chat_is_empty_in_both(stage):
    def new_chat(route):
        stage.log = []
        stage.live = {**stage.live, "state": "ready", "chat": stage.live["chat"] + 1}
        route.fulfill(json={"saved": "Saved in Obsidian."})

    stage.page.route("**/orb/api/new", new_chat)
    side = stage.opens("remember the lamp")
    stage.ends("done", "I will, sir.")
    expect(side.locator("#sideLog")).to_contain_text("I will, sir.")
    stage.page.locator("#chatNew").click()
    log = stage.page.locator("#log")
    expect(log).to_contain_text("The last one is saved in Obsidian.")
    expect(log).not_to_contain_text("lamp")
    expect(side.locator("#sideLog")).not_to_contain_text("lamp")
    expect(side.locator("#sideWord")).to_have_text("Ready")


@pytest.mark.parametrize("width", [1280, 760, 520])
def test_the_buttons_at_the_top_do_not_cover_each_other(stage, width):
    page = stage.page
    page.set_viewport_size({"width": width, "height": 640})
    page.goto(f"{stage.base}/orb")
    page.locator("#chatHide").click()
    spots = page.evaluate(
        """() => [...document.querySelectorAll('#corner button, #actToggle')].filter((b) => b.offsetParent !== null)
          .map((b) => { const r = b.getBoundingClientRect(); return [b.textContent, r.left, r.top, r.right, r.bottom]; })"""
    )
    assert "Side panel" in [s[0] for s in spots]
    for i, (name, left, top, right, bottom) in enumerate(spots):
        assert left >= 0 and right <= width, name
        for other, left2, top2, right2, bottom2 in spots[i + 1 :]:
            apart = right <= left2 or right2 <= left or bottom <= top2 or bottom2 <= top
            assert apart, (name, other)
