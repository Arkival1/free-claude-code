"""Minimal MCP stdio client: start the same tool servers LM Studio runs and call them.

The protocol is newline-delimited JSON-RPC 2.0 over the child's stdin/stdout.
Only what the orb needs is implemented: initialize, tools/list and tools/call.
"""

import contextlib
import itertools
import json
import os
import queue
import subprocess
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import IO, Any

MAX_IMAGE_CHARS = 6_000_000  # a screenshot bigger than ~4.5 MB is left out

PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "fcc-jarvis-orb", "version": "1"}
_CREATE_NO_WINDOW = 0x08000000


class McpError(RuntimeError):
    """A tool server failed to start, answered with an error, or timed out."""


@dataclass(frozen=True, slots=True)
class McpServerSpec:
    """How to launch one stdio MCP server (as written in LM Studio's mcp.json)."""

    name: str
    command: str
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    cwd: str | None = None


PopenFactory = Callable[..., Any]


class McpStdioClient:
    """One running MCP server process and its JSON-RPC request/response plumbing."""

    def __init__(
        self,
        spec: McpServerSpec,
        *,
        popen: PopenFactory = subprocess.Popen,
        timeout: float = 30.0,
    ) -> None:
        self.spec = spec
        self._popen = popen
        self._timeout = timeout
        self._ids = itertools.count(1)
        self._pending: dict[int, queue.Queue[dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._process: Any = None
        self.server_info: dict[str, Any] = {}

    @property
    def alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self) -> None:
        if self.alive:
            return
        env = {**os.environ, **dict(self.spec.env)}
        env.setdefault("PYTHONIOENCODING", "utf-8")
        extra: dict[str, Any] = {}
        if os.name == "nt":
            extra["creationflags"] = _CREATE_NO_WINDOW
        try:
            self._process = self._popen(
                [self.spec.command, *self.spec.args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
                cwd=self.spec.cwd or None,
                **extra,
            )
        except OSError as exc:
            raise McpError(
                f"Could not start tool server '{self.spec.name}': {exc}"
            ) from exc
        threading.Thread(
            target=self._read_loop,
            args=(self._process.stdout,),
            name=f"orb-mcp-{self.spec.name}",
            daemon=True,
        ).start()
        try:
            result = self.request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": CLIENT_INFO,
                },
                timeout=max(self._timeout, 60.0),
            )
            info = result.get("serverInfo")
            self.server_info = dict(info) if isinstance(info, dict) else {}
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except McpError:
            # A server that never finished starting must not look "running" later.
            self.close()
            raise

    def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        names: set[str] = set()
        cursor: str | None = None
        cursors: set[str] = set()
        for _ in range(50):
            params = {"cursor": cursor} if cursor else {}
            result = self.request("tools/list", params)
            listed = result.get("tools")
            for t in listed if isinstance(listed, list) else []:
                name = t.get("name") if isinstance(t, dict) else None
                if isinstance(name, str) and name not in names:  # each tool once
                    names.add(name)
                    tools.append(t)
            cursor = result.get("nextCursor")
            if not isinstance(cursor, str) or not cursor or cursor in cursors:
                break  # the end, or a server repeating the same page
            cursors.add(cursor)
        return tools

    def call_tool(
        self, name: str, arguments: Mapping[str, Any], *, timeout: float = 180.0
    ) -> str:
        return self.call_tool_rich(name, arguments, timeout=timeout)[0]

    def call_tool_rich(
        self, name: str, arguments: Mapping[str, Any], *, timeout: float = 180.0
    ) -> tuple[str, list[str]]:
        """The tool's text, plus any pictures it returned (screenshots) as data URLs."""
        result = self.request(
            "tools/call", {"name": name, "arguments": dict(arguments)}, timeout=timeout
        )
        parts: list[str] = []
        images: list[str] = []
        for item in result.get("content") or []:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            data = item.get("data")
            if kind == "text":
                parts.append(str(item.get("text", "")))
            elif (
                kind == "image"
                and isinstance(data, str)
                and 0 < len(data) <= MAX_IMAGE_CHARS
            ):
                mime = str(item.get("mimeType") or "image/jpeg")
                if mime not in {"image/jpeg", "image/png", "image/webp"}:
                    mime = "image/jpeg"
                images.append(f"data:{mime};base64,{data}")
                parts.append("[screenshot attached: look at it]")
            else:
                parts.append(f"[{kind or 'content'} omitted]")
        structured = result.get("structuredContent")
        if not parts and structured is not None:
            parts.append(json.dumps(structured, ensure_ascii=False))
        text = "\n".join(parts).strip() or "(no output)"
        return (f"ERROR: {text}" if result.get("isError") else text), images

    def request(
        self,
        method: str,
        params: Mapping[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if self._process is None:
            raise McpError(f"Tool server '{self.spec.name}' is not running.")
        request_id = next(self._ids)
        answer: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
        with self._lock:
            self._pending[request_id] = answer
        try:
            self._send(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": method,
                    "params": dict(params),
                }
            )
            try:
                message = answer.get(timeout=timeout or self._timeout)
            except queue.Empty as exc:
                raise McpError(
                    f"Tool server '{self.spec.name}' did not answer {method} in time."
                ) from exc
        finally:
            with self._lock:
                self._pending.pop(request_id, None)
        if "error" in message:
            error = message["error"] or {}
            detail = error.get("message") if isinstance(error, dict) else error
            raise McpError(f"{self.spec.name}: {detail}")
        result = message.get("result")
        return result if isinstance(result, dict) else {}

    def close(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        for stream in (process.stdin, process.stdout):
            try:
                if stream is not None:
                    stream.close()
            except OSError, ValueError:  # already closed, or busy in the reader thread
                pass
        try:
            process.terminate()
            process.wait(timeout=5)
        except OSError, subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                process.kill()
        self._fail_pending("Tool server stopped.")

    def _send(self, message: Mapping[str, Any]) -> None:
        process = self._process
        if process is None or process.stdin is None:
            raise McpError(f"Tool server '{self.spec.name}' is not running.")
        data = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            with self._write_lock:
                process.stdin.write(data)
                process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise McpError(
                f"Tool server '{self.spec.name}' closed its input: {exc}"
            ) from exc

    def _read_loop(self, stdout: IO[bytes]) -> None:
        try:
            for raw in stdout:
                line = raw.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    continue  # stray print() output from the server
                if isinstance(message, dict):
                    self._dispatch(message)
        except OSError, ValueError:
            pass
        self._fail_pending(f"Tool server '{self.spec.name}' exited.")

    def _dispatch(self, message: dict[str, Any]) -> None:
        if "method" in message:
            if "id" in message:  # a server->client request (e.g. ping)
                reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
                if message["method"] == "ping":
                    reply["result"] = {}
                else:
                    reply["error"] = {"code": -32601, "message": "Not supported"}
                with contextlib.suppress(McpError):
                    self._send(reply)
            return
        request_id = message.get("id")
        with self._lock:
            answer = (
                self._pending.get(request_id) if isinstance(request_id, int) else None
            )
        if answer is not None:
            with contextlib.suppress(
                queue.Full
            ):  # a repeated answer never blocks the reader
                answer.put_nowait(message)

    def _fail_pending(self, reason: str) -> None:
        with self._lock:
            waiting = list(self._pending.values())
        for answer in waiting:
            with contextlib.suppress(queue.Full):
                answer.put_nowait({"error": {"message": reason}})
