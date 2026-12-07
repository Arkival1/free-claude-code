"""Stress tests for the Orb: long chats, huge inputs, many threads at once.

Each one pushes a part far past what a normal day does and checks that it stays correct and
fast: nothing lost, nothing crashes, limits kept, and no input can make a parser hang.
"""

import json
import threading
import time
from typing import Any

from free_claude_code.application.orb.activity import MAX_TASKS, ActivityBoard
from free_claude_code.application.orb.brain import (
    search_refusal,
    split_for_offload,
    text_tool_calls,
)
from tests.application.orb.test_orb import FakeLmStudio, StrictMemory, make_brain


def _timed(fn: Any) -> float:
    start = time.perf_counter()
    fn()
    return time.perf_counter() - start


def test_no_input_makes_the_text_call_parser_hang() -> None:
    """Regexes that backtrack badly would freeze the Orb on one crafted reply."""
    attacks = [
        "<tool_call>" * 50_000,
        "<tool_call><function=" + "a" * 200_000,
        "<tool_call><function=x>" + "<parameter=p>" * 30_000,
        "<tool_call>" + "{" * 100_000,
        (
            "<tool_call><function=weather_lookup><parameter=city>Leeds</parameter></function></tool_call>"
            * 5_000
        ),
    ]
    for text in attacks:
        took = _timed(lambda text=text: text_tool_calls(text, {"weather_lookup"}))
        assert took < 3.0, f"{len(text)} chars took {took:.1f}s"
    many = text_tool_calls(attacks[-1], {"weather_lookup"})
    assert len(many) == 5_000


def test_a_five_megabyte_save_is_split_fast_and_whole() -> None:
    text = "\n\n".join(f"Note {i}: " + "word " * 300 for i in range(3_500))  # ~5.3 MB
    parts: list[str] = []
    took = _timed(lambda: parts.extend(split_for_offload(text)))
    assert took < 3.0
    assert all(len(p) <= 14_000 for p in parts)
    assert "".join("".join(parts).split()) == "".join(text.split())


def test_the_search_guard_stays_fast_with_thousands_of_searches() -> None:
    searched: list[tuple[str, set[str]]] = [
        (f"tool_{i % 7}", {f"w{i}", f"x{i}", f"y{i}"}) for i in range(3_000)
    ]
    call = {
        "function": {
            "name": "browser_search",
            "arguments": json.dumps({"query": "new words here"}),
        }
    }
    took = _timed(
        lambda: [
            search_refusal(call, "browser_search", list(searched), 10_000)
            for _ in range(50)
        ]
    )
    assert took < 5.0


def test_a_very_long_chat_saves_everything_and_keeps_going() -> None:
    """120 long messages into a 20K-token model: memory fills again and again. Every save must
    fit JARVIS's note limit, the window must stay bounded, and no message may fail."""
    answers = [{"content": f"Answer {i}. " + "detail " * 80} for i in range(400)]
    box = StrictMemory()
    brain = make_brain(FakeLmStudio(answers, context=20_000), box, model="qwen3.5-4b")
    brain.resumed = True
    for i in range(120):
        reply = brain.ask(f"Message {i}: " + "please remember this fact " * 60)
        assert reply.text, f"message {i} got no answer"
    assert box.notes, "nothing was ever saved to Obsidian"
    assert all(len(content) <= 15_000 for _, content in box.notes)
    assert len(brain.history) < 120 * 2  # older talk was moved out, not kept forever
    assert len(brain.memory_note) <= 3_500


def test_many_threads_updating_the_activity_panel_at_once() -> None:
    board = ActivityBoard()
    errors: list[BaseException] = []

    def worker(n: int) -> None:
        try:
            for i in range(1_000):
                board.update(
                    f"task-{n}-{i % 30}",
                    title=f"T{n}",
                    status="running",
                    overall=i % 100,
                )
                board.note(f"step {i}")
                if i % 100 == 0:
                    board.snapshot()
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors
    snap = board.snapshot()
    ids = [t["id"] for t in snap["tasks"]]
    assert len(ids) == len(set(ids)) and len(ids) <= MAX_TASKS


def test_many_chats_at_once_leave_the_orb_idle_at_the_end() -> None:
    from tests.api.test_orb_routes import app_with_fake_brain

    app, _brain = app_with_fake_brain()
    studio = app.state.orb_studio
    seen: list[str] = []
    errors: list[BaseException] = []

    def worker(n: int) -> None:
        try:
            for i in range(25):
                studio.ask(f"hello {n}-{i}")
                seen.append(studio.state)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors
    assert studio.state == "idle" and studio._asking == 0
