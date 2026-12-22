import json
import sys
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from free_claude_code.application.orb import (
    McpError,
    McpServerSpec,
    McpStdioClient,
    McpToolbox,
    OrbBrain,
    OrbStudio,
    select_tools,
)
from free_claude_code.application.orb.brain import (
    DECIDE_NOW,
    EFFORT,
    IMAGE_TOKENS,
    OLD_SCREEN,
    OUT_OF_STEPS,
    STOP_LOOPING,
    TIME_UP,
    clean_reply,
    drop_repeats,
    effort_for,
    estimate_tokens,
    looping,
    thinking_of,
)
from free_claude_code.application.orb.studio import SpeechInbox, bundled_skills
from free_claude_code.application.orb.toolbox import load_server_specs

FAKE_SERVER = str(Path(__file__).with_name("fake_mcp_server.py"))


def fake_spec(name: str = "jarvis") -> McpServerSpec:
    return McpServerSpec(name=name, command=sys.executable, args=("-u", FAKE_SERVER))


@pytest.fixture
def toolbox():
    box = McpToolbox([fake_spec()])
    yield box
    box.close()


class FakeLmStudio:
    """Scripted OpenAI-compatible LM Studio answers."""

    def __init__(self, answers, context=None):
        self.answers = list(answers)
        self.requests: list[dict] = []
        self.context = context  # what LM Studio reports as the loaded model's memory

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v0/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "text-embed", "type": "embeddings", "state": "loaded"},
                        {"id": "other", "type": "llm", "state": "not-loaded"},
                        {
                            "id": "qwen3.5-4b",
                            "type": "llm",
                            "state": "loaded",
                            **(
                                {"loaded_context_length": self.context}
                                if self.context
                                else {}
                            ),
                        },
                    ]
                },
            )
        body = json.loads(request.content)
        self.requests.append(body)
        answer = dict(self.answers.pop(0) if self.answers else {"content": "ok"})
        if "_status" in answer:
            return httpx.Response(int(answer["_status"]), text=str(answer["_text"]))
        finish = answer.pop("_finish", "stop")
        return httpx.Response(
            200, json={"choices": [{"message": answer, "finish_reason": finish}]}
        )

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


def tool_call(name: str, args: dict, call_id: str = "c1") -> dict:
    return {
        "content": "<think>planning</think>",
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ],
    }


def make_brain(lm: FakeLmStudio, box, **kw) -> OrbBrain:
    return OrbBrain(
        base_url="http://127.0.0.1:1234/v1",
        toolbox=box,
        skills="You are JARVIS.",
        http=lm.client(),
        clock=lambda: datetime(2026, 11, 27, 20, 15),
        **kw,
    )


def test_stdio_client_lists_and_calls_tools_and_ignores_banner():
    client = McpStdioClient(fake_spec())
    client.start()
    try:
        assert client.server_info == {"name": "fake"}
        names = [t["name"] for t in client.list_tools()]
        assert names == [
            "memory_offload",
            "memory_resume",
            "weather_lookup",
            "desktop_click",
            "desktop_screenshot",
        ]
        assert client.call_tool("weather_lookup", {"city": "Leeds"}) == "Sunny in Leeds"
        assert client.call_tool("desktop_click", {}) == "ERROR: no screen"
        with pytest.raises(McpError, match="nope"):
            client.request("resources/list", {})
    finally:
        client.close()
    assert not client.alive


def test_stdio_client_reports_missing_program():
    client = McpStdioClient(McpServerSpec(name="ghost", command="no-such-program-xyz"))
    with pytest.raises(McpError, match="Could not start tool server 'ghost'"):
        client.start()


def test_load_server_specs_reads_lmstudio_mcp_json(tmp_path):
    path = tmp_path / "mcp.json"
    path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "jarvis-clean-v3": {
                        "command": "C:/JARVIS/.venv/Scripts/python.exe",
                        "args": ["server.py"],
                        "env": {"PYTHONUTF8": "1"},
                        "cwd": "C:/JARVIS",
                    },
                    "remote": {"url": "https://example.invalid/mcp"},
                }
            }
        ),
        encoding="utf-8",
    )
    specs, skipped = load_server_specs(path)
    assert specs == [
        McpServerSpec(
            name="jarvis-clean-v3",
            command="C:/JARVIS/.venv/Scripts/python.exe",
            args=("server.py",),
            env={"PYTHONUTF8": "1"},
            cwd="C:/JARVIS",
        )
    ]
    assert skipped == ["remote: only local (command) servers are supported"]


def test_toolbox_without_lmstudio_config_has_no_tools(tmp_path):
    box = McpToolbox.from_lmstudio([tmp_path / "missing.json"])
    assert box.tools() == []
    assert "not found" in box.problems[0]
    assert box.call("anything", {}).startswith("ERROR")


def test_select_tools_keeps_memory_tools_and_matches_the_request():
    tools = [
        {"name": "memory_recall", "description": "search memory"},
        {"name": "weather_lookup", "description": "Get the weather forecast"},
        {"name": "desktop_click", "description": "Click a button"},
        {"name": "video_notes", "description": "Make notes from a YouTube video"},
    ]
    picked = [t["name"] for t in select_tools(tools, "What's the weather forecast?")]
    assert picked == ["memory_recall", "weather_lookup"]
    picked = [t["name"] for t in select_tools(tools, "notes from this youtube video")]
    assert picked == ["memory_recall", "video_notes"]
    assert len(select_tools(tools, "click weather video", limit=2)) == 2


def test_clean_reply_drops_thinking():
    assert clean_reply("<think>hmm</think> Hello sir.") == "Hello sir."
    assert clean_reply("reasoning only</think>Answer") == "Answer"


def test_brain_uses_loaded_model_runs_tools_and_resumes_memory(toolbox):
    lm = FakeLmStudio(
        [
            tool_call("weather_lookup", {"city": "Leeds"}),
            {"content": "Sunny in Leeds, sir."},
        ]
    )
    brain = make_brain(lm, toolbox)
    reply = brain.ask("What's the weather forecast in Leeds?")
    assert reply.text == "Sunny in Leeds, sir."
    assert reply.tools_used == ["weather_lookup"]
    assert reply.model == "qwen3.5-4b"
    first = lm.requests[0]
    assert first["model"] == "qwen3.5-4b"
    offered = [t["function"]["name"] for t in first["tools"]]
    assert "weather_lookup" in offered and "desktop_click" not in offered
    assert "You are JARVIS." in first["messages"][0]["content"]
    # The time and the memory ride in the owner's message (the opening never changes).
    said = first["messages"][-1]["content"]
    assert "Owner's name is Spawn" in said and "Friday 27 November 2026" in said
    tool_message = lm.requests[1]["messages"][-1]
    assert tool_message == {
        "role": "tool",
        "tool_call_id": "c1",
        "content": "Sunny in Leeds",
    }


def test_brain_reports_bad_tool_arguments_to_the_model(toolbox):
    bad = tool_call("weather_lookup", {})
    bad["tool_calls"][0]["function"]["arguments"] = "{not json"
    lm = FakeLmStudio([bad, {"content": "Sorry."}])
    reply = make_brain(lm, toolbox).ask("weather?")
    assert reply.text == "Sorry."
    assert "not valid JSON" in lm.requests[1]["messages"][-1]["content"]


def test_brain_compacts_old_turns_into_obsidian_memory(toolbox):
    lm = FakeLmStudio([])
    brain = make_brain(lm, toolbox, context_tokens=2000)
    for i in range(6):
        lm.answers.append({"content": f"Answer {i} " + "detail " * 40})
        brain.ask(f"Question {i} " + "words " * 40)
    assert any(m["role"] == "user" for m in brain.history)
    assert "Question 0" not in json.dumps(brain.history)
    assert brain.memory_note  # summary kept in the prompt
    saved = toolbox.call("memory_offload", {"title": "probe"})
    assert "saved)" in saved and not saved.startswith("Saved note 'probe' (1 saved)")


def test_brain_new_conversation_saves_to_vault(toolbox):
    lm = FakeLmStudio(
        [{"content": "Noted."}, {"content": "## Facts about the owner\nLikes tea"}]
    )
    brain = make_brain(lm, toolbox)
    brain.ask("Remember I like tea")
    saved = brain.new_conversation()
    assert saved.startswith("Saved note 'Orb conversation 2026-11-27 20:15'")
    assert brain.history == []
    assert "Likes tea" in brain.memory_note


def test_brain_explains_when_lmstudio_is_off(toolbox):
    def refuse(request):
        raise httpx.ConnectError("refused")

    brain = OrbBrain(
        base_url="http://127.0.0.1:1234/v1",
        toolbox=toolbox,
        skills="",
        model="qwen",
        http=httpx.Client(transport=httpx.MockTransport(refuse)),
        starter=lambda: False,
    )
    brain.resumed = True
    with pytest.raises(RuntimeError, match="Open LM Studio"):
        brain.ask("hi")


def test_brain_starts_lmstudio_server_once_when_it_is_off(toolbox):
    lm = FakeLmStudio([{"content": "Online, sir."}])
    state = {"up": False, "starts": 0}

    def handler(request):
        if not state["up"]:
            raise httpx.ConnectError("refused")
        return lm.handler(request)

    def start():
        state["starts"] += 1
        state["up"] = True
        return True

    brain = OrbBrain(
        base_url="http://127.0.0.1:1234/v1",
        toolbox=toolbox,
        skills="",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        starter=start,
    )
    brain.resumed = True
    assert brain.ask("status?").text == "Online, sir."
    assert state["starts"] == 1 and brain.model == "qwen3.5-4b"


def test_a_long_think_is_asked_to_decide_and_keeps_a_chat_log(toolbox):
    lm = FakeLmStudio(
        [
            {"content": "<think>hmm, the owner wants", "_finish": "length"},
            {
                "content": "Here it is.",
                "reasoning_content": "They want a short answer.",
            },
        ]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    reply = brain.ask("explain")
    assert reply.text == "Here it is." and reply.thinking == "They want a short answer."
    # A simple message: a short step; a think that fills it is told to decide (not given 16,000 more).
    assert [r["max_tokens"] for r in lm.requests] == [900, 2500]
    assert lm.requests[1]["messages"][-1]["content"] == DECIDE_NOW
    assert [(m["who"], m["text"]) for m in brain.log] == [
        ("you", "explain"),
        ("jarvis", "Here it is."),
    ]
    assert brain.log[0]["at"] == "20:15"


def test_clean_reply_drops_a_tool_call_written_as_text():
    call = "<tool_call>\n<function=skills_read>\n<parameter=skill_id>\nx\n</parameter>\n</function>\n</tool_call>"
    assert clean_reply(f"Let me look, sir.\n\n{call}") == "Let me look, sir."
    assert clean_reply("On it. <tool_call><function=database_sea") == "On it."
    assert clean_reply(call) == ""
    assert clean_reply("Use <b>tool_call</b> tags.") == "Use <b>tool_call</b> tags."


@pytest.mark.parametrize(
    "last",
    [
        {
            "content": '<tool_call>{"name": "weather_lookup", "arguments": {"city": "Leeds"}}</tool_call>'
        },
        tool_call("weather_lookup", {"city": "Leeds"}),
    ],
    ids=["written", "called"],
)
def test_a_last_answer_that_is_only_a_tool_call_says_so_plainly(toolbox, last):
    """No tools are offered for the last answer: a written call was raw code in the owner's chat, a real one "Done."."""
    same = tool_call("weather_lookup", {"city": "Leeds"})
    lm = FakeLmStudio([same, same, same, last])
    reply = make_brain(lm, toolbox).ask("weather in Leeds?")
    assert reply.text.startswith("I could not finish that, sir. I had used: weather_")
    assert "<" not in reply.text


def test_clean_reply_drops_an_unfinished_think():
    assert clean_reply("<think>still going") == ""
    assert thinking_of({"content": "<think>still going"}) == "still going"
    assert thinking_of({"content": "plan</think>Answer"}) == "plan"


def test_speech_inbox_returns_only_new_items():
    inbox = SpeechInbox(keep=3)
    first = inbox.say("one")
    inbox.say("two", source="lmstudio")
    assert [i["text"] for i in inbox.after(first)] == ["two"]
    for n in range(5):
        inbox.say(str(n))
    assert len(inbox.after(0)) == 3 and inbox.last_id == 7


def test_bundled_skills_teach_voice_and_obsidian_memory():
    skills = bundled_skills()
    assert "read aloud" in skills
    assert "memory_offload" in skills and "memory_recall" in skills


def test_studio_status_before_and_after_first_use(toolbox):
    lm = FakeLmStudio([{"content": "Hello."}])
    studio = OrbStudio(
        lambda: "http://127.0.0.1:1234/v1",
        toolbox_factory=lambda: toolbox,
        brain_factory=lambda **kw: OrbBrain(**kw, http=lm.client()),
    )
    assert studio.status()["started"] is False
    assert studio.ask("hi").text == "Hello."
    status = studio.status()
    assert (
        status["started"] and status["turns"] == 1 and status["servers"] == ["jarvis"]
    )
    assert status["has_memory"] is True


def test_tool_text_unwraps_jarvis_results():
    from free_claude_code.application.orb.brain import tool_text

    assert tool_text('{"ok": true, "result": "Owner likes tea"}') == "Owner likes tea"
    assert tool_text('{"ok": false, "error": "Permission files disabled"}') == (
        "ERROR: Permission files disabled"
    )
    assert tool_text('{"ok": true, "result": {"saved": "x.md"}}') == '{"saved": "x.md"}'
    assert tool_text("plain words") == "plain words"
    assert tool_text('["not", "jarvis"]') == '["not", "jarvis"]'


def test_a_greeting_offers_no_tool_by_chance():
    """ "good morning" offered workflow_cancel ("Stop a workflow for good"), and a small model kept calling it."""
    tools = [
        {"name": "workflow_cancel", "description": "Stop a workflow for good, sir."},
        {"name": "study_report", "description": "The morning summary."},
    ]
    picked = [t["name"] for t in select_tools(tools, "Hey JARVIS, good morning sir")]
    assert picked == ["study_report"]


def test_brain_asks_jarvis_tool_finder_and_offers_those_tools():
    class Finder:
        def __init__(self):
            self.calls = []

        def tools(self):
            names = ["tool_finder", "memory_recall", "jarvis_status"] + [
                f"other_{i}" for i in range(30)
            ]
            return [
                {
                    "name": n,
                    "description": "other things" if n.startswith("other") else n,
                    "inputSchema": {"type": "object"},
                }
                for n in names
            ]

        def has(self, suffix):
            return (
                suffix
                if suffix in {"tool_finder", "memory_offload", "memory_resume"}
                else None
            )

        def call(self, name, args):
            self.calls.append((name, args))
            if name == "tool_finder":
                return json.dumps(
                    {
                        "ok": True,
                        "result": {
                            "found": [
                                {
                                    "tool": "jarvis_status",
                                    "example": "jarvis_status()",
                                    "does": "version",
                                }
                            ]
                        },
                    }
                )
            return json.dumps({"ok": True, "result": {"version": "3.7.4"}})

    box = Finder()
    lm = FakeLmStudio(
        [tool_call("jarvis_status", {}), {"content": "I'm on 3.7.4, sir."}]
    )
    brain = make_brain(lm, box)
    reply = brain.ask("which version are you on")
    assert reply.tools_used == ["jarvis_status"]
    assert ("tool_finder", {"request": "which version are you on"}) in box.calls
    first = lm.requests[0]
    assert "jarvis_status" in [t["function"]["name"] for t in first["tools"]]
    said = first["messages"][-1]["content"]
    assert "Tools that fit this message" in said and "jarvis_status()" in said


def test_toolbox_tells_jarvis_it_runs_inside_fcc(tmp_path):
    config = tmp_path / "mcp.json"
    config.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "jarvis": {
                        "command": "python",
                        "args": ["server.py"],
                        "env": {"A": "1"},
                    }
                }
            }
        )
    )
    box = McpToolbox.from_lmstudio([config])
    spec = box._specs[0]
    assert spec.env == {"A": "1", "JARVIS_DRIVER": "fcc"}


def test_brain_lists_every_tool_and_can_load_one_it_was_not_shown(toolbox):
    lm = FakeLmStudio(
        [
            tool_call("load_tools", {"names": ["weather_lookup", "nope"]}),
            tool_call("weather_lookup", {"city": "Leeds"}, call_id="c2"),
            {"content": "Sunny in Leeds, sir."},
        ]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    reply = brain.ask("hello there")
    first, second = lm.requests[0], lm.requests[1]
    system = first["messages"][0]["content"]
    assert "All your tools (5 in total)" in system and "weather_lookup" in system
    offered = lambda body: {t["function"]["name"] for t in body["tools"]}  # noqa: E731
    assert "weather_lookup" not in offered(first) and "load_tools" in offered(first)
    assert "weather_lookup" in offered(second)
    loaded = second["messages"][-1]["content"]
    assert "weather_lookup" in loaded and "No tool called: nope" in loaded
    assert reply.text == "Sunny in Leeds, sir."
    assert reply.tools_used == ["load_tools", "weather_lookup"]


def test_screenshots_reach_the_model_words_first_and_only_the_newest_is_kept(toolbox):
    lm = FakeLmStudio(
        [
            tool_call("desktop_screenshot", {}),
            tool_call("desktop_screenshot", {}, call_id="c2"),
            {"content": "I can see the Save button, sir."},
        ]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    assert brain.ask("what is on my screen").text == "I can see the Save button, sir."
    second, third = lm.requests[1]["messages"], lm.requests[2]["messages"]
    assert "[screenshot attached" in second[-2]["content"]
    look = second[-1]["content"]
    assert look[0]["type"] == "text" and "desktop_screenshot" in look[0]["text"]
    assert look[1]["image_url"]["url"] == "data:image/jpeg;base64,U0hPVA1"
    images = [m for m in third if isinstance(m.get("content"), list)]
    assert len(images) == 1  # the older screenshot was swapped for a short note
    assert images[0]["content"][1]["image_url"]["url"].endswith("U0hPVA2")
    assert any(m.get("content") == OLD_SCREEN for m in third)


def test_a_model_that_cannot_see_gets_told_to_use_named_controls(toolbox):
    lm = FakeLmStudio(
        [tool_call("desktop_screenshot", {}), {"content": "ok"}, {"content": "done"}]
    )

    def handler(request):
        body = json.loads(request.content)
        if any(isinstance(m.get("content"), list) for m in body.get("messages", [])):
            return httpx.Response(400, text="Model does not support image input")
        return lm.handler(request)

    brain = OrbBrain(
        base_url="http://127.0.0.1:1234/v1",
        toolbox=toolbox,
        skills="",
        model="qwen",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    brain.resumed = True
    assert brain.ask("look at my screen").text == "ok"
    assert brain.vision is False
    assert "desktop_ui_controls" in brain._call_tool("desktop_screenshot", {})


def test_a_screenshot_counts_as_one_picture_not_its_size():
    big = {
        "type": "image_url",
        "image_url": {"url": "data:image/jpeg;base64," + "A" * 300_000},
    }
    message = {"role": "user", "content": [{"type": "text", "text": "look"}, big]}
    assert estimate_tokens([message]) < IMAGE_TOKENS + 100


def test_a_message_with_a_screenshot_shows_it_and_keeps_the_words_later(toolbox):
    lm = FakeLmStudio(
        [{"content": "Close the cookie banner first, sir."}, {"content": "ok"}]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    brain.ask("what do you think", images=["data:image/jpeg;base64,U0NSRUVO"])
    sent = lm.requests[0]["messages"][-1]["content"]
    assert sent[0]["type"] == "text" and sent[0]["text"].startswith(
        "(Note for JARVIS: "
    )
    assert sent[0]["text"].endswith("\n\nwhat do you think")
    assert sent[1]["image_url"]["url"].endswith("U0NSRUVO")
    brain.ask("and now?", images=["data:image/jpeg;base64,TkVX"])
    second = lm.requests[1]["messages"]
    old = [
        m
        for m in second
        if isinstance(m.get("content"), str) and OLD_SCREEN in m["content"]
    ]
    assert old and old[0]["content"].startswith(sent[0]["text"])  # the words, as sent
    assert brain.log[0]["text"] == "what do you think"


def test_the_same_tool_twice_in_a_row_is_not_run_again_and_it_answers(toolbox):
    lm = FakeLmStudio(
        [
            tool_call("weather_lookup", {"city": "Leeds"}),
            tool_call("weather_lookup", {"city": "Leeds"}, call_id="c2"),
            tool_call("weather_lookup", {"city": "Leeds"}, call_id="c3"),
            {"content": "Sunny in Leeds, sir."},
        ]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    reply = brain.ask("weather in leeds")
    assert reply.text == "Sunny in Leeds, sir."
    assert reply.tools_used == ["weather_lookup"]  # run once, not three times
    assert "NOT RUN" in lm.requests[2]["messages"][-1]["content"]
    assert lm.requests[3]["messages"][-1]["content"] == STOP_LOOPING
    assert "tools" not in lm.requests[3]


def test_a_think_going_round_in_circles_is_told_to_answer(toolbox):
    circle = "I should check the weather first. " * 6
    lm = FakeLmStudio(
        [
            {"content": "", "reasoning_content": circle, "_finish": "length"},
            {"content": "It is sunny, sir."},
        ]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    assert brain.ask("weather?").text == "It is sunny, sir."
    assert lm.requests[1]["max_tokens"] == 1200  # no extra room for more circles
    assert lm.requests[1]["messages"][-1]["content"] == STOP_LOOPING
    assert looping(circle) and not looping(
        "One thought. Then another one entirely. Done now."
    )


def test_repeated_sentences_in_a_reply_are_kept_once():
    text = "The hub needs power from its own adapter. The hub needs power from its own adapter. Plug it in."
    assert drop_repeats(text) == "The hub needs power from its own adapter. Plug it in."


def test_memory_is_saved_before_the_models_real_context_is_full(toolbox):
    lm = FakeLmStudio([], context=6000)
    brain = make_brain(lm, toolbox, model="qwen3.5-4b", reply_tokens=500)
    brain.resumed = True
    for i in range(8):
        lm.answers.append({"content": f"Answer {i} " + "detail " * 200})
        brain.ask(f"Question {i} " + "words " * 200)
    assert brain.context_size() == 6000  # read from LM Studio, not assumed
    assert "Question 0" not in json.dumps(brain.history)
    assert any(
        line["who"] == "note" and "Obsidian" in line["text"] for line in brain.log
    )
    for body in lm.requests:  # never sent more than the model can hold
        assert estimate_tokens(body["messages"]) < 6000


def test_a_long_job_inside_one_message_saves_old_results_and_a_full_memory_recovers(
    toolbox,
):
    lm = FakeLmStudio(
        [
            *[
                tool_call("weather_lookup", {"city": f"City {n}"}, call_id=f"c{n}")
                for n in range(5)
            ],
            {
                "_status": 400,
                "_text": "The number of tokens to keep exceeds the context length",
            },
            {"content": "Done, sir."},
        ],
        context=4000,
    )
    brain = make_brain(lm, toolbox, model="qwen3.5-4b", reply_tokens=300)
    brain.resumed = True
    big = "x" * 3000
    original = toolbox.call_rich

    def chatty(name, args):
        text, images = original(name, args)
        return (text + " " + big if name == "weather_lookup" else text), images

    toolbox.call_rich = chatty
    reply = brain.ask("weather in five cities")
    assert reply.text == "Done, sir."
    squeezed = [
        m
        for m in brain.history
        if m["role"] == "tool" and str(m["content"]).startswith("(Saved")
    ]
    assert squeezed  # older results saved to Obsidian and replaced by a pointer
    saved = toolbox.call("memory_offload", {"title": "probe"})
    assert not saved.startswith("Saved note 'probe' (1 saved)")


def test_how_hard_he_thinks_depends_on_the_task():
    assert effort_for("what time is it") == "simple"
    assert effort_for("search amazon for a usb c hub") == "simple"
    assert (
        effort_for("why does my laptop get hot when I play games at night") == "normal"
    )
    assert (
        effort_for(
            "build a godot game with a player, then design the levels, then write the code step by step"
        )
        == "complex"
    )
    assert EFFORT["complex"]["step"] > EFFORT["simple"]["step"]


def test_similar_searches_are_refused_and_searches_are_capped(toolbox):
    lm = FakeLmStudio(
        [
            tool_call("weather_lookup", {"city": "Leeds"}),
            tool_call("research_search", {"topic": "usb c hub review"}, call_id="s1"),
            tool_call("research_search", {"topic": "usb-c hub reviews"}, call_id="s2"),
            {"content": "The best one is the Anker, sir."},
        ]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    original = toolbox.call_rich
    toolbox.call_rich = lambda name, args: (
        ("results: Anker hub", [])
        if name == "research_search"
        else original(name, args)
    )
    toolbox.tools = lambda: [
        *McpToolbox.tools(toolbox),
        {
            "name": "research_search",
            "description": "Search the web",
            "inputSchema": {"type": "object"},
        },
    ]
    assert (
        brain.ask("find the best usb c hub").text == "The best one is the Anker, sir."
    )
    assert reply_tool(lm, 3).startswith(
        "NOT RUN: you already searched for almost the same words"
    )
    assert brain.progress == {}  # cleared when the answer is ready


def reply_tool(lm, request_index):
    return lm.requests[request_index]["messages"][-1]["content"]


def test_time_limit_and_stop_end_the_message_with_an_answer(toolbox, monkeypatch):
    import free_claude_code.application.orb.brain as brain_module

    clock = {"t": 0.0}
    monkeypatch.setattr(brain_module.time, "monotonic", lambda: clock["t"])

    def slow(request):
        clock["t"] += (
            200  # every step takes 200 s: past the simple limit (180 s) after one step
        )
        return lm.handler(request)

    lm = FakeLmStudio(
        [
            tool_call("weather_lookup", {"city": "Leeds"}),
            {"content": "Sunny so far, sir."},
        ]
    )
    brain = OrbBrain(
        base_url="http://127.0.0.1:1234/v1",
        toolbox=toolbox,
        skills="",
        model="qwen",
        http=httpx.Client(transport=httpx.MockTransport(slow)),
    )
    brain.resumed = True
    assert brain.ask("weather in leeds").text == "Sunny so far, sir."
    assert lm.requests[-1]["messages"][-1]["content"] == TIME_UP
    lm.answers[:] = [
        tool_call("weather_lookup", {"city": "York"}),
        tool_call("weather_lookup", {"city": "Hull"}),
    ]
    real = lm.handler

    def press_stop(request):
        brain.stop()  # the owner presses Stop while JARVIS is working
        return real(request)

    monkeypatch.setattr(lm, "handler", press_stop)
    reply = brain.ask("weather in york")
    # the tool it chose while Stop was pressed never ran
    assert reply.text == "Stopped, sir."


def test_light_research_with_test_gets_time_to_wait_for_its_score(toolbox):
    lm = FakeLmStudio([{"content": "ok"}])
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    brain.ask("light research with test: best usb c hub")
    assert (
        brain.effort["seconds"] == 600
        and brain.effort["step"] == EFFORT["simple"]["step"]
    )


def test_a_tool_call_written_as_text_is_still_run(toolbox):
    from free_claude_code.application.orb.brain import text_tool_calls

    # Qwen sometimes writes the call inside its thinking instead of making it.
    lm = FakeLmStudio(
        [
            {
                "content": "",
                "reasoning_content": "Step 4 now\n<tool_call>\n<function=weather_lookup>\n"
                "<parameter=city>\nLeeds\n</parameter>\n</function>\n</tool_call>",
            },
            {"content": "It is sunny in Leeds."},
        ]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    reply = brain.ask("weather in Leeds?")
    assert reply.text == "It is sunny in Leeds."
    assert reply.tools_used == ["weather_lookup"]
    assert "Sunny in Leeds" in json.dumps(lm.requests[1]["messages"])
    # JSON form too; made-up tool names are ignored.
    known = {"weather_lookup"}
    found = text_tool_calls(
        '<tool_call>{"name": "weather_lookup", "arguments": {"city": "York"}}</tool_call>'
        "<tool_call><function=format_disk></function></tool_call>",
        known,
    )
    assert [json.loads(c["function"]["arguments"]) for c in found] == [{"city": "York"}]


def test_asking_for_the_score_turns_on_light_researchs_test():
    from free_claude_code.application.orb.brain import CHECKED

    class Box:
        def __init__(self):
            self.calls = []

        def tools(self):
            return [{"name": "light_research", "description": "x", "inputSchema": {}}]

        def has(self, name):
            return name == "light_research"

        def call(self, name, args):
            self.calls.append((name, dict(args)))
            return "findings"

    box = Box()
    lm = FakeLmStudio(
        [
            tool_call("light_research", {"question": "Godot coyote time"}),
            {"content": "Done."},
        ]
    )
    brain = make_brain(lm, box, model="qwen")
    brain.resumed = True
    brain.ask('do light research on "Godot coyote time". Show the score at the end.')
    assert box.calls == [
        ("light_research", {"question": "Godot coyote time", "check": True})
    ]
    assert not CHECKED.search("light research on cats")


def _search_tools(box, names):
    base = McpToolbox.tools(box)
    box.call_rich = lambda name, args: (f"results from {name}", [])
    box.tools = lambda: [
        *base,
        *(
            {"name": n, "description": "Search", "inputSchema": {"type": "object"}}
            for n in names
        ),
    ]


def test_looking_on_the_pc_first_then_the_web_is_research_not_a_loop(toolbox):
    lm = FakeLmStudio(
        [
            tool_call("research_settings", {}, "a"),
            tool_call("knowledge_search", {"query": "godot coyote time"}, "b"),
            tool_call("offline_search", {"query": "godot coyote time"}, "c"),
            tool_call("browser_search", {"query": "godot coyote time"}, "d"),
            tool_call("browser_search", {"query": "coyote time godot"}, "e"),
            {"content": "Coyote time is a short grace period, sir."},
        ]
    )
    _search_tools(
        toolbox,
        ["research_settings", "knowledge_search", "offline_search", "browser_search"],
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    brain.ask("search godot coyote time")
    assert reply_tool(lm, 4) == "results from browser_search"  # local first, then web
    assert reply_tool(lm, 5).startswith(
        "NOT RUN: you already searched for almost the same words"
    )  # the same place twice is still a loop


def test_web_searches_are_still_capped(toolbox):
    lm = FakeLmStudio(
        [
            *(
                tool_call("browser_search", {"query": topic}, topic)
                for topic in ("usb hubs", "laptop stands", "desk lamps", "web cams")
            ),
            {"content": "ok"},
        ]
    )
    _search_tools(toolbox, ["browser_search"])
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    brain.ask("search for desk gear")  # simple: 3 web searches
    assert reply_tool(lm, 4).startswith("NOT RUN: that is enough searching on the web")


def test_stop_also_stops_the_rest_of_the_step(toolbox):
    calls = [
        {
            "id": f"c{i}",
            "type": "function",
            "function": {"name": "weather_lookup", "arguments": f'{{"city": "C{i}"}}'},
        }
        for i in range(3)
    ]
    lm = FakeLmStudio([{"content": "", "tool_calls": calls}])
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    ran = []
    real = toolbox.call_rich

    def call(name, args):
        ran.append(args)
        brain.stop()  # the owner presses Stop during the first tool
        return real(name, args)

    toolbox.call_rich = call
    assert brain.ask("weather in three cities").text.startswith("Stopped, sir.")
    assert len(ran) == 1
    answers = [m for m in brain.history if m["role"] == "tool"]
    stopped = "NOT RUN: the owner pressed Stop."
    assert [m["content"] for m in answers[1:]] == [stopped, stopped]


def test_a_long_talk_is_summarised_whole_not_just_its_end(toolbox):
    lm = FakeLmStudio([{"content": f"summary {i}"} for i in range(5)])
    brain = make_brain(lm, toolbox, model="qwen")
    old = [{"role": "user", "content": "My dog is called Biscuit."}]
    for i in range(60):
        old += [
            {"role": "user", "content": f"question {i} " + "x" * 400},
            {"role": "assistant", "content": "answer " + "y" * 400},
        ]
    summary = brain._summarise(old)
    assert "Biscuit" in lm.requests[0]["messages"][-1]["content"]
    assert summary == "summary 0\n\nsummary 1\n\nsummary 2"


def test_time_up_is_kept_when_memory_fills_on_the_last_step(toolbox):
    lm = FakeLmStudio(
        [
            {"_status": 400, "_text": "context length exceeded"},
            {"content": "summary"},
            {"content": "Here is what I found, sir."},
        ]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    brain.history = [{"role": "user", "content": "hi"}]
    brain._turn = brain.history[0]
    nudge = {"role": "user", "content": TIME_UP}
    brain._complete([*brain._messages(), nudge], [])
    assert lm.requests[-1]["messages"][-1]["content"] == TIME_UP


def test_the_same_words_on_two_web_tools_is_still_a_loop(toolbox):
    lm = FakeLmStudio(
        [
            tool_call("light_research", {"question": "godot coyote time"}, "a"),
            tool_call("browser_search", {"query": "godot coyote time"}, "b"),
            {"content": "ok"},
        ]
    )
    _search_tools(toolbox, ["light_research", "browser_search"])
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    brain.ask("search godot coyote time")
    assert reply_tool(lm, 2).startswith(
        "NOT RUN: you already searched for almost the same words (light_research)"
    )


def _weather_steps(n):
    return [
        tool_call("weather_lookup", {"city": f"City{i}"}, f"w{i}") for i in range(n)
    ]


def test_a_long_job_gets_more_steps_and_is_not_called_a_loop(toolbox):
    lm = FakeLmStudio([*_weather_steps(10), {"content": "All ten done, sir."}])
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    reply = brain.ask("check the weather in ten cities then report each one")
    assert reply.text == "All ten done, sir."
    assert all(
        STOP_LOOPING not in str(m.get("content"))
        for r in lm.requests
        for m in r["messages"]
    )


def test_running_out_of_steps_asks_for_a_full_report_not_a_loop_warning(toolbox):
    lm = FakeLmStudio([*_weather_steps(8), {"content": "Step 1 ... step 8, sir."}])
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    reply = brain.ask("weather please")  # simple: 8 steps
    assert reply_tool(lm, len(lm.requests) - 1) == OUT_OF_STEPS
    assert reply.text == "Step 1 ... step 8, sir."


def test_every_summary_part_keeps_a_share_of_the_in_session_memory(toolbox):
    lm = FakeLmStudio([{"content": f"summary {i} " + "z" * 3000} for i in range(5)])
    brain = make_brain(lm, toolbox, model="qwen")
    old = [{"role": "user", "content": "My dog is called Biscuit."}]
    for i in range(60):
        old += [
            {"role": "user", "content": f"question {i} " + "x" * 400},
            {"role": "assistant", "content": "answer " + "y" * 400},
        ]
    turn = {"role": "user", "content": "and now?"}
    brain.history, brain._turn = [*old, turn], turn
    assert brain._compact_older_turns(force=True)
    assert "summary 0" in brain.memory_note  # the part with Biscuit is not pushed out
    assert "summary 2" in brain.memory_note
    assert len(brain.memory_note) <= 3500


def test_stop_pressed_while_a_message_starts_is_not_lost(toolbox, monkeypatch):
    lm = FakeLmStudio(
        [tool_call("weather_lookup", {"city": "Leeds"}), {"content": "Sunny, sir."}]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    real = brain._make_room

    def saving(force=False):
        brain.stop()  # the owner presses Stop while older talk is saved to Obsidian
        return real(force)

    monkeypatch.setattr(brain, "_make_room", saving)
    assert brain.ask("weather in leeds").text.startswith("Stopped, sir.")
    assert lm.requests == []  # no step was started after Stop
    monkeypatch.setattr(brain, "_make_room", real)
    lm.answers[:] = [{"content": "Hello, sir."}]
    assert brain.ask("hi").text == "Hello, sir."  # the next message is not stopped


class LoadsLater(FakeLmStudio):
    """LM Studio before and after it loads the model (just-in-time loading)."""

    def __init__(self, answers):
        super().__init__(answers)
        self.loaded_with: int | None = None

    def handler(self, request):
        if request.url.path.endswith("/api/v0/models"):
            model = {"id": "qwen3.5-4b", "type": "llm", "max_context_length": 262144}
            if self.loaded_with:
                model.update(state="loaded", loaded_context_length=self.loaded_with)
            else:
                model.update(state="not-loaded")
            return httpx.Response(200, json={"data": [model]})
        return super().handler(request)


def test_memory_size_is_what_the_model_is_loaded_with_not_its_maximum(toolbox):
    lm = LoadsLater([{"content": "ok"}, {"content": "ok"}])
    brain = make_brain(lm, toolbox, model="qwen3.5-4b")
    brain.resumed = True
    brain.ask("hi")  # not loaded yet: the default, never the model's 262K maximum
    assert brain.context_size() == 50_000
    lm.loaded_with = 16384  # LM Studio loaded it (or the owner reloaded it smaller)
    brain.ask("hi again")
    assert brain.context_size() == 16384
    lm.loaded_with = 4096  # LM Studio's default when it loads a model by itself
    with pytest.raises(RuntimeError, match="Context Length 50000"):
        brain.ask("and again")
    assert brain.history[-1]["role"] == "assistant"  # no unanswered message left behind


def test_a_summary_too_big_for_the_model_is_split_not_sent_as_the_chat(toolbox):
    lm = FakeLmStudio(
        [
            {"_status": 400, "_text": "context length exceeded"},
            {"content": "first half"},
            {"content": "second half"},
        ]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.history = [{"role": "user", "content": "hi"}]
    assert brain._summarise_text("a" * 10_000) == "first half\n\nsecond half"
    assert all(
        r["messages"][0]["content"].startswith("You write long-term memory notes")
        for r in lm.requests
    )
    assert brain.history == [{"role": "user", "content": "hi"}]  # the talk is untouched


def test_a_very_long_talk_keeps_its_start(toolbox):
    lm = FakeLmStudio([{"content": f"summary {i}"} for i in range(5)])
    brain = make_brain(lm, toolbox, model="qwen")
    old = [{"role": "user", "content": "My dog is called Biscuit."}]
    old += [{"role": "user", "content": "x" * 30_000} for _ in range(5)]
    brain._summarise(old)
    assert len(lm.requests) == 5
    assert "Biscuit" in lm.requests[0]["messages"][-1]["content"]


def test_lm_studio_errors_are_explained_in_one_plain_line(toolbox):
    from free_claude_code.application.orb.brain import plain_lmstudio_error

    lm = FakeLmStudio(
        [
            {
                "_status": 404,
                "_text": '{"error": "No models loaded. Please load a model in the '
                'developer page or use the `lms load` command."}',
            }
        ]
    )
    brain = make_brain(lm, toolbox, model="qwen")
    brain.resumed = True
    with pytest.raises(RuntimeError, match=r"^LM Studio has no model loaded"):
        brain.ask("hi")
    assert plain_lmstudio_error(
        500, "vk::Device::allocateMemory: ErrorOutOfDeviceMemory"
    ).startswith("LM Studio ran out of graphics memory")
    assert plain_lmstudio_error(418, "teapot").startswith("LM Studio answered 418")


def test_the_orb_stays_thinking_until_every_message_is_answered():
    import threading

    from free_claude_code.application.orb.brain import OrbReply

    gate, started = threading.Event(), threading.Event()

    class SlowBrain(OrbBrain):
        def ask(self, text, images=()):
            if text == "slow":
                started.set()
                gate.wait(5)
            return OrbReply(text="ok")

    studio = OrbStudio(
        lambda: "http://127.0.0.1:1234/v1",
        toolbox_factory=object,
        brain_factory=SlowBrain,
    )
    slow = threading.Thread(target=studio.ask, args=("slow",))
    slow.start()
    assert started.wait(5)
    studio.ask("quick")  # the desktop orb's mini chat, while the orb's message runs
    assert studio.state == "thinking"  # so the autopilot still waits
    gate.set()
    slow.join(5)
    assert studio.state == "idle"


class StrictMemory:
    """A JARVIS toolbox with JARVIS's real rule: memory_offload refuses 15000+ characters."""

    def __init__(self):
        self.notes: list[tuple[str, str]] = []

    def tools(self):
        return [{"name": "memory_offload", "description": "x", "inputSchema": {}}]

    def has(self, name):
        return name if name == "memory_offload" else None

    def call(self, name, args):
        content = args["content"]
        if len(content) > 15000:
            return json.dumps(
                {"ok": False, "error": "Memory content must be under 15000 characters"}
            )
        self.notes.append((args["title"], content))
        return json.dumps({"ok": True, "result": "saved"})


def test_a_long_save_to_obsidian_is_split_so_nothing_is_lost():
    box = StrictMemory()
    brain = make_brain(FakeLmStudio([]), box, model="qwen")
    paragraphs = [
        f"Paragraph {i}: " + "words " * 200 for i in range(60)
    ]  # about 75,000 chars
    brain._offload("\n\n".join(paragraphs))
    assert len(box.notes) > 1 and all(len(c) <= 15000 for _, c in box.notes)
    saved = "\n\n".join(c for _, c in box.notes)
    assert all(p.strip() in saved for p in paragraphs)  # every paragraph made it
    titles = [t for t, _ in box.notes]
    assert titles[0].endswith(f"part 1 of {len(titles)}") and len(set(titles)) == len(
        titles
    )
    box.notes.clear()
    brain._offload("short note")  # one note, no part number
    assert box.notes == [("Orb conversation 2026-11-27 20:15", "short note")]


def test_a_long_task_saves_all_its_tool_results_not_the_first_15000_characters():
    box = StrictMemory()
    brain = make_brain(FakeLmStudio([]), box, model="qwen")
    brain.history = [{"role": "user", "content": "research everything"}]
    for i in range(8):
        brain.history.append(
            {
                "role": "tool",
                "tool_call_id": str(i),
                "content": f"RESULT-{i} " + "x" * 5000,
            }
        )
    brain._turn = brain.history[0]
    assert brain._squeeze_this_turn()
    saved = "".join(c for _, c in box.notes)
    assert all(f"RESULT-{i}" in saved for i in range(6))  # the 6 older ones, whole
    assert all(len(c) <= 15000 for _, c in box.notes)


def test_split_for_offload_never_drops_text():
    from free_claude_code.application.orb.brain import split_for_offload

    assert split_for_offload("") == [] and split_for_offload("  hi  ") == ["hi"]
    one_line = "y" * 40_000  # no line breaks at all: hard splits, nothing lost
    parts = split_for_offload(one_line, 14_000)
    assert "".join(parts) == one_line and all(len(p) <= 14_000 for p in parts)
