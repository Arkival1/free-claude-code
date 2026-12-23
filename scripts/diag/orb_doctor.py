"""Orb doctor: check FCC, JARVIS, LM Studio and Magnitude, and say what is wrong in plain words.

Run from the FCC folder:

    uv run python scripts/diag/orb_doctor.py                  # FCC + the newest JARVIS zip in downloads/
    uv run python scripts/diag/orb_doctor.py --jarvis PATH    # a JARVIS folder instead
    uv run python scripts/diag/orb_doctor.py --lmstudio http://127.0.0.1:1234 --chat
    uv run python scripts/diag/orb_doctor.py --magnitude http://127.0.0.1:10100 --chat
    uv run python scripts/diag/orb_doctor.py --json           # machine-readable, for Claude

Every check reports ok / warn / fail / skip with the evidence and, when something is wrong,
the fix. Exit code 1 when anything fails. Nothing here changes FCC, JARVIS or LM Studio: the
JARVIS live check runs the server with a throwaway config in a temporary folder.
"""

import argparse
import ast
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

FCC = Path(__file__).resolve().parents[2]
ORB = FCC / "src" / "free_claude_code" / "application" / "orb"
STATIC = FCC / "src" / "free_claude_code" / "api" / "orb_static"
TOOL_NAME = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)+$")
# Calls whose first string argument is a JARVIS tool name.
TOOL_CALLS = {"has", "_tool", "_jarvis", "call_tool", "call_tool_rich"}
# Module constants that list JARVIS tool names.
TOOL_LISTS = {
    "ALWAYS_TOOL_PATTERNS",
    "LOCAL_SEARCHES",
    "NOT_A_SEARCH",
    "LINK_TOOLS",
    "MUST_TOOLS",
    "SHOWN_TOOLS",
}
# Module constants named like LIVE_TOOL hold one JARVIS tool name.
TOOL_SUFFIX = "_TOOL"
NOTE_LIMIT = 15_000  # JARVIS's memory_offload refuses notes this long


@dataclass
class Check:
    area: str
    name: str
    status: str  # ok | warn | fail | skip
    detail: str
    fix: str = ""
    data: dict[str, Any] = field(default_factory=dict)


class Doctor:
    def __init__(self) -> None:
        self.checks: list[Check] = []

    def add(
        self, area: str, name: str, status: str, detail: str, fix: str = "", **data: Any
    ) -> None:
        self.checks.append(Check(area, name, status, detail, fix, data))

    def guard(self, area: str, name: str, fn: Any) -> Any:
        """Run one check; a crash inside it is reported as a failed check, never a crash."""
        try:
            return fn()
        except Exception as exc:
            self.add(
                area,
                name,
                "fail",
                f"the check itself crashed: {type(exc).__name__}: {exc}",
            )
            return None


# ---------------------------------------------------------------- FCC


def fcc_version(doc: Doctor) -> None:
    project = tomllib.loads((FCC / "pyproject.toml").read_text(encoding="utf-8"))
    declared = project["project"]["version"]
    from free_claude_code.core.version import package_version

    installed = package_version()
    if declared == installed:
        doc.add("fcc", "version", "ok", f"FCC {declared}")
    else:
        doc.add(
            "fcc",
            "version",
            "warn",
            f"pyproject says {declared} but the installed package says {installed}",
            "Run `uv sync` so the installed version matches the source.",
        )


def fcc_python(doc: Doctor) -> None:
    version = ".".join(map(str, sys.version_info[:3]))
    # `except A, B:` (no brackets) only parses on Python 3.14+.
    pattern = re.compile(r"^\s*except [A-Za-z_][\w.]*\s*,\s*[A-Za-z_]", re.M)
    hits = []
    for path in sorted(ORB.rglob("*.py")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.match(line):
                hits.append(f"{path.relative_to(FCC)}:{n}")
    project = tomllib.loads((FCC / "pyproject.toml").read_text(encoding="utf-8"))
    needs = project["project"].get("requires-python", "")
    # A diagnostic, not a compatibility branch: it reports being run with the wrong Python.
    running = tuple(sys.version_info[:2])
    if running < (3, 14):
        doc.add(
            "fcc",
            "python",
            "fail",
            f"Python {version}; FCC needs 3.14+ ({needs})",
            "Install Python 3.14 (uv python install 3.14) and re-run `uv sync`.",
        )
    elif hits and "3.14" not in needs:
        doc.add(
            "fcc",
            "python",
            "warn",
            f"{len(hits)} `except A, B:` lines only parse on 3.14+, but the project allows {needs}",
            "Write `except (A, B):`, or require Python 3.14 in pyproject.toml.",
            sites=hits[:20],
        )
    else:
        # `except A, B:` is the 3.14 style ruff writes on purpose (PEP 758): fine here.
        doc.add("fcc", "python", "ok", f"Python {version} (project needs {needs})")


def fcc_imports(doc: Doctor) -> None:
    import importlib

    bad = []
    names = sorted(p.stem for p in ORB.glob("*.py") if p.stem != "__init__")
    for name in names:
        try:
            importlib.import_module(f"free_claude_code.application.orb.{name}")
        except Exception as exc:
            bad.append(f"{name}: {type(exc).__name__}: {exc}")
    if bad:
        doc.add(
            "fcc",
            "imports",
            "fail",
            f"{len(bad)} Orb modules do not import",
            "See `errors`.",
            errors=bad,
        )
    else:
        doc.add("fcc", "imports", "ok", f"all {len(names)} Orb modules import")


PAGE_SCRIPTS = ("core-orb.js", "chat.js", "side.js", "orb.js")


def fcc_assets(doc: Doctor) -> None:
    missing = [
        n
        for n in ("orb.html", "orb.css", "chat.css", "side.css", *PAGE_SCRIPTS)
        if not (STATIC / n).is_file()
    ]
    if missing:
        doc.add(
            "fcc",
            "assets",
            "fail",
            f"missing page files: {missing}",
            "Re-run UPDATE_ORB.bat.",
        )
        return
    node = shutil.which("node")
    if not node:
        doc.add(
            "fcc",
            "assets",
            "ok",
            "page files present (node not found: script syntax not checked)",
        )
        return
    for name in PAGE_SCRIPTS:
        result = subprocess.run(
            [node, "--check", str(STATIC / name)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode:
            doc.add(
                "fcc",
                "assets",
                "fail",
                f"{name} has a syntax error: {result.stderr.strip()[:300]}",
                "The Orb page will not work until this is fixed.",
            )
            return
    doc.add("fcc", "assets", "ok", "page files present and their scripts parse")


def fcc_tool_names() -> dict[str, list[str]]:
    """Every JARVIS tool name FCC's Orb code asks for, with where it asks."""
    found: dict[str, list[str]] = {}

    def note(value: Any, where: str) -> None:
        if isinstance(value, str) and TOOL_NAME.match(value):
            found.setdefault(value, []).append(where)

    for path in sorted(ORB.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = str(path.relative_to(FCC))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if (
                    node.func.attr in TOOL_CALLS
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                ):
                    note(node.args[0].value, f"{rel}:{node.lineno}")
            elif isinstance(node, ast.Assign):
                names = {t.id for t in node.targets if isinstance(t, ast.Name)}
                if names & TOOL_LISTS and isinstance(node.value, ast.Tuple):
                    for item in node.value.elts:
                        if isinstance(item, ast.Constant):
                            note(item.value, f"{rel}:{item.lineno}")
                elif any(n.endswith(TOOL_SUFFIX) for n in names) and isinstance(
                    node.value, ast.Constant
                ):
                    note(node.value.value, f"{rel}:{node.lineno}")
    return found


# ---------------------------------------------------------------- JARVIS


def find_jarvis(arg: str) -> Path | None:
    """A JARVIS folder: the one given, or the newest JARVIS_Update_*.zip in downloads/ unpacked."""
    if arg and arg != "auto":
        path = Path(arg).expanduser().resolve()
        return path if (path / "server.py").is_file() else None
    zips = sorted(
        (FCC / "downloads").glob("JARVIS_Update_*.zip"), key=lambda p: p.stat().st_mtime
    )
    if not zips:
        return None
    newest = zips[-1]
    target = Path(tempfile.gettempdir()) / "orb_doctor" / newest.stem
    if not (target / newest.stem / "server.py").is_file():
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(newest) as archive:
            for (
                member
            ) in archive.namelist():  # never write outside the target (zip-slip)
                if Path(member).is_absolute() or ".." in Path(member).parts:
                    raise ValueError(f"unsafe path in {newest.name}: {member}")
            archive.extractall(target)
    return target / newest.stem


def jarvis_tools(folder: Path) -> list[str]:
    tree = ast.parse((folder / "server.py").read_text(encoding="utf-8"))
    names = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            for deco in node.decorator_list:
                target = deco.func if isinstance(deco, ast.Call) else deco
                if getattr(target, "attr", "") == "tool":
                    names.append(node.name)
    return names


def jarvis_static(doc: Doctor, folder: Path) -> list[str]:
    server = (folder / "server.py").read_text(encoding="utf-8")
    status = re.search(r"'version':'([0-9.]+)'", server)
    header = re.search(r"MCP v([0-9.]+)", server)
    work = re.search(
        r"^VERSION = '([0-9.]+)'",
        (folder / "workstation.py").read_text(encoding="utf-8"),
        re.M,
    )
    log = re.search(
        r"^## ([0-9.]+)", (folder / "CHANGELOG.md").read_text(encoding="utf-8"), re.M
    )
    versions = {
        "server.py status": status.group(1) if status else "?",
        "server.py header": header.group(1) if header else "?",
        "workstation.py": work.group(1) if work else "?",
        "CHANGELOG": log.group(1) if log else "?",
    }
    if len(set(versions.values())) == 1:
        doc.add(
            "jarvis",
            "version",
            "ok",
            f"JARVIS {versions['server.py status']} ({folder})",
        )
    else:
        doc.add(
            "jarvis",
            "version",
            "warn",
            f"versions disagree: {versions}",
            "Bump every place together: server.py (2), workstation.py, CHANGELOG, tests/test_v28[356].py.",
        )
    tools = jarvis_tools(folder)
    doc.add(
        "jarvis",
        "tools",
        "ok" if len(tools) > 100 else "warn",
        f"{len(tools)} tools registered in server.py",
    )
    # Names JARVIS's own helpers point the model to must exist.
    probe = (
        "import json,sys;sys.path.insert(0,sys.argv[1]);"
        "from jarvis_core.tool_groups import CORE_TOOLS,MCP_ALWAYS,MCP_GROUPS,TOOL_GROUPS;"
        "from jarvis_core.tool_finder import RECIPES;"
        "n=set(MCP_ALWAYS)|set(CORE_TOOLS)|{r[1] for r in RECIPES};"
        "[n.update(t) for g in (TOOL_GROUPS,MCP_GROUPS) for _,t in g.values()];"
        "print(json.dumps(sorted(n)))"
    )
    out = subprocess.run(
        [sys.executable, "-I", "-c", probe, str(folder)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if out.returncode:
        doc.add(
            "jarvis",
            "helper-names",
            "warn",
            f"could not read tool_groups/tool_finder: {out.stderr.strip()[-200:]}",
        )
    else:
        missing = sorted(set(json.loads(out.stdout)) - set(tools))
        if missing:
            doc.add(
                "jarvis",
                "helper-names",
                "fail",
                f"JARVIS's helpers name tools that do not exist: {missing}",
                "Rename them in tool_groups.py / tool_finder.py, or add the tools.",
            )
        else:
            doc.add(
                "jarvis",
                "helper-names",
                "ok",
                "every tool JARVIS's helpers name exists",
            )
    return tools


def cross_check(doc: Doctor, tools: list[str]) -> None:
    asked = fcc_tool_names()
    missing = {name: where for name, where in asked.items() if name not in tools}
    if missing:
        listing = "; ".join(f"{n} ({w[0]})" for n, w in sorted(missing.items()))
        doc.add(
            "link",
            "fcc-asks-jarvis",
            "warn",
            f"FCC asks JARVIS for {len(missing)} tool(s) JARVIS does not have: {listing}",
            "If JARVIS is older than this FCC expects, update JARVIS (its own download). "
            "Otherwise rename them in FCC to the real JARVIS tool, or drop them if no longer used.",
            missing=missing,
        )
    else:
        doc.add(
            "link",
            "fcc-asks-jarvis",
            "ok",
            f"all {len(asked)} JARVIS tools FCC asks for exist",
        )


def jarvis_python(folder: Path, given: str) -> str:
    if given:
        return given
    for candidate in (
        folder / ".venv" / "Scripts" / "python.exe",
        folder / ".venv" / "bin" / "python",
    ):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def jarvis_live(doc: Doctor, folder: Path, python: str) -> None:
    """Start the real JARVIS server (throwaway config), list its tools, call jarvis_status."""
    from free_claude_code.application.orb.mcp_stdio import McpServerSpec, McpStdioClient

    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / "config.json"
        config.write_text(
            json.dumps(
                {
                    "workspace": str(Path(tmp) / "workspace"),
                    "data_dir": str(Path(tmp) / "data"),
                    "database_dir": str(
                        Path(tmp) / "database"
                    ),  # never the owner's real one
                    "permissions": {"files": True},
                }
            )
        )
        spec = McpServerSpec(
            name="jarvis",
            command=python,
            args=("-u", str(folder / "server.py")),
            env={"JARVIS_CONFIG": str(config), "PYTHONIOENCODING": "utf-8"},
            cwd=str(folder),
        )
        client = McpStdioClient(spec, timeout=60.0)
        started = time.perf_counter()
        try:
            client.start()
            tools = client.list_tools()
            boot = time.perf_counter() - started
            raw = client.call_tool("jarvis_status", {}, timeout=60)
        except Exception as exc:
            doc.add(
                "jarvis",
                "live",
                "fail",
                f"JARVIS did not start or answer: {type(exc).__name__}: {exc}",
                f"Run it by hand to see the error: {python} {folder / 'server.py'} "
                "(missing packages: run START_JARVIS.bat and choose Setup/Repair).",
            )
            return
        finally:
            client.close()
    version = ""
    with contextlib.suppress(ValueError, TypeError, KeyError):
        data = json.loads(raw)
        inner = data.get("result", data)
        version = (json.loads(inner) if isinstance(inner, str) else inner).get(
            "version", ""
        )
    doc.add(
        "jarvis",
        "live",
        "ok" if tools else "warn",
        f"server started in {boot:.1f}s, {len(tools)} tools over MCP, jarvis_status says {version or raw[:80]!r}",
    )


# ---------------------------------------------------------------- LM Studio


def lmstudio(doc: Doctor, base: str, chat: bool) -> None:
    base = base.rstrip("/")
    try:
        response = httpx.get(f"{base}/api/v0/models", timeout=4.0)
        response.raise_for_status()
        models = response.json().get("data", [])
    except (httpx.HTTPError, ValueError) as exc:
        doc.add(
            "lmstudio",
            "reachable",
            "fail",
            f"LM Studio's server is not answering at {base}: {exc}",
            "Open LM Studio, Developer tab, Start Server (the Orb also starts it by itself).",
        )
        return
    doc.add(
        "lmstudio",
        "reachable",
        "ok",
        f"answering at {base} ({len(models)} models known)",
    )
    llms = [m for m in models if m.get("type") in ("llm", "vlm")]
    loaded = [m for m in llms if m.get("state") == "loaded"]
    if not loaded:
        doc.add(
            "lmstudio",
            "loaded",
            "fail",
            "no language model is loaded",
            "In LM Studio, load qwen3.5-4b with Context Length 50000.",
        )
        return
    for m in loaded:
        size = m.get("loaded_context_length")
        name = m.get("id")
        if not isinstance(size, int):
            doc.add(
                "lmstudio",
                "context",
                "warn",
                f"{name}: LM Studio did not say how much memory it loaded",
                "FCC then assumes 50,000. Reload the model in LM Studio to be sure.",
            )
        elif size < 8_000:
            doc.add(
                "lmstudio",
                "context",
                "fail",
                f"{name} loaded with only {size} tokens: too small for tools",
                "Reload it with Context Length 50000 (My Models, the gear).",
            )
        elif size < 32_000:
            doc.add(
                "lmstudio",
                "context",
                "warn",
                f"{name} loaded with {size} tokens: long jobs will save often",
                "Context Length 50000 is what JARVIS is tuned for.",
            )
        else:
            doc.add(
                "lmstudio",
                "context",
                "ok",
                f"{name} loaded with {size:,} tokens of memory",
            )
    if chat:
        lm_chat(doc, base, str(loaded[0].get("id")))


def lm_chat(
    doc: Doctor,
    base: str,
    model: str,
    *,
    area: str = "lmstudio",
    url: str = "",
    extra: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """One tiny request with one tool: how fast, and does the model call tools properly? Gives back
    the request and the model's reply (the Magnitude reuse check sends the next one)."""
    tool = {
        "type": "function",
        "function": {
            "name": "jarvis_status",
            "description": "JARVIS's version and what is switched on.",
            "parameters": {"type": "object", "properties": {}},
        },
    }
    body = {
        "model": model,
        "max_tokens": 300,
        "tools": [tool],
        "messages": [
            {
                "role": "system",
                "content": "You are JARVIS. Use tools when asked. /no_think",
            },
            {"role": "user", "content": "Call jarvis_status now."},
        ],
        **(extra or {}),
    }
    started = time.perf_counter()
    try:
        response = httpx.post(
            url or f"{base}/v1/chat/completions", json=body, timeout=600.0
        )
        response.raise_for_status()
        message = response.json()["choices"][0]["message"]
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
        doc.add(area, "chat", "fail", f"a test request failed: {exc}")
        return None
    took = time.perf_counter() - started
    from free_claude_code.application.orb.brain import text_tool_calls, thinking_of

    text = f"{message.get('content') or ''}\n{thinking_of(message)}"
    if message.get("tool_calls"):
        doc.add(area, "chat", "ok", f"{model} called the tool properly in {took:.1f}s")
    elif text_tool_calls(text, {"jarvis_status"}):
        doc.add(
            area,
            "chat",
            "warn",
            f"{model} wrote the tool call as text ({took:.1f}s)",
            "FCC runs these anyway; the server's tool-use template for this model may be off.",
        )
    else:
        doc.add(
            area,
            "chat",
            "warn",
            f"{model} answered without calling the tool ({took:.1f}s)",
            "Small models sometimes skip tools: keep Think off for quick checks.",
        )
    return body, message


# ---------------------------------------------------------------- Magnitude


def magnitude(doc: Doctor, base: str, chat: bool) -> None:
    """Magnitude (docs.magnitude.dev): running, its models, and the orb's pick on it."""
    from free_claude_code.application.orb.servers import (
        MAGNITUDE,
        load_choice,
        model_size,
    )

    root = base.rstrip("/")
    root = root[: root.index("/inference")] if "/inference" in root else root
    try:
        health = httpx.get(f"{root}/health", timeout=4.0)
        state = (health.json().get("state") or {}).get("_tag", "?")
        response = httpx.get(f"{root}/inference/v1/models", timeout=6.0)
        response.raise_for_status()
        models = [
            m
            for m in response.json().get("data", [])
            if isinstance(m, dict) and isinstance(m.get("id"), str)
        ]
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        doc.add(
            "magnitude",
            "reachable",
            "fail",
            f"Magnitude is not answering at {root}: {exc}",
            "Open Magnitude (the Orb also opens it by itself when its model is picked).",
        )
        return
    doc.add(
        "magnitude",
        "reachable",
        "ok" if state == "Ready" else "warn",
        f"answering at {root} ({state}, {len(models)} models)",
        "" if state == "Ready" else "Magnitude is still starting: wait a moment.",
    )
    if not models:
        doc.add(
            "magnitude",
            "models",
            "fail",
            "Magnitude has no models",
            "Settings > Storage > Model locations: add the folder with your GGUF files.",
        )
        return
    choice = load_choice()
    picked = (
        choice.model or choice.in_use if choice and choice.server == MAGNITUDE else ""
    )
    ids = [m["id"] for m in models]
    if choice and choice.server == MAGNITUDE:
        if picked and picked not in ids:
            doc.add(
                "magnitude",
                "orb-pick",
                "fail",
                f"the Orb uses {picked}, which Magnitude no longer has",
                "Orb settings (the gear) > Model: pick the model again.",
            )
        else:
            doc.add(
                "magnitude",
                "orb-pick",
                "ok",
                f"the Orb uses {picked or 'the biggest model'} on Magnitude "
                f"(thinking: {choice.think})",
            )
    else:
        doc.add(
            "magnitude",
            "orb-pick",
            "skip",
            "the Orb is not set to Magnitude",
            "Orb settings (the gear) > Model: pick a model marked (Magnitude).",
        )
    target = picked if picked in ids else max(models, key=model_size)["id"]
    for m in models:
        if m["id"] != target:
            continue
        name = m.get("name") or m["id"]
        size = m.get("context_length")
        if isinstance(size, int) and size < 32_000:
            doc.add(
                "magnitude",
                "context",
                "warn",
                f"{name}: {size:,} tokens of context",
                f'For JARVIS run: magnitude models context "{m["id"]}" 64k',
            )
        elif isinstance(size, int):
            doc.add(
                "magnitude",
                "context",
                "ok",
                f"{name}: {size:,} tokens of context (the Orb uses up to 50,000)",
            )
        params = m.get("supported_parameters") or []
        inputs = (m.get("architecture") or {}).get("input_modalities") or []
        doc.add(
            "magnitude",
            "abilities",
            "ok" if "tools" in params else "fail",
            f"{name}: tools {'yes' if 'tools' in params else 'NO'}, "
            f"pictures {'yes' if 'image' in inputs else 'no'}, "
            f"thinking switch {'yes' if 'reasoning_effort' in params else 'no'}",
            ""
            if "tools" in params
            else "JARVIS needs a model that can call tools: pick another one.",
        )
        magnitude_drafter(doc, target, str(name))
    if chat:
        url = f"{root}/inference/v1/chat/completions"
        first = lm_chat(
            doc,
            root,
            target,
            area="magnitude",
            url=url,
            extra={"reasoning_effort": "none"},
        )
        if first is not None:
            magnitude_reuse(doc, url, *first)


def magnitude_details(model_id: str) -> dict[str, Any] | None:
    """`magnitude models show <id> --json` from Magnitude's command, or None without it."""
    from free_claude_code.application.orb.servers import magnitude_cli

    command = magnitude_cli()
    if not command:
        return None
    try:
        out = subprocess.run(
            [command, "models", "show", model_id, "--json"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        data = json.loads(out.stdout) if out.returncode == 0 else None
    except OSError, subprocess.SubprocessError, ValueError:
        return None
    return data if isinstance(data, dict) else None


def magnitude_drafter(doc: Doctor, model_id: str, name: str) -> None:
    """Magnitude's drafter (a small helper guesses the next words, the big model checks them): faster
    replies on the same laptop. Off, held back for memory, or still being prepared: say so and how."""
    turn_on = f'magnitude models drafter "{model_id}" auto'
    data = magnitude_details(model_id)
    if data is None:
        doc.add(
            "magnitude",
            "drafter",
            "skip",
            "could not ask Magnitude about the drafter (its command was not found)",
            f"To make sure it is on, in a command window: {turn_on}",
        )
        return
    raw = data.get("model")
    model: dict[str, Any] = raw if isinstance(raw, dict) else {}
    choice = model.get("drafterChoice") or {}
    tag = str(choice.get("_tag") or "") if isinstance(choice, dict) else ""
    offered = data.get("drafterCandidates") or []
    if tag == "None":
        doc.add(
            "magnitude",
            "drafter",
            "warn",
            f"{name}: the drafter is off",
            f"Turn it on for faster replies, in a command window: {turn_on}",
        )
    elif model.get("drafterWithheld"):
        doc.add(
            "magnitude",
            "drafter",
            "warn",
            f"{name}: Magnitude holds the drafter back (not enough free memory)",
            "Close other big apps (LM Studio, games, many browser tabs), then ask again.",
        )
    elif model.get("drafterPending"):
        doc.add(
            "magnitude",
            "drafter",
            "warn",
            f"{name}: the drafter is still being prepared",
            "Wait a minute, then run the doctor again.",
        )
    elif tag == "Auto" and not offered:
        doc.add(
            "magnitude",
            "drafter",
            "ok",
            f"{name}: no drafter is offered for this model (nothing to turn on)",
        )
    else:
        doc.add("magnitude", "drafter", "ok", f"{name}: drafter on ({tag or 'set'})")


def magnitude_reuse(
    doc: Doctor, url: str, body: dict[str, Any], message: dict[str, Any]
) -> None:
    """The Orb's next request in a turn: the first one, the model's reply and the tool's answer. How much
    did Magnitude reuse of what it had read (timings.cache_n) instead of reading it all again?"""
    calls = message.get("tool_calls") or []
    reply: dict[str, Any] = {
        "role": "assistant",
        "content": message.get("content") or "",
    }
    if calls:
        reply["tool_calls"] = calls
    answers = [
        {
            "role": "tool",
            "tool_call_id": str(call.get("id") or "1"),
            "content": '{"ok": true, "result": {"version": "3.12.1"}}',
        }
        for call in calls
    ]
    messages = [
        *body["messages"],
        reply,
        *answers,
        {"role": "user", "content": "Thanks."},
    ]
    try:
        response = httpx.post(url, json={**body, "messages": messages}, timeout=600.0)
        response.raise_for_status()
        timings = response.json().get("timings") or {}
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        doc.add("magnitude", "reuse", "skip", f"the second test request failed: {exc}")
        return
    reused, read = timings.get("cache_n"), timings.get("prompt_n")
    if not isinstance(reused, int) or not isinstance(read, int) or reused + read <= 0:
        doc.add(
            "magnitude",
            "reuse",
            "skip",
            "Magnitude did not say how much it reused (no timings in its answer)",
        )
        return
    share = reused / (reused + read)
    detail = (
        f"a second message reused {reused:,} of {reused + read:,} tokens ({share:.0%})"
    )
    if share >= 0.5:
        doc.add("magnitude", "reuse", "ok", detail)
    else:
        doc.add(
            "magnitude",
            "reuse",
            "warn",
            f"{detail}: it read everything again",
            "Update Magnitude (magnitude update) and FCC (6.15 keeps the start of every "
            "message the same), then run the doctor again.",
        )


def library(doc: Doctor, port: int) -> None:
    try:
        response = httpx.get(f"http://127.0.0.1:{port}/health", timeout=2.0)
        ok = response.text.strip() == "jarvis-library"
    except httpx.HTTPError:
        ok = False
    if ok:
        doc.add("jarvis", "library", "ok", f"the JARVIS Library answers on port {port}")
    else:
        doc.add(
            "jarvis",
            "library",
            "skip",
            f"the JARVIS Library is not running on port {port}",
            "It starts with JARVIS (LM Studio or the Orb) or the gold orb.",
        )


# ---------------------------------------------------------------- report

ICON = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL", "skip": "SKIP"}


def report(doc: Doctor) -> str:
    lines = []
    known = ("fcc", "jarvis", "link", "lmstudio", "magnitude")
    others = [a for a in dict.fromkeys(c.area for c in doc.checks) if a not in known]
    for area in (*known, *others):  # every area is shown, also one added later
        rows = [c for c in doc.checks if c.area == area]
        if not rows:
            continue
        lines.append(f"\n== {area.upper()} ==")
        for c in rows:
            lines.append(f"[{ICON[c.status]}] {c.name}: {c.detail}")
            if c.fix and c.status != "ok":
                lines.append(f"         fix: {c.fix}")
    counts = {s: sum(c.status == s for c in doc.checks) for s in ICON}
    lines.append(
        f"\n{counts['ok']} ok, {counts['warn']} warnings, {counts['fail']} failed, {counts['skip']} skipped"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--jarvis",
        default="auto",
        help="JARVIS folder, or 'auto' (newest zip in downloads/)",
    )
    parser.add_argument(
        "--jarvis-python", default="", help="Python that has JARVIS's packages"
    )
    parser.add_argument(
        "--skip-live", action="store_true", help="do not start the JARVIS server"
    )
    parser.add_argument(
        "--lmstudio",
        default="",
        help="LM Studio URL to check, e.g. http://127.0.0.1:1234",
    )
    parser.add_argument(
        "--magnitude",
        default="",
        help="Magnitude URL to check, e.g. http://127.0.0.1:10100",
    )
    parser.add_argument(
        "--chat",
        action="store_true",
        help="also send LM Studio / Magnitude one tiny tool request",
    )
    parser.add_argument("--library-port", type=int, default=8790)
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of the report"
    )
    args = parser.parse_args(argv)

    doc = Doctor()
    for name, fn in (
        ("version", fcc_version),
        ("python", fcc_python),
        ("imports", fcc_imports),
        ("assets", fcc_assets),
    ):
        doc.guard("fcc", name, lambda fn=fn: fn(doc))
    folder = doc.guard("jarvis", "find", lambda: find_jarvis(args.jarvis))
    if folder is None:
        doc.add(
            "jarvis",
            "find",
            "skip",
            f"no JARVIS found ({args.jarvis})",
            "Pass --jarvis PATH, or keep a JARVIS_Update_*.zip in downloads/.",
        )
    else:
        tools = doc.guard("jarvis", "static", lambda: jarvis_static(doc, folder)) or []
        if tools:
            doc.guard("link", "fcc-asks-jarvis", lambda: cross_check(doc, tools))
        if not args.skip_live:
            py = jarvis_python(folder, args.jarvis_python)
            doc.guard("jarvis", "live", lambda: jarvis_live(doc, folder, py))
    doc.guard("jarvis", "library", lambda: library(doc, args.library_port))
    if args.lmstudio:
        doc.guard("lmstudio", "check", lambda: lmstudio(doc, args.lmstudio, args.chat))
    else:
        doc.add("lmstudio", "reachable", "skip", "not checked (pass --lmstudio URL)")
    if args.magnitude:
        doc.guard(
            "magnitude", "check", lambda: magnitude(doc, args.magnitude, args.chat)
        )

    if args.json:
        print(json.dumps([asdict(c) for c in doc.checks], indent=1))
    else:
        print(report(doc))
    return 1 if any(c.status == "fail" for c in doc.checks) else 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
