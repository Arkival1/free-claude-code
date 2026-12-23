"""The Orb's page with its server played by the test: JARVIS works, thinks, asks and answers on cue."""

import json
import time
from collections.abc import Iterator
from typing import Any

import pytest
from playwright.sync_api import Page, Route

READY: dict[str, Any] = {
    "state": "ready",
    "text": "",
    "started": None,
    "ended": None,
    "now": "",
    "asks": "",
    "count": 0,
    "steps": [],
    "chat": 0,
}


def step(thought: str = "", said: str = "", did: list[dict] | None = None) -> dict:
    return {"at": time.time(), "thought": thought, "said": said, "did": did or []}


def done(what: str, ok: bool | None = True, why: str = "") -> dict:
    return {"what": what, "ok": ok, "why": why}


class Stage:
    """What the server says."""

    def __init__(self, page: Page, base: str) -> None:
        self.page, self.base = page, base
        self.live = dict(READY)
        self.tasks: list[dict] = []
        self.log: list[dict] = []
        self.pending: list[dict] = []
        self.sent: list[str] = []
        self.stops = 0
        self.decided: list[dict] = []
        self.down = False
        self.waiting: Route | None = None
        # A list: what the server says about his work is on its way until let_go().
        self.late: list[tuple[Route, dict]] | None = None
        context = page.context
        context.route("**/orb/api/activity", self._activity)
        context.route("**/orb/api/history", self._history)
        context.route("**/orb/api/chat", self._chat)
        context.route("**/orb/api/stop", self._stop)
        context.route("**/orb/api/apis", self._apis)
        context.route("**/orb/api/apis/decide", self._decide)

    def _activity(self, route: Route) -> None:
        if self.down:
            route.abort()
            return
        answer = {
            "now": time.time(),
            "tasks": self.tasks,
            "feed": [],
            "live": self.live,
        }
        if self.late is None:
            route.fulfill(json=answer)
        else:
            self.late.append((route, answer))

    def _history(self, route: Route) -> None:
        route.fulfill(json={"log": self.log, "model": "test-model"})

    def _chat(self, route: Route) -> None:
        self.sent.append(json.loads(route.request.post_data or "")["text"])
        self.waiting = route

    def _stop(self, route: Route) -> None:
        self.stops += 1
        route.fulfill(json={"ok": True})

    def _apis(self, route: Route) -> None:
        route.fulfill(json={"apis": [], "pending": self.pending})

    def _decide(self, route: Route) -> None:
        self.decided.append(json.loads(route.request.post_data or ""))
        self.pending = []
        route.fulfill(json={"ok": True})

    def let_go(self) -> None:
        late, self.late = self.late or [], None
        for route, answer in late:
            route.fulfill(json=answer)

    # ---------- what the owner and JARVIS do ----------
    def opens(self, message: str = "open reddit") -> Page:
        """He sends a message in the Orb; the panel comes up."""
        self.page.goto(f"{self.base}/orb")
        self.page.locator("#text").fill(message)
        with self.page.context.expect_page() as found:
            self.page.locator("#text").press("Enter")
        side = found.value
        side.set_viewport_size({"width": 340, "height": 650})
        self.says(who="you", text=message)
        return side

    def says(self, **line) -> None:
        self.log = [*self.log, {"at": "04:02", "tools": [], "thinking": "", **line}]
        self.live = {**self.live, "chat": self.live["chat"] + 1}

    def works(self, *steps: dict, now: str = "Thinking", since: float = 75) -> None:
        self.live = {
            **READY,
            "chat": self.live["chat"],
            "state": "working",
            "started": time.time() - since,
            "now": now,
            "count": len(steps),
            "steps": list(steps),
        }

    def ends(self, state: str, text: str, asks: str = "", **line) -> None:
        """His answer is there: in the chat, and back to the page that asked."""
        self.says(who="jarvis", text=text, **line)
        self.live = {
            **self.live,
            "state": state,
            "asks": asks,
            "started": time.time() - 372,
            "ended": time.time(),
            "now": "",
        }
        if self.waiting is not None:
            waiting, self.waiting = self.waiting, None
            waiting.fulfill(
                json={"reply": text, "tools_used": [], "thinking": "", "pictures": []}
            )


JOB = {
    "id": "job-1",
    "title": "Research: lamps",
    "status": "running",
    "step": 1,
    "steps": 4,
    "step_name": "Reading",
    "detail": "",
    "log": [],
    "overall": 25.0,
}


def job(status: str = "running", **more) -> dict:
    """A job that began a minute ago and has just been heard of."""
    now = time.time()
    return {**JOB, "started": now - 60, "updated": now, "status": status, **more}


@pytest.fixture
def stage(page: Page, admin_base_url: str) -> Iterator[Stage]:
    yield Stage(page, admin_base_url)
