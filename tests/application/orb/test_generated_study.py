"""Generated tests for when and what the autopilot studies.

Study hours (including across midnight), the settings the owner types, the decision "may he study
now?" (switched on, charger, hours, idle time, his own clicks), and what he picks: the owner's
workflows first, never one that is resting after errors or waiting for the owner's mouse, and
study only when studying is allowed. Each input is seeded and is its own test.
"""

import random
import time
from datetime import datetime, timedelta
from typing import Any

import pytest

from free_claude_code.application.orb.autopilot import OWN_INPUT_SLACK, in_hours
from tests.application.orb.test_autopilot import make


def _cases(name: str, count: int) -> list[Any]:
    base = sum(ord(c) for c in name) * 7919
    return [pytest.param(base + i, id=f"{name}-{i}") for i in range(count)]


def _minutes(spec: str) -> tuple[int, int]:
    a, b = spec.split("-")
    h1, m1 = (int(x) for x in a.split(":"))
    h2, m2 = (int(x) for x in b.split(":"))
    return h1 * 60 + m1, h2 * 60 + m2


def _reference(spec: str, now: datetime) -> bool:
    """What a study window means: [start, end), wrapping past midnight when end < start."""
    start, end = _minutes(spec)
    minute = now.hour * 60 + now.minute
    if start <= end:
        return start <= minute < end
    return minute >= start or minute < end


def _spec(r: random.Random) -> str:
    return f"{r.randint(0, 23):02d}:{r.choice([0, 15, 30, 45, r.randint(0, 59)]):02d}-{r.randint(0, 23):02d}:{r.randint(0, 59):02d}"


@pytest.mark.parametrize("seed", _cases("study-hours", 400))
def test_study_hours_mean_exactly_the_window_even_across_midnight(seed: int) -> None:
    r = random.Random(seed)
    spec = _spec(r)
    day = datetime(2026, 12, 7)
    for _ in range(12):
        now = day + timedelta(minutes=r.randint(0, 24 * 60 - 1))
        assert in_hours(spec, now) is _reference(spec, now), (spec, now.time())
    for odd in ("", "always", "9-5", "25:00", None):
        assert in_hours(odd or "", day)  # empty or unreadable: any time


@pytest.mark.parametrize("seed", _cases("study-settings", 300))
def test_the_owners_study_settings_are_checked_before_they_are_kept(
    seed: int, tmp_path: Any
) -> None:
    r = random.Random(seed)
    pilot, *_ = make(tmp_path)
    h1, h2 = r.randint(0, 40), r.randint(0, 40)
    m1, m2 = r.randint(0, 99), r.randint(0, 99)
    spec = f"{h1:02d}:{m1:02d}-{h2:02d}:{m2:02d}"
    valid = h1 <= 23 and h2 <= 23 and m1 <= 59 and m2 <= 59
    if valid:
        assert pilot.update_settings({"study_hours": spec})["study_hours"] == spec
    else:
        with pytest.raises(ValueError):
            pilot.update_settings(
                {"study_hours": spec}
            )  # "25:00" or "09:75" is never a study window
        assert pilot.settings["study_hours"] != spec
    idle = r.choice([-5, 0, 1, 5, 240, 241, 10_000])
    assert 1 <= pilot.update_settings({"idle_minutes": idle})["idle_minutes"] <= 240
    flag = r.choice([0, 1, "", "yes", True, False])
    assert pilot.update_settings({"study": flag})["study"] is bool(flag)
    before = dict(pilot.settings)
    pilot.update_settings({"not_a_setting": 1, "study": None})
    assert pilot.settings == before  # unknown keys and None change nothing


@pytest.mark.parametrize("seed", _cases("study-allowed", 500))
def test_he_studies_only_when_every_rule_allows_it(seed: int, tmp_path: Any) -> None:
    r = random.Random(seed)
    idle = r.choice([None, 0.0, 30.0, 4 * 60.0, 6 * 60.0, 3600.0])
    pilot, *_ = make(tmp_path, idle=idle)
    on_battery = r.random() < 0.3
    pilot._battery = lambda: on_battery
    now = datetime(2026, 12, 7, r.randint(0, 23), r.randint(0, 59))
    pilot._clock = lambda: now
    settings = {
        "study": r.random() < 0.8,
        "plugged_in_only": r.random() < 0.6,
        "study_hours": r.choice(["", _spec(r)]),
        "keep_going_while_used": r.random() < 0.3,
        "idle_minutes": r.choice([1, 5, 10]),
    }
    pilot.settings.update(settings)
    clicked_just_now = r.random() < 0.3
    if clicked_just_now and idle is not None:
        pilot._own_input_at = (
            pilot._timer() - idle + OWN_INPUT_SLACK / 2
        )  # his own click, a moment ago
    else:
        pilot._own_input_at = None
    allowed, why = pilot.study_allowed()
    if not settings["study"]:
        assert not allowed and "switched off" in why
    elif settings["plugged_in_only"] and on_battery:
        assert not allowed and "battery" in why
    elif settings["study_hours"] and not _reference(settings["study_hours"], now):
        assert not allowed and "study hours" in why
    elif settings["keep_going_while_used"] or idle is None:
        assert allowed
    elif idle < settings["idle_minutes"] * 60 and not clicked_just_now:
        assert not allowed and "using the PC" in why
    else:
        assert allowed, (
            settings,
            idle,
            clicked_just_now,
            why,
        )  # away long enough, or it was his own click


@pytest.mark.parametrize("seed", _cases("study-pick", 300))
def test_he_picks_the_owners_work_first_and_never_resting_or_held_work(
    seed: int, tmp_path: Any
) -> None:
    r = random.Random(seed)
    pilot, *_ = make(tmp_path)
    runs = [
        {
            "run_id": f"run-{i}",
            "status": r.choice(["active", "active", "done"]),
            "title": f"T{i}",
        }
        for i in range(r.randint(0, 6))
    ]
    study_runs = [x["run_id"] for x in runs if r.random() < 0.4]
    pilot.study_runs = list(study_runs)
    now = time.monotonic()
    resting = {x["run_id"] for x in runs if r.random() < 0.25}
    pilot._skip_until = dict.fromkeys(resting, now + 600)
    held = {x["run_id"] for x in runs if r.random() < 0.2}
    pilot._hold_until = {rid: pilot._timer() + 60 for rid in held}
    may_study = r.random() < 0.5
    pilot.study_allowed = lambda: (
        may_study,
        "" if may_study else "you are using the PC",
    )
    started: list[str] = []

    def tool(name: str, args: Any = None) -> dict[str, Any]:
        if name == "workflow_status":
            return {"running": runs}
        if name == "study_start":
            started.append("new")
            return {"run_id": "run-new", "studying": "Fresh topic"}
        return {}

    pilot._tool = tool
    picked = pilot.pick()
    usable = [
        x["run_id"]
        for x in runs
        if x["status"] == "active" and x["run_id"] not in resting | held
    ]
    owner = [rid for rid in usable if rid not in study_runs]
    study = [rid for rid in usable if rid in study_runs]
    if owner:
        assert picked == (
            owner[0],
            "owner",
        )  # the owner's own workflows always come first
    elif not may_study:
        assert (
            picked is None and not started
        )  # never starts studying when it is not allowed
    elif study:
        assert picked == (study[0], "study")
    else:
        assert picked == ("run-new", "study") and started == ["new"]
    if picked:
        assert picked[0] not in resting | held
