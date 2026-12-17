# JARVIS on the web + Live view: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** JARVIS opens and uses websites the owner sends or asks for (his own window by default, the owner's
browser when it fits), scrolls everywhere, and sees the screen live; everything on by default.

**Architecture:** JARVIS (MCP server) extends its 3.10 browser window (Playwright over CDP) with numbered page
items, scroll, click, type, keys and a picture after every action, and gains two owner-only permissions
(use the owner's browser; press a risky button) held in memory with an expiry. The FCC Orb grants those
permissions from the owner's own turn (never from the model, never in the autopilot) and attaches a fresh
whole-screen picture each step when the screen changed (Live view), using a new JARVIS tool.

**Tech Stack:** JARVIS: Python 3.12, FastMCP 1.x (`mcp>=1.29,<2`), Playwright (sync, `connect_over_cdp`),
Pillow. FCC: Python 3.14, httpx, FastAPI, plain JS (orb.js).

**Spec:** `docs/superpowers/specs/2026-12-17-jarvis-web-and-live-view-design.md`

## Global Constraints

- Versions: JARVIS **3.12.0** (server.py header + `jarvis_status`, workstation.py `VERSION`, version pins in
  tests v283/v285/v286), FCC **6.14.0** (pyproject.toml + uv.lock).
- Defaults: Live view **on**, owner's browser **on**; both switchable in the Orb and kept in
  `~/.fcc/orb_brain.json` (keys `live_view`, `owner_browser`).
- JARVIS never types into password or card fields; pictures never saved to disk, never sent to online helpers.
- NEVER words (pressed by nobody but the owner, no yes unlocks them; the owner: "He can't buy or pay"):
  buy, pay, purchase, checkout, check out, place order, order now, donate, transfer, install, download.
- ASK words (pressed only after the owner's yes in the chat): send, post, publish, tweet, reply, comment,
  share, delete, subscribe, sign in, log in, login, sign up, register, upload.
- Both lists apply to buttons, links and Enter in a form.
- His window only opens web pages: https public addresses (http upgraded), plus the JARVIS Library; never
  file:, chrome:, private network addresses; downloads denied.
- Pictures: JPEG, at most 1280 px wide, quality 60. Live view sends one only when the screen changed.
- The autopilot (working alone) never uses his window, the owner's browser, Live view or the grants.
- FCC: no `from __future__`, no `# ty: ignore`, ruff PERF; `except A, B:` style; CI `./scripts/ci.sh --skip playwright`.
- JARVIS tests: `xvfb-run -a $S/tkvenv/bin/python -m pytest -q -p no:cacheprovider -n 8 tests --ignore=tests/test_v380_companion.py`
  and `QT_QPA_PLATFORM=offscreen $S/qtvenv/bin/python -m pytest tests/test_v380_companion.py`.
- Every new test file is proven to fail on the old code (git stash the source change, run, restore).

## Review Focus

1. A page with 0 usable items, or thousands (an infinite feed): the item list stays at most 40 and the
   click/type numbers stay valid only for the page they came from (a stale number after navigation is refused,
   not clicked elsewhere). Test in Task 2.
2. Pressing Enter in a checkout or sign-in form bypasses the risky-button check: Enter in a form whose submit
   control is risky is refused without the owner's yes. Test in Task 2.
3. The owner's "yes" arriving for something else ("yes, open YouTube") must not unlock buying: the yes counts
   only when JARVIS's previous answer asked about a risky action. Test in Task 7.
4. Live view with a model that can't see pictures, or JARVIS 3.11 without the new tool: no errors, no
   pictures, chat works as before. Test in Task 8.
5. The owner says "stop" or the answer fails mid-way: the grants are revoked anyway (finally). Test in Task 7.

---

## JARVIS 3.12.0 (repo: `$S/work/JARVIS_Clean_v3_0`)

### Task 1: Page items and a picture for every page (his window)

**Files:**
- Modify: `jarvis_core/jarvis_browser.py` (`_snapshot`, new `_ITEMS_JS`, new `look`, new `_picture`)
- Test: `tests/test_v3120_web.py` (new; reuses `FakePage`/`FakePlaywright` from `tests/test_v3100_library.py`,
  extended with `screenshot()`, items from `evaluate`, and `keyboard`/`mouse` recorders)

**Interfaces:**
- Produces: `JarvisBrowser.look() -> dict`; every action result dict has keys
  `title, url, in_view (str, the text now visible), items (list[str] like "7. [button] Search"), next`,
  plus `picture: bytes` (JPEG) which the server turns into an MCP `Image`.
- Items JS marks each item `data-jarvis-n="<n>"` and records `page_key` (url + navigation counter) in
  `data_dir/jarvis_browser_items.json` so later steps can refuse a stale number.

- [ ] **Step 1: Write failing tests** `test_items_list_links_buttons_and_fields_numbered`,
  `test_items_are_capped_at_40`, `test_every_page_comes_with_a_small_picture` (picture is JPEG bytes, width <= 1280),
  `test_look_needs_no_navigation`.
- [ ] **Step 2: Run** `python -m pytest -q tests/test_v3120_web.py` → FAIL (no `look`, no items).
- [ ] **Step 3: Implement** items JS (visible-in-viewport first: `a[href]`, `button`, `input` except hidden/file,
  `textarea`, `select`, `[role=button|link|tab|menuitem|checkbox|radio|switch|option]`, `[contenteditable=true]`;
  label from aria-label, innerText, placeholder, title, value; kind link/button/field/select/other),
  `_picture(page)` via CDP `Page.captureScreenshot` (jpeg, quality 60) then Pillow downscale to 1280 px wide,
  `look()`.
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** "3.12: numbered page items and a picture of his window".

### Task 2: Scroll, click, type, keys and back, with the safety rules

**Files:**
- Modify: `jarvis_core/jarvis_browser.py` (new `scroll`, `click_item`, `type_into`, `press`, `RISKY`, `is_risky`,
  `secret_field`; `click` keeps working for old link numbers)
- Test: `tests/test_v3120_web.py`

**Interfaces:**
- Consumes: Task 1 items file; `OwnerGrants` from Task 3 (`risky_ok() -> bool`), passed to the constructor as
  `grants=None` (None = never approved).
- Produces: `scroll(direction='down', pages=1, to_text='') -> dict` (direction in down/up/top/bottom; pages 1-10),
  `click_item(number) -> dict`, `type_into(number, text, enter=False) -> dict` (text <= 2000 chars),
  `press(key) -> dict` (Enter, Escape, Tab, PageDown, PageUp, ArrowDown, ArrowUp, Home, End),
  `back() -> dict` (existing). Refusals raise `PolicyError` with a plain sentence.

- [ ] **Step 1: Write failing tests:** `test_scroll_moves_the_page_and_shows_what_is_now_in_view`,
  `test_scroll_to_text`, `test_click_a_button_by_number`, `test_type_in_a_search_box_and_press_enter`,
  `test_a_stale_number_from_another_page_is_refused`,
  `test_ask_buttons_need_the_owners_yes` (each ASK word refused with "ask the owner"; allowed when
  `grants.risky_ok()`), `test_money_buttons_are_never_pressed_even_with_a_yes` (every NEVER word refused
  while `grants.risky_ok()` is True), `test_enter_in_a_risky_form_needs_the_owners_yes` (and never in a
  checkout or payment form),
  `test_password_and_card_fields_are_never_typed_into` (type=password, autocomplete cc-number/cc-csc/current-password,
  names card/cvv/cvc/security code/iban/password), `test_private_and_file_addresses_are_refused`,
  plus generated `test_item_labels_never_crash_the_risk_check` (300 seeds, junk labels).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the methods; scroll by `window.scrollBy(0, innerHeight*0.9*pages)` (or top/bottom,
  or find text and `scrollIntoView`); click via the `data-jarvis-n` element (`locator.click(timeout=8000)`);
  type via `locator.fill` then optional Enter; after each action wait for load (`domcontentloaded`, 15 s)
  and return a fresh snapshot with picture. `_check(page.url)` after every navigation.
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** "3.12: scroll, click, type and keys in his window; risky
  buttons need the owner's yes; never passwords or cards".

### Task 3: The owner's permissions and the owner's browser

**Files:**
- Create: `jarvis_core/owner_grants.py`
- Modify: `jarvis_core/desktop.py` (`browsers_are_owners(settings)` → `browser_locked(settings, grants)`; checks
  in `_active_allowed`, `activate`, `launch`)
- Test: `tests/test_v3120_web.py`

**Interfaces:**
- Produces: `class OwnerGrants(clock=time.monotonic)`: `grant(browser_seconds: int, risky_seconds: int) -> dict`
  (0 revokes; each capped at 1800), `browser_ok() -> bool`, `risky_ok() -> bool`.
  `browser_locked(settings, grants) -> bool` = `web_background_only` is on AND not `grants.browser_ok()`.
  `Desktop(..., grants=None)`.
- [ ] **Step 1: Write failing tests:** `test_grants_expire_and_zero_revokes`, `test_the_owners_browser_is_locked_without_a_grant`,
  `test_with_a_grant_the_owners_browser_can_be_used` (fake desktop backend from earlier tests:
  `tests/test_v3101_protection.py` patterns), `test_web_background_only_off_means_always_allowed`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** "3.12: the owner's permissions (his browser, risky buttons) held in memory with an expiry".

### Task 4: Live frames

**Files:**
- Modify: `jarvis_core/desktop.py` (new `live_frame(force=False) -> dict`)
- Test: `tests/test_v3120_web.py`

**Interfaces:**
- Produces: `live_frame(force=False)` → `{'changed': bool, 'image': bytes | None, 'change': float}`; keeps its own
  last live preview (separate from `_capture`'s); "changed" = more than 2% of a 96x60 grey thumbnail differs by
  more than 18, or `force`, or no earlier frame. Same permission and protected-app rules as `_capture`.
- [ ] **Step 1: Write failing tests:** `test_first_live_frame_is_sent`, `test_an_unchanged_screen_sends_nothing`,
  `test_a_changed_screen_sends_a_new_picture`, `test_force_sends_anyway`, `test_protected_app_in_front_sends_nothing`.
- [ ] **Step 2-4: Run → FAIL, implement, run → PASS. Step 5: Commit** "3.12: live frames (only when the screen changed)".

### Task 5: Tools, finder, skills, version

**Files:**
- Modify: `server.py` (tools below; `desktop`/`JarvisBrowser` built with one shared `OwnerGrants`; version 3.12.0),
  `jarvis_core/tool_groups.py` (group `web` gets the browser tools), `jarvis_core/tool_finder.py` ("open this link",
  "go on the web", "scroll", "type in the box", "click the button" → browser tools; "scroll" in other apps →
  `desktop_scroll_image`), `jarvis_skills/mouse_and_search.md`, `LM_STUDIO_SYSTEM_PROMPT.txt`, `README.md`,
  `CHANGELOG.md`, `workstation.py`, `tests/test_v283.py`, `tests/test_v285.py`, `tests/test_v286.py`,
  `tests/test_v3110_database_godot.py` (GONE list: drop the re-added names, keep the rest)
- Test: `tests/test_v3120_web.py`

**Interfaces (MCP tools; each browser tool returns `[json_text, Image]`):**
`browser_open(address_or_search, engine='google')`, `browser_read(part=1)`, `browser_scroll(direction='down', pages=1, to_text='')`,
`browser_click(number)`, `browser_type(number, text, enter=False)`, `browser_key(key)`, `browser_back()`,
`browser_look()`, `browser_open_yours(address)` (the owner's default browser; needs `browser_ok()`),
`desktop_screen_live(force=False)` (returns `Image` when changed, else `{"changed": false}` text),
`orb_owner_grants(browser_seconds=0, risky_seconds=0)` (for the Orb; its description says the model must never call it).

- [ ] **Step 1: Write failing tests:** `test_the_new_tools_are_registered`, `test_tool_finder_points_scroll_and_links_at_the_browser_tools`,
  `test_skill_text_says_his_window_first_and_asks_before_risky`.
- [ ] **Step 2-4: Run → FAIL, implement, run → PASS.**
- [ ] **Step 5: Real check:** a script in `$S` launches the pre-installed Chromium (`/opt/pw-browsers/chromium`) with
  `--remote-debugging-port`, points `JarvisBrowser` at it, opens a public page, scrolls, types into a search box,
  clicks a result; pictures come back. Record the output.
- [ ] **Step 6: Full JARVIS suite + Qt tests → all pass. Commit** "3.12.0: JARVIS opens and uses websites ...".

### Task 6: Gold orb Live view switch

**Files:**
- Modify: `jarvis_companion/app.py` (context menu item "Live view: on/off", red dot in the orb while on),
  `jarvis_companion/talk.py` (`web_settings(**changes) -> dict` via `/orb/api/web`)
- Test: `tests/test_v380_companion.py` (Qt, offscreen)

- [ ] **Steps:** failing test `test_live_view_switch_calls_fcc` → implement → pass → commit.

## FCC 6.14.0 (repo: `/home/user/free-claude-code`)

### Task 7: The owner's permissions from the owner's turn

**Files:**
- Create: `src/free_claude_code/application/orb/owner_words.py`
- Modify: `application/orb/brain.py` (turn start/end grants; `orb_owner_grants` never offered, refused if called),
  `application/orb/servers.py` (`BrainChoice.live_view: bool = True`, `owner_browser: bool = True`, cleaned in
  `clean_choice`), `application/orb/studio.py` (`set_web(live_view=None, owner_browser=None)`, restored at start),
  `application/orb/autopilot.py` (`BLOCKED_WHILE_ALONE` += `browser_`, `desktop_screen_live`, `orb_owner_grants`)
- Test: `tests/application/orb/test_web_and_live.py`

**Interfaces:**
- Produces: `approves_risky(owner_text: str, last_reply: str) -> bool` (owner text starts with a yes word and has
  no no/don't/not/stop; JARVIS's previous answer named a risky word and asked a question);
  `OrbBrain.owner_browser: bool = True`, `OrbBrain.live_view: bool = True`;
  grants call `toolbox.call(<orb_owner_grants>, {"browser_seconds": 1800 if owner_browser else 0, "risky_seconds": 600 if yes else 0})`
  at turn start and `{0, 0}` in `finally`.
- [ ] **Step 1: Write failing tests:** `test_grants_are_given_for_the_owners_turn_and_taken_back`,
  `test_grants_are_taken_back_when_the_answer_fails`, `test_the_model_can_never_call_the_grant_tool`,
  `test_owner_browser_switch_off_means_no_browser_grant`, generated `test_only_a_yes_to_a_risky_question_unlocks_risky`
  (400 seeds: yes/no phrasings x previous answers with/without risky words and questions),
  `test_the_autopilot_never_gets_the_browser_or_live_tools`, `test_web_switches_are_kept_after_a_restart`,
  `test_an_older_jarvis_without_the_grant_tool_still_chats`.
- [ ] **Step 2-4: Run → FAIL, implement, run → PASS. Step 5: Commit.**

### Task 8: Live view in the brain

**Files:**
- Modify: `application/orb/brain.py` (`_live_look(force: bool) -> None` adds a screen message with
  `desktop_screen_live`'s picture; called at turn start (force when no picture is in the conversation) and after
  each tool round; skipped when `live_view` is off, the owner attached pictures, `vision is False`, or the tool
  is missing; text `LIVE_TEXT = "Your live view of the owner's screen now. Use it to see what is happening; don't describe it unless asked."`)
- Test: `tests/application/orb/test_web_and_live.py`

- [ ] **Step 1: Write failing tests:** `test_live_view_sends_a_picture_with_the_owners_message`,
  `test_live_view_sends_a_new_picture_after_a_step_only_when_the_screen_changed`,
  `test_live_view_off_sends_none`, `test_live_view_never_reaches_the_advisor`,
  `test_a_model_that_cannot_see_gets_no_live_pictures`, `test_only_the_newest_live_picture_stays`.
- [ ] **Step 2-4: Run → FAIL, implement, run → PASS. Step 5: Commit.**

### Task 9: The Orb's switches and the release

**Files:**
- Modify: `api/orb_routes.py` (`GET/POST /orb/api/web` with `{live_view?: bool, owner_browser?: bool}`, owner
  token required for POST like other settings; status adds both), `api/orb_static/orb.html` + `orb.js` (two
  switches in the settings panel; red dot "Live" in the chat header while on), `scripts/orb/README.txt`
  ("New in 6.14"), `pyproject.toml` + `uv.lock` 6.14.0, `.claude/skills/orb-doctor/SKILL.md` (new tools),
  `downloads/` (JARVIS_Update_3_12_0.zip replaces 3_11_1; FCC_Orb_Update.zip rebuilt; README.md)
- Test: `tests/api/test_orb_routes.py`, `tests/application/orb/test_web_and_live.py`

- [ ] **Step 1: Failing tests:** `test_web_switches_route_reads_and_changes_them`,
  `test_web_switches_need_the_owner_token`, route security matrix picks the new route up automatically.
- [ ] **Step 2-4: Run → FAIL, implement, run → PASS.**
- [ ] **Step 5:** `./scripts/ci.sh --skip playwright` passes; doctor (`--jarvis-python`, `--magnitude ... --chat`)
  shows JARVIS 3.12.0 live and 0 failures; `orb_sim.py --all` passes; one real chat through the Orb with the
  Magnitude test model and JARVIS 3.12.0 using his window on a real page (Chromium in the cloud).
- [ ] **Step 6: Commit and push** to `claude/funny-ramanujan-w4p3v6`.
