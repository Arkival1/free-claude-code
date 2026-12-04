"""The orb's conversation loop: LM Studio chat completions + MCP tools + memory.

When the conversation grows past the context budget, older turns are summarised,
handed to the vault through the ``memory_offload`` tool and replaced by a short
memory note, so the owner can keep talking indefinitely.
"""

import json
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import httpx

from .advisor import ADVISOR_TOOL_NAME, ASK_ADVISOR_TOOL
from .toolbox import ALWAYS_TOOL_PATTERNS, openai_tool, select_tools

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
MAX_TOOL_ROUNDS = 8
TOOL_RESULT_CHARS = 6000
MEMORY_NOTE_CHARS = 3500
LOAD_TOOLS_NAME = "load_tools"
LOAD_TOOLS_MAX = 6  # tools one load_tools call may add
LOAD_TOOLS_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": LOAD_TOOLS_NAME,
        "description": (
            "Get any of your other tools by name (see 'All your tools' in your instructions). "
            "After this call you can use them straight away."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": 'Tool names, e.g. ["desktop_screenshot"]',
                }
            },
            "required": ["names"],
        },
    },
}
LOG_KEEP = 200  # chat lines the orb window can show again after a reload
THINK_TOKENS = 16_000  # room for a reply when Think used up the first try


def lms_command() -> str | None:
    """LM Studio's own command-line tool (installed with LM Studio)."""
    found = shutil.which("lms")
    if found:
        return found
    folder = Path.home() / ".lmstudio" / "bin"
    for name in ("lms.exe", "lms"):
        if (folder / name).is_file():
            return str(folder / name)
    return None


def start_lmstudio() -> bool:
    """Start LM Studio's local server, so the owner only has to open FCC."""
    lms = lms_command()
    if not lms:
        return False
    try:
        subprocess.run(
            [lms, "server", "start"],
            capture_output=True,
            timeout=90,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError, subprocess.SubprocessError:
        return False
    return True


def thinking_of(message: Mapping[str, Any]) -> str:
    """What the model thought before answering (LM Studio's Think), if anything."""
    reasoning = message.get("reasoning_content") or message.get("reasoning") or ""
    if isinstance(reasoning, str) and reasoning.strip():
        return reasoning.strip()
    content = str(message.get("content") or "")
    found = re.search(r"<think>(.*?)(?:</think>|$)", content, re.DOTALL | re.IGNORECASE)
    if found:
        return found.group(1).strip()
    if "</think>" in content:
        return content.split("</think>", 1)[0].strip()
    return ""


class Toolbox(Protocol):
    def tools(self) -> list[dict[str, Any]]: ...

    def has(self, suffix: str) -> str | None: ...

    def call(self, name: str, arguments: Mapping[str, Any]) -> str: ...


@dataclass(slots=True)
class OrbReply:
    text: str
    tools_used: list[str] = field(default_factory=list)
    compacted: bool = False
    model: str = ""
    thinking: str = ""


def clean_reply(text: str) -> str:
    text = _THINK.sub("", text or "")
    if "</think>" in text:  # opening tag was in the prompt template
        text = text.split("</think>", 1)[1]
    if "<think>" in text.lower():  # cut off while still thinking: no answer yet
        text = text[: text.lower().index("<think>")]
    return text.strip()


def tool_text(raw: str) -> str:
    """Plain text from a tool result, unwrapping JARVIS's {"ok", "result"} JSON."""
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    if not isinstance(data, dict) or "ok" not in data:
        return raw
    if not data.get("ok"):
        return f"ERROR: {data.get('error', 'the tool failed')}"
    value = data.get("result")
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


IMAGE_TOKENS = 1200  # what one screenshot costs a vision model, roughly
SCREEN_IMAGES = 2  # pictures sent per step (the newest ones)
LOOK_TEXT = (
    "Here is the screen from {tools}. Before you click: find the exact target in THIS "
    "picture (its words, colour and where it is). Use the picture's own pixel numbers "
    "with desktop_click_image / desktop_click_box_image. Small or unclear? Use "
    "desktop_screenshot_zoom first. After clicking, take a new screenshot and check it worked."
)
OLD_SCREEN = (
    "(An older screenshot was here. Take a new one if you need to see the screen.)"
)
_VISION_WORDS = ("image", "vision", "multimodal", "image_url")


def estimate_tokens(messages: Sequence[Mapping[str, Any]]) -> int:
    chars, images = 0, 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            chars += len(json.dumps({k: v for k, v in m.items() if k != "content"}))
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    images += 1
                elif isinstance(part, dict):
                    chars += len(str(part.get("text", "")))
        else:
            chars += len(json.dumps(m, ensure_ascii=False))
    return chars // 3 + images * IMAGE_TOKENS + 1


def screen_message(seen: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """A user turn carrying the newest screenshots, words first (that helps aim)."""
    tools = ", ".join(dict.fromkeys(name for name, _ in seen))
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": LOOK_TEXT.format(tools=tools)},
            *(
                {"type": "image_url", "image_url": {"url": url}}
                for _, url in seen[-SCREEN_IMAGES:]
            ),
        ],
    }


def _has_image(message: Mapping[str, Any]) -> bool:
    content = message.get("content")
    return isinstance(content, list) and any(
        isinstance(p, dict) and p.get("type") == "image_url" for p in content
    )


def drop_old_images(messages: list[dict[str, Any]]) -> None:
    """Keep only the newest screenshot: old ones fill the model's memory for nothing."""
    for message in messages:
        if _has_image(message):
            words = [
                str(p.get("text", ""))
                for p in message["content"]
                if isinstance(p, dict) and p.get("type") == "text"
            ]
            own = [w for w in words if not w.startswith("Here is the screen from")]
            message["content"] = "\n".join([*own, OLD_SCREEN]) if own else OLD_SCREEN


def has_images(messages: Sequence[Mapping[str, Any]]) -> bool:
    return any(_has_image(m) for m in messages)


def is_vision_refusal(text: str) -> bool:
    text = text.casefold()
    return any(word in text for word in _VISION_WORDS)


class OrbBrain:
    """One continuing conversation with the local model."""

    def __init__(
        self,
        *,
        base_url: str,
        toolbox: Toolbox,
        skills: str,
        model: str | None = None,
        context_tokens: int = 50_000,
        reply_tokens: int = 4000,
        tool_limit: int = 14,
        http: httpx.Client | None = None,
        clock: Callable[[], datetime] = datetime.now,
        starter: Callable[[], bool] = start_lmstudio,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.toolbox = toolbox
        self.skills = skills
        self.model = model
        self.context_tokens = context_tokens
        self.reply_tokens = reply_tokens
        self.tool_limit = tool_limit
        self.history: list[dict[str, Any]] = []
        # What the orb's chat panel shows (kept apart from what the model sees).
        self.log: list[dict[str, Any]] = []
        self.memory_note = ""
        self.hint = ""  # this turn's best tools (from JARVIS's tool_finder)
        self.tool_index = ""  # every tool name, so the model knows all it has
        self._offered: list[dict[str, Any]] = []
        self.resumed = False
        # Set by the studio when the owner turns the read-only API advisor on.
        self.advise_fn: Callable[[str], str] | None = None
        # Told about every tool call (the orb shows them in its activity feed).
        self.on_tool: Callable[[str], None] | None = None
        self._http = http or httpx.Client(timeout=httpx.Timeout(600.0, connect=5.0))
        self._clock = clock
        self._starter = starter
        self._started_server = False
        self.vision: bool | None = None  # False once LM Studio says the model can't see
        self._seen: list[tuple[str, str]] = []  # screenshots from this round's tools
        self._lock = threading.Lock()

    def _reach(self, send: Callable[[], httpx.Response]) -> httpx.Response:
        """Send a request to LM Studio, starting its server once if it is not running."""
        try:
            return send()
        except httpx.ConnectError:
            if self._started_server or not self._starter():
                raise
            self._started_server = True
            return send()

    # ---------- model discovery ----------
    def list_models(self) -> list[dict[str, Any]]:
        """Models LM Studio offers; loaded ones first when the native API says so."""
        root = self.base_url.removesuffix("/v1")
        try:
            response = self._reach(
                lambda: self._http.get(f"{root}/api/v0/models", timeout=5.0)
            )
            response.raise_for_status()
            data = response.json().get("data", [])
            models = [
                {"id": m["id"], "loaded": m.get("state") == "loaded"}
                for m in data
                if isinstance(m, dict)
                and m.get("type") in {"llm", "vlm"}
                and isinstance(m.get("id"), str)
            ]
            if models:
                return sorted(models, key=lambda m: not m["loaded"])
        except httpx.HTTPError, ValueError, KeyError:
            pass
        response = self._reach(
            lambda: self._http.get(f"{self.base_url}/models", timeout=5.0)
        )
        response.raise_for_status()
        return [
            {"id": m["id"], "loaded": False}
            for m in response.json().get("data", [])
            if isinstance(m, dict)
            and isinstance(m.get("id"), str)
            and "embed" not in m["id"].lower()
        ]

    def current_model(self) -> str:
        if not self.model:
            models = self.list_models()
            if not models:
                raise RuntimeError("LM Studio has no chat model. Load one first.")
            self.model = models[0]["id"]
        return self.model

    # ---------- conversation ----------
    def ask(self, text: str, images: Sequence[str] = ()) -> OrbReply:
        """One turn. images: screenshots sent with the message (data URLs), e.g. from the desktop orb."""
        with self._lock:
            try:
                model = self.current_model()
            except httpx.HTTPError as exc:
                raise RuntimeError(
                    f"Could not reach LM Studio at {self.base_url}: {exc}. "
                    "Open LM Studio and start its local server."
                ) from exc
            self._note_log({"who": "you", "text": text})
            if not self.resumed:
                self.resumed = True
                self._resume(text)
            if images and self.vision is not False:
                drop_old_images(self.history)
                self.history.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": text},
                            *(
                                {"type": "image_url", "image_url": {"url": url}}
                                for url in list(images)[-SCREEN_IMAGES:]
                            ),
                        ],
                    }
                )
            else:
                self.history.append({"role": "user", "content": text})
            compacted = self._compact_if_needed()
            reply = OrbReply(text="", compacted=compacted, model=model)
            fits = self._fitting_tools(text)
            offered = [
                openai_tool(t)
                for t in select_tools(
                    self.toolbox.tools(),
                    text,
                    always=(*ALWAYS_TOOL_PATTERNS, *fits),
                    limit=self.tool_limit,
                )
            ]
            if self.advise_fn is not None:
                offered.append(ASK_ADVISOR_TOOL)
            offered.append(LOAD_TOOLS_TOOL)
            self._offered = offered  # load_tools adds to this list during the turn
            self.tool_index = self._index(len(offered) - 1)
            for _ in range(MAX_TOOL_ROUNDS):
                message = self._complete(self._messages(), offered)
                reply.thinking = thinking_of(message) or reply.thinking
                calls = message.get("tool_calls") or []
                if not calls:
                    reply.text = clean_reply(message.get("content") or "")
                    break
                self.history.append(
                    {
                        "role": "assistant",
                        "content": clean_reply(message.get("content") or ""),
                        "tool_calls": calls,
                    }
                )
                for call in calls:
                    self.history.append(self._run_call(call, reply))
                if self._seen:
                    drop_old_images(self.history)
                    self.history.append(screen_message(self._seen))
                    self._seen = []
            else:
                final = self._complete(self._messages(), [])
                reply.text = clean_reply(final.get("content") or "")
            if not reply.text:
                reply.text = (
                    "Done." if reply.tools_used else "I have no answer for that."
                )
            self.history.append({"role": "assistant", "content": reply.text})
            self._note_log(
                {
                    "who": "jarvis",
                    "text": reply.text,
                    "tools": list(reply.tools_used),
                    "thinking": reply.thinking[-4000:],
                }
            )
            return reply

    def _note_log(self, line: dict[str, Any]) -> None:
        line["at"] = self._clock().strftime("%H:%M")
        self.log.append(line)
        del self.log[:-LOG_KEEP]

    def _fitting_tools(self, text: str) -> list[str]:
        """Ask JARVIS's tool_finder which tools fit this message, so a small model uses them
        instead of answering from memory. Empty when JARVIS has no tool_finder."""
        self.hint = ""
        finder = self.toolbox.has("tool_finder")
        if not finder:
            return []
        try:
            found = json.loads(
                tool_text(self.toolbox.call(finder, {"request": text[:500]}))
            )
        except ValueError, TypeError:
            return []
        picks = [
            f
            for f in (found.get("found") or [])
            if isinstance(f, dict) and f.get("tool")
        ][:3]
        if not picks:
            return []
        self.hint = (
            "Tools that fit this message (use them instead of answering from memory): "
            + "; ".join(f"{f['tool']}: {f.get('example', '')}" for f in picks)
        )
        return [str(f["tool"]) for f in picks]

    def new_conversation(self) -> str:
        """Save the current talk to the vault and start fresh (memory stays)."""
        with self._lock:
            saved = ""
            if any(m["role"] == "user" for m in self.history):
                summary = self._summarise(self.history)
                saved = self._offload(summary)
                self._remember(summary)
            self.history.clear()
            self.log.clear()
            return saved

    def resume(self, topic: str = "") -> str:
        with self._lock:
            self.resumed = True
            return self._resume(topic)

    # ---------- internals ----------
    def _system_prompt(self) -> str:
        now = self._clock().strftime("%A %d %B %Y, %H:%M")
        parts = [self.skills.strip()]
        if self.tool_index:
            parts.append(self.tool_index)
        parts.append(f"Current local time: {now}.")
        if self.hint:
            parts.append(self.hint)
        if self.memory_note:
            parts.append(
                "## Memory from earlier conversations (from the Obsidian vault)\n"
                + self.memory_note
            )
        return "\n\n".join(parts)

    def _messages(self) -> list[dict[str, Any]]:
        return [{"role": "system", "content": self._system_prompt()}, *self.history]

    def _complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.current_model(),
            "messages": messages,
            "temperature": 0.4,
            "max_tokens": self.reply_tokens,
            "stream": False,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        message, finish = self._post(body)
        # With Think on, a long think can use up the whole reply before any answer.
        # Give it room once more instead of answering "I have no answer".
        if (
            finish == "length"
            and not clean_reply(message.get("content") or "")
            and not message.get("tool_calls")
            and body["max_tokens"] < THINK_TOKENS
        ):
            body["max_tokens"] = THINK_TOKENS
            message, _ = self._post(body)
        return message

    def _post(self, body: dict[str, Any]) -> tuple[dict[str, Any], str]:
        try:
            response = self._reach(
                lambda: self._http.post(f"{self.base_url}/chat/completions", json=body)
            )
        except httpx.HTTPError as exc:
            raise RuntimeError(
                f"Could not reach LM Studio at {self.base_url}: {exc}. "
                "Open LM Studio and start its local server."
            ) from exc
        if (
            response.status_code == 400
            and has_images(body["messages"])
            and is_vision_refusal(response.text)
        ):
            # This model can't see pictures: carry on without them.
            self.vision = False
            drop_old_images(self.history)
            drop_old_images(body["messages"])
            return self._post(body)
        if response.status_code >= 400:
            raise RuntimeError(
                f"LM Studio answered {response.status_code}: {response.text[:300]}"
            )
        choices = response.json().get("choices") or [{}]
        message = choices[0].get("message") or {}
        finish = str(choices[0].get("finish_reason") or "")
        return (message if isinstance(message, dict) else {}), finish

    def _run_call(self, call: Mapping[str, Any], reply: OrbReply) -> dict[str, Any]:
        function = call.get("function") or {}
        name = str(function.get("name") or "")
        raw = function.get("arguments") or "{}"
        try:
            arguments = json.loads(raw) if isinstance(raw, str) else dict(raw)
            if not isinstance(arguments, dict):
                raise ValueError("arguments must be an object")
            if name == ADVISOR_TOOL_NAME:
                result = self._ask_advisor(arguments)
            elif name == LOAD_TOOLS_NAME:
                result = self._load_tools(arguments.get("names"))
            else:
                result = self._call_tool(name, arguments)
        except ValueError as exc:
            result = f"ERROR: the arguments for {name} were not valid JSON ({exc})."
        reply.tools_used.append(name)
        if self.on_tool is not None:
            self.on_tool(name)
        if len(result) > TOOL_RESULT_CHARS:
            result = result[:TOOL_RESULT_CHARS] + "\n...(cut; ask for less)"
        return {
            "role": "tool",
            "tool_call_id": str(call.get("id") or name),
            "content": result,
        }

    def _call_tool(self, name: str, arguments: Mapping[str, Any]) -> str:
        rich = getattr(self.toolbox, "call_rich", None)
        if rich is None:
            return self.toolbox.call(name, arguments)
        result, images = rich(name, arguments)
        if images and self.vision is False:
            return result + (
                "\n(This model cannot see pictures. Use desktop_ui_controls, "
                "desktop_click_named and desktop_read_text instead.)"
            )
        self._seen.extend((name, url) for url in images)
        return result

    def _index(self, shown: int) -> str:
        """Every tool's name (cheap: about 5 tokens each). Full descriptions are sent only
        for the tools that fit this message; load_tools fetches any of the others."""
        names = sorted(str(t.get("name", "")) for t in self.toolbox.tools())
        if not names:
            return ""
        return (
            f"## All your tools ({len(names)} in total)\n"
            f"Full details are attached for the {shown} that fit this message. To use any "
            "other one, call load_tools with its name first, then call it.\n"
            + ", ".join(names)
        )

    def _load_tools(self, names: Any) -> str:
        if isinstance(names, str):
            names = [names]
        if not isinstance(names, list) or not names:
            return 'ERROR: give names as a list, e.g. ["desktop_screenshot"].'
        tools = {str(t.get("name", "")): t for t in self.toolbox.tools()}
        have = {o["function"]["name"] for o in self._offered}
        added, missing = [], []
        for raw in names[:LOAD_TOOLS_MAX]:
            name = str(raw).strip()
            tool = tools.get(name) or next(
                (t for n, t in tools.items() if n.endswith(name)), None
            )
            if tool is None:
                missing.append(name)
                continue
            full = str(tool.get("name"))
            if full not in have:
                self._offered.append(openai_tool(tool))
                have.add(full)
            added.append(f"{full}: {str(tool.get('description') or '')[:300]}")
        lines = ["Ready to use now:", *added] if added else []
        if missing:
            lines.append("No tool called: " + ", ".join(missing))
        return "\n".join(lines)

    def _ask_advisor(self, arguments: Mapping[str, Any]) -> str:
        advise = self.advise_fn
        if advise is None:
            return "ERROR: the advisor is off. The owner can turn it on in the orb settings."
        try:
            return advise(str(arguments.get("question", "")))
        except RuntimeError as exc:
            return f"ERROR: {exc}"

    def _budget(self) -> int:
        return int(self.context_tokens * 0.55)

    def _compact_if_needed(self) -> bool:
        if estimate_tokens(self._messages()) <= self._budget() or len(self.history) < 4:
            return False
        cut = self._cut_point()
        if cut <= 0:
            return False
        old, self.history = self.history[:cut], self.history[cut:]
        summary = self._summarise(old)
        self._offload(summary)
        self._remember(summary)
        return True

    def _cut_point(self) -> int:
        """Index of a user turn near the middle, keeping tool exchanges whole."""
        users = [i for i, m in enumerate(self.history) if m["role"] == "user"]
        if len(users) < 2:
            return 0
        return users[len(users) // 2]

    def _summarise(self, messages: Sequence[Mapping[str, Any]]) -> str:
        lines = []
        for m in messages:
            content = m.get("content")
            if isinstance(
                content, list
            ):  # words sent with a screenshot: keep the words
                content = " ".join(
                    str(p.get("text", ""))
                    for p in content
                    if isinstance(p, dict) and p.get("type") == "text"
                )
            if m["role"] in {"user", "assistant"} and content:
                lines.append(f"{m['role'].upper()}: {content}")
            elif m["role"] == "tool":
                lines.append(f"TOOL RESULT: {str(m.get('content'))[:400]}")
        transcript = "\n".join(lines)[-24_000:]
        prompt = [
            {
                "role": "system",
                "content": "You write long-term memory notes for JARVIS. Be factual "
                "and brief. Never invent anything.",
            },
            {
                "role": "user",
                "content": "Summarise this conversation as Markdown with these "
                "headings: ## Facts about the owner, ## Decisions, ## Done, "
                "## Open tasks, ## Key details (names, paths, numbers). "
                "Skip empty headings.\n\n" + transcript,
            },
        ]
        try:
            text = clean_reply(self._complete(prompt, []).get("content") or "")
        except RuntimeError:
            text = ""
        return text or transcript[-3000:]

    def _offload(self, summary: str) -> str:
        tool = self.toolbox.has("memory_offload")
        if not tool:
            return ""
        stamp = self._clock().strftime("%Y-%m-%d %H:%M")
        raw = self.toolbox.call(
            tool,
            {
                "title": f"Orb conversation {stamp}",
                "content": summary,
                "kind": "conversation",
                "tags": ["orb", "conversation"],
            },
        )
        return tool_text(raw)

    def _remember(self, summary: str) -> None:
        note = (self.memory_note + "\n\n" + summary).strip()
        self.memory_note = note[-MEMORY_NOTE_CHARS:]

    def _resume(self, topic: str) -> str:
        tool = self.toolbox.has("memory_resume")
        if not tool:
            return ""
        result = tool_text(self.toolbox.call(tool, {"query": topic, "max_chars": 3000}))
        if result and not result.startswith("ERROR"):
            self.memory_note = result[-MEMORY_NOTE_CHARS:]
        return result
