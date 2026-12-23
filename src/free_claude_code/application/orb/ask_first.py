"""JARVIS's question to the owner is really asked, and the owner's yes fits it.

What JARVIS does in the owner's name (send, join, delete) waits for his yes, and so does a website he only
reads. His tools then say what to ask: "ask_the_owner": "Shall I press Join?" (his 3.14). A small model often
answers "I'll wait for the owner" and asks nothing: the owner's "yes" is then a yes to nothing, and JARVIS is
refused again, round and round. So the Orb puts the question under the answer when it isn't in it, and knows
which yes belongs to it, whatever the button is called.
"""

import re

from .chat_sites import told
from .owner_words import approves_risky, questions_in, says_yes
from .website_words import website_words

# JARVIS's own questions (his web_rules.py): "May I use ikea.com?", "May I use ikea.com and press Subscribe?"
_WEBSITE = re.compile(r"May I use .+?(?: and press (?P<button>.+))?\?")
_BUTTON = re.compile(r"Shall I press (?P<button>.+)\?")
_USES = re.compile(r"\b(?:us(?:e|ing)|press|click|tap|type|fill|do)\b", re.IGNORECASE)


class AskFirst:
    """What JARVIS has to ask the owner before he may go on."""

    def __init__(self) -> None:
        self._address = ""  # the page JARVIS saw last
        self.begin()

    def begin(self) -> None:
        """A new message of the owner: what was asked before is answered."""
        self.question = ""
        self._at = ""  # the page he was on when he was told to ask
        self._asked_in = ""  # the answer in which the owner read it

    def seen(self, result: str) -> None:
        """A tool's answer: he is told to ask, or he went on to another page (then he found another way)."""
        said = told(result)
        if "error" in said:
            if question := said.get("ask_the_owner"):
                self.question, self._at = question, self._address
        elif address := str(said.get("url") or said.get("address") or ""):
            if self._at and address != self._at:
                self.question = ""
            self._address = address

    def asked(self, reply: str) -> str:
        """The answer as the owner gets it: with the question in it."""
        if not self.question:
            return reply
        if not self._asks(reply):
            reply = f"{reply}\n\n{self.question}".lstrip()
        self._asked_in = reply
        return reply

    def _asks(self, reply: str) -> bool:
        """JARVIS asks it himself, in his own words."""
        questions = questions_in(reply)
        website = _WEBSITE.fullmatch(self.question)
        if website:
            allows = website_words("yes", reply)
            if not (_USES.search(questions) and (allows.chat or allows.now)):
                return False
            if not website["button"]:
                return True
        if approves_risky("yes", questions):
            return True
        if not (named := website or _BUTTON.fullmatch(self.question)):
            return False
        button = rf"(?<!\w){re.escape(named['button'])}(?!\w)"
        return bool(re.search(button, questions, re.IGNORECASE))

    def agreed(self, text: str, last_reply: str) -> bool:
        """The owner says yes to it: JARVIS may press it. (A website alone is heard in website_words.py.)"""
        if not self._asked_in or last_reply != self._asked_in:
            return False  # he never read it, or something else came after it
        website = _WEBSITE.fullmatch(self.question)
        return not (website and not website["button"]) and says_yes(text)
