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
from tests.application.orb.test_web_and_live import Model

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
