"""Going round in circles on a web page: click, scroll, click, scroll, and nothing changes.

Every step costs a slow local model many seconds, and it reads the whole page again. So when a step on a
page brings exactly the answer it brought before, the model gets one line instead of the page, and after a
few such steps in a row the Orb asks for the answer (brain.py). The same step twice in a row is stopped
there already.
"""

import json
from collections.abc import Mapping
from typing import Any

from .chat_sites import PAGE_TOOLS, told

CIRCLE = 3  # so many steps in a row without anything new
SAME_AGAIN = (
    "(The same answer as before: that changed nothing. Don't do it again. Use what you already have, try "
    "something else, or answer the owner.)"
)
_PAGE = ("url", "part", "text", "in_view", "items")


class Circles:
    """The steps on web pages for one message of the owner."""

    def __init__(self) -> None:
        self.steps = 0  # in a row, without anything new
        self._had: set[tuple[str, str, str]] = set()
        self._page = ""  # the page he saw last

    def answer(self, name: str, arguments: Mapping[str, Any], result: str) -> str:
        """What the model gets for this step."""
        tool = name.split("__")[-1]
        if not PAGE_TOOLS.fullmatch(tool):
            return result  # a click on the desktop says "done" whatever it did
        said = told(result)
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
