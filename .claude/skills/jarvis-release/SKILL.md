---
name: jarvis-release
description: Use when shipping a change to the owner - a new JARVIS version (JARVIS_Update zip), an FCC Orb update (FCC_Orb_Update.zip), bumping version numbers, writing the changelog, or giving the owner the commands to install an update on Windows.
---

# Shipping JARVIS and Orb updates

## Overview
The owner installs two separate downloads from `downloads/` on this branch: **JARVIS** (a zip they
extract, then `UPDATE_JARVIS.bat` keeps their settings, notes and memory) and the **Orb**
(`UPDATE_ORB.bat`, which pulls FCC from the branch). Ship only after the doctor and both test suites pass.

## JARVIS release checklist
1. Bump the version in every place (the doctor's `jarvis/version` check compares them):
   `server.py` (header line `v3.x.y` and `'version':'3.x.y'` in `jarvis_status`), `workstation.py`
   `VERSION`, and the pins in `tests/test_v283.py`, `test_v285.py`, `test_v286.py`.
2. `CHANGELOG.md`: a `## 3.x.y — <date>` section at the top, written for the owner: what they will
   notice, in plain words, then tests. No code jargon in the first lines.
3. Tests: run the **whole** suite AFTER the bump, `python -m pytest -q -p no:cacheprovider tests`
   (all pass), and the Qt window tests (`tests/test_v380_companion.py`, `tests/test_v3130_app_window.py`) on a Python
   with PySide6 and `QT_QPA_PLATFORM=offscreen`: the others skip them. A test may pin the version: running only the pin files
   once shipped a stale pin. Prefer tests that compare versions with each other over literals.
4. Commit in the JARVIS work repo, then build and swap the zip:
```bash
git archive --format=zip --prefix=JARVIS_Update_3_x_y/ -o <FCC>/downloads/JARVIS_Update_3_x_y.zip HEAD
cd <FCC> && git rm -q downloads/JARVIS_Update_<old>.zip && sed -i 's/JARVIS_Update_<old>/JARVIS_Update_3_x_y/g' downloads/README.md
```
5. Run `uv run python scripts/diag/orb_doctor.py --jarvis-python <py>`: it unpacks the new zip and
   starts it; `jarvis/live` must report the new version.

## Orb release checklist
1. `pyproject.toml` and `uv.lock` version (the Orb shows it, so the owner can tell an update arrived).
2. `./scripts/ci.sh --skip playwright` passes.
3. `scripts/orb/README.txt` is the source of the zip's README: update "New in ..." and "Best with
   JARVIS ...", then rebuild:
```bash
O="$(mktemp -d)" && mkdir -p "$O/FCC_Orb_Update" && cp scripts/orb/README.txt scripts/orb/UPDATE_ORB.bat "$O/FCC_Orb_Update/" && rm -f downloads/FCC_Orb_Update.zip && (cd "$O" && zip -q -r -X "$OLDPWD/downloads/FCC_Orb_Update.zip" FCC_Orb_Update)
```
4. Commit and push to the session's branch.

## What to send the owner
They are on Windows with cmd, and want one copy-paste line per step and plain words. Give each as its
own `bash`-tagged block (the convention for commands), e.g.:
```bash
cd %USERPROFILE%\Downloads && curl -L -o JARVIS_Update_3_x_y.zip https://github.com/Arkival1/free-claude-code/raw/<branch>/downloads/JARVIS_Update_3_x_y.zip && tar -xf JARVIS_Update_3_x_y.zip && JARVIS_Update_3_x_y\UPDATE_JARVIS.bat
```
```bash
cd %USERPROFILE%\Downloads && curl -L -o FCC_Orb_Update.zip https://github.com/Arkival1/free-claude-code/raw/<branch>/downloads/FCC_Orb_Update.zip && tar -xf FCC_Orb_Update.zip && FCC_Orb_Update\UPDATE_ORB.bat
```
Then: restart LM Studio, FCC and the gold orb; how to see the new version (`jarvis_status`, the Orb's
info line); and two or three things to try. If Windows blocks a .bat, tell them to Unblock it in
Properties or use the curl line; never to turn off Smart App Control.

## Common mistakes
- A version left behind in one place (the owner sees the old number and thinks the update failed).
- Editing the zip's README but not `scripts/orb/README.txt` (the next rebuild loses it).
- Shipping without `jarvis/live`: a missing package or syntax error only shows when JARVIS starts.
