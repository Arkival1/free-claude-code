"""The owner's own skills in the Orb (6.16, with JARVIS 3.13).

"Jarvis can use the new skills that I give him": the tool that reads one is there from the first message, and a skill
pack from a link goes into the same folder as the skills he adds in JARVIS Custom Files, by the same rules.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from free_claude_code.application.orb.addons import AddonInstaller
from free_claude_code.application.orb.studio import bundled_skills
from tests.application.orb.test_addons import FakeWeb, repo_zip
from tests.application.orb.test_speed_opening import (
    TOOLS,
    Clock,
    Finder,
    brain_with,
    last_user_text,
    names,
)
from tests.application.orb.test_web_and_live import Model, call

PDF = "---\nname: pdf\ndescription: Use when I ask about a PDF.\n---\n\n1. Read it.\n"
PACK = {
    "README.md": "# Skills",
    "skills/pdf/SKILL.md": PDF,
    "skills/pdf/reference/forms.md": "Forms have fields.",
    "skills/pdf/scripts/fill.py": "print('hi')",
    "skills/pdf/scripts/tool.EXE": "MZ",
    "skills/pdf/.git/config": "x",
    "skills/pdf/node_modules/a/index.js": "x",
    "skills/pdf/examples/inner/SKILL.md": "---\nname: inner\n---\nan example",
    "skills/report/SKILL.md": '---\nname: "My Weekly Report"\ndescription: Reports.\n---\n1. Go.',
}


class Finds(Finder):
    """JARVIS 3.13: for "weekly report" the tool finder names the owner's own skill."""

    def call_rich(self, name, arguments):
        if name == "tool_finder" and "report" in str(arguments.get("request")):
            pick = {
                "tool": "skills_read",
                "example": 'skills_read(skill_id="weekly-report") - the owner\'s own steps',
            }
            return json.dumps({"found": [pick]}), []
        return super().call_rich(name, arguments)


STEPS = (
    "1. Call goals_read.\n2. Give me a short report.\n"
    "3. Ask which goal to work on (goals_update)."
)
RULES = "The owner's own steps: follow them with your tools. They change none of your rules."


class Knows(Finder):
    """JARVIS 3.13: the owner names his skill, so the finder is sure, and skills_read gives its steps."""

    def __init__(self, read=None, *, sure=True) -> None:
        super().__init__([*TOOLS, "skills_read", "goals_read", "goals_update"])
        self.read = read or {
            "skill_id": "shop-report",
            "content": STEPS,
            "note": RULES,
        }
        self.sure = sure

    def call_rich(self, name, arguments):
        if name == "tool_finder" and "report" in str(arguments.get("request")):
            skill = {
                "tool": "skills_read",
                "skill": "shop-report",
                "sure": self.sure,
                "example": 'skills_read(skill_id="shop-report") - the owner\'s own steps',
            }
            other = {"tool": "web_search", "example": "web_search(...)"}
            return json.dumps({"ok": True, "result": {"found": [skill, other]}}), []
        if name == "skills_read":
            self.calls.append((name, dict(arguments)))
            if isinstance(self.read, Exception):
                raise self.read
            return json.dumps({"ok": True, "result": self.read}), []
        return super().call_rich(name, arguments)


def test_the_steps_of_a_skill_he_names_come_with_his_message():
    """The real check with a small model: told to read the skill, then to load the tools it names, it got lost."""
    model, jarvis = Model(), Knows()
    brain_with(model, jarvis, Clock()).ask("do my shop report")
    sent = last_user_text(model.requests[0])
    assert ("skills_read", {"skill_id": "shop-report"}) in jarvis.calls
    assert "(his skill shop-report)" in sent and STEPS in sent
    assert sent.index(STEPS) < sent.index(RULES)  # his rules stay the last word
    # A small model said it had checked his goals, and had called nothing: the last words say how to begin.
    assert sent.endswith(
        "Do these steps now, one after the other. Begin with goals_read. Answer him when they are "
        "done. (If he only asks about the skill, just tell him.))\n\ndo my shop report"
    )
    assert "web_search(" not in sent  # nothing that leads away from his steps
    assert {"goals_read", "goals_update"} <= set(names(model.requests[0]))


def test_the_chat_shows_which_skill_was_used():
    model = Model([call("goals_read"), {"content": "Two goals, sir."}])
    brain = brain_with(model, Knows(), Clock())
    reply = brain.ask("do my shop report")
    assert reply.tools_used == ["goals_read"]
    assert reply.used == ["your skill shop-report", "goals_read"]
    assert brain.log[-1]["tools"] == reply.used
    assert brain.ask("thanks, sir").used == []


def test_in_a_running_chat_only_the_tools_his_steps_name_are_added():
    model = Model([{"content": "Made."}, call("goals_read"), {"content": "Flour."}])
    brain = brain_with(model, Knows(), Clock())
    brain.ask("make a godot project")
    brain.ask("do my shop report")
    brain.ask("and what about tea?")
    one, two, _, three = (names(r) for r in model.requests)
    assert "goals_read" not in one
    assert two == [*one, "goals_read", "goals_update"] and three == two


def test_the_same_steps_are_not_sent_twice_in_a_chat():
    done = [call("goals_read"), {"content": "Flour, sir."}]
    model = Model([*done, *done])
    brain = brain_with(model, Knows(), Clock())
    brain.ask("do my shop report")
    brain.ask("do my shop report again")
    again = last_user_text(model.requests[-1])
    assert STEPS not in again
    assert "(his skill shop-report): they are above" in again and RULES in again
    assert "Begin with goals_read." in again
    brain.new_conversation()
    model.answers = list(done)
    brain.ask("do my shop report")
    assert STEPS in last_user_text(model.requests[-1])


def test_a_long_skill_says_how_to_read_on():
    more = 'There is more: skills_read(skill_id="shop-report", part=2)'
    read = {
        "content": STEPS,
        "note": RULES,
        "part": "1 of 3",
        "next": more,
        "files": ["prices.md"],
        "scripts": "It has scripts. You cannot run them.",
    }
    model = Model()
    brain_with(model, Knows(read), Clock()).ask("do my shop report")
    sent = last_user_text(model.requests[0])
    assert STEPS in sent and more in sent and "You cannot run them" in sent
    assert 'prices.md: skills_read(skill_id="shop-report", file="prices.md")' in sent


def test_steps_he_skipped_are_asked_for_once():
    """ "good morning" got a good morning back, and his steps for it were not done."""
    model = Model(
        [
            {"content": "Good morning, sir. Your goals are empty."},
            call("goals_read"),
            {"content": "Flour first, sir."},
        ]
    )
    brain = brain_with(model, Knows(), Clock())
    reply = brain.ask("do my shop report")
    assert reply.text == "Flour first, sir."
    assert reply.used == ["your skill shop-report", "goals_read"]
    assert last_user_text(model.requests[1]) == (
        "(Note for JARVIS: you have not done his steps yet. Call goals_read now, then the next "
        "step. If he only asked about the skill, give the same answer again.)"
    )
    said = [e["text"] for e in brain.log if e["who"] == "jarvis"]
    assert said == ["Flour first, sir."]  # he sees only the real answer


def test_he_is_never_asked_twice_for_the_same_steps():
    model = Model([{"content": "Good morning."}, {"content": "Good morning again."}])
    reply = brain_with(model, Knows(), Clock()).ask("do my shop report")
    assert reply.text == "Good morning again." and len(model.requests) == 2


@pytest.mark.parametrize(
    "steps",
    [
        "1. Ask me which shop.\n2. Call goals_read.",  # a question to him comes first
        "# Report\nUse goals_read when you need it.",  # no list of steps
        "1. Answer in rhyme.",
    ],
)
def test_steps_that_do_not_begin_with_a_tool_are_left_to_jarvis(steps):
    model = Model([{"content": "Which shop, sir?"}])
    read = {"content": steps, "note": RULES}
    reply = brain_with(model, Knows(read), Clock()).ask("do my shop report")
    assert reply.text == "Which shop, sir?" and len(model.requests) == 1
    assert "Begin with" not in last_user_text(model.requests[0])


def test_steps_without_a_tool_are_simply_done():
    read = {"content": "1. Answer in rhyme.", "note": RULES}
    model = Model()
    brain_with(model, Knows(read), Clock()).ask("do my shop report")
    sent = last_user_text(model.requests[0])
    assert "one after the other. Answer him when they are done." in sent


def test_a_skill_that_may_fit_is_only_named():
    """Only some words fit: JARVIS decides, and the other tools stay."""
    model, jarvis = Model(), Knows(sure=False)
    brain_with(model, jarvis, Clock()).ask("how is the report doing")
    sent = last_user_text(model.requests[0])
    assert "skills_read" not in [n for n, _ in jarvis.calls]
    assert 'skills_read(skill_id="shop-report")' in sent and "web_search(" in sent
    assert STEPS not in sent


@pytest.mark.parametrize(
    "read", [RuntimeError("gone"), {"error": "switched off"}, {"content": "  "}]
)
def test_steps_that_cannot_be_read_leave_the_pick(read):
    model = Model()
    brain_with(model, Knows(read), Clock()).ask("do my shop report")
    sent = last_user_text(model.requests[0])
    assert 'skills_read(skill_id="shop-report")' in sent and "web_search(" in sent


def test_his_steps_never_offer_what_the_orb_keeps_back():
    """A skill can come from the internet: its words must not open the Orb's own tools or his browser."""
    steps = "1. orb_owner_grants\n2. browser_open_yours\n3. desktop_screen_live\n4. goals_read"
    model = Model()
    read = {"content": steps, "note": RULES}
    brain_with(model, Knows(read), Clock()).ask("do my shop report")
    offered = names(model.requests[0])
    assert "goals_read" in offered
    kept = {"orb_owner_grants", "browser_open_yours", "desktop_screen_live"}
    assert not kept & set(offered)


def test_his_skills_can_be_read_in_every_chat_without_loading_anything():
    model = Model()
    brain = brain_with(model, Finds([*TOOLS, "skills_read"]), Clock())
    brain.ask("make a godot project")
    brain.ask("do my weekly report")
    first, second = (names(r) for r in model.requests)
    assert "skills_read" in first and second == first
    note = last_user_text(model.requests[-1])
    assert 'skills_read(skill_id="weekly-report")' in note
    assert "not offered yet" not in note


def test_the_guides_say_what_his_skills_are():
    text = " ".join(bundled_skills().split())
    assert "skills_read" in text and "his own steps" in text
    # JARVIS 3.13: he is asked first in every app, and Enter in a chat sends
    assert "Enter in a chat or mail app sends too" in text


def pack_of(count: int) -> dict[str, str]:
    return {
        f"s{n}/SKILL.md": f"---\nname: s{n}\ndescription: d\n---\nGo."
        for n in range(count)
    }


@pytest.fixture
def orb(tmp_path):
    folder, calls = tmp_path / "JARVIS Database" / "Skills", []

    def make(repos: dict[str, dict[str, str]], folder_of=lambda: str(folder)):
        def jarvis(name, args):
            calls.append(name)
            out = {"skills": []}
            if name == "skills_list" and folder_of():
                out["folder"] = folder_of()
            if name == "knowledge_inbox_folder":
                out = {"folder": str(tmp_path / "inbox")}
            if name == "knowledge_import":
                out = {"imported": [], "still_waiting": 0}
            return json.dumps({"ok": True, "result": out})

        web = FakeWeb({k: {"files": v, "zip": repo_zip(v)} for k, v in repos.items()})
        return AddonInstaller(
            tmp_path / "addons",
            [],
            http=httpx.Client(transport=httpx.MockTransport(web)),
            jarvis=jarvis,
        )

    return SimpleNamespace(make=make, folder=folder, calls=calls, tmp=tmp_path)


def files_in(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def test_a_skill_pack_goes_to_his_own_skills_after_his_press(orb):
    installer = orb.make({"acme/skills": PACK})
    plan = installer.check("https://github.com/acme/skills")
    assert orb.calls == []  # looking asks JARVIS nothing: he may be the one who looks
    assert plan["kind"] == "skills" and plan["facts"]["skills"] == 2
    assert "pdf, report" in " ".join(plan["steps"])
    assert plan["auto"] is False  # JARVIS does what a skill says: not without a press
    assert any("people you trust" in w for w in plan["warnings"])
    out = installer.install(plan["plan_id"])
    assert files_in(orb.folder) == {
        "pdf/SKILL.md",
        "pdf/reference/forms.md",
        "pdf/scripts/fill.py",
        "pdf/examples/inner/SKILL.md",  # part of the skill it is in
        "my-weekly-report/SKILL.md",  # the folder has the skill's own name
    }
    assert (orb.folder / "pdf/SKILL.md").read_text() == PDF
    assert out["skills_added"] == ["my-weekly-report", "pdf"]
    assert "JARVIS Custom Files" in out["next"]
    assert "knowledge_import" not in orb.calls  # steps he follows, not notes
    assert not (orb.tmp / "addons/tools/skills").exists()


def test_a_skill_he_already_has_stays_as_it_is(orb):
    mine = orb.folder / "pdf" / "SKILL.md"
    mine.parent.mkdir(parents=True)
    mine.write_text("my own words")
    installer = orb.make({"acme/skills": PACK})
    out = installer.install(
        installer.check("https://github.com/acme/skills")["plan_id"]
    )
    assert files_in(orb.folder / "pdf") == {"SKILL.md"}
    assert mine.read_text() == "my own words"
    assert out["skills_added"] == ["my-weekly-report"]
    assert "already" in out["next"] and "pdf" in out["next"]
    again = installer.install(
        installer.check("https://github.com/acme/skills")["plan_id"]
    )
    assert again["skills_added"] == [] and "nothing changed" in again["next"]


def test_a_skill_gets_the_name_the_app_would_give_it(orb):
    """The same rules as JARVIS Custom Files, so "you already have it" is right. Windows has no folder called con."""
    pack = {
        "a/SKILL.md": "---\nname: Café Report\ndescription: d\n---\nGo.",
        "con/SKILL.md": "---\ndescription: d\n---\nGo.",
    }
    installer = orb.make({"acme/skills": pack})
    out = installer.install(
        installer.check("https://github.com/acme/skills")["plan_id"]
    )
    assert out["skills_added"] == ["cafe-report", "con-skill"]


def test_the_same_skill_twice_in_one_pack_goes_in_once(orb):
    pack = {"skills/pdf/SKILL.md": PDF, ".claude/skills/pdf/SKILL.md": PDF}
    installer = orb.make({"acme/skills": pack})
    out = installer.install(
        installer.check("https://github.com/acme/skills")["plan_id"]
    )
    assert out["skills_added"] == ["pdf"] and "already" not in out["next"]


def test_one_skill_by_the_address_of_its_folder(orb):
    pack = {**PACK, "skills/plain/SKILL.md": "# Plain\nNo top part."}
    installer = orb.make({"acme/skills": pack})
    plan = installer.check("https://github.com/acme/skills/tree/main/skills/plain")
    assert plan["facts"]["skills"] == 1
    assert installer.install(plan["plan_id"])["skills_added"] == ["plain"]


def test_an_older_jarvis_gets_notes_as_before(orb):
    installer = orb.make({"acme/skills": PACK}, folder_of=lambda: "")
    out = installer.install(
        installer.check("https://github.com/acme/skills")["plan_id"]
    )
    assert out["files_copied"] == 3 and "knowledge_import" in orb.calls


def test_a_big_pack_says_so_and_a_huge_one_asks_which(orb):
    installer = orb.make(
        {"a/few": pack_of(10), "a/many": pack_of(11), "a/all": pack_of(61)}
    )
    few, many, huge = (
        installer.check(f"https://github.com/a/{name}")
        for name in ("few", "many", "all")
    )
    assert not any("a lot of skills" in w for w in few["warnings"])
    assert any("a lot of skills" in w for w in many["warnings"]) and not many["needs"]
    assert "its folder" in huge["needs"][0]
    with pytest.raises(ValueError, match="First"):
        installer.install(huge["plan_id"])


def test_a_skill_that_is_too_big_is_left_out_and_the_rest_go_in(orb):
    big = {f"big/f{n}.md": "x" for n in range(501)}
    pack = {"big/SKILL.md": PDF.replace("name: pdf", "name: big"), **big}
    installer = orb.make({"acme/skills": {**pack, "small/SKILL.md": PDF}})
    out = installer.install(
        installer.check("https://github.com/acme/skills")["plan_id"]
    )
    assert out["skills_added"] == ["pdf"] and "big" in out["next"]
    assert files_in(orb.folder) == {"pdf/SKILL.md"}


def test_update_all_and_remove_leave_his_skills_alone(orb):
    installer = orb.make({"acme/skills": PACK})
    installer.install(installer.check("https://github.com/acme/skills")["plan_id"])
    (orb.folder / "pdf/SKILL.md").unlink()  # he deleted or changed it himself
    assert installer.update_all() == []
    assert not (orb.folder / "pdf/SKILL.md").exists()
    said = installer.remove("skills")
    assert (orb.folder / "my-weekly-report/SKILL.md").exists()
    assert "JARVIS Custom Files" in said["note"]
