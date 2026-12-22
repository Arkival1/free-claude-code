"""The local model servers JARVIS's brain can run on: LM Studio and Magnitude.

The owner picks a model in the orb's settings (gear > Model). The pick (server, model and
thinking) is kept in ~/.fcc/orb_brain.json so it survives a restart, and JARVIS reads the same
file, so its own model jobs (video notes, self-quiz, model test) use the model the orb uses
instead of making LM Studio load a second one.
"""

import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from free_claude_code.config import paths

from .website_words import clean_sites

LM_STUDIO = "LM Studio"
MAGNITUDE = "Magnitude"
SERVER_NAMES = (LM_STUDIO, MAGNITUDE)
# Magnitude's OpenAI-compatible address (docs.magnitude.dev/api/overview).
MAGNITUDE_URL = "http://127.0.0.1:10100/inference/v1"
MAGNITUDE_PORT = 10100
THINK_MODES = ("auto", "off", "on")
CHOICE_FILE = "orb_brain.json"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_MODEL_ID = 300
# What may be sent to switch a model's thinking off (from a file JARVIS also reads).
THINK_OFF = {"reasoning_effort": "none"}
START_WAIT_SECONDS = 90


def is_loopback(url: str) -> bool:
    """Only servers on this PC: http://127.0.0.1, localhost or ::1."""
    try:
        parts = urlsplit(str(url))
        host = parts.hostname or ""
    except ValueError:
        return False
    return parts.scheme == "http" and host in LOOPBACK_HOSTS


def server_name(base_url: str) -> str:
    """Which server an address belongs to: Magnitude serves under /inference/ on port 10100."""
    try:
        parts = urlsplit(str(base_url))
        port = parts.port
    except ValueError:
        return LM_STUDIO
    if "/inference/" in f"{parts.path.rstrip('/')}/" or port == MAGNITUDE_PORT:
        return MAGNITUDE
    return LM_STUDIO


def how_to_start(server: str) -> str:
    if server == MAGNITUDE:
        return "Open Magnitude (it runs JARVIS's model), then ask again."
    return "Open LM Studio and start its local server."


def model_size(model: Mapping[str, Any]) -> float:
    """Billions of parameters in a model's name ("Qwen4 35B A3B" -> 35, not the 3B active
    part), 0 when the name doesn't say. Magnitude's ids end in a hash, which is skipped."""
    text = str(model.get("name") or "") or re.sub(
        r":[0-9a-f]{6,}$", "", str(model.get("id") or "")
    )
    sizes = re.findall(r"(?<![A-Za-z\d.])(\d+(?:\.\d+)?)\s*[bB](?![a-zA-Z])", text)
    return max((float(n) for n in sizes), default=0.0)


# ---------------------------------------------------------------- the owner's pick


@dataclass
class BrainChoice:
    server: str = LM_STUDIO
    model: str = ""  # the owner's pick; "" = LM Studio's loaded model
    think: str = "auto"  # auto: think for harder jobs only; off: never; on: always
    base_url: str = ""  # the server's address (JARVIS reads it)
    think_off: dict[str, str] = field(
        default_factory=dict
    )  # how to switch thinking off
    in_use: str = ""  # the model the orb last used (JARVIS uses the same one)
    live_view: bool = (
        True  # JARVIS 3.12: a fresh look at the screen each step (the owner: on)
    )
    owner_browser: bool = (
        True  # JARVIS 3.12: he may use the owner's browser (the owner: on)
    )
    free_other: bool = True  # switching Magnitude/LM Studio frees the other's memory
    auto_recall: bool = (
        True  # JARVIS gets matching notes with each message (the owner: on)
    )
    # JARVIS 3.14: the websites he may always use (he reads this list himself); on others he only reads
    web_sites: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return {
            "server": self.server,
            "model": self.model,
            "think": self.think,
            "base_url": self.base_url,
            "think_off": dict(self.think_off),
            "in_use": self.in_use,
            "live_view": self.live_view,
            "owner_browser": self.owner_browser,
            "free_other": self.free_other,
            "auto_recall": self.auto_recall,
            "web_sites": list(self.web_sites),
        }


def _model_id(value: Any) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if len(text) > MAX_MODEL_ID or any(ord(c) < 32 for c in text):
        return ""
    return text


def choice_path() -> Path:
    return paths.config_dir_path() / CHOICE_FILE


def clean_choice(data: Any) -> BrainChoice:
    """A pick read from the file: anything odd falls back to the defaults, never an error."""
    if not isinstance(data, dict):
        return BrainChoice()
    server = data.get("server")
    server = server if server in SERVER_NAMES else LM_STUDIO
    model = _model_id(data.get("model"))
    think = data.get("think")
    think = think if think in THINK_MODES else "auto"
    base_url = data.get("base_url")
    base_url = (
        base_url.rstrip("/")
        if isinstance(base_url, str) and is_loopback(base_url)
        else ""
    )
    off = data.get("think_off")
    think_off = dict(THINK_OFF) if isinstance(off, dict) and off == THINK_OFF else {}
    switches = {
        key: data[key] if isinstance(data.get(key), bool) else True
        for key in ("live_view", "owner_browser", "free_other", "auto_recall")
    }
    return BrainChoice(
        server,
        model,
        think,
        base_url,
        think_off,
        _model_id(data.get("in_use")),
        **switches,
        web_sites=clean_sites(data.get("web_sites")),
    )


def load_choice(path: Path | None = None) -> BrainChoice | None:
    """The saved pick, or None when there is none (or it can't be read)."""
    path = path or choice_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError, ValueError:
        return None
    return clean_choice(data)


def save_choice(choice: BrainChoice, path: Path | None = None) -> Path:
    """Write-then-rename, each save with its own temporary file: a reader (JARVIS) never sees
    half a file, even when two saves happen at once. Windows refuses the rename while
    someone has the file open for a moment: that is tried again briefly."""
    path = path or choice_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(json.dumps(choice.as_json(), indent=1))
        for attempt in range(5):
            try:
                os.replace(temp, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        with contextlib.suppress(OSError):
            temp.unlink()
    return path


# ---------------------------------------------------------------- starting Magnitude


def magnitude_cli() -> str | None:
    """Magnitude's command (on PATH, in ~/.magnitude/bin, or its Windows install), if any."""
    command = shutil.which("magnitude")
    if command:
        return command
    local = os.environ.get("LOCALAPPDATA", "")
    places = [
        Path.home() / ".magnitude" / "bin" / name
        for name in ("magnitude.exe", "magnitude.cmd", "magnitude")
    ]
    if local:
        places.append(Path(local) / "Programs" / "Magnitude CLI" / "magnitude.exe")
    return next((str(p) for p in places if p.is_file()), None)


def magnitude_commands() -> list[list[str]]:
    """Ways to open Magnitude here: its command (app open), else the desktop app itself."""
    found: list[list[str]] = []
    local = os.environ.get("LOCALAPPDATA", "")
    command = magnitude_cli()
    if command:
        found.append([command, "app", "open"])
    if local:
        desktop = Path(local) / "Programs" / "Magnitude" / "Magnitude.exe"
        if desktop.is_file():
            found.append([str(desktop)])
    return found


def magnitude_ready(base_url: str, http: httpx.Client | None = None) -> bool:
    root = base_url.rstrip("/")
    root = root[: root.index("/inference")] if "/inference" in root else root
    client = http or httpx.Client(timeout=3.0)
    try:
        return client.get(f"{root}/health", timeout=3.0).status_code == 200
    except httpx.HTTPError:
        return False
    finally:
        if http is None:
            client.close()


_LAUNCHED: list[
    subprocess.Popen[bytes]
] = []  # kept, so a running program is never forgotten


def launch(command: list[str]) -> None:
    """Start a program in the background, with no console window."""
    _LAUNCHED.append(
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    )


def run_quiet(command: list[str]) -> None:
    """Run a short command with no console window, waiting for it (at most 90 s)."""
    subprocess.run(
        command,
        capture_output=True,
        timeout=90,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def free_other_app(
    server: str,
    *,
    lms: Callable[[], str | None],
    magnitude: Callable[[], str | None] = magnitude_cli,
    run: Callable[[list[str]], object] = run_quiet,
) -> bool:
    """Free the memory of the app the owner just switched away from: LM Studio unloads its
    models, Magnitude stops its model (a 16 GB laptop holds one big model). Never raises."""
    if server == LM_STUDIO:
        command, args = lms(), ["unload", "--all"]
    elif server == MAGNITUDE:
        command, args = magnitude(), ["models", "stop"]
    else:
        return False
    if not command:
        return False
    try:
        run([command, *args])
    except OSError, subprocess.SubprocessError:
        return False
    return True


def start_magnitude(
    base_url: str = MAGNITUDE_URL,
    *,
    commands: Callable[[], list[list[str]]] = magnitude_commands,
    ready: Callable[[str], bool] = magnitude_ready,
    run: Callable[[list[str]], None] = launch,
    wait: float = START_WAIT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Open Magnitude when it isn't running, then wait until it answers (True) or give up."""
    for command in commands():
        try:
            run(command)
        except OSError, subprocess.SubprocessError:
            continue  # not there after all: try the next way
        waited = 0.0
        while waited < wait:
            if ready(base_url):
                return True
            sleep(2.0)
            waited += 2.0
        return False
    return False
