---
name: orb-sim
description: Use when reproducing something JARVIS did in the owner's Orb chat (wrong tool, a loop, stopped halfway, a tool call written as text, memory not saved, a refused tool), when checking a change to FCC's brain, autopilot or a JARVIS tool end to end, or when trying the owner's real LM Studio model against JARVIS's tools.
---

# Orb simulator: run the real brain with the real JARVIS tools

## Overview
`scripts/diag/orb_sim.py` runs FCC's real `OrbBrain` (loop guards, search guard, memory saving, text
tool calls) against the real JARVIS MCP server, and prints every step: what the model called, what
JARVIS answered, what was refused, what was saved to Obsidian. The model is **scripted** (exact,
repeatable, no GPU) or the **real LM Studio** (`--lmstudio URL`, on the owner's PC). JARVIS always
runs with a throwaway config in a temporary folder, so no real notes are touched.

Unit tests with fakes prove the code; this proves the parts work together. Use both.

## Quick reference
```bash
uv run python scripts/diag/orb_sim.py --list                                   # built-in scenarios
uv run python scripts/diag/orb_sim.py --all --jarvis-python "$JPY/bin/python"
uv run python scripts/diag/orb_sim.py search_loop long_memory --jarvis-python "$JPY/bin/python"
uv run python scripts/diag/orb_sim.py my_case.json --jarvis-python "$JPY/bin/python"
uv run python scripts/diag/orb_sim.py status --lmstudio http://127.0.0.1:1234  # real model (owner's PC)
uv run python scripts/diag/orb_sim.py status --lmstudio http://127.0.0.1:10100/inference  # real Magnitude
```
A JARVIS Python is made as in the `orb-doctor` skill. Exit code 1 when any expectation fails.

## Scenario file
```json
{
  "name": "Owner asked for coyote time; he wrote the call in Think and stopped",
  "context": 50000,
  "pad": 0,
  "summary_chars": 0,
  "seed": {"Knowledge Inbox/coyote.md": "# Coyote time\nA jump grace period."},
  "owner": ["search my knowledge for coyote time"],
  "model": [
    {"text_call": "knowledge_search", "args": {"query": "coyote time"}, "in": "think"},
    {"text": "Coyote time is a jump grace period."}
  ],
  "expect": {"tools_used": ["knowledge_search"], "result_contains": "coyote"}
}
```
- `model` turns: `{"tool", "args"}` a proper call; `{"text_call", "args", "in": "think"|"content"}` a call
  written as text; `{"text"}` an answer; add `"repeat": N` to any turn. Script exhausted: "Done.".
- When the brain asks for "answer now" (no tools offered: loop, time up, out of steps), the scripted
  model skips the remaining tool turns and gives the next `text`. Summary requests for Obsidian get a
  summary of `summary_chars` (use 40000 to force saves bigger than one JARVIS note).
- `pad` lengthens every owner message; with a small `context` (16000) it forces memory saves.
- `seed` writes files under the throwaway `JARVIS_Brain/` before the chat starts.
- `expect`: `tools_used` (in order, subset), `reply_contains`, `result_contains`, `results_in_order`
  (JARVIS's answers, e.g. asked first, then deleted), `refused_min`
  (calls answered "NOT RUN"), `notes_saved_min` (files in `JARVIS_Brain/Memory`), `no_errors` (default true).

## Turning an owner's report into a scenario
1. Copy their message(s) into `owner`, word for word.
2. Script the model doing what they saw (the screenshot's tool calls, the text it wrote).
3. Put the behaviour they WANTED in `expect`, then run it: it should FAIL on the current code.
4. Fix the code, run it again until it passes, and save the file in `scripts/diag/scenarios/` so it
   stays a regression check. Also add a fast unit test (see `orb-testgen`).

## Limits
- A scripted model proves the plumbing, not the model's judgement. For judgement use `--lmstudio`
  on the owner's PC, or describe a check they can run (the doctor's `--chat`, the Orb's self-test prompt).
- Tools that need Windows, a screen, the internet or the owner's apps refuse or fail in the cloud:
  script the model around them or assert on the refusal text.
- `web_research` is off in the simulator's config so nothing goes online by accident.
