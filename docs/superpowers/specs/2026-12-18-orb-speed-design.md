# Faster replies: the Orb and Magnitude reading less — design (short)

Date: 2026-12-18. Builds FCC 6.15.0.

## Intent (the owner's words)

"Its replies are a little bit slow, make it faster, make the architecture complement FCC and Mag so they run
faster." The owner runs the Orb on Magnitude with a 35B model on a 16 GB laptop with a 6 GB GPU (about 7.7
words a second).

## What was measured (the cloud box, Magnitude 0.3.36, a 2B test model)

- Magnitude keeps what it has already read and reuses it, but only while the **start of the request is
  identical**. Same start, one new line: 0.4 to 2.7 s (3,618 tokens reused, 27 read). One change at the start:
  12.7 s (nothing reused, 3,659 read).
- In Qwen's chat format the **tool list comes first**. Changing one tool out of three: nothing reused.
- A different request in between does **not** wipe it: Magnitude kept the conversation and reused it after.
- A real Orb chat on Magnitude, three turns: 4,710 tokens read, then 5,350 (0 reused), then 5,163 (308
  reused). Every message rereads the whole conversation. The causes, all in `brain.py`:
  - the time to the minute in the system message;
  - the tool finder's hint in the system message;
  - the Obsidian memory note in the system message;
  - a different set of tools, in a different order, for each message.
- On the owner's laptop the 35B model reads far slower than the 2B does here, so each reread is likely a minute
  or more before the first word.

## Goals

1. **Same opening every time.**
   - The system message holds only what never changes in a session: the skills text and the tool index.
   - The time, the tool finder's hint, the memory note, link notes and similar go in a short note at the start
     of the owner's message as sent to the model. They are stored in the history exactly as sent, so the next
     request starts the same. The chat the owner sees still shows only their own words.
2. **A tool kit that only grows.**
   - The first message picks tools as today.
   - Later messages keep the same tools in the same order and add a newly needed tool at the end. A tool loaded
     with `load_tools` stays too.
   - The kit carries over to New chat, so a new chat reuses the cached opening as well.
   - When the kit reaches a cap (about 40), New chat starts a fresh kit.
   - A model still only sees tools that fit; it just keeps the ones it already saw.
3. **Lighter Live view pictures.**
   - Live view frames go to the model at most 896 px wide (today 1280), about half the picture tokens and the
     time to read them.
   - JARVIS's own screenshots and the owner's own pictures are unchanged.
4. **Proof.**
   - The same three-turn measurement, before and after, on the real Magnitude here.
   - The doctor's Magnitude check reports how much of a second message Magnitude reused.

## Non-goals

- Changing models or Magnitude's settings from FCC.
- Speed tricks that cut what JARVIS can do: fewer skills, no Live view, a shorter memory.

## Anti-goals

- The opening changes from one message to the next in a normal chat.
- The owner sees notes in the chat that he didn't type.
- LM Studio, or a JARVIS older than 3.12, behaves worse than before. LM Studio reuses its cache the same way,
  so it also gets faster.

## Approaches

- **Picked:** keep the opening identical and let only the end change. It costs nothing in quality, helps
  Magnitude and LM Studio alike, and the speed-up grows with the conversation.
- Smaller prompts only (fewer skills and tools): faster on the first message, still rereads every time. Rejected.
- A smaller model: the owner's choice in Magnitude, not FCC's.

## Left to the builder

- The exact kit cap.
- Where the note sits in the user message. It must be stored exactly as sent.
- Resizing frames in FCC: Pillow if FCC has it, otherwise JARVIS sends a smaller frame.
- Keeping the existing tests: the hint and memory tests change from "in the system message" to "in the
  note".
- Measuring `timings.cache_n`, which Magnitude returns with each answer.
