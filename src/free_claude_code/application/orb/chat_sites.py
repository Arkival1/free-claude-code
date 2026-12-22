"""The websites JARVIS may use in this chat, as the owner told him.

The owner (2026-12-22): "on webpages he can only read unless I tell him he can use the website".
JARVIS keeps that rule himself (web_rules.py, his 3.14) and reads the owner's own list ("Websites he may
always use") from the Orb's settings. This is the rest: what he said in this chat (website_words.py), passed
on to JARVIS with each of his messages and taken back when the answer ends.
"""

import json
import re
from collections.abc import Sequence
from typing import Any

from .website_words import ANY, THIS, WebsiteWords, sites_in, website_words

ONLY_READ = "-"  # "only read": then his own list doesn't count in this chat either
WHERE = 'the Orb\'s settings (the gear), under "Websites he may always use"'
# Tools that show one page: its address is what "this website" means next.
PAGE_TOOLS = re.compile(r"(?:browser_\w+|web_(?:open|click|read|back)|website_read)")
# His own words (JARVIS's web_rules.py and jarvis_browser.py): he was refused, and a page he only reads.
_REFUSED = re.compile(r"\bOn ((?:[\w-]+\.)+[a-z]{2,}|localhost) JARVIS only reads")
ONLY_READS_HERE = "You only read here"


def _name(site: str) -> str:
    """The name people say for a website: "shop.ikea.co.uk" -> "ikea"."""
    parts = site.split(".")
    if len(parts) > 2 and len(parts[-1]) == 2 and len(parts[-2]) < 4:
        return parts[-3]
    return parts[-2] if len(parts) > 1 else site


def told(answer: str) -> dict[str, Any]:
    """What a tool of JARVIS says itself: {"ok": true, "result": {...}} or {"ok": false, "error": "...",
    "ask_the_owner": "..."}. Only these fields count: a page's words can look like anything."""
    try:
        said, _ = json.JSONDecoder().raw_decode(answer.lstrip())
    except ValueError, RecursionError:
        return {}
    if not isinstance(said, dict):
        return {}
    if said.get("ok") is False:
        asks = said.get("ask_the_owner")
        return {
            "error": str(said.get("error")),
            "ask_the_owner": asks if isinstance(asks, str) else "",
        }
    result = said.get("result")
    return result if isinstance(result, dict) else {}


def this_site(answer: str) -> str:
    """Which website "this website" turned out to be: JARVIS says it when the answer ends."""
    said = told(answer).get("this_site")
    return said if isinstance(said, str) else ""


class ChatSites:
    """One chat's websites. New chat: he only reads again."""

    def __init__(self) -> None:
        self.clear()

    def clear(self) -> None:
        self.chat: list[str] = []  # what he may use in this chat
        self.only_read = False  # he said "only read"
        self.page = ""  # the website JARVIS was on in his last answer
        self.refused = ""  # one he wanted to use there, but could only read
        self.said = WebsiteWords()  # what the last message said
        self._tell = ""

    def hear(
        self, text: str, last_reply: str = "", always: Sequence[str] = ()
    ) -> list[str]:
        """The owner's message: the websites JARVIS may use for this answer. always: the owner's own list."""
        said = self.said = website_words(text, last_reply)
        page, self.page, self.refused = self.refused or self.page, "", ""
        self._tell = ""
        if said.only_read:
            self.chat, self.only_read = [], True
        gone = {_name(site) for site in said.stop}
        self.chat = [site for site in self.chat if _name(site) not in gone]
        if listed := [site for site in always if _name(site) in gone]:
            self.only_read = True  # his list doesn't count now, but the others on it do
            self.chat += [s for s in always if s not in listed and s not in self.chat]
            self._tell = (
                f"{listed[0]} is on the owner's list of websites you may always use. In this chat you only "
                f"read there; he takes it off the list in {WHERE}. Tell him that."
            )
        for site in said.chat:
            if site == THIS and page and not said.finds:
                site = page
            if site not in self.chat:
                self.chat.append(site)
        if said.always:
            every = " (a * there means every website)" if ANY in said.chat else ""
            self._tell = f"This chat is covered. For always the owner writes it in {WHERE}{every}. Tell him that."
        passed = [ONLY_READ] if self.only_read else []
        return list(dict.fromkeys([*passed, *self.chat, *said.now]))

    def seen(self, tool: str, result: str) -> None:
        """A tool's answer: the page JARVIS is on now."""
        shows_page = bool(PAGE_TOOLS.fullmatch(tool.split("__")[-1]))
        if not shows_page and "JARVIS only reads" not in result[:600]:
            return  # most tools have nothing to do with websites
        said = told(result)
        if refused := _REFUSED.search(str(said.get("error", ""))):
            self.refused = refused[1]
        elif shows_page:
            address = said.get("url") or said.get("address") or said.get("opened")
            for site in sites_in(str(address)):
                if site != "localhost":  # on this PC he only opens his own Library
                    self.page = site
            if ONLY_READS_HERE in str(said.get("next")):
                self.refused = ""  # he went on: not just a look at Google

    def answered(self, site: str) -> None:
        """The answer is over. site: the website "this website" turned out to be, if he used it."""
        if site and THIS in self.chat:
            self.chat = [s for s in self.chat if s not in (THIS, site)] + [site]

    def note(self) -> str:
        """What JARVIS should know about it with this message."""
        lines = [self._tell] if self._tell else []
        named = [site for site in self.chat if "." in site]
        if ANY in self.chat or named:
            which = "any website" if ANY in self.chat else ", ".join(named)
            lines.insert(
                0,
                f"The owner lets you use {which} in this chat: press, type and search there.",
            )
        return " ".join(lines)
