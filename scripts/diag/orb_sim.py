"""Orb simulator: run the REAL Orb brain against the REAL JARVIS tools, and watch every step.

The model is either scripted (no GPU, exactly repeatable) or your real LM Studio. JARVIS runs
with a throwaway config in a temporary folder, so nothing touches your real notes.

    uv run python scripts/diag/orb_sim.py --list
    uv run python scripts/diag/orb_sim.py status long_memory          # built-in scenarios by name
    uv run python scripts/diag/orb_sim.py --all                       # every built-in scenario
    uv run python scripts/diag/orb_sim.py my_case.json                # your own scenario file
    uv run python scripts/diag/orb_sim.py status --lmstudio http://127.0.0.1:1234   # the real model

A scenario (JSON):
    {
      "name": "what it checks",
      "context": 50000,                     # what the fake LM Studio says it loaded
      "pad": 8000,                          # make each owner message this long (fills memory)
      "summary_chars": 40000,               # how long the scripted summaries are
      "seed": {"Knowledge Inbox/coyote.md": "text"},   # files put in JARVIS_Brain first
      "owner": ["message 1", "message 2"],  # what the owner types, in order
      "model": [                            # the scripted model's turns, in order
        {"tool": "jarvis_status", "args": {}},                      # a proper tool call
        {"text_call": "knowledge_search", "args": {"query": "x"}, "in": "think"},  # written as text
        {"text": "final answer"},           # an answer (ends the owner's message)
        {"repeat": 3, "tool": "knowledge_search", "args": {"query": "x"}}
      ],
      "expect": {"tools_used": ["jarvis_status"], "reply_contains": "3.10",
                 "result_contains": "Coyote", "refused_min": 1, "notes_saved_min": 1,
                 "results_in_order": ["first answer", "a later one"], "no_errors": true}
    }
When the script runs out, the scripted model answers "Done." Exit code 1 if any check fails.
"""

import argparse
import importlib.util
import json
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx

from free_claude_code.application.orb.brain import OrbBrain
from free_claude_code.application.orb.mcp_stdio import McpServerSpec
from free_claude_code.application.orb.studio import bundled_skills
from free_claude_code.application.orb.toolbox import McpToolbox

HERE = Path(__file__).resolve().parent
SCENARIOS = HERE / "scenarios"


def _doctor() -> ModuleType:
    spec = importlib.util.spec_from_file_location("orb_doctor", HERE / "orb_doctor.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("orb_doctor.py is missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- the scripted model


class ScriptedModel:
    """An OpenAI-compatible LM Studio that answers from the scenario's script."""

    def __init__(
        self,
        turns: list[dict[str, Any]],
        context: int,
        model: str = "qwen3.5-4b",
        summary_chars: int = 0,
    ) -> None:
        self.summary = "Summary: the owner and JARVIS talked; details saved."
        if summary_chars:  # a long summary: makes saves bigger than one JARVIS note
            self.summary = "\n\n".join(
                f"Point {i}: " + "detail " * 40 for i in range(summary_chars // 290 + 1)
            )
        self.turns: list[dict[str, Any]] = []
        for turn in turns:
            self.turns.extend(
                [{k: v for k, v in turn.items() if k != "repeat"}]
                * int(turn.get("repeat", 1))
            )
        self.context, self.model = context, model
        self.calls = 0
        self.summaries = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v0/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": self.model,
                            "type": "llm",
                            "state": "loaded",
                            "loaded_context_length": self.context,
                        }
                    ]
                },
            )
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": self.model}]})
        self.calls += 1
        body = json.loads(request.content)
        messages = body.get("messages") or []
        if messages and "long-term memory notes" in str(messages[0].get("content", "")):
            self.summaries += 1  # the brain is saving older talk to Obsidian
            return self._reply({"content": self.summary})
        if not body.get("tools"):
            # "Answer now" (loop, time up, out of steps): no tools are offered, so the next
            # scripted tool calls are skipped and the next scripted answer is given.
            while self.turns and "text" not in self.turns[0]:
                self.turns.pop(0)
        turn = self.turns.pop(0) if self.turns else {"text": "Done."}
        return self._reply(self._message(turn))

    def _message(self, turn: dict[str, Any]) -> dict[str, Any]:
        if "tool" in turn:
            call = {
                "id": f"call_{self.calls}",
                "type": "function",
                "function": {
                    "name": turn["tool"],
                    "arguments": json.dumps(turn.get("args", {})),
                },
            }
            return {"content": "", "tool_calls": [call]}
        if "text_call" in turn:
            written = f"<tool_call>{json.dumps({'name': turn['text_call'], 'arguments': turn.get('args', {})})}</tool_call>"
            if turn.get("in", "think") == "think":
                return {
                    "content": "",
                    "reasoning_content": f"I should look this up.\n{written}",
                }
            return {"content": written}
        return {"content": str(turn.get("text", "Done."))}

    @staticmethod
    def _reply(message: dict[str, Any]) -> httpx.Response:
        return httpx.Response(
            200, json={"choices": [{"message": message, "finish_reason": "stop"}]}
        )


# ---------------------------------------------------------------- running a scenario


def start_jarvis(folder: Path, python: str, workspace: Path) -> McpToolbox:
    config = workspace.parent / "config.json"
    config.write_text(
        json.dumps(
            {
                "workspace": str(workspace),
                "data_dir": str(workspace.parent / "data"),
                # JARVIS 3.11 makes the owner's Database folder: a test one, never the real home folder
                "database_dir": str(workspace.parent / "database"),
                "permissions": {"files": True, "web_research": False},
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
    return McpToolbox([spec])


def run_scenario(
    scenario: dict[str, Any],
    folder: Path,
    python: str,
    lmstudio: str,
    out: Callable[[str], None],
) -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp) / "workspace"
        for rel, text in (scenario.get("seed") or {}).items():
            path = workspace / "JARVIS_Brain" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        toolbox = start_jarvis(folder, python, workspace)
        scripted = None
        if lmstudio:
            brain = OrbBrain(
                base_url=f"{lmstudio.rstrip('/')}/v1",
                toolbox=toolbox,
                skills=bundled_skills(),
            )
            source = f"real LM Studio at {lmstudio}"
        else:
            scripted = ScriptedModel(
                list(scenario.get("model") or []),
                int(scenario.get("context", 50_000)),
                summary_chars=int(scenario.get("summary_chars", 0)),
            )
            http = httpx.Client(transport=httpx.MockTransport(scripted.handler))
            brain = OrbBrain(
                base_url="http://lmstudio.sim/v1",
                toolbox=toolbox,
                skills=bundled_skills(),
                http=http,
                starter=lambda: False,
            )
            source = "scripted model"
        out(
            f"\n=== {scenario.get('name', 'scenario')} ({source}, JARVIS at {folder.name})"
        )
        results, used, refused, errors, reply = [], [], 0, [], ""
        try:
            pad = int(
                scenario.get("pad", 0)
            )  # make each message this long, to fill the memory
            filler = " More detail for the record: the owner explained this carefully and at length."
            for text in scenario.get("owner") or []:
                text = text + filler * max(0, (pad - len(text)) // len(filler))
                out(
                    f"> owner: {text[:160]}{' ...' if len(text) > 160 else ''} ({len(text):,} chars)"
                )
                before = len(brain.history)
                started = time.perf_counter()
                try:
                    answer = brain.ask(text)
                except Exception as exc:
                    errors.append(f"{type(exc).__name__}: {exc}")
                    out(f"  ERROR: {type(exc).__name__}: {exc}")
                    continue
                for msg in brain.history[before:]:
                    for call in msg.get("tool_calls") or []:
                        fn = call.get("function") or {}
                        out(f"  model -> {fn.get('name')} {fn.get('arguments')}")
                    if msg.get("role") == "tool":
                        content = str(msg.get("content", ""))
                        results.append(content)
                        refused += content.startswith("NOT RUN")
                        out(f"  JARVIS -> {content[:240].replace(chr(10), ' ')}")
                used += answer.tools_used
                reply = answer.text
                out(f"  reply: {answer.text[:300]}")
                out(
                    f"  [tools: {', '.join(answer.tools_used) or 'none'}; {time.perf_counter() - started:.1f}s]"
                )
            notes = (
                list((workspace / "JARVIS_Brain" / "Memory").glob("*.md"))
                if workspace.exists()
                else []
            )
            sizes = [p.stat().st_size for p in notes]
            if notes:
                out(
                    f"  Obsidian memory notes saved: {len(notes)} (largest {max(sizes):,} bytes)"
                )
            if scripted is not None:
                out(
                    f"  model calls: {scripted.calls} ({scripted.summaries} were summaries for Obsidian)"
                )
        finally:
            toolbox.close()
        return check(
            scenario.get("expect") or {},
            used,
            results,
            refused,
            errors,
            reply,
            len(notes),
            out,
        )


def check(
    expect: dict[str, Any],
    used: list[str],
    results: list[str],
    refused: int,
    errors: list[str],
    reply: str,
    notes: int,
    out: Callable[[str], None],
) -> bool:
    short = [u.split("__")[-1] for u in used]
    outcomes: list[tuple[str, bool]] = []
    if "tools_used" in expect:
        it = iter(short)
        outcomes.append(
            (
                f"used {expect['tools_used']} in order",
                all(t in it for t in expect["tools_used"]),
            )
        )
    if "reply_contains" in expect:
        outcomes.append(
            (
                f"reply contains {expect['reply_contains']!r}",
                expect["reply_contains"].casefold() in reply.casefold(),
            )
        )
    if "result_contains" in expect:
        outcomes.append(
            (
                f"a JARVIS result contains {expect['result_contains']!r}",
                any(
                    expect["result_contains"].casefold() in r.casefold()
                    for r in results
                ),
            )
        )
    if "results_in_order" in expect:
        left = iter([r.casefold() for r in results])
        outcomes.append(
            (
                f"JARVIS answered {expect['results_in_order']} in this order",
                all(
                    any(want.casefold() in r for r in left)
                    for want in expect["results_in_order"]
                ),
            )
        )
    if "refused_min" in expect:
        outcomes.append(
            (
                f"at least {expect['refused_min']} call(s) refused as loops",
                refused >= expect["refused_min"],
            )
        )
    if "notes_saved_min" in expect:
        outcomes.append(
            (
                f"at least {expect['notes_saved_min']} Obsidian note(s) saved",
                notes >= expect["notes_saved_min"],
            )
        )
    if expect.get("no_errors", True):
        outcomes.append(("no message failed", not errors))
    for label, ok in outcomes:
        out(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    return all(ok for _, ok in outcomes)


def load(names: list[str], everything: bool) -> list[dict[str, Any]]:
    files = sorted(SCENARIOS.glob("*.json")) if everything else []
    for name in names:
        path = Path(name)
        if not path.is_file():
            path = SCENARIOS / f"{name}.json"
        if not path.is_file():
            raise SystemExit(f"no scenario {name!r}; --list shows the built-in ones")
        files.append(path)
    return [json.loads(p.read_text(encoding="utf-8")) for p in files]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "scenarios", nargs="*", help="built-in scenario names or JSON files"
    )
    parser.add_argument(
        "--all", action="store_true", help="run every built-in scenario"
    )
    parser.add_argument(
        "--list", action="store_true", help="list the built-in scenarios"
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
        "--lmstudio", default="", help="use the real model at this LM Studio URL"
    )
    args = parser.parse_args(argv)
    if args.list:
        for path in sorted(SCENARIOS.glob("*.json")):
            print(
                f"{path.stem:22} {json.loads(path.read_text(encoding='utf-8')).get('name', '')}"
            )
        return 0
    scenarios = load(args.scenarios, args.all)
    if not scenarios:
        parser.error("name a scenario, or use --all / --list")
    doctor = _doctor()
    folder = doctor.find_jarvis(args.jarvis)
    if folder is None:
        raise SystemExit(
            "no JARVIS found: pass --jarvis PATH or keep a JARVIS_Update_*.zip in downloads/"
        )
    python = doctor.jarvis_python(folder, args.jarvis_python)
    passed = [run_scenario(s, folder, python, args.lmstudio, print) for s in scenarios]
    print(f"\n{sum(passed)} of {len(passed)} scenario(s) passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
