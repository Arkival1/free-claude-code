"""The autopilot works on workflows by itself, studies only when allowed, and never loses track."""

import json
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

from free_claude_code.application.orb.activity import ActivityBoard
from free_claude_code.application.orb.autopilot import Autopilot, in_hours, parse


def ok(value):
    return json.dumps({"ok": True, "result": value})


class FakeJarvis:
    """Just enough of JARVIS's workflow tools: one run with two stages, then the self-quiz."""

    def __init__(self, stages=("1 of 3: Plan", "2 of 3: Brainstorm")):
        self.stages = list(stages)
        self.calls = []
        self.status = "active"
        self.quiz = False
        self.job_polls = 0
        self.saved = {}
        self.study_started = 0

    def tools(self):
        names = [
            "workflow_status",
            "workflow_next",
            "workflow_done",
            "workspace_write",
            "memory_recall",
            "research_search",
            "quiz_start",
            "job_status",
            "job_cancel",
            "study_start",
            "study_report",
        ]
        return [
            {
                "name": f"jarvis__{n}",
                "description": n.replace("_", " "),
                "input_schema": {"type": "object"},
            }
            for n in names
        ]

    def has(self, suffix):
        return f"jarvis__{suffix}"

    def call(self, name, args):
        short = name.split("__")[-1]
        self.calls.append((short, dict(args)))
        if short == "workflow_status":
            run = {"run_id": "run-1", "status": self.status}
            return ok({"running": [run] if self.status != "done" else []})
        if short == "workflow_next":
            if self.quiz:
                return ok(
                    {
                        "status": "active",
                        "stage": "3 of 3: Self-quiz",
                        "do": "call quiz_start(run_id)",
                        "workflow": "Research",
                        "title": "Batteries",
                        "run_id": "run-1",
                    }
                )
            return ok(
                {
                    "status": "active",
                    "stage": self.stages[0],
                    "do": "Write the plan.",
                    "workflow": "Research",
                    "title": "Batteries",
                    "run_id": "run-1",
                    "save_as": "P/00 Plan.md",
                }
            )
        if short == "workspace_write":
            self.saved[args["file"]] = args["content"]
            return ok("Saved")
        if short == "workflow_done":
            if not self.saved and not self.quiz:
                return ok({"passed": False, "missing": ["00 Plan.md is not saved yet"]})
            if self.quiz:
                self.status = "done"
                return ok({"passed": True, "finished": True})
            self.stages.pop(0)
            self.saved.clear()
            if not self.stages:
                self.quiz = True
            return ok({"passed": True, "stage": "next"})
        if short == "quiz_start":
            return ok({"id": "job-9", "status": "running"})
        if short == "job_status":
            self.job_polls += 1
            return ok(
                {
                    "id": "job-9",
                    "status": "done" if self.job_polls > 1 else "running",
                    "error": "",
                    "detail": "Item 5 of 200",
                }
            )
        if short == "study_start":
            self.study_started += 1
            self.status = "active"
            return ok(
                {"studying": "Inverters", "run_id": "run-1", "stage": "1 of 8: Plan"}
            )
        if short == "study_report":
            return ok(
                {
                    "did": ["Inverters: studied: knowing 88, applying 81"],
                    "still_unsure": ["surge ratings"],
                    "wanted_apis": [{"api": "News"}],
                }
            )
        return ok({})


class ScriptedLM:
    """LM Studio: writes the note then calls workflow_done; or just talks (for nudges)."""

    def __init__(self, talk_only=False):
        self.bodies = []
        self.talk_only = talk_only

    def __call__(self, request):
        body = json.loads(request.content)
        self.bodies.append(body)
        if self.talk_only:
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "I will think about it."}}]},
            )
        last = body["messages"][-1]
        if last["role"] == "tool":
            call = {
                "id": "2",
                "type": "function",
                "function": {
                    "name": "jarvis__workflow_done",
                    "arguments": '{"summary": "planned"}',
                },
            }
        else:
            call = {
                "id": "1",
                "type": "function",
                "function": {
                    "name": "jarvis__workspace_write",
                    "arguments": json.dumps(
                        {"file": "P/00 Plan.md", "content": "plan"}
                    ),
                },
            }
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]}
        )


def make(tmp_path, jarvis=None, lm=None, idle=10_000.0, state="idle", **kw):
    jarvis = jarvis or FakeJarvis()
    lm = lm or ScriptedLM()
    brain = SimpleNamespace(
        toolbox=jarvis, base_url="http://lm/v1", current_model=lambda: "qwen3.5-4b"
    )
    studio = SimpleNamespace(
        brain=lambda: brain, activity=ActivityBoard(), state=state, advisor_model=None
    )
    pilot = Autopilot(
        studio,
        tmp_path / "ap",
        idle_seconds=lambda: idle,
        battery=lambda: False,
        http=httpx.Client(transport=httpx.MockTransport(lm)),
        sleep=lambda s: None,
        **kw,
    )
    return pilot, jarvis, lm, studio


def test_it_works_an_owner_workflow_stage_by_stage_to_the_end(tmp_path):
    pilot, jarvis, lm, studio = make(
        tmp_path, idle=0.0
    )  # the owner is using the PC: owner work still runs
    assert pilot.step() == 2.0  # stage 1: write the note, workflow_done passes
    assert jarvis.saved == {} and jarvis.stages == ["2 of 3: Brainstorm"]
    assert (
        pilot.current["stage"] == "next"  # moves on to the next stage's name
        and pilot.current["last_tool"] == "jarvis__workflow_done"
    )
    pilot.step()  # stage 2
    assert jarvis.quiz
    pilot.step()  # the self-quiz: start, poll until done, check
    names = [c[0] for c in jarvis.calls]
    assert (
        "quiz_start" in names
        and names.count("job_status") == 2
        and jarvis.status == "done"
    )
    assert lm.bodies[0]["messages"][0]["content"].startswith(
        "You are JARVIS working on your own"
    )
    offered = {t["function"]["name"] for t in lm.bodies[0]["tools"]}
    assert {
        "jarvis__workflow_done",
        "jarvis__workspace_write",
        "jarvis__memory_recall",
    } <= offered
    events = [e["event"] for e in pilot.journal_tail(50)]
    assert events.count("stage done") == 2 and "self-quiz running" in events
    assert any("On his own" in f["text"] for f in studio.activity.snapshot()["feed"])
    pilot.step()
    assert pilot.state == "idle"


def test_a_model_that_only_talks_is_nudged_then_the_stage_is_checked(tmp_path):
    pilot, jarvis, lm, _ = make(tmp_path, lm=ScriptedLM(talk_only=True))
    assert pilot.step() == 2.0  # "retry": workflow_done said what is missing
    assert len(lm.bodies) == 4  # first answer + 3 nudges
    assert "Keep going" in lm.bodies[1]["messages"][-1]["content"]
    assert jarvis.calls[-1][0] == "workflow_done"
    assert pilot.journal_tail(1)[0]["missing"] == ["00 Plan.md is not saved yet"]


def test_studying_waits_for_an_idle_plugged_in_pc_and_its_hours(tmp_path):
    jarvis = FakeJarvis()
    jarvis.status = "done"  # no owner workflow
    pilot, jarvis, _, _ = make(tmp_path, jarvis=jarvis, idle=30.0)
    assert (
        pilot.step() == 60.0
        and pilot.why == "you are using the PC"
        and jarvis.study_started == 0
    )
    pilot._idle = lambda: 20 * 60.0
    pilot.update_settings({"study_hours": "01:00-06:00"})
    pilot._clock = lambda: datetime(2026, 12, 1, 14, 0)
    pilot.step()
    assert pilot.why == "outside study hours (01:00-06:00)"
    pilot._clock = lambda: datetime(2026, 12, 2, 2, 30)
    pilot._battery = lambda: True
    pilot.step()
    assert pilot.why.startswith("on battery")
    pilot._battery = lambda: False
    pilot.step()
    assert jarvis.study_started == 1 and pilot.study_runs == ["run-1"]
    again = Autopilot(
        pilot.studio, tmp_path / "ap"
    )  # after a restart: same study runs and settings
    assert (
        again.study_runs == ["run-1"] and again.settings["study_hours"] == "01:00-06:00"
    )


def test_study_pauses_when_the_owner_comes_back_and_a_summary_waits(tmp_path):
    jarvis = FakeJarvis()
    jarvis.status = "done"
    pilot, jarvis, _, studio = make(tmp_path, jarvis=jarvis, idle=20 * 60.0)
    pilot.step()  # starts studying run-1 (stage 1 done)
    assert pilot._was_studying
    jarvis.quiz = True
    pilot._idle = lambda: 3.0  # the owner is back mid-quiz
    assert pilot.work("run-1", "study") == "paused"
    assert (
        "job_cancel",
        {"job_id": "job-9"},
    ) in jarvis.calls  # the quiz saved its place; resumes later
    jarvis.status = "done"
    pilot.step()  # nothing allowed now: write the summary
    assert "While you were away:" in pilot.summary and "surge ratings" in pilot.summary
    assert "News" in pilot.status()["summary"]
    pilot.dismiss_summary()
    assert Autopilot(studio, tmp_path / "ap").summary == ""


def test_it_waits_while_the_owner_talks_and_when_paused(tmp_path):
    pilot, jarvis, _, studio = make(tmp_path, state="thinking")
    assert (
        pilot.step() == 10.0
        and pilot.why == "you are talking to JARVIS"
        and not jarvis.calls
    )
    studio.state = "idle"
    pilot.set_paused(True)
    assert pilot.step() == 30.0 and pilot.state == "paused"
    assert Autopilot(studio, tmp_path / "ap").paused is True


def test_a_failing_workflow_is_skipped_for_a_while_not_forever(tmp_path):
    def broken(request):
        return httpx.Response(500, text="model crashed")

    pilot, _jarvis, _, _ = make(tmp_path, lm=broken)
    for _ in range(3):
        assert pilot.step() == 60.0
    assert "run-1" in pilot._skip_until
    assert pilot.journal_tail(1)[0]["event"] == "skipping this workflow for 30 minutes"
    assert pilot.state == "waiting" and "model crashed" in pilot.why
    pilot.update_settings({"study": False})
    pilot.step()
    assert "hit errors; trying again in 30 min" in pilot.why
    assert pilot.state == "idle"  # skipped, not stuck


def test_settings_are_checked(tmp_path):
    pilot, *_ = make(tmp_path)
    with pytest.raises(ValueError, match="01:00-06:00"):
        pilot.update_settings({"study_hours": "lunchtime"})
    assert (
        pilot.update_settings({"idle_minutes": 999, "unknown": 1})["idle_minutes"]
        == 240
    )


def test_helpers():
    assert in_hours("22:00-06:00", datetime(2026, 1, 1, 23, 0))
    assert not in_hours("22:00-06:00", datetime(2026, 1, 1, 12, 0))
    assert in_hours("", datetime(2026, 1, 1, 12, 0))
    assert parse(ok({"a": 1})) == {"a": 1}
    assert parse(json.dumps({"ok": False, "error": "nope"})) == {"error": "nope"}
    assert parse("not json") == {}


def test_it_uses_every_desktop_app_unless_switched_off_but_never_installs(tmp_path):
    from free_claude_code.application.orb.autopilot import allowed_alone

    hands = (
        "jarvis__desktop_click",
        "jarvis__desktop_type_into",
        "jarvis__desktop_hotkey",
        "jarvis__browser_dom_click_action",
    )
    for name in hands:
        assert allowed_alone(name), name  # the owner's choice: every app
        assert not allowed_alone(name, use_apps=False), (
            name
        )  # the orb switch turns hands off
    for name in (
        "jarvis__official_download",
        "jarvis__download_request",
        "jarvis__workflow_approve",
    ):
        assert not allowed_alone(name), name
    for name in (
        "jarvis__desktop_screenshot",
        "jarvis__desktop_launch_app",
        "jarvis__workflow_done",
    ):
        assert allowed_alone(name, use_apps=False), name

    class Typist(ScriptedLM):
        def __call__(self, request):
            body = json.loads(request.content)
            if body["messages"][-1]["role"] == "tool" or len(self.bodies) > 0:
                return super().__call__(request)
            self.bodies.append(body)
            call = {
                "id": "x",
                "type": "function",
                "function": {
                    "name": "jarvis__desktop_type_into",
                    "arguments": '{"name": "box", "text": "hi"}',
                },
            }
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]},
            )

    pilot, jarvis, _, _ = make(tmp_path, lm=Typist())
    pilot.work("run-1", "owner")
    assert ("desktop_type_into", {"name": "box", "text": "hi"}) in jarvis.calls
    off, jarvis2, lm2, _ = make(tmp_path / "off", lm=Typist())
    off.update_settings({"use_apps": False})
    off.work("run-1", "owner")
    assert "desktop_type_into" not in [c[0] for c in jarvis2.calls]
    refused = next(m for m in lm2.bodies[1]["messages"] if m["role"] == "tool")[
        "content"
    ]
    assert "not used while working alone" in refused


def test_a_quiz_left_stale_by_a_restart_is_resumed_not_failed(tmp_path, monkeypatch):
    jarvis = FakeJarvis()
    jarvis.quiz = True
    statuses = iter(["stale", "running", "done"])
    original = jarvis.call

    def call(name, args):
        if name.endswith("job_status"):
            jarvis.calls.append(("job_status", dict(args)))
            return ok(
                {
                    "id": "job-9",
                    "status": next(statuses),
                    "error": "",
                    "detail": "Item 41 of 200",
                }
            )
        return original(name, args)

    monkeypatch.setattr(jarvis, "call", call)
    pilot, *_ = make(tmp_path, jarvis=jarvis)
    assert pilot.work("run-1", "owner") == "advanced"
    names = [c[0] for c in jarvis.calls]
    assert names.count("quiz_start") == 2 and jarvis.status == "done"
    events = [e["event"] for e in pilot.journal_tail(20)]
    assert (
        "self-quiz resumed after a restart" in events and "stage failed" not in events
    )


def test_a_long_answer_still_counts_and_a_full_memory_is_trimmed_and_retried(
    tmp_path, monkeypatch
):
    jarvis = FakeJarvis()
    original = jarvis.call

    def call(name, args):
        out = original(name, args)
        if name.endswith("workflow_done") and json.loads(out)["result"].get("passed"):
            data = json.loads(out)
            data["result"]["so_far"] = [
                "x" * 3000,
                "y" * 3000,
            ]  # longer than one tool result may be
            return json.dumps(data)
        return out

    monkeypatch.setattr(jarvis, "call", call)
    sent = []

    def lm(request):
        body = json.loads(request.content)
        sent.append(len(body["messages"]))
        if len(sent) == 1:
            return ScriptedLM()(request)
        if len(sent) == 2:
            return httpx.Response(400, text="context length of 4096 exceeded")
        return ScriptedLM()(request)

    pilot, *_ = make(tmp_path, jarvis=jarvis, lm=lm)
    pilot.work("run-1", "owner")
    assert jarvis.stages == ["2 of 3: Brainstorm"]  # advanced despite the long answer
    assert pilot.journal_tail(5)[-1]["event"] == "stage done"
    assert sent == [
        2,
        4,
        5,
    ]  # the overflow (2nd call) was trimmed and retried, not fatal


def test_too_long_wording():
    from free_claude_code.application.orb.autopilot import _too_long

    assert _too_long(
        "The number of tokens to keep from the initial prompt is greater than the context length"
    )
    assert _too_long("n_ctx exceeded")
    assert not _too_long("model crashed")


def test_the_autopilot_shows_the_model_its_screenshots(tmp_path, monkeypatch):
    jarvis = FakeJarvis()

    def call_rich(name, args):
        if name.endswith("desktop_screenshot"):
            jarvis.calls.append(("desktop_screenshot", {}))
            return "[screenshot attached: look at it]", ["data:image/jpeg;base64,QUJD"]
        return jarvis.call(name, args), []

    monkeypatch.setattr(jarvis, "call_rich", call_rich, raising=False)
    bodies = []

    def lm(request):
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            call = {
                "id": "s",
                "type": "function",
                "function": {"name": "jarvis__desktop_screenshot", "arguments": "{}"},
            }
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]},
            )
        return ScriptedLM()(request)

    pilot, *_ = make(tmp_path, jarvis=jarvis, lm=lm)
    pilot.work("run-1", "owner")
    look = bodies[1]["messages"][-1]
    assert look["role"] == "user" and look["content"][0]["type"] == "text"
    assert look["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"


def test_the_autopilot_stops_repeating_the_same_step(tmp_path):
    bodies = []

    def lm(request):
        bodies.append(json.loads(request.content))
        call = {
            "id": str(len(bodies)),
            "type": "function",
            "function": {
                "name": "jarvis__research_search",
                "arguments": '{"topic": "inverters"}',
            },
        }
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]}
        )

    pilot, jarvis, *_ = make(tmp_path, lm=lm)
    outcome = pilot.work("run-1", "owner")
    searches = [c for c in jarvis.calls if c[0] == "research_search"]
    assert len(searches) == 1  # run once; the repeats were refused, not run
    assert "NOT RUN" in bodies[2]["messages"][-1]["content"]
    assert (
        outcome == "retry" and len(bodies) == 4
    )  # gave up on the loop instead of 40 rounds
    assert any(e["event"] == "stuck repeating" for e in pilot.journal_tail(5))


def test_older_steps_are_saved_to_obsidian_before_they_are_trimmed(
    tmp_path, monkeypatch
):
    import free_claude_code.application.orb.autopilot as ap

    pilot, jarvis, _lm, studio = make(tmp_path)
    studio.brain().context_size = lambda: 6000
    monkeypatch.setattr(ap, "REPLY_TOKENS", 500)
    talk = iter(range(100))

    def chatty(request):
        n = next(talk)
        body = json.loads(request.content)
        if n < 6:
            call = {
                "id": f"r{n}",
                "type": "function",
                "function": {
                    "name": "jarvis__memory_recall",
                    "arguments": json.dumps({"q": f"{n}"}),
                },
            }
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]},
            )
        return ScriptedLM()(request) if body else None

    original = jarvis.call

    def call(name, args):
        return (
            ok("long result " + "z" * 6000)
            if name.endswith("memory_recall")
            else original(name, args)
        )

    monkeypatch.setattr(jarvis, "call", call)
    pilot._http = httpx.Client(transport=httpx.MockTransport(chatty))
    pilot.work("run-1", "owner")
    offloads = [c for c in jarvis.calls if c[0] == "memory_offload"]
    assert offloads and offloads[0][1]["title"].startswith("Steps on his own run-1")
    assert "long result" in offloads[0][1]["content"]
    assert any(
        e["event"] == "saved older steps to Obsidian" for e in pilot.journal_tail(30)
    )


def scripted(steps):
    """LM Studio answers from a list: (name, args) makes a tool call, ("text", s) writes text."""
    bodies = []

    def lm(request):
        bodies.append(json.loads(request.content))
        kind, value = steps.pop(0) if steps else ("text", "done")
        if kind == "text":
            message = {"content": value}
        else:
            message = {
                "content": "",
                "tool_calls": [
                    {
                        "id": str(len(bodies)),
                        "type": "function",
                        "function": {
                            "name": f"jarvis__{kind}",
                            "arguments": json.dumps(value),
                        },
                    }
                ],
            }
        return httpx.Response(200, json={"choices": [{"message": message}]})

    return lm, bodies


WRITE = ("workspace_write", {"file": "P/00 Plan.md", "content": "plan"})
DONE = ("workflow_done", {"summary": "planned"})


def test_a_tool_call_written_inside_think_still_runs_while_working_alone(tmp_path):
    call = json.dumps({"name": "jarvis__workspace_write", "arguments": WRITE[1]})
    lm, _ = scripted(
        [("text", f"<think>I will save it <tool_call>{call}</tool_call></think>"), DONE]
    )
    pilot, jarvis, *_ = make(tmp_path, lm=lm)
    assert pilot.work("run-1", "owner") == "advanced"
    assert ("workspace_write", WRITE[1]) in jarvis.calls


def test_reworded_searches_while_working_alone_are_refused(tmp_path):
    lm, bodies = scripted(
        [
            ("research_search", {"topic": "godot coyote time"}),
            ("research_search", {"topic": "coyote time godot"}),
            ("research_search", {"topic": "godot coyote time platformer"}),
            WRITE,
            DONE,
        ]
    )
    pilot, jarvis, *_ = make(tmp_path, lm=lm)
    assert pilot.work("run-1", "owner") == "advanced"
    assert [c for c in jarvis.calls if c[0] == "research_search"] == [
        ("research_search", {"topic": "godot coyote time"})
    ]
    assert bodies[2]["messages"][-1]["content"].startswith(
        "NOT RUN: you already searched for almost the same words"
    )


def test_a_stage_attempt_has_a_time_limit(tmp_path):
    now = [0.0]

    def timer():
        now[0] += 600.0  # every look at the clock: 10 minutes later
        return now[0]

    lm, bodies = scripted(
        [("research_search", {"topic": f"topic {i}"}) for i in range(40)]
    )
    pilot, jarvis, *_ = make(tmp_path, lm=lm, timer=timer)
    assert pilot.work("run-1", "owner") == "retry"
    assert len(bodies) < 5
    assert jarvis.calls[-1] == (
        "workflow_done",
        {"run_id": "run-1", "summary": "ran out of time for this attempt"},
    )


def test_jarvis_own_clicks_do_not_count_as_the_owner_coming_back(tmp_path):
    now = [1000.0]
    idle = [20 * 60.0]
    pilot, *_ = make(tmp_path, timer=lambda: now[0])
    pilot._idle = lambda: idle[0]
    pilot._run_call(
        {
            "id": "1",
            "type": "function",
            "function": {"name": "jarvis__desktop_click", "arguments": "{}"},
        },
        "run-1",
    )
    now[0] += 5.0
    idle[0] = 4.9  # Windows: last input 4.9 s ago, which was JARVIS's own click
    assert pilot.study_allowed() == (True, "")
    idle[0] = 0.5  # someone moved the mouse after the click: the owner
    assert pilot.study_allowed() == (False, "you are using the PC")


def test_a_think_that_fills_the_room_is_asked_to_decide_while_working_alone(tmp_path):
    from free_claude_code.application.orb.brain import DECIDE_NOW

    steps = [WRITE, DONE]
    bodies = []

    def lm(request):
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:  # Think used the whole room: no answer, no tool call
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"content": "<think>" + "hmm, maybe " * 300},
                            "finish_reason": "length",
                        }
                    ]
                },
            )
        name, args = steps.pop(0)
        call = {
            "id": str(len(bodies)),
            "type": "function",
            "function": {"name": f"jarvis__{name}", "arguments": json.dumps(args)},
        }
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]},
        )

    pilot, *_ = make(tmp_path, lm=lm)
    assert pilot.work("run-1", "owner") == "advanced"
    assert bodies[1]["messages"][-1]["content"] == DECIDE_NOW
    assert not any(
        "Keep going" in str(m.get("content")) for b in bodies for m in b["messages"]
    )


def test_jarvis_keeps_his_hands_off_while_the_owner_uses_the_pc(tmp_path):
    from free_claude_code.application.orb.autopilot import allowed_alone

    lm, bodies = scripted([("desktop_click", {"x": 10, "y": 20}), WRITE, DONE])
    pilot, jarvis, *_ = make(
        tmp_path, lm=lm, idle=5.0
    )  # the owner moved the mouse 5 s ago
    assert pilot.work("run-1", "owner") == "advanced"  # the rest of the work goes on
    assert "desktop_click" not in [c[0] for c in jarvis.calls]
    held = next(m for m in bodies[1]["messages"] if m["role"] == "tool")["content"]
    assert held.startswith("NOT RUN: the owner is using the mouse and keyboard")
    # The workflow is parked (no new attempt at the mouse step), but nothing else is frozen.
    asked = len(bodies)
    pilot.step()
    assert len(bodies) == asked and "leave the PC" in pilot.why
    assert "run-1" in pilot._held_runs()
    # A minute later the owner has left: the park ends and the workflow is picked again.
    pilot._idle = lambda: 20 * 60.0
    pilot._hold_until["run-1"] = pilot._timer() - 1
    assert "run-1" not in pilot._held_runs()
    assert pilot.pick() == ("run-1", "owner")
    # a store page that only exists so the owner can install an extension: never alone
    assert not allowed_alone("jarvis__youtube_transcript_extension_open")
