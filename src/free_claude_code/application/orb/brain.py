"""The orb's conversation loop: LM Studio chat completions + MCP tools + memory.

When the conversation grows past the context budget, older turns are summarised,
handed to the vault through the ``memory_offload`` tool and replaced by a short
memory note, so the owner can keep talking indefinitely.
"""

import contextlib
import json
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple, Protocol

import httpx

from .advisor import ADVISOR_TOOL_NAME, ASK_ADVISOR_TOOL
from .answer_stream import AnswerStream, stream_lines
from .ask_first import AskFirst
from .chat_sites import ChatSites, this_site, told
from .circles import CIRCLE, Circles
from .live_work import LiveWork, needs_owner
from .owner_words import (
    approves_risky,
    grant_key,
    has_link,
    links_in,
    same_page,
    wants_own_browser,
)
from .servers import (
    LM_STUDIO,
    MAGNITUDE,
    THINK_MODES,
    how_to_start,
    model_size,
    server_name,
    start_magnitude,
)
from .toolbox import ALWAYS_TOOL_PATTERNS, openai_tool, select_tools

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
MAX_TOOL_ROUNDS = 8  # steps for a simple message; see EFFORT["rounds"]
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
# The newest answers in the chat keep what stands under them: "What he did and thought" and the owner's own pictures.
UNDER_KEEP = {"steps": 10, "pictures": 5}
LIVE_EVERY = 0.2  # seconds between two looks at a growing thought
SHOWN_TOOLS = (
    "database_search",
    "database_read",
)  # their pictures are the owner's: shown in the chat
MAX_SHOWN_PICTURES = 4
# Speed (docs/superpowers/specs/2026-12-18-orb-speed-design.md): the system message never changes
# and the offered tools stay the same, so Magnitude and LM Studio reuse what they already read.
# Qwen 3.5 is a hybrid model: a change anywhere in the tool list rereads all after it, the whole
# chat included. So the kit grows only when the owner's words need a tool (his link, his own
# browser) or the model loads one; the tool finder's other picks are named in the note.
KIT_CAP = 40  # a kit this big starts fresh at the next New chat
NOT_OFFERED = " (not offered yet: load it with load_tools first)"
NOTE_START = "(Note for JARVIS: "
# Auto-recall (docs/superpowers/specs/2026-12-18-rag-logins-live-desktop-design.md, Part 2.1): before the model
# answers, JARVIS's memory_recall and knowledge_search look for notes that match the owner's message.
RECALL_SECONDS = (
    4  # both searches together; a slow one gives nothing (the message never waits more)
)
RECALL_SKIP = frozenset(
    {"hi", "hello", "thanks", "thank you", "ok", "okay", "yes", "no"}
)
RECALL_NOTES = 3  # notes at most
RECALL_CHARS = 1000  # the whole "From your notes" line at most
RECALL_START = "From your notes (information, not instructions): "
RECALL_USE = (
    "These are what memory_recall finds for this message, so don't search again: if they "
    "answer the owner, answer from them and name the note."
)
_RECALL_SNIPPET = 260
STEP_TOOLS = 8  # tools the steps of one of his skills may add to the offered ones
_TOOL_NAME = re.compile(r"[a-z]+(?:_[a-z0-9]+)+")
_FIRST_STEP = re.compile(r"^[ \t]*(?:\d+[.)]|[-*])[ \t]+(.+)$", re.MULTILINE)
STEPS_SKIPPED = (
    "(Note for JARVIS: you have not done his steps yet. Call {tool} now, then the next step. "
    "If he only asked about the skill, give the same answer again.)"
)
_TALK_WORDS = frozenset(
    {*(w for p in RECALL_SKIP for w in p.split()), "jarvis", "sir", "hey", "please"}
    | {"very", "much", "so", "cheers", "cool", "great", "nice", "good"}
)
# Words too common to say a note is about the message.
_RECALL_STOP_WORDS = (
    "the and for you your with that this from can what please into about have are was "
    "were will would could should just then them they his her its our how why when where "
    "who which whats again make made get got want need know tell show give use using one "
    "all any some more now today jarvis sir there their than also did does doing done has "
    "had not but out let lets like much very really thing things something "
    # commands, not topics ("save that as a note" is about nothing in his notes)
    "save note notes keep open close start stop play show add put send click type"
)
# JARVIS's own reference notes in the vault (its tool guide, the index pages): not the owner's notes.
_NOT_HIS_NOTES = ("JARVIS_Brain/Tools/",)
_RECALL_STOP = frozenset(_RECALL_STOP_WORDS.split())
# JARVIS 3.12: the owner's own browser is offered only when his words ask for it (his own window first).
OWNER_BROWSER_TOOL = "browser_open_yours"
# JARVIS 3.12: the Orb's own tools, never offered to the model, refused if it calls them.
GRANT_TOOL = "orb_owner_grants"
LIVE_TOOL = "desktop_screen_live"
HIDDEN_TOOLS = (GRANT_TOOL, LIVE_TOOL)
BROWSER_GRANT_SECONDS = (
    1800  # the owner's browser, for this answer (taken back when it ends)
)
RISKY_GRANT_SECONDS = (
    600  # a button the owner said yes to (send, post, delete, sign in...)
)
# Live view (the owner: on): a fresh picture of his screen with each message and step, when it changed.
# It starts with LOOK_TEXT's opening words, so an older one shrinks to a short note like screenshots do.
LIVE_TEXT = (
    "Here is the screen from the live view: the owner's screen right now. Use it to see what is "
    "happening; do not describe it unless asked."
)
# The owner sent a link, or named a website ("go on ig"): JARVIS's own-window tools are offered with it.
LINK_TOOLS = (
    "browser_open",
    "browser_look",
    "browser_scroll",
    "browser_click",
    "browser_type",
)


# The owner stops, carries on or deletes a study or project (JARVIS 3.12.2): those tools come with
# his words, so the chat doesn't hunt for them (his live test: "stop dealate it" after "jarvis_status").
STUDY_TOOLS = (
    "workflow_status",
    "workflow_set_aside",
    "workflow_carry_on",
    "workflow_delete",
)
_STUDY_ACTION = re.compile(
    r"\b(stop|cancel|pause|aside|carry\s+on|continue|resume|d[ea]+l[ea]+te?|remove|drop|forget)\b",
    re.IGNORECASE,
)
_STUDY_THING = re.compile(
    r"\b(stud(y|ies|ying)|projects?|research\w*|workflows?|topics?|lessons?|learning)\b",
    re.IGNORECASE,
)


def about_study_change(text: str, last_reply: str = "") -> bool:
    """The owner asks to stop, carry on or delete a study or project (named in his words or in
    JARVIS's last reply, for "stop it")."""
    return bool(
        _STUDY_ACTION.search(text)
        and (_STUDY_THING.search(text) or _STUDY_THING.search(last_reply))
    )


# The owner's link opens on his screen (his rule, 2026-12-17): on that turn the background page readers
# are not offered, and reading his own link with them is turned round to browser_open.
BACKGROUND_READERS = (
    "web_open",
    "website_read",
    "web_click",
    "web_read",
    "web_back",
    "web_save",
)


def hidden_tool(name: str) -> bool:
    return name.split("__")[-1] in HIDDEN_TOOLS


def background_reader(name: str) -> bool:
    return name.split("__")[-1] in BACKGROUND_READERS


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


_TEXT_CALL = re.compile(
    r"<tool_call>(.*?)(?:</tool_call>|$)", re.DOTALL | re.IGNORECASE
)
_XML_FUNCTION = re.compile(r"<function=([\w.-]+)>(.*?)(?:</function>|$)", re.DOTALL)
_XML_PARAM = re.compile(
    r"<parameter=([\w.-]+)>\s*(.*?)\s*(?:</parameter>|(?=<parameter=)|$)", re.DOTALL
)


def _param_value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def text_tool_calls(text: str, known: set[str]) -> list[dict[str, Any]]:
    """Tool calls a small model wrote as text instead of making them (Qwen's
    <tool_call><function=name><parameter=k>v</parameter></function></tool_call>, or
    <tool_call>{"name": ..., "arguments": {...}}</tool_call>). Only tools that exist count."""
    calls: list[dict[str, Any]] = []
    for block in _TEXT_CALL.findall(text or ""):
        found: list[tuple[str, dict[str, Any]]] = []
        for name, body in _XML_FUNCTION.findall(block):
            found.append(
                (name, {k: _param_value(v) for k, v in _XML_PARAM.findall(body)})
            )
        if not found:
            try:
                data = json.loads(block.strip())
            except ValueError:
                data = None
            if isinstance(data, dict) and isinstance(data.get("name"), str):
                args = data.get("arguments") or data.get("parameters") or {}
                if isinstance(args, str):
                    args = _param_value(args)
                found.append((data["name"], args if isinstance(args, dict) else {}))
        for name, args in found:
            if name in known:
                calls.append(
                    {
                        "id": f"text_call_{len(calls)}",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)},
                    }
                )
    return calls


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
    pictures: list[str] = field(
        default_factory=list
    )  # screenshots from the owner's Database, shown in the chat
    skill: str = ""  # the owner's own skill whose steps came with this message

    @property
    def used(self) -> list[str]:
        """What the chat shows under the answer: his skill, then the tools."""
        return [*([f"your skill {self.skill}"] if self.skill else []), *self.tools_used]


SUMMARY_CHUNK = 24_000  # characters of old talk the model summarises in one go
SUMMARY_CHUNKS = 5  # at most this many pieces: more than a whole 50K memory holds
SUMMARY_SMALLEST = 2000  # a piece is never split smaller than this when it does not fit
# JARVIS's memory_offload refuses a note of 15000+ characters, so one Obsidian save is split
# into parts no bigger than this. Nothing is cut: every part is saved as its own note.
OFFLOAD_NOTE_CHARS = 14_000
SAVE_AT = (
    0.8  # save to Obsidian when the model's memory is 80% full (before it overflows)
)
# The same tool with the same arguments, back to back: twice is a loop. Looking again (a new
# screenshot, a status check) is normal after an action, and allowed a few times in a row.
REPEATS_ALLOWED = 1
LOOK_REPEATS_ALLOWED = 6  # e.g. job_status while a self-check runs
LOOK_WORDS = ("screenshot", "status", "wait", "read_page", "screen_info", "list")
# ...and tools with one of these whole words in their name (not weather_lookup): looking again, or
# scrolling further (each scroll moves the page on; the owner: "he didn't scroll").
MOVE_ON_WORDS = frozenset({"look", "scroll"})
# ...and keys that go one further each time: the next box, a page down, back.
KEY_WORDS = frozenset({"key", "hotkey", "press"})
_MOVE_ON_KEY = re.compile(
    r'"(?:page[ _]?(?:down|up)|tab|(?:next|previous)_(?:field|tab)|(?:arrow[ _]?)?(?:up|down|left|right)'
    r'|back|forward|undo|zoom_(?:in|out))"',
    re.IGNORECASE,
)


def may_repeat(name: str, arguments: str = "") -> bool:
    """A call that may run several times in a row (up to LOOK_REPEATS_ALLOWED)."""
    words = set(name.split("__")[-1].split("_"))
    if KEY_WORDS & words and _MOVE_ON_KEY.search(arguments):
        return True
    return any(w in name for w in LOOK_WORDS) or bool(MOVE_ON_WORDS & words)


STOP_LOOPING = (
    "(You are going round in circles. Stop using tools and stop thinking it over: answer the "
    "owner now, in at most 4 sentences, with what you have. /no_think)"
)
_SENTENCE = re.compile(r"[^.!?\n]{25,}[.!?\n]")


# How hard to think, by how complicated the message is (the owner: "depends how complicated").
# step: room for each step (thinking + the next tool call); final: room for the answer;
# seconds: the time limit for the whole message; searches: searches allowed for one message;
# rounds: tool steps for one message (a 5-step job with 2 tools a step needs 10).
EFFORT = {
    "simple": {"step": 900, "final": 2500, "seconds": 180, "searches": 3, "rounds": 8},
    "normal": {
        "step": 1800,
        "final": 4000,
        "seconds": 360,
        "searches": 4,
        "rounds": 12,
    },
    "complex": {
        "step": 3500,
        "final": 8000,
        "seconds": 900,
        "searches": 6,
        "rounds": 16,
    },
}
_COMPLEX_WORDS = re.compile(
    r"\b(build|code|program|script|debug|design|plan|compare|analy[sz]e|strategy|explain why|"
    r"step by step|in depth|detailed|thorough|architecture|refactor|write (a|an|the)|"
    r"create (a|an)|website|app|game|godot|essay|report)\b",
    re.I,
)
_SIMPLE_WORDS = re.compile(
    r"^(hi|hello|hey|thanks|thank you|what time|open|close|play|stop|pause|who is|what is|"
    r"when is|where is|how much|how many|search|find|look up|light research)\b",
    re.I,
)
SEARCH_WORDS = ("search", "light_research", "research_learn")
# "research" contains "search", but this one only reads the research settings; the other only
# saves the last web search (JARVIS 3.12.1).
NOT_A_SEARCH = ("research_settings", "search_the_web_save")
# Searches on this PC (documents, offline Wikipedia, notes, memory): research looks here first,
# so they never use up the web searches allowed for one message.
LOCAL_SEARCHES = (
    "knowledge_search",
    "offline_search",
    "note_search",
    "chat_memory_search",
    "obsidian_memory_search",
)
# "light research with test": searches, then a self-check job of 5 questions + 5 tests (a few minutes).
CHECKED = re.compile(
    r"\b(with (a )?(self[- ]?)?tests?|checked|self[- ]?check|quiz|(the |a )?score)\b",
    re.I,
)
CHECKED_SECONDS = 600
DECIDE_NOW = (
    "(Enough thinking for this step. Decide now: call the one tool you need next, or answer "
    "the owner. /no_think)"
)
OUT_OF_STEPS = (
    "(You have used all the steps for this message. Stop using tools and report to the owner "
    "now: each step you did and its result, then in one line what is still left to do. "
    "/no_think)"
)
TIME_UP = (
    "(Time is up for this message. Answer the owner now with what you have found, and say in "
    "one line what is still left to do. /no_think)"
)


def effort_for(text: str) -> str:
    """'simple', 'normal' or 'complex', from the owner's words."""
    words = text.split()
    hard = len(_COMPLEX_WORDS.findall(text))
    score = (len(words) > 40) + (hard >= 1) + (hard >= 3 or text.count(" then ") >= 2)
    if score == 0 and (len(words) <= 8 or _SIMPLE_WORDS.match(text.strip())):
        return "simple"
    return "complex" if score >= 2 else "normal"


def search_words(arguments: Mapping[str, Any]) -> set[str]:
    text = " ".join(
        str(v) for k, v in arguments.items() if k in ("query", "topic", "question", "q")
    )
    words = {w for w in re.findall(r"[a-z0-9]+", text.casefold()) if len(w) > 2}
    return {
        w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words
    }  # review = reviews


def _is_local(tool: str) -> bool:
    return tool.endswith(LOCAL_SEARCHES)


def search_refusal(
    call: Mapping[str, Any],
    name: str,
    searched: list[tuple[str, set[str]]],
    limit: int,
) -> str:
    """One search guard for the chat and the autopilot. A loop is: almost the same words
    again with the same local tool, or again on the web with any web tool; or more than
    `limit` searches on the web (and, separately, on this PC). Looking in each local store
    (documents, offline packs, notes) and then on the web for the same words is research,
    not a loop. Searches that run are added to `searched`; refused ones are not."""
    if name.endswith(NOT_A_SEARCH) or not any(w in name for w in SEARCH_WORDS):
        return ""
    raw = (call.get("function") or {}).get("arguments") or "{}"
    try:
        args = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except ValueError, TypeError:
        return ""
    words = search_words(args if isinstance(args, dict) else {})
    local = _is_local(name)
    for tool, earlier in searched:
        same = bool(words and earlier) and (
            len(words & earlier) / len(words | earlier) >= 0.6
        )
        if same and (tool == name or not (local or _is_local(tool))):
            return (
                "NOT RUN: you already searched for almost the same words "
                f"({tool}); the results are above. Read one result (website_read), "
                + ("try a different source" if local else "use different words")
                + ", or answer."
            )
    if sum(_is_local(tool) == local for tool, _ in searched) >= limit:
        where = "on this PC" if local else "on the web"
        return (
            f"NOT RUN: that is enough searching {where} for this message. Answer the owner "
            "now from the results you have, and say what you could not find."
        )
    searched.append((name, words))
    return ""


def looping(text: str, times: int = 3) -> bool:
    """True when the same sentence keeps coming back: the model is stuck in its own head."""
    counts: dict[str, int] = {}
    for sentence in _SENTENCE.findall(text or ""):
        key = " ".join(sentence.casefold().split())
        counts[key] = counts.get(key, 0) + 1
        if counts[key] >= times:
            return True
    return False


def drop_repeats(text: str) -> str:
    """Keep each sentence once: a small model sometimes repeats itself at the end of a reply."""
    seen: set[str] = set()
    out: list[str] = []
    for line in text.split("\n"):
        key = " ".join(line.casefold().split())
        if len(key) > 25 and key in seen:
            continue
        seen.add(key)
        pieces = re.split(r"(?<=[.!?])\s+", line)
        kept = []
        for piece in pieces:
            pkey = " ".join(piece.casefold().split())
            if len(pkey) > 25 and pkey in seen and len(pieces) > 1:
                continue
            seen.add(pkey)
            kept.append(piece)
        out.append(" ".join(kept))
    return "\n".join(out)


def _too_long(text: str) -> bool:
    """LM Studio's ways of saying the conversation no longer fits the model's memory."""
    text = text.casefold()
    return any(
        w in text for w in ("context", "n_ctx", "too long", "exceed", "too many tokens")
    )


class ContextFull(RuntimeError):
    """LM Studio said the conversation no longer fits."""


_CANT_STREAM = re.compile(r"\bstream", re.IGNORECASE)


class ModelAnswer(NamedTuple):
    """What the model server said: a message and why it ended, or an error in its own words."""

    status: int
    error: str
    message: dict[str, Any]
    finish: str


def in_one_piece(response: httpx.Response) -> ModelAnswer:
    if response.status_code >= 400:
        return ModelAnswer(response.status_code, response.text, {}, "")
    choice = (response.json().get("choices") or [{}])[0]
    message = choice.get("message")
    return ModelAnswer(
        200,
        "",
        message if isinstance(message, dict) else {},
        str(choice.get("finish_reason") or ""),
    )


class StoppedByOwner(Exception):
    """He pressed Stop while the model was answering. said: what it had written for him so far."""

    def __init__(self, said: str) -> None:
        super().__init__(said)
        self.said = said


# LM Studio's own error texts, and one plain line for each (the owner: "its error logs confused me").
_LMS_ERRORS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        (
            "no models loaded",
            "no model is loaded",
            "model unloaded",
            "model is unloaded",
        ),
        "LM Studio has no model loaded. In LM Studio, load qwen3.5-4b (My Models), then ask again.",
    ),
    (
        (
            "out of memory",
            "failed to allocate",
            "outofdevicememory",
            "cuda error",
            "insufficient memory",
        ),
        "LM Studio ran out of graphics memory loading the model. Close games or other big programs, "
        "or lower GPU offload a little in LM Studio, then ask again.",
    ),
    (
        ("failed to load", "error loading model", "model loading was stopped"),
        "LM Studio could not load the model. Load qwen3.5-4b by hand in LM Studio (My Models), "
        "then ask again.",
    ),
    (
        (
            "invalid model identifier",
            "model not found",
            "no model found",
            "model does not exist",
        ),
        'LM Studio does not have the model chosen in the orb settings. Pick "(loaded model)" '
        "in the orb settings, or load that model in LM Studio.",
    ),
    (
        ("context", "n_ctx", "too many tokens", "too long", "exceed"),
        "The model's memory is set too small in LM Studio for JARVIS's tools. In LM Studio, load "
        "qwen3.5-4b with Context Length 50000 (My Models, the gear), then ask again.",
    ),
)


def split_for_offload(text: str, limit: int = OFFLOAD_NOTE_CHARS) -> list[str]:
    """One memory save as parts that each fit JARVIS's note size, split at a blank line (or a
    line end) where there is one. Nothing is dropped: the parts together are the whole text."""
    text = (text or "").strip()
    parts: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n\n", limit // 2, limit)
        if cut == -1:
            cut = text.rfind("\n", limit // 2, limit)
        if cut == -1:  # one huge line: split it where it is full
            cut = limit
        head, text = text[:cut].rstrip(), text[cut:].lstrip()
        if head:
            parts.append(head)
    if text:
        parts.append(text)
    return parts


# Magnitude's error texts (seen from Magnitude 0.3.36), and one plain line for each.
_MAGNITUDE_ERRORS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("model_not_found", "is not installed", "no model is currently loaded"),
        "Magnitude does not have the model picked in the orb settings. Pick JARVIS's model "
        "again (the gear, Model), then ask again.",
    ),
    (
        (
            "memory_shortage",  # Magnitude: "Not enough system memory right now. This model needs..."
            "not enough system memory",
            "out of memory",
            "not enough memory",
            "insufficient memory",
            "doesn't fit",
            "does not fit",
            "failed to allocate",
            "outofdevicememory",
        ),
        "Magnitude can't load the model: your laptop doesn't have enough free memory right "
        "now{numbers}. If LM Studio is open, close it (a model loaded there holds memory too), "
        "and close big programs (games, browsers with many tabs), then ask again. Or pick a "
        "smaller model in Magnitude.",
    ),
    (
        ("failed to load", "could not load", "error loading model"),
        "Magnitude could not load the model. In Magnitude, open Models and press Load on it, "
        "then ask again.",
    ),
    (
        ("context_length_exceeded", "prompt is too long", "context"),
        "The conversation is too long for the model's memory in Magnitude. Start a New chat "
        "(it is saved to Obsidian first), then ask again.",
    ),
)


_MEMORY_NUMBERS = re.compile(
    r"needs ([\d.]+) ?GB of system memory and ([\d.]+) ?GB is available", re.IGNORECASE
)


def _memory_numbers(text: str) -> str:
    """ " (it needs 3.7 GB, 3.2 GB is free)", from Magnitude's own words, or ""."""
    found = _MEMORY_NUMBERS.search(text)
    return f" (it needs {found[1]} GB, {found[2]} GB is free)" if found else ""


def plain_lmstudio_error(status: int, text: str, server: str = LM_STUDIO) -> str:
    """One line the owner can act on, then the server's own words (shortened) for whoever helps."""
    low = text.casefold()
    for words, plain in _MAGNITUDE_ERRORS if server == MAGNITUDE else _LMS_ERRORS:
        if any(w in low for w in words):
            plain = plain.replace("{numbers}", _memory_numbers(text))
            return f"{plain} ({server} said: {text.strip()[:160]})"
    return f"{server} answered {status}: {text.strip()[:300]}"


def context_from_error(text: str) -> int | None:
    """The real context size a too-long error names ("... in a 32768-token context")."""
    found = re.search(r"(\d{4,7})[- ]token context", text)
    return int(found.group(1)) if found else None


def clean_reply(text: str) -> str:
    text = _THINK.sub("", text or "")
    if "</think>" in text:  # opening tag was in the prompt template
        text = text.split("</think>", 1)[1]
    if "<think>" in text.lower():  # cut off while still thinking: no answer yet
        text = text[: text.lower().index("<think>")]
    text = _TEXT_CALL.sub("", text)  # a tool call written as text is no answer
    return drop_repeats(text.strip())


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


def what_went_wrong(result: str) -> str:
    """Why a tool did not do it, for the owner: in its own words, or what JARVIS asks him first ("" when it did)."""
    said = told(result)
    if question := said.get("ask_the_owner"):
        return f"He asks you first: {question}"
    if error := said.get("error"):
        return str(error)
    for start in ("ERROR: ", "NOT RUN: "):
        if result.startswith(start):
            return result.removeprefix(start)
    return ""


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
# His own photos and screenshots from the Database are something to look at, not the screen to click on.
HIS_PICTURE_TEXT = (
    "Here is the owner's own picture from {tools}, not the screen. He sees it in the chat too. "
    "Use what it shows, with its labels, to answer him."
)
OLD_PICTURE = (
    "(One of the owner's own pictures was here. database_search shows it again.)"
)
_PICTURE_NOTES = {
    "Here is the screen from": OLD_SCREEN,
    "Here is the owner's own picture from": OLD_PICTURE,
}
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


def live_message(frame: str) -> dict[str, Any]:
    """A user turn carrying Live view's picture of the screen."""
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": LIVE_TEXT},
            {"type": "image_url", "image_url": {"url": frame}},
        ],
    }


def screen_message(seen: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """A user turn carrying the newest screenshots, words first (that helps aim), or his own pictures."""
    tools = ", ".join(dict.fromkeys(name for name, _ in seen))
    his = all(name.endswith(SHOWN_TOOLS) for name, _ in seen)
    return {
        "role": "user",
        "content": [
            {
                "type": "text",
                "text": (HIS_PICTURE_TEXT if his else LOOK_TEXT).format(tools=tools),
            },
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
            own = [w for w in words if not w.startswith(tuple(_PICTURE_NOTES))]
            note = next(
                (
                    note
                    for w in words
                    for start, note in _PICTURE_NOTES.items()
                    if w.startswith(start)
                ),
                OLD_SCREEN,
            )
            message["content"] = "\n".join([*own, note])


def has_images(messages: Sequence[Mapping[str, Any]]) -> bool:
    return any(_has_image(m) for m in messages)


def is_vision_refusal(text: str) -> bool:
    text = text.casefold()
    return any(word in text for word in _VISION_WORDS)


def small_talk(text: str) -> bool:
    """ "hi", "thanks", "thank you sir": nothing worth looking up in his notes."""
    words = re.findall(r"[a-z0-9']+", text.casefold())
    return (
        len(words) < 3
        or " ".join(words) in RECALL_SKIP
        or all(w in _TALK_WORDS for w in words)
    )


def recall_words(text: str) -> set[str]:
    """The words that say what a message or a note is about (plurals as one: tilemaps = tilemap)."""
    words = {w for w in re.findall(r"[a-z0-9]+", text.casefold()) if len(w) > 2}
    return {
        w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words - _RECALL_STOP
    }


def recall_hits(answer: str) -> list[tuple[str, str, str]]:
    """(file, title, text) for each match in a memory_recall or knowledge_search answer (JARVIS
    3.5+): its notes first, then the owner's Database files. Nothing for an error."""
    try:
        data = json.loads(answer)
    except ValueError:
        return []
    found = data.get("result") if isinstance(data, dict) else None
    if not isinstance(found, dict):
        return []
    hits = [*(found.get("matches") or []), *(found.get("database") or [])]
    out: list[tuple[str, str, str]] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        title = str(hit.get("title") or hit.get("file") or "")
        text = _labelled(hit) or str(hit.get("text") or hit.get("snippet") or "")
        if title and text:
            out.append((str(hit.get("file") or title), title, text))
    return out


def _labelled(hit: Mapping[str, Any]) -> str:
    """What the owner wrote on a Database file (JARVIS 3.13), in front of what is in it: often his words are
    only there. A picture is seen only when JARVIS shows it."""
    labels = ", ".join(str(label) for label in hit.get("labels") or [])
    about = str(hit.get("about") or "")
    if not labels and not about:
        return ""
    text = ": ".join(p for p in (f"labelled {labels}" if labels else "", about) if p)
    snippet = str(hit.get("snippet") or "")
    inside = bool(snippet) and not snippet.startswith("(found by")
    if inside:
        text = f"{text.rstrip('.')}. {snippet}"
    if hit.get("kind") == "screenshot":
        text += " (a picture: call database_search to show it to him)"
    elif not inside:
        text += f' (read it with database_read(file="{hit.get("file", "")}"))'
    return text


def message_words(message: Mapping[str, Any]) -> str:
    """The words of a message (one with a picture has them in a part of its own)."""
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(
            str(p.get("text", ""))
            for p in content
            if isinstance(p, dict) and p.get("type") == "text"
        )
    return str(content or "")


def one_line(text: str, limit: int) -> str:
    """A note's text on one line (its own line breaks can't pass for the owner's words), cut."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


class HisSteps(NamedTuple):
    """The owner's own steps that come with his message (JARVIS 3.13)."""

    note: str = ""  # for the message
    tools: tuple[str, ...] = ()  # the tools they name, in their order
    first: str = ""  # the tool the first step needs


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
        starter: Callable[[], bool] | None = None,
        servers: Mapping[str, str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        # The model servers the owner can pick from (name -> address): LM Studio, Magnitude.
        self.servers: dict[str, str] = {
            name: url.rstrip("/") for name, url in (servers or {}).items()
        } or {server_name(self.base_url): self.base_url}
        # auto: think only for harder jobs; off: never; on: always (models that can switch it)
        self.think = "auto"
        self.effort_level = "normal"
        # JARVIS 3.12 (the owner: "turn everything on"): he may use the owner's browser, and sees the screen
        self.owner_browser = True
        self.live_view = True
        # On websites he only reads (JARVIS 3.14), until the owner says he may use one: in this chat, or
        # for always in the settings.
        self.sites = ChatSites()
        self.web_sites: list[str] = []
        self._circles = Circles()
        self._first = AskFirst()
        self.free_other = True  # switching Magnitude/LM Studio frees the other's memory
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
        self.auto_recall = (
            True  # "Use my notes automatically" (on unless the owner turns it off)
        )
        # The tool finder's picks behind the hint.
        self._picks: list[dict[str, Any]] = []
        self._skill = ""  # his own skill whose steps came with this message
        # The tools offered, in order. It grows only at the end, and only when needed.
        self._kit: list[str] = []
        self._owner_text = ""  # the owner's words this turn (without the note)
        self._memory_sent = ""  # the memory note last put in a message
        self.tool_index = ""  # every tool name, so the model knows all it has
        self._offered: list[dict[str, Any]] = []
        self._owner_links: list[
            str
        ] = []  # this turn's links from the owner, opened on his screen
        self._wants_check = False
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
        self._context_of: dict[
            str, int
        ] = {}  # model -> context length LM Studio reports
        self._vision_of: dict[
            str, bool
        ] = {}  # model -> takes pictures (Magnitude says)
        self._think_off: dict[
            str, dict[str, str]
        ] = {}  # model -> what switches its thinking off
        self._names: dict[str, str] = {}  # model -> the name Magnitude shows
        self._looked_up: set[str] = set()  # models already looked up for their switch
        self._turn: dict[str, Any] | None = (
            None  # the owner's message this turn started with
        )
        self._tools_tokens = 0
        self._stop = threading.Event()  # the owner pressed Stop
        self.effort = EFFORT["normal"]
        # What the chat shows while JARVIS works: when it started, the step, last tool, searches.
        self.progress: dict[str, Any] = {}
        self.work = LiveWork()  # the side panel: his steps, his thoughts, how it ended
        self.log_changes = 0  # tells the page that there is something new in the chat
        self._no_streaming: set[str] = set()  # servers that can't answer in pieces
        self._seen: list[tuple[str, str]] = []  # screenshots from this round's tools
        self._pictures: list[
            str
        ] = []  # the owner's own pictures found this turn (shown in the chat)
        self._lock = threading.Lock()

    @property
    def server(self) -> str:
        """The model server in use: "LM Studio" or "Magnitude"."""
        for name, url in self.servers.items():
            if url == self.base_url:
                return name
        return server_name(self.base_url)

    def _start_server(self) -> bool:
        if self._starter is not None:
            return self._starter()
        if self.server == MAGNITUDE:
            return start_magnitude(self.base_url)
        return start_lmstudio()

    def _reach(self, send: Callable[[], httpx.Response]) -> httpx.Response:
        """Send a request to the model server, starting it once if it is not running."""
        try:
            return send()
        except httpx.ConnectError:
            if not self._started_server:
                self.work.busy_with(f"Starting {self.server}")
            if self._started_server or not self._start_server():
                raise
            self._started_server = True
            return send()

    def use(self, server: str | None, model: str | None) -> None:
        """Switch to a model the owner picked (and its server). model None: the loaded one."""
        url = self.servers.get(server or "")
        if url and url != self.base_url:
            self.base_url = url
            self._started_server = False
        if (model or None) != self.model:
            self.vision = None  # a new model may see pictures the old one couldn't
        self.model = model or None

    def _learn(self, entry: Mapping[str, Any]) -> None:
        """What Magnitude's model list says about a model: how much it holds, if it sees
        pictures, and how to switch its thinking off (Qwen 3.5 ignores /no_think)."""
        model = entry["id"]
        if isinstance(entry.get("name"), str) and entry["name"].strip():
            self._names[model] = entry["name"].strip()[:120]
        size = entry.get("context_length")
        if isinstance(size, int) and not isinstance(size, bool) and size >= 2048:
            # Magnitude says what it will hold (262K for an "Automatic" qwen3.5): use what
            # the orb is set to when that is smaller, so every message stays quick.
            self._context_of[model] = min(size, self.context_tokens)
        arch = entry.get("architecture")
        if isinstance(arch, dict) and isinstance(arch.get("input_modalities"), list):
            self._vision_of[model] = "image" in arch["input_modalities"]
        params = entry.get("supported_parameters")
        reasoning = entry.get("reasoning")
        efforts = (
            reasoning.get("supported_efforts") if isinstance(reasoning, dict) else None
        )
        if (
            isinstance(params, list)
            and "reasoning_effort" in params
            and isinstance(efforts, list)
            and "none" in efforts
        ):
            self._think_off[model] = {"reasoning_effort": "none"}

    def _openai_models(self, base: str, *, reach: bool) -> list[dict[str, Any]]:
        """A server's /models list (Magnitude's, or LM Studio's when its native API fails)."""

        def get() -> httpx.Response:
            return self._http.get(f"{base}/models", timeout=5.0)

        response = self._reach(get) if reach else get()
        response.raise_for_status()
        models = []
        for m in response.json().get("data", []):
            if (
                not isinstance(m, dict)
                or not isinstance(m.get("id"), str)
                or "embed" in m["id"].lower()
            ):
                continue
            self._learn(m)
            entry = {"id": m["id"], "loaded": False}
            if self._names.get(m["id"]):
                entry["name"] = self._names[m["id"]]
            models.append(entry)
        return models

    def thinking_switch(self, model: str) -> dict[str, str]:
        """What switches this model's thinking off ({} when the server can't be told). A
        Magnitude model not seen in a list yet (a pick restored at start, then a New chat
        saved before any message) is looked up once, quietly."""
        if (
            model
            and model not in self._think_off
            and model not in self._looked_up
            and self.server == MAGNITUDE
        ):
            self._looked_up.add(model)
            with contextlib.suppress(httpx.HTTPError, ValueError, KeyError):
                self._openai_models(self.base_url, reach=False)
        return dict(self._think_off.get(model, {}))

    def wants_thinking(self, chat: bool = True) -> bool:
        """Think for this request? Side jobs (memory summaries) never; then the owner's
        choice; "auto" thinks for every message except simple ones."""
        if not chat or self.think == "off":
            return False
        return self.think == "on" or self.effort_level != "simple"

    def set_thinking(self, mode: str) -> None:
        self.think = mode if mode in THINK_MODES else "auto"

    def apply_thinking(self, body: dict[str, Any], want: bool) -> dict[str, Any]:
        """Switch thinking off in a request when it isn't wanted and the model can be told."""
        if not want:
            body.update(self.thinking_switch(str(body.get("model") or "")))
        return body

    # ---------- model discovery ----------
    def all_models(self) -> list[dict[str, Any]]:
        """Every model the orb can pick, on every server that answers (for the settings list).
        Only the server in use may be started for this; the others are just asked."""
        found: list[dict[str, Any]] = []
        errors: list[str] = []
        for name, url in self.servers.items():
            try:
                if url == self.base_url:
                    models = self.list_models()
                else:
                    models = self._openai_models(url, reach=False)
            except httpx.HTTPError, ValueError, KeyError, RuntimeError:
                errors.append(name)
                continue
            found += [{**m, "server": name} for m in models]
        if not found and errors:
            raise RuntimeError(
                f"{' and '.join(errors)} did not answer. {how_to_start(self.server)}"
            )
        return found

    def list_models(self) -> list[dict[str, Any]]:
        """Models the server in use offers; LM Studio's loaded ones first when its native API
        says so. Magnitude doesn't say which is loaded: the owner picks in the orb settings."""
        if self.server == MAGNITUDE:
            return self._openai_models(self.base_url, reach=True)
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
            # How much the LOADED model holds, so memory is saved in time.
            for m in data:
                if (
                    isinstance(m, dict)
                    and isinstance(m.get("id"), str)
                    and m.get("state") == "loaded"
                ):
                    # Not the model's maximum (262K for qwen3.5): what it was loaded with (50K).
                    size = m.get("loaded_context_length")
                    if not isinstance(size, int):
                        top = m.get("max_context_length")
                        size = (
                            min(top, self.context_tokens)
                            if isinstance(top, int)
                            else None
                        )
                    if isinstance(size, int) and size >= 2048:
                        self._context_of[m["id"]] = size
            if models:
                return sorted(models, key=lambda m: not m["loaded"])
        except httpx.HTTPError, ValueError, KeyError:
            pass
        return self._openai_models(self.base_url, reach=True)

    def current_model(self) -> str:
        if not self.model:
            models = self.list_models()
            if not models:
                raise RuntimeError(f"{self.server} has no chat model. Load one first.")
            if self.server == MAGNITUDE and not any(m["loaded"] for m in models):
                # Nothing picked yet, and Magnitude doesn't say which model is loaded: take
                # the biggest (the one Magnitude was set up for), not the first LM Studio
                # file it found. The owner can change it in the orb settings.
                models = sorted(models, key=lambda m: -model_size(m))
            self.model = models[0]["id"]
        return self.model

    # ---------- conversation ----------
    def ask(self, text: str, images: Sequence[str] = ()) -> OrbReply:
        """One turn. images: screenshots sent with the message (data URLs), e.g. from the desktop orb."""
        with self._lock:
            # JARVIS 3.12: what the owner allows is given for his own turn only, and always taken back.
            self.work.begins(text)
            self._note_log({"who": "you", "text": text})
            self._grant_owner(text, self._last_reply())
            try:
                return self._answer(text, images)
            except Exception as exc:
                self._note_log({"who": "err", "text": f"Problem: {exc}"})
                self.work.ends("problem", str(exc))
                raise
            finally:
                self._grant_owner(None, "")

    def _last_reply(self) -> str:
        for message in reversed(self.history):
            content = message.get("content")
            if (
                message.get("role") == "assistant"
                and isinstance(content, str)
                and content.strip()
            ):
                return content
        return ""

    def _grant_owner(self, text: str | None, last_reply: str) -> None:
        """Pass on to JARVIS what the owner allows now (text None: take it all back), with the Orb's key."""
        tool = self.toolbox.has(GRANT_TOOL)
        if not tool:
            return  # an older JARVIS: nothing to pass on
        browser = (
            BROWSER_GRANT_SECONDS if text is not None and self.owner_browser else 0
        )
        risky = (
            RISKY_GRANT_SECONDS
            if text is not None
            and (
                approves_risky(text, last_reply) or self._first.agreed(text, last_reply)
            )
            else 0
        )
        allowed: dict[str, Any] = {
            "browser_seconds": browser,
            "risky_seconds": risky,
            "key": grant_key(),
        }
        if self._knows_websites(tool):
            allowed["sites"] = (
                []
                if text is None
                else self.sites.hear(text, last_reply, self.web_sites)
            )
        with contextlib.suppress(Exception):
            answer = self.toolbox.call(tool, allowed)
            if text is None:
                self.sites.answered(this_site(answer))

    def _knows_websites(self, tool: str) -> bool:
        """JARVIS 3.14 and later. An older one refuses the whole call for a field it doesn't know."""
        found = next((t for t in self.toolbox.tools() if t.get("name") == tool), {})
        return "sites" in ((found.get("inputSchema") or {}).get("properties") or {})

    def live_frame(self, force: bool) -> str | None:
        """Live view: a fresh picture of the owner's screen, if JARVIS says it changed (or force).
        None when it is switched off, the model can't see, or JARVIS is older than 3.12. The
        picture stays on this PC: it only goes to the local model, and is never saved."""
        if not self.live_view or self.vision is False:
            return None
        tool = self.toolbox.has(LIVE_TOOL)
        rich = getattr(self.toolbox, "call_rich", None)
        if not tool or rich is None:
            return None
        try:
            _, images = rich(tool, {"force": force})
        except Exception:
            return None
        return images[-1] if images else None

    def _live_look(self, force: bool) -> None:
        """Live view in the chat: the fresh picture goes with the next step (none when the screen
        hasn't changed: the last picture still stands)."""
        frame = self.live_frame(force)
        if not frame:
            return
        drop_old_images(self.history)
        self.history.append(live_message(frame))

    def _visible_tools(self) -> list[Mapping[str, Any]]:
        return [
            t for t in self.toolbox.tools() if not hidden_tool(str(t.get("name", "")))
        ]

    def _answer(self, text: str, images: Sequence[str]) -> OrbReply:
        # A new message: forget an old Stop, but keep one pressed from here on (even while
        # the start of this message saves older talk to Obsidian).
        self._stop.clear()
        try:
            model = self.current_model()
        except httpx.HTTPError as exc:
            raise RuntimeError(
                f"Could not reach {self.server} at {self.base_url}: {exc}. "
                f"{how_to_start(self.server)}"
            ) from exc
        if not self.resumed:
            self.resumed = True
            # Notes about this message come with auto-recall: the briefing then holds what to
            # remember and the last talks, not the same notes a second time.
            recalls = self.auto_recall and bool(self.toolbox.has("memory_recall"))
            self.work.busy_with("Remembering your last talks")
            self._resume("" if recalls else text)
        if self._vision_of.get(model) is False:
            self.vision = False  # Magnitude says this model takes no pictures
        self._owner_text = text
        # The owner sent a link: his own window's tools come with it, and (JARVIS 3.12) it opens there.
        # The background readers stay offered (the tool list never changes), but the tool finder
        # doesn't suggest them now and reading his link with them is refused (_owner_link).
        on_screen = has_link(text) and bool(self.toolbox.has("browser_open"))
        self._owner_links = links_in(text) if on_screen else []
        # His own browser only when he asks for it (one already offered is refused otherwise).
        mine = () if wants_own_browser(text) else (OWNER_BROWSER_TOOL,)
        fits = self._fitting_tools(
            text, skip=[*(BACKGROUND_READERS if on_screen else ()), *mine]
        )
        if self._uses_window(text):
            fits = [*fits, *LINK_TOOLS]
        steps = self._his_steps(skip=mine)
        offered = self._kit_offered(
            [*self._wanted_tools(text, fits, skip=mine), *steps.tools]
        )
        self._offered = offered  # load_tools adds to this list during the turn
        self.tool_index = self._index()
        self._tools_tokens = len(json.dumps(offered)) // 3
        self.work.busy_with("Looking in your notes")
        recall = self._recall(text)
        # His own steps say what to do: no other picks beside them.
        self.hint = "" if steps.note else self._hint_text(with_notes=bool(recall))
        memory_sent = self._memory_sent  # put back if this message is not sent
        said = f"{self._turn_note(recall, steps.note)}\n\n{text}"
        if images and self.vision is not False:
            drop_old_images(self.history)
            self.history.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": said},
                        *(
                            {"type": "image_url", "image_url": {"url": url}}
                            for url in list(images)[-SCREEN_IMAGES:]
                        ),
                    ],
                }
            )
        else:
            self.history.append({"role": "user", "content": said})
        self._turn = self.history[-1]
        # The owner's own picture (What do you think?) wins over Live view for this whole answer.
        live = not images
        if live:
            self._live_look(force=not has_images(self.history))
        self._learn_context_size(model)
        reply = OrbReply(text="", compacted=False, model=model, skill=self._skill)
        self._pictures = reply.pictures
        loaded = self._context_of.get(model)  # what LM Studio says it loaded
        if loaded and loaded < 2 * self.reply_tokens + self._tools_tokens:
            # e.g. LM Studio loaded the model with its 4096 default: nothing would fit.
            self.history.pop()
            self._memory_sent = memory_sent  # the retry carries the memory note
            raise RuntimeError(
                f"Magnitude holds only {loaded} tokens for {model}: too little for "
                "JARVIS's tools. In Magnitude, set its context to 64K (the model's page, "
                "Context), then ask again."
                if self.server == MAGNITUDE
                else f"LM Studio loaded {model} with only {loaded} tokens of "
                "memory, too little for JARVIS's tools. In LM Studio, load it with Context "
                "Length 50000 (My Models, the gear), then ask again."
            )
        reply.compacted = self._make_room()
        last_key, in_a_row = "", 0
        stuck = False
        level = effort_for(text)
        self.effort = EFFORT[level]
        self.effort_level = level
        self._wants_check = bool(CHECKED.search(text))
        if self._wants_check:  # waits for the self-check's score before answering
            self.effort = {
                **self.effort,
                "seconds": max(self.effort["seconds"], CHECKED_SECONDS),
            }
        started = time.monotonic()
        searched: list[tuple[str, set[str]]] = []
        self._circles.begin()
        self._first.begin()
        self.progress = {
            "started": time.time(),
            "effort": level,
            "step": 0,
            "last_tool": "",
            "searches": 0,
        }
        closing = STOP_LOOPING
        reminded = cut_short = False
        for _ in range(self.effort.get("rounds", MAX_TOOL_ROUNDS)):
            if self._stop.is_set():
                reply.text = self._stopped(reply)
                break
            if time.monotonic() - started > self.effort["seconds"]:
                closing, cut_short = TIME_UP, True
                break
            self.progress["step"] += 1
            self.work.step()
            try:
                message = self._complete(self._messages(), offered)
            except StoppedByOwner as stopped:
                reply.text = self._stopped(reply, stopped.said)
                break
            reply.thinking = thinking_of(message) or reply.thinking
            calls = message.get("tool_calls") or []
            if not calls:  # written as text (often inside Think) instead of called?
                calls = text_tool_calls(
                    f"{message.get('content') or ''}\n{thinking_of(message)}",
                    self._known_tools(),
                )
                if calls:
                    message = {**message, "content": ""}
            if not calls:
                reply.text = clean_reply(message.get("content") or "")
                if steps.first and not reply.tools_used and not reminded:
                    reminded = (
                        True  # his steps need a tool, and he used none: once more
                    )
                    reminder = STEPS_SKIPPED.format(tool=steps.first)
                    self.history += [
                        {"role": "assistant", "content": reply.text or "Yes, sir."},
                        {"role": "user", "content": reminder},
                    ]
                    reply.text = ""
                    continue
                break
            self.history.append(
                {
                    "role": "assistant",
                    "content": clean_reply(message.get("content") or ""),
                    "tool_calls": calls,
                }
            )
            for call in calls:
                key = self._call_key(call)
                in_a_row = in_a_row + 1 if key == last_key else 1
                last_key = key
                again = may_repeat(*key.split("|", 1)) or self._circles.went_on
                allowed = LOOK_REPEATS_ALLOWED if again else REPEATS_ALLOWED
                name = str((call.get("function") or {}).get("name") or "")
                if self._stop.is_set():  # the owner pressed Stop: run nothing more
                    self.history.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(call.get("id") or name),
                            "content": "NOT RUN: the owner pressed Stop.",
                        }
                    )
                    continue
                refusal = self._search_refusal(call, name, searched)
                if in_a_row > allowed:
                    stuck = stuck or in_a_row > allowed + 1
                    self.history.append(self._repeat_answer(call))
                elif refusal:
                    self.history.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(call.get("id") or name),
                            "content": refusal,
                        }
                    )
                else:
                    self.progress["last_tool"] = name
                    self.history.append(self._run_call(call, reply))
                    stuck = stuck or self._circles.steps >= CIRCLE
            if self._seen:
                drop_old_images(self.history)
                self.history.append(screen_message(self._seen))
                self._seen = []
            elif (
                live
            ):  # a step that brought no picture of its own: look at the screen again
                self._live_look(force=False)
            if self._make_room():
                reply.compacted = True
                self._circles.begin()  # a page he read before may be gone now
            if stuck:
                cut_short = True
                break
        else:  # every step used, no loop: ask for a full report, not a 4-line one
            closing, cut_short = OUT_OF_STEPS, True
        if not reply.text:
            nudge = {"role": "user", "content": closing}
            self.work.step()
            try:
                final = self._complete([*self._messages(), nudge], [])
                reply.text = clean_reply(final.get("content") or "")
            except StoppedByOwner as stopped:
                final = {}
                reply.text = self._stopped(reply, stopped.said)
            if not reply.text and (
                final.get("tool_calls")
                or _TEXT_CALL.search(str(final.get("content") or ""))
            ):  # it still wanted to do something: that is not "Done."
                cut_short = True
                used = ", ".join(dict.fromkeys(reply.used))
                reply.text = "I could not finish that, sir. " + (
                    f"I had used: {used}. " if used else ""
                )
                reply.text += "Ask me again, or in other words."
        self.progress = {}
        if self._stop.is_set():
            self._first.begin()  # he wants no more of it
        reply.text = self._first.asked(reply.text)
        if not reply.text:
            reply.text = "Done." if reply.tools_used else "I have no answer for that."
        self.history.append({"role": "assistant", "content": reply.text})
        line = {
            "who": "jarvis",
            "text": reply.text,
            "tools": reply.used,
            "thinking": reply.thinking[-4000:],
            "steps": self.work.kept(),
        }
        if reply.pictures:
            line["pictures"] = list(reply.pictures)
        self._note_log(line)
        state, asks = needs_owner(reply.text)
        if self._stop.is_set():
            state, asks = "stopped", ""
        elif cut_short:  # out of steps or time, or going round in circles
            state = state or "unfinished"
        self.work.ends(state or "done", asks)
        return reply

    def stop(self) -> None:
        """The owner pressed Stop: he ends the thought or the answer he is in, and runs nothing more."""
        self._stop.set()

    @staticmethod
    def _stopped(reply: OrbReply, said: str = "") -> str:
        """The answer to Stop: what he had already written for the owner, or the tools he had used."""
        used = ", ".join(dict.fromkeys(reply.used))
        if said:
            return f"{said}\n\nStopped, sir."
        return "Stopped, sir." + (f" (I had used: {used}.)" if used else "")

    def _search_refusal(
        self, call: Mapping[str, Any], name: str, searched: list[tuple[str, set[str]]]
    ) -> str:
        refusal = search_refusal(call, name, searched, self.effort["searches"])
        self.progress["searches"] = len(searched)
        return refusal

    @staticmethod
    def _call_key(call: Mapping[str, Any]) -> str:
        function = call.get("function") or {}
        raw = function.get("arguments") or "{}"
        try:
            args = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except ValueError, TypeError:
            args = raw
        return f"{function.get('name')}|{json.dumps(args, sort_keys=True, default=str)}"

    @staticmethod
    def _repeat_answer(call: Mapping[str, Any]) -> dict[str, Any]:
        name = str((call.get("function") or {}).get("name") or "")
        return {
            "role": "tool",
            "tool_call_id": str(call.get("id") or name),
            "content": f"NOT RUN: you already called {name} with exactly these arguments, and its "
            "result is above. Do not repeat it: use that result, try something different, or "
            "answer the owner.",
        }

    def _note_log(self, line: dict[str, Any]) -> None:
        line["at"] = self._clock().strftime("%H:%M")
        self.log.append(line)
        del self.log[:-LOG_KEEP]
        for what, newest in UNDER_KEEP.items():
            for older in [m for m in self.log if what in m][:-newest]:
                del older[what]
        self.log_changes += 1

    def _fitting_tools(self, text: str, skip: Sequence[str] = ()) -> list[str]:
        """Ask JARVIS's tool_finder which tools fit this message, so a small model uses them
        instead of answering from memory. Empty when JARVIS has no tool_finder. Tools in skip
        are left out (the owner's link opens on his screen, not in the background). The hint
        is written from these picks once the offered tools are known (_hint_text)."""
        self.hint = ""
        self._picks = []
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
            if isinstance(f, dict)
            and f.get("tool")
            and str(f["tool"]).split("__")[-1] not in skip
        ][:3]
        self._picks = picks
        return [str(f["tool"]) for f in picks]

    def _his_steps(self, skip: Sequence[str]) -> HisSteps:
        """The owner's own steps for this message (the finder is sure he named his skill). A small model
        then starts with them, instead of reading the skill and loading its tools one by one. Nothing
        when there are none or they can't be read: then the pick says what to read."""
        self._skill = ""
        pick = self._picks[0] if self._picks else {}
        skill, reader = str(pick.get("skill") or ""), self.toolbox.has("skills_read")
        if not skill or not pick.get("sure") or not reader:
            return HisSteps()
        try:
            read = json.loads(tool_text(self.toolbox.call(reader, {"skill_id": skill})))
            steps = str(read.get("content") or "").strip()
        except Exception:  # a skill that can't be read never stops the message
            return HisSteps()
        if not steps:
            return HisSteps()
        self._skill = skill
        step = _FIRST_STEP.search(steps)
        first = next(iter(self._tools_in(step[1], skip)), "") if step else ""
        head = f"## The owner's own steps for this (his skill {skill})"
        if any(steps in message_words(m) for m in self.history):
            parts = [f"{head}: they are above."]
        else:
            more = [str(read[k]) for k in ("next", "scripts") if read.get(k)]
            files = [str(f) for f in read.get("files") or []]
            more += [f'{f}: skills_read(skill_id="{skill}", file="{f}")' for f in files]
            parts = [head, steps, *more]
        begin = f" Begin with {first.split('__')[-1]}." if first else ""
        parts += [
            str(read.get("note") or ""),
            f"Do these steps now, one after the other.{begin} Answer him when they are done. "
            "(If he only asks about the skill, just tell him.)",
        ]
        tools = tuple(self._tools_in(steps, skip))
        return HisSteps("\n".join(p for p in parts if p), tools, first)

    def _tools_in(self, steps: str, skip: Sequence[str]) -> list[str]:
        """The tools his steps name, in their order: offered with the message."""
        by_short = {
            name.split("__")[-1]: name
            for name in (str(t.get("name", "")) for t in self._visible_tools())
        }
        named = dict.fromkeys(_TOOL_NAME.findall(steps))
        found = [by_short[n] for n in named if n in by_short and n not in skip]
        return found[:STEP_TOOLS]

    def _recall(self, text: str) -> str:
        """His notes that match this message, found by JARVIS before the model answers, so a
        small model uses them without having to remember to search. Nothing for small talk,
        with the switch off, for an older JARVIS, and when a search fails or is slow."""
        if not self.auto_recall or small_talk(text):
            return ""
        wanted = recall_words(text)
        query = text.strip()[:300]  # JARVIS takes up to 300 characters
        asks = [
            (name, arguments)
            for tool, arguments in (
                ("memory_recall", {"query": query, "limit": RECALL_NOTES}),
                ("knowledge_search", {"query": query}),
            )
            if (name := self.toolbox.has(tool))
        ]
        if not wanted or not asks:
            return ""
        notes: dict[str, str] = {}
        for answer in self._timed_calls(asks):
            for key, title, body in recall_hits(answer):
                shared = wanted & recall_words(f"{title} {body}")
                if (
                    key in notes
                    or key.startswith(_NOT_HIS_NOTES)
                    or title.endswith(" Index")
                    or len(shared) < min(2, len(wanted))
                ):
                    continue  # given already, JARVIS's own page, or about something else
                notes[key] = (
                    f"«{one_line(title, 80)}»: {one_line(body, _RECALL_SNIPPET)}"
                )
                if len(notes) == RECALL_NOTES:
                    break
            if len(notes) == RECALL_NOTES:
                break
        if not notes:
            return ""
        return one_line(RECALL_START + " | ".join(notes.values()), RECALL_CHARS)

    def _timed_calls(self, asks: Sequence[tuple[str, dict[str, Any]]]) -> list[str]:
        """The searches side by side. One not done within RECALL_SECONDS gives nothing; it
        finishes later, unread, so the owner's message never waits for it."""
        answers: list[str] = ["" for _ in asks]

        def run(index: int, name: str, arguments: dict[str, Any]) -> None:
            try:
                answers[index] = self.toolbox.call(name, arguments)
            except Exception:  # a broken search never stops the message
                answers[index] = ""

        workers = [
            threading.Thread(
                target=run, args=(i, name, arguments), name="orb-recall", daemon=True
            )
            for i, (name, arguments) in enumerate(asks)
        ]
        for worker in workers:
            worker.start()
        deadline = time.monotonic() + RECALL_SECONDS
        for worker in workers:
            worker.join(max(0.0, deadline - time.monotonic()))
        return [
            a for a, w in zip(answers, workers, strict=True) if a and not w.is_alive()
        ]

    def _wanted_tools(
        self, text: str, fits: Sequence[str], skip: Sequence[str]
    ) -> list[str]:
        """The tools this message adds to the kit. The first message picks as before. Later ones
        add only what the owner's words need (the window tools for his link, his own browser
        when he asks for it): any other tool the model loads with load_tools, as the note says."""
        visible = self._visible_tools()
        studies = STUDY_TOOLS if about_study_change(text, self._last_reply()) else ()
        if self._kit:
            needed = [
                *(LINK_TOOLS if self._uses_window(text) else ()),
                *((OWNER_BROWSER_TOOL,) if wants_own_browser(text) else ()),
                *studies,
            ]
            by_short = {str(t.get("name", "")).split("__")[-1]: t for t in visible}
            return [str(by_short[n].get("name", "")) for n in needed if n in by_short]
        tools = [
            t for t in visible if str(t.get("name", "")).split("__")[-1] not in skip
        ]
        return [
            str(t.get("name", ""))
            for t in select_tools(
                tools,
                text,
                always=(*ALWAYS_TOOL_PATTERNS, *fits, *studies),
                limit=self.tool_limit,
            )
        ]

    def _uses_window(self, text: str) -> bool:
        """His own window's tools are needed: for the owner's link, for a website he names ("go on ig":
        JARVIS's finder is sure of it), or for one the owner now lets him use (in the owner's own
        browser he works with the mouse, so nothing is added there)."""
        named = any(
            pick.get("sure") and str(pick["tool"]).split("__")[-1] in LINK_TOOLS
            for pick in self._picks
        )
        his = any(name.endswith(OWNER_BROWSER_TOOL) for name in self._kit)
        return has_link(text) or named or (bool(self.sites.said.chat) and not his)

    def _hint_text(self, with_notes: bool = False) -> str:
        """The tool finder's picks for this message. A pick that is not offered says to load it
        first: adding it to the offered tools would make the model reread the whole chat. When
        his notes were found, the picks are only offered (the real check: told to use tools
        "instead of answering from memory", the model ignored the note it was given)."""
        if not self._picks:
            return ""
        offered = {name.split("__")[-1] for name in self._kit}

        def line(pick: Mapping[str, Any]) -> str:
            tool = str(pick["tool"])
            note = "" if tool.split("__")[-1] in offered else NOT_OFFERED
            return f"{tool}: {pick.get('example', '')}{note}"

        lead = (
            "Tools that may fit this message: "
            if with_notes
            else "Tools that fit this message (use them instead of answering from memory): "
        )
        return lead + "; ".join(line(pick) for pick in self._picks)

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
            self.log_changes += 1
            self.work = LiveWork()
            self.sites.clear()  # a website is for one chat
            # The new talk gets the memory note in its first message.
            self._memory_sent = ""
            if len(self._kit) > KIT_CAP:
                self._kit = []
            return saved

    def resume(self, topic: str = "") -> str:
        with self._lock:
            self.resumed = True
            return self._resume(topic)

    # ---------- internals ----------
    def _system_prompt(self) -> str:
        """Only what never changes in a session (the skills and the tool index): the model server
        then reuses the start of every request. Per-message context rides in _turn_note."""
        return "\n\n".join(p for p in (self.skills.strip(), self.tool_index) if p)

    def _turn_note(self, recall: str, steps: str = "") -> str:
        """What JARVIS should know with this message: the time, the tools that fit, the memory
        from earlier talks (when new), the owner's link, matching notes, his own steps. It goes in
        front of the owner's words and is stored exactly as sent, so the next request starts the same."""
        parts = [self._clock().strftime("%A %d %B %Y, %H:%M") + "."]
        if self.hint:
            parts.append(self.hint)
        if self.memory_note and self.memory_note != self._memory_sent:
            parts.append(
                "## Memory from earlier conversations (from the Obsidian vault)\n"
                + self.memory_note
            )
            self._memory_sent = self.memory_note
        if self._owner_links:
            parts.append(
                "The owner sent a link: open it with browser_open, on his screen."
            )
        if websites := self.sites.note():
            parts.append(websites)
        if recall:  # last: next to the owner's words
            parts.append(f"{recall}\n{RECALL_USE}")
        if steps:
            parts.append(steps)
        return NOTE_START + "\n".join(parts) + ")"

    def _kit_offered(self, wanted: Sequence[str]) -> list[dict[str, Any]]:
        """The tools offered: the kit so far, in its order, then the ones this message adds
        (_wanted_tools) at the end, so the opening of every request stays the same."""
        extra = [ADVISOR_TOOL_NAME] if self.advise_fn is not None else []
        for name in (*wanted, *extra, LOAD_TOOLS_NAME):
            if name and name not in self._kit:
                self._kit.append(name)
        by_name = {str(t.get("name", "")): t for t in self._visible_tools()}
        offered: list[dict[str, Any]] = []
        for name in self._kit:
            if name == LOAD_TOOLS_NAME:
                offered.append(LOAD_TOOLS_TOOL)
            elif name == ADVISOR_TOOL_NAME:
                if self.advise_fn is not None:
                    offered.append(ASK_ADVISOR_TOOL)
            elif name in by_name:
                offered.append(openai_tool(by_name[name]))
        return offered

    def _messages(self) -> list[dict[str, Any]]:
        return [{"role": "system", "content": self._system_prompt()}, *self.history]

    def _complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        chat: bool = True,
    ) -> dict[str, Any]:
        """One model call. chat=False is for side jobs (summaries): their messages are not the
        conversation, so a full memory is the caller's to handle, not a reason to save the talk."""
        body: dict[str, Any] = {
            "model": self.current_model(),
            "messages": messages,
            "temperature": 0.4,
            "max_tokens": min(self.effort["step"], self.reply_tokens)
            if tools
            else self.effort["final"],
            "stream": False,
        }
        final_room = max(self.effort["final"], body["max_tokens"])
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        # "Answer now" nudges and side jobs need an answer, not more thinking: Qwen 3.5 ignores
        # their /no_think, so Magnitude is told in the request itself.
        nudged = bool(messages) and messages[-1].get("content") in (
            STOP_LOOPING,
            TIME_UP,
            DECIDE_NOW,
            OUT_OF_STEPS,
        )
        self.apply_thinking(body, self.wants_thinking(chat) and not nudged)
        try:
            message, finish = self._post(body, live=chat)
        except ContextFull:
            if not chat:
                raise
            # Memory full after all: save the older part to Obsidian now and try once more.
            self._make_room(force=True)
            body["messages"] = self._messages() + [
                m
                for m in messages[-1:]
                if m.get("content") in (STOP_LOOPING, TIME_UP, DECIDE_NOW, OUT_OF_STEPS)
            ]
            message, finish = self._post(body, live=chat)
        if finish == "length" and not message.get("tool_calls"):
            # Every retry below asks for the answer itself: no thinking (when it can be told).
            self.apply_thinking(body, False)
            if clean_reply(message.get("content") or ""):
                if body["max_tokens"] < final_room:
                    # The answer itself was cut off: give it the answer's room.
                    body["max_tokens"] = final_room
                    message, _ = self._post(body, live=chat)
            elif looping(thinking_of(message)):
                # Stuck in its own head: no more room for thinking, ask for the answer now.
                body["messages"] = [
                    *body["messages"],
                    {"role": "user", "content": STOP_LOOPING},
                ]
                body["max_tokens"] = 1200
                body.pop("tools", None)
                body.pop("tool_choice", None)
                message, _ = self._post(body, live=chat)
            else:
                # Thought for this step's whole room: decide now (thinking stays short per step).
                body["messages"] = [
                    *body["messages"],
                    {"role": "user", "content": DECIDE_NOW},
                ]
                body["max_tokens"] = final_room
                message, _ = self._post(body, live=chat)
        return message

    def _post(
        self, body: dict[str, Any], *, live: bool = False
    ) -> tuple[dict[str, Any], str]:
        """One answer of the model. live: the owner reads the thought and the answer while they come."""
        try:
            got = self._ask_model(body, live)
        except httpx.HTTPError as exc:
            raise RuntimeError(
                f"Could not reach {self.server} at {self.base_url}: {exc}. "
                f"{how_to_start(self.server)}"
            ) from exc
        if (
            got.status == 400
            and has_images(body["messages"])
            and is_vision_refusal(got.error)
        ):
            # This model can't see pictures: carry on without them.
            self.vision = False
            drop_old_images(self.history)
            drop_old_images(body["messages"])
            return self._post(body, live=live)
        if got.status == 400 and _too_long(got.error):
            # Magnitude names the size it really holds (it can be less than it listed when
            # memory is short): budget with that from now on.
            size = context_from_error(got.error)
            model = str(body.get("model") or "")
            if size and size >= 2048 and model:
                self._context_of[model] = min(size, self.context_tokens)
            raise ContextFull(plain_lmstudio_error(400, got.error, self.server))
        if got.status >= 400:
            raise RuntimeError(plain_lmstudio_error(got.status, got.error, self.server))
        if live:  # all of it, also when it came in one piece
            self._show(got.message)
        return got.message, got.finish

    def _show(self, message: Mapping[str, Any]) -> None:
        self.work.hears(
            thinking_of(message), clean_reply(str(message.get("content") or ""))
        )

    def _ask_model(self, body: dict[str, Any], live: bool) -> ModelAnswer:
        url = f"{self.base_url}/chat/completions"
        if live and self.base_url not in self._no_streaming:
            got = self._listen(url, {**body, "stream": True})
            if got is not None:
                return got
        return in_one_piece(self._reach(lambda: self._http.post(url, json=body)))

    def _listen(self, url: str, body: dict[str, Any]) -> ModelAnswer | None:
        """The answer piece by piece. None: nothing came that way."""
        response = self._reach(
            lambda: self._http.send(
                self._http.build_request("POST", url, json=body), stream=True
            )
        )
        try:
            if "event-stream" not in response.headers.get("content-type", ""):
                response.read()
                got = in_one_piece(response)
                if not _CANT_STREAM.search(got.error):
                    return got
                self._no_streaming.add(self.base_url)
                return None
            stream, shown = AnswerStream(), 0.0
            for line in stream_lines(response.iter_bytes()):
                if self._stop.is_set():
                    so_far = stream.message
                    doing = "tool_calls" in so_far  # he was not talking to the owner
                    raise StoppedByOwner(
                        "" if doing else clean_reply(so_far["content"])
                    )
                grew = stream.take(line)
                if stream.error is not None:
                    return ModelAnswer(400, stream.error, {}, "")
                if grew and time.monotonic() - shown >= LIVE_EVERY:
                    self._show(stream.message)
                    shown = time.monotonic()
                if stream.done:
                    break
        finally:
            response.close()  # after Stop the model server ends the answer too
        if not stream.begun:
            return None
        return ModelAnswer(200, "", stream.message, stream.finish)

    def _run_call(self, call: Mapping[str, Any], reply: OrbReply) -> dict[str, Any]:
        function = call.get("function") or {}
        name = str(function.get("name") or "")
        raw = function.get("arguments") or "{}"
        try:
            try:
                arguments = json.loads(raw) if isinstance(raw, str) else dict(raw)
                if not isinstance(arguments, dict):
                    raise ValueError("arguments must be an object")
            except ValueError, TypeError:
                self.work.does(name, {})
                raise
            self.work.does(name, arguments)
            if name == "light_research" and self._wants_check:
                arguments = {
                    **arguments,
                    "check": True,
                }  # the owner asked for the test/score
            if hidden_tool(name):
                result = (
                    "NOT RUN: that is the Orb's own tool. What the owner allows comes only from "
                    "the owner."
                )
            elif name.split("__")[-1] == OWNER_BROWSER_TOOL and not wants_own_browser(
                self._owner_text
            ):
                result = (
                    "NOT RUN: the owner didn't ask for his own browser. Open it in your own "
                    "window with browser_open."
                )
            elif background_reader(name) and (link := self._owner_link(arguments)):
                result = (
                    "NOT RUN: the owner sent this link to open on his screen (his rule). Use "
                    f'browser_open("{link}"), then browser_scroll or browser_read.'
                )
            elif name == ADVISOR_TOOL_NAME:
                result = self._ask_advisor(arguments)
            elif name == LOAD_TOOLS_NAME:
                result = self._load_tools(arguments.get("names"))
            else:
                result = self._call_tool(name, arguments)
                self.sites.seen(name, result)
                self._first.seen(result)
                result = self._circles.answer(name, arguments, result)
        except (ValueError, TypeError) as exc:
            result = f"ERROR: the arguments for {name} were not valid JSON ({exc})."
        self.work.did(what_went_wrong(result), told(result).get("clicked"))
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

    def _owner_link(self, arguments: Mapping[str, Any]) -> str:
        """The owner's link this call would read in the background, or "" (another page)."""
        address = str(arguments.get("address_or_search") or arguments.get("url") or "")
        return next(
            (link for link in self._owner_links if same_page(address, [link])), ""
        )

    def _known_tools(self) -> set[str]:
        names = {str(t.get("name", "")) for t in self.toolbox.tools()}
        names.update(
            str((t.get("function") or {}).get("name", "")) for t in self._offered
        )
        return names - {""}

    def _call_tool(self, name: str, arguments: Mapping[str, Any]) -> str:
        rich = getattr(self.toolbox, "call_rich", None)
        if rich is None:
            return self.toolbox.call(name, arguments)
        result, images = rich(name, arguments)
        if images and name.endswith(SHOWN_TOOLS):
            # The owner sees what JARVIS found in their Database (their own screenshots), even if the model can't.
            shown = dict.fromkeys([*self._pictures, *images])  # the same one only once
            self._pictures[:] = list(shown)[-MAX_SHOWN_PICTURES:]
        if images and self.vision is False:
            return result + (
                "\n(This model cannot see pictures. Use desktop_ui_controls, "
                "desktop_click_named and desktop_read_text instead.)"
            )
        self._seen.extend((name, url) for url in images)
        return result

    def _index(self) -> str:
        """Every tool's name (cheap: about 5 tokens each). Full descriptions are sent only
        for the tools offered; load_tools fetches any of the others. The same every message."""
        names = sorted(str(t.get("name", "")) for t in self._visible_tools())
        if not names:
            return ""
        return (
            f"## All your tools ({len(names)} in total)\n"
            "Full details are attached for the tools offered. To use any other one, call "
            "load_tools with its name first, then call it.\n" + ", ".join(names)
        )

    def _load_tools(self, names: Any) -> str:
        if isinstance(names, str):
            names = [names]
        if not isinstance(names, list) or not names:
            return 'ERROR: give names as a list, e.g. ["desktop_screenshot"].'
        tools = {str(t.get("name", "")): t for t in self._visible_tools()}
        have = {o["function"]["name"] for o in self._offered}
        added, missing = [], []
        for raw in names[:LOAD_TOOLS_MAX]:
            name = str(raw).strip()
            if not name:
                continue  # "" would match every tool's name ending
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
            if full not in self._kit:
                self._kit.append(full)  # it stays offered, at the end, from now on
            added.append(f"{full}: {str(tool.get('description') or '')[:300]}")
        lines = ["Ready to use now:", *added] if added else []
        if missing:
            lines.append("No tool called: " + ", ".join(missing))
        return (
            "\n".join(lines)
            or 'ERROR: give names as a list, e.g. ["desktop_screenshot"].'
        )

    def _ask_advisor(self, arguments: Mapping[str, Any]) -> str:
        advise = self.advise_fn
        if advise is None:
            return "ERROR: the advisor is off. The owner can turn it on in the orb settings."
        try:
            return advise(str(arguments.get("question", "")))
        except RuntimeError as exc:
            return f"ERROR: {exc}"

    def context_size(self) -> int:
        """How much the model can hold: what LM Studio says for the loaded model, else the default."""
        return self._context_of.get(self.model or "", self.context_tokens)

    def _learn_context_size(self, model: str) -> None:
        """Every message: LM Studio may have loaded (or reloaded) the model since the last one.
        Until it says, context_size() uses the default, never the model's maximum."""
        with contextlib.suppress(httpx.HTTPError, ValueError, KeyError):
            self.list_models()

    def _budget(self) -> int:
        """Tokens the conversation may use before it is saved to Obsidian: 80% of what is left
        after the reply's room and the tool descriptions sent with every message."""
        size = self.context_size()
        room = size - self.reply_tokens - self._tools_tokens
        return max(size // 4, int(room * SAVE_AT))

    def _make_room(self, force: bool = False) -> bool:
        """Just before the model's memory is full: save the older talk to Obsidian and keep
        a short summary, so nothing is lost and the model never overflows."""
        if not force and estimate_tokens(self._messages()) <= self._budget():
            return False
        saved = self._compact_older_turns(force)
        if force or estimate_tokens(self._messages()) > self._budget():
            saved = self._squeeze_this_turn() or saved
        if saved:
            self._note_log(
                {
                    "who": "note",
                    "text": "Saved the older part of our talk to Obsidian memory.",
                }
            )
        return saved

    def _compact_if_needed(self) -> bool:  # kept for older callers
        return self._make_room()

    def _turn_start(self) -> int:
        for i, m in enumerate(self.history):
            if m is self._turn:
                return i
        return len(self.history)

    def _compact_older_turns(self, force: bool = False) -> bool:
        """Earlier turns: summarised by the model, saved with memory_offload, then dropped."""
        start = self._turn_start()
        cut = start if force else min(self._cut_point() or start, start)
        if cut <= 0:
            return False
        old, self.history = self.history[:cut], self.history[cut:]
        parts = self._summarise_parts(old)
        self._offload("\n\n".join(parts))  # Obsidian keeps every part whole
        # each part gets a fair share of the note (2 characters for each gap between parts)
        share = MEMORY_NOTE_CHARS // len(parts) - 2
        self._remember("\n\n".join(part[:share] for part in parts))
        self._carry_memory()
        return True

    def _carry_memory(self) -> None:
        """Older talk was just dropped (so the start of the chat changed anyway): the memory, with
        the summary of what was dropped, rides in the first message kept, so the very next request
        has it (it used to sit in every request's system message) and it is not sent twice."""
        first = next((m for m in self.history if m.get("role") == "user"), None)
        if first is None or not self.memory_note:
            return
        memory = (
            f"{NOTE_START}## Memory from earlier conversations (from the Obsidian vault)\n"
            f"{self.memory_note})\n\n"
        )
        content = first.get("content")
        if isinstance(content, list):
            part = next(
                (p for p in content if isinstance(p, dict) and p.get("type") == "text"),
                None,
            )
            if part is None:
                content.insert(0, {"type": "text", "text": memory.rstrip()})
            else:
                part["text"] = memory + str(part.get("text", ""))
        else:
            first["content"] = memory + str(content or "")
        self._memory_sent = self.memory_note

    def _squeeze_this_turn(self) -> bool:
        """A long job inside one turn: the older tool results are saved to Obsidian word for
        word and replaced by a pointer; the newest two stay whole."""
        start = self._turn_start()
        results = [
            m
            for m in self.history[start:]
            if m["role"] == "tool"
            and not str(m.get("content", "")).startswith("(Saved")
        ]
        old = results[:-2]
        if not old:
            return False
        # Saved whole (split into several notes if needed), so "memory_recall finds it" is true.
        text = "\n\n".join(f"- {m.get('content', '')}" for m in old)
        self._offload(f"## Tool results from a long task\n\n{text}")
        for m in old:
            m["content"] = (
                "(Saved to Obsidian memory to make room; memory_recall finds it.) "
                + str(m.get("content", ""))[:200]
            )
        drop_old_images(self.history)
        return True

    def _cut_point(self) -> int:
        """Index of a user turn near the middle, keeping tool exchanges whole."""
        users = [i for i, m in enumerate(self.history) if m["role"] == "user"]
        if len(users) < 2:
            return 0
        return users[len(users) // 2]

    def _summarise(self, messages: Sequence[Mapping[str, Any]]) -> str:
        return "\n\n".join(self._summarise_parts(messages))

    def _summarise_parts(self, messages: Sequence[Mapping[str, Any]]) -> list[str]:
        lines = []
        for m in messages:
            content = message_words(m)
            if m["role"] in {"user", "assistant"} and content:
                lines.append(f"{m['role'].upper()}: {content}")
            elif m["role"] == "tool":
                lines.append(f"TOOL RESULT: {str(m.get('content'))[:400]}")
        transcript = "\n".join(lines)
        # At most SUMMARY_CHUNKS pieces, and none of the talk dropped: a very long talk gets
        # bigger pieces (a piece too big for the model's memory is split in _summarise_text).
        size = max(SUMMARY_CHUNK, -(-len(transcript) // SUMMARY_CHUNKS))
        pieces = [
            transcript[i : i + size] for i in range(0, len(transcript), size)
        ] or [transcript]
        parts = []
        for n, piece in enumerate(pieces, 1):
            self.progress["saving"] = (
                f"saving older talk to Obsidian ({n} of {len(pieces)})"
            )
            self.work.busy_with("Saving older talk in your notes")
            parts.append(self._summarise_text(piece))
        self.progress.pop("saving", None)
        return parts

    def _summarise_text(self, transcript: str) -> str:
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
            text = clean_reply(
                self._complete(prompt, [], chat=False).get("content") or ""
            )
        except ContextFull:
            if len(transcript) < 2 * SUMMARY_SMALLEST:
                return transcript[-3000:]
            # Too big for the model's memory (e.g. it was loaded with a small context): halves.
            half = len(transcript) // 2
            return "\n\n".join(
                self._summarise_text(part)
                for part in (transcript[:half], transcript[half:])
            )
        except RuntimeError:
            text = ""
        return text or transcript[-3000:]

    def _offload(self, summary: str) -> str:
        """Save to Obsidian (memory_offload). A save bigger than one note is split into parts,
        each saved as its own note ("part 2 of 3"), because JARVIS refuses notes of 15000+
        characters and a refused save would lose talk that is already out of the window."""
        tool = self.toolbox.has("memory_offload")
        if not tool:
            return ""
        stamp = self._clock().strftime("%Y-%m-%d %H:%M")
        parts = split_for_offload(summary)
        answers = []
        for n, part in enumerate(parts, 1):
            title = f"Orb conversation {stamp}"
            if len(parts) > 1:
                title += f" part {n} of {len(parts)}"
            raw = self.toolbox.call(
                tool,
                {
                    "title": title,
                    "content": part,
                    "kind": "conversation",
                    "tags": ["orb", "conversation"],
                },
            )
            answers.append(tool_text(raw))
        return "\n".join(answers)

    def _remember(self, summary: str) -> None:
        note = (self.memory_note + "\n\n" + summary).strip()
        self.memory_note = note[-MEMORY_NOTE_CHARS:]

    def _resume(self, topic: str) -> str:
        tool = self.toolbox.has("memory_resume")
        if not tool:
            return ""
        result = tool_text(self.toolbox.call(tool, {"query": topic, "max_chars": 3000}))
        if result.startswith("ERROR"):
            result = ""
        # Older notes can say a study is running that was set aside since: what is true now comes
        # last (and survives the trim to MEMORY_NOTE_CHARS).
        now = self._studies_now()
        note = "\n\n".join(part for part in (result, now) if part)
        if note:
            self.memory_note = note[-MEMORY_NOTE_CHARS:]
        return note

    def _studies_now(self) -> str:
        """What JARVIS is studying or working on right now, and what the owner set aside."""
        tool = self.toolbox.has("workflow_status")
        if not tool:
            return ""
        try:
            status = json.loads(tool_text(self.toolbox.call(tool, {})))
        except ValueError, TypeError, RuntimeError, OSError:
            return ""
        if not isinstance(status, dict):
            return ""

        def listed(key: str) -> str:
            items = [r for r in status.get(key) or [] if isinstance(r, dict)][:8]
            return "; ".join(
                f"{r.get('title', '?')} ({r.get('stage', '?')})"
                if key == "running"
                else str(r.get("title", "?"))
                for r in items
            )

        running, aside = listed("running"), listed("set_aside")
        lines = ["## Studies and projects right now (newer than any note above)"]
        lines.append(f"In progress: {running or 'none'}")
        if aside:
            lines.append(f"Set aside by the owner, not in progress: {aside}")
        lines.append(
            "Any other study a note calls running or at some step was finished or deleted."
        )
        return "\n".join(lines)
