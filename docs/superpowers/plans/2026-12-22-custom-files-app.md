# JARVIS Custom Files Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local desktop app where the owner puts files in JARVIS's Database and labels them, and gives JARVIS and Pi new skills, with JARVIS asking first before Send/Post/Delete in every app.

**Architecture:** Plain-Python logic in `jarvis_core` (tested without a window), a thin PySide6 window in `jarvis_app/` on top of it, and small changes where JARVIS already decides things (tool finder, Database search, the press rules). FCC only learns to always offer `skills_read` and to send skill links to the owner's Skills folder.

**Tech Stack:** Python 3.10+ standard library, PySide6-Essentials (already used by the gold orb), sqlite FTS (existing), pytest/unittest, FCC's own tooling.

**Spec:** `docs/superpowers/specs/2026-12-22-custom-files-app-design.md`

JARVIS code is in the packaging repo (`$S/work/JARVIS_Clean_v3_0`); FCC code is in this repo. JARVIS tests run in parallel parts with `$S/tkvenv` (window tests: `$S/qtvenv`, `QT_QPA_PLATFORM=offscreen`).

## Global Constraints

- Buy, Pay, Install, Download: refused in every app, even after a yes. Send, Post, Delete, Sign in...: only with `OwnerGrants.risky_ok()`.
- The app makes no internet connection; it looks at 127.0.0.1 only. It never runs a skill's scripts or a Pi package.
- The owner's files are copied, never moved. Delete means the Recycle Bin (or `_removed` beside it when there is none), after asking.
- Nothing new to install: PySide6-Essentials>=6.7,<7 is the only window dependency; no YAML package.
- Skills: `<Database>/Skills/<name>/SKILL.md`; name `[a-z0-9]+(-[a-z0-9]+)*`, at most 64; description required, at most 1024 characters; one skill at most 500 files and 50 MB.
- Labels: `<Database>/.jarvis-labels.json`; at most 12 labels per file, 40 characters each.
- Pi: only the `"skills"` list of `~/.pi/agent/settings.json` changes, under Pi's lock folder `settings.json.lock`.
- Texts the owner sees: plain English, short, no jargon. No model names in code or commits.
- Windows and Linux: every path in code through `pathlib`; `os.startfile` only on Windows.

## Review Focus

1. A skill's description with a colon, quotes or several lines (`description: Use when: ...`): JARVIS and Pi both still load it. (Task 2)
2. A ZIP or folder that is hostile or odd: `../` paths, links, 60,000 files, a password, no SKILL.md, a name Windows reserves (`con`). Nothing is written outside the skill's folder; one clear sentence. (Task 2)
3. The owner edits things by hand while the app is open: renames a file, deletes a skill folder, breaks a JSON file. The app shows what is there now and never crashes or empties his labels. (Tasks 3, 4, 7)
4. Two programs write at once (the app, the Orb's JARVIS, LM Studio's JARVIS, Pi): no lost labels, no broken Pi settings. (Tasks 3, 5)
5. Typing that would press Send without saying so: `"hi\n"` in a chat box, `"hi\t\n"` that tabs to Send, Space on a focused button. (Task 1)

---

### Task 1: Always ask, in every app

**Files:**
- Modify: `jarvis_core/owner_rules.py`, `jarvis_core/desktop_backend.py` (beside `ui_names_focused`), `jarvis_core/desktop.py` (`click`, `_never_buys`, `type_text`, `hotkey`, `press`), `jarvis_core/app_control.py` (`click_named`), `jarvis_core/jarvis_browser.py` (`_verdict` text)
- Modify: `LM_STUDIO_SYSTEM_PROMPT.txt`, `jarvis_skills/mouse_and_search.md`
- Test: `tests/test_v3130_always_ask.py`; adapt `tests/test_v3123_deleted_is_gone.py` only where a name changed

**Interfaces:**
- Produces: `owner_rules.ask_text(name: str) -> str`, `owner_rules.sends_on_enter(box: str) -> bool`, `owner_rules.only_asks(name: str) -> bool` (the whole name is an ask word), backend `ui_box_focused() -> list[str]`, `Desktop._check_press(look, *at)`, `Desktop._check_enter()`.

- [ ] **Step 1: tests.** With no grant: a named click on button "Send" is refused, names the question and "in the JARVIS Orb"; the same with the mouse on it, Enter on it, Space on it, `menu("File > Share")`. With `risky_ok()` true each goes through. A list row "delete me.txt" clicks without a yes; a list row called exactly "Delete" asks. "Buy now" stays refused with a yes.
- [ ] **Step 2: tests for Enter.** `sends_on_enter`: true for "Message #general", "Message @Sam", "Type a message", "Type a new message", "Write a message...", "Send a message", "Write a comment...", "Add a comment...", "Reply to Sam", "Type to Sam", "Message"; false for "Message body", "Messages", "Search", "File name:", "Address and search bar", "". Enter by hotkey, by key and by `type_text("hi\n")` with such a box focused is refused before anything is sent (the words before the line break may be typed). `type_text("a\nb")` in "Message body" is typed whole. `type_text("hi\t\n")` where Tab lands on "Send" is refused at the Tab.
- [ ] **Step 3:** run them: they fail. **Step 4:** implement. **Step 5:** run them and `test_v3123`, `test_v34_app_control`, `test_v3120*`: pass. **Step 6:** texts. **Step 7:** commit.

### Task 2: The owner's skills

**Files:**
- Create: `jarvis_core/my_skills.py`
- Modify: `jarvis_core/skills.py`, `jarvis_core/tool_finder.py`, `jarvis_core/database.py` (`database_root(settings)`, skip `Skills/` in `_walk`), `server.py` (`skills_list`, `skills_read`, `jarvis_status`, finder wiring), `agent_runner.py` only if the signature needs it
- Test: `tests/test_v3130_my_skills.py`; `tests/test_v27.py` counts bundled guides only

**Interfaces:**
- Produces:
  - `Skill(name, description, folder: Path, on: bool, files: list[str], scripts: list[str], problem: str)`
  - `Found(name, description, needs: str, files: int, scripts: list[str], left_out: list[str], _files)`; `needs` is `''`, `'description'` or `'name'`
  - `MySkills(settings, recycle=send_to_recycle_bin)` with `folder`, `all()`, `get(name)`, `look(path) -> list[Found]`, `add(found, name='', description='', replace=False) -> Skill`, `write(name, description, steps, replace=False) -> Skill`, `text(name) -> tuple[str, str]` (description, steps), `set_on(name, on)`, `delete(name) -> str`, `read(name, file='', part=1) -> dict`, `matches(request) -> list[Skill]`
  - `skill_name(text) -> str`; `EXAMPLE` (name, description, steps)
  - `Skills.read(skill_id, file='', part=1)`; `Skills.catalog()` returns the owner's first with `'yours': True`, and `'folder'`
  - `ToolFinder(..., skills=None)`: callable `request -> list[Skill]`

- [ ] **Step 1: tests, reading.** A hand-made folder is listed; description forms: plain, quoted, folded `>-`, with a colon; without one it is listed with a problem and never picked. Off means not in `skills_list`, `matches` or `skills_read`. Long skills come in parts under 5,000 characters; `file="references/a.md"` reads it, `file="../../x"` and a script's folder escape are refused; scripts are named with "you cannot run".
- [ ] **Step 2: tests, adding.** From `.md`, `.txt` (needs a description), a folder, a ZIP with one top folder, a ZIP with three skills; replaced only when told, the old one goes to `recycle`; names are cleaned; the written SKILL.md parses back the same with a colon, quotes and new lines in the description. Hostile ZIPs from Review Focus 2.
- [ ] **Step 3: tests, picking.** "do my weekly report" picks `weekly-report` first in `tool_finder`; "what's the weather" does not; a description full of common words alone does not match; plural and -ing forms do; every sentence in `RECIPES` keeps its tool among the picks when a skill does not fit.
- [ ] **Step 4:** fail, implement, pass, commit.

### Task 3: Labels

**Files:**
- Create: `jarvis_core/labels.py`
- Modify: `jarvis_core/database.py` (`search`, `index_pass`, `status`), `server.py` (`database_label`), `jarvis_core/tool_finder.py` (one recipe), `jarvis_core/tool_groups.py` if needed
- Test: `tests/test_v3130_labels.py`

**Interfaces:**
- Produces: `Labels(root: Callable[[], Path])` with `get(rel) -> dict`, `everything() -> dict[str, dict]`, `put(rel, labels=None, about=None) -> dict` (`{'labels': [...], 'about': str}`), `names() -> dict[str, int]`, `find(words: list[str]) -> list[tuple[str, int, bool]]` (rel, words matched, a whole label was named), `follow(seen: dict[str, tuple[int, float]])`, `forget(rel)`; `split_labels(text) -> list[str]`; `Database.labels`; `Database.label(file, labels, what_is_it) -> dict`.

- [ ] **Step 1: tests.** A labelled photo is found by its label before any reading, first in the results, with `labels` and `about` on it; "recipe" finds "recipes"; "show me my soup recipes" finds all recipes, soup first; the `kind` filter holds; a deleted file is never shown; renamed and moved files keep labels after `index_pass`; two files with the same size and time are not guessed; 200 writes from 4 processes lose nothing; a broken labels file is set aside (`.jarvis-labels.broken-...json`), never overwritten in place.
- [ ] **Step 2:** fail, implement, pass, commit.

### Task 4: Files in and out of the Database

**Files:**
- Create: `jarvis_core/database_files.py`
- Modify: `jarvis_core/library_site.py` (`_upload_to_database` uses `folder_for`)
- Test: `tests/test_v3130_database_files.py`

**Interfaces:**
- Consumes: `Database`, `Labels`.
- Produces: `folder_for(name) -> str` (raises `PolicyError` with the reason), `add_files(database, sources, labels=(), about='', progress=None, stop=None) -> dict` (`added`, `refused`), `listing(database) -> list[Row]` (`rel, name, folder, kind, size, mtime, state, labels, about`), `remove(database, rel, recycle=...) -> str`, `add_note(database, title, text, labels=(), about='') -> str`.

- [ ] **Step 1: tests.** Each kind lands in its folder; a taken name gets " 2"; a folder keeps its shape under `Information/<folder>`; programs are refused by name; the original stays; a file from inside the Database is labelled, not copied again; stop ends after the current file and removes the half copy; no room on the disk is one clear sentence; `state` says waiting, read, or the reason in plain words.
- [ ] **Step 2:** fail, implement, pass, commit.

### Task 5: Pi

**Files:**
- Create: `jarvis_core/pi_skills.py`
- Test: `tests/test_v3130_pi_skills.py`

**Interfaces:**
- Produces: `agent_folder(home=None) -> Path` (`PI_CODING_AGENT_DIR` wins), `here(home=None) -> bool`, `gets(folder, home=None) -> bool`, `give(folder, home=None)`, `take_back(folder, home=None)`, `own(home=None) -> list[Skill]`.

- [ ] **Step 1: tests.** Give adds one absolute path and keeps every other field, the order, and entries the owner wrote; twice changes nothing; take back removes only that path, however it is written (`~`, slashes, case on Windows); no file yet makes one; a broken file is left as it is with a clear `PolicyError`; a lock folder held by Pi is waited for, a stale one (over 10 s) is taken; `own` finds Pi's own and `~/.agents/skills`.
- [ ] **Step 2: with the real Pi 1.11** (`$S/pitest`): the given skill is in the prompt Pi sends; taken back, it is gone; Pi saving its settings keeps the entry.
- [ ] **Step 3:** fail, implement, pass, commit.

### Task 6: What the Home buttons run

**Files:**
- Create: `jarvis_core/app_launch.py`
- Test: `tests/test_v3130_app_launch.py`

**Interfaces:**
- Produces: `version(base) -> str`, `running(settings) -> dict[str, bool]` (`orb`, `magnitude`, `lmstudio`), `Launcher(base, popen=..., opener=...)` with `orb()`, `gold_orb()`, `workstation()`, `knowledge()`, `setup()`, `folder(path)`, `newer_update(downloads=None) -> tuple[Path, str] | None`, `update(zip_path)`. Each returns the line to show the owner; `PolicyError` when it cannot.

- [ ] **Step 1: tests.** Each starts the right file with the right folder and Python; the Orb missing says how to get it; `newer_update` takes the highest version above the installed one and ignores a ZIP that is not JARVIS's; `update` unpacks beside the ZIP and never outside.
- [ ] **Step 2:** fail, implement, pass, commit.

### Task 7: The window

**Files:**
- Create: `jarvis_app/__init__.py`, `theme.py`, `window.py`, `home.py`, `database_page.py`, `skills_page.py`, `howto_page.py`, `custom_files.py`, `START_CUSTOM_FILES.bat`
- Test: `tests/test_v3130_app_window.py` (skipped without PySide6, like the gold orb's)

**Interfaces:**
- Consumes: everything above.
- Produces: `jarvis_app.window.main()`, `Window(parts: Parts)`; `Parts` holds `settings, database, skills, launcher, home` so tests give their own.

- [ ] **Step 1: tests, pressing the real widgets with real files.** Home shows the version and what runs; each button calls its launcher line. Database: dropping two files with labels typed adds and labels them and shows them; search finds by label; editing labels saves; delete asks first. Skills: dropping a ZIP with two skills shows both, adding one lists it on; the two ticks change what JARVIS and Pi get; a skill with scripts leaves Pi's tick off with the warning; writing one; "Try it" names the skill. How to: "Make the example skill" makes it. A worker that fails shows one sentence and the window keeps working.
- [ ] **Step 2:** fail, implement, pass. **Step 3:** screenshots of every page at 1100x740 and 900x600, look at each, fix. **Step 4:** commit.

### Task 8: Icon, shortcuts, updater, Set up, texts

**Files:**
- Create: `jarvis_app/jarvis.ico`, `app_shortcuts.py`
- Modify: `update_jarvis.py`, `jarvis_setup.py` (Set up makes them; menu `F  OPEN CUSTOM FILES`), `START_HERE.txt`, `README.md`, `CHANGELOG.md`, version pins
- Test: `tests/test_v3130_shortcuts.py`

**Interfaces:**
- Produces: `app_shortcuts.make(folder) -> str` (the line for the owner, `''` when not on Windows), used by both.
- Ruling: made with Windows' own shortcut object through ctypes, not PowerShell: Smart App Control can hold PowerShell back,
  and this way it can be tested on Windows' Python. The Database shortcut on the Desktop is made the same way now.

- [ ] **Step 1: tests.** The script names Desktop and Programs, pythonw, `custom_files.py`, the icon and the folder, with quotes in a path escaped; the updater makes them only when PySide6 is there; an update keeps Skills, labels and Pi's settings.
- [ ] **Step 2:** fail, implement, pass, commit.

### Task 9: FCC 6.16.0

**Files:**
- Modify: `src/free_claude_code/application/orb/toolbox.py` (`ALWAYS_TOOL_PATTERNS`), `brain.py` if its limit needs one more place, `addons.py` (`_install_skills`), `skills/` texts, `pyproject.toml`, `uv.lock`, `scripts/orb/README.txt`, `downloads/`
- Test: `tests/application/orb/` beside the existing ones

- [ ] **Step 1: tests.** `skills_read` is offered on every message without changing the kit later; a skill pack goes to the folder `skills_list` names, never over an existing skill, without programs; an older JARVIS (no folder) still gets notes.
- [ ] **Step 2:** fail, implement, pass, CI, commit.

### Task 10: For real, then release

- [ ] Real Orb + JARVIS + model: a skill made in the app is picked and followed; a labelled file is found; Send in another app is refused without a yes and allowed after "yes".
- [ ] Real Pi: the ticked skill is used. [ ] Wine: the app opens, adds a file, makes a skill. [ ] Update rehearsal from 3.12.2.
- [ ] Doctor, simulator, all suites. [ ] Self-review of the whole change, one fix pass. [ ] Zips, push, send.
