"""Cancel next to Resume (docs/superpowers/specs/2026-12-18-set-aside-design.md): the Orb's "JARVIS studies on his
own" sets what he was on aside through JARVIS 3.12.2, carries it on, or deletes it with the owner's word passed on for
that moment only."""

import json
from typing import Any

from free_claude_code.application.orb.autopilot import allowed_alone
from free_claude_code.application.orb.owner_words import grant_key
from tests.application.orb.test_autopilot import (
    DONE,
    WRITE,
    FakeJarvis,
    make,
    ok,
    scripted,
)

NEW_TOOLS = (
    "workflow_set_aside",
    "workflow_carry_on",
    "workflow_delete",
    "orb_owner_grants",
)
PLAN = {
    "run_id": "run-1",
    "title": "Plan things",
    "workflow": "Research",
    "stage": "1 of 3: Plan",
}


class AsideJarvis(FakeJarvis):
    """JARVIS 3.12.2: one run, which the owner can set aside, carry on or delete."""

    def __init__(self, tools: tuple[str, ...] = NEW_TOOLS) -> None:
        super().__init__()
        self.extra = tools
        self.grants: list[dict[str, Any]] = []
        self.fail_delete = False
        self.looks = 0  # how often the Orb asked for the list

    def tools(self) -> list[dict[str, Any]]:
        more = [
            {
                "name": f"jarvis__{n}",
                "description": n,
                "input_schema": {"type": "object"},
            }
            for n in self.extra
        ]
        return [*super().tools(), *more]

    def has(self, suffix: str) -> str | None:
        return next(
            (t["name"] for t in self.tools() if t["name"].endswith(suffix)), None
        )

    def call(self, name: str, args: dict[str, Any]) -> str:
        short = name.split("__")[-1]
        if short == "orb_owner_grants":
            self.grants.append(dict(args))
            return ok({"risky_seconds": args.get("risky_seconds", 0)})
        if short == "workflow_status":
            self.looks += 1
            run = {**PLAN, "status": self.status}
            return ok(
                {
                    "running": [run] if self.status == "active" else [],
                    "set_aside": [run] if self.status == "set_aside" else [],
                }
            )
        if short not in ("workflow_set_aside", "workflow_carry_on", "workflow_delete"):
            return super().call(name, args)
        self.calls.append((short, dict(args)))
        if short == "workflow_set_aside":
            if self.status != "active":
                return json.dumps(
                    {
                        "ok": False,
                        "error": '"Plan things" is finished, so that cannot be done.',
                    }
                )
            self.status = "set_aside"
            return ok(
                {"set_aside": PLAN["title"], "run_id": "run-1", "stage": PLAN["stage"]}
            )
        if short == "workflow_carry_on":
            self.status = "active"
            return ok(
                {
                    "carrying_on": PLAN["title"],
                    "run_id": "run-1",
                    "stage": PLAN["stage"],
                }
            )
        if self.fail_delete:
            return json.dumps({"ok": False, "error": "the folder is in use"})
        self.status = "deleted"
        return ok(
            {"deleted": PLAN["title"], "run_id": "run-1", "moved_to": "the Recycle Bin"}
        )


def test_cancel_sets_the_current_item_aside_and_forgets_it(tmp_path) -> None:
    pilot, jarvis, *_ = make(tmp_path, jarvis=AsideJarvis())
    pilot.current = {"run_id": "run-1", "title": "Plan things", "kind": "owner"}
    pilot.set_paused(True)
    out = pilot.set_aside("run-1")
    assert out["set_aside"] == "Plan things"
    assert pilot.current == {}
    assert ("workflow_set_aside", {"run_id": "run-1"}) in jarvis.calls
    assert pilot.status()["set_aside"] == [PLAN]


def test_carry_on_brings_it_back_and_a_study_stays_a_study(tmp_path) -> None:
    pilot, *_ = make(tmp_path, jarvis=AsideJarvis())
    pilot.study_runs.append("run-1")
    pilot.set_aside("run-1")
    out = pilot.carry_on("run-1")
    assert out["carrying_on"] == "Plan things"
    assert "run-1" in pilot.study_runs
    assert pilot.status()["set_aside"] == []


def test_delete_passes_the_owners_word_for_that_moment_only(tmp_path) -> None:
    for fails in (False, True):
        jarvis = AsideJarvis()
        jarvis.fail_delete = fails
        pilot, *_ = make(tmp_path, jarvis=jarvis)
        pilot.set_aside("run-1")
        out = pilot.delete("run-1")
        assert ("error" in out) is fails
        given, taken_back = jarvis.grants
        assert given["risky_seconds"] > 0 and given["browser_seconds"] == 0
        assert given["key"] == grant_key()
        assert taken_back == {
            "browser_seconds": 0,
            "risky_seconds": 0,
            "key": grant_key(),
        }
        order = [n for n, _ in jarvis.calls if n == "workflow_delete"]
        assert order == ["workflow_delete"]
    assert pilot.status()["set_aside"] == [PLAN]  # the failed delete kept it listed


def test_delete_is_refused_while_jarvis_is_answering(tmp_path) -> None:
    pilot, jarvis, *_ = make(tmp_path, jarvis=AsideJarvis(), state="thinking")
    jarvis.status = "set_aside"
    out = pilot.delete("run-1")
    assert out["error"].startswith("Wait until JARVIS has finished answering")
    assert not jarvis.grants and not [
        n for n, _ in jarvis.calls if n == "workflow_delete"
    ]


def test_an_item_that_finished_meanwhile_gets_a_plain_answer(tmp_path) -> None:
    pilot, jarvis, *_ = make(tmp_path, jarvis=AsideJarvis())
    jarvis.status = "done"
    pilot.current = {"run_id": "run-1", "title": "Plan things", "kind": "owner"}
    out = pilot.set_aside("run-1")
    assert "finished" in out["error"]
    assert pilot.status()["set_aside"] == []


def test_an_older_jarvis_says_update(tmp_path) -> None:
    pilot, *_ = make(tmp_path, jarvis=AsideJarvis(tools=()))
    for action in (pilot.set_aside, pilot.carry_on, pilot.delete):
        assert "update JARVIS to 3.12.2" in action("run-1")["error"]


def test_activity_lines_say_on_his_own(tmp_path) -> None:
    lm, _bodies = scripted([WRITE, DONE])
    pilot, _jarvis, _lm, studio = make(tmp_path, lm=lm)
    pilot.work("run-1", "owner")
    feed = [item["text"] for item in studio.activity.snapshot()["feed"]]
    assert "On his own: used workspace_write" in feed
    assert not [line for line in feed if "Autopilot" in line]


def test_studying_alone_never_sets_aside_carries_on_or_deletes() -> None:
    # The owner's own decisions, like workflow_approve: only his buttons, or his words in the chat.
    for tool in ("workflow_set_aside", "workflow_carry_on", "workflow_delete"):
        assert not allowed_alone(f"jarvis__{tool}"), tool


def test_the_set_aside_list_shows_while_paused_or_switched_off(tmp_path) -> None:
    # Set aside before FCC restarted, or from the chat: the list shows it without resuming.
    for how in ("paused", "off"):
        jarvis = AsideJarvis()
        jarvis.status = "set_aside"
        pilot, *_ = make(tmp_path / how, jarvis=jarvis)
        if how == "paused":
            pilot.set_paused(True)
        else:
            pilot.update_settings({"enabled": False})
        assert pilot.step() == 30.0
        assert pilot.status()["set_aside"] == [PLAN]


def test_a_jarvis_that_does_not_answer_leaves_a_pause_a_pause(tmp_path) -> None:
    class Gone(AsideJarvis):
        def call(self, name: str, args: dict[str, Any]) -> str:
            raise RuntimeError("JARVIS is not running")

    pilot, *_ = make(tmp_path, jarvis=Gone())
    pilot.set_paused(True)
    assert pilot.step() == 30.0
    assert (pilot.state, pilot.why) == ("paused", "paused by the owner")


def test_the_chat_setting_aside_or_deleting_refreshes_the_list_now(tmp_path) -> None:
    # The owner's live test: "stop delete it" in the chat, and the list still showed the old items.
    pilot, jarvis, *_ = make(tmp_path, jarvis=AsideJarvis())
    pilot.set_paused(True)
    jarvis.status = "set_aside"
    pilot.chat_used("jarvis__workflow_set_aside")
    assert pilot.status()["set_aside"] == [PLAN]
    jarvis.status = "deleted"
    pilot.chat_used("jarvis__workflow_delete")
    assert pilot.status()["set_aside"] == []


def test_other_chat_tools_leave_the_list_alone(tmp_path) -> None:
    pilot, jarvis, *_ = make(tmp_path, jarvis=AsideJarvis())
    jarvis.status = "set_aside"
    pilot.chat_used("jarvis__web_search")
    assert pilot.status()["set_aside"] == []
    assert jarvis.looks == 0


def test_delete_takes_its_card_off_the_activity_panel(tmp_path) -> None:
    # The owner's live test (2026-12-22): he deleted a study, and its card stayed, saying "Set aside by the owner".
    pilot, jarvis, _lm, studio = make(tmp_path, jarvis=AsideJarvis())
    studio.activity.update("wf-run-1", title="Research: Plan things", status="stale")
    studio.activity.update("wf-run-2", title="Research: Another", status="running")
    jarvis.status = "set_aside"
    pilot.delete("run-1")
    assert [t["id"] for t in studio.activity.snapshot()["tasks"]] == ["wf-run-2"]
    jarvis.fail_delete = True
    jarvis.status = "set_aside"
    studio.activity.update("wf-run-1", title="Research: Plan things", status="stale")
    pilot.delete("run-1")  # it failed: still there, so its card is too
    assert len(studio.activity.snapshot()["tasks"]) == 2


def test_paused_he_looks_at_the_list_now_and_then_not_every_half_minute(
    tmp_path,
) -> None:
    # Found in the same live test: paused, the helper asked JARVIS every 30 seconds, and JARVIS wrote each one in the
    # Activity feed. Two hours of "Used workflow_status" lines, and nothing else to see.
    now = [1000.0]
    pilot, jarvis, *_ = make(tmp_path, jarvis=AsideJarvis(), timer=lambda: now[0])
    pilot.set_paused(True)
    for _ in range(20):  # ten minutes
        assert pilot.step() == 30.0
        now[0] += 30.0
    assert jarvis.looks == 2
    pilot.set_paused(False)
    pilot.set_paused(True)
    pilot.step()
    assert jarvis.looks == 3  # just paused again: he looks right away


def test_paused_he_tries_again_soon_when_jarvis_did_not_answer(tmp_path) -> None:
    now = [1000.0]

    class Late(AsideJarvis):
        up = False

        def call(self, name: str, args: dict[str, Any]) -> str:
            if not self.up:
                raise RuntimeError("JARVIS is still starting")
            return super().call(name, args)

    jarvis = Late()
    jarvis.status = "set_aside"
    pilot, *_ = make(tmp_path, jarvis=jarvis, timer=lambda: now[0])
    pilot.set_paused(True)
    pilot.step()
    assert pilot.status()["set_aside"] == []
    jarvis.up = True
    now[0] += 30.0
    pilot.step()
    assert pilot.status()["set_aside"] == [PLAN]


def test_the_chat_deleting_what_he_was_on_takes_cancel_away(tmp_path) -> None:
    pilot, jarvis, *_ = make(tmp_path, jarvis=AsideJarvis())
    pilot.current = {"run_id": "run-1", "title": "Plan things", "kind": "owner"}
    pilot.set_paused(True)
    pilot.chat_used("jarvis__workflow_carry_on")
    assert pilot.current["run_id"] == "run-1"  # still his: Cancel stays
    jarvis.status = "deleted"
    pilot.chat_used("jarvis__workflow_delete")
    assert pilot.current == {}


def test_the_orb_tells_the_study_helper_what_the_chat_used() -> None:
    from free_claude_code.application.orb import OrbBrain, OrbStudio
    from tests.application.orb.test_web_and_live import LMS, Model
    from tests.application.orb.test_web_and_live import FakeJarvis as ChatJarvis

    used: list[str] = []
    studio = OrbStudio(
        lambda: LMS,
        toolbox_factory=ChatJarvis,
        brain_factory=lambda **kw: OrbBrain(
            **kw, http=Model().client(), starter=lambda: False
        ),
    )
    studio.after_tool = used.append
    brain = studio.brain()
    assert brain.on_tool is not None
    brain.on_tool("workflow_delete")
    assert used == ["workflow_delete"]
