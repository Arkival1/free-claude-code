"""Process-wide orb state: the brain, the tools and the speech inbox."""

import contextlib
import itertools
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .activity import ActivityBoard
from .advisor import Advisor, Sender, ToolCatalog
from .brain import OrbBrain, OrbReply, lms_command
from .ears import LocalEars
from .live_work import LiveWork
from .servers import (
    LM_STUDIO,
    MAGNITUDE,
    MAGNITUDE_URL,
    BrainChoice,
    free_other_app,
    load_choice,
    save_choice,
    server_name,
)
from .toolbox import McpToolbox
from .voice import JarvisVoice
from .website_words import clean_sites

LOCAL_MODEL_PREFIXES = ("lmstudio/", "llamacpp/", "ollama/")


def is_local_model(model: str) -> bool:
    """Models FCC serves from this PC (LM Studio, llama.cpp, Ollama)."""
    return model.strip().lower().startswith(LOCAL_MODEL_PREFIXES)


SKILLS_DIR = Path(__file__).resolve().parent / "skills"
SAY_LIMIT = 4000


def bundled_skills() -> str:
    """All skill files shipped inside the package, joined for the system prompt."""
    texts = [p.read_text(encoding="utf-8") for p in sorted(SKILLS_DIR.glob("*.md"))]
    return "\n\n".join(t.strip() for t in texts if t.strip())


class SpeechInbox:
    """Text other programs (JARVIS in LM Studio) want the orb to say aloud."""

    def __init__(self, keep: int = 50) -> None:
        self._items: deque[dict[str, Any]] = deque(maxlen=keep)
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    def say(self, text: str, source: str = "jarvis") -> int:
        item = {
            "id": next(self._ids),
            "text": text.strip()[:SAY_LIMIT],
            "source": source[:40],
            "at": time.time(),
        }
        with self._lock:
            self._items.append(item)
        return item["id"]

    def after(self, last_id: int) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(i) for i in self._items if i["id"] > last_id]

    @property
    def last_id(self) -> int:
        with self._lock:
            return self._items[-1]["id"] if self._items else 0


class OrbStudio:
    """Lazily builds the brain the first time the orb is used."""

    def __init__(
        self,
        base_url_provider: Callable[[], str],
        *,
        toolbox_factory: Callable[[], Any] = McpToolbox.from_lmstudio,
        brain_factory: Callable[..., OrbBrain] = OrbBrain,
        advisor_sender: Callable[[], Sender] | None = None,
        voice: JarvisVoice | None = None,
        ears: LocalEars | None = None,
        helpers: Any = None,
    ) -> None:
        self._base_url_provider = base_url_provider
        self._toolbox_factory = toolbox_factory
        self._brain_factory = brain_factory
        self._advisor_sender = advisor_sender
        self.advisor_model: str | None = None  # None = advisor off (the default)
        self._brain: OrbBrain | None = None
        self._toolbox: Any = None
        self._saved: BrainChoice | None = None  # the model choice last kept on disk
        # Switching Magnitude/LM Studio frees the other app's memory (tests swap this out).
        self.free_app: Callable[[str], object] = lambda server: free_other_app(
            server, lms=lms_command
        )
        self._freeing: threading.Thread | None = None
        self._remember_lock = (
            threading.Lock()
        )  # two answers ending together save in turn
        self._lock = threading.Lock()
        self.inbox = SpeechInbox()
        self.activity = ActivityBoard()
        self.voice = voice
        self.ears = ears
        self.helpers = helpers  # AiHelpers: other AIs JARVIS may ask (advice only)
        # Local only (default): nothing the orb does leaves this PC.
        self.local_only = True
        self.state = "idle"
        self.last_error = ""
        # Messages being answered now (the orb and the desktop orb can both send one).
        self._asking = 0
        self._ask_lock = threading.Lock()
        # Told about each tool the chat uses (the study helper keeps its set-aside list up to date).
        self.after_tool: Callable[[str], None] | None = None

    def brain(self) -> OrbBrain:
        with self._lock:
            if self._brain is None:
                self._toolbox = self._toolbox_factory()
                self._brain = self._brain_factory(
                    base_url=self._base_url_provider(),
                    toolbox=self._toolbox,
                    skills=bundled_skills(),
                )
                if isinstance(self._brain, OrbBrain):
                    self._brain.servers = self.server_urls()
                    self._restore_choice(self._brain)
                self._wire_advisor()
                self._brain.on_tool = self._tool_used
            return self._brain

    def _tool_used(self, name: str) -> None:
        self.activity.note(f"Used {name.split('__')[-1]}", "orb")
        if self.after_tool is not None:
            with contextlib.suppress(
                Exception
            ):  # the chat goes on whatever happens there
                self.after_tool(name)

    def chat_log(self) -> dict[str, Any]:
        """The conversation so far, for the orb's chat panel (empty before the first talk)."""
        brain = self._brain
        return {
            "log": list(brain.log) if brain else [],
            "model": brain.model if brain else None,
        }

    def live(self) -> dict[str, Any]:
        """For the side panel: what JARVIS does and thinks now, how his last answer ended, and a number
        that changes when there is something new in the chat."""
        work = getattr(self._brain, "work", None) or LiveWork()
        return {**work.snapshot(), "chat": getattr(self._brain, "log_changes", 0)}

    def ask(self, text: str, images: list[str] | None = None) -> OrbReply:
        with self._ask_lock:
            self._asking += 1
            self.state = "thinking"
        self.activity.note("Thinking about: " + text[:80], "orb")
        try:
            reply = self.brain().ask(text, images=images or [])
            self.last_error = ""
            self.remember()  # JARVIS's own model jobs follow the model this answer used
            return reply
        except Exception as exc:
            self.last_error = str(exc)
            raise
        finally:
            with self._ask_lock:
                self._asking -= 1
                if not self._asking:  # idle only when the last message is answered
                    self.state = "idle"

    def set_advisor(self, model: str | None) -> None:
        """Turn the read-only advisor on (with a model name) or off (None)."""
        model = (model or "").strip() or None
        if model and self.local_only and not is_local_model(model):
            raise ValueError(
                "Local only is on: the advisor must be a model on this PC, "
                "such as lmstudio/<model name>. Turn Local only off to use an API model."
            )
        self.advisor_model = model
        with self._lock:
            self._wire_advisor()

    def set_local_only(self, on: bool) -> None:
        self.local_only = bool(on)
        if (
            self.local_only
            and self.advisor_model
            and not is_local_model(self.advisor_model)
        ):
            self.set_advisor(None)
        with self._lock:
            self._wire_advisor()

    def prepare(self) -> None:
        """Download the offline voice, ears and speaker model now (fcc-orb --prepare)."""
        speakers = getattr(self.ears, "speakers", None)
        for part in (self.voice, self.ears, speakers):
            if part is not None:
                part.start_download()
        for part in (self.voice, self.ears, speakers):
            if part is not None:
                part.wait()

    def has_helpers(self) -> bool:
        return bool(self.helpers is not None and self.helpers.usable(self.local_only))

    def advise(self, question: str, helper: str = "", compare: bool = False) -> str:
        """Ask the AI helpers (or the advisor). They only see the question and the tool list."""
        if self.has_helpers():
            catalog = ToolCatalog(self.brain().toolbox.tools())
            got = self.helpers.ask(
                question,
                catalog,
                local_only=self.local_only,
                helper=helper,
                compare=compare,
            )
            self.activity.note(
                "Asked " + ", ".join(a["helper"] for a in got["answers"]), "helpers"
            )
            parts = [f"{a['advice']}\n(from {a['helper']})" for a in got["answers"]]
            if got["failed"]:
                parts.append("Not available: " + "; ".join(got["failed"]))
            return "\n\n".join(parts)
        if self.advisor_model is None or self._advisor_sender is None:
            return "ERROR: the advisor is off. The owner can turn it on in the orb settings."
        catalog = ToolCatalog(self.brain().toolbox.tools())
        advisor = Advisor(self._advisor_sender(), model=self.advisor_model)
        return advisor.advise(question, catalog)

    def _wire_advisor(self) -> None:
        if self._brain is not None:
            self._brain.advise_fn = (
                self.advise if (self.advisor_model or self.has_helpers()) else None
            )

    # ---------- which model server and model JARVIS's brain uses ----------
    def server_urls(self) -> dict[str, str]:
        """LM Studio (FCC's LM Studio address) and Magnitude. When that address is already
        Magnitude's (the owner pointed it there), Magnitude is the only one."""
        configured = self._base_url_provider().rstrip("/")
        if server_name(configured) == MAGNITUDE:
            return {MAGNITUDE: configured}
        return {LM_STUDIO: configured, MAGNITUDE: MAGNITUDE_URL}

    def _restore_choice(self, brain: OrbBrain) -> None:
        """The owner's last pick, so a restart keeps the same model (and server)."""
        choice = load_choice()
        if choice is None:
            return
        brain.live_view, brain.owner_browser = choice.live_view, choice.owner_browser
        brain.free_other = choice.free_other
        brain.auto_recall = choice.auto_recall
        brain.web_sites = list(choice.web_sites)
        brain.set_thinking(choice.think)
        if choice.server in brain.servers and (
            choice.model or choice.server != brain.server
        ):
            brain.use(choice.server, choice.model or None)
        self._saved = choice

    def set_model(
        self,
        model: str | None,
        server: str | None = None,
        think: str | None = None,
        free_other: bool | None = None,
    ) -> None:
        """The owner picked in the orb settings: a model (on a server), "(loaded model)"
        (model None: LM Studio's loaded one), only how much to think, or only whether a
        switch frees the other app's memory."""
        brain = self.brain()
        if free_other is not None:
            brain.free_other = bool(free_other)
            if model is None and server is None and think is None:
                self.remember()
                return
        before = brain.server
        if think is not None:
            brain.set_thinking(think)
        if model:
            brain.use(server if server in brain.servers else brain.server, model)
            self.remember(pick=model)
        elif think is None or server is not None:
            brain.use(LM_STUDIO if LM_STUDIO in brain.servers else brain.server, None)
            self.remember(pick="")
        else:
            self.remember()
        if brain.server != before and getattr(brain, "free_other", True):
            # After the switch is saved, and never in the owner's way: a background thread.
            self._freeing = threading.Thread(
                target=self.free_app, args=(before,), name="orb-free-other", daemon=True
            )
            self._freeing.start()

    # ---------- JARVIS on the web: Live view, the owner's browser (both on), the websites he may use ----------
    def web_settings(self) -> dict[str, object]:
        brain = self.brain()
        return {
            "live_view": bool(getattr(brain, "live_view", True)),
            "owner_browser": bool(getattr(brain, "owner_browser", True)),
            "web_sites": list(getattr(brain, "web_sites", [])),
        }

    def live_frame(self, force: bool = False) -> str | None:
        """Live view for the autopilot's desktop steps, under the Orb's rules: a fresh picture of
        the screen when it changed (or force); None when Live view is off or the model can't see."""
        frame = getattr(self.brain(), "live_frame", None)
        return frame(force) if callable(frame) else None

    def set_web(
        self,
        live_view: bool | None = None,
        owner_browser: bool | None = None,
        web_sites: list[str] | None = None,
    ) -> dict[str, object]:
        """The owner's switches and his list of websites, kept in ~/.fcc/orb_brain.json for the next start
        (JARVIS reads the list there)."""
        brain = self.brain()
        if live_view is not None:
            brain.live_view = bool(live_view)
        if owner_browser is not None:
            brain.owner_browser = bool(owner_browser)
        if web_sites is not None:
            brain.web_sites = clean_sites(web_sites)
        self.remember()
        return self.web_settings()

    # ---------- "Use my notes automatically" (auto-recall, on unless the owner turns it off) ----------
    def recall_settings(self) -> dict[str, bool]:
        return {"auto_recall": bool(getattr(self.brain(), "auto_recall", True))}

    def set_recall(self, on: bool) -> dict[str, bool]:
        """The owner's switch, kept in ~/.fcc/orb_brain.json for the next start."""
        self.brain().auto_recall = bool(on)
        self.remember()
        return self.recall_settings()

    def remember(self, pick: str | None = None) -> None:
        """Keep the pick (and the model in use) in ~/.fcc/orb_brain.json: for the next start,
        and for JARVIS, whose own model jobs then use the same model on the same server."""
        brain = self._brain
        if not isinstance(brain, OrbBrain):
            return
        with self._remember_lock:
            self._remember(brain, pick)

    def _remember(self, brain: OrbBrain, pick: str | None) -> None:
        old = self._saved
        in_use = brain.model or ""
        if pick is None:
            pick = old.model if old else ""
        choice = BrainChoice(
            server=brain.server,
            model=pick,
            think=brain.think,
            base_url=brain.base_url,
            think_off=brain.thinking_switch(in_use) if in_use else {},
            in_use=in_use,
            live_view=brain.live_view,
            owner_browser=brain.owner_browser,
            free_other=getattr(brain, "free_other", True),
            auto_recall=getattr(brain, "auto_recall", True),
            web_sites=list(getattr(brain, "web_sites", [])),
        )
        if old is not None and old.as_json() == choice.as_json():
            return
        try:
            save_choice(choice)
        except OSError as exc:
            self.activity.note(f"Could not save the model choice: {exc}", "orb")
            return
        self._saved = choice

    # ---------- Add from link (GitHub, Hugging Face, npm, PyPI) ----------
    @property
    def addons(self):
        if getattr(self, "_addons", None) is None:
            from .addons import AddonInstaller
            from .toolbox import lmstudio_mcp_paths

            def jarvis(name: str, args: Any) -> str:
                toolbox = self.brain().toolbox
                return toolbox.call(toolbox.has(name) or name, dict(args))

            self._addons = AddonInstaller(
                Path.home() / ".fcc" / "addons",
                lmstudio_mcp_paths(),
                jarvis=jarvis,
                on_change=self.reload_tools,
                note=lambda text: self.activity.note(text, "orb"),
            )
            self.addon_results: dict[str, dict[str, Any]] = {}
        return self._addons

    def install_addon(self, plan_id: str) -> dict[str, Any]:
        """Install in the background (it can take minutes); progress shows in addon_status."""
        installer = self.addons
        plan = getattr(installer, "_plans", {}).get(plan_id)
        about = {"title": plan.title, "source": plan.source} if plan else {}
        self.addon_results[plan_id] = {"status": "installing", **about}

        def work() -> None:
            try:
                self.addon_results[plan_id] = {
                    "status": "done",
                    "result": installer.install(plan_id),
                    **about,
                }
            except Exception as exc:
                self.addon_results[plan_id] = {
                    "status": "failed",
                    "error": str(exc)[:400],
                    **about,
                }
                self.activity.note(f"Add from link failed: {str(exc)[:120]}", "orb")

        threading.Thread(target=work, name="fcc-addon-install", daemon=True).start()
        return {"started": plan_id}

    def install_addons(self, plan_ids: list[str]) -> dict[str, Any]:
        """Install several, one after another, in the background (Install all / pasted links)."""
        installer = self.addons
        for plan_id in plan_ids:
            plan = getattr(installer, "_plans", {}).get(plan_id)
            about = {"title": plan.title, "source": plan.source} if plan else {}
            self.addon_results[plan_id] = {"status": "installing", **about}

        def work() -> None:
            for plan_id in plan_ids:
                about = {
                    k: v
                    for k, v in self.addon_results.get(plan_id, {}).items()
                    if k in ("title", "source")
                }
                try:
                    done = installer.install(plan_id)
                    self.addon_results[plan_id] = {
                        "status": "done",
                        "result": done,
                        **about,
                    }
                except Exception as exc:
                    self.addon_results[plan_id] = {
                        "status": "failed",
                        "error": str(exc)[:400],
                        **about,
                    }
                    self.activity.note(f"Add from link failed: {str(exc)[:120]}", "orb")

        threading.Thread(
            target=work, name="fcc-addon-install-many", daemon=True
        ).start()
        return {"started": plan_ids}

    def update_addons(self) -> dict[str, Any]:
        """Update all: fetch every added link again in the background."""
        installer = self.addons
        self.addon_results["update_all"] = {
            "status": "installing",
            "title": "Updating everything you added",
        }

        def work() -> None:
            try:
                out = installer.update_all()
            except Exception as exc:  # never leave the page saying "installing" forever
                self.addon_results["update_all"] = {
                    "status": "failed",
                    "title": "Update all",
                    "error": str(exc)[:400],
                }
                self.activity.note(f"Update all failed: {str(exc)[:120]}", "orb")
                return
            bad = [o for o in out if not o.get("ok")]
            self.addon_results["update_all"] = {
                "status": "done" if not bad else "failed",
                "title": "Update all",
                "result": {"updated": len(out) - len(bad), "failed": len(bad)},
                "error": "; ".join(f"{o['title']}: {o.get('error', '')}" for o in bad)[
                    :400
                ],
            }
            self.activity.note(
                f"Update all: {len(out) - len(bad)} updated, {len(bad)} failed", "orb"
            )

        threading.Thread(target=work, name="fcc-addon-update-all", daemon=True).start()
        return {"started": "update_all"}

    def addon_status(self) -> dict[str, Any]:
        installer = self.addons
        return {
            "installed": installer.installed(),
            "installing": dict(installer.installing),
            "results": dict(self.addon_results),
        }

    def _jarvis(self, name: str, args: dict[str, Any] | None, missing: str) -> Any:
        """Run one JARVIS tool and return its result (JARVIS answers {"ok", "result"})."""
        import json

        toolbox = self.brain().toolbox
        tool = toolbox.has(name)
        if not tool:
            raise RuntimeError(missing)
        raw = toolbox.call(tool, dict(args or {}))
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise RuntimeError(raw[:300]) from exc
        if not data.get("ok"):
            raise ValueError(str(data.get("error") or f"JARVIS could not do {name}"))
        return data["result"]

    def research_settings(self, values: dict[str, Any] | None = None) -> dict[str, Any]:
        """Read (or change) JARVIS's research settings: questions and tests per research, pass mark..."""
        return self._jarvis(
            "research_settings", values, "Update JARVIS to 3.9.1 for research settings."
        )

    def open_library(self) -> dict[str, Any]:
        """The JARVIS Library page, opened in the owner's own browser (its address comes back too)."""
        return self._jarvis(
            "library_open", {}, "Update JARVIS to 3.10 for the JARVIS Library."
        )

    def reload_tools(self) -> None:
        brain = self.brain()
        reload = getattr(brain.toolbox, "reload", None)
        if callable(reload):
            reload()

    def status(self) -> dict[str, Any]:
        brain = self._brain
        toolbox = self._toolbox
        return {
            "state": self.state,
            "started": brain is not None,
            "model": brain.model if brain else None,
            "base_url": brain.base_url if brain else self._base_url_provider(),
            "server": brain.server if brain else server_name(self._base_url_provider()),
            "think": brain.think if brain else "auto",
            "live_view": bool(getattr(brain, "live_view", True)) if brain else True,
            "owner_browser": bool(getattr(brain, "owner_browser", True))
            if brain
            else True,
            "servers": list(getattr(toolbox, "server_names", []) or []),
            "tool_problems": list(getattr(toolbox, "problems", []) or [])[-5:],
            "progress": dict(brain.progress) if brain else {},
            "turns": sum(1 for m in brain.history if m["role"] == "user")
            if brain
            else 0,
            "has_memory": bool(brain and brain.memory_note),
            "last_error": self.last_error,
            "last_say_id": self.inbox.last_id,
            "advisor_model": self.advisor_model,
            "local_only": self.local_only,
        }

    def close(self) -> None:
        with self._lock:
            close = getattr(self._toolbox, "close", None)
            if callable(close):
                close()
            self._brain = None
            self._toolbox = None
