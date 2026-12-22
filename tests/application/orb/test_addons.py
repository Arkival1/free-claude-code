import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from free_claude_code.application.orb.addons import AddonInstaller, parse_link


def repo_zip(files: dict[str, str], top: str = "repo-main") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(f"{top}/{name}" if not name.startswith("../") else name, text)
    return buf.getvalue()


class FakeWeb:
    """Pretend GitHub, npm, PyPI and Hugging Face."""

    def __init__(self, repos: dict, npm=(), pypi=()):
        self.repos = repos
        self.npm: set[str] = set(npm)
        self.pypi: set[str] = set(pypi)
        self.seen: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.seen.append(url)
        host, path = request.url.host, request.url.path
        if host == "api.github.com":
            parts = path.strip("/").split("/")
            repo = self.repos[f"{parts[1]}/{parts[2]}"]
            if "git/trees" in path:
                return httpx.Response(
                    200,
                    json={"tree": [{"path": p, "type": "blob"} for p in repo["files"]]},
                )
            return httpx.Response(
                200,
                json={
                    "default_branch": "main",
                    "description": repo.get("about", ""),
                    "stargazers_count": repo.get("stars", 100),
                    "license": {"spdx_id": "MIT"},
                },
            )
        if host == "raw.githubusercontent.com":
            owner, name, _branch, *rest = path.strip("/").split("/")
            text = self.repos[f"{owner}/{name}"]["files"].get("/".join(rest))
            return (
                httpx.Response(200, text=text)
                if text is not None
                else httpx.Response(404)
            )
        if host == "codeload.github.com":
            owner, name = path.strip("/").split("/")[:2]
            return httpx.Response(200, content=self.repos[f"{owner}/{name}"]["zip"])
        if host == "registry.npmjs.org":
            name = path.strip("/").replace("%40", "@")
            if name in self.npm:
                return httpx.Response(
                    200,
                    json={
                        "keywords": ["mcp"],
                        "dist-tags": {"latest": "1.0.0"},
                        "versions": {
                            "1.0.0": {
                                "dependencies": {"@modelcontextprotocol/sdk": "1"}
                            }
                        },
                    },
                )
            return httpx.Response(404)
        if host == "pypi.org":
            return (
                httpx.Response(200, json={"info": {}})
                if path.split("/")[2] in self.pypi
                else httpx.Response(404)
            )
        if host == "datasets-server.huggingface.co":
            if path == "/size":
                return httpx.Response(
                    200,
                    json={
                        "size": {
                            "splits": [
                                {"config": "default", "split": "train", "num_rows": 130}
                            ]
                        }
                    },
                )
            if path == "/splits":
                return httpx.Response(
                    200, json={"splits": [{"config": "default", "split": "train"}]}
                )
            offset = int(request.url.params["offset"])
            rows = [
                {
                    "row": {
                        "question": f"How do I jump {n}?",
                        "answer": f"Press space {n}",
                    }
                }
                for n in range(offset, min(offset + 100, 130))
            ]
            return httpx.Response(200, json={"rows": rows})
        if host == "huggingface.co":
            return httpx.Response(
                200,
                json={
                    "cardData": {"pretty_name": "Game dev Q&A", "license": "cc-by-4.0"}
                },
            )
        return httpx.Response(404)


def make(tmp_path, web, which=None):
    mcp = tmp_path / ".lmstudio" / "mcp.json"
    mcp.parent.mkdir(parents=True)
    mcp.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "jarvis-clean-v3": {"command": "python", "args": ["server.py"]}
                }
            }
        )
    )
    inbox = tmp_path / "Knowledge Inbox"
    calls, runs, changes = [], [], []

    def jarvis(name, args):
        calls.append(name)
        if name == "knowledge_inbox_folder":
            return json.dumps({"ok": True, "result": {"folder": str(inbox)}})
        if name == "skills_list":  # JARVIS before 3.13: no folder for the owner's own
            return json.dumps({"ok": True, "result": {"skills": []}})
        waiting = [p for p in inbox.iterdir() if p.is_file()] if inbox.exists() else []
        notes = [{"file": p.name, "notes": [p.stem]} for p in waiting]
        for p in waiting:
            p.unlink()
        return json.dumps(
            {"ok": True, "result": {"imported": notes, "still_waiting": 0}}
        )

    def run(command, **kw):
        runs.append((command, kw["cwd"]))
        if command[:2] == ["uv", "venv"]:
            (Path(kw["cwd"]) / ".venv" / "bin").mkdir(parents=True)
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    installer = AddonInstaller(
        tmp_path / "addons",
        [mcp],
        http=httpx.Client(transport=httpx.MockTransport(web)),
        which=which or (lambda name: f"/usr/bin/{name}"),
        run=run,
        jarvis=jarvis,
        on_change=lambda: changes.append(1),
    )
    return (
        installer,
        mcp,
        inbox,
        SimpleNamespace(calls=calls, runs=runs, changes=changes),
    )


def test_links_are_recognised_and_others_refused():
    assert parse_link("https://github.com/acme/godot-mcp").kind == "github"
    assert (
        parse_link("https://github.com/acme/docs/tree/main/guides").subpath == "guides"
    )
    assert (
        parse_link("https://huggingface.co/datasets/acme/gamedev-qa").name
        == "gamedev-qa"
    )
    assert parse_link("https://www.npmjs.com/package/@acme/tool").name == "@acme/tool"
    assert parse_link("https://tools.example.com/mcp").kind == "remote_mcp"
    with pytest.raises(ValueError):
        parse_link("http://github.com/acme/x")
    with pytest.raises(ValueError):
        parse_link("https://example.com/whatever")


def test_a_published_mcp_server_runs_with_npx_and_is_added_after_install(tmp_path):
    web = FakeWeb(
        {
            "acme/godot-mcp": {
                "files": {
                    "package.json": json.dumps(
                        {
                            "name": "godot-mcp",
                            "dependencies": {"@modelcontextprotocol/sdk": "^1"},
                        }
                    ),
                    "README.md": "x",
                }
            }
        },
        npm={"godot-mcp"},
    )
    installer, mcp, _, seen = make(tmp_path, web)
    plan = installer.check("https://github.com/acme/godot-mcp")
    assert plan["kind"] == "mcp" and plan["runs"] == {
        "command": "/usr/bin/npx",
        "args": ["-y", "godot-mcp"],
    }
    assert "Nothing is installed yet" in plan["next"]
    assert (
        "godot-mcp" not in json.loads(mcp.read_text())["mcpServers"]
    )  # checking changes nothing
    out = installer.install(plan["plan_id"])
    servers = json.loads(mcp.read_text())["mcpServers"]
    assert (
        servers["godot-mcp"]["args"] == ["-y", "godot-mcp"]
        and "jarvis-clean-v3" in servers
    )
    assert list(mcp.parent.glob("mcp.backup-*.json")) and seen.changes == [1]
    assert (
        installer.installed()[0]["name"] == "godot-mcp" and out["server"] == "godot-mcp"
    )
    installer.remove("godot-mcp")
    assert "godot-mcp" not in json.loads(mcp.read_text())["mcpServers"]


def test_an_unpublished_python_mcp_is_built_in_its_own_folder_safely(tmp_path):
    pyproject = '[project]\nname = "blender-tools"\ndependencies = ["mcp>=1.2"]\n[project.scripts]\nblender-tools = "x:main"\n'
    web = FakeWeb(
        {
            "acme/blender": {
                "files": {"pyproject.toml": pyproject, "x.py": "print()"},
                "zip": repo_zip(
                    {
                        "pyproject.toml": pyproject,
                        "x.py": "print()",
                        "../../evil.py": "boom",
                    }
                ),
            }
        }
    )
    installer, mcp, _, seen = make(tmp_path, web)
    plan = installer.check("https://github.com/acme/blender")
    assert plan["kind"] == "mcp" and any("uv venv" in s for s in plan["steps"])
    assert any("build steps" in w for w in plan["warnings"])
    installer.install(plan["plan_id"])
    folder = tmp_path / "addons" / "tools" / "blender-tools"
    assert (folder / "x.py").exists() and not (tmp_path / "evil.py").exists()
    assert [r[0][:2] for r in seen.runs] == [["uv", "venv"], ["uv", "pip"]]
    entry = json.loads(mcp.read_text())["mcpServers"]["blender-tools"]
    assert entry["command"].endswith("blender-tools") and entry["cwd"] == str(folder)


def test_a_knowledge_repo_and_a_skill_pack_become_jarvis_notes(tmp_path):
    docs = {
        "README.md": "# Game dev links\nGodot, Unity, Blender.",
        "docs/animation.md": "Animate with tweens.",
        "docs-animation.md": "Same name once made safe: kept as a second file.",
        "data/levels.json": "{}",
        "build.py": "x",
    }
    skills = {
        "godot/SKILL.md": "# Godot skill\nUse scenes.",
        "godot/guide.md": "More.",
        "README.md": "Skills",
    }
    web = FakeWeb(
        {
            "acme/awesome-gamedev": {"files": docs, "zip": repo_zip(docs)},
            "acme/skills": {"files": skills, "zip": repo_zip(skills)},
        }
    )
    installer, _, _, seen = make(tmp_path, web)
    plan = installer.check("https://github.com/acme/awesome-gamedev")
    assert plan["kind"] == "knowledge"
    out = installer.install(plan["plan_id"])
    assert (
        out["files_copied"] == 4 and out["notes_imported"] == 4
    )  # three .md (two had the same name: both kept) + .json as text; not build.py
    assert "knowledge_import" in seen.calls
    assert not (
        tmp_path / "addons" / "tools" / "awesome-gamedev"
    ).exists()  # the text lives in Obsidian now
    plan = installer.check("https://github.com/acme/skills")
    assert plan["kind"] == "skills"
    assert (
        installer.install(plan["plan_id"])["files_copied"] == 2
    )  # SKILL.md + its guide, not the README


def test_a_link_to_one_folder_adds_only_that_folder(tmp_path):
    docs = {
        "guides/jumping.md": "Coyote time.",
        "guides/walking.md": "Speed.",
        "other/secret.md": "Not asked for.",
        "README.md": "Everything",
    }
    web = FakeWeb({"acme/docs": {"files": docs, "zip": repo_zip(docs)}})
    installer, _, _, _ = make(tmp_path, web)
    plan = installer.check("https://github.com/acme/docs/tree/main/guides")
    assert plan["title"] == "acme/docs/guides"
    assert installer.install(plan["plan_id"])["files_copied"] == 2


def test_a_hugging_face_dataset_goes_into_knowledge(tmp_path):
    installer, _, _, _ = make(tmp_path, FakeWeb({}))
    plan = installer.check("https://huggingface.co/datasets/acme/gamedev-qa")
    assert plan["kind"] == "dataset" and plan["about"] == "Game dev Q&A"
    out = installer.install(plan["plan_id"])
    assert out["rows"] == 130 and out["files_copied"] == 2  # 100 rows per note


def test_missing_node_blocks_the_install_and_non_mcp_packages_are_refused(tmp_path):
    web = FakeWeb(
        {
            "acme/godot-mcp": {
                "files": {
                    "package.json": json.dumps(
                        {
                            "name": "godot-mcp",
                            "dependencies": {"@modelcontextprotocol/sdk": "^1"},
                        }
                    )
                }
            }
        },
        npm={"godot-mcp"},
    )
    web.pypi.add("requests")  # a real package, but not an MCP server
    installer, _, _, _ = make(tmp_path, web, which=lambda name: None)
    plan = installer.check("https://github.com/acme/godot-mcp")
    assert plan["needs"] and "nodejs.org" in plan["needs"][0]
    with pytest.raises(ValueError, match="First"):
        installer.install(plan["plan_id"])
    with pytest.raises(ValueError, match="does not look like an MCP server"):
        installer.check("https://pypi.org/project/requests/")
    with pytest.raises(ValueError, match="too old"):
        installer.install("nope")


def test_two_links_with_the_same_name_each_keep_their_own_entry(tmp_path):
    a = {"README.md": "# Awesome game dev A\nGodot links."}
    b = {"README.md": "# Awesome game dev B\nUnity links."}
    web = FakeWeb(
        {
            "alice/awesome-gamedev": {"files": a, "zip": repo_zip(a)},
            "bob/awesome-gamedev": {"files": b, "zip": repo_zip(b)},
        }
    )
    installer, _, _, _ = make(tmp_path, web)
    first = installer.check("https://github.com/alice/awesome-gamedev")
    installer.install(first["plan_id"])
    second = installer.check("https://github.com/bob/awesome-gamedev")
    assert second["name"] == "awesome-gamedev-2"
    installer.install(second["plan_id"])
    again = installer.check(
        "https://github.com/alice/awesome-gamedev"
    )  # the same link again: same entry
    assert again["name"] == "awesome-gamedev"
    installer.install(again["plan_id"])
    names = sorted(r["name"] for r in installer.installed())
    assert names == ["awesome-gamedev", "awesome-gamedev-2"]


def test_a_dataset_reads_all_its_rows_and_safe_links_are_marked_for_auto_install(
    tmp_path,
):
    installer, _, _, _ = make(tmp_path, FakeWeb({}))
    plan = installer.check("https://huggingface.co/datasets/acme/gamedev-qa")
    assert plan["steps"][0].startswith("Read all 130 rows") and plan["auto"] is True


def test_install_all_and_update_all(tmp_path):
    docs = {"README.md": "# Godot links\nScenes and nodes."}
    web = FakeWeb(
        {
            "acme/godot-links": {"files": docs, "zip": repo_zip(docs)},
            "acme/godot-mcp": {
                "files": {
                    "package.json": json.dumps(
                        {
                            "name": "godot-mcp",
                            "dependencies": {"@modelcontextprotocol/sdk": "^1"},
                        }
                    )
                }
            },
        },
        npm={"godot-mcp"},
    )
    installer, _, _, _ = make(tmp_path, web)
    knowledge = installer.check("https://github.com/acme/godot-links")
    tool = installer.check("https://github.com/acme/godot-mcp")
    assert (
        knowledge["auto"] is True and tool["auto"] is False
    )  # code never installs by itself
    out = installer.install_many([knowledge["plan_id"], "missing", tool["plan_id"]])
    assert [o["ok"] for o in out] == [
        True,
        False,
        True,
    ]  # one failing does not stop the rest
    updated = installer.update_all()
    assert len(updated) == 2 and all(o["ok"] for o in updated)


class _FailingInstaller:
    """An Add-from-link installer whose install always fails (e.g. the download broke)."""

    def __init__(self) -> None:
        self._plans = {
            "p1": SimpleNamespace(title="alice/awesome-gamedev", source="github")
        }
        self.installing: dict[str, str] = {}

    def install(self, plan_id: str) -> dict:
        raise RuntimeError("download failed: connection reset")

    def installed(self) -> list:
        return []


def test_a_failed_add_from_link_install_stays_listed_with_its_reason():
    """The owner's live test: an entry vanished when its install failed. It must stay,
    marked 'failed' with the reason, and its plan kept so 'Try again' can re-run it."""
    import time

    from free_claude_code.application.orb.studio import OrbStudio

    studio = OrbStudio(lambda: "http://127.0.0.1:1234/v1")
    setattr(studio, "_addons", _FailingInstaller())  # noqa: B010
    setattr(studio, "addon_results", {})  # noqa: B010
    studio.install_addon("p1")
    for _ in range(500):  # the background install fails fast; wait for it
        if studio.addon_results.get("p1", {}).get("status") != "installing":
            break
        time.sleep(0.01)
    res = studio.addon_status()["results"]["p1"]
    assert res["status"] == "failed"
    assert "download failed" in res["error"]
    assert res["title"] == "alice/awesome-gamedev"  # the entry did not vanish
    plans = studio._addons._plans  # still there, so Try again works
    assert "p1" in plans
