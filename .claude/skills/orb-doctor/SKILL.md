---
name: orb-doctor
description: Use when the owner's JARVIS Orb (FCC), the JARVIS MCP server, LM Studio or Magnitude misbehaves - errors, wrong version after an update, tools missing or never called, loops, memory not saved to Obsidian, the Library or JARVIS's browser not working, confusing LM Studio logs - or before shipping an Orb or JARVIS update.
---

# Orb doctor: diagnose FCC + JARVIS + LM Studio

## Overview
Three parts talk to each other: **FCC's Orb** (`src/free_claude_code/application/orb/`, the chat the
owner uses), **JARVIS** (a separate Python 3.12 MCP server, shipped as `downloads/JARVIS_Update_*.zip`),
and **LM Studio** (qwen3.5-4b, 50K context, on the owner's Windows PC). Most "JARVIS is broken" reports
are a mismatch *between* parts. Run the doctor first; read code second.

## Quick reference
| Goal | Command (from the FCC folder) |
|---|---|
| Check FCC + newest packaged JARVIS (starts the real server) | `uv run python scripts/diag/orb_doctor.py --jarvis-python <py>` |
| Same, machine-readable | add `--json` |
| A JARVIS folder instead of the zip | `--jarvis PATH` |
| Static checks only (no JARVIS packages needed) | `--skip-live` |
| LM Studio on the owner's PC (memory loaded, tool calling) | `--lmstudio http://127.0.0.1:1234 --chat` |
| Magnitude on the owner's PC (the Orb's pick, context, tools/pictures/thinking switch, drafter, a tool call, reuse of a second message) | `--magnitude http://127.0.0.1:10100 --chat` |
| Reproduce a chat step by step | the `orb-sim` skill |

`<py>` is a Python that can import JARVIS. In a fresh cloud session make one in your scratchpad
(4 packages are enough for the server to start; use Python 3.12-3.13, `mcp` 2.x breaks JARVIS):
```bash
JPY="$SCRATCH/jarvis-py" && python3 -m venv "$JPY" && "$JPY/bin/pip" -q install "mcp>=1.29,<2" requests beautifulsoup4 pillow pytest
```
(`$SCRATCH` = your scratchpad folder.) Then pass `--jarvis-python "$JPY/bin/python"`.
To work ON JARVIS: unzip the newest `downloads/JARVIS_Update_*.zip` into the scratchpad, `git init` and
commit it as the baseline, edit there, and ship with the `jarvis-release` skill.

## What each check means
- **fcc/version, imports, assets**: the Orb's code and page load (assets also run `node --check`).
- **fcc/python**: FCC requires Python 3.14. `except A, B:` without brackets is the 3.14 style ruff
  writes on purpose (PEP 758); it is not a bug while `requires-python` is `>=3.14`.
- **jarvis/version**: server.py (2 places), workstation.py and CHANGELOG must agree.
- **jarvis/helper-names**: every tool `tool_groups.py` / `tool_finder.py` point the small model to exists.
- **link/fcc-asks-jarvis**: every JARVIS tool name FCC's code asks for (`.has("x")`, `_tool("x")`,
  `_jarvis("x")`, `ALWAYS_TOOL_PATTERNS`...) exists in JARVIS. A miss means a renamed or dead tool.
- **jarvis/live**: the real server starts (throwaway config, temp folder), lists tools over MCP and
  answers `jarvis_status`. A failure prints the command to run by hand to see the traceback.
- **lmstudio/context**: the LOADED context. Under 8K fails (tools cannot fit); under 32K warns.
- **lmstudio/chat**: whether the model calls tools natively, writes them as text (FCC still runs
  those), or skips them.
- **magnitude/***: Magnitude (docs.magnitude.dev) serves at `http://127.0.0.1:10100/inference/v1`.
  `orb-pick` compares the Orb's saved pick (`~/.fcc/orb_brain.json`: server, model, think, in_use; JARVIS
  3.11.1+ reads it too) with Magnitude's list; `context` warns under 32K (`magnitude models context ID 64k`);
  `abilities` fails a model without tools. Magnitude keeps ONE model loaded: asking for another unloads it.
  Its model list says context_length, input_modalities and whether `reasoning_effort` works; it does not
  say which model is loaded. Qwen 3.5 ignores `/no_think`: the Orb sends `reasoning_effort: "none"` for
  nudges, memory summaries and simple messages (the Thinking choice in the Orb's settings).
- **magnitude/reuse** (with `--chat`, FCC 6.15): a second request on top of the first (the model's reply and the
  tool's answer, as the Orb sends within a turn) must reuse at least half of it (`timings.cache_n`). Qwen 3.5 is
  a hybrid model: ANY change before the end (the tool list, the system message) makes it reread everything after
  it, the whole chat included. So the Orb keeps the system message and the offered tools the same from message
  to message; the time, hints, memory and auto-recall notes ride in a note at the start of the owner's message.
  Low reuse in a real chat: compare two requests' `messages[0]` and `tools` (orb-sim) before blaming Magnitude.
- **magnitude/drafter**: from `magnitude models show ID --json` (`model.drafterChoice._tag`, `drafterWithheld`,
  `drafterPending`, `drafterCandidates`). Off: `magnitude models drafter "ID" auto`. Withheld: not enough free
  memory (close LM Studio). Auto with no candidates: nothing to turn on for that model.

## Known failure signatures (symptom -> cause -> where)
| Owner sees | Cause | Where to look / fix |
|---|---|---|
| "Processing request of type ListToolsRequest" in LM Studio's log | normal MCP INFO logging on stderr, not an error | nothing; JARVIS's FastMCP log level is WARNING |
| Memory never saved before the limit | context read as the model's max (262K) instead of loaded (50K) | `brain.py` `list_models` must use `loaded_context_length` of a `state == loaded` model |
| Long chat "saved" but missing from Obsidian | JARVIS `memory_offload` refuses notes >= 15,000 chars | `brain.py` `split_for_offload` / `_offload` must split, never cut |
| He wrote `<tool_call>...` and stopped | qwen writes calls inside Think | `brain.py` `text_tool_calls` (chat) and the autopilot both must run them |
| Searches for 30 minutes | blocked/garbage engines + repeated searches | `search_refusal` (one guard for chat and autopilot); JARVIS `research.relevant` |
| 5-step job stops reporting halfway | ran out of steps, told "you are looping" | `EFFORT[...]["rounds"]` and `OUT_OF_STEPS` in `brain.py` |
| Studying pauses after his own click | Windows counts his input as the owner's | autopilot `_own_input_at` / `_only_my_input` |
| Library says "Open the Library from JARVIS" | key missing or changed (several JARVIS starting) | JARVIS `library_site.py` `key` (exclusive create) |
| Random crash while saving under load | shared temp file name between writers | JARVIS `atomic.write_atomic` for every save |
| Update "did nothing" | ran START_JARVIS from Downloads, or old Orb | START_JARVIS shows version + folder; Orb title is "JARVIS Orb" |
| Windows blocked a .bat | Smart App Control / mark of the web | tell the owner to Unblock in Properties or use curl; never to turn SAC off |
| A link he sent was "looked up" instead of opened, or he never scrolls | JARVIS older than 3.12 (no `browser_open`/`browser_scroll`) | `jarvis_status` version; JARVIS 3.12 `browser_*` tools work HIS window (public https only); a link adds them to the offered tools (`LINK_TOOLS` in `brain.py`) |
| "ask the owner first" for Send/Post/Sign in although he said yes | the yes was not a plain yes to a question that named the button | FCC `owner_words.approves_risky` (yes at the start, no "no/wait/don't", last reply asked with '?'); the grant lasts the owner's turn only (`_grant_owner`) |
| He refuses Buy/Pay/Donate/Checkout even when told | the owner's rule (2026-12-17), never a bug | JARVIS `owner_rules.NEVER_WORDS` (his window, and since 3.12.3 clicks and Enter in every app) / `jarvis_browser.MONEY_PATH`; do not loosen |
| "On ikea.com JARVIS only reads", also after "you can use this website" | the owner's rule (2026-12-22); his word is heard only by the Orb, for one chat, and "this website" is exactly one | what he may use now: the Orb's words `website_words.py` (`website_words(text, last reply)`), `chat_sites.py`; JARVIS `web_rules.may_use`; for always `web_sites` in `~/.fcc/orb_brain.json` (gear: "Websites he may always use"). JARVIS < 3.14 or Orb < 6.17: update both |
| He only looks and scrolls in the owner's own browser | Windows UI Automation (pywinauto) is not in JARVIS's `.venv`: Windows doesn't say what is under the mouse | START_JARVIS.bat, 9, 1; then START_JARVIS.bat, 4 (TEST BROWSER), whose last part checks it; JARVIS `owner_browser.py` |
| The owner says yes, and JARVIS is refused again ("ask the owner first") | his yes belonged to no question the Orb knows, or JARVIS is older than 3.14 and sends no question | JARVIS sends the question with the refusal (`ask_the_owner`: `policy.AskOwner`, `server.refusal`); the Orb puts it under the answer and hears the yes: `ask_first.py`, `owner_words.approves_risky` |
| "The owner's browser is his right now" | "JARVIS may use my browser" off, or JARVIS started without FCC's key | Orb gear switch (`/orb/api/web`, owner token); key `~/.fcc/orb_grant.key` read by JARVIS (`JARVIS_ORB_KEY_FILE`) |
| He doesn't see the screen / no red Live light | Live view off, a model without pictures, or JARVIS < 3.12 (`desktop_screen_live`) | Orb gear or gold orb right-click (`/orb/api/live_view`); `brain._live_look`; a password manager in front sends no picture |
| He says a deleted or finished study is "running at step N" | his step notes ("Steps on his own <run id>") read as memories (JARVIS < 3.12.3) | JARVIS `memory_vault` `STEP_TITLES`, `set_aside._forget_steps`; what a new chat gets: `memory_resume` and the brain's `_studies_now` |
| The Activity feed holds one line again and again | FCC asks JARVIS on a timer, and JARVIS posts every call | JARVIS `server.py` `feed_line` (silent when the Orb runs him); `autopilot.step`, `ASIDE_READ_SECONDS` |
| JARVIS does not use a skill the owner gave him | it is off, has a problem, or his words are not in its "when" line | JARVIS Custom Files > Skills > "Try it" with his exact words; JARVIS `my_skills.py` `fits` (sure = its name, or words it has in quotes); FCC `brain._his_steps` puts a sure one's steps in the message, and "Used: your skill X" stands under the answer |
| The JARVIS Custom Files icon is missing or does nothing | PySide6 is not in JARVIS's `.venv` (he answered n), or the JARVIS folder moved | `START_CUSTOM_FILES.bat` installs it and shows errors; icons: JARVIS `app_shortcuts.py` (updater and Set up); app errors: `custom_files_errors.log` in JARVIS's data folder |
| A labelled file is not found | labels are in `JARVIS Database/.jarvis-labels.json`, the words in a file come from the reader, and only one JARVIS process reads | JARVIS `labels.py`, `database.py` (`index_now` wakes the reader within seconds) |

## Common mistakes
- Diagnosing from FCC alone: half the bugs are JARVIS-side or name drift. Always pass a JARVIS.
- Trusting "tests pass": the doctor's live check and `orb-sim` catch what unit tests with fakes miss.
- Checking the Orb's window on another port without `"fcc_url": "http://127.0.0.1:<port>"` in JARVIS's config: he
  reports to 8082, so his cards and "Used ..." lines never reach the window you look at (this hid a feed bug in 6.15.1).
- Reading the Activity feed as the model's doing. Lines at even distances (every 30 s) are a timer in FCC calling
  JARVIS. What the model called is in the chat ("Used: ...") and in the "Thinking... used ..." line.
- Fixing from a screenshot before replaying it. Make the same studies, press the same buttons, and compare every part
  of the picture (list, cards, feed, reply) with what you get.
- Changing the owner's rules to make a check pass: advice-only AI helpers, owner token for installs and
  settings, autopilot never installs, protected apps and password boxes are never touched.
