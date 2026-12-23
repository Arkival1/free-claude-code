# The side panel: the chat, what JARVIS does and what he thinks, always in view

Orb 6.18.0 and JARVIS 3.15.0.

## What the owner asked (2026-12-23)

> Add the chat and the others bit where I can read what his doing and thinking on the side of my screen so when I click
> off fcc I can see if his done or needs more instructions ect

## What he gets

A narrow window at the right side of his screen that stays on top of every other window:

| Part | What it shows |
|---|---|
| Top line, in colour | **Working** 4:30 · step 3 (gold), **Done** (green), **He needs you** and the question (orange), **Stopped** (grey), **Something went wrong** (red) |
| Jobs | Running jobs (research, downloads, studies) with their bars, and "JARVIS wants to use ..." with its buttons |
| Chat | The whole conversation. Under each answer "What he did and thought" |
| Now | The steps so far in plain words, and his thoughts word by word while he has them |
| Bottom | A box to tell him what to do next, Send, Stop, "Open the Orb" |

- It comes up by itself when the owner sends a message. Closing it with its X turns that off (kept); the **Side panel**
  button in the Orb brings it back and turns it on again.
- It is the Orb's own window: minimise the Orb, don't close it. When the Orb closes, so does the panel (JARVIS goes on,
  and the chat is there when the Orb opens again).
- Opening it needs a key press or a click in the Orb (a browser rule), so a spoken message does not open it. The button
  does, and when the browser refuses, the Orb says why.

## How

- **The window.** The browser's own "Document Picture-in-Picture" (Edge and Chrome 116+, Opera 102+): a real window that
  stays on top, made by the Orb's page, with nothing to install. Checked in Chromium with the Orb as an app window: it
  opens at the right side, stays when the Orb is minimised, and both go on at full speed. The browser puts it back where
  the owner dragged it. Its size is kept by the Orb. The page makes what is in it (`side.js`, `side.css`) and shares the
  pieces of the chat with the Orb (`chat.js`, `chat.css`): a line, his steps and thoughts, a job, "JARVIS wants to use ...".
  The look is fetched beforehand, so the window never comes up bare while FCC is busy.
- **One word at the top.** `headline()` in `side.js` decides it, in this order: something waits for the owner's yes, he is
  working, he ran out of steps, he asks or needs something, a job of this message waits, runs or failed, done. Jobs he
  began on his own (studies) don't count, and a job that failed still counts when its card is gone.
- **The chat is loaded when it changed**, not every 4 seconds. A message that failed stays in it with its reason.
- **A new message cuts his voice and his typing out short.** Before, the page was "busy" until he had finished talking,
  and for ever when his voice was stopped with a click.
- **FCC is gone** (it restarts, or the PC slept): three questions without an answer, and the panel says so by itself.
- **`--window-size`.** The Orb was started with `--window-size=520,640`, and the browser gives every later window of that
  process this size, also the panel (520 wide instead of 340). The Orb opens without it now: the browser keeps the size
  the owner gave the Orb himself.
- **His thoughts, live.** The Orb asks the model for a streamed answer in the chat and puts it together again
  (`answer_stream.py`): the same message as before, so nothing after it changes. An answer that comes in one piece, an
  error inside the stream and a server that cannot stream are handled; then it asks again the old way.
- **Stop** ends the thought or answer he is in, not only the next step.
- **What he does, in words.** `live_work.py` keeps the steps of the answer being made: the thought before it and what he
  did ("Searching the web for “red lamp”"), and how it ended. He clicks by number, so what stood there comes with the
  tool's answer ("Clicking “Join” on the page"). Where he must ask first, it says so ("He asks you first: Shall I press
  Join?") in place of the tool's words to the model. `GET /orb/api/activity`, which the page asks every second, carries
  it as `live`.
- **Done or needs you.** `live_work.needs_owner()`: JARVIS's own question (`ask_first.py`) stands in the answer, or the
  answer asks the owner something or asks him to do something by hand ("tell me when you are signed in"). "Anything else,
  sir?" is a polite ending, not a need. Not finished (out of steps or time) counts as a need: he can say "go on".
- **Drawing.** With the panel open the browser no longer pauses a minimised Orb. When the owner has been elsewhere for 5
  seconds, the Orb draws only four times a second, so the picture card stays free for the model.

## JARVIS must not trip over it (3.15.0)

The panel lies over the owner's apps and changes every second. For JARVIS:

- **How he knows it.** A browser window called "JARVIS Orb" that stays on top of the others. Edge and Chrome give the
  panel the Orb's name themselves, Opera takes the title of the page in it, so the page has that title too. The Orb's big
  window does not stay on top.
- **It is not part of the screen.** In every picture he takes, its place shows what the app in front shows there (Windows
  can draw a covered window), or an empty box where that can't be told. So it never makes "the screen changed" true (each
  new picture costs his model a minute or more), a click's own check does not see it, and he sees what he can click.
- **The window behind it counts as the one in front.** Otherwise, right after the owner typed in the panel, a password
  manager behind it would be in the picture, and every click would be refused with "The JARVIS Orb is in front". Before he
  clicks or types, JARVIS gives the keyboard back to the app behind it. When the owner is writing in the panel, he waits
  until nothing was touched for 5 seconds, at most a minute; then he leaves it and says so.
- **It steps aside.** When JARVIS has to click, drag, scroll or point under it, he first moves it to the other side of the
  screen, just as far from the edge. The next time it is in the way it goes back.
- **Bringing an app to the front** no longer makes a maximised window small, and works from the background too.
- The Orb's big window stays the owner's, as before. Rec leaves the panel out of a lesson.

An older JARVIS works with the panel too, only without these three.

## What can't be done

- The page can't choose where the panel opens (the browser puts it at the bottom right the first time), and can't flash
  the task bar.
- Windows with Edge can't be tested here. Tested as real windows on Linux, with the real JARVIS and a small real model:
  Chromium (the engine of Edge) with the Orb as an app window, and Opera 142 with the Orb in a tab. JARVIS's Windows calls
  in the Wine test space.
