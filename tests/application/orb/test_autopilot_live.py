"""Live view while he works (docs/superpowers/specs/2026-12-18-rag-logins-live-desktop-design.md, Part 3).

- Studying alone with desktop apps: after a round with a desktop step (click, type, keys) that brought no
  picture of its own, a fresh picture of the screen goes with the next step, under the Orb's Live view rules:
  only when it changed (forced while the attempt has none), never with Live view off or for a model that
  can't see. Pictures are never saved with the steps and never go to the advisor.
- Orb chats: a desktop click is followed by a fresh picture (pinned here; built in 6.14).
"""

import json
from typing import Any

from free_claude_code.application.orb import OrbBrain, OrbStudio
from free_claude_code.application.orb.brain import LIVE_TEXT
from tests.application.orb.test_autopilot import (
    DONE,
    WRITE,
    FakeJarvis,
    make,
    ok,
    scripted,
)
from tests.application.orb.test_web_and_live import (
    LMS,
    Model,
    call,
    live_calls,
    pictures,
)
from tests.application.orb.test_web_and_live import FakeJarvis as OrbJarvis

FRAME = "data:image/jpeg;base64,TElWRQ=="
SHOT = "data:image/jpeg;base64,U0hPVA=="
CLICK = ("desktop_click", {"x": 10, "y": 20})


class Desk(FakeJarvis):
    """The autopilot's JARVIS with desktop hands; desktop_screenshot brings its own picture."""

    def tools(self) -> list[dict[str, Any]]:
        extra = [
            {
                "name": f"jarvis__{n}",
                "description": n,
                "input_schema": {"type": "object"},
            }
            for n in ("desktop_click", "desktop_type", "desktop_screenshot")
        ]
        return [*super().tools(), *extra]

    def call_rich(self, name: str, args: dict[str, Any]) -> tuple[str, list[str]]:
        short = name.split("__")[-1]
        if short.startswith("desktop_"):
            self.calls.append((short, dict(args)))
            return ok(f"{short} done"), [SHOT] if short == "desktop_screenshot" else []
        return self.call(name, args), []


class Frames:
    """The studio's live_frame: what it was asked (force) and the pictures it gives."""

    def __init__(self, *answers: str | None) -> None:
        self.answers = list(answers)
        self.asked: list[bool] = []

    def __call__(self, force: bool) -> str | None:
        self.asked.append(force)
        return self.answers.pop(0) if self.answers else None


def live_messages(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        m
        for m in body["messages"]
        if isinstance(m.get("content"), list)
        and m["content"][0].get("text") == LIVE_TEXT
    ]


def test_autopilot_sees_the_screen_after_a_desktop_step(tmp_path) -> None:
    lm, bodies = scripted([CLICK, WRITE, DONE])
    frames = Frames(FRAME)
    pilot, jarvis, *_ = make(tmp_path, jarvis=Desk(), lm=lm, live_frame=frames)
    pilot.work("run-1", "owner")
    assert ("desktop_click", {"x": 10, "y": 20}) in jarvis.calls
    look = bodies[1]["messages"][-1]
    assert look["role"] == "user"
    assert look["content"][0] == {"type": "text", "text": LIVE_TEXT}
    assert look["content"][1] == {"type": "image_url", "image_url": {"url": FRAME}}
    assert frames.asked == [True]  # the attempt had no picture yet: one is forced


def test_a_later_desktop_step_asks_only_for_a_changed_screen(tmp_path) -> None:
    lm, bodies = scripted([CLICK, ("desktop_type", {"text": "hello"}), WRITE, DONE])
    frames = Frames(FRAME, None)  # the typing changed nothing on the screen
    pilot, *_ = make(tmp_path, jarvis=Desk(), lm=lm, live_frame=frames)
    pilot.work("run-1", "owner")
    assert frames.asked == [True, False]
    assert len(live_messages(bodies[2])) == 1  # the first picture still stands


def test_no_picture_after_a_non_desktop_step(tmp_path) -> None:
    lm, bodies = scripted([WRITE, DONE])
    frames = Frames(FRAME)
    pilot, *_ = make(tmp_path, jarvis=Desk(), lm=lm, live_frame=frames)
    pilot.work("run-1", "owner")
    assert frames.asked == []
    assert not any(live_messages(b) for b in bodies)


def test_a_step_that_brought_its_own_picture_gets_no_second_one(tmp_path) -> None:
    lm, bodies = scripted([("desktop_screenshot", {}), WRITE, DONE])
    frames = Frames(FRAME)
    pilot, *_ = make(tmp_path, jarvis=Desk(), lm=lm, live_frame=frames)
    pilot.work("run-1", "owner")
    assert frames.asked == []
    assert pictures(bodies[1]) == [SHOT]


def test_no_picture_when_live_view_is_off(tmp_path) -> None:
    lm, bodies = scripted([CLICK, WRITE, DONE])
    pilot, *_ = make(tmp_path, jarvis=Desk(), lm=lm, live_frame=Frames(None))
    pilot.work("run-1", "owner")
    assert not any(live_messages(b) for b in bodies)
    # The studio's own live_frame says None when the owner turned Live view off.
    studio = OrbStudio(
        lambda: LMS,
        toolbox_factory=lambda: OrbJarvis(screen=[FRAME, FRAME]),
        brain_factory=lambda **kw: OrbBrain(
            **kw, http=Model().client(), starter=lambda: False
        ),
    )
    assert studio.live_frame(True) == FRAME
    studio.brain().live_view = False
    assert studio.live_frame(True) is None
    studio.brain().live_view, studio.brain().vision = True, False
    assert studio.live_frame(True) is None  # a model that can't see gets none


def test_no_picture_for_a_model_that_cannot_see(tmp_path) -> None:
    lm, bodies = scripted([CLICK, WRITE, DONE])
    frames = Frames(FRAME)
    pilot, *_ = make(tmp_path, jarvis=Desk(), lm=lm, live_frame=frames)
    pilot.vision = False
    pilot.work("run-1", "owner")
    assert frames.asked == [] and not any(live_messages(b) for b in bodies)


def test_live_pictures_are_never_saved_with_the_steps(tmp_path) -> None:
    pilot, *_ = make(tmp_path, jarvis=Desk())
    frame_turn = {
        "role": "user",
        "content": [
            {"type": "text", "text": LIVE_TEXT},
            {"type": "image_url", "image_url": {"url": FRAME}},
        ],
    }
    saved: list[str] = []
    pilot.studio.brain().toolbox.call = lambda name, args: (
        saved.append(json.dumps(args)) or ok("saved")
    )
    pilot._save_steps("run-1", [frame_turn, {"role": "tool", "content": "clicked"}])
    assert saved and not any("base64" in s for s in saved)


def test_orb_sees_the_screen_after_a_desktop_click() -> None:
    """Pins the Orb loop (6.14): a desktop step that brought no picture is followed by a fresh one."""
    model = Model([call("desktop_click", {"x": 5, "y": 5}), {"content": "Clicked it."}])
    jarvis = OrbJarvis(
        [*OrbJarvis().names, "desktop_click"], screen=[None, FRAME]
    )  # no change with the message, changed after the click
    brain = OrbBrain(
        base_url=LMS,
        toolbox=jarvis,
        skills="You are JARVIS.",
        http=model.client(),
        starter=lambda: False,
    )
    brain.resumed = True
    brain.ask("click the play button")
    assert [n for n, _ in jarvis.calls if n == "desktop_click"]
    assert pictures(model.requests[1]) == [FRAME]
    assert live_calls(jarvis) == [{"force": True}, {"force": False}]
