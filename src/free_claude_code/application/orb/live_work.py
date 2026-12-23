"""What JARVIS is doing for the owner right now, for the side panel: his steps in plain words, his thoughts while he
has them, and how it ended (he is done, or he needs the owner).

The owner (2026-12-23): "where I can read what his doing and thinking on the side of my screen so when I click off fcc
I can see if his done or needs more instructions".
"""

import re
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from typing import Any

STEPS = 40  # the newest steps of a long job
LIVE_THOUGHT = 4000  # of the thought he is in: its end
OLD_THOUGHT = 1200  # of a thought he had: its beginning
KEPT_STEPS, KEPT_THOUGHT = 20, 600  # what stays under an answer in the chat
SENTENCE = 300  # what he asks the owner
WHY = 240  # why something did not work
VALUE = 60  # a search or a text inside the words of a step

# ---------- what he does, in plain words ----------
# [ ... {argument} ...] is left out when that argument is empty; after a | stands what comes in its place.
STEP_WORDS = {
    # the web
    "web_search": "Searching the web[ for {query}]",
    "search_the_web": "Searching the web[ for {question}]",
    "search_the_web_save": "Saving what he found",
    "light_research": "Researching[ {question}]",
    "research_search": "Researching[ {topic}]",
    "research_learn": "Learning[ about {topic}]",
    "website_read": "Reading[ {url}| a website]",
    "web_open": "Reading[ {address_or_search}| a page] in the background",
    "web_click": "Following[ the link {clicked}| a link]",
    "web_read": "Reading the page",
    "web_back": "Going back a page",
    "web_save": "Saving the page in your notes",
    "browser_open": "Opening[ {address_or_search}| a page]",
    "browser_look": "Looking at the page",
    "browser_read": "Reading the page",
    "browser_scroll": "Scrolling the page",
    "browser_click": "Clicking[ {clicked}] on the page",
    "browser_type": "Typing[ {text}] on the page",
    "browser_key": "Pressing[ {key}| a key]",
    "browser_back": "Going back a page",
    "browser_open_yours": "Opening[ {address} in] your browser",
    # your screen
    "desktop_screenshot": "Looking at your screen",
    "desktop_screenshot_guided": "Looking at your screen",
    "desktop_screen_info": "Looking at your screen",
    "desktop_screenshot_zoom": "Looking closer at your screen",
    "desktop_list_windows": "Looking which windows are open",
    "desktop_activate_window": "Bringing a window to the front",
    "desktop_focus_app": "Switching to[ {name}| an app]",
    "desktop_launch_app": "Opening[ {app_name}| an app]",
    "desktop_find_installed_apps": "Looking for an app[ called {query}]",
    "desktop_open_obsidian": "Opening Obsidian",
    "desktop_ui_controls": "Looking for the right button",
    "desktop_click_named": "Clicking[ {name}| a button]",
    "desktop_click": "Clicking on your screen",
    "desktop_click_image": "Clicking on your screen",
    "desktop_click_box_image": "Clicking on your screen",
    "desktop_move": "Moving the mouse",
    "desktop_move_image": "Moving the mouse",
    "desktop_hover_image": "Moving the mouse",
    "desktop_pointer_info": "Looking where the mouse is",
    "desktop_drag": "Dragging with the mouse",
    "desktop_drag_image": "Dragging with the mouse",
    "desktop_drag_path_image": "Dragging with the mouse",
    "desktop_scroll": "Scrolling",
    "desktop_scroll_image": "Scrolling",
    "desktop_type": "Typing[ {text}]",
    "desktop_type_into": "Typing[ {text}][ into {name}]",
    "desktop_hotkey": "Pressing[ {name}| keys]",
    "desktop_press": "Pressing[ {key}| a key]",
    "desktop_menu": "Opening the menu[ {path}]",
    "desktop_wait_for": "Waiting[ for {name}]",
    "desktop_read_page": "Reading the page in front",
    "desktop_read_text": "Reading[ {name}| the words on your screen]",
    "app_notes": "Reading his notes[ about {app}]",
    "app_note_add": "Noting what he learned[ about {app}]",
    "lesson_list": "Looking through your lessons",
    "lesson_read": "Reading your lesson",
    # your notes, files and what he knows
    "memory_recall": "Looking in your notes[ for {query}]",
    "memory_resume": "Looking in your notes[ for {query}]",
    "chat_memory_search": "Looking in your notes[ for {query}]",
    "obsidian_memory_search": "Looking in your notes[ for {query}]",
    "note_search": "Looking in your notes[ for {query}]",
    "memory_offload": "Writing[ {title}] in your notes",
    "chat_memory_save": "Writing[ {title}] in your notes",
    "obsidian_note": "Writing[ {title}] in your notes",
    "obsidian_daily_memory": "Writing in your notes",
    "note_add": "Writing[ {title}] in your notes",
    "obsidian_canvas": "Drawing[ {title}| a map] in your notes",
    "obsidian_tidy": "Tidying your notes",
    "memory_reindex": "Going through your notes again",
    "obsidian_vault_init": "Setting up your notes",
    "obsidian_second_brain_build": "Setting up your notes",
    "chat_memory_status": "Checking his memory",
    "knowledge_search": "Looking through what he learned[ about {query}]",
    "knowledge_import": "Reading the new files in the Knowledge Inbox",
    "knowledge_inbox_folder": "Looking in the Knowledge Inbox",
    "database_search": "Looking in your Database[ for {query}]",
    "database_read": "Reading[ {file}| a file] from your Database",
    "database_label": "Putting labels on[ {file}| a file]",
    "database_status": "Checking your Database",
    "database_open_folder": "Opening your Database folder",
    "offline_search": "Looking in the offline library[ for {query}]",
    "offline_read": "Reading[ {page}] in the offline library",
    "offline_packs": "Checking the offline library",
    "library_open": "Opening the Library",
    "workspace_list": "Looking through his files",
    "workspace_find": "Looking through his files[ for {term}]",
    "workspace_mkdir": "Making a folder[ {folder}]",
    "workspace_read": "Reading[ {file}| a file]",
    "workspace_write": "Writing[ {file}| a file]",
    "workspace_copy": "Copying[ {source}| a file]",
    "workspace_move": "Moving[ {source}| a file]",
    "goals_read": "Reading your goals",
    "goals_update": "Updating your goals",
    "task_add": "Putting[ {title}| a task] on the list",
    "task_list": "Looking at the task list",
    "task_set_state": "Updating the task list",
    # videos and sound
    "youtube_transcript": "Getting the words of the video",
    "youtube_transcript_section": "Reading the words of the video",
    "video_to_notes": "Turning the video into notes",
    "study_video": "Studying the video",
    "videos_connect": "Comparing the videos",
    "youtube_video_frame": "Looking at the video",
    "youtube_audio_download": "Getting the sound of the video",
    "youtube_audio_download_request": "Getting the sound of the video",
    "youtube_transcribe_local": "Writing down what is said in the video",
    "fcc_transcribe": "Writing down what is said[ in {file}]",
    "transcript_list": "Looking through the transcripts",
    "transcript_read": "Reading the transcript[ {file}]",
    "transcript_rename_speaker": "Naming who speaks in the transcript",
    # his own tools and jobs
    "load_tools": "Picking the right tools",
    "tool_finder": "Picking the right tools",
    "skills_list": "Looking through his skills",
    "skills_read": "Reading his skill[ {skill_id}]",
    "jarvis_status": "Checking that everything works",
    "job_status": "Checking how the job is going",
    "job_list": "Checking the jobs",
    "job_cancel": "Stopping a job",
    "study_start": "Starting to study[ {topic}]",
    "study_add": "Putting[ {topic}| a topic] on the study list",
    "quiz_start": "Starting the quiz",
    "python_syntax_check": "Checking[ {file}| the code]",
    "coding_lab_python": "Running[ {file}| the code]",
    "coding_lab_run": "Running[ {file}| the code]",
    "ask_advisor": "Asking another AI for advice",
    "ask_ai": "Asking another AI for advice",
    "fcc_ask_advisor": "Asking another AI for advice",
    "api_list": "Looking at the APIs",
    "api_find": "Looking for an API[ for {query}]",
    "api_call": "Asking[ {api}| an API]",
    "fcc_say": "Saying it out loud",
    "fcc_status": "Checking the Orb",
    "fcc_help": "Reading the help",
    "fcc_open_orb": "Opening the Orb",
    "fcc_addon_check": "Checking[ {url}| a link]",
    "download_request": "Preparing a download",
    "official_download": "Preparing a download",
}
_GROUPS = {
    "godot_": "Working on the Godot project[ {project}]",
    "site_": "Working on the website[ {site}]",
    "project_": "Working on the project[ {project}]",
    "workflow_": "Working through the job[ {title}]",
    "together_": "Researching together with you",
    "study_": "Looking at the study list",
    "model_test_": "Testing the model",
}
_ADDRESSES = frozenset({"address", "address_or_search", "url"})
_OPTIONAL = re.compile(r"\[([^\]|]*)(?:\|([^\]]*))?\]")
_ARGUMENT = re.compile(r"\{(\w+)\}")


def _one_line(text: Any) -> str:
    return " ".join(str(text or "").split())


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _end(text: str, size: int) -> str:
    return text if len(text) <= size else "\u2026" + text[-size:]


def _shown(name: str, value: Any) -> str:
    text = _one_line(value) if isinstance(value, str) else ""
    if text and name in _ADDRESSES and " " not in text and "." in text:
        return _cut(re.sub(r"^https?://(www\.)?", "", text).rstrip("/"), VALUE)
    return f"“{_cut(text, VALUE)}”" if text else ""


def plain_step(tool: str, arguments: Mapping[str, Any]) -> str:
    """What this tool call does, as the owner would say it."""
    name = tool.split("__")[-1]
    words = STEP_WORDS.get(name) or next(
        (w for start, w in _GROUPS.items() if name.startswith(start)), ""
    )
    if not words:
        return f"Using {name.replace('_', ' ').strip() or 'a tool'}"

    def fill(part: re.Match[str]) -> str:
        found = _ARGUMENT.search(part[1])
        value = _shown(found[1], arguments.get(found[1])) if found else ""
        return part[1].replace(f"{{{found[1]}}}", value) if found and value else part[2]

    return _OPTIONAL.sub(lambda part: fill(part) or "", words)


# ---------- done, or does he need the owner? ----------
_CLOSERS = "\"”\u2019')]*_` "
_SENTENCES = re.compile(
    r"(?<=[.!?…])(?=\s)|(?<=[.!?…][\"”\u2019')*_`\]])(?=\s)|(?<=[.!?…]\*\*)(?=\s)"
)
_LIST_ITEM = re.compile(r"\s*(?:[-*•+]|\d+[.)])\s+")
_TO_HIM = re.compile(r"\b(?:you|your|yours|i|me|my|we|us|our|sir)\b", re.IGNORECASE)
_HIS = re.compile(r"\byou(?:rs?)?\b", re.IGNORECASE)
_LIST_OF_QUESTIONS = re.compile(
    r"\bquestions?\b|\b(?:tell me|let me know|need to know|answer)\b", re.IGNORECASE
)
# "Anything else, sir?" ends a job; it asks for nothing.
_POLITE = re.compile(
    r"\b(?:any|some)thing (?:else|more)\b"
    r"|\b(?:any|more|further) (?:help|questions|assistance)\b"
    r"|\bhow (?:can|may|could) i (?:help|assist|be of)\b"
    r"|\bwhat (?:else )?(?:can|may|shall|should|would|do) (?:i|you)(?: (?:like|want|need))?"
    r"(?: me)?(?: to)? (?:do|help)\b(?: for you| with| next| now| today| then|,? sir)*\W*$",
    re.IGNORECASE,
)
_BY_HAND = (
    r"(?:log|sign|approve|confirm|choose|pick|select|decide|tick|solve|enter|type|say|tell|"
    r"allow|press|click|install|download|open|close|start|restart|give|send|provide|turn|plug|"
    r"finish|buy|pay|order|do (?:it|this|that))"
)
_NEEDS = re.compile(
    # "tell me which one", "let me know when", but not "let me know if you want more" or "what you think"
    r"\b(?:tell me|let me know) (?:when|once|which|where|who|whom|how|whether|what|your|the|a|yes|if i\b|[\"“'\u2018])"
    r"(?! (?:you think|(?:it|that|this) (?:goes|went|works)))"
    r"|(?:^|, |: |\bthen |\bjust )say [\"“'\u2018]"
    r"|^(?:choose|pick|select) (?:one|which|a|the|from|between)\b"
    rf"|\bplease {_BY_HAND}\b"
    r"|\bi(?: still| first| also)? need (?:you|your|the owner|more (?:information|details|instructions))\b"
    rf"|\byou (?:need|have|must|should|will have)(?: to)?(?: first)? {_BY_HAND}\b"
    r"|\bthe owner (?:needs|has|must|should) "
    r"|\bask(?:ing)? the owner\b"
    r"|\bonly (?:you|the owner) can\b"
    r"|\bwait(?:ing)? for (?:you\b|your|the owner)"
    rf"|\b{_BY_HAND}\b.{{0,40}}\byourself\b",
    re.IGNORECASE,
)


def _is_question(part: str) -> bool:
    """Asked here, not only mentioned: a link to "How do I make a tilemap?" asks the owner nothing."""
    if not part.rstrip(_CLOSERS).endswith("?"):
        return False
    ending = part.rstrip("*_` )]")
    for opens, closes in (("“", "”"), ('"', '"'), ("\u2018", "\u2019"), ("'", "'")):
        if ending.endswith(f"?{closes}"):
            start = ending.rfind(opens, 0, -1)
            return not re.search(r"\w", ending[: max(start, 0)])
    return True


def needs_owner(reply: str) -> tuple[str, str]:
    """How the answer leaves the owner: ("asks", his question), ("needs", what he needs) or ("", "") when he is done."""
    asked: list[str] = []
    needed = ""
    listed: list[str] = []  # questions in a list: his own, or titles of what he found
    items = others = 0
    plain: list[str] = []
    for line in reply.splitlines():
        if not line.strip() or line.lstrip().startswith((">", "#")):
            continue
        item = _LIST_ITEM.match(line)
        text = line[item.end() :] if item else line
        parts = [p.strip() for p in _SENTENCES.split(text) if p.strip()]
        if item:
            items += 1
            listed += [p for p in parts if _is_question(p) and _HIS.search(p)]
            continue
        others += 1
        plain += parts
    for at, part in enumerate(plain):
        if _is_question(part):
            last = all(_is_question(p) for p in plain[at:])  # nothing said after it
            if (_TO_HIM.search(part) or last) and not _POLITE.search(part):
                asked.append(part)
        elif not needed and _NEEDS.search(part) and not _POLITE.search(part):
            needed = part
    if len(listed) == items and (
        not others or _LIST_OF_QUESTIONS.search(" ".join(plain))
    ):
        asked += listed
    if asked:
        return "asks", _said(" ".join(asked))
    return ("needs", _said(needed)) if needed else ("", "")


def _said(text: str) -> str:
    return _cut(re.sub(r"\*\*|__|`", "", text).strip("*_ "), SENTENCE)


# ---------- the steps of the answer being made ----------
class LiveWork:
    """Written by the thread that answers, read by the page every second."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._state = "ready"
        self._clean("")
        self._started: float | None = None

    def _clean(self, text: str) -> None:
        self._text = _cut(_one_line(text), 200)
        self._now = self._asks = ""
        self._doing: tuple[str, Mapping[str, Any]] = ("", {})
        self._ended: float | None = None
        self._count = 0
        self._steps: deque[dict[str, Any]] = deque(maxlen=STEPS)

    def begins(self, text: str) -> None:
        with self._lock:
            self._clean(text)
            self._state, self._now = "working", "Reading your message"
            self._started = self._clock()

    def busy_with(self, what: str) -> None:
        """Something of his own beside the steps, e.g. looking in the notes."""
        with self._lock:
            self._now = what

    def step(self) -> None:
        """The model is asked again: nothing said yet."""
        with self._lock:
            self._count += 1
            self._now = (
                "Reading your message"
                if self._count == 1
                else "Reading what came of it"
            )
            self._steps.append(
                {"at": self._clock(), "thought": "", "said": "", "did": []}
            )

    def hears(self, thought: str, said: str) -> None:
        """The thought and the answer of this step, as far as they are."""
        with self._lock:
            if not self._steps:
                return
            self._steps[-1].update(thought=thought, said=said)
            if thought or said:
                self._now = "Writing his answer" if said else "Thinking"

    def does(self, tool: str, arguments: Mapping[str, Any]) -> None:
        with self._lock:
            self._now = plain_step(tool, arguments)
            self._doing = (tool, arguments)
            if self._steps:
                self._steps[-1]["did"].append(
                    {"what": self._now, "ok": None, "why": ""}
                )

    def did(self, wrong: str, clicked: Any = None) -> None:
        """The tool is ready. wrong: why it did not work, "" when it did. clicked: what stood there (he clicks by
        number)."""
        with self._lock:
            if self._steps and self._steps[-1]["did"]:
                tool, arguments = self._doing
                self._steps[-1]["did"][-1].update(
                    what=plain_step(tool, {**arguments, "clicked": clicked}),
                    ok=not wrong,
                    why=_cut(_one_line(wrong), WHY),
                )

    def ends(self, state: str, asks: str = "") -> None:
        """state: done, asks, needs, unfinished, stopped or problem. asks: what he needs from the owner."""
        with self._lock:
            self._state, self._asks, self._now = state, asks, ""
            self._ended = self._clock()

    def _steps_until(self, thought: int, live: bool) -> list[dict[str, Any]]:
        def shown(step: dict[str, Any], at: int) -> dict[str, Any]:
            if live and at == len(self._steps):  # the one he is in: its end
                words = {k: _end(step[k], thought) for k in ("thought", "said")}
            else:
                size = min(thought, OLD_THOUGHT)
                words = {k: _cut(step[k], size) for k in ("thought", "said")}
            return {**step, **words, "did": [dict(d) for d in step["did"]]}

        return [shown(step, at) for at, step in enumerate(self._steps, 1)]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self._state,
                "text": self._text,
                "started": self._started,
                "ended": self._ended,
                "now": self._now,
                "asks": self._asks,
                "count": self._count,
                "steps": self._steps_until(LIVE_THOUGHT, self._state == "working"),
            }

    def kept(self) -> list[dict[str, Any]]:
        """For the chat, under his answer: the steps in which he thought or did something. What he said in a step
        without doing anything is the answer itself."""
        with self._lock:
            steps = self._steps_until(KEPT_THOUGHT, False)
        return [
            s if s["did"] else {**s, "said": ""}
            for s in steps
            if s["thought"] or s["did"]
        ][-KEPT_STEPS:]
