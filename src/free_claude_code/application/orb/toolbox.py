"""The orb's tools: the stdio MCP servers listed in LM Studio's mcp.json."""

import json
import os
import re
import tempfile
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from free_claude_code.config import paths

from .mcp_stdio import McpError, McpServerSpec, McpStdioClient

# Always offered when the server has them: memory, notes, the owner's Database and his own skills (the
# tool finder names one in any message, and the offered tools stay the same for the whole chat).
ALWAYS_TOOL_PATTERNS = (
    "memory_recall",
    "memory_offload",
    "memory_resume",
    "jarvis_status",
    "obsidian_note",
    "database_search",
    "skills_read",
)
_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = frozenset(
    [
        "the",
        "and",
        "for",
        "you",
        "your",
        "with",
        "that",
        "this",
        "from",
        "can",
        "what",
        "please",
        "into",
        "about",
        "have",
        "are",
        "was",
        "were",
        "will",
        "would",
        "could",
        "should",
        "just",
        "then",
        "them",
        "they",
        "his",
        "her",
        "its",
        "our",
        # a greeting asks for no tool ("Stop a workflow for good")
        "good",
        "hello",
        "hey",
        "thanks",
        "thank",
        "sir",
        "jarvis",
    ]
)

ClientFactory = Callable[[McpServerSpec], McpStdioClient]


def lmstudio_mcp_paths(home: Path | None = None) -> list[Path]:
    """Places LM Studio keeps mcp.json (newest layout first)."""
    base = home or Path.home()
    return [
        base / ".lmstudio" / "mcp.json",
        base / ".cache" / "lm-studio" / "mcp.json",
    ]


def fcc_mcp_path() -> Path:
    """The Orb's own tool-server list (LM Studio's mcp.json format), so LM Studio can be
    closed or uninstalled and the Orb still has JARVIS."""
    return paths.config_dir_path() / "mcp.json"


def _read_servers(path: Path) -> dict[str, Any] | None:
    """The mcpServers of an mcp.json, or None when it can't be read (missing, broken, odd)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError, ValueError:
        return None
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    return servers if isinstance(servers, dict) else None


def write_mcp_list(path: Path, servers: Mapping[str, Any]) -> None:
    """Save an mcp.json in one step (a reader never sees half a file)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".mcp-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump({"mcpServers": dict(servers)}, out, indent=2)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def sync_mcp_lists(fcc_path: Path, lmstudio_paths: Sequence[Path]) -> Path:
    """The Orb's list: made from LM Studio's on the first start, then given LM Studio's entries
    (they win: LM Studio's file is where the owner fixes a path) while keeping servers only the
    Orb has. LM Studio's file is only ever read. Returns the Orb's list path (it may not exist
    yet when there is nothing to put in it)."""
    lms = next(
        (
            found
            for found in (_read_servers(p) for p in lmstudio_paths if p.is_file())
            if found is not None
        ),
        None,
    )
    own = _read_servers(fcc_path) if fcc_path.is_file() else None
    if own is None and fcc_path.is_file():
        return fcc_path  # the Orb's own list is broken: leave it for the owner to see
    merged = {**(own or {}), **(lms or {})}
    if merged and merged != own:
        write_mcp_list(fcc_path, merged)
    return fcc_path


def load_server_specs(path: Path) -> tuple[list[McpServerSpec], list[str]]:
    """Read stdio servers from an mcp.json file. Returns (specs, skipped notes)."""
    # utf-8-sig: Notepad can save the file with a byte-order mark in front.
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    specs: list[McpServerSpec] = []
    skipped: list[str] = []
    if not isinstance(servers, dict):
        return specs, ["mcp.json has no mcpServers section"]
    for name, entry in servers.items():
        if not isinstance(entry, dict):
            continue
        command = entry.get("command")
        if not isinstance(command, str) or not command.strip():
            skipped.append(f"{name}: only local (command) servers are supported")
            continue
        raw_args = entry.get("args") or []
        if isinstance(raw_args, str):  # "args": "server.py" means one argument
            raw_args = [raw_args]
        if not isinstance(raw_args, list):
            skipped.append(f"{name}: args must be a list")
            continue
        raw_env = entry.get("env") or {}
        specs.append(
            McpServerSpec(
                name=str(name),
                command=command,
                args=tuple(
                    str(a)
                    for a in raw_args
                    if isinstance(a, str | int | float) and not isinstance(a, bool)
                ),
                env={
                    str(k): str(v)
                    for k, v in raw_env.items()
                    if isinstance(v, str | int | float) and not isinstance(v, bool)
                }
                if isinstance(raw_env, dict)
                else {},
                cwd=entry.get("cwd") if isinstance(entry.get("cwd"), str) else None,
            )
        )
    return specs, skipped


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def select_tools(
    tools: Sequence[Mapping[str, Any]],
    prompt: str,
    *,
    always: Iterable[str] = ALWAYS_TOOL_PATTERNS,
    limit: int = 14,
) -> list[Mapping[str, Any]]:
    """Pick the tools worth showing a small model for this message.

    Small local models get confused by 90 tool schemas, so the orb offers the
    memory tools plus the ones whose name or description match the request.
    """
    patterns = tuple(always)
    wanted = _words(prompt)
    chosen: list[Mapping[str, Any]] = []
    scored: list[tuple[int, int, Mapping[str, Any]]] = []
    for index, tool in enumerate(tools):
        name = str(tool.get("name", ""))
        if any(p in name for p in patterns):
            chosen.append(tool)
            continue
        name_words = _words(name.replace("_", " "))
        desc_words = _words(str(tool.get("description", ""))[:400])
        score = 3 * len(wanted & name_words) + len(wanted & desc_words)
        if score:
            scored.append((-score, index, tool))
    scored.sort(key=lambda item: (item[0], item[1]))
    room = max(0, limit - len(chosen))
    return chosen[:limit] + [tool for _, _, tool in scored[:room]]


def openai_tool(tool: Mapping[str, Any]) -> dict[str, Any]:
    schema = tool.get("inputSchema")
    if not isinstance(schema, dict):
        schema = {"type": "object", "properties": {}}
    return {
        "type": "function",
        "function": {
            "name": str(tool.get("name")),
            "description": str(tool.get("description") or "")[:1024],
            "parameters": schema,
        },
    }


class McpToolbox:
    """Start LM Studio's stdio MCP servers on demand and route tool calls."""

    def __init__(
        self,
        specs: Sequence[McpServerSpec],
        *,
        client_factory: ClientFactory = McpStdioClient,
        skipped: Sequence[str] = (),
    ) -> None:
        self._specs = list(specs)
        self._factory = client_factory
        self._clients: dict[str, McpStdioClient] = {}
        self._owner: dict[str, str] = {}
        self._tools: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self.problems: list[str] = list(skipped)

    @classmethod
    def from_lmstudio(
        cls, paths: Iterable[Path] | None = None, *, fcc_path: Path | None = None
    ) -> McpToolbox:
        """The tool servers in the Orb's own list (kept in step with LM Studio's mcp.json while
        LM Studio is installed; still there when it is not)."""
        lms_paths = list(paths) if paths is not None else lmstudio_mcp_paths()
        own = sync_mcp_lists(fcc_path or fcc_mcp_path(), lms_paths)
        if not own.is_file():
            return cls(
                [],
                skipped=[
                    "Tool list not found (LM Studio's mcp.json or the Orb's ~/.fcc/mcp.json): no tools yet"
                ],
            )
        try:
            specs, skipped = load_server_specs(own)
        except (OSError, ValueError) as exc:
            return cls([], skipped=[f"Could not read {own}: {exc}"])
        # Tell JARVIS it runs inside FCC (its autopilot), not in LM Studio's chat.
        specs = [replace(s, env={**dict(s.env), "JARVIS_DRIVER": "fcc"}) for s in specs]
        return cls(specs, skipped=skipped)

    @property
    def server_names(self) -> list[str]:
        return [spec.name for spec in self._specs]

    def tools(self) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_started()
            return list(self._tools)

    def has(self, suffix: str) -> str | None:
        """Return the full name of a tool ending with ``suffix``, if any."""
        for tool in self.tools():
            name = str(tool.get("name", ""))
            if name == suffix or name.endswith(suffix):
                return name
        return None

    def call(self, name: str, arguments: Mapping[str, Any]) -> str:
        return self.call_rich(name, arguments)[0]

    def call_rich(
        self, name: str, arguments: Mapping[str, Any]
    ) -> tuple[str, list[str]]:
        """Like call, plus any screenshots the tool returned (data URLs for a vision model)."""
        with self._lock:
            self._ensure_started()
            server = self._owner.get(name)
            client = self._clients.get(server or "")
        if client is None:
            return f"ERROR: there is no tool called {name}.", []
        if not client.alive:
            with self._lock:
                self._restart(server or "")
                client = self._clients.get(server or "")
            if client is None:
                return f"ERROR: the tool server for {name} is not running.", []
        try:
            return client.call_tool_rich(name, arguments)
        except McpError as exc:
            return f"ERROR: {exc}", []

    def reload(self) -> None:
        self.close()
        with self._lock:
            self._ensure_started()

    def close(self) -> None:
        with self._lock:
            for client in self._clients.values():
                client.close()
            self._clients.clear()
            self._owner.clear()
            self._tools.clear()

    def _ensure_started(self) -> None:
        if self._clients or not self._specs:
            return
        for spec in self._specs:
            self._restart(spec.name)

    def _restart(self, server: str) -> None:
        spec = next((s for s in self._specs if s.name == server), None)
        if spec is None:
            return
        old = self._clients.pop(server, None)
        if old is not None:
            old.close()
        self._tools = [t for t in self._tools if self._owner.get(t["name"]) != server]
        for name in [n for n, owner in self._owner.items() if owner == server]:
            del self._owner[name]
        client = self._factory(spec)
        try:
            client.start()
            listed = client.list_tools()
        except McpError as exc:
            client.close()
            self.problems.append(str(exc))
            return
        self._clients[server] = client
        for tool in listed:
            name = tool.get("name")
            if isinstance(name, str) and name not in self._owner:
                self._owner[name] = server
                self._tools.append(tool)
