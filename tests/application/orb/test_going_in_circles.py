"""Click, scroll, click, scroll, and nothing on the page changes.

Seen with a real small model on a small shop (2026-12-22): it had found both lamps, and then pressed the
same box and scrolled the same page until its steps were used up. Each step costs a slow model many
seconds. The same call twice in a row was already stopped (test_orb.py); this is the circle of two or more.
"""

import json
from collections.abc import Mapping
from typing import Any

import pytest

from free_claude_code.application.orb.brain import STOP_LOOPING
from tests.application.orb.test_web_and_live import FakeJarvis, Model, call, make

RESULTS = "2 lamps for desk lamp\nDesk lamp Ada 24 euros\nDesk lamp Finn 39 euros"
REFUSED = "On ikea.com JARVIS only reads (the owner's rule). Ask the owner: May I use ikea.com?"


def page(words: str, url: str = "https://www.ikea.com/s", **more: Any) -> str:
    result = {"title": "Shop", "url": url, "in_view": words}
    items = ["1. [field] Search lamps", "4. [link] Desk lamp Ada"]
    return json.dumps({"ok": True, "result": {**result, "items": items, **more}})


class Shop(FakeJarvis):
    """What each call answers, by its name and number; anything else shows the results."""

    def __init__(self, answers: Mapping[str, str] | None = None) -> None:
        super().__init__([*FakeJarvis().names, "browser_back", "browser_read"])
        self.answers = dict(answers or {})

    def call_rich(
        self, name: str, arguments: Mapping[str, Any]
    ) -> tuple[str, list[str]]:
        self.calls.append((name, dict(arguments)))
        what = f"{name} {arguments.get('number', '')}".strip()
        return self.answers.get(what, page(RESULTS, did=what)), []

    def steps(self) -> list[str]:
        return [
            f"{n} {a.get('number', '')}".strip()
            for n, a in self.calls
            if n.startswith("browser_")
        ]


def answers(model: Model) -> list[str]:
    """What the model got back, step by step."""
    return [m["content"] for m in model.requests[-1]["messages"] if m["role"] == "tool"]


def run(steps: list[tuple[str, dict[str, Any]]], shop: Shop) -> Model:
    model = Model([*(call(n, a) for n, a in steps), {"content": "Two lamps, sir."}])
    make(model, shop).ask("go on https://www.ikea.com and then find me a desk lamp")
    return model


CLICK = ("browser_click", {"number": 1})
SCROLL = ("browser_scroll", {"direction": "down"})
BACK = ("browser_back", {})
LOOK = ("browser_look", {})


def test_a_circle_ends_and_he_answers() -> None:
    shop = Shop()
    model = run([CLICK, SCROLL, CLICK, SCROLL, CLICK, SCROLL, CLICK, SCROLL], shop)
    assert shop.steps() == ["browser_click 1", "browser_scroll"] * 2 + [
        "browser_click 1"
    ]
    last = model.requests[-1]
    assert last["messages"][-1]["content"] == STOP_LOOPING and "tools" not in last


def test_a_page_that_did_not_change_is_not_read_again() -> None:
    first, second, again, *_ = answers(run([CLICK, SCROLL, CLICK], Shop()))
    assert RESULTS.split("\n")[1] in first and RESULTS.split("\n")[1] in second
    assert "Ada" not in again and len(again) < 250
    assert "changed nothing" in again and "answer the owner" in again


def test_a_refusal_he_gets_again_still_says_what_to_ask() -> None:
    no = json.dumps({"ok": False, "error": REFUSED})
    shop = Shop({"browser_click 1": no})
    _, _, again, *_ = answers(run([CLICK, SCROLL, CLICK], shop))
    assert "May I use ikea.com?" in again and "changed nothing" in again


def test_going_through_a_list_one_by_one_is_no_circle() -> None:
    """Back to the same list each time, but every lamp is new; and the list comes back whole."""
    steps, lamps = [], {}
    for number in range(4, 10):
        steps += [("browser_click", {"number": number}), BACK]
        lamps[f"browser_click {number}"] = page(f"Lamp {number}: {number * 5} euros")
    shop = Shop(lamps)
    model = run(steps[:11], shop)
    assert len(shop.steps()) == 11
    got = answers(model)
    assert all("Ada" in list_page for list_page in got[1::2])
    assert STOP_LOOPING not in str(model.requests[-1]["messages"])


def test_two_pages_in_turn_are_a_circle_too() -> None:
    lamp = {"browser_click 4": page("Desk lamp Ada, 24 euros")}
    shop = Shop(lamp)
    run([("browser_click", {"number": 4}), BACK] * 5, shop)
    assert len(shop.steps()) == 5


def test_the_same_steps_with_something_new_each_time_are_no_circle() -> None:
    """Down the page, and "Show more" again: the same two calls, and every time there is more to read."""

    class Feed(Shop):
        def call_rich(
            self, name: str, arguments: Mapping[str, Any]
        ) -> tuple[str, list[str]]:
            super().call_rich(name, arguments)
            return page(f"Lamp {len(self.calls)}"), []

    shop = Feed()
    model = run([SCROLL, CLICK] * 5, shop)
    assert len(shop.steps()) == 10
    assert not [a for a in answers(model) if "changed nothing" in a]


def test_looking_again_while_a_page_loads_is_no_circle() -> None:
    shop = Shop({"browser_look": page("Loading...")})
    model = run([LOOK] * 6, shop)
    assert shop.steps() == ["browser_look"] * 6
    assert "Loading" in answers(model)[-1]  # he asked to see it


def test_filling_in_a_form_is_no_circle() -> None:
    """The page looks the same after every box, but each step is another one."""
    boxes = [("browser_type", {"number": n, "text": "x"}) for n in range(1, 9)]
    shop = Shop({f"browser_type {n}": page("A form") for n in range(1, 9)})
    model = run(boxes, shop)
    assert len(shop.steps()) == 8
    assert not [a for a in answers(model) if "changed nothing" in a]


@pytest.mark.parametrize("name", ["desktop_click_named", "job_status"])
def test_tools_that_do_not_show_the_page_are_left_alone(name: str) -> None:
    """They answer "done" whatever happened on the screen."""
    shop = Shop()
    shop.names.append(name)
    model = run([(name, {"n": n % 2}) for n in range(9)], shop)
    assert len([n for n, _ in shop.calls if n == name]) == 9
    assert not [a for a in answers(model) if "changed nothing" in a]


# ---------------------------------------------------------------- the same step twice in a row


class Pages(Shop):
    """A list of many pages: "Next" is number 9 on every page, as on most websites."""

    at = 1

    def call_rich(
        self, name: str, arguments: Mapping[str, Any]
    ) -> tuple[str, list[str]]:
        super().call_rich(name, arguments)
        self.at += {"browser_click": 1, "browser_back": -1}.get(name, 0)
        where = f"https://www.ikea.com/s?page={self.at}"
        return page(f"Page {self.at}", url=where), []


NEXT = ("browser_click", {"number": 9})


def test_next_and_next_and_back_and_back() -> None:
    shop = Pages()
    model = run([LOOK, NEXT, NEXT, NEXT, BACK, BACK], shop)
    assert shop.steps()[1:] == ["browser_click 9"] * 3 + ["browser_back"] * 2
    assert "Page 2" in answers(model)[-1]


def test_next_and_next_in_the_background() -> None:
    class Reader(Pages):  # it calls it "address"
        def call_rich(
            self, name: str, arguments: Mapping[str, Any]
        ) -> tuple[str, list[str]]:
            super().call_rich(name, arguments)
            self.at += name == "web_click"
            result = {"address": f"https://a.example/{self.at}", "text": "Lamps"}
            return json.dumps({"ok": True, "result": result}), []

    shop = Reader()
    shop.names.append("web_click")
    click = ("web_click", {"number": 9})
    run([("web_open", {"address_or_search": "lamps"}), click, click, click], shop)
    assert shop.at == 4


def test_only_steps_on_pages_go_on() -> None:
    shop = Pages()
    lookup = ("weather_lookup", {"city": "Leeds"})
    shop.names.append("weather_lookup")
    run([LOOK, NEXT, lookup, lookup], shop)
    assert [n for n, _ in shop.calls].count("weather_lookup") == 1


def test_next_on_the_page_of_the_message_before() -> None:
    shop = Pages()
    model = Model([call(*LOOK), {"content": "Page 1."}, call(*NEXT), call(*NEXT)])
    brain = make(model, shop)
    brain.ask("go on https://www.ikea.com")
    brain.ask("go two pages further")
    assert shop.at == 3


def test_the_same_button_on_the_same_page_is_not_pressed_twice() -> None:
    """It would like and unlike, or put two lamps in the basket."""
    basket = ("browser_click", {"number": 5})
    for before in ([LOOK], []):  # the window can be open from before
        shop = Shop({"browser_click 5": page("In your basket: 1 lamp")})
        model = run([*before, basket, basket], shop)
        assert shop.steps().count("browser_click 5") == 1
        assert "NOT RUN" in answers(model)[-1]


def test_the_same_words_are_not_sent_twice() -> None:
    """The page after it has another address, and still it is the same message."""

    class Forum(Pages):
        def call_rich(
            self, name: str, arguments: Mapping[str, Any]
        ) -> tuple[str, list[str]]:
            self.at += name == "browser_type"
            return super().call_rich(name, arguments)

    shop = Forum()
    said = ("browser_type", {"number": 3, "text": "Nice lamp", "enter": True})
    run([LOOK, said, said], shop)
    assert shop.steps() == ["browser_look", "browser_type 3"]


def test_the_next_message_begins_anew() -> None:
    shop = Shop()
    model = Model([call(*CLICK), call(*SCROLL), {"content": "Two lamps."}] * 2)
    brain = make(model, shop)
    brain.ask("go on https://www.ikea.com and find me a desk lamp")
    brain.ask("look again")
    assert "Ada" in answers(model)[-1] and "Ada" in answers(model)[-2]
