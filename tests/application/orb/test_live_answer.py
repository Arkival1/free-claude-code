"""JARVIS's thoughts and steps while he has them (docs/superpowers/specs/2026-12-23-side-panel-design.md).

The model server is scripted, but the stream goes through the real reading code, piece by piece.
"""

import json
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest

from free_claude_code.application.orb import OrbStudio
from free_claude_code.application.orb.brain import (
    EFFORT,
    OUT_OF_STEPS,
    STOP_LOOPING,
    TIME_UP,
    what_went_wrong,
)

from .test_orb import FakeLmStudio, make_brain, toolbox

__all__ = ["toolbox"]


def piece(finish: str | None = None, **delta) -> bytes:
    choice = {"index": 0, "delta": delta, "finish_reason": finish}
    return b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n\n"


END = b"data: [DONE]\n\n"


def answer(text: str = "", thought: str = "") -> list[bytes]:
    return [
        *(piece(reasoning_content=w) for w in thought.split(" ") if w),
        *(piece(content=text[i : i + 5]) for i in range(0, len(text), 5)),
        piece("stop"),
        END,
    ]


def calling(name: str, args: dict, thought: str = "") -> list[bytes]:
    call = {
        "index": 0,
        "id": "c1",
        "function": {"name": name, "arguments": json.dumps(args)},
    }
    return [
        *(piece(reasoning_content=w) for w in thought.split(" ") if w),
        piece(tool_calls=[call]),
        piece("tool_calls"),
        END,
    ]


class Pieces(httpx.SyncByteStream):
    def __init__(self, pieces) -> None:
        self.pieces = pieces
        self.closed = False

    def __iter__(self):
        yield from self.pieces

    def close(self) -> None:
        self.closed = True


class StreamingLm(FakeLmStudio):
    """Answers in pieces when it is asked to. An answer that is no list of pieces comes in one piece."""

    def __init__(self, answers, **kw) -> None:
        super().__init__(answers, **kw)
        self.streams: list[Pieces] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        asked = json.loads(request.content) if request.content else {}
        if (
            not asked.get("stream")
            or not self.answers
            or isinstance(self.answers[0], dict)
        ):
            return super().handler(request)
        self.requests.append(asked)
        self.streams.append(Pieces(self.answers.pop(0)))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream; charset=utf-8"},
            stream=self.streams[-1],
        )


@pytest.fixture(autouse=True)
def every_piece_is_shown(monkeypatch):
    monkeypatch.setattr("free_claude_code.application.orb.brain.LIVE_EVERY", 0)


def test_the_owner_reads_the_thought_and_the_answer_while_they_come(toolbox):
    seen: list[tuple[str, str, str]] = []
    states = set()

    def pieces():
        for bit in answer("It is red, sir.", "The lamp is red"):
            yield bit
            snap = brain.work.snapshot()
            step = snap["steps"][-1]
            seen.append((snap["now"], step["thought"], step["said"]))
            states.add((snap["state"], snap["text"], snap["ended"]))

    lm = StreamingLm([pieces()])
    brain = make_brain(lm, toolbox)
    reply = brain.ask("What colour is the lamp?")
    assert reply.text == "It is red, sir." and reply.thinking == "Thelampisred"
    assert ("Thinking", "Thelamp", "") in seen
    assert ("Writing his answer", "Thelampisred", "It is red,") in seen
    assert states == {("working", "What colour is the lamp?", None)}
    snap = brain.work.snapshot()
    assert snap["state"] == "done" and snap["now"] == "" and snap["asks"] == ""
    assert lm.streams[0].closed


def test_a_thought_is_shown_a_few_times_a_second_not_with_every_letter(
    toolbox, monkeypatch
):
    monkeypatch.setattr("free_claude_code.application.orb.brain.LIVE_EVERY", 1000)
    seen = set()

    def pieces():
        for bit in answer("It is red, sir.", "The lamp is red"):
            yield bit
            seen.add(brain.work.snapshot()["steps"][-1]["thought"])

    brain = make_brain(StreamingLm([pieces()]), toolbox)
    brain.ask("What colour is the lamp?")
    assert seen == {"The"}
    assert brain.work.snapshot()["steps"][-1]["thought"] == "Thelampisred"


def test_what_he_does_beside_his_steps_is_told_too(toolbox):
    """Before the first step, and when the talk gets long, a small PC is busy for a while."""
    brain = make_brain(StreamingLm([answer("Yes, sir.")]), toolbox)
    seen = []

    def told(name, answers=None):
        real = getattr(brain, name)

        def part(*args):
            seen.append(brain.work.snapshot()["now"])
            return real(*args) if answers is None else answers

        setattr(brain, name, part)

    for name in ("_resume", "_recall"):
        told(name)
    brain.ask("do you remember the lamp")
    told("_summarise_text", "A summary.")
    brain._summarise([{"role": "user", "content": "the lamp is red"}])
    assert seen == [
        "Remembering your last talks",
        "Looking in your notes",
        "Saving older talk in your notes",
    ]


def test_starting_the_model_server_is_told(toolbox):
    lm = StreamingLm([answer("Yes, sir.")])
    seen, running = [], []

    def server(request: httpx.Request) -> httpx.Response:
        if not running:
            raise httpx.ConnectError("not running")
        return lm.handler(request)

    def start() -> bool:
        seen.append(brain.work.snapshot()["now"])
        running.append(True)
        return True

    brain = make_brain(lm, toolbox, starter=start)
    brain._http = httpx.Client(transport=httpx.MockTransport(server))
    assert brain.ask("are you there").text == "Yes, sir."
    assert seen == ["Starting LM Studio"]


def test_the_next_message_has_its_own_steps_and_its_own_clock(toolbox):
    brain = make_brain(StreamingLm([answer("One."), answer("Two.")]), toolbox)
    brain.ask("the first message of the day")
    one = brain.work.snapshot()
    brain.ask("the second message of the day")
    two = brain.work.snapshot()
    assert one["started"] <= one["ended"] <= two["started"] <= two["ended"]
    assert [s["said"] for s in two["steps"]] == ["Two."] and two["count"] == 1


def test_a_tool_call_in_pieces_is_run_and_shown_as_a_step(toolbox):
    lm = StreamingLm(
        [
            calling("weather_lookup", {"city": "Leeds"}, "Look it up"),
            answer("Sunny in Leeds, sir."),
        ]
    )
    brain = make_brain(lm, toolbox)
    reply = brain.ask("What's the weather forecast in Leeds?")
    assert reply.text == "Sunny in Leeds, sir." and reply.used == ["weather_lookup"]
    assert lm.requests[1]["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "c1",
        "content": "Sunny in Leeds",
    }
    steps = brain.work.snapshot()["steps"]
    assert steps[0]["thought"] == "Lookitup"
    assert steps[0]["did"] == [{"what": "Using weather lookup", "ok": True, "why": ""}]
    # The chat keeps it under the answer.
    assert brain.log[-1]["steps"][0]["did"][0]["what"] == "Using weather lookup"


def test_a_tool_that_did_not_work_says_why(toolbox):
    lm = StreamingLm(
        [calling("desktop_click", {}), answer("I could not click there, sir.")]
    )
    brain = make_brain(lm, toolbox)
    brain.ask("click the button on my screen")
    did = brain.work.snapshot()["steps"][0]["did"][0]
    assert did == {"what": "Clicking on your screen", "ok": False, "why": "no screen"}


def test_he_reads_what_jarvis_clicked(toolbox):
    said = {"ok": True, "result": {"clicked": "r/lamps", "address": "reddit.com"}}
    toolbox.call_rich = lambda name, args: (json.dumps(said), [])
    lm = StreamingLm([calling("browser_click", {"number": 7}), answer("Here, sir.")])
    brain = make_brain(lm, toolbox)
    brain.ask("click on the lamps in the browser")
    did = brain.work.snapshot()["steps"][0]["did"][0]
    assert did["what"] == "Clicking “r/lamps” on the page"


def test_a_call_that_makes_no_sense_is_not_laid_on_the_one_before(toolbox):
    """Its arguments are no JSON: he sees that this one did not work, not the good one."""
    good = {
        "index": 0,
        "id": "a",
        "function": {
            "name": "weather_lookup",
            "arguments": json.dumps({"city": "Leeds"}),
        },
    }
    bad = {
        "index": 1,
        "id": "b",
        "function": {"name": "desktop_click", "arguments": '{"x": 4, "y"'},
    }
    lm = StreamingLm(
        [
            [
                piece(tool_calls=[good]),
                piece(tool_calls=[bad]),
                piece("tool_calls"),
                END,
            ],
            answer("Sunny, sir."),
        ]
    )
    brain = make_brain(lm, toolbox)
    brain.ask("what's the weather forecast in Leeds, and click there")
    did = brain.work.snapshot()["steps"][0]["did"]
    assert [(d["what"], d["ok"]) for d in did] == [
        ("Using weather lookup", True),
        ("Clicking on your screen", False),
    ]
    assert "not valid JSON" in did[1]["why"]


def test_jarvis_says_no_inside_his_own_answer_form():
    refused = json.dumps({"ok": False, "error": "On ikea.com JARVIS only reads."})
    assert what_went_wrong(refused) == "On ikea.com JARVIS only reads."
    asks = {
        "ok": False,
        "error": "'Join' does something in the owner's name, so ask the owner first.",
        "ask_the_owner": "Shall I press Join?",
    }
    assert what_went_wrong(json.dumps(asks)) == "He asks you first: Shall I press Join?"
    assert what_went_wrong("NOT RUN: he pressed Stop.") == "he pressed Stop."
    assert what_went_wrong("ERROR: no screen") == "no screen"
    assert what_went_wrong(json.dumps({"ok": True, "result": "ERROR in line 3"})) == ""
    assert what_went_wrong("Sunny in Leeds") == ""


def test_an_answer_in_one_piece_still_works(toolbox):
    """A server that does not know "stream", and every older test."""
    lm = StreamingLm([{"content": "Hello, sir.", "reasoning_content": "Say hello"}])
    brain = make_brain(lm, toolbox)
    assert brain.ask("hello there my friend").text == "Hello, sir."
    assert brain.work.snapshot()["steps"][-1]["thought"] == "Say hello"
    assert lm.requests[0]["stream"] is True


# ---------- Stop ----------
def test_stop_ends_the_thought_he_is_in(toolbox):
    read = []

    def endless():
        for n in range(100_000):
            if n == 5:
                brain.stop()
            read.append(n)
            yield piece(reasoning_content=f"thought {n} ")

    lm = StreamingLm([endless()])
    brain = make_brain(lm, toolbox)
    reply = brain.ask("think about everything")
    assert reply.text == "Stopped, sir."
    assert len(read) < 10 and lm.streams[0].closed and len(lm.requests) == 1
    assert brain.work.snapshot()["state"] == "stopped"
    # The next message is answered as always.
    lm.answers.append(answer("Yes, sir."))
    assert brain.ask("are you there now").text == "Yes, sir."


def test_stop_keeps_what_he_had_already_written(toolbox):
    def long_answer():
        yield piece(content="The first lamp is red. ")
        brain.stop()
        yield piece(content="The second")

    lm = StreamingLm([long_answer()])
    brain = make_brain(lm, toolbox)
    reply = brain.ask("tell me about the lamps")
    assert reply.text.startswith("The first lamp is red.")
    assert reply.text.endswith("Stopped, sir.")


def test_stop_while_he_calls_a_tool_leaves_no_half_a_plan(toolbox):
    def call(arguments: str) -> bytes:
        function = {"name": "weather_lookup", "arguments": arguments}
        return piece(tool_calls=[{"index": 0, "id": "a", "function": function}])

    def pieces():
        yield piece(content="I will look it up.")
        yield call('{"ci')
        brain.stop()
        yield call('ty": "York"}')

    brain = make_brain(StreamingLm([pieces()]), toolbox)
    reply = brain.ask("What's the weather forecast in York?")
    assert reply.text == "Stopped, sir." and reply.used == []


def test_stop_while_he_writes_his_last_report(toolbox, monkeypatch):
    def report():
        yield piece(content="I looked at York.")
        brain.stop()
        yield piece(content=" And at")

    for effort in EFFORT.values():
        monkeypatch.setitem(effort, "rounds", 1)
    lm = StreamingLm([calling("weather_lookup", {"city": "York"}), report()])
    brain = make_brain(lm, toolbox)
    reply = brain.ask("What's the weather forecast in York?")
    assert lm.requests[1]["messages"][-1]["content"] == OUT_OF_STEPS
    assert reply.text == "I looked at York.\n\nStopped, sir."
    assert brain.work.snapshot()["state"] == "stopped"


# ---------- when the server can't, or something breaks ----------
def test_after_the_end_he_waits_for_nothing_more(toolbox):
    """Some servers keep the line open after "[DONE]"."""

    def pieces():
        yield from answer("Yes, sir.")
        raise httpx.ReadError("nobody listens any more")

    brain = make_brain(StreamingLm([pieces()]), toolbox)
    assert brain.ask("are you there").text == "Yes, sir."


@pytest.mark.parametrize("status", [400, 422, 500, 501])
def test_a_server_that_cannot_stream_is_asked_the_old_way(toolbox, status):
    lm = StreamingLm(
        [
            {"_status": status, "_text": "Cannot use tools with stream"},
            {"content": "Hello, sir."},
            {"content": "Again, sir."},
        ]
    )
    brain = make_brain(lm, toolbox)
    assert brain.ask("hello there my friend").text == "Hello, sir."
    assert brain.ask("hello again my friend").text == "Again, sir."
    assert [r["stream"] for r in lm.requests] == [True, False, False]


def test_a_stream_without_a_word_is_asked_the_old_way(toolbox):
    lm = StreamingLm([[b": hello\n\n"], {"content": "Hello, sir."}])
    brain = make_brain(lm, toolbox)
    assert brain.ask("hello there my friend").text == "Hello, sir."
    assert [r["stream"] for r in lm.requests] == [True, False]


def test_lm_studio_says_too_long_inside_the_stream(toolbox):
    """ "200 OK", then the error: the older talk is saved and he is asked again, as with a 400."""
    error = (
        b'event: error\ndata: {"error":{"message":"exceeds the context length"}}\n\n'
    )
    lm = StreamingLm(
        [answer("One."), answer("Two."), [error], {"content": "a"}, answer("Three.")]
    )
    brain = make_brain(lm, toolbox)
    brain.ask("the first message of the day")
    brain.ask("the second message of the day")
    assert brain.ask("the third message of the day").text == "Three."


def test_a_picture_refused_inside_the_stream(toolbox):
    error = b'data: {"error":{"message":"model does not support images"}}\n\n'
    lm = StreamingLm([[error], answer("Without it, sir.")])
    brain = make_brain(lm, toolbox)
    reply = brain.ask("look at this", images=["data:image/png;base64,AAAA"])
    assert reply.text == "Without it, sir." and brain.vision is False


def test_another_error_inside_the_stream_is_told(toolbox):
    lm = StreamingLm([[b'data: {"error":{"message":"the model crashed"}}\n\n']])
    brain = make_brain(lm, toolbox)
    with pytest.raises(RuntimeError, match="the model crashed"):
        brain.ask("hello there my friend")
    snap = brain.work.snapshot()
    assert snap["state"] == "problem" and "the model crashed" in snap["asks"]


def test_a_connection_that_breaks_halfway_is_a_problem(toolbox):
    def broken():
        yield piece(content="It is")
        raise httpx.ReadError("gone")

    brain = make_brain(StreamingLm([broken()]), toolbox)
    with pytest.raises(RuntimeError, match="Could not reach LM Studio"):
        brain.ask("hello there my friend")
    assert brain.work.snapshot()["state"] == "problem"


def test_a_thought_written_as_text_is_a_thought(toolbox):
    lm = StreamingLm([answer("<think>Which lamp?</think>The red one, sir.")])
    brain = make_brain(lm, toolbox)
    assert brain.ask("which lamp is on sale").text == "The red one, sir."
    step = brain.work.snapshot()["steps"][-1]
    assert (step["thought"], step["said"]) == ("Which lamp?", "The red one, sir.")


def test_a_line_break_that_is_not_one_stays_in_the_answer(toolbox):
    """U+2028 and U+0085 are allowed inside JSON; only a real line feed ends a line."""
    raw = 'data: {"choices":[{"delta":{"content":"one\u2028two\u0085three"}}]}\n\n'
    lm = StreamingLm([[raw.encode(), piece("stop"), END]])
    brain = make_brain(lm, toolbox)
    assert brain.ask("say one two three").text == "one\u2028two\u0085three"


def test_pieces_cut_in_the_middle_of_a_letter(toolbox):
    raw = b"".join(answer("Café “Zoë” 🙂, sir."))
    lm = StreamingLm([[raw[i : i + 3] for i in range(0, len(raw), 3)]])
    brain = make_brain(lm, toolbox)
    assert brain.ask("where shall we eat").text == "Café “Zoë” 🙂, sir."


# ---------- how it ended ----------
@pytest.mark.parametrize(
    ("said", "state", "asks"),
    [
        ("Your browser is open, sir.", "done", ""),
        ("Which lamp do you want?", "asks", "Which lamp do you want?"),
        ("Please sign in yourself.", "needs", "Please sign in yourself."),
    ],
)
def test_done_or_does_he_need_the_owner(toolbox, said, state, asks):
    brain = make_brain(StreamingLm([answer(said)]), toolbox)
    brain.ask("open the lamp page please")
    snap = brain.work.snapshot()
    assert (snap["state"], snap["asks"]) == (state, asks)


@pytest.mark.parametrize(
    ("why", "seconds", "towns"),
    [
        pytest.param(OUT_OF_STEPS, 60, range(40), id="steps"),
        pytest.param(TIME_UP, -1, range(40), id="time"),
        pytest.param(STOP_LOOPING, 60, [1] * 40, id="the same again and again"),
    ],
)
@pytest.mark.parametrize(
    ("report", "state"),
    [
        ("I looked at some towns, sir.", "unfinished"),
        ("I looked at some. Which one do you want?", "asks"),
    ],
)
def test_cut_short_is_not_done(
    toolbox, monkeypatch, why, seconds, towns, report, state
):
    for effort in EFFORT.values():
        monkeypatch.setitem(effort, "seconds", seconds)
    lm = StreamingLm([calling("weather_lookup", {"city": f"Town {n}"}) for n in towns])
    brain = make_brain(lm, toolbox)
    real, asked = brain._post, []

    def post(body, **kw):
        last = body["messages"][-1].get("content")
        if last in (OUT_OF_STEPS, TIME_UP, STOP_LOOPING):
            asked.append(last)
            return {"content": report}, "stop"
        return real(body, **kw)

    monkeypatch.setattr(brain, "_post", post)
    brain.ask("What's the weather forecast in every town?")
    assert asked == [why]
    assert brain.work.snapshot()["state"] == state


def test_a_last_answer_that_is_one_more_tool_call_is_not_done(toolbox):
    lm = StreamingLm(
        [answer("", "Look it up"), calling("weather_lookup", {"city": "York"})]
    )
    brain = make_brain(lm, toolbox)
    reply = brain.ask("What's the weather forecast in York?")
    assert reply.text.startswith("I could not finish that, sir.")
    assert brain.work.snapshot()["state"] == "unfinished"


def test_only_the_newest_answers_keep_their_steps(toolbox):
    lm = StreamingLm([answer(f"Answer {n}.", "Thought") for n in range(14)])
    brain = make_brain(lm, toolbox)
    for n in range(14):
        brain.ask(f"question number {n} please")
    his = [m for m in brain.log if m["who"] == "jarvis"]
    assert [bool(m.get("steps")) for m in his] == [False] * 4 + [True] * 10


def test_saving_older_talk_is_not_shown_as_his_thought(toolbox):
    """A side job (a summary for the notes) is no answer to the owner."""
    lm = StreamingLm([{"content": "Summary."}])
    brain = make_brain(lm, toolbox)
    brain.work.begins("x")
    brain.work.step()
    brain._complete([{"role": "user", "content": "sum up"}], [], chat=False)
    assert lm.requests[0]["stream"] is False
    assert brain.work.snapshot()["steps"][-1]["said"] == ""


def test_a_message_he_could_not_answer_stays_in_the_chat_with_the_reason(toolbox):
    def closed(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    brain = make_brain(StreamingLm([]), toolbox)
    brain._http = httpx.Client(transport=httpx.MockTransport(closed))
    before = brain.log_changes
    with pytest.raises(RuntimeError, match="Could not reach") as problem:
        brain.ask("open reddit")
    assert [(m["who"], m["text"]) for m in brain.log] == [
        ("you", "open reddit"),
        ("err", f"Problem: {problem.value}"),
    ]
    assert brain.log_changes == before + 2
    assert brain.work.snapshot()["asks"] == str(problem.value)


def test_the_page_is_told_when_the_chat_changed(toolbox):
    lm = StreamingLm([answer("One."), answer("Two.")])
    brain = make_brain(lm, toolbox)
    studio = OrbStudio(
        base_url_provider=lambda: "http://127.0.0.1:1234/v1",
        toolbox_factory=lambda: toolbox,
        brain_factory=lambda **kw: brain,
    )
    before = studio.live()
    assert before["state"] == "ready"
    studio.ask("first message of the day")
    one = studio.live()
    assert one["state"] == "done" and one["chat"] != before["chat"]
    studio.ask("second message of the day")
    two = studio.live()
    assert two["chat"] != one["chat"]
    brain.new_conversation()
    assert studio.live()["chat"] != two["chat"]
    assert studio.live()["state"] == "ready"


def test_an_older_brain_without_live_steps_is_fine():
    studio = OrbStudio(
        base_url_provider=lambda: "http://127.0.0.1:1234/v1",
        toolbox_factory=lambda: None,
        brain_factory=cast(Any, lambda **kw: SimpleNamespace()),
    )
    studio.brain()
    assert studio.live()["state"] == "ready"
