# Drop 1: speed, both apps, notes, live view, web search — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** FCC 6.15.0 and JARVIS 3.12.1. On Magnitude and LM Studio alike, the Orb:
- keeps every request's opening identical, so the model server reuses what it already read;
- frees the other app's memory when the owner switches;
- has its own tool-server list;
- hands JARVIS matching notes by itself;
- sends live pictures after the autopilot's desktop steps;
- gives JARVIS a web search skill that gathers and answers, with no tests.

**Architecture:**
- The Orb's system message becomes static. Per-message context (time, tool hints, memory, recall snippets) goes
  in a note in front of the owner's words, stored in the history exactly as sent.
- The offered tools become a kit that only grows. Per-turn removals become refusals.
- JARVIS gets `search_the_web` on light research's engine, with notes on request and never a check.

**Tech Stack:** FCC: Python 3.14, uv, ruff, ty, pytest. JARVIS: Python 3.12+, pytest (tkvenv/qtvenv).
Magnitude CLI 0.3.36 and the 2B test model for real checks.

**Spec:** `docs/superpowers/specs/2026-12-18-orb-speed-design.md` and
`docs/superpowers/specs/2026-12-18-rag-logins-live-desktop-design.md` (Parts 0, 1, 2.1, 3, 6).

## Global Constraints

- FCC: no `from __future__`, no `# ty: ignore`, `except A, B:` style; owner token for settings writes;
  local-only routes; tests first, proven failing on the old code.
- JARVIS: whole suite (`xvfb-run -a $S/tkvenv/bin/python -m pytest -q -p no:cacheprovider -n 8 tests
  --ignore=tests/test_v380_companion.py`) plus the Qt tests after every JARVIS task; version 3.12.1 in
  `server.py` (header + `jarvis_status`), `workstation.py`, `tests/test_v283.py`, `test_v285.py`, `test_v286.py`.
- Never: buy or pay, card numbers, installs. The advisor never gets pictures. Live pictures are never saved.
  The autopilot stays background-only on the web.
- Magnitude and LM Studio both keep working. Switching servers in the Orb must work in both directions.
- Commit trailer:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_017gaQRcgMdjT9MTxaa9FJ5E
  ```

## Review Focus

1. **A long chat.** Message 10's request must still start with message 1's exact system message and tools.
   Task 3 pins it with a 10-turn test.
2. **The owner's own picture with a note.** An image message gets its note inside its text part, and the stored
   history equals what was sent (Task 3).
3. **LM Studio's `mcp.json` broken or saved by Notepad with a BOM.** FCC's list still loads, and nothing is
   written over LM Studio's file (Task 1).
4. **Switching while a model is answering.** The other app is only freed after the switch is saved; failures
   never block the switch (Task 2).
5. **Auto-recall on a huge vault or a slow JARVIS.** It runs with a time limit and the message is never held
   back (Task 4).

---

### Task 1: The Orb's own tool-server list (`~/.fcc/mcp.json`)

**Files:**
- Modify: `src/free_claude_code/application/orb/toolbox.py` (`lmstudio_mcp_paths`, `McpToolbox.from_lmstudio`)
- Modify: `src/free_claude_code/application/orb/addons.py` (`_mcp_json`, `_add_to_mcp_json`)
- Test: `tests/application/orb/test_two_servers.py` (new)

**Interfaces:**
- Produces:
  - `fcc_mcp_path() -> Path`, which is `paths.config_dir_path() / "mcp.json"`.
  - `sync_mcp_lists(fcc_path: Path, lmstudio_paths: Sequence[Path]) -> Path`.
    - With no FCC list, it is created from the first readable LM Studio file, or empty.
    - With both lists, server names found only in LM Studio's file are added to FCC's.
    - It never writes LM Studio's file.
  - `McpToolbox.from_lmstudio()` keeps its name and loads `sync_mcp_lists(fcc_mcp_path(), lmstudio_mcp_paths())`.
  - `AddonManager._add_to_mcp_json` writes FCC's list, plus LM Studio's file while it exists (with the
    existing backup).

- [ ] Step 1: Write failing tests:
  - `test_first_start_copies_lmstudios_list`
  - `test_servers_added_in_lmstudio_show_up_in_the_orb`
  - `test_the_orb_keeps_jarvis_when_lmstudio_is_gone` (LM Studio's file deleted, the toolbox still lists jarvis)
  - `test_a_broken_or_bom_lmstudio_file_never_breaks_the_orbs_list`
  - `test_add_from_link_writes_both_lists_and_only_fccs_without_lmstudio`
- [ ] Step 2: Run `uv run pytest tests/application/orb/test_two_servers.py`. Expected: FAIL (`fcc_mcp_path` missing).
- [ ] Step 3: Implement as in Interfaces. The FCC list uses an atomic write (mkstemp + `os.replace`).
- [ ] Step 4: Run the new tests, plus `tests/application/orb` with `-n 4`. Expected: PASS.
- [ ] Step 5: Commit "Orb: its own tool-server list, so LM Studio can be closed or uninstalled".

### Task 2: Switching frees the other app's memory

**Files:**
- Modify: `src/free_claude_code/application/orb/servers.py` (`BrainChoice`, `clean_choice`)
- Modify: `src/free_claude_code/application/orb/studio.py` (`set_model`, `_remember`, `status`)
- Modify: `src/free_claude_code/api/orb_routes.py` (`OrbModelPayload`, `/orb/api/models`)
- Modify: `src/free_claude_code/api/orb_static/orb.html`, `orb.js` (a checkbox under Model)
- Test: `tests/application/orb/test_two_servers.py`, `tests/api/test_orb_routes.py`

**Interfaces:**
- Produces:
  - `free_other_app(server: str, run: Callable[[list[str]], object] = <hidden subprocess run>) -> bool`.
    - LM Studio: `[lms, "unload", "--all"]` using `brain.lms_command()`.
    - Magnitude: `[<magnitude cli>, "models", "stop"]`, with the CLI found as `start_magnitude` finds it.
    - Returns False when the CLI is missing. Never raises.
  - `BrainChoice.free_other: bool = True`.
  - `OrbStudio.set_model(model, server, think, free_other: bool | None = None)`. When the server changes and
    `free_other` is on, it frees the old one in a daemon thread after saving.
  - `/orb/api/model` accepts `free_other`; `/orb/api/models` returns it.

- [ ] Step 1: Write failing tests:
  - `test_switching_to_magnitude_unloads_lmstudio`
  - `test_switching_to_lmstudio_stops_magnitude`
  - `test_same_server_frees_nothing`
  - `test_switch_off_frees_nothing`
  - `test_a_missing_cli_never_blocks_the_switch`
  - `test_free_other_is_kept_after_a_restart`
  - the route test `test_model_route_reads_and_sets_free_other`
- [ ] Step 2: Run. Expected: FAIL.
- [ ] Step 3: Implement as in Interfaces. The checkbox reads "Free the other app's memory when I switch".
- [ ] Step 4: Run the orb and route tests. Expected: PASS.
- [ ] Step 5: Commit "Orb: switching between Magnitude and LM Studio frees the other's memory".

### Task 3: The same opening every request

**Files:**
- Modify: `src/free_claude_code/application/orb/brain.py` (`_system_prompt`, `_answer`, `_run_call`,
  `new_conversation`, `_load_tools`)
- Test: `tests/application/orb/test_speed_opening.py` (new)
- Update: `tests/application/orb/test_web_and_live.py` (link and own-browser tests become refusal tests)

**Interfaces:**
- Produces:
  - `OrbBrain._system_prompt() -> str`: `self.skills` and `self.tool_index` only.
  - `OrbBrain._turn_note(text: str, recall: str) -> str` returns `"(Note for JARVIS: ...)"`. It holds:
    - the time ("%A %d %B %Y, %H:%M");
    - `self.hint`;
    - on the first turn after a resume, `self.memory_note`;
    - the link line "The owner sent a link: open it with browser_open, on his screen.";
    - `recall`.

    Empty parts are left out.
  - The user message sent is `note + "\n\n" + text`, or the same in an image message's text part, and is stored
    exactly so. `self.log` keeps the owner's text.
  - `OrbBrain._kit: list[str]`. Offered tools are the kit in order, with new wanted names appended.
    `KIT_CAP = 40`. `new_conversation` keeps the kit unless it is over the cap.
  - `_load_tools` appends to the kit.
  - Link turns no longer remove background readers: `_owner_link` refusal stays.
  - `browser_open_yours` stays in the kit once offered, but `_run_call` refuses it when
    `wants_own_browser(current text)` is False: "NOT RUN: the owner didn't ask for his own browser. Open it in
    your own window with browser_open."

- [ ] Step 1: Write failing tests:
  - `test_the_system_message_never_changes_between_messages` (two turns, different time, hint and recall: same
    `messages[0]`)
  - `test_offered_tools_only_grow_in_order` (request 2's tools start with request 1's)
  - `test_ten_turns_keep_the_first_opening`
  - `test_time_hint_memory_and_recall_ride_in_the_owners_message_as_sent`
  - `test_the_chat_log_shows_only_the_owners_words`
  - `test_an_image_message_carries_the_note_in_its_text`
  - `test_new_chat_keeps_the_kit_until_the_cap`
  - `test_owners_browser_refused_when_not_asked`
  - `test_link_note_and_background_refusal_without_removing_tools`
- [ ] Step 2: Run. Expected: FAIL.
- [ ] Step 3: Implement as in Interfaces. Update the earlier removal-based tests to the refusal rule (a Ruling).
- [ ] Step 4: Run `tests/application/orb -n 4`. Expected: PASS.
- [ ] Step 5: Real measurement:
  1. Rerun `$S/speed/measure.py` with three turns on the Magnitude 2B model.
  2. Expected: turn 2 and turn 3 reuse ≥ 90% of their prompt (`timings.cache_n`).
  3. Record the before and after numbers in the ledger.
- [ ] Step 6: Commit "Orb: the same opening every request, so Magnitude and LM Studio reuse what they read".

### Task 4: Auto-recall (JARVIS uses his notes by himself)

**Files:**
- Modify: `src/free_claude_code/application/orb/brain.py` (`_recall`, used by `_turn_note`)
- Modify: `servers.py` (`BrainChoice.auto_recall`), `studio.py`, `orb_routes.py` (`GET/POST /orb/api/recall`, POST needs the owner), `orb.html`, `orb.js`
- Test: `tests/application/orb/test_auto_recall.py` (new), `tests/api/test_orb_routes.py`

**Interfaces:**
- Produces: `OrbBrain._recall(text: str) -> str`.
  - It calls `memory_recall {"query": text[:300], "limit": 3}` and `knowledge_search {"query": text[:300]}` when
    JARVIS has them.
  - It returns `"From your notes: «Title»: snippet … | «Title»: snippet …"`, at most 1,000 characters.
  - It returns "" for fewer than 3 words or small talk (`RECALL_SKIP = {"hi","hello","thanks","thank you","ok","okay","yes","no"}`), when the switch is off, and on error.
  - Each call gets a 4-second limit (`RECALL_SECONDS = 4`).
  - `BrainChoice.auto_recall: bool = True`.

- [ ] Step 1: Write failing tests:
  - `test_matching_notes_ride_with_the_message`
  - `test_small_talk_asks_nothing`
  - `test_switch_off_asks_nothing`
  - `test_older_jarvis_without_recall_still_chats`
  - `test_a_failing_or_slow_recall_never_holds_the_message` (fake sleeps 10 s and the answer still comes)
  - `test_recall_route_needs_the_owner_to_change`
- [ ] Step 2: Run. Expected: FAIL.
- [ ] Step 3: Implement. Calls run in a thread with a timeout, and a timeout gives "". The UI checkbox reads
  "Use my notes automatically".
- [ ] Step 4: Run the orb and route tests. Expected: PASS.
- [ ] Step 5: Commit "Orb: JARVIS gets matching notes with each message (auto-recall)".

### Task 5: Live view while he works (autopilot desktop steps)

**Files:**
- Modify: `src/free_claude_code/application/orb/autopilot.py` (the step loop after `_run_call`)
- Modify: `studio.py` (pass `live_frame`)
- Test: `tests/application/orb/test_autopilot_live.py` (new), `tests/application/orb/test_web_and_live.py`

**Interfaces:**
- Consumes: `LIVE_TEXT`, `LIVE_TOOL` from `brain.py`.
- Produces:
  - `Autopilot(..., live_frame: Callable[[], str | None] | None = None)`.
  - After a round that ran a `desktop_*` action and brought no picture, it appends
    `{"role":"user","content":[{"type":"text","text":LIVE_TEXT},{"type":"image_url",...}]}` when `live_frame()`
    returns a data URL.
  - The studio's `live_frame` returns None when Live view is off or the model can't see.

- [ ] Step 1: Write failing tests:
  - `test_autopilot_sees_the_screen_after_a_desktop_step`
  - `test_no_picture_after_a_non_desktop_step`
  - `test_no_picture_when_live_view_is_off`
  - `test_orb_sees_the_screen_after_a_desktop_click` (pins the Orb loop)
- [ ] Step 2: Run. Expected: FAIL (the first three).
- [ ] Step 3: Implement as in Interfaces.
- [ ] Step 4: Run `tests/application/orb -n 4`. Expected: PASS.
- [ ] Step 5: Commit "Autopilot: a fresh picture of the screen after its desktop steps (Live view)".

### Task 6: JARVIS 3.12.1 — web search skill, smaller live frames, the Orb's list

**Files (JARVIS repo):**
- Modify: `jarvis_core/light_research.py` (`run(..., save: bool = True)`, last findings kept)
- Modify: `server.py` (tools `search_the_web(question, depth='normal', save_note=False)` and
  `search_the_web_save()`, version 3.12.1)
- Modify: `jarvis_core/tool_finder.py`, `jarvis_core/tool_groups.py`, `jarvis_skills/web_search.md` (new),
  `LM_STUDIO_SYSTEM_PROMPT.txt`
- Modify: `jarvis_core/desktop.py` (`live_frame`: thumbnail `(896, 560)`)
- Modify: `update_jarvis.py` and `jarvis_setup.py` (add JARVIS to `~/.fcc/mcp.json` when it has no JARVIS
  entry)
- Modify: `workstation.py`, `tests/test_v283.py`, `test_v285.py`, `test_v286.py` (3.12.1), `CHANGELOG.md`,
  `README.md`
- Test: `tests/test_v3121_web_search.py` (new)

**Interfaces:**
- Produces:
  - `search_the_web` returns `{'question','depth','findings':[{'title','url','passage'}],'saved_note': str|None,'next'}`.
    - It never runs a check, even when the words "test" or "quiz" appear in the question.
  - `depth`: quick → low, normal → medium, deep → high.
  - `search_the_web_save()` saves the last findings as `Knowledge/<title>.md`.
- Consumed by FCC (Task 7): the tool names `search_the_web` and `search_the_web_save`.

- [ ] Step 1: Write failing tests:
  - `test_search_gathers_without_note_or_check`
  - `test_save_note_writes_a_knowledge_note_with_sources`
  - `test_save_last_saves_without_searching_again`
  - `test_quiz_words_never_start_a_check`
  - `test_depth_maps_to_levels`
  - `test_finder_points_look_up_at_search_the_web`
  - `test_live_frame_is_at_most_896_wide`
  - `test_setup_adds_jarvis_to_the_orbs_list_once`
  - the version pins
- [ ] Step 2: Run them. Expected: FAIL.
- [ ] Step 3: Implement as in Interfaces.
- [ ] Step 4: Run the whole suite and the Qt tests. Expected: all pass.
- [ ] Step 5: Commit in the JARVIS repo.

### Task 7: The Orb's guide, the doctor, and the search guard

**Files:**
- Modify: `src/free_claude_code/application/orb/skills/06_mouse_and_search.md` (web search section)
- Modify: `scripts/diag/orb_doctor.py` (in the Magnitude chat check, a second message reports reuse; a drafter
  line from `magnitude models show <id> --json` when the CLI exists)
- Modify: `.claude/skills/orb-doctor/SKILL.md`
- Test: `tests/application/orb/test_database_pictures_and_rules.py`, `tests/scripts/test_orb_diag.py`

**Interfaces:**
- Consumes: Task 6's tool names.
- Produces:
  - The guide names `search_the_web` ("gathers and answers; save_note when asked or worth keeping; never tests").
  - `doctor.magnitude()` adds `magnitude/reuse` (ok when ≥ 50% of the second request was reused) and
    `magnitude/drafter` (ok or warn, with the exact command).

- [ ] Step 1: Write failing tests:
  - `test_the_orb_guides_name_web_search`
  - `test_doctor_reports_reuse_from_timings`
  - `test_doctor_reports_the_drafter_and_how_to_turn_it_on`
- [ ] Step 2: Run. Expected: FAIL.
- [ ] Step 3: Implement as in Interfaces.
- [ ] Step 4: Run `tests/scripts/test_orb_diag.py` and `tests/application/orb -n 4`. Expected: PASS.
- [ ] Step 5: Commit.

### Task 8: Release FCC 6.15.0 + JARVIS 3.12.1, real checks, downloads

**Files:** `pyproject.toml`, `uv.lock` (6.15.0), `scripts/orb/README.txt` ("New in 6.15"),
`downloads/JARVIS_Update_3_12_1.zip` (replaces 3_12_0), `downloads/FCC_Orb_Update.zip`, `downloads/README.md`.

- [ ] Step 1: Bump the versions. Build the zips per the jarvis-release skill.
- [ ] Step 2: Run `./scripts/ci.sh --skip playwright`. Expected: exit 0.
- [ ] Step 3: Doctor (`--jarvis-python`, `--magnitude ... --chat`): 0 failures, JARVIS 3.12.1 live.
  Then `orb_sim.py --all`: all pass.
- [ ] Step 4: Real checks on Magnitude with JARVIS 3.12.1 from the zip:
  1. Speed before and after (cache reuse).
  2. Auto-recall quotes a test note.
  3. `search_the_web` answers with sources and no note. "save that" writes one.
  4. Switching LM Studio and Magnitude frees memory (fake `lms`; the real `magnitude models stop`).
- [ ] Step 5: Commit, push, then send both zips (SendUserFile) and the cmd lines.
