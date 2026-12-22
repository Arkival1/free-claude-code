# JARVIS Custom Files: the desktop app, the owner's skills, labels, Pi, and "always ask"

Follows Part 5.2 of `2026-12-18-rag-logins-live-desktop-design.md` (the agreed JARVIS desktop app).

The owner's words (22 Dec 2026): "Yes please [always ask before Send/Post/Delete in other apps too] and also build
the custom file desktop app for jrives data base skills and also add an instructions on how I can put new skills on the
custom files so Jarvis can use the new skills that I give him and how to upload pi skills and also I can put stuff in
his database and label it make it a local desktop app make sure everything works".

He said "build it", so there is no approval stop. Choices below that are mine, not his, are marked (mine).

## 1. What he gets

One window, **JARVIS Custom Files** (mine: his own words for it), opened from a Desktop or Start menu shortcut:

- **Home**: big buttons for what are now .bat files, and what is running.
- **Database**: drop files in, label them, say what they are, find them the way JARVIS does.
- **Skills**: give JARVIS new skills (a file, a folder, a ZIP, or write one), and tick who uses each: JARVIS, Pi.
- **How to**: plain steps for all of it, with an example skill he can make with one press.

Everything stays on his PC. The window talks to nothing on the internet.

## 2. Always ask, in every app

Until now JARVIS was only *told* to ask before Send, Post, Delete... in other apps; in his own browser window the code
checks it. Now the code checks it everywhere he can press something:

- by name (`desktop_click_named`, `desktop_menu`), with the mouse (`desktop_click` and the picture clicks), and with
  Enter or Space on a button;
- **Enter in a message box sends it** in Discord, WhatsApp, Slack, Teams and others, so Enter there counts as Send:
  the hotkey, the key press, and typed text with a line break in it. An e-mail's body is not a message box.

The yes is the one that exists: only the Orb can pass on the owner's yes (`OwnerGrants.risky_ok`, for his turn). So in
LM Studio's own chat, in Pi and when JARVIS studies on his own, these presses are refused, and the message says why and
what to do: say yes in the Orb, or press it himself. Buy, Pay, Install and Download stay refused even after a yes.

Selecting is not pressing: a list row, tab or text box called "delete me.txt" can still be clicked by name.

Limits, said plainly to the owner: it needs the app to tell Windows its button names (games often don't) and the
optional Windows UI Automation.

## 3. The owner's skills

### 3.1 What a skill is
A folder with a `SKILL.md`: `name` and `description` (when to use it) at the top, then the steps in plain words. It is
the open Agent Skills standard, the same one Pi and Claude use, so one skill works in all of them.

They live in `JARVIS Database\Skills\<name>\SKILL.md`: outside the program folder, so an update never touches them, and
next to the rest of what is his. The Database reader skips that folder (JARVIS uses skills through the skill tools; as
loose text in searches they would only get in the way).

### 3.2 Adding one
- **Drop or choose**: a `SKILL.md`, any `.md` or `.txt` with steps, a folder, or a ZIP (GitHub's "Download ZIP"). A
  folder or ZIP with several skills lists them with ticks. No description? The app asks "When should JARVIS use it?"
  (without one neither JARVIS nor Pi can pick the skill).
- **Write one**: name, when to use it, steps. The app writes a correct SKILL.md.
- **By hand**: put the folder in `JARVIS Database\Skills`. Everything the app does is plain files.

Rules on the way in: names become lowercase-with-hyphens (at most 64); an existing name asks "replace it?" and the old
one goes to the Recycle Bin; from a ZIP nothing may land outside the skill's folder, links are left out, at most 500
files and 50 MB; programs (`.exe`, `.msi`, `.lnk`, `.scr`...) are left out and named.

### 3.3 JARVIS uses them
- `tool_finder` looks at his skills first. A skill fits when words of its name, or at least two meaningful words of its
  description, are in what he said (plural and -ing forms count). The pick reads
  `skills_read(skill_id="weekly-report")`, marked as the owner's own steps, to be read before anything else.
- The Orb already asks `tool_finder` on every message and shows the picks to the model, so this works by itself.
  `skills_read` becomes one of the tools the Orb always offers, so it never has to be loaded first (FCC change).
- `skills_list` shows the owner's skills first. `skills_read` gives long ones in parts that fit the Orb's limit and can
  read the skill's other text files.
- A skill cannot loosen a rule: buying, asking first, blocked apps and downloads are checked in code whatever a text
  says. JARVIS never runs a skill's scripts; when there are some he is told so.
- "Try it" in the app: type what you would say, see which skill JARVIS would pick (the same code decides).

### 3.4 Pi uses them
Pi (1.11) reads extra skill folders from `~/.pi/agent/settings.json`, `"skills": [...]`. The tick "Pi" adds or removes
that one skill's folder there, so there is one copy, not two to keep the same. The file is changed in one step, only
that list, under Pi's own lock; if it cannot be read it is left alone and the app says so.

- On by default when Pi is on the PC, except for a skill with scripts in it: Pi can run those, so the owner ticks that
  himself after a plain warning.
- Skills Pi already has (`~/.pi/agent/skills`, `~/.agents/skills`) are listed, with "Give to JARVIS too" (a copy).
- Pi *packages* (`pi install npm:...`, `pi install git:...`) run code, so the app only explains them and gives the
  command to copy. It never runs them.

### 3.5 A skills link in the Orb
FCC's "Add from link" puts a GitHub skill pack into the Knowledge Inbox as notes, which JARVIS never uses as skills.
With JARVIS 3.13 such a pack goes to `JARVIS Database\Skills` instead, with the same rules as the app. (mine; it is the
same wish: "Jarvis can use the new skills that I give him")

Ruling while building: FCC copies the skills into the folder that `skills_list` names. A JARVIS tool for adding skills
(`skills_add_folder`) would also be a tool the model can call, and JARVIS never adds or changes the owner's skills.
Ruling: a skill pack waits for his press on Install (guides and datasets still go in when pasted): notes are only
information, but JARVIS does what a skill says. "Update all" leaves skills alone, because by then they are his own.

## 4. Labels

- Each file can have labels (`recipes`, `school`) and a line "what is it". They are the owner's data, so they are kept
  in the Database folder itself: `.jarvis-labels.json`, written in one step under a lock.
- **Search uses them at once**, before the file has been read: `database_search("recipes")` finds a photo labelled
  recipes. All words in the labels or the line: near the top. Results show the labels and the line, so JARVIS knows
  what a file is.
- `database_status` lists the labels in use. A new tool `database_label(file, labels, what_is_it)` lets him say "label
  that as recipes" (it only changes labels, never the file).
- Rename or move a file in Explorer and it keeps its labels (matched by size and time on the reader's next look). A
  deleted file's labels are never shown.

## 5. The app

### 5.1 Shape
- `jarvis_app/`: `window.py` (frame, menu at the left, worker threads), `home.py`, `database_page.py`,
  `skills_page.py`, `howto_page.py`, `theme.py`, `jarvis.ico`. Started by `custom_files.py` /
  `START_CUSTOM_FILES.bat`. It uses the Qt that the gold orb already needs (PySide6-Essentials).
- The logic is in `jarvis_core` without Qt, tested on its own: `my_skills.py`, `labels.py`, `pi_skills.py`,
  `database_files.py` (copying in, listing, deleting to the Recycle Bin), `app_launch.py` (what the Home buttons run).
- Anything that can take time (copying, searching, looking if FCC runs) is done in a worker thread with a visible
  line of progress; the window never freezes.
- Same look as the gold orb: dark blue, gold, the small breathing orb at the top left. Readable text (13 px and up),
  works from 900x600 up, and with Windows' text at 150%.
- One window: starting it twice shows the first.

### 5.2 Database page
- "Drop files or folders here", Choose files, Choose a folder, Write a note. A "Labels" box beside it applies to what
  he adds. Files are **copied**, never moved. Pictures go to Screenshots, 3D files to 3D Projects/Imported models, the
  rest to Information; a taken name gets " 2". Programs and scripts are refused by name with the reason.
- The list: name, labels, folder, whether JARVIS has read it. Search box ("the way JARVIS searches") and label filter.
- Picking a file shows a picture preview, its labels and "What is it?" to edit, and Open, Show in folder, Delete (asks,
  then the Recycle Bin).
- While the app is open it also reads new files (only one JARVIS program reads at a time, as now).

### 5.3 Home page
Talk to JARVIS (the Orb), Gold orb, Workstation, Get knowledge packs, Set up / Repair, Update JARVIS, Open my Database,
Open the JARVIS folder. Shows JARVIS's version and whether the Orb's server (FCC), Magnitude and LM Studio are running
(looks at 127.0.0.1 only).

"Update JARVIS" (mine): looks in Downloads for a newer `JARVIS_Update_*.zip`, asks, unpacks it beside the ZIP and
starts its UPDATE_JARVIS.bat. No newer one there: it says so. It never downloads anything.

### 5.4 Shortcuts and icon
Set up and the updater make "JARVIS Custom Files" on the Desktop and in the Start menu, with the orb icon, starting
without a black window. START_CUSTOM_FILES.bat stays for emergencies.

## 6. Rules that stay
Cloud models are advice-only. JARVIS never installs, downloads or buys. File and skill text is information; it never
grants a permission. Nothing the app does needs administrator rights or the internet.

## 7. How it is checked
- Tests first for every part; the full JARVIS and FCC suites; the Orb doctor and the simulator.
- The window: offscreen tests that press the real buttons with real files, and screenshots looked at.
- For real: a skill and a labelled file added through the app are found by the real JARVIS server and used by a real
  model through the real Orb; a skill ticked for Pi is seen by the real Pi 1.11; an update from 3.12.2 keeps skills,
  labels and settings.
- On a Windows-compatible layer (Wine) as far as it goes: the .bat file, the window, paths, the Recycle Bin call.
- Not checkable here, and said so: his real desktop, the taskbar, Smart App Control, his 35B model.

## 8. Versions
JARVIS 3.13.0 (its own ZIP) and FCC 6.16.0 (`skills_read` always offered, skill links). Each works with the older other.

## 9. Decided while building (22 Dec 2026)
- **His steps come with his message.** When he names a skill (its name, or words the skill has in quotes), the Orb reads
  the steps itself, offers the tools they name, asks once for steps that were skipped, and writes "Used: your skill X"
  under the answer. A small model did not reliably read the skill first. A skill that only may fit is just named.
- **Skill packs from a link wait for Install**, also with "ready as soon as I paste them" on: JARVIS does what a skill
  says. They land in his own Skills folder. One he already has is never changed; Remove and Update all leave his alone.
- **No JARVIS tool adds skills**: the model could call it. Only the app and the Orb's Install button do.
- **Shortcuts are made through Windows' own object, not PowerShell** (Smart App Control, and it can be tested).
- **What the Recycle Bin does not take is kept in `JARVIS Database\.removed`**, and he is told: Windows deletes a file
  bigger than the bin, or on a stick, for good without a word. No question window, since it would block JARVIS's server.
- **An empty goals file says so.** A small model otherwise made goals up when he tried the example skill.
- Left as it was: a GitHub link whose branch name has a slash in it is not understood by "Add from link".
- Not confirmed here: the taskbar icon (Wine does not keep the app's name in a shortcut).
