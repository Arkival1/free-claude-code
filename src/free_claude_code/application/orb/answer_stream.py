"""A model's streamed answer, put together again.

The Orb asks for a stream, so the owner can read JARVIS's thoughts while he has them. What comes out is the
same message the model server sends in one piece, so nothing after it changes. LM Studio and Magnitude both
send OpenAI's "chat.completion.chunk" lines; an error can also come inside the stream (LM Studio).
"""

import json
from collections.abc import Iterable, Iterator, Mapping
from typing import Any

_END = "[DONE]"


def _words(value: Any) -> str:
    return value if isinstance(value, str) else ""


def stream_lines(chunks: Iterable[bytes]) -> Iterator[str]:
    """The lines of a stream. Only a line feed ends one: a U+2028 inside an answer belongs to the answer."""
    rest = b""
    for chunk in chunks:
        *whole, rest = (rest + chunk).split(b"\n")
        yield from (line.decode("utf-8", "replace") for line in whole)
    if rest:
        yield rest.decode("utf-8", "replace")


class AnswerStream:
    def __init__(self) -> None:
        self.finish = ""
        self.done = False  # the server said it was the end
        self.begun = False  # at least one piece of an answer came
        self.error: str | None = None  # the server's own words, when it failed halfway
        self._content = ""
        self._thought = ""
        self._calls: dict[Any, dict[str, Any]] = {}
        self._last: Any = None  # the call the next piece without a number belongs to

    def take(self, line: str) -> bool:
        """One line of the stream. True: the thought or the answer grew."""
        kind, _, data = line.partition(":")
        data = data.strip()
        if kind not in ("data", "error"):
            return False
        if data == _END:
            self.done = True
            return False
        try:
            piece = json.loads(data)
        except ValueError:
            return False
        if not isinstance(piece, dict):
            return False
        if piece.get("error"):
            self.error = data
            return False
        choices = piece.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(choice, dict):
            return False
        self.finish = _words(choice.get("finish_reason")) or self.finish
        delta = choice.get("delta")
        if not isinstance(delta, dict):
            return False
        self.begun = True
        return self._grow(delta)

    def _grow(self, delta: Mapping[str, Any]) -> bool:
        thought = _words(delta.get("reasoning_content")) or _words(
            delta.get("reasoning")
        )
        content = _words(delta.get("content"))
        self._thought += thought
        self._content += content
        calls = delta.get("tool_calls")
        for call in calls if isinstance(calls, list) else []:
            if isinstance(call, dict) and isinstance(call.get("function"), dict):
                self._add_call(call, call["function"])
        return bool(thought or content)

    def _add_call(self, call: Mapping[str, Any], function: Mapping[str, Any]) -> None:
        given = _words(call.get("id"))
        key = call.get("index")
        if not isinstance(key, int):  # not numbered: a new id is a new call
            key = given or self._last
        self._last = key
        whole = self._calls.setdefault(
            key,
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        whole["id"] = whole["id"] or given
        so_far = whole["function"]
        name = _words(function.get("name"))
        if name != so_far["name"]:  # some servers say the whole name every time
            so_far["name"] += name
        arguments = function.get("arguments")
        if isinstance(arguments, dict):
            arguments = json.dumps(arguments, ensure_ascii=False)
        so_far["arguments"] += _words(arguments)

    @property
    def message(self) -> dict[str, Any]:
        """The answer so far, as the server would have sent it in one piece."""
        message: dict[str, Any] = {"role": "assistant", "content": self._content}
        if self._thought:
            message["reasoning_content"] = self._thought
        if self._calls:
            message["tool_calls"] = [
                {**call, "function": dict(call["function"])}
                for call in self._calls.values()
            ]
        return message
