"""A streamed answer, put together again (docs/superpowers/specs/2026-12-23-side-panel-design.md)."""

import json
from pathlib import Path

import pytest

from free_claude_code.application.orb.answer_stream import (
    AnswerStream,
    stream_lines,
)

STREAMS = Path(__file__).with_name("streams")


def piece(finish: str | None = None, **delta) -> str:
    choice = {"index": 0, "delta": delta, "finish_reason": finish}
    return "data: " + json.dumps({"choices": [choice]})


def call_piece(**call) -> str:
    return piece(tool_calls=[call])


def so_far(stream: AnswerStream) -> tuple[str | None, str]:
    return stream.message.get("reasoning_content"), stream.message["content"]


def heard(*lines: str) -> AnswerStream:
    stream = AnswerStream()
    for line in lines:
        stream.take(line)
    return stream


def test_a_real_answer_of_magnitude_with_two_tool_calls():
    """Recorded from Magnitude 0.3.51 with Qwen 3.5 2B."""
    text = (STREAMS / "magnitude_two_tools.sse").read_text(encoding="utf-8")
    stream = heard(*text.splitlines())
    message = stream.message
    assert message["reasoning_content"].startswith("The user is asking for the weather")
    assert "content" in message and not message["content"]
    calls = message["tool_calls"]
    assert [json.loads(c["function"]["arguments"]) for c in calls] == [
        {"city": "Leeds"},
        {"city": "York"},
    ]
    assert {c["function"]["name"] for c in calls} == {"weather_lookup"}
    assert len({c["id"] for c in calls}) == 2 and all(c["id"] for c in calls)
    assert {c["type"] for c in calls} == {"function"}
    assert "index" not in calls[0]  # as in an answer that comes in one piece
    assert stream.finish == "tool_calls" and stream.done and stream.error is None


def test_the_answer_and_the_thought_grow_word_by_word():
    stream = AnswerStream()
    lines = (
        piece(role="assistant", content=""),
        piece(reasoning_content="The lamp"),
        piece(reasoning_content=" is red."),
        piece(content="It is"),
        piece(content=" red, sir."),
        piece(finish="stop"),
        "data: [DONE]",
    )
    grown = [so_far(stream) for line in lines if stream.take(line)]
    assert grown == [
        ("The lamp", ""),
        ("The lamp is red.", ""),
        ("The lamp is red.", "It is"),
        ("The lamp is red.", "It is red, sir."),
    ]
    assert stream.finish == "stop" and stream.done
    assert "tool_calls" not in stream.message


def test_the_last_line_counts_also_without_an_end():
    assert list(stream_lines([b"data: a\r\nda", b"ta: b"])) == ["data: a\r", "data: b"]


def test_why_it_ended_is_not_forgotten_when_more_pieces_come():
    assert heard(piece(finish="length"), piece(content="")).finish == "length"


def test_a_thought_called_reasoning_counts_too():
    stream = heard(piece(reasoning="Hmm"), piece(reasoning=" yes"))
    assert stream.message["reasoning_content"] == "Hmm yes"


def test_lm_studio_repeats_an_empty_name_and_sends_the_arguments_in_bits():
    stream = heard(
        call_piece(
            index=0,
            id="365174485",
            type="function",
            function={"name": "web_search", "arguments": ""},
        ),
        call_piece(
            index=0, type="function", function={"name": "", "arguments": '{"qu'}
        ),
        call_piece(
            index=0, type="function", function={"name": "", "arguments": 'ery": "a"}'}
        ),
        piece(finish="tool_calls"),
    )
    assert stream.message["tool_calls"] == [
        {
            "id": "365174485",
            "type": "function",
            "function": {"name": "web_search", "arguments": '{"query": "a"}'},
        }
    ]


def test_a_server_that_says_the_whole_name_every_time():
    stream = heard(
        call_piece(index=0, id="a", function={"name": "look", "arguments": "{"}),
        call_piece(index=0, id="a", function={"name": "look", "arguments": "}"}),
    )
    assert stream.message["tool_calls"][0]["function"] == {
        "name": "look",
        "arguments": "{}",
    }


def test_a_name_that_comes_in_two_bits():
    stream = heard(
        call_piece(index=0, id="a", function={"name": "web_", "arguments": ""}),
        call_piece(index=0, function={"name": "search", "arguments": "{}"}),
    )
    assert stream.message["tool_calls"][0]["function"]["name"] == "web_search"


def test_calls_without_a_number_are_told_apart_by_their_id():
    stream = heard(
        call_piece(id="a", function={"name": "one", "arguments": "{}"}),
        call_piece(id="b", function={"name": "two", "arguments": '{"x":'}),
        call_piece(function={"arguments": "1}"}),
    )
    names = [
        (c["id"], c["function"]["name"], c["function"]["arguments"])
        for c in stream.message["tool_calls"]
    ]
    assert names == [("a", "one", "{}"), ("b", "two", '{"x":1}')]


def test_arguments_sent_as_an_object_become_text():
    stream = heard(
        call_piece(index=0, id="a", function={"name": "one", "arguments": {"x": 1}})
    )
    function = stream.message["tool_calls"][0]["function"]
    assert json.loads(function["arguments"]) == {"x": 1}


@pytest.mark.parametrize(
    "lines",
    [
        # LM Studio: the answer is "200 OK", the error comes inside.
        ("event: error", 'data: {"error":{"message":"The number of tokens"}}'),
        ('data: {"error":{"message":"The number of tokens"}}',),
        ('error: {"error":{"message":"The number of tokens"}}',),
        ('data: {"error":"The number of tokens"}',),
    ],
)
def test_an_error_inside_the_stream_is_heard(lines):
    stream = heard(piece(content="It"), *lines)
    assert stream.error is not None and "The number of tokens" in stream.error


@pytest.mark.parametrize(
    "line",
    [
        "",
        ": keep-alive",
        "event: message",
        "id: 7",
        "data: ",
        "data: {not json",
        "data: []",
        "data: 7",
        'data: {"choices":[]}',
        'data: {"choices":null}',
        'data: {"choices":[null]}',
        'data: {"choices":[{"delta":null}]}',
        'data: {"choices":[{"delta":{"content":7,"tool_calls":"x"}}]}',
        'data: {"choices":[{"delta":{"tool_calls":7}}]}',
        'data: {"choices":[{"delta":{"tool_calls":[null,{"index":0}]}}]}',
        'data: {"choices":[],"usage":{"total_tokens":9}}',
        "nonsense",
    ],
)
def test_lines_that_say_nothing_change_nothing(line):
    stream = heard(piece(content="Hello"))
    assert stream.take(line) is False
    assert stream.message["content"] == "Hello" and stream.error is None


def test_data_without_a_space_after_the_colon():
    stream = heard(
        'data:{"choices":[{"delta":{"content":"Hi"},"finish_reason":"stop"}]}',
        "data:[DONE]",
    )
    assert stream.message["content"] == "Hi" and stream.finish == "stop" and stream.done


def test_a_stream_without_a_word_says_so():
    assert not heard("", ": hello").begun
    assert heard(piece(role="assistant", content=None)).begun
