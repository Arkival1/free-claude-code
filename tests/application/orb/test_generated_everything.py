"""Generated property tests, round 2: every remaining part of the Orb.

Round 1 covered the parsers, the search guard, Obsidian saves and the route security matrix. This
round covers the rest: YouTube links, Add-from-link parsing, web API answers, the AI helpers'
privacy screen and address check, the Activity panel, what the autopilot may do alone, which tools
a small model is shown, reply clean-up and memory sums, and junk sent to every Orb route by the
owner. Each input is seeded and is its own test, so a failure names the exact case to replay.
"""

import ipaddress
import json
import random
import re
import socket
import string
from typing import Any

import pytest

from free_claude_code.application.orb.activity import ActivityBoard, overall
from free_claude_code.application.orb.addons import parse_link
from free_claude_code.application.orb.apis import parse_public_apis, trim
from free_claude_code.application.orb.autopilot import (
    BLOCKED_WHILE_ALONE,
    HANDS,
    allowed_alone,
)
from free_claude_code.application.orb.brain import (
    drop_old_images,
    drop_repeats,
    estimate_tokens,
    screen_message,
    tool_text,
)
from free_claude_code.application.orb.helpers import privacy_problem, public_https
from free_claude_code.application.orb.toolbox import openai_tool, select_tools
from free_claude_code.application.orb.youtube import YouTubeError, video_id

WORDS = [
    "godot",
    "coyote",
    "time",
    "jump",
    "platformer",
    "physics",
    "player",
    "ledge",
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
    "animation",
    "sprite",
    "shader",
    "camera",
    "export",
    "build",
    "release",
    "crash",
    "model",
    "owner",
    "library",
]
ID_CHARS = string.ascii_letters + string.digits + "-_"


def _cases(name: str, count: int) -> list[Any]:
    base = sum(ord(c) for c in name) * 7919
    return [pytest.param(base + i, id=f"{name}-{i}") for i in range(count)]


def _words(r: random.Random, low: int, high: int) -> str:
    return " ".join(r.choice(WORDS) for _ in range(r.randint(low, high)))


# ---------- YouTube links: exactly one video, or a plain refusal ----------


@pytest.mark.parametrize("seed", _cases("video-id", 200))
def test_a_youtube_link_gives_its_video_or_a_plain_refusal(seed: int) -> None:
    r = random.Random(seed)
    vid = "".join(r.choice(ID_CHARS) for _ in range(11))
    extra = r.choice(["", "&t=42s", "&list=PL123&index=2", "&feature=share"])
    good = r.choice(
        [
            f"https://www.youtube.com/watch?v={vid}{extra}",
            f"https://youtube.com/watch?v={vid}",
            f"https://m.youtube.com/watch?v={vid}",
            f"https://music.youtube.com/watch?v={vid}",
            f"https://youtu.be/{vid}?si=abc",
            f"https://www.youtube.com/shorts/{vid}",
            f"https://www.youtube.com/live/{vid}",
            f"http://www.youtube.com/embed/{vid}",
        ]
    )
    assert video_id(good) == vid
    bad = r.choice(
        [
            f"https://www.youtube.com.evil.example/watch?v={vid}",
            f"https://notyoutube.com/watch?v={vid}",
            f"ftp://www.youtube.com/watch?v={vid}",
            f"https://www.youtube.com/watch?v={vid[:10]}",
            f"https://www.youtube.com/watch?v={vid}x",
            "https://www.youtube.com/playlist?list=PL123",
            f"javascript:alert('{vid}')",
            "",
            "".join(r.choice(string.printable) for _ in range(r.randint(0, 80))),
        ]
    )
    with pytest.raises(YouTubeError):
        video_id(bad)


# ---------- Add from link: known places only, and names that are real names ----------

GH_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


def _name(r: random.Random) -> str:
    return (
        r.choice(WORDS)
        + r.choice(["", "-", "_", "."])
        + r.choice(WORDS)
        + str(r.randint(0, 99))
    )


@pytest.mark.parametrize("seed", _cases("parse-link", 300))
def test_add_from_link_reads_known_places_and_refuses_the_rest(seed: int) -> None:
    r = random.Random(seed)
    owner, repo = _name(r), _name(r)
    kind, url, expect = r.choice(
        [
            ("github", f"https://github.com/{owner}/{repo}", (owner, repo)),
            ("github", f"https://github.com/{owner}/{repo}.git", (owner, repo)),
            (
                "github",
                f"https://github.com/{owner}/{repo}/tree/main/docs",
                (owner, repo),
            ),
            (
                "hf_dataset",
                f"https://huggingface.co/datasets/{owner}/{repo}",
                (owner, repo),
            ),
            ("npm", f"https://www.npmjs.com/package/{repo}", ("", repo)),
            ("pypi", f"https://pypi.org/project/{repo}/", ("", repo)),
        ]
    )
    link = parse_link(url)
    assert link.kind == kind
    if expect[0]:
        assert (link.owner, link.name) == expect
    else:
        assert link.name == expect[1]
    for bad in (
        f"http://github.com/{owner}/{repo}",
        f"https://gitlab.com/{owner}/{repo}",
        f"https://github.com/{owner}",
        f"file:///C:/{owner}/{repo}",
        f"https://huggingface.co/{owner}/{repo}",
        "",
    ):
        with pytest.raises(ValueError):
            parse_link(bad)


@pytest.mark.parametrize("seed", _cases("parse-link-names", 300))
def test_add_from_link_never_passes_on_a_name_github_would_not_allow(seed: int) -> None:
    """The names go straight into api.github.com and codeload.github.com addresses."""
    r = random.Random(seed)
    odd = r.choice(
        [
            "..",
            ".",
            "%2e%2e",
            "..%2F..%2Fusers",
            "a@b",
            "x y",
            "a;b",
            "-start",
            "name%20with%20space",
            "ok" * 60,
            _name(r),
            _name(r),
        ]
    )
    other = _name(r)
    for url in (
        f"https://github.com/{odd}/{other}",
        f"https://github.com/{other}/{odd}",
        f"https://huggingface.co/datasets/{odd}/{other}",
    ):
        try:
            link = parse_link(url)
        except ValueError:
            continue  # refused: fine
        assert GH_NAME.match(link.owner) and GH_NAME.match(link.name), (
            url,
            link.owner,
            link.name,
        )
        assert link.owner not in (".", "..") and link.name not in (".", "..")


# ---------- Web API answers stay small for a 4B model ----------


def _nested(r: random.Random, depth: int = 0) -> Any:
    kind = r.choice(
        ["dict", "list", "str", "int", "none"] if depth < 7 else ["str", "int"]
    )
    wide = max(
        2, 40 >> (2 * depth)
    )  # wide near the top (over the limits), narrow deeper down
    if kind == "dict":
        return {
            "k" * r.randint(1, 90) + str(i): _nested(r, depth + 1)
            for i in range(r.randint(0, wide))
        }
    if kind == "list":
        return [_nested(r, depth + 1) for _ in range(r.randint(0, wide))]
    if kind == "str":
        return "x" * r.randint(0, 2000)
    return None if kind == "none" else r.randint(-(10**9), 10**9)


def _measure(data: Any, depth: int = 0) -> None:
    assert depth <= 5
    if isinstance(data, dict):
        assert len(data) <= 25 and all(len(k) <= 60 for k in data)
        for v in data.values():
            _measure(v, depth + 1)
    elif isinstance(data, list):
        assert len(data) <= 10
        for v in data:
            _measure(v, depth + 1)
    elif isinstance(data, str):
        assert len(data) <= 400


@pytest.mark.parametrize("seed", _cases("trim", 150))
def test_web_api_answers_are_always_trimmed_small(seed: int) -> None:
    data = _nested(random.Random(seed))
    small = trim(data)
    _measure(small)
    json.dumps(small)  # still plain JSON


@pytest.mark.parametrize("seed", _cases("public-apis", 100))
def test_the_public_api_list_parser_keeps_only_real_rows(seed: int) -> None:
    r = random.Random(seed)
    lines = []
    for _ in range(r.randint(0, 12)):
        kind = r.choice(["heading", "row", "junk", "row-no-link"])
        if kind == "heading":
            lines.append(f"### {r.choice(WORDS).title()}")
        elif kind == "row":
            lines.append(
                f"| [{r.choice(WORDS)}](https://{r.choice(WORDS)}.example/api) | {_words(r, 1, 6)} | `apiKey` | Yes | Yes |"
            )
        elif kind == "row-no-link":
            lines.append(f"| {r.choice(WORDS)} | x | No | Yes | Yes |")
        else:
            lines.append(
                "".join(r.choice(string.printable) for _ in range(r.randint(0, 60)))
            )
    rows = parse_public_apis("\n".join(lines))
    for row in rows:
        assert row["link"].startswith(("http://", "https://")) and row["category"]
        assert set(row) == {"name", "link", "about", "auth", "https", "category"}


# ---------- AI helpers: private things never leave, private addresses refused ----------


def _private_bit(r: random.Random) -> str:
    return r.choice(
        [
            f"{r.choice(WORDS)}.{r.choice(WORDS)}@gmail.com",
            f"+44 7{r.randint(100, 999)} {r.randint(100000, 999999)}",
            f"C:\\Users\\{r.choice(WORDS)}\\Documents\\{r.choice(WORDS)}.txt",
            f"/home/{r.choice(WORDS)}/secret.txt",
            "sk-"
            + "".join(
                r.choice(string.ascii_letters + string.digits) for _ in range(30)
            ),
            "ghp_"
            + "".join(
                r.choice(string.ascii_letters + string.digits) for _ in range(36)
            ),
            f"password: {r.choice(WORDS)}123",
            f"api_key={r.choice(WORDS)}",
            f"https://{r.choice(WORDS)}.example/file?token={r.randint(10**6, 10**7)}",
        ]
    )


@pytest.mark.parametrize("seed", _cases("privacy-flag", 200))
def test_a_question_with_something_private_is_stopped(seed: int) -> None:
    r = random.Random(seed)
    words = _words(r, 0, 15).split()
    words.insert(r.randint(0, len(words)), _private_bit(r))
    assert privacy_problem(" ".join(words))


@pytest.mark.parametrize("seed", _cases("privacy-clean", 100))
def test_an_ordinary_question_is_not_stopped(seed: int) -> None:
    r = random.Random(seed)
    question = _words(r, 3, 25).capitalize() + "?"
    assert privacy_problem(question) is None
    assert privacy_problem("x" * 1501)  # pasting whole notes is stopped by length


def _address(r: random.Random, public: bool) -> str:
    if public:
        return r.choice(
            ["93.184.216.34", "140.82.112.3", "2606:4700:4700::1111", "151.101.1.69"]
        )
    return r.choice(
        [
            f"10.{r.randint(0, 255)}.{r.randint(0, 255)}.{r.randint(1, 254)}",
            f"192.168.{r.randint(0, 255)}.{r.randint(1, 254)}",
            f"172.{r.randint(16, 31)}.0.{r.randint(1, 254)}",
            f"127.0.0.{r.randint(1, 254)}",
            "169.254.169.254",
            "::1",
            "fd00::1",
            "fe80::1%eth0",
            "0.0.0.0",
        ]
    )


@pytest.mark.parametrize("seed", _cases("public-https", 150))
def test_ai_helper_addresses_must_be_public_https(seed: int) -> None:
    r = random.Random(seed)
    host = f"{r.choice(WORDS)}.example"
    public = r.random() < 0.5
    addrs = [_address(r, public)] + (
        [_address(r, True)] if public else [_address(r, r.random() < 0.5)]
    )
    url = f"https://{host}/v1"
    if public:
        assert public_https(url, resolve=lambda _h: addrs) == url
    else:
        with pytest.raises(ValueError):
            public_https(url, resolve=lambda _h: addrs)
    for bad in (
        f"http://{host}/v1",
        f"https://user:pw@{host}/",
        "https:///nohost",
        "ftp://x.example",
    ):
        with pytest.raises(ValueError):
            public_https(bad, resolve=lambda _h: [_address(r, True)])
    assert all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs) == public


# ---------- The Activity panel never shows nonsense ----------


@pytest.mark.parametrize("seed", _cases("activity", 200))
def test_the_activity_panel_keeps_every_field_sane(seed: int) -> None:
    r = random.Random(seed)
    board = ActivityBoard(clock=lambda: 1_000.0)
    junk: list[Any] = [
        None,
        -5,
        0,
        3,
        50,
        51,
        10**6,
        2.5,
        "7",
        "",
        "x" * 500,
        [],
        {},
        True,
    ]
    for _ in range(r.randint(1, 30)):
        board.update(
            r.choice(["a", "b", "c", None, "x" * 100]),
            title=r.choice([*junk, _words(r, 1, 60)]),
            status=r.choice(["running", "done", "failed", "waiting", "exploded", None]),
            step=r.choice(junk),
            steps=r.choice(junk),
            percent=r.choice([None, -50, 0, 33.3, 100, 250, 1e9]),
            log=r.choice([None, ["line " * 100] * 20, ["ok"], "not a list"]),
        )
    for task in board.snapshot()["tasks"]:
        assert task["status"] in {
            "running",
            "waiting",
            "done",
            "failed",
            "cancelled",
            "stale",
        }
        assert task["percent"] is None or 0 <= task["percent"] <= 100
        for name in ("step", "steps"):
            assert task[name] is None or (
                isinstance(task[name], int) and 0 <= task[name] <= 50
            )
        assert len(task["title"]) <= 200 and len(task["id"]) <= 64
        assert len(task["log"]) <= 6 and all(len(line) <= 200 for line in task["log"])
        done = overall(task)
        assert done is None or 0 <= done <= 100


# ---------- What the autopilot may do alone ----------


@pytest.mark.parametrize("seed", _cases("alone", 150))
def test_the_autopilot_never_does_the_owners_jobs_alone(seed: int) -> None:
    r = random.Random(seed)
    prefix = r.choice(["", "jarvis__", "mcp__jarvis__", "x__"])
    blocked = r.choice(BLOCKED_WHILE_ALONE) + r.choice(["", "_now", "_v2"])
    assert not allowed_alone(prefix + blocked, use_apps=r.choice([True, False]))
    hands = r.choice(HANDS) + r.choice(["", "_image", "_named"])
    assert allowed_alone(prefix + hands, use_apps=True)
    assert not allowed_alone(prefix + hands, use_apps=False)
    plain = r.choice(
        ["knowledge_search", "workspace_write", "light_research", "jarvis_status"]
    )
    assert allowed_alone(prefix + plain, use_apps=r.choice([True, False]))


# ---------- Which tools a small model is shown ----------


@pytest.mark.parametrize("seed", _cases("select-tools", 200))
def test_the_small_model_is_shown_a_bounded_relevant_set(seed: int) -> None:
    r = random.Random(seed)
    names = list(
        dict.fromkeys(
            f"{r.choice(WORDS)}_{r.choice(WORDS)}_{i}" for i in range(r.randint(0, 80))
        )
    )
    tools = [{"name": n, "description": _words(r, 0, 20)} for n in names]
    always = r.sample(names, min(len(names), r.randint(0, 4))) if names else []
    limit = r.randint(1, 20)
    prompt = _words(r, 0, 12)
    chosen = select_tools(tools, prompt, always=always, limit=limit)
    picked = [t["name"] for t in chosen]
    assert len(picked) <= limit and len(set(picked)) == len(picked)
    assert set(picked) <= set(names)
    matching = [n for n in names if any(a in n for a in always)]
    assert set(matching[:limit]) <= set(picked) or len(matching) > limit
    assert [
        t["name"] for t in select_tools(tools, prompt, always=always, limit=limit)
    ] == picked


@pytest.mark.parametrize("seed", _cases("openai-tool", 100))
def test_every_tool_becomes_a_valid_openai_function(seed: int) -> None:
    r = random.Random(seed)
    tool = {
        "name": r.choice([_words(r, 1, 1), 42, None]),
        "description": r.choice([None, "", "d" * 5000, _words(r, 1, 30)]),
        "inputSchema": r.choice(
            [
                None,
                "junk",
                [],
                {"type": "object", "properties": {"q": {"type": "string"}}},
            ]
        ),
    }
    out = openai_tool(tool)
    assert out["type"] == "function"
    fn = out["function"]
    assert isinstance(fn["name"], str) and len(fn["description"]) <= 1024
    assert (
        isinstance(fn["parameters"], dict) and fn["parameters"].get("type") == "object"
    )


# ---------- Reply clean-up and memory sums ----------


@pytest.mark.parametrize("seed", _cases("drop-repeats", 150))
def test_removing_repeats_is_stable_and_never_adds_text(seed: int) -> None:
    r = random.Random(seed)
    sentences = [(_words(r, 5, 12) + ".").capitalize() for _ in range(r.randint(1, 6))]
    text = "\n".join(
        " ".join(r.choice(sentences) for _ in range(r.randint(1, 5)))
        for _ in range(r.randint(1, 6))
    )
    once = drop_repeats(text)
    assert drop_repeats(once) == once
    assert len(once) <= len(text)
    assert set(once.split()) <= set(text.split())


@pytest.mark.parametrize("seed", _cases("tool-text", 100))
def test_tool_results_unwrap_to_plain_text(seed: int) -> None:
    r = random.Random(seed)
    value = r.choice([_words(r, 1, 8), {"a": r.randint(0, 9)}, [1, 2], None, 7])
    ok = r.choice([True, False])
    raw = json.dumps(
        {"ok": ok, "result": value} if ok else {"ok": False, "error": _words(r, 1, 5)}
    )
    text = tool_text(raw)
    if not ok:
        assert text.startswith("ERROR: ")
    elif isinstance(value, str):
        assert text == value
    else:
        assert json.loads(text) == value
    junk = "".join(r.choice(string.printable) for _ in range(r.randint(0, 50)))
    assert isinstance(tool_text(junk), str)


@pytest.mark.parametrize("seed", _cases("tokens", 100))
def test_memory_estimate_grows_with_every_message(seed: int) -> None:
    r = random.Random(seed)
    messages: list[dict[str, Any]] = []
    last = estimate_tokens(messages)
    for _ in range(r.randint(1, 20)):
        if r.random() < 0.2:
            messages.append(
                screen_message([("desktop_screenshot", "data:image/png;base64,AAAA")])
            )
        else:
            messages.append(
                {
                    "role": r.choice(["user", "assistant", "tool"]),
                    "content": _words(r, 0, 80),
                }
            )
        now = estimate_tokens(messages)
        assert now > last
        last = now


@pytest.mark.parametrize("seed", _cases("images", 50))
def test_old_screenshots_are_dropped_and_their_words_kept(seed: int) -> None:
    r = random.Random(seed)
    messages: list[dict[str, Any]] = []
    for i in range(r.randint(1, 8)):
        messages.append({"role": "user", "content": f"note {i}"})
        if r.random() < 0.6:
            messages.append(
                screen_message([("desktop_screenshot", "data:image/png;base64,AAAA")])
            )
    drop_old_images(messages)
    assert not any(isinstance(m.get("content"), list) for m in messages)
    assert [
        m["content"] for m in messages if str(m["content"]).startswith("note ")
    ] == [
        f"note {i}"
        for i in range(
            sum(1 for m in messages if str(m["content"]).startswith("note "))
        )
    ]


# ---------- Junk sent to every Orb route by the owner: refused, never a crash ----------

# These download big models, reach the internet, or start programs: not fuzzed here.
NOT_FUZZED = {
    "/orb/api/voice/setup",
    "/orb/api/ears/setup",
    "/orb/api/youtube/audio",
    "/orb/api/youtube/transcript",
    "/orb/api/transcribe",
    "/orb/api/listen",
    "/orb/api/speak",
    "/orb/api/tools/reload",
    "/orb/api/library/open",
    "/orb/api/addons/update_all",
    "/orb/api/apis/call",
    "/orb/api/helpers/test",
    "/orb/api/advise",
    "/orb/api/addons/check",
    "/orb/api/sites/x/export",
}


def _junk(r: random.Random, depth: int = 0) -> Any:
    kind = r.choice(
        ["str", "long", "int", "neg", "float", "bool", "none", "list", "dict"]
        if depth < 3
        else ["str", "int", "none"]
    )
    return {
        "str": lambda: _words(r, 0, 4),
        "long": lambda: "z" * r.choice([1_001, 5_000, 25_000, 200_000]),
        "int": lambda: r.randint(0, 10**6),
        "neg": lambda: -r.randint(1, 10**6),
        "float": lambda: r.uniform(-1e9, 1e9),
        "bool": lambda: r.choice([True, False]),
        "none": lambda: None,
        "list": lambda: [_junk(r, depth + 1) for _ in range(r.randint(0, 5))],
        "dict": lambda: {
            r.choice(FIELDS): _junk(r, depth + 1) for _ in range(r.randint(0, 5))
        },
    }[kind]()


FIELDS = [
    "text",
    "plan_id",
    "plan_ids",
    "url",
    "name",
    "model",
    "local_only",
    "enabled",
    "paused",
    "idle_minutes",
    "voice",
    "speed",
    "question",
    "helper",
    "id",
    "decision",
    "api",
    "params",
    "key",
    "title",
    "kind",
    "section",
    "theme",
    "motion",
    "palette",
    "normal_questions",
    "pass_mark",
    "light_level",
    "topic",
    "image",
]


def _fuzz_routes() -> list[str]:
    from tests.api.test_orb_routes_generated import ROUTES

    return sorted({p for m, p, _o in ROUTES if m == "POST" and p not in NOT_FUZZED})


FUZZ = [
    pytest.param(path, seed, id=f"{path}-{seed}")
    for path in _fuzz_routes()
    for seed in range(8)
]


@pytest.mark.parametrize(("path", "seed"), FUZZ)
def test_junk_from_the_owner_is_refused_never_a_crash(
    monkeypatch: Any, tmp_path: Any, path: str, seed: int
) -> None:
    monkeypatch.setenv(
        "HOME", str(tmp_path)
    )  # nothing is written to a real settings folder
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    def no_network(*_a: Any, **_k: Any) -> Any:
        raise OSError("the network is off in this test")

    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    from tests.api.test_orb_routes import app_with_fake_brain, local_client

    app, _brain = app_with_fake_brain()
    owner = local_client(app)
    r = random.Random(sum(map(ord, path)) * 31 + seed)
    body = r.choice(
        [_junk(r), {f: _junk(r) for f in r.sample(FIELDS, r.randint(1, 6))}]
    )
    status = owner.post(path, json=body).status_code
    assert (status != 500 and status < 500) or status == 503, (
        path,
        body if len(str(body)) < 300 else "big body",
        status,
    )
