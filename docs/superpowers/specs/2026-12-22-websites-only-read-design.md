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

## How the owner tells him

| He says, in the Orb | It holds |
|---|---|
| "you can use this website", "you can use amazon.com", or yes to "May I use amazon.com?" | this chat |
| "click the pricing tab", "type hello in the box" | this answer |
| "you can always use amazon.com", or a line in the Orb's settings | for good, until he takes it away |
| "only read", "don't use amazon.com" | takes it back |

Only the owner's own typed or spoken words count, read by the Orb, never the model's. JARVIS gets it with the
permissions he already gets for each message (`orb_owner_grants`, with the Orb's key), and it ends with the answer. The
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

## In the owner's own browser

Windows UI Automation says what is under the mouse, whether it is part of the page, and the page's address (Chromium's
`GetValueAttributeAsBstr`: a document's value is its URL, a link's value is where it goes). Moving, scrolling, tabs,
the address bar, find, back and the page keys always work. A click on a link works. Other clicks, typing, paste, Enter
and dragging in a page need a site he may use. When Windows does not say (UI Automation not installed), the window's
title must name such a site; otherwise he only reads, and says how to fix it.

## The owner's browser test (START_JARVIS, 4)

It used to need a YouTube link and a converter website. Now it runs by itself: his window opens, reads, scrolls and
follows a link; a button and typing are refused on an ordinary site; both work on a Reddit-like site and after "you can
use this website"; Buy is never pressed. Then one look at the real internet. Every line says OK or what to do.

## Not in this version

- Private message websites (WhatsApp Web, Telegram Web) are not on the list; the owner can add them.
- Pages inside pages (iframes) stay unreadable by number, as before.
