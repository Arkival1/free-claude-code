"""Magnitude and LM Studio, both first-class (docs/superpowers/specs/2026-12-18-rag-logins-live-desktop-design.md,
Part 0): the Orb keeps its own tool-server list, so LM Studio can be closed or uninstalled."""

import json
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

from free_claude_code.application.orb.addons import AddonInstaller
from free_claude_code.application.orb.toolbox import (
    McpToolbox,
    fcc_mcp_path,
    sync_mcp_lists,
)
from free_claude_code.config import paths

JARVIS = {
    "command": "C:/JARVIS/.venv/Scripts/python.exe",
    "args": ["C:/JARVIS/server.py"],
}
GODOT = {"command": "npx", "args": ["godot-mcp"]}


def write(path: Path, servers: dict, *, bom: bool = False) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"mcpServers": servers})
    path.write_text(("\ufeff" if bom else "") + text, encoding="utf-8")
    return path.read_bytes()


def servers_in(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))["mcpServers"]


def test_the_orbs_list_lives_in_fccs_folder() -> None:
    assert fcc_mcp_path() == paths.config_dir_path() / "mcp.json"


def test_first_start_copies_lmstudios_list(tmp_path: Path) -> None:
    lms, fcc = tmp_path / "lms" / "mcp.json", tmp_path / "fcc" / "mcp.json"
    before = write(lms, {"jarvis-clean-v3": JARVIS})
    assert sync_mcp_lists(fcc, [lms]) == fcc
    assert servers_in(fcc) == {"jarvis-clean-v3": JARVIS}
    assert lms.read_bytes() == before  # LM Studio's file is never written


def test_servers_added_in_lmstudio_show_up_in_the_orb(tmp_path: Path) -> None:
    lms, fcc = tmp_path / "lms" / "mcp.json", tmp_path / "fcc" / "mcp.json"
    write(fcc, {"jarvis-clean-v3": JARVIS})
    write(lms, {"jarvis-clean-v3": {"command": "other"}, "godot": GODOT})
    sync_mcp_lists(fcc, [lms])
    # LM Studio's file is where the owner fixes a path (say JARVIS was reinstalled): its entries win
    assert servers_in(fcc) == {"jarvis-clean-v3": {"command": "other"}, "godot": GODOT}


def test_servers_only_in_the_orbs_list_are_kept(tmp_path: Path) -> None:
    lms, fcc = tmp_path / "lms" / "mcp.json", tmp_path / "fcc" / "mcp.json"
    write(fcc, {"jarvis-clean-v3": JARVIS, "godot": GODOT})
    write(lms, {"jarvis-clean-v3": JARVIS})
    sync_mcp_lists(fcc, [lms])
    assert servers_in(fcc) == {"jarvis-clean-v3": JARVIS, "godot": GODOT}


def test_the_orb_keeps_jarvis_when_lmstudio_is_gone(tmp_path: Path) -> None:
    fcc = tmp_path / "fcc" / "mcp.json"
    write(fcc, {"jarvis-clean-v3": JARVIS})
    gone = tmp_path / "uninstalled" / ".lmstudio" / "mcp.json"
    box = McpToolbox.from_lmstudio([gone], fcc_path=fcc)
    assert box.server_names == ["jarvis-clean-v3"]


@pytest.mark.parametrize(
    "broken", ['{"mcpServers": ', "\x00\x01", '{"mcpServers": []}']
)
def test_a_broken_lmstudio_file_never_breaks_the_orbs_list(
    tmp_path: Path, broken: str
) -> None:
    lms, fcc = tmp_path / "lms" / "mcp.json", tmp_path / "fcc" / "mcp.json"
    write(fcc, {"jarvis-clean-v3": JARVIS})
    lms.parent.mkdir(parents=True, exist_ok=True)
    lms.write_text(broken, encoding="utf-8")
    box = McpToolbox.from_lmstudio([lms], fcc_path=fcc)
    assert box.server_names == ["jarvis-clean-v3"]
    assert lms.read_text(encoding="utf-8") == broken  # left exactly as it was


def test_a_notepad_saved_lmstudio_file_is_read(tmp_path: Path) -> None:
    lms, fcc = tmp_path / "lms" / "mcp.json", tmp_path / "fcc" / "mcp.json"
    write(lms, {"jarvis-clean-v3": JARVIS}, bom=True)
    assert McpToolbox.from_lmstudio([lms], fcc_path=fcc).server_names == [
        "jarvis-clean-v3"
    ]


def test_no_list_anywhere_is_an_empty_toolbox_with_a_reason(tmp_path: Path) -> None:
    box = McpToolbox.from_lmstudio(
        [tmp_path / "none.json"], fcc_path=tmp_path / "fcc" / "mcp.json"
    )
    assert box.server_names == []
    assert box.problems


def _installer(home: Path, lms: Path, fcc: Path) -> AddonInstaller:
    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=b""))
    return AddonInstaller(
        home, [lms], http=httpx.Client(transport=transport), fcc_mcp=fcc
    )


def test_add_from_link_writes_both_lists(tmp_path: Path) -> None:
    lms, fcc = tmp_path / ".lmstudio" / "mcp.json", tmp_path / "fcc" / "mcp.json"
    write(lms, {"jarvis-clean-v3": JARVIS})
    write(fcc, {"jarvis-clean-v3": JARVIS})
    _installer(tmp_path, lms, fcc)._add_to_mcp_json("godot", GODOT)
    assert servers_in(lms)["godot"] == GODOT
    assert servers_in(fcc)["godot"] == GODOT


def test_without_lmstudio_add_from_link_writes_only_the_orbs_list(
    tmp_path: Path,
) -> None:
    lms, fcc = (
        tmp_path / "uninstalled" / ".lmstudio" / "mcp.json",
        tmp_path / "fcc" / "mcp.json",
    )
    write(fcc, {"jarvis-clean-v3": JARVIS})
    _installer(tmp_path, lms, fcc)._add_to_mcp_json("godot", GODOT)
    assert servers_in(fcc) == {"jarvis-clean-v3": JARVIS, "godot": GODOT}
    assert not lms.parent.exists()  # nothing invented for an LM Studio that isn't there


def _record(home: Path, name: str = "godot") -> None:
    (home / "addons.json").write_text(
        json.dumps([{"name": name, "server": name, "source": "s"}])
    )


def test_removing_an_add_on_takes_it_out_of_both_lists(tmp_path: Path) -> None:
    lms, fcc = tmp_path / ".lmstudio" / "mcp.json", tmp_path / "fcc" / "mcp.json"
    write(lms, {"jarvis-clean-v3": JARVIS, "godot": GODOT})
    write(fcc, {"jarvis-clean-v3": JARVIS, "godot": GODOT})
    _record(tmp_path)
    _installer(tmp_path, lms, fcc).remove("godot")
    assert servers_in(lms) == {"jarvis-clean-v3": JARVIS}
    assert servers_in(fcc) == {"jarvis-clean-v3": JARVIS}
    assert "godot" not in servers_in(
        sync_mcp_lists(fcc, [lms])
    )  # and it does not come back


def test_removing_without_lmstudio_takes_it_out_of_the_orbs_list(
    tmp_path: Path,
) -> None:
    lms, fcc = (
        tmp_path / "uninstalled" / ".lmstudio" / "mcp.json",
        tmp_path / "fcc" / "mcp.json",
    )
    write(fcc, {"jarvis-clean-v3": JARVIS, "godot": GODOT})
    _record(tmp_path)
    _installer(tmp_path, lms, fcc).remove("godot")
    assert servers_in(fcc) == {"jarvis-clean-v3": JARVIS}


# ---------------------------------------------------------------- switching frees the other app's memory

from free_claude_code.application.orb import OrbStudio  # noqa: E402
from free_claude_code.application.orb.servers import (  # noqa: E402
    LM_STUDIO,
    MAGNITUDE,
    free_other_app,
    load_choice,
)


def test_freeing_lmstudio_unloads_its_models() -> None:
    ran: list[list[str]] = []
    assert free_other_app(LM_STUDIO, lms=lambda: "lms.exe", run=ran.append) is True
    assert ran == [["lms.exe", "unload", "--all"]]


def test_freeing_magnitude_stops_its_model() -> None:
    ran: list[list[str]] = []
    assert free_other_app(
        MAGNITUDE, lms=lambda: None, magnitude=lambda: "magnitude.exe", run=ran.append
    )
    assert ran == [["magnitude.exe", "models", "stop"]]


def test_a_missing_cli_or_a_failing_one_never_raises() -> None:
    assert free_other_app(LM_STUDIO, lms=lambda: None) is False

    def boom(command: list[str]) -> None:
        raise OSError("gone")

    assert (
        free_other_app(MAGNITUDE, lms=lambda: None, magnitude=lambda: "m", run=boom)
        is False
    )


class _Brain:
    """Just what set_model touches: the server in use and its switch."""

    def __init__(self) -> None:
        self.server, self.model, self.think = LM_STUDIO, "", "auto"
        self.servers = {
            LM_STUDIO: "http://127.0.0.1:1234/v1",
            MAGNITUDE: "http://127.0.0.1:10100/inference/v1",
        }
        self.free_other = True

    def use(self, server: str | None, model: str | None) -> None:
        self.server, self.model = server or self.server, model or ""

    def set_thinking(self, think: str) -> None:
        self.think = think


def _studio() -> tuple[OrbStudio, _Brain, list[str]]:
    brain = _Brain()
    studio = OrbStudio(
        lambda: "http://127.0.0.1:1234/v1",
        toolbox_factory=lambda: None,
        brain_factory=lambda **kw: cast(Any, brain),
    )
    freed: list[str] = []
    studio.free_app = freed.append
    studio.brain()
    return studio, brain, freed


def _settle(studio: OrbStudio) -> None:
    thread = getattr(studio, "_freeing", None)
    if thread is not None:
        thread.join(5)


def test_switching_to_magnitude_unloads_lmstudio() -> None:
    studio, _brain, freed = _studio()
    studio.set_model("qwen4-35b", MAGNITUDE)
    _settle(studio)
    assert freed == [LM_STUDIO]


def test_switching_to_lmstudio_stops_magnitude() -> None:
    studio, brain, freed = _studio()
    brain.server = MAGNITUDE
    studio.set_model("qwen3.5-4b", LM_STUDIO)
    _settle(studio)
    assert freed == [MAGNITUDE]


def test_same_server_frees_nothing() -> None:
    studio, _brain, freed = _studio()
    studio.set_model("another-lmstudio-model", LM_STUDIO)
    _settle(studio)
    assert freed == []


def test_switch_off_frees_nothing_and_changes_no_model() -> None:
    studio, brain, freed = _studio()
    studio.set_model(None, free_other=False)  # the checkbox alone: no model switch
    assert brain.free_other is False and brain.server == LM_STUDIO and brain.model == ""
    studio.set_model("qwen4-35b", MAGNITUDE)
    _settle(studio)
    assert freed == []


class _NoTools:
    def tools(self) -> list[dict]:
        return []

    def has(self, suffix: str) -> str | None:
        return None


def test_free_other_is_kept_after_a_restart() -> None:
    studio = OrbStudio(lambda: "http://127.0.0.1:1234/v1", toolbox_factory=_NoTools)
    studio.set_model(None, free_other=False)
    saved = load_choice()
    assert saved is not None and saved.free_other is False
    again = OrbStudio(lambda: "http://127.0.0.1:1234/v1", toolbox_factory=_NoTools)
    assert again.brain().free_other is False
