# RAG, logins, live view and desktop apps — design

Date: 2026-12-18. Builds FCC 6.15.0 / 6.16.0 and JARVIS 3.13.0, together with the speed design
(`2026-12-18-orb-speed-design.md`, approved: "yes").

## Intent (the owner's words)

"Give it rag skill or improve rag skills, make the desktop apps right now pls and plan it before you do anything,
then send me the downloads. Make sure jarvis can see my screen live when he uses my laptop and he can use login
details that I give him." Earlier: "make everything proper desktop apps", "send them to me: fcc and the custom
file desktop app for jarvis", "everything ... can be run locally", "Mag on Mag".

## Part 0 — Magnitude and LM Studio, both fully, switch any time

The owner: "what about mag not lm", then "make them both: I can use Mag and LM both if I want to and they both
work if I switch to another".

- **Both stay first-class.** The Orb's Model list shows both apps' models (as since 6.13). The pick is saved, and
  JARVIS's own jobs follow it. Speed, notes search (RAG) and the desktop apps work the same on either.
- **The Orb's own tool-server list.**
  - Today the Orb finds JARVIS only through LM Studio's `mcp.json`. It gets its own list, `~/.fcc/mcp.json`,
    filled from LM Studio's file when there is one and used when LM Studio is gone.
  - "Add from link" writes to both while LM Studio is installed.
  - JARVIS's Set up and the JARVIS app add JARVIS to it.
  - LM Studio can be closed or uninstalled and the Orb still has JARVIS. With LM Studio installed, nothing
    changes for it.
- **Switching frees the other app's memory.** On a 16 GB laptop two big models don't fit (the owner hit
  Magnitude's "not enough system memory"). When the owner picks a model from one app in the Orb:
  - picking Magnitude unloads LM Studio's models (`lms unload --all`);
  - picking LM Studio stops Magnitude's model (`magnitude models stop`).

  A settings switch, "Free the other app's memory when I switch", is on by default.
  The autopilot and JARVIS's jobs never load the other app's model: they follow the pick.
- **Magnitude's speed-up drafter.**
  - The doctor's Magnitude check reports whether the picked model has a drafter (speculative decoding) and how
    to turn on the one Magnitude chose: `magnitude models drafter <model> auto`, or in Magnitude's app.
  - The JARVIS app gets a button for it.
  - Nothing is changed without the owner pressing it.

## Part 1 — Faster replies (approved; see the speed design)

Same opening every request, a tool kit that only grows, smaller Live view pictures. Measured before and after.

## Part 2 — RAG: JARVIS uses his notes by himself

Today:
- `memory_recall` ranks Obsidian note chunks with BM25 (`jarvis_core/rag.py`).
- A meaning-based re-rank exists only through LM Studio embeddings, which is off and needs LM Studio.
- The model must remember to search, and small models often don't.

1. **Auto-recall (FCC).**
   - Before each owner message goes to the model, the Orb runs JARVIS's `memory_recall` and `knowledge_search`
     with the message.
   - When something matches well, up to three short snippets with their note titles (about 1,000 characters at
     most) go into the per-message note from Part 1, as "From your notes: …".
   - A settings switch "Use my notes automatically" is on by default.
   - Skipped for very short messages ("hi", "thanks") and when JARVIS is older.
2. **Meaning-based search inside JARVIS (3.13).**
   - A small local embedding model, model2vec `potion-base-8M` (about 30 MB, CPU, numpy only), re-ranks BM25's
     best matches by meaning, so "car" finds "vehicle".
   - It runs inside JARVIS: no server, no model swap in Magnitude.
   - Downloaded once by Set up / Repair (or the JARVIS app). Without it, BM25 works as today.
   - Index vectors are cached with the RAG index.

## Part 3 — Live view while he uses the laptop

- **Orb chats:** already a picture with each message and after each step when the screen changed. A test proves
  it for desktop steps (click, type, key).
- **Studying alone (autopilot) with desktop apps:** after each of its desktop steps, a live frame goes with the
  next step, under the same rules: only when changed, never from password managers or protected apps, never to
  the advisor, never saved.
- Frames at most 896 px wide (Part 1).

## Part 4 — Logins the owner gives him

The owner's rule until now was "JARVIS never types passwords". The owner now wants him to use login details the
owner gives him. The design keeps the password away from the model, the chat and the notes.

- **A Logins page** in the Orb's settings and in the desktop app:
  - Add website, username and password.
  - Saved on the laptop encrypted with Windows' own protection (DPAPI: only the owner's Windows account can read
    it), in `~/.fcc/logins.json`.
  - Adding or removing needs the owner token. A password is never shown again (masked).
  - On Linux (tests) a test-only cipher stands in.
- **JARVIS's new tool `browser_login(site)`.** In his own window, on that site's login page, he fills the
  username and password and presses Sign in. Only when:
  1. the owner said yes, like Sign in today ("Shall I sign in to X?");
  2. the page is https;
  3. the page's address belongs to the saved website (same host or a subdomain of it), so a look-alike page never
     gets the password;
  4. the fields are a real username/email box and a password box.
- **The model never sees the password.** JARVIS reads it from the vault and types it himself. The tool's answer
  only says "signed in to example.com" or why not.
- His window keeps the login afterwards in its own profile, like a normal browser.
- **A password typed in the chat:**
  - The Orb hides it (••••) before the model, the saved chat or Obsidian ever see it.
  - It tells the owner to add it in Logins.
  - It catches lines like "password: …", "pass …", "pw: …" and the line after "my password is".
- **Unchanged:** he never buys or pays and never types card numbers; Send/Post/Delete still ask first; the
  autopilot never signs in.

## Part 5 — Desktop apps

1. **FCC "JARVIS Orb" app.**
   - Its own window, icon and taskbar button, built with Qt (PySide6 with its web view).
   - Inside, as tabs: the Orb, Settings, Logins, Library and Sites.
   - It starts FCC in the background by itself, keeps a tray icon, and remembers its size.
   - The "JARVIS Orb" desktop and Start menu shortcuts open it.
   - If Qt can't load, the old Edge window opens as today.
   - The Orb update installs Qt into FCC once (about 150 MB).
2. **JARVIS "JARVIS" app.**
   - One window with big buttons: Talk to JARVIS (opens the Orb app), Gold orb, Workstation, Get knowledge packs,
     Set up / Repair, Update JARVIS, Open my Database, Open the JARVIS folder.
   - It shows JARVIS's version and whether FCC and Magnitude are running.
   - Desktop and Start menu shortcuts with the JARVIS icon are made by Set up and by the update.
   - It replaces double-clicking .bat files, which Smart App Control blocks when downloaded. The .bat files stay
     for emergencies.
   - It uses the Qt already installed for the gold orb (PySide6-Essentials).
- Icons: `.ico` files made from FCC's `app-icon.svg` and JARVIS's orb colours.
- The shortcuts carry an AppUserModelID so Windows shows the app's own icon, not Python's.

## Part 6 — A "web search" skill: gather and answer, nothing else

The owner: "add a skill called web search, it just gathers info for me or itself, no test no quiz, it just uses
the context and its understanding", then "make sure he can save notes when on web search".

- **JARVIS's new tool `search_the_web(question, depth, save_note)`** (`depth`: quick, normal or deep):
  - It makes 1–3 searches and reads the best pages in the background (light research's engine, nothing on the
    owner's screen).
  - It returns the useful passages with their sources.
  - **No self-check, no test, no quiz**, ever.
  - It serves the owner's questions and JARVIS's own work (a step in a task, studying alone).
- **Notes, when wanted** (the owner: "make sure he can save notes when on web search"):
  - With `save_note=true` it also saves a short Obsidian note (`Knowledge/`, with sources and the date) that
    memory search and auto-recall find later.
  - JARVIS saves one when the owner asks ("save that", "keep a note"), or when he judges it worth keeping for
    his own work.
  - "Save that" right after a search also works without searching again: `search_the_web_save()` saves the last
    search's findings.
- **The skill guide "Web search"** (JARVIS's skills and the Orb's built-in guide): when something needs the web,
  call `search_the_web`, then answer from the passages and your own understanding, naming the sources briefly.
  Save a note when asked or when it's worth keeping. Never start tests or quizzes unless the owner asks for one.
- The tool finder points "look up", "search for", "find out", "what's the latest" and similar at it.
- `light_research` stays as it is for "light research" (a saved note, and a test when asked).
- Speed: the gathered passages arrive as a tool answer at the end of the conversation, so Magnitude only reads
  them once (Part 1).

## Delivery

- **Drop 1, FCC 6.15.0 + JARVIS 3.12.1:** Parts 0–3 and 6 (both apps and switching, speed, auto-recall, live
  view, the web search skill). Comes first, because the owner feels it on
  every message.
- **Drop 2, FCC 6.16.0 + JARVIS 3.13.0:** Parts 4–5 (logins, desktop apps) and Part 2.2 (meaning-based search).
- Each drop: tests first, the full CI, JARVIS's whole suite, the doctor and the simulator, then the two download
  zips and the cmd lines.

## Real checks in the cloud box

- Speed: before and after numbers from Magnitude's own timings.
- Auto-recall: a note written to the test vault is quoted in the answer without the model calling a tool.
- Logins:
  1. A local https test site with a login form gets filled by his real Chromium window.
  2. A look-alike host is refused.
  3. The model's request and result never contain the password.
  4. A chat message with "password: x" reaches neither the model nor the log.
- Desktop apps: both Qt apps start under a virtual screen, the tabs load the real FCC pages, the buttons run, with
  screenshots.

## Not checkable here

- Windows shortcuts, taskbar icons, DPAPI on Windows, Smart App Control on the owner's laptop.
- Real speed on the owner's 35B model.

## Decided by the owner

- Speed fix: yes.
- RAG: improve it.
- Desktop apps for FCC and JARVIS, planned first, then sent.
- Live view while he uses the laptop.
- He may use login details the owner gives.

## My calls

- Auto-recall is on by default.
- The embedding model is model2vec potion-base-8M.
- The login vault is protected with DPAPI and only Logins writes it.
- Passwords typed in chat are hidden.
- The desktop apps are built with Qt.
- Two drops, speed first.
