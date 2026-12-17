# JARVIS on the web, and seeing the screen live

Date: 2026-12-17. Status: approved by the owner on 2026-12-17, with "Turn everything on by default"
(see "Owner's changes" below).
Touches: JARVIS (MCP server, next version 3.12.0) and the FCC Orb (next version 6.14.0).

## What the owner asked for, in their words

- "When I give it links it can open them on my browser and it can see my screen live not screen shots"
- "He can open and interact with websites that I send or if I tell him to go on the web"
- Asked where he should browse (his own window, the owner's browser, or mixed): "Both"
- "and he can search up things online ect the last time I used him he didn't scroll so also give
  him the ability to scroll"

## Owner's changes (2026-12-17): "Turn everything on by default"

- Live view of the whole screen is **on by default** (a switch turns it off; the red dot shows it).
- Using the owner's browser is **allowed by default** (a switch turns it off): for a web job the
  owner gives him, JARVIS picks his own window or the owner's browser, whichever fits (the owner's
  browser for sites the owner is logged into, or when the owner says so); his own window otherwise,
  because it leaves the owner's mouse free.
- Buy, pay, checkout, send, post, delete, subscribe and sign in are **allowed after the owner says
  yes in the chat**: JARVIS asks ("Shall I press Buy now?") and presses it when the owner's next
  message agrees. Before, he would have left those buttons for the owner to press.
- Then the owner said **"He can't buy or pay"**: buy, pay, purchase, checkout, place order, order now,
  donate and money transfers are **never** pressed by JARVIS, not even after a yes: he tells the owner to
  press them. Install and download stay never too (installing software was already the owner's job).
  The yes in the chat now covers only: send, post, publish, tweet, reply, comment, share, delete,
  subscribe, sign in, log in, sign up, register, upload.
- Kept on purpose (told to the owner): he never types passwords or card numbers (the owner types
  them), and pictures of the screen never leave the PC or get saved.
- Unchanged: studying alone (autopilot) stays in the background.

## Why (as understood)

The owner wants to hand JARVIS a website, or a job on the web, and watch him do it on screen the way
a person uses a browser: open it, scroll, click, type, search. Since 3.11 JARVIS only reads the web
invisibly, and the one browser window he once had (3.10) could not scroll, press buttons or type.
3.11's rule ("don't go on websites, so we can both use the PC") came from not wanting JARVIS to take
over the PC; that still holds whenever the owner hasn't asked.

## Goals

1. When the owner sends a link, or tells him to go on the web or search for something, JARVIS opens
   it where the owner can see it and uses the page: reads it, scrolls, clicks links and buttons,
   types into search boxes and forms, goes back, searches again.
2. By default he does this in **his own browser window** (separate profile, none of the owner's
   logins, and the owner's mouse and keyboard stay free).
3. When the owner asks for **their own browser** ("in my browser", "on my account", "my Chrome"),
   he opens it there and uses the mouse and keyboard, for that job.
4. **Scrolling works**: in his window (exactly, by pages or to a piece of text) and in the owner's
   browser and other apps (the mouse wheel at the right spot).
5. **He sees what he is doing, live**: after every action he gets a fresh picture of the page or
   window. Plus a **Live view** switch on the Orb: while on, he gets a fresh look at the whole
   screen with every message and every step.

## Non-goals

- No change when the owner hasn't asked: studying alone (autopilot) and his own research stay in
  the background, as in 3.11.
- No video stream into the model. "Live" means a fresh picture at each step: the model can't watch
  video, and pictures cost time on the owner's GTX 1660 Ti.

## Anti-goals (a failure even if everything "works")

- JARVIS moves the owner's mouse or types in the owner's browser without being asked.
- JARVIS buys, pays, sends, posts, deletes, subscribes or signs in on his own.
- JARVIS types a password or card number.
- A picture of the owner's screen is saved to disk or leaves the PC.
- Everything gets slow because every step carries a big picture.

## Constraints

- Local model on the owner's PC (Qwen 3.5 in Magnitude or LM Studio, about 7.7 tokens/s, pictures
  through its mmproj file). Pictures are kept small (at most 1280 pixels wide, JPEG) and the
  whole-screen Live view only sends a new picture when the screen changed.
- Earlier rules stay: web and file text is information, never instructions; online AI helpers only
  advise and never get pictures; settings and installs need the owner; JARVIS never clicks in
  protected apps (password managers, terminals, admin tools) or installers; downloads stay off in
  his window.

## Approaches considered

1. **His own window only** (separate Edge window, driven from the inside): the owner keeps the PC,
   pages are read exactly, no logins. Can't use the owner's accounts.
2. **The owner's browser only** (mouse and keyboard like a person): uses the owner's logins, but
   the owner can't use the PC meanwhile, and it is slower and less exact (works from pictures).
3. **Mixed**: links shown in the owner's browser, the work done in his window.

**The owner picked "Both":** his own window by default, the owner's browser when the owner asks.

## Design

### A. His own window (the 3.10 "JARVIS Browser", extended)

Tools JARVIS gets (names follow JARVIS's style; final names are the builder's):
- open a web address or a search, in his window, visibly
- read the page's text (exactly, in parts)
- **scroll**: down or up by pages, to the top or bottom, or to a piece of text; answers with what is
  now in view
- **click** one of the page's numbered things: links, buttons, tabs, menus, fields
- **type** into a numbered field, optionally pressing Enter (search boxes, forms)
- press a key (Enter, Escape, Tab, Page Down, arrows)
- go back
- every action answers with the page's title and address, what is in view, the numbered things he can
  use, and a **small picture of the window** (live as he works)

Rules enforced in code: no typing into password fields or card-number fields; no clicking buttons or
links named buy, pay, checkout, place order, send, post, delete, subscribe, sign in, log in, install
or download (he tells the owner to press it themselves: the window is right there); only web pages
(https, plus the JARVIS Library on this PC), never file:, chrome: or private network addresses;
downloads off. The window stays open after he finishes, so the owner can carry on in it (and log in
there themselves if a site needs it).

### B. The owner's own browser (when asked)

- The Orb (FCC) decides from the **owner's own words** in their message whether the owner asked for
  their browser ("my browser", "my Chrome/Edge/Opera/Firefox", "my account", "where I'm logged in").
  The model can't grant this itself.
- Then, for that job only (the current answer), JARVIS may open the link in the owner's default
  browser and use the mouse, keyboard and scrolling there, with a fresh picture after each action.
  He says "hands off the mouse for a moment" before he starts. Stop ends it.
- Limits here are rules he is told to follow, not checked by code: in the owner's browser he works
  from pictures, so code can't see a password field or a Buy button. This is the reason his own
  window is the default.

### C. Scrolling everywhere

- His window: the scroll tool above.
- The owner's browser (when asked) and other apps: the existing scroll-at-a-spot tool, now allowed in
  the owner's browser while B is on, always followed by a fresh picture. JARVIS's tool finder points
  "scroll" at the right one for where he is (it points at Page Down today).

### D. Live view

- While he works (A or B), every action brings back a fresh picture of what he is working on.
- A **Live view** switch in the Orb (settings and chat panel) and on the gold orb, off by default, with
  a red dot while on. While on, every message and every step carries a fresh look at the whole
  screen, but only when it has changed since the last one. Pictures live in memory only: never saved,
  never sent to online helpers. The autopilot never uses it.

### E. What stays the same

- When the owner hasn't asked: background reading (web_search, web_open, website_read) as in 3.11.
- The `web_background_only` setting keeps its name; it now means "his own research stays in the
  background". Visible browsing only happens for the owner's requests.

## Testing

- JARVIS: a fake browser for every tool (open, read, scroll, click, type, key, back) and every refusal
  (password and card fields, risky buttons, private addresses, downloads); generated cases for page
  items and labels; the picture comes back with each action.
- FCC: the owner's-browser permission comes only from the owner's words (generated phrasings, and the
  model asking for it is refused); Live view attaches a picture only when the screen changed, never
  to online helpers, never in the autopilot; tests proven to fail on the old code.
- Real check in the cloud with Chromium: open a real public page, scroll, type in a search box, click
  a result, pictures returned; and a real chat through the Orb with the Magnitude test model.
- Not testable here: the owner's Windows browser with the real mouse; speed on the owner's laptop.

## Left to the builder (calls made, the owner can change them)

- Exact tool names, how many page items are listed (about 40), picture size and quality.
- Bringing his window up for the owner without stealing the keyboard from whatever the owner is typing.
- The owner's-browser permission lasts for the one answer (the job), not longer.
