"""Steps on web pages: going on is fine, going round in circles is not.

Every step costs a slow local model many seconds, and it reads the whole page again. So when a step on a
page brings exactly the answer it brought before (click, scroll, click, scroll, and nothing changes), the
model gets one line instead of the page, and after a few such steps in a row the Orb asks for the answer.
The same step twice in a row is stopped in brain.py, unless the first one led to another page: "Next" often
has the same number on every page.
"""

import json
import re
from collections.abc import Mapping
from typing import Any

from .chat_sites import PAGE_TOOLS, told

CIRCLE = 3  # so many steps in a row without anything new
SAME_AGAIN = (
    "(The same answer as before: that changed nothing. Don't do it again. Use what you already have, try "
    "something else, or answer the owner.)"
)
_PAGE = ("url", "part", "text", "in_view", "items")
_GOES = re.compile(r"(?:browser|web)_(?:click|back)")


class Circles:
    """What JARVIS's steps on web pages brought."""

    def __init__(self) -> None:
        self.went_on = False  # his last step led to another page
        self._address = ""
        self.begin()

    def begin(self) -> None:
        """A new message of the owner, or the older talk is gone: any page is worth reading again."""
        self.steps = 0  # in a row, without anything new
        self._had: set[tuple[str, str, str]] = set()
        self._page = ""  # the page he saw last

    def answer(self, name: str, arguments: Mapping[str, Any], result: str) -> str:
        """What the model gets for this step."""
        tool = name.split("__")[-1]
        self.went_on = False
        if not PAGE_TOOLS.fullmatch(tool):
            return result  # a click on the desktop says "done" whatever it did
        said = told(result)
        address = str(said.get("url") or said.get("address") or "")
        if address:
            self.went_on = self._address not in ("", address) and bool(
                _GOES.fullmatch(tool)
            )
            self._address = address
        page = json.dumps([said.get(p) for p in _PAGE]) if said.get("url") else ""
        same = page in ("", self._page)
        self._page = page or self._page
        step = (tool, json.dumps(arguments, sort_keys=True, default=str), result)
        if step not in self._had:
            self._had.add(step)
            self.steps = 0
            return result
        if tool == "browser_look":  # he asks to see it: waiting while a page loads
            return result
        self.steps += 1
        if not same:  # he was on another page and came back
            return result
        return f"{result}\n{SAME_AGAIN}" if "error" in said else SAME_AGAIN
