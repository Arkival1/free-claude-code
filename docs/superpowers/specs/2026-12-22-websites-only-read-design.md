# Websites: JARVIS only reads, except where the owner lets him do more

JARVIS 3.14.0 and Orb 6.17.0.

## What the owner asked (2026-12-22)

> can you make sure browser tests work and that he has full control over the mouse and webpages but only to read on
> webpages but on Reddit or something else like Reddit like ig or facebook he can click go to communities search up
> stuff but on webpages he can only read unless I tell him he can use the website

## The rule

| Where | What JARVIS may do |
|---|---|
| Any website | Open it, scroll, find words, read, go back, follow links, close or refuse pop-ups, "show more" |
| Reddit, Instagram, Facebook and the like; search engines | Also press buttons, search, type, open communities |
| Another website, after the owner says he may use it | The same as Reddit |
| Everywhere, always | Never buys, pays, installs or downloads; never types passwords or card numbers; never answers "are you a person?" checks; asks before he sends, posts, deletes, signs in, follows, joins, likes or votes |

- The rule is worked out from the page he is on at the moment he acts, so a link from Reddit to a news site means: only
  read there.
- It holds in his own window (`browser_*`) and in the owner's own browser (the desktop tools). The mouse and keyboard
  in every other app stay as they are.
- "Like Reddit": Reddit, Instagram, Facebook, Threads, X, TikTok, YouTube, Pinterest, Tumblr, LinkedIn, Quora, Discord,
  Twitch, Snapchat, Bluesky, Mastodon, Lemmy, Steam Community. Forums, shops and news are not on it: he says the word.
- A page on this PC (`localhost`, `127.0.0.1`) is a website called `localhost`, whatever name it uses. The Orb's own page
  stays the owner's: settings, keys and installs are there. A page JARVIS made himself in his workspace he may try out.
- A drop-down list: he sees what is chosen and what else there is, and picks where he may use the website. A choice that
  says "Delete" asks first, like a button.

## How the owner tells him

| He says, in the Orb | It holds |
|---|---|
| "you can use this website", "you can use amazon.com", or yes to "May I use amazon.com?" | this chat |
| "click the pricing tab", "type hello in the box" | this answer, on the one website he is on |
| A line in the Orb's settings, "Websites he may always use" (`*`: every website) | for good, until he takes it out |
| "only read again", "don't use amazon.com" | takes it back, for this chat also what is on the list |

Only the owner's own typed or spoken words count, read by the Orb, never the model's. JARVIS gets it with the
permissions he already gets for each message (`orb_owner_grants`, with the Orb's key), and it ends with the answer.
"This website" is exactly one: the one JARVIS just asked about or was refused on, or else the page of the last answer, or
else the first website he then uses, and JARVIS tells the Orb which one that was. "You can always use amazon.com" said in the chat holds for this chat, and JARVIS points to the
list: something misheard must not stay for good. New chat takes back everything that was said. The
list "for good" stands in `~/.fcc/orb_brain.json` (`web_sites`), which JARVIS reads himself, so it also holds in LM
Studio's chat and in Pi, where no spoken permission can reach him. When he works alone he still gets no browser at all.

## What the real browser showed (JARVIS 3.13.0, Chromium, 2026-12-22)

1. Links whose headline has "delete", "pay" or "install" in it were refused ("How to pay less for heating").
   A link opens a page: what counts is where it goes (checkout, log out, a file) and short labels that are the order
   itself ("Buy now", "Log in").
2. Enter in a comment box posted without asking. Enter in a message box now asks, as it does in desktop apps.
3. After a button whose answer takes a moment, and on pages that build themselves (YouTube came out empty), he looked
   too early. He now waits until the page has stopped changing, a few seconds at most.
4. Search boxes and buttons inside web components were not seen at all. Reddit builds its search box, Join and Vote
   that way. Icon buttons had no name (Instagram writes it on the picture inside).
5. Reddit asks this machine to prove a person is there. JARVIS never answers that: he asks the owner to do it in his
   window. The same for a page that wants a login.
6. Drop-down lists ended in "The page did not work".

In a window with a real mouse (Chromium, and the real Opera 142 for Linux, the owner's browser):

7. Browsers finish an address from their history: "reddit.com/" went to an old post. What they add is taken away before
   Enter.
8. A box filled by its name did not get the keyboard, so the Enter after it searched nothing.
9. The first answer to "what is under this point" is a guess. Where a cookie banner lies on a link it was the link, and
   the click would have pressed the banner. JARVIS asks twice.
10. An opened drop-down list lies over the page in a window of its own: its choices were not recognised.
11. Password boxes were known only by the word "password" in their name, also in Rec. Windows says which ones they are.
12. A page that changes while he looks ended the whole look with an error. He looks again.

With the owner's own way of talking:

13. "Go on ig and look for godot artists" brought the Godot tools, "check insta" none at all, and "open Instagram" searched
    Google for the word. JARVIS's finder now knows the website by the name people use (`web_places.py`) and says when it
    is sure of it; then the Orb gives him his window's tools with the message, as with a link. Only going there or doing
    something there counts: "write a caption for instagram" and "find my notes on reddit" open nothing.
14. A real small model that had found what it looked for went on: click, scroll, click, scroll, on a page that no longer
    changed. A step that brings exactly the answer it brought before now comes back as one line instead of the whole
    page, and after three of them in a row the Orb asks for the answer (`circles.py`). The other way round, the Orb stopped
    the same step twice in a row, also when "Next" had the same number on the next page: that goes on now, and so do keys
    like Page Down and Tab. The same button on the same page still counts once: it would like and unlike.
15. The same model was refused in the shop and went on with a search for that one website, as he is told to. Words with a
    colon in front ("site:ikea.com red lamp") were taken for a strange address and refused. And "you can use this website"
    after that search meant Google.
16. A page that didn't open ended in "The page did not work", with a tool that no longer exists. He says why in plain
    words, and when something covers a button he says that.
17. The same model on Reddit answered "join it" with "I'll wait for the owner's response", without a question: the yes
    after it was a yes to nothing, and he was refused again. JARVIS now sends the exact question with every refusal that
    waits for a yes (`ask_the_owner`), the Orb puts it under the answer when it isn't in it, and the yes to it counts
    whatever the button is called (`ask_first.py`). "Join it" is a yes as well, when joining is what he asked about.
18. The list "Websites he may always use" emptied itself on the page every 15 seconds: the page took it from an answer
    that has no list in it. It was saved, but the next website the owner typed would have replaced all the others. The
    page now asks one place only, and only the newest answer counts.

## In the owner's own browser

Windows UI Automation says what is under the mouse, whether it is part of the page, and the page's address (Chromium's
`GetValueAttributeAsBstr`: a document's value is its URL, a link's value is where it goes). Moving, scrolling, tabs,
the address bar, find, back and the page keys always work. A click on a link works. Other clicks, typing, paste, Enter
and dragging in a page need a site he may use. In the address bar he types addresses and searches only, never `javascript:`
or the browser's own pages. When Windows does not say what is there (UI Automation not installed), he only looks and
scrolls, whatever the website is, and says how to fix it.

## The owner's browser test (START_JARVIS, 4)

It used to need a YouTube link and a converter website. Now it runs by itself, in three parts, and every line says OK or
what to do:

1. His own window, on test pages: he reads, scrolls and follows a link; a button and typing are refused on an ordinary
   site; both work on a Reddit-like site and after "you can use this website"; Buy is never pressed.
2. The real internet: Wikipedia, Google, Reddit, Instagram, Facebook.
3. The mouse and the keyboard in the owner's own browser, on a page that tells what really happened on it.

The same rules are tested by themselves with a real browser (`tests/test_v3140_real_browser.py`) and with a real mouse,
keyboard and window (`tests/test_v3140_owner_window.py`). Only Windows itself is missing there: what it would say was
checked against Chromium's source.

## Not in this version

- Private message websites (WhatsApp Web, Telegram Web) are not on the list; the owner can add them.
- Pages inside pages (iframes) stay unreadable by number, as before.
