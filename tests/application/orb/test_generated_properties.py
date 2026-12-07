"""Generated property tests for the Orb: thousands of seeded, reproducible inputs.

Each property states something that must hold for EVERY input, and each generated input is its
own test, so a failure names the exact case (seed and index) to replay. These target the bugs
this system has really had: tool calls written as text, search loops, saves that lost talk,
LM Studio errors nobody could read, and names that collided.
"""

import json
import random
import re
import string
from typing import Any

import pytest

from free_claude_code.application.orb.addons import _note_name, slug
from free_claude_code.application.orb.brain import (
    CHECKED,
    LOCAL_SEARCHES,
    clean_reply,
    effort_for,
    looping,
    plain_lmstudio_error,
    search_refusal,
    search_words,
    split_for_offload,
    text_tool_calls,
    thinking_of,
)

WORDS = [
    "godot",
    "coyote",
    "time",
    "jump",
    "platformer",
    "physics",
    "player",
    "ledge",
    "buffer",
    "input",
    "python",
    "javascript",
    "laptop",
    "review",
    "compare",
    "price",
    "weather",
    "leeds",
    "york",
    "notes",
    "obsidian",
    "memory",
    "search",
    "research",
    "quiz",
    "score",
    "test",
    "tutorial",
    "guide",
    "animation",
    "sprite",
    "shader",
    "camera",
    "export",
    "build",
    "release",
    "bug",
    "crash",
    "fix",
    "error",
    "model",
]
KNOWN_TOOLS = [
    "weather_lookup",
    "knowledge_search",
    "offline_search",
    "light_research",
    "browser_search",
    "desktop_click",
    "memory_recall",
    "jarvis_status",
]


def _rng(seed: int) -> random.Random:
    return random.Random(seed)


def _words(r: random.Random, low: int, high: int) -> str:
    return " ".join(r.choice(WORDS) for _ in range(r.randint(low, high)))


def _cases(name: str, count: int) -> list[Any]:
    """`count` test cases, each with its own seed, named so a failure says which one."""
    base = sum(ord(c) for c in name) * 7919
    return [pytest.param(base + i, id=f"{name}-{i}") for i in range(count)]


# ---------- 1. Obsidian saves: split so JARVIS accepts every part, and nothing is lost ----------


def _document(r: random.Random) -> str:
    """Text shaped like a chat summary or tool results: paragraphs, lines, or one huge line."""
    shape = r.choice(["paragraphs", "lines", "one_line", "mixed"])
    if shape == "one_line":
        return "".join(
            r.choice(string.ascii_letters) for _ in range(r.randint(0, 60_000))
        )
    chunks = []
    for _ in range(r.randint(0, 80)):
        sep = {"paragraphs": "\n\n", "lines": "\n"}.get(
            shape, r.choice(["\n\n", "\n", " "])
        )
        chunks.append(_words(r, 1, 400) + sep)
    return "".join(chunks)


@pytest.mark.parametrize("seed", _cases("offload", 700))
def test_every_obsidian_save_fits_and_keeps_every_character(seed: int) -> None:
    r = _rng(seed)
    text = _document(r)
    limit = r.choice([500, 1_000, 3_000, 14_000, 20_000])
    parts = split_for_offload(text, limit)
    assert all(0 < len(p) <= limit for p in parts)
    # Only whitespace at the split points may change: every other character, in order, stays.
    assert "".join("".join(parts).split()) == "".join(text.split())
    if text.strip():
        assert parts, "a non-empty save produced no notes"
    else:
        assert parts == []


# ---------- 2. Tool calls written as text: parsed exactly, never invented ----------


def _value(r: random.Random) -> Any:
    kind = r.choice(["word", "words", "int", "bool", "float"])
    if kind == "word":
        return r.choice(WORDS)
    if kind == "words":
        return _words(r, 2, 6)
    if kind == "int":
        return r.randint(-5, 5000)
    if kind == "bool":
        return r.choice([True, False])
    return round(r.uniform(0, 100), 2)


def _expected_xml(value: Any) -> Any:
    """What the parser gives for a value written inside <parameter=...>...</parameter>."""
    raw = json.dumps(value) if not isinstance(value, str) else value
    try:
        return json.loads(raw)
    except ValueError:
        return raw


@pytest.mark.parametrize("seed", _cases("textcall", 700))
def test_tool_calls_written_as_text_are_parsed_exactly(seed: int) -> None:
    r = _rng(seed)
    wanted = []
    blocks = []
    for _ in range(r.randint(1, 3)):
        name = r.choice([*KNOWN_TOOLS, "format_disk", "rm_rf", "unknown_tool"])
        args = {f"p{i}": _value(r) for i in range(r.randint(0, 4))}
        if r.random() < 0.5:  # Qwen's XML form
            body = "".join(
                f"<parameter={k}>\n{v if isinstance(v, str) else json.dumps(v)}\n</parameter>\n"
                for k, v in args.items()
            )
            blocks.append(
                f"<tool_call>\n<function={name}>\n{body}</function>\n</tool_call>"
            )
            expect = {k: _expected_xml(v) for k, v in args.items()}
        else:  # JSON form
            key = r.choice(["arguments", "parameters"])
            blocks.append(
                f"<tool_call>{json.dumps({'name': name, key: args})}</tool_call>"
            )
            expect = args
        if name in KNOWN_TOOLS:
            wanted.append((name, expect))
    noise = _words(r, 0, 30)
    text = noise + "\n" + "\n".join(blocks) + "\n" + _words(r, 0, 10)
    calls = text_tool_calls(text, set(KNOWN_TOOLS))
    got = [
        (c["function"]["name"], json.loads(c["function"]["arguments"])) for c in calls
    ]
    assert got == wanted  # every real tool, in order; made-up tools ignored
    assert len({c["id"] for c in calls}) == len(calls)


@pytest.mark.parametrize("seed", _cases("textcall-garbage", 400))
def test_garbage_never_crashes_the_text_call_parser(seed: int) -> None:
    r = _rng(seed)
    pieces = [
        "<tool_call>",
        "</tool_call>",
        "<function=",
        "<parameter=",
        "</parameter>",
        "{",
        "}",
        '"name"',
        ":",
        "<think>",
        "</think>",
        r.choice(KNOWN_TOOLS),
        _words(r, 0, 3),
        "\n",
        "null",
        "[1,2]",
    ]
    text = "".join(r.choice(pieces) for _ in range(r.randint(0, 60)))
    calls = text_tool_calls(text, set(KNOWN_TOOLS))
    for c in calls:  # whatever came out is a real tool with a JSON object for arguments
        assert c["function"]["name"] in KNOWN_TOOLS
        assert isinstance(json.loads(c["function"]["arguments"]), dict)


# ---------- 3. The search guard: no loops, local first then web, limits kept ----------


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


@pytest.mark.parametrize("seed", _cases("search-guard", 600))
def test_the_search_guard_never_lets_a_loop_through(seed: int) -> None:
    r = _rng(seed)
    limit = r.choice([3, 4, 6, 8])
    tools = [*LOCAL_SEARCHES, "browser_search", "light_research", "research_search"]
    topic = [r.choice(WORDS) for _ in range(4)]
    searched: list[tuple[str, set[str]]] = []
    accepted: list[tuple[str, set[str]]] = []
    for _ in range(r.randint(1, 25)):
        name = r.choice(
            [*tools, "research_settings", "weather_lookup", "desktop_click"]
        )
        words = (
            topic
            if r.random() < 0.5
            else [r.choice(WORDS) for _ in range(r.randint(1, 5))]
        )
        call = {
            "function": {
                "name": name,
                "arguments": json.dumps({"query": " ".join(words)}),
            }
        }
        refusal = search_refusal(call, name, searched, limit)
        is_search = name not in ("research_settings", "weather_lookup", "desktop_click")
        if not is_search:
            assert refusal == "", f"{name} is not a search and must never be refused"
            continue
        if not refusal:
            accepted.append((name, search_words({"query": " ".join(words)})))
    local = [a for a in accepted if a[0].endswith(LOCAL_SEARCHES)]
    web = [a for a in accepted if not a[0].endswith(LOCAL_SEARCHES)]
    assert len(local) <= limit and len(web) <= limit
    for i, (tool_a, words_a) in enumerate(accepted):
        for tool_b, words_b in accepted[i + 1 :]:
            if _jaccard(words_a, words_b) >= 0.6:
                # the same words twice: only allowed in two different places, at most one web
                assert tool_a != tool_b
                assert tool_a.endswith(LOCAL_SEARCHES) or tool_b.endswith(
                    LOCAL_SEARCHES
                )


@pytest.mark.parametrize("seed", _cases("local-then-web", 200))
def test_looking_on_this_pc_first_never_blocks_the_web(seed: int) -> None:
    r = _rng(seed)
    query = _words(r, 2, 5)
    searched: list[tuple[str, set[str]]] = []
    for local in r.sample(
        list(LOCAL_SEARCHES), r.randint(1, 3)
    ):  # within the limit of 3
        call = {"function": {"name": local, "arguments": json.dumps({"query": query})}}
        assert search_refusal(call, local, searched, 3) == ""
    web = {
        "function": {
            "name": "browser_search",
            "arguments": json.dumps({"query": query}),
        }
    }
    assert search_refusal(web, "browser_search", searched, 3) == ""


# ---------- 4. Replies: thinking never leaks into what the owner reads ----------


@pytest.mark.parametrize("seed", _cases("think", 400))
def test_thinking_never_leaks_into_the_reply(seed: int) -> None:
    r = _rng(seed)
    secret = "SECRETTHOUGHT" + str(seed)
    answer = _words(r, 1, 20)
    shape = r.choice(["closed", "closed-twice", "unfinished", "only-close", "upper"])
    if shape == "closed":
        content = f"<think>{secret} {_words(r, 0, 30)}</think>{answer}"
    elif shape == "closed-twice":
        content = f"<think>{secret}</think>{answer}<think>{secret}</think>"
    elif shape == "unfinished":
        content = f"{answer}<think>{secret} {_words(r, 0, 30)}"
    elif shape == "only-close":  # the opening tag was in the prompt template
        content = f"{secret} {_words(r, 0, 10)}</think>{answer}"
    else:
        content = f"<THINK>{secret}</THINK>{answer}"
    reply = clean_reply(content)
    assert secret not in reply and "<think>" not in reply.casefold()
    if shape != "unfinished":
        assert secret in thinking_of({"content": content}) or shape == "closed-twice"


# ---------- 5. How hard he thinks, and when he must run the test ----------


@pytest.mark.parametrize("seed", _cases("effort", 300))
def test_effort_is_always_a_known_level_and_grows_with_the_task(seed: int) -> None:
    r = _rng(seed)
    short = _words(r, 1, 6)
    long = (
        " then ".join(_words(r, 10, 20) for _ in range(4))
        + " compare research step by step"
    )
    assert effort_for(short) in ("simple", "normal", "complex")
    order = {"simple": 0, "normal": 1, "complex": 2}
    assert order[effort_for(long)] >= order[effort_for(short)]


@pytest.mark.parametrize("seed", _cases("checked", 300))
def test_asking_for_a_score_or_test_is_always_noticed(seed: int) -> None:
    r = _rng(seed)
    ask = r.choice(
        [
            "show the score",
            "with test",
            "WITH A TEST",
            "quiz me",
            "checked",
            "self-check",
            "the score",
        ]
    )
    words = _words(r, 0, 12).split()
    words.insert(r.randint(0, len(words)), ask)
    assert CHECKED.search(" ".join(words))


# ---------- 6. LM Studio errors: one plain line, and LM Studio's own words kept ----------

LMS_CASES = [
    ("No models loaded. Please load a model", "no model loaded"),
    ("CUDA error: out of memory", "graphics memory"),
    ("vk::Device::allocateMemory: ErrorOutOfDeviceMemory", "graphics memory"),
    ("Failed to load model 'qwen3.5-4b'", "could not load"),
    ("Invalid model identifier 'qwen-x'", "does not have the model"),
    (
        "The number of tokens to keep from the initial prompt is greater than the context length",
        "Context Length 50000",
    ),
]


@pytest.mark.parametrize("seed", _cases("lms-error", 300))
def test_lm_studio_errors_become_one_plain_line(seed: int) -> None:
    r = _rng(seed)
    raw, plain = r.choice(LMS_CASES)
    noisy = _words(r, 0, 8) + " " + raw + " " + _words(r, 0, 8)
    if r.random() < 0.3:
        noisy = noisy.upper()
    out = plain_lmstudio_error(r.choice([400, 404, 500, 503]), noisy)
    assert plain.casefold() in out.casefold()
    assert "LM Studio said:" in out and len(out) < 600


@pytest.mark.parametrize("seed", _cases("lms-unknown", 100))
def test_unknown_lm_studio_errors_are_shown_as_they_are(seed: int) -> None:
    r = _rng(seed)
    status = r.choice([418, 500, 502])
    text = "".join(r.choice("abdfghjkmpqvwxyz ") for _ in range(r.randint(1, 80)))
    out = plain_lmstudio_error(status, text)
    assert out.startswith(f"LM Studio answered {status}")


# ---------- 7. Add from link: names JARVIS can tell apart ----------


@pytest.mark.parametrize("seed", _cases("names", 500))
def test_add_from_link_note_names_are_safe_short_and_distinct(seed: int) -> None:
    r = _rng(seed)
    addon = r.choice(
        ["godot-guides", "awesome gamedev", "Game Datasets!!", "x" * 80, "a/b\\c"]
    )
    folders = "/".join(
        r.choice(WORDS) + "-" + r.choice(WORDS) for _ in range(r.randint(0, 6))
    )
    stem_a = "-".join(r.choice(WORDS) for _ in range(r.randint(2, 9)))
    stem_b = stem_a + "-" + r.choice(["beginners", "experts", "part-two", "advanced"])
    a = _note_name(addon, f"{folders}/{stem_a}.md".lstrip("/"))
    b = _note_name(addon, f"{folders}/{stem_b}.md".lstrip("/"))
    for name in (a, b):
        assert re.fullmatch(r"[a-z0-9-]+", name), name
        assert len(name) <= 58  # JARVIS keeps 60 characters; "-2" must still fit
    assert a != b  # two guides in the same folder never collide
    assert re.fullmatch(r"[a-z0-9-]*", slug(addon)) and len(slug(addon)) <= 48


# ---------- 8. A model going round in its own head is noticed ----------


@pytest.mark.parametrize("seed", _cases("looping", 200))
def test_repeating_the_same_sentence_three_times_is_a_loop(seed: int) -> None:
    r = _rng(seed)
    # Only sentences of 25+ characters count (so a short "Yes." said three times is not a loop).
    sentence = (_words(r, 6, 10) + " and so on").capitalize() + "."
    others = [
        (_words(r, 6, 10) + f" {i}.").capitalize() for i in range(r.randint(0, 6))
    ]
    text = " ".join(
        [
            *others[:2],
            sentence,
            others[2] if len(others) > 2 else "",
            sentence,
            sentence,
        ]
    )
    assert looping(text)
    assert not looping(" ".join(dict.fromkeys(others)))
    assert not looping("Yes. Yes. Yes. Ok. Ok. Ok.")
