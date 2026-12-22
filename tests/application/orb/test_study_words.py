"""The owner's live test (2026-12-22): his first message was "jarvis_status", so the chat's tools held
nothing for studies. When he then said "stop dealate it" about the research JARVIS had just named,
JARVIS loaded tools and kept calling workflow_status for minutes. And JARVIS said a study was
running when it was set aside: the briefing at the start of a chat held only older notes.

Now the owner's words about stopping, carrying on or deleting a study bring those tools, and the
briefing ends with what is running and what is set aside right now."""

import json
from collections.abc import Mapping
from typing import Any

from free_claude_code.application.orb.brain import STUDY_TOOLS, about_study_change
from tests.application.orb.test_speed_opening import (
    TOOLS,
    Clock,
    Finder,
    brain_with,
    last_user_text,
    names,
)
from tests.application.orb.test_web_and_live import Model

WITH_STUDIES = [*TOOLS, *STUDY_TOOLS]


def test_stop_or_delete_about_a_study_brings_the_study_tools() -> None:
    model = Model(
        [{"content": "You are running a research workflow on Cafe website colours."}]
    )
    brain = brain_with(model, Finder(WITH_STUDIES), Clock())
    brain.ask("jarvis_status")
    brain.ask("stop dealate it")
    one, two = names(model.requests[0]), names(model.requests[-1])
    assert "workflow_set_aside" not in one
    assert two == [*one, *(n for n in STUDY_TOOLS if n not in one)]


def test_stop_about_something_else_keeps_the_tools_as_they_are() -> None:
    model = Model([{"content": "Playing your song now."}])
    brain = brain_with(model, Finder(WITH_STUDIES), Clock())
    brain.ask("play some music")
    brain.ask("stop it")
    assert names(model.requests[-1]) == names(model.requests[0])


def test_a_first_message_about_a_study_offers_them_from_the_start() -> None:
    model = Model()
    brain = brain_with(model, Finder(WITH_STUDIES), Clock())
    brain.ask("carry on with the godot study")
    assert set(STUDY_TOOLS) <= set(names(model.requests[0]))


def test_the_words_that_count() -> None:
    assert about_study_change("delete the cafe research")
    assert about_study_change("cancel that project")
    assert about_study_change("set it aside", "Studying: Godot tilemaps")
    assert not about_study_change("delete that file", "Saved your note.")
    assert not about_study_change("what are you studying?")


class Briefing(Finder):
    """An older note says the cafe research is at step 3; JARVIS's workflows say it is set aside."""

    def call_rich(
        self, name: str, arguments: Mapping[str, Any]
    ) -> tuple[str, list[str]]:
        if name == "memory_resume":
            self.calls.append((name, dict(arguments)))
            old = "## Earlier conversation\nCafe website colours is at step 3 of 9."
            return json.dumps({"ok": True, "result": old}), []
        if name == "workflow_status":
            self.calls.append((name, dict(arguments)))
            aside = {"title": "Cafe website colours", "stage": "3 of 9: Gather"}
            running = {"title": "Godot tilemaps", "stage": "2 of 9: Notes"}
            result = {"running": [running], "set_aside": [aside], "finished": []}
            return json.dumps({"ok": True, "result": result}), []
        return super().call_rich(name, arguments)


def test_the_briefing_ends_with_what_is_running_and_set_aside_now() -> None:
    model = Model()
    brain = brain_with(model, Briefing([*WITH_STUDIES, "memory_resume"]), Clock())
    brain.resumed = False
    brain.ask("hello")
    note = last_user_text(model.requests[0])
    now = note[note.index("right now") :]
    assert "Running: Godot tilemaps (2 of 9: Notes)" in now
    assert "Set aside by the owner, not running: Cafe website colours" in now
    assert note.index("Earlier conversation") < note.index("right now")


def test_no_studies_add_nothing_to_the_briefing() -> None:
    class Quiet(Briefing):
        def call_rich(
            self, name: str, arguments: Mapping[str, Any]
        ) -> tuple[str, list[str]]:
            if name == "workflow_status":
                empty = {"running": [], "set_aside": [], "finished": []}
                return json.dumps({"ok": True, "result": empty}), []
            return super().call_rich(name, arguments)

    model = Model()
    brain = brain_with(model, Quiet([*WITH_STUDIES, "memory_resume"]), Clock())
    brain.resumed = False
    brain.ask("hello")
    assert "right now" not in last_user_text(model.requests[0])
