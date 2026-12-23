FCC + JARVIS ORB UPDATE
=======================

This updates FCC (Free Claude Code) and the JARVIS voice Orb only.
It does NOT touch your JARVIS folder. JARVIS has its own update download.

1. Close the JARVIS Orb window (FCC itself is stopped automatically).
2. Double-click UPDATE_ORB.bat. Do not run it as administrator.
3. When it says ALL DONE, double-click "JARVIS Orb" on your desktop.

What it installs: FCC with the orb (no coding agents), the offline Jarvis
voice (Kokoro) and ears (Whisper), YouTube audio download for JARVIS's
video notes, and the speaker model that tells people apart in transcripts.
After the first run everything works on this PC.

New in 6.18: the side panel. See what JARVIS does while you do something else.
- Send JARVIS a message and a narrow window comes up at the side of your screen.
  It stays on top when you click another window.
- The top line says in one word and a colour how it stands: Working (gold),
  Done (green), He needs you or He asks you something (orange), Not finished
  (orange), Stopped (grey), Something went wrong (red). With the time and the
  step he is at.
- Below it: the chat, what he does step by step, and what he thinks, word by
  word while he thinks it. Longer jobs (research, downloads) show their bar.
- Tell him what to do next in the box at the bottom. Stop ends what he is doing
  at once, also in the middle of a thought.
- Minimise the Orb, don't close it: the panel belongs to it. "Open the Orb" in
  the panel brings it back.
- Drag it where you want it and make it as big as you like: it comes back that
  way. Don't want it? Close it with its X and it stays away. The "Side panel"
  button at the top of the Orb brings it back, and says why if it can't.
- In the Orb too: his thoughts and steps show in the chat while he works, and
  under each answer you can open "What he did and thought".
- You can send the next message as soon as his answer is there: he stops
  talking and starts on it.
- A message that went wrong stays in the chat with the reason.
Best with JARVIS 3.15 (its own download): he looks through the panel, and it
steps aside when he has to click under it. The panel needs Edge or Chrome 116
or newer (Windows 11 has it); Opera works too.

New in 6.17: on websites JARVIS only reads, unless you tell him he can use one.
- Any website: he opens it, scrolls, reads and follows links. He presses no
  other buttons and types nothing there.
- Reddit, Instagram, Facebook and sites like them, and search engines: he also
  searches, goes to communities, sorts and opens posts.
- Send him there in your own words: "go on ig", "open facebook", "search up
  blender on reddit", "find a community about my laptop", "check insta".
- Another website: say "you can use this website" (or its name), or yes when he
  asks "May I use ...?". That holds for this chat. "Only read again" takes it
  back, and so does New chat.
- "Click the pricing tab" or "type ... in the search box" is enough for that
  one job.
- For always: press the gear, "Websites he may always use" (* means every
  website). That list also counts in Pi and in LM Studio's own chat.
- The same rule holds in your own browser with the mouse and the keyboard.
- As before he never buys or pays, never types passwords, and asks before he
  sends, posts, joins, follows, likes, deletes or signs in.
- Your yes counts every time. His question ("Shall I press Join?") now always
  stands in his answer, also when the model forgets to ask it.
- "Next page" again and again, back twice, three boxes further: he can do that
  now. When nothing on a page changes any more he stops and answers you.
Needs JARVIS 3.14 (its own download). To check it on your PC: START_JARVIS.bat
in the JARVIS folder, 4 (TEST BROWSER).

New in 6.16: JARVIS uses the skills you give him.
- A skill is a small text with your steps for a job. You add them in the new
  JARVIS Custom Files app (it comes with JARVIS 3.13, its own download). In the
  Orb, just ask: JARVIS picks the right skill from what you say, reads your
  steps and does them. Under his answer you see which one it was ("Used: your
  skill shop-report").
- A skill from GitHub: press the gear, paste the address under "Add from link"
  and press Install. It goes in your own Skills folder, beside the ones you
  made. One you already have is never changed, and programs are left out. For
  just one skill of a big pack, open its folder on GitHub and paste that
  address.
- Skills wait for your press on Install, because JARVIS does what they say:
  only add skills from people you trust. Guides and datasets still go in as
  soon as you paste them.
- A link to one folder now adds only that folder (before: everything).
Needs JARVIS 3.13 (its own download).

New in 6.15.3: a deleted study is really gone.
- Delete a study and its card leaves the Activity panel at once. Together with
  JARVIS 3.12.3 the notes he saved while studying it go too, so he no longer
  tells you that a deleted study is running.
- "Stop, delete it" in the chat works on a study he is still doing. He asks you
  once; "yeas" and "yea" count as a yes too.
- The Activity feed is yours again: the Orb asked JARVIS for the set-aside list
  every 30 seconds while he was paused, and each time showed up as "Used
  workflow_status".
Needs JARVIS 3.12.3 (its own download).

New in 6.15.2: fixes from your live test.
- "Stop it", "delete it" or "carry on with ..." about a study or project gives
  JARVIS the right tools at once, so he doesn't have to load them first.
  (Deleting still asks you first.)
- At the start of a chat JARVIS gets what is in progress and what is set aside
  right now.
- The set-aside list updates as soon as JARVIS sets something aside, carries
  it on or deletes it from the chat.

New in 6.15.1: "Autopilot" is now called "JARVIS studies on his own".
- Pause it while he is in the middle of something and a Cancel button sits
  next to Resume. Cancel sets that study or project aside: his notes and how
  far he got are kept, and he never goes back to it by himself.
- The set-aside list under the bar has Carry on (he continues from where he
  stopped) and Delete (it asks first, then that topic's own notes go to the
  Recycle Bin). You can also say "carry on with ..." or "delete ..." in the
  chat; he only deletes on your word.
Needs JARVIS 3.12.2 (its own download).

New in 6.15: faster replies, your notes, both model apps.
- Faster: the start of every message JARVIS sends stays the same, so Magnitude
  and LM Studio reuse what they already read instead of reading the whole chat
  again (in our test Magnitude read a follow-up message in about 1 second
  instead of 9 to 13). He adds a new tool only when he needs it (that message
  is read in full once).
- JARVIS uses your notes by himself: with each message he looks in your
  Obsidian notes and Database for what matches and answers from it (gear:
  "Use my notes automatically", on).
- Magnitude and LM Studio both work: pick a model from either in the gear.
  Switching frees the other app's memory (gear: "Free the other app's memory
  when I switch", on).
- The Orb keeps its own list of JARVIS's tools, so it starts JARVIS even
  without LM Studio.
- When JARVIS studies alone with your desktop apps, he sees the screen again
  after each click or typing (Live view rules: never saved, never from
  password managers).
- Web search (with JARVIS 3.12.1): say "look up ..." or "find out ..." and he
  gathers what the best pages say, with the sources. No test or quiz. Say
  "save it" and it becomes a note in Obsidian.
Best with JARVIS 3.12.1 (its own download).

New in 6.14.2: GitHub Copilot is removed from FCC (you asked): it is gone from
the Providers page, and its add-on library is no longer installed.

New in 6.14.1: when Magnitude is short of memory, the Orb says so plainly
(how much the model needs and how much is free) and what to close: LM Studio
if it's open (a model loaded there holds memory too), and big programs.

New in 6.14: JARVIS uses websites on your screen. Send him a link, or say
"go on the web" or "search for ...": he opens it in his own browser window
and scrolls, clicks, types and goes back, seeing each step as he goes. He uses
your own browser when you ask (gear: "JARVIS may use my browser", on).
Live view (gear, on): he gets a fresh look at your screen with each message
and step, only when it changed; a red "Live" light shows in the chat. The
pictures stay on this PC and are never saved. Your rules: he never buys or
pays, never types passwords or card numbers, and asks first before he sends,
posts, deletes or signs in (say yes in the chat and he presses it).
Best with JARVIS 3.12.0 (its own download); without it the Orb works as before.

New in 6.13: JARVIS can think with MAGNITUDE's models. Open Magnitude, then
in the Orb press the gear, Model, and pick a model marked "(Magnitude)", e.g.
your Qwen4 35B. JARVIS keeps all his tools and his Obsidian memory. The Orb
remembers your pick after a restart, opens Magnitude if it is closed, and
reads how much the model can hold. New "Thinking" choice next to Model:
Auto (thinks for bigger jobs only), Off (fastest), On. LM Studio still works
as before: pick "(loaded model in LM Studio)" to go back.
Best with JARVIS 3.11.1 (its own download): his video notes, self-quiz and
Model Test then use the same Magnitude model.

New in 6.12: screenshots JARVIS finds in your JARVIS Database show up in the
chat (click one to make it bigger); studying alone uses the web in the
background only, never your browser; 13 fixes (an AI helper's odd answer, a
damaged settings file, LM Studio's tool list saved by Notepad, Add from link
safety, a tool server that is slow to start, Update all stuck on "installing").
With JARVIS 3.11 (its own download): your Database folder, Godot
projects, "study this video", and the web in the background only.

New in 6.11.2: study hours accept only real times (not 25:00 or 09:75).
New in 6.11.1: Add from link refuses links with names GitHub would not allow.

New in 6.11: saving to Obsidian never loses a long chat (big saves are split
into several notes); the memory guard uses the size LM Studio really loaded
(50K), not the model's maximum; LM Studio errors are shown as one plain line
that says what to do; Stop works from the first second; text you type while
JARVIS is busy is kept; the Activity panel animates smoothly; studying alone
works with Think on and never fights you for the mouse.
(6.11 was best with JARVIS 3.10.5.)
