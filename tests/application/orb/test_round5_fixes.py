"""Round 5: the 13 bugs found by reading the untested code, each pinned by tests.

Every test here failed on the code before the fix (proved with git stash). Generated cases use
seeded random inputs (no hypothesis), one test per seed, so a failure names the case to replay.
"""

import io
import json
import os
import random
import threading
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest

from free_claude_code.application.orb.addons import AddonInstaller, Plan
from free_claude_code.application.orb.advisor import ToolCatalog
from free_claude_code.application.orb.apis import ApiError, ApiLibrary
from free_claude_code.application.orb.helpers import (
    AiHelpers,
    HelperError,
    openai_sender,
)
from free_claude_code.application.orb.mcp_stdio import (
    McpError,
    McpServerSpec,
    McpStdioClient,
)
from free_claude_code.application.orb.sites.store import SiteError, SiteStore
from free_claude_code.application.orb.toolbox import load_server_specs


def _cases(name: str, count: int) -> list[Any]:
    base = sum(ord(c) for c in name) * 7919
    return [pytest.param(base + i, id=f"{name}-{i}") for i in range(count)]


def _junk(r: random.Random, depth: int = 0) -> Any:
    """Any JSON value: what a broken or hand-edited file (or a strange API) can hold."""
    kinds = ["none", "bool", "int", "float", "str"]
    if depth < 3:
        kinds += ["list", "dict"] * 2
    kind = r.choice(kinds)
    if kind == "none":
        return None
    if kind == "bool":
        return r.random() < 0.5
    if kind == "int":
        return r.randint(-5, 5)
    if kind == "float":
        return r.uniform(-1e6, 1e6)
    if kind == "str":
        return r.choice(["", "x", "name", "{0}", "\ufeff", "a" * r.randint(1, 50)])
    if kind == "list":
        return [_junk(r, depth + 1) for _ in range(r.randint(0, 4))]
    keys = ["name", "model", "kind", "key", "base_url", "content", "message", "choices"]
    return {r.choice(keys): _junk(r, depth + 1) for _ in range(r.randint(0, 4))}


# ---------- 1. AI helper answers in strange shapes ----------
def _sender_for(body: Any, status: int = 200, raw: bytes | None = None):
    def handle(request: httpx.Request) -> httpx.Response:
        if raw is not None:
            return httpx.Response(status, content=raw)
        return httpx.Response(status, json=body)

    client = httpx.Client(transport=httpx.MockTransport(handle))
    return openai_sender("https://models.example.org", "k", client)


ASK = {"model": "m", "messages": [{"role": "user", "content": "q"}]}


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"choices": [None]},
        {"choices": "x"},
        {"choices": [{"message": "hi"}]},
        {"choices": [{"message": {"tool_calls": ["x", 3, None]}}]},
        {"choices": [{"message": {"tool_calls": {"a": 1}}}]},
        {"choices": [{"message": {"tool_calls": [{"function": "x"}]}}]},
    ],
)
def test_a_helper_answering_in_a_strange_shape_is_no_crash(body):
    out = _sender_for(body)(ASK)
    assert isinstance(out["content"], list)


def test_a_helper_answering_in_parts_gives_its_words_not_a_list():
    body = {
        "choices": [
            {"message": {"content": [{"type": "text", "text": "Use "}, {"text": "x"}]}}
        ]
    }
    out = _sender_for(body)(ASK)
    assert out["content"] == [{"type": "text", "text": "Use x"}]


def test_a_helper_answering_not_in_json_is_a_helper_error():
    with pytest.raises(HelperError, match="JSON"):
        _sender_for(None, raw=b"<html>busy</html>")(ASK)


@pytest.mark.parametrize("seed", _cases("helper-answer", 200))
def test_any_helper_answer_gives_text_blocks_or_a_helper_error(seed: int) -> None:
    r = random.Random(seed)
    body = r.choice(
        [
            _junk(r),
            {"choices": _junk(r)},
            {"choices": [{"message": _junk(r)}]},
            {"choices": [{"message": {"content": _junk(r), "tool_calls": _junk(r)}}]},
        ]
    )
    try:
        out = _sender_for(body)(ASK)
    except HelperError:
        return
    for block in out["content"]:
        assert block["type"] in ("text", "tool_use")
        if block["type"] == "text":
            assert isinstance(block["text"], str) and block["text"]
        else:
            assert isinstance(block["input"], dict)


# ---------- 2. a hand-edited helpers file ----------
def test_helpers_file_with_half_entries_is_read_without_crashing(tmp_path: Path):
    (tmp_path / "orb_ai_helpers.json").write_text(
        json.dumps(
            {
                "helpers": [
                    {"name": "a"},
                    {"model": "x"},
                    {"name": "ok", "model": "m", "kind": "fcc"},
                ]
            }
        )
    )
    helpers = AiHelpers(tmp_path)
    assert [h["name"] for h in helpers.usable(False)] == ["ok"]
    helpers.add("b", "groq/x")  # used to raise KeyError: 'name'
    assert {h["name"] for h in helpers.helpers} == {"ok", "b"}


@pytest.mark.parametrize("seed", _cases("helpers-file", 120))
def test_any_helpers_file_never_breaks_listing_or_asking(
    seed: int, tmp_path: Path
) -> None:
    r = random.Random(seed)
    data = r.choice(
        [_junk(r), {"helpers": _junk(r)}, {"helpers": [_junk(r) for _ in range(4)]}]
    )
    text = json.dumps(data)
    if r.random() < 0.2:
        text = "\ufeff" + text
    (tmp_path / "orb_ai_helpers.json").write_text(text, encoding="utf-8")
    helpers = AiHelpers(tmp_path)
    helpers.public()
    for local in (True, False):
        for h in helpers.usable(local):
            assert isinstance(h["name"], str) and isinstance(h["model"], str)
    with pytest.raises(
        HelperError
    ):  # no gateway in this test: a helper error, never a crash
        helpers.ask("Which tool saves notes?", ToolCatalog([]), local_only=False)


# ---------- 3. LM Studio's mcp.json written by hand ----------
def test_mcp_json_saved_with_a_byte_order_mark_still_lists_the_tools(tmp_path: Path):
    path = tmp_path / "mcp.json"
    path.write_text(
        '\ufeff{"mcpServers":{"jarvis":{"command":"python","args":["server.py"]}}}',
        encoding="utf-8",
    )
    specs, skipped = load_server_specs(path)
    assert [s.name for s in specs] == ["jarvis"] and not skipped


def test_args_written_as_one_string_is_one_argument_not_every_letter(tmp_path: Path):
    path = tmp_path / "mcp.json"
    path.write_text(
        '{"mcpServers":{"a":{"command":"python","args":"C:/My Tools/server.py"}}}'
    )
    specs, _ = load_server_specs(path)
    assert specs[0].args == ("C:/My Tools/server.py",)


def test_args_that_are_not_a_list_skip_the_server_with_a_reason(tmp_path: Path):
    path = tmp_path / "mcp.json"
    path.write_text('{"mcpServers":{"a":{"command":"python","args":{"x":1}}}}')
    specs, skipped = load_server_specs(path)
    assert specs == [] and "args must be a list" in skipped[0]


@pytest.mark.parametrize("seed", _cases("mcp-json", 150))
def test_any_mcp_json_gives_clean_specs_or_a_reason(seed: int, tmp_path: Path) -> None:
    r = random.Random(seed)
    servers = {
        f"s{i}": r.choice(
            [
                _junk(r),
                {
                    "command": r.choice(["python", "", 3, None]),
                    "args": _junk(r),
                    "env": _junk(r),
                },
            ]
        )
        for i in range(r.randint(0, 5))
    }
    text = json.dumps({"mcpServers": servers})
    (tmp_path / "mcp.json").write_text(
        ("\ufeff" if r.random() < 0.3 else "") + text, encoding="utf-8"
    )
    specs, skipped = load_server_specs(tmp_path / "mcp.json")
    for spec in specs:
        assert isinstance(spec.command, str) and spec.command.strip()
        assert all(isinstance(a, str) for a in spec.args)
        assert all(isinstance(v, str) and v != "None" for v in spec.env.values())
    assert all(isinstance(s, str) for s in skipped)


# ---------- 4 + 5. the API library ----------
def _library(tmp_path: Path, answer: Any = None) -> ApiLibrary:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=answer if answer is not None else {"ok": 1})

    return ApiLibrary(
        tmp_path,
        http=httpx.Client(transport=httpx.MockTransport(handle)),
        resolve=lambda host: ["93.184.216.34"],
        sleep=lambda s: None,
    )


def test_a_custom_api_with_a_number_placeholder_is_refused_not_a_crash_later(
    tmp_path: Path,
):
    library = _library(tmp_path)
    with pytest.raises(ApiError, match="placeholders"):
        library.add_custom("Zero", "https://api.example.org/s?q={0}")


def test_an_older_saved_number_placeholder_still_calls_instead_of_crashing(
    tmp_path: Path,
):
    (tmp_path / "orb_apis.json").write_text(
        json.dumps(
            {
                "custom": {
                    "zero": {
                        "name": "Zero",
                        "url": "https://api.example.org/s?q={0}",
                        "params": ["0"],
                        "about": "",
                    }
                },
                "settings": {"zero": {"enabled": True, "always": True, "key": ""}},
            }
        )
    )
    out = _library(tmp_path).call("zero", {"0": "hello"})  # was IndexError
    assert out["answer"] == {"ok": 1}


@pytest.mark.parametrize(
    "value",
    ["https://evil.example/x", "http://a.b", "www.example.com", "see WWW.site.org now"],
)
def test_links_are_not_words_an_api_call_may_send(tmp_path: Path, value: str):
    library = _library(tmp_path)
    library.configure("wikipedia", always=True)
    with pytest.raises(ApiError, match="plain words"):
        library.call("wikipedia", {"q": value})


@pytest.mark.parametrize("seed", _cases("custom-url", 120))
def test_any_custom_address_is_refused_or_calls_cleanly(
    seed: int, tmp_path: Path
) -> None:
    r = random.Random(seed)
    holes = [
        r.choice(["q", "0", "1x", "_a", "city", "a b", "", "x" * 25, "q!r", "q:>5"])
        for _ in range(r.randint(0, 3))
    ]
    url = "https://api.example.org/find?" + "&".join(
        f"p{i}={{{h}}}" for i, h in enumerate(holes)
    )
    if r.random() < 0.2:
        url += r.choice(["{", "}", "{{x}}", "}{"])
    library = _library(tmp_path)
    try:
        library.add_custom(f"Custom {seed}", url)
    except ApiError, ValueError:
        return
    api = next(a for a in library.custom)
    library.configure(api, always=True)
    params = dict.fromkeys(library.custom[api]["params"], "hello")
    out = library.call(api, params)
    assert out["answer"] == {"ok": 1}


@pytest.mark.parametrize("seed", _cases("apis-file", 120))
def test_any_api_library_file_never_breaks_listing_or_calling(
    seed: int, tmp_path: Path
) -> None:
    r = random.Random(seed)
    data = {
        k: _junk(r)
        for k in r.sample(["settings", "custom", "pending"], r.randint(0, 3))
    }
    if r.random() < 0.5:
        data["pending"] = {
            "p1": {
                "api": "weather",
                "sends": "place=x",
                "at": _junk(r),
                "status": _junk(r),
            }
        }
    (tmp_path / "orb_apis.json").write_text(json.dumps(data))
    library = _library(tmp_path)
    library.listing()
    library.pending_list()
    try:
        out = library.call("wikipedia", {"q": "moon"}, "p1")
    except ApiError:
        return
    assert "needs_ok" in out or "answer" in out or "status" in out


# ---------- 6 + 7 + 8. Add from link ----------
def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def _installer(home: Path, data: bytes = b"") -> AddonInstaller:
    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=data))
    return AddonInstaller(
        home, [home / "mcp.json"], http=httpx.Client(transport=transport)
    )


def _plan(name: str = "foo") -> Plan:
    return Plan(
        id="p1",
        kind="program",
        name=name,
        title=name,
        about="",
        source=f"https://github.com/a/{name}",
        steps=[],
        facts={"zip": f"https://codeload.github.com/a/{name}/zip/main"},
    )


def test_a_repo_zip_can_not_write_into_a_neighbouring_folder_with_a_similar_name(
    tmp_path: Path,
):
    data = _zip({"repo-main/README.md": "hi", "repo-main/../foo2/evil.txt": "x"})
    _installer(tmp_path, data)._download_repo(_plan("foo"))
    assert not (tmp_path / "tools" / "foo2").exists()
    assert (tmp_path / "tools" / "foo" / "README.md").read_text() == "hi"


def test_a_file_at_the_top_of_a_zip_is_skipped_not_a_crash(tmp_path: Path):
    data = _zip({"TOPFILE": "x", "repo-main/a.txt": "a"})
    folder = _installer(tmp_path, data)._download_repo(_plan())
    assert (folder / "a.txt").read_text() == "a"


@pytest.mark.parametrize("seed", _cases("zip-names", 150))
def test_no_zip_entry_name_writes_outside_the_add_on_folder(
    seed: int, tmp_path: Path
) -> None:
    r = random.Random(seed)
    parts = [
        "repo-main",
        "..",
        "foo2",
        "foo",
        "a",
        "b.txt",
        ".",
        "foo-evil",
        "tools",
        "x.md",
    ]
    names = {
        "/".join(r.choice(parts) for _ in range(r.randint(1, 5))): f"data{i}"
        for i in range(r.randint(1, 8))
    }
    home = tmp_path / "home"
    before = set(tmp_path.rglob("*"))
    try:
        folder = _installer(home, _zip(names))._download_repo(_plan("foo"))
    except ValueError, OSError:
        folder = home / "tools" / "foo"
    root = folder.resolve()
    for path in tmp_path.rglob("*"):
        if path in before or path.is_dir():
            continue
        assert path.resolve().is_relative_to(root), path


@pytest.mark.parametrize(
    "content",
    ['{"a": 1}', '"text"', '[1, 2, {"name": "x"}]', "null", "\ufeff[]"],
)
def test_a_broken_added_list_never_crashes_naming_or_updating(
    tmp_path: Path, content: str
):
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "addons.json").write_text(content, encoding="utf-8")
    installer = _installer(tmp_path)
    assert all(isinstance(r, dict) for r in installer.installed())
    assert installer._unique_name("x", "src") in ("x", "x-2")
    assert isinstance(installer.update_all(), list)


def test_a_broken_mcp_servers_section_is_reported_and_the_file_left_alone(
    tmp_path: Path,
):
    path = tmp_path / "mcp.json"
    path.write_text('{"mcpServers": []}')
    with pytest.raises(ValueError, match="broken mcpServers"):
        _installer(tmp_path)._add_to_mcp_json("x", {"command": "y"})
    assert path.read_text() == '{"mcpServers": []}'
    assert not list(tmp_path.glob("mcp.backup-*"))


def test_mcp_json_with_a_byte_order_mark_takes_the_new_server(tmp_path: Path):
    path = tmp_path / "mcp.json"
    path.write_text(
        '\ufeff{"mcpServers": {"jarvis": {"command": "py"}}}', encoding="utf-8"
    )
    _installer(tmp_path)._add_to_mcp_json("x", {"command": "y"})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data["mcpServers"]) == {"jarvis", "x"}


def test_removing_an_add_on_from_a_broken_mcp_json_is_no_crash(tmp_path: Path):
    (tmp_path / "addons.json").write_text(
        json.dumps([{"name": "x", "server": "x", "source": "s"}])
    )
    (tmp_path / "mcp.json").write_text('{"mcpServers": ["x"]}')
    out = _installer(tmp_path).remove("x")
    assert out["removed"] == "x"
    assert json.loads((tmp_path / "mcp.json").read_text()) == {"mcpServers": ["x"]}


# ---------- 9 + 10. the tool-server client ----------
class PipeServer:
    """A fake MCP server process: replies come back through a real pipe."""

    def __init__(self, reply):
        self._reply = reply
        read, write = os.pipe()
        self.stdout = os.fdopen(read, "rb")
        self._out = os.fdopen(write, "wb")
        self.stdin = self
        self.terminated = False
        self._lock = threading.Lock()

    def write(self, data: bytes) -> None:
        message = json.loads(data)
        for answer in self._reply(message) or []:
            with self._lock:
                self._out.write((json.dumps(answer) + "\n").encode())
                self._out.flush()

    def flush(self) -> None:
        pass

    def close(self) -> None:
        with self._lock:
            if not self._out.closed:
                self._out.close()

    def poll(self):
        return 0 if self.terminated else None

    def terminate(self) -> None:
        self.terminated = True
        self.close()

    def wait(self, timeout=None) -> int:
        return 0

    def kill(self) -> None:
        self.terminated = True


def _client(reply, timeout: float = 2.0) -> tuple[McpStdioClient, list[PipeServer]]:
    made: list[PipeServer] = []

    def popen(*args, **kwargs):
        made.append(PipeServer(reply))
        return made[-1]

    return McpStdioClient(McpServerSpec("t", "x"), popen=popen, timeout=timeout), made


def _init_ok(message: dict) -> list[dict]:
    if message.get("method") == "initialize":
        return [
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {"serverInfo": {"name": "x"}},
            }
        ]
    return []


def test_a_server_repeating_the_same_tools_page_lists_each_tool_once():
    def reply(m):
        if m.get("method") == "tools/list":
            return [
                {
                    "jsonrpc": "2.0",
                    "id": m["id"],
                    "result": {"tools": [{"name": "a"}], "nextCursor": "same"},
                }
            ]
        return _init_ok(m)

    client, _ = _client(reply)
    client.start()
    try:
        assert [t["name"] for t in client.list_tools()] == ["a"]  # was 50 copies
    finally:
        client.close()


def test_a_server_that_never_finishes_starting_is_stopped_and_tried_again(monkeypatch):
    client, made = _client(lambda m: [], timeout=0.2)
    original = client.request
    monkeypatch.setattr(
        client,
        "request",
        lambda method, params, timeout=None: original(method, params, timeout=0.2),
    )
    with pytest.raises(McpError, match="did not answer"):
        client.start()
    assert not client.alive and made[0].terminated
    with pytest.raises(McpError):
        client.start()  # used to return at once, "running" but never initialised
    assert len(made) == 2


@pytest.mark.parametrize("seed", _cases("tool-pages", 80))
def test_any_paging_ends_with_unique_tools(seed: int) -> None:
    r = random.Random(seed)
    pages = [
        {
            "tools": [
                r.choice([{"name": r.choice("abcdef")}, {"x": 1}, "t", None])
                for _ in range(r.randint(0, 4))
            ],
            "nextCursor": r.choice([None, "", "c1", "c2", "c3", 5, "c1"]),
        }
        for _ in range(r.randint(1, 6))
    ]
    calls = {"n": 0}

    def reply(m):
        if m.get("method") == "tools/list":
            page = pages[min(calls["n"], len(pages) - 1)]
            calls["n"] += 1
            return [{"jsonrpc": "2.0", "id": m["id"], "result": page}]
        return _init_ok(m)

    client, _ = _client(reply)
    client.start()
    try:
        names = [t["name"] for t in client.list_tools()]
    finally:
        client.close()
    assert len(names) == len(set(names))
    assert calls["n"] <= 7


def test_a_repeated_answer_never_blocks_the_reader():
    def reply(m):
        if m.get("method") == "tools/list":
            answer = {
                "jsonrpc": "2.0",
                "id": m["id"],
                "result": {"tools": [{"name": "a"}]},
            }
            return [answer, answer, answer]
        return _init_ok(m)

    client, _ = _client(reply)
    client.start()
    try:
        for _ in range(3):
            assert [t["name"] for t in client.list_tools()] == ["a"]
    finally:
        client.close()


# ---------- 11. Update all ----------
def test_update_all_that_crashes_says_failed_instead_of_installing_forever(monkeypatch):
    from free_claude_code.application.orb.studio import OrbStudio

    class Boom:
        def update_all(self):
            raise RuntimeError("GitHub is down")

    class Board:
        def note(self, *args):
            pass

    studio = OrbStudio.__new__(OrbStudio)
    studio.addon_results = {}
    monkeypatch.setattr(studio, "activity", Board(), raising=False)
    monkeypatch.setattr(OrbStudio, "addons", property(lambda self: Boom()))
    studio.update_addons()
    for _ in range(200):
        if studio.addon_results["update_all"]["status"] != "installing":
            break
        threading.Event().wait(0.01)
    assert studio.addon_results["update_all"]["status"] == "failed"
    assert "GitHub is down" in studio.addon_results["update_all"]["error"]


# ---------- 12. the brain ----------
def _brain_with_tools(names: list[str]):
    from free_claude_code.application.orb.brain import OrbBrain

    class Box:
        def tools(self):
            return [
                {
                    "name": n,
                    "description": f"does {n}",
                    "inputSchema": {"type": "object"},
                }
                for n in names
            ]

        def call(self, name, arguments):
            return json.dumps({"ok": True, "result": "done"})

        def has(self, suffix):
            return None

    brain = OrbBrain(base_url="http://127.0.0.1:1234/v1", toolbox=Box(), skills="")
    brain._offered = []
    return brain


def test_load_tools_with_an_empty_name_loads_nothing():
    brain = _brain_with_tools(["desktop_click", "memory_offload"])
    assert brain._load_tools([""]).startswith("ERROR")
    assert brain._offered == []


@pytest.mark.parametrize("seed", _cases("tool-args", 80))
def test_any_shape_of_tool_arguments_never_crashes_the_turn(seed: int) -> None:
    from free_claude_code.application.orb.brain import OrbReply

    r = random.Random(seed)
    brain = _brain_with_tools(["weather_lookup"])
    arguments = r.choice(
        [_junk(r), json.dumps(_junk(r)), "{bad json", 5, [["a", 1]], [1, 2]]
    )
    call = {"id": "c1", "function": {"name": "weather_lookup", "arguments": arguments}}
    message = brain._run_call(call, OrbReply(text=""))
    assert message["role"] == "tool" and isinstance(message["content"], str)


# ---------- 13. Site Studio ----------
@pytest.mark.parametrize("which", ["\u00b2", "\u2463", "x\u00b2", "-1", "99", "", "  "])
def test_odd_section_numbers_are_a_site_error_not_a_crash(tmp_path: Path, which: str):
    store = SiteStore(tmp_path)
    store.create("Shop")
    with pytest.raises(SiteError):
        store.edit_section("shop", which, {"title": "x"})


@pytest.mark.parametrize("weight", ["\u00b2", "\u2463", "700", "x", "", "\u0663"])
def test_odd_font_weights_never_crash_adding_a_font(tmp_path: Path, weight: str):
    store = SiteStore(tmp_path)
    out = store.add_design(
        "font",
        "Pair",
        {"heading": "Georgia, serif", "body": "Arial, sans-serif", "weight": weight},
        "https://example.org/free",
        "MIT",
    )
    assert out["added"] == "Pair"
