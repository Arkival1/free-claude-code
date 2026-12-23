import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from free_claude_code.application.orb import OrbBrain, OrbReply
from free_claude_code.core.version import package_version
from tests.api.support import create_test_app


class NoTools:
    def tools(self):
        return []

    def has(self, suffix):
        return None

    def call(self, name, arguments):
        return "ERROR: none"


class FakeBrain(OrbBrain):
    def __init__(self):
        super().__init__(
            base_url="http://127.0.0.1:1234/v1", toolbox=NoTools(), skills=""
        )
        self.asked = []

    def ask(self, text: str, images=()) -> OrbReply:
        self.asked.append(text)
        self.images = list(images)
        self.history.append({"role": "user", "content": text})
        return OrbReply(
            text=f"You said {text}", tools_used=["memory_recall"], model="m"
        )

    def list_models(self) -> list[dict[str, object]]:
        return [{"id": "qwen3.5-4b", "loaded": True}]

    def all_models(self) -> list[dict[str, object]]:
        # Only this fake's list: a real Magnitude on this PC must not change the test.
        return [{**m, "server": "LM Studio"} for m in self.list_models()]

    def new_conversation(self) -> str:
        return "Saved note 'Orb conversation'"

    def resume(self, topic: str = "") -> str:
        self.memory_note = "remembered " + topic
        return self.memory_note


def local_client(app, origin=None, owner=True):
    """The orb page: it knows the owner token. owner=False is JARVIS talking to FCC directly."""
    headers = {"origin": origin} if origin else {}
    if owner:
        token = getattr(app.state, "orb_owner_token", None) or "test-owner-token"
        app.state.orb_owner_token = token
        headers["x-orb-owner"] = token
    return TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000), headers=headers
    )


def app_with_fake_brain():
    from free_claude_code.application.orb import OrbStudio

    app = create_test_app()
    brain = FakeBrain()
    app.state.orb_studio = OrbStudio(
        lambda: "http://127.0.0.1:1234/v1",
        toolbox_factory=lambda: None,
        brain_factory=lambda **kw: brain,
    )
    return app, brain


def test_orb_page_and_assets_are_served_locally():
    client = local_client(create_test_app())
    page = client.get("/orb")
    assert page.status_code == 200
    assert f"/orb/assets/{package_version()}/orb.js" in page.text
    assert page.headers["cache-control"] == "no-store"
    for name in ("orb.js", "orb.css", "app-icon.svg"):
        assert client.get(f"/orb/assets/{package_version()}/{name}").status_code == 200
    assert (
        client.get(f"/orb/assets/{package_version()}/../admin_routes.py").status_code
        == 404
    )
    assert client.get("/orb/assets/0.0.0/orb.js").status_code == 404


def test_orb_refuses_remote_clients_and_foreign_websites():
    app = create_test_app()
    remote = TestClient(app, base_url="http://127.0.0.1", client=("10.0.0.9", 5000))
    assert remote.get("/orb").status_code == 403
    evil = local_client(app, origin="https://evil.example")
    assert (
        evil.post("/orb/api/chat", json={"text": "delete my files"}).status_code == 403
    )
    assert evil.post("/orb/api/say", json={"text": "hi"}).status_code == 403


def test_orb_chat_models_and_memory_endpoints():
    app, brain = app_with_fake_brain()
    client = local_client(app)
    answer = client.post("/orb/api/chat", json={"text": "  hello  "}).json()
    assert answer == {
        "reply": "You said hello",
        "tools_used": ["memory_recall"],
        "compacted": False,
        "model": "m",
        "thinking": "",
        "pictures": [],  # screenshots JARVIS found in the owner's Database (none here)
    }
    assert client.get("/orb/api/models").json()["models"][0]["id"] == "qwen3.5-4b"
    assert (
        client.post("/orb/api/model", json={"model": "qwen3.5-4b"}).status_code == 200
    )
    assert brain.model == "qwen3.5-4b"
    assert client.post("/orb/api/new").json()["saved"].startswith("Saved note")
    resumed = client.post("/orb/api/resume", json={"topic": "tea"}).json()
    assert resumed == {"memory": "remembered tea", "loaded": True}
    status = client.get("/orb/api/status").json()
    assert status["turns"] == 1 and status["version"] == package_version()
    assert client.post("/orb/api/chat", json={"text": ""}).status_code == 422


def test_orb_chat_errors_are_reported_plainly():
    app, brain = app_with_fake_brain()

    def broken(_text, images=()):
        raise RuntimeError("Could not reach LM Studio. Open LM Studio.")

    brain.ask = broken
    response = local_client(app).post("/orb/api/chat", json={"text": "hi"})
    assert response.status_code == 503
    assert "Open LM Studio" in response.json()["detail"]
    assert (
        "Open LM Studio"
        in local_client(app).get("/orb/api/status").json()["last_error"]
    )


def test_jarvis_can_speak_through_the_orb_inbox():
    app, _ = app_with_fake_brain()
    client = local_client(app)
    first = client.post(
        "/orb/api/say", json={"text": "Download finished, sir."}
    ).json()["id"]
    client.post("/orb/api/say", json={"text": "Notes saved.", "source": "lmstudio"})
    items = client.get(f"/orb/api/inbox?after={first}").json()["items"]
    assert [(i["text"], i["source"]) for i in items] == [("Notes saved.", "lmstudio")]


def test_advisor_switch_and_advise_endpoint():
    app, _ = app_with_fake_brain()
    client = local_client(app)
    off = client.post("/orb/api/advise", json={"question": "which tool?"}).json()
    assert off["advice"].startswith("ERROR: the advisor is off")
    assert client.post("/orb/api/advisor", json={"model": "lmstudio/qwen"}).json() == {
        "advisor_model": "lmstudio/qwen"
    }
    assert client.get("/orb/api/status").json()["advisor_model"] == "lmstudio/qwen"
    assert client.post("/orb/api/advisor", json={"model": None}).json() == {
        "advisor_model": None
    }
    evil = local_client(app, origin="https://evil.example")
    assert evil.post("/orb/api/advisor", json={"model": "x"}).status_code == 403
    assert evil.post("/orb/api/advise", json={"question": "x"}).status_code == 403


def test_offline_voice_endpoints():
    import numpy as np

    from free_claude_code.application.orb import OrbStudio
    from free_claude_code.application.orb.voice import JarvisVoice

    class Speaker:
        def get_voice_style(self, name):
            return np.ones(4, dtype=np.float32)

        def create(self, text, *, voice, speed, lang):
            return np.zeros(240, dtype=np.float32), 24000

    app = create_test_app()
    voice = JarvisVoice(Path(tempfile.mkdtemp()), kokoro_factory=lambda m, v: Speaker())
    app.state.orb_studio = OrbStudio(lambda: "http://127.0.0.1:1234/v1", voice=voice)
    client = local_client(app)
    status = client.get("/orb/api/voice").json()
    assert (
        status["ready"] is False
        and status["voice"] == "jarvis"
        and status["download_mb"] == 121
    )
    assert client.post("/orb/api/speak", json={"text": "hello"}).status_code == 503
    voice_dir = voice.root
    voice_dir.mkdir(parents=True, exist_ok=True)
    from free_claude_code.application.orb import voice as voice_mod

    for name, size in (voice_mod.MODEL_FILE, voice_mod.VOICES_FILE):
        with (voice_dir / name).open("wb") as handle:
            handle.truncate(size)  # sparse placeholder of the right size
    spoken = client.post("/orb/api/speak", json={"text": "Good evening, sir."})
    assert spoken.status_code == 200 and spoken.headers["content-type"] == "audio/wav"
    assert spoken.content[:4] == b"RIFF"
    ok = client.post(
        "/orb/api/voice/settings",
        json={"voice": "bm_george", "speed": 1.2, "effect": False},
    )
    assert ok.json()["voice"] == "bm_george" and ok.json()["effect"] is False
    assert (
        client.post("/orb/api/voice/settings", json={"voice": "nope"}).status_code
        == 400
    )
    evil = local_client(app, origin="https://evil.example")
    assert evil.post("/orb/api/speak", json={"text": "x"}).status_code == 403
    assert client.get(f"/orb/assets/{package_version()}/core-orb.js").status_code == 200


def test_listen_privacy_and_local_advisor_routes():
    from free_claude_code.application.orb import OrbStudio
    from free_claude_code.application.orb.ears import LocalEars

    class Whisper:
        def transcribe(self, audio, **kw):
            from types import SimpleNamespace

            return iter([SimpleNamespace(text=" hello jarvis ")]), None

    root = Path(tempfile.mkdtemp())
    ears = LocalEars(
        root, model_factory=lambda p: Whisper(), decoder=lambda a: [0.0] * 16000
    )
    app = create_test_app()
    app.state.orb_studio = OrbStudio(lambda: "http://127.0.0.1:1234/v1", ears=ears)
    client = local_client(app)
    assert client.get("/orb/api/ears").json()["ready"] is False
    assert client.post("/orb/api/listen", content=b"audio").status_code == 503
    (root / "base.en").mkdir()
    (root / "base.en" / "model.bin").write_bytes(b"x")
    heard = client.post(
        "/orb/api/listen", content=b"audio", headers={"content-type": "audio/webm"}
    )
    assert heard.json() == {"text": "hello jarvis"}
    assert (
        client.post("/orb/api/advisor", json={"model": "claude-sonnet"}).status_code
        == 400
    )
    assert client.post("/orb/api/advisor", json={"model": "lmstudio/qwen"}).json() == {
        "advisor_model": "lmstudio/qwen"
    }
    off = client.post("/orb/api/privacy", json={"local_only": False}).json()
    assert off == {"local_only": False, "advisor_model": "lmstudio/qwen"}
    evil = local_client(app, origin="https://evil.example")
    assert evil.post("/orb/api/listen", content=b"audio").status_code == 403
    assert evil.post("/orb/api/privacy", json={"local_only": False}).status_code == 403


def test_transcribe_endpoint_for_jarvis_video_notes():
    from types import SimpleNamespace

    from free_claude_code.application.orb import OrbStudio
    from free_claude_code.application.orb.ears import LocalEars

    class Whisper:
        def transcribe(self, samples, **kw):
            return iter([SimpleNamespace(start=1.0, text="hello")]), None

    root = Path(tempfile.mkdtemp())
    (root / "base.en").mkdir()
    (root / "base.en" / "model.bin").write_bytes(b"x")
    ears = LocalEars(
        root, model_factory=lambda p: Whisper(), decoder=lambda a: [0.0] * 16000
    )
    app = create_test_app()
    app.state.orb_studio = OrbStudio(lambda: "http://127.0.0.1:1234/v1", ears=ears)
    out = local_client(app).post("/orb/api/transcribe", content=b"opus-bytes").json()
    assert out["lines"] == ["[00:00:01] hello"]
    evil = local_client(app, origin="https://evil.example")
    assert evil.post("/orb/api/transcribe", content=b"x").status_code == 403


def test_youtube_audio_and_transcript_endpoints():
    from types import SimpleNamespace

    from free_claude_code.application.orb import OrbStudio
    from free_claude_code.application.orb.ears import LocalEars
    from free_claude_code.application.orb.youtube import YouTubeAudio

    class Whisper:
        def transcribe(self, samples, **kw):
            return iter([SimpleNamespace(start=2.0, text="welcome")]), None

    root = Path(tempfile.mkdtemp())
    (root / "base.en").mkdir()
    (root / "base.en" / "model.bin").write_bytes(b"x")
    downloads = root / "dl"
    downloads.mkdir()
    (downloads / "WftF2zJkvHY.m4a").write_bytes(b"m4a-audio")
    app = create_test_app()
    app.state.orb_studio = OrbStudio(
        lambda: "http://127.0.0.1:1234/v1",
        ears=LocalEars(
            root, model_factory=lambda p: Whisper(), decoder=lambda a: [0.0] * 16000
        ),
    )
    app.state.orb_youtube = YouTubeAudio(downloads)
    client = local_client(app)
    audio = client.post(
        "/orb/api/youtube/audio", json={"url": "https://youtu.be/WftF2zJkvHY"}
    )
    assert audio.status_code == 200 and audio.content == b"m4a-audio"
    assert audio.headers["x-audio-ext"] == "m4a"
    out = client.post(
        "/orb/api/youtube/transcript", json={"url": "https://youtu.be/WftF2zJkvHY"}
    ).json()
    assert out["lines"] == ["[00:00:02] welcome"] and out["video_id"] == "WftF2zJkvHY"
    bad = client.post(
        "/orb/api/youtube/audio",
        json={"url": "https://evil.example/watch?v=WftF2zJkvHY"},
    )
    assert bad.status_code == 502 and "Only YouTube" in bad.json()["detail"]
    evil = local_client(app, origin="https://evil.example")
    assert (
        evil.post(
            "/orb/api/youtube/audio", json={"url": "https://youtu.be/WftF2zJkvHY"}
        ).status_code
        == 403
    )


def test_activity_feed_and_jarvis_job_progress():
    app, _ = app_with_fake_brain()
    client = local_client(app)
    client.post(
        "/orb/api/activity", json={"note": "Used job_status", "source": "lmstudio"}
    )
    client.post(
        "/orb/api/activity",
        json={
            "id": "job-7",
            "title": "Video notes",
            "step": 3,
            "steps": 6,
            "step_name": "Transcribing",
            "log": ["a", "b"],
        },
    )
    snap = client.get("/orb/api/activity").json()
    assert snap["feed"][-1]["text"] == "Used job_status"
    task = snap["tasks"][0]
    assert (
        task["id"] == "job-7" and task["overall"] == 50.0 and task["log"] == ["a", "b"]
    )
    evil = local_client(app, origin="https://evil.example")
    assert evil.post("/orb/api/activity", json={"note": "x"}).status_code == 403


def test_the_side_panel_reads_what_jarvis_does_and_thinks():
    from free_claude_code.application.orb.live_work import LiveWork

    app, brain = app_with_fake_brain()
    client = local_client(app)
    ready = client.get("/orb/api/activity").json()["live"]
    assert ready["state"] == "ready" and ready["steps"] == [] and ready["chat"] == 0
    app.state.orb_studio.brain()
    brain.work = LiveWork()
    brain.work.begins("open reddit")
    brain.work.step()
    brain.work.hears("The owner wants Reddit.", "")
    live = client.get("/orb/api/activity").json()["live"]
    assert live["state"] == "working" and live["now"] == "Thinking"
    assert live["steps"][0]["thought"] == "The owner wants Reddit."
    assert live["started"] <= client.get("/orb/api/activity").json()["now"]
    for name in ("chat.js", "chat.css", "side.js", "side.css"):
        assert client.get(f"/orb/assets/{package_version()}/{name}").status_code == 200


def test_autopilot_routes_show_status_change_settings_and_pause(tmp_path, monkeypatch):
    from free_claude_code.application.orb.autopilot import Autopilot

    app, _ = app_with_fake_brain()
    pilot = Autopilot(app.state.orb_studio, tmp_path / "ap", idle_seconds=lambda: None)
    monkeypatch.setattr(pilot, "start", lambda: False)  # no background thread here
    app.state.orb_autopilot = pilot
    client = local_client(app)
    status = client.get("/orb/api/autopilot").json()
    assert status["settings"]["enabled"] is True and status["settings"]["study"] is True
    assert (
        client.post("/orb/api/autopilot", json={"study_hours": "nope"}).status_code
        == 400
    )
    got = client.post(
        "/orb/api/autopilot", json={"idle_minutes": 5, "study_hours": "01:00-06:00"}
    ).json()
    assert got["settings"]["idle_minutes"] == 5
    assert client.post("/orb/api/autopilot/pause", json={"paused": True}).json() == {
        "paused": True
    }
    assert client.post("/orb/api/autopilot/kick").json() == {"kicked": True}
    pilot.summary = "While you were away: x"
    assert client.post("/orb/api/autopilot/summary/dismiss").json() == {
        "dismissed": True
    }
    assert client.get("/orb/api/autopilot").json()["summary"] == ""
    assert (
        client.get(
            "/orb/api/autopilot", headers={"origin": "https://evil.example"}
        ).status_code
        == 403
    )


def test_only_the_orb_page_can_change_helpers_and_approve_apis(tmp_path):
    from free_claude_code.application.orb.apis import ApiLibrary
    from free_claude_code.application.orb.helpers import AiHelpers

    app, _ = app_with_fake_brain()
    app.state.orb_studio.helpers = AiHelpers(
        tmp_path, None, resolve=lambda h: ["140.82.112.21"]
    )
    app.state.orb_apis = ApiLibrary(tmp_path, resolve=lambda h: ["140.82.112.21"])
    pilot = type("P", (), {"start": lambda self: False})()
    app.state.orb_autopilot = pilot
    client = local_client(app, owner=False)
    page = client.get("/orb").text
    token = page.split('name="orb-owner" content="')[1].split('"')[0]
    assert len(token) > 20 and "__ORB_OWNER__" not in page
    body = {"name": "Groq", "model": "groq/llama-3.3-70b-versatile"}
    assert (
        client.post("/orb/api/helpers", json=body).status_code == 403
    )  # JARVIS has no token
    assert (
        client.post(
            "/orb/api/helpers", json=body, headers={"x-orb-owner": "wrong"}
        ).status_code
        == 403
    )
    ok = client.post("/orb/api/helpers", json=body, headers={"x-orb-owner": token})
    assert ok.status_code == 200 and ok.json()["helpers"][0]["name"] == "Groq"
    asked = client.post(
        "/orb/api/apis/call", json={"api": "news", "params": {"q": "batteries"}}
    ).json()
    assert asked["needs_ok"]
    decide = {"id": asked["needs_ok"], "decision": "always"}
    assert (
        client.post("/orb/api/apis/decide", json=decide).status_code == 403
    )  # JARVIS cannot approve itself
    assert (
        client.post(
            "/orb/api/apis/decide", json=decide, headers={"x-orb-owner": token}
        ).json()["status"]
        == "approved"
    )
    assert client.get("/orb/api/apis").json()["pending"] == []
    bad = client.post(
        "/orb/api/apis/configure", json={"api": "nope"}, headers={"x-orb-owner": token}
    )
    assert bad.status_code == 400


def test_jarvis_cannot_change_local_only_advisor_or_autopilot_settings(
    tmp_path, monkeypatch
):
    from free_claude_code.application.orb.autopilot import Autopilot

    app, _ = app_with_fake_brain()
    pilot = Autopilot(app.state.orb_studio, tmp_path / "ap", idle_seconds=lambda: None)
    monkeypatch.setattr(pilot, "start", lambda: False)
    app.state.orb_autopilot = pilot
    jarvis = local_client(app, owner=False)
    for path, body in [
        ("/orb/api/privacy", {"local_only": False}),
        ("/orb/api/advisor", {"model": "x"}),
        ("/orb/api/autopilot", {"study": False}),
        ("/orb/api/autopilot/pause", {"paused": True}),
    ]:
        assert jarvis.post(path, json=body).status_code == 403, path
    assert (
        jarvis.post("/orb/api/autopilot/kick").status_code == 200
    )  # JARVIS may wake it
    assert (
        local_client(app)
        .post("/orb/api/autopilot/pause", json={"paused": True})
        .status_code
        == 200
    )


def test_orb_history_shows_the_chat_after_a_reload():
    app, brain = app_with_fake_brain()
    client = local_client(app)
    assert client.get("/orb/api/history").json() == {"log": [], "model": None}
    client.post("/orb/api/chat", json={"text": "hi"})
    brain.log = [{"who": "you", "text": "hi"}, {"who": "jarvis", "text": "Hello"}]
    shown = client.get("/orb/api/history").json()
    assert [m["text"] for m in shown["log"]] == ["hi", "Hello"]
    remote = TestClient(app, base_url="http://127.0.0.1", client=("10.0.0.9", 5000))
    assert remote.get("/orb/api/history").status_code == 403


def test_orb_chat_can_carry_a_screenshot_from_the_desktop_orb():
    app, brain = app_with_fake_brain()
    client = local_client(app)
    shot = "data:image/jpeg;base64,QUJD"
    assert (
        client.post(
            "/orb/api/chat", json={"text": "what do you think", "image": shot}
        ).status_code
        == 200
    )
    assert brain.images == [shot]
    bad = client.post(
        "/orb/api/chat", json={"text": "x", "image": "javascript:alert(1)"}
    )
    assert bad.status_code == 422


def test_stop_button_and_live_progress():
    app, brain = app_with_fake_brain()
    client = local_client(app)
    assert client.post("/orb/api/stop").json() == {
        "stopping": False
    }  # nothing running yet
    client.post("/orb/api/chat", json={"text": "hi"})
    brain.progress = {"step": 2, "last_tool": "browser_search", "searches": 1}
    assert (
        client.get("/orb/api/status").json()["progress"]["last_tool"]
        == "browser_search"
    )
    assert client.post("/orb/api/stop").json() == {"stopping": True}
    assert brain._stop.is_set()
    remote = TestClient(app, base_url="http://127.0.0.1", client=("10.0.0.9", 5000))
    assert remote.post("/orb/api/stop").status_code == 403


def test_add_from_link_checks_freely_but_only_the_owner_installs():
    from types import SimpleNamespace

    app, _brain = app_with_fake_brain()
    studio = app.state.orb_studio
    done = []
    studio._addons = SimpleNamespace(
        check=lambda url: {"plan_id": "p1", "kind": "mcp", "title": url},
        install=lambda plan_id: done.append(plan_id) or {"installed": "x"},
        installed=lambda: [],
        installing={},
        remove=lambda name: {"removed": name},
    )
    studio.addon_results = {}
    jarvis = local_client(
        app, owner=False
    )  # JARVIS talking to FCC: may check, never install
    assert (
        jarvis.post(
            "/orb/api/addons/check", json={"url": "https://github.com/a/b"}
        ).json()["plan_id"]
        == "p1"
    )
    assert (
        jarvis.post("/orb/api/addons/install", json={"plan_id": "p1"}).status_code
        == 403
    )
    assert jarvis.post("/orb/api/addons/remove", json={"name": "x"}).status_code == 403
    owner = local_client(app)
    assert owner.post("/orb/api/addons/install", json={"plan_id": "p1"}).json() == {
        "started": "p1"
    }
    import time

    for _ in range(50):
        if studio.addon_results.get("p1", {}).get("status") == "done":
            break
        time.sleep(0.02)
    assert (
        done == ["p1"]
        and owner.get("/orb/api/addons").json()["results"]["p1"]["status"] == "done"
    )
    assert (
        jarvis.post(
            "/orb/api/addons/install_many", json={"plan_ids": ["p1"]}
        ).status_code
        == 403
    )
    assert jarvis.post("/orb/api/addons/update_all").status_code == 403


def test_research_settings_are_read_freely_but_only_the_owner_changes_them():
    import json as _json

    app, brain = app_with_fake_brain()
    saved = {"normal_questions": 15, "normal_tests": 15, "pass_mark": 75}

    class Box(NoTools):
        def has(self, suffix):
            return "research_settings" if suffix == "research_settings" else None

        def call(self, name, arguments):
            saved.update(arguments)
            return _json.dumps({"ok": True, "result": dict(saved)})

    brain.toolbox = Box()
    jarvis = local_client(app, owner=False)
    assert jarvis.get("/orb/api/research_settings").json()["normal_questions"] == 15
    assert (
        jarvis.post(
            "/orb/api/research_settings", json={"normal_questions": 20}
        ).status_code
        == 403
    )
    owner = local_client(app)
    out = owner.post(
        "/orb/api/research_settings", json={"normal_questions": 20, "pass_mark": 80}
    ).json()
    assert out["normal_questions"] == 20 and out["pass_mark"] == 80
    assert (
        owner.post("/orb/api/research_settings", json={"pass_mark": 0}).status_code
        == 422
    )


def test_the_library_button_asks_jarvis_to_open_his_library():
    import json as _json

    app, brain = app_with_fake_brain()
    calls = []

    class Box(NoTools):
        def has(self, suffix):
            return "library_open" if suffix == "library_open" else None

        def call(self, name, arguments):
            calls.append(name)
            return _json.dumps(
                {
                    "ok": True,
                    "result": {
                        "opened": "the JARVIS Library",
                        "address": "http://127.0.0.1:8790/#key=k",
                    },
                }
            )

    brain.toolbox = Box()
    assert (
        local_client(app, owner=False).post("/orb/api/library/open").status_code == 403
    )
    out = local_client(app).post("/orb/api/library/open").json()
    assert out["opened"] == "the JARVIS Library" and calls == ["library_open"]
    brain.toolbox = NoTools()
    assert local_client(app).post("/orb/api/library/open").status_code == 503


# ---------------------------------------------------------------- web switches (6.14)


def test_web_switches_route_reads_and_changes_them():
    app, brain = app_with_fake_brain()
    owner = local_client(app)
    assert owner.get("/orb/api/web").json() == {
        "live_view": True,
        "owner_browser": True,
        "web_sites": [],
    }  # the owner: "Turn everything on by default"
    changed = owner.post(
        "/orb/api/web", json={"live_view": False, "owner_browser": False}
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "live_view": False,
        "owner_browser": False,
        "web_sites": [],
    }
    assert brain.live_view is False and brain.owner_browser is False
    status = owner.get("/orb/api/status").json()
    assert status["live_view"] is False and status["owner_browser"] is False
    again = owner.post("/orb/api/web", json={"owner_browser": True}).json()
    assert again == {
        "live_view": False,
        "owner_browser": True,
        "web_sites": [],
    }  # one at a time


def test_the_websites_he_may_always_use():
    """The owner (2026-12-22): "on webpages he can only read unless I tell him he can use the website"."""
    app, brain = app_with_fake_brain()
    owner = local_client(app)
    typed = ["https://www.ikea.com/gb/en/", "amazon", "not a website"]
    out = owner.post("/orb/api/web", json={"web_sites": typed})
    assert out.status_code == 200
    assert out.json()["web_sites"] == ["ikea.com", "amazon"]
    assert owner.get("/orb/api/web").json()["web_sites"] == ["ikea.com", "amazon"]
    assert brain.web_sites == ["ikea.com", "amazon"]
    for bad in ("ikea.com", [7], ["x" * 301], ["a.com"] * 201):
        sent = owner.post("/orb/api/web", json={"web_sites": bad})
        assert sent.status_code == 422, bad
    assert owner.post("/orb/api/web", json={"web_sites": []}).json()["web_sites"] == []


def test_the_orb_page_tells_the_website_rule():
    static = Path(__file__).resolve().parents[2] / "src/free_claude_code/api/orb_static"
    page = " ".join((static / "orb.html").read_text(encoding="utf-8").split())
    assert "Websites he may always use" in page and 'id="webSites"' in page
    for words in ("Reddit", "Instagram", "Facebook", "only reads"):
        assert words in page, words
    assert "you can use this website" in page


def test_recall_route_needs_the_owner_to_change():
    app, brain = app_with_fake_brain()
    jarvis = local_client(app, owner=False)
    assert jarvis.get("/orb/api/recall").json() == {
        "auto_recall": True
    }  # on by default
    assert (
        jarvis.post("/orb/api/recall", json={"auto_recall": False}).status_code == 403
    )
    owner = local_client(app)
    changed = owner.post("/orb/api/recall", json={"auto_recall": False})
    assert changed.status_code == 200 and changed.json() == {"auto_recall": False}
    assert brain.auto_recall is False
    assert owner.post("/orb/api/recall", json={"auto": True}).status_code == 422


class FakePilot:
    """The Orb's study helper as the set-aside routes see it."""

    def __init__(self):
        self.asked: list[tuple[str, str]] = []

    def _answer(self, what: str, run_id: str) -> dict[str, object]:
        self.asked.append((what, run_id))
        if run_id == "run-done":
            return {"error": '"Plan things" is finished, so that cannot be done.'}
        return {what: "Plan things", "run_id": run_id}

    def set_aside(self, run_id):
        return self._answer("set_aside", run_id)

    def carry_on(self, run_id):
        return self._answer("carrying_on", run_id)

    def delete(self, run_id):
        return self._answer("deleted", run_id)


def test_set_aside_routes_need_the_owner():
    app, _brain = app_with_fake_brain()
    pilot = FakePilot()
    app.state.orb_autopilot = pilot
    owner, jarvis = local_client(app), local_client(app, owner=False)
    for route, key in (
        ("set_aside", "set_aside"),
        ("carry_on", "carrying_on"),
        ("delete", "deleted"),
    ):
        url = f"/orb/api/autopilot/{route}"
        assert jarvis.post(url, json={"run_id": "run-0001"}).status_code == 403
        assert owner.post(url, json={"run": "run-0001"}).status_code == 422
        assert owner.post(url, json={"run_id": "../../x"}).status_code == 422
        done = owner.post(url, json={"run_id": "run-done"})
        assert done.status_code == 400 and "finished" in done.json()["detail"]
        answer = owner.post(url, json={"run_id": "run-0001"})
        assert answer.status_code == 200 and answer.json()[key] == "Plan things"
    assert [w for w, r in pilot.asked if r == "run-0001"] == [
        "set_aside",
        "carrying_on",
        "deleted",
    ]


def test_web_switches_need_the_owner_token():
    app, brain = app_with_fake_brain()
    jarvis = local_client(app, owner=False)
    assert jarvis.get("/orb/api/web").status_code == 200  # reading is fine
    for body in (
        {"owner_browser": True},
        {"owner_browser": False},
        {"live_view": False},
        {"web_sites": ["ikea.com"]},
    ):
        assert jarvis.post("/orb/api/web", json=body).status_code == 403
    wrong = jarvis.post(
        "/orb/api/web", json={"owner_browser": True}, headers={"x-orb-owner": "guess"}
    )
    assert wrong.status_code == 403
    page = local_client(app, origin="https://evil.example")
    assert page.post("/orb/api/web", json={"owner_browser": True}).status_code == 403
    assert brain.live_view is True and brain.owner_browser is True


def test_the_gold_orb_can_switch_live_view_without_the_token():
    app, brain = app_with_fake_brain()
    gold = local_client(app, owner=False)  # the gold orb has no owner token
    off = gold.post("/orb/api/live_view", json={"live_view": False})
    assert off.status_code == 200
    assert off.json() == {
        "live_view": False,
        "owner_browser": True,
        "web_sites": [],
    }
    assert brain.live_view is False
    # ...but never the owner's browser, through this door or with a made-up field
    assert (
        gold.post(
            "/orb/api/live_view", json={"live_view": True, "owner_browser": False}
        ).status_code
        == 422
    )
    sites = {"live_view": True, "web_sites": ["ikea.com"]}
    assert gold.post("/orb/api/live_view", json=sites).status_code == 422
    assert gold.post("/orb/api/live_view", json={}).status_code == 422
    assert brain.owner_browser is True and brain.live_view is False
    page = local_client(app, origin="https://evil.example", owner=False)
    assert page.post("/orb/api/live_view", json={"live_view": True}).status_code == 403
    assert brain.live_view is False


def test_web_switches_are_kept_for_the_next_start():
    from free_claude_code.application.orb.servers import load_choice

    app, _brain = app_with_fake_brain()
    local_client(app).post("/orb/api/web", json={"owner_browser": False})
    local_client(app, owner=False).post("/orb/api/live_view", json={"live_view": False})
    saved = load_choice()
    assert saved is not None
    assert saved.live_view is False and saved.owner_browser is False


def test_the_orb_page_says_jarvis_studies_on_his_own():
    """The owner: "rename it to jarvis studies on his own" (it was "Autopilot", which he took for
    the video transcribing)."""
    static = Path(__file__).resolve().parents[2] / "src/free_claude_code/api/orb_static"
    page = (static / "orb.html").read_text(encoding="utf-8")
    script = (static / "orb.js").read_text(encoding="utf-8")
    assert "Autopilot" not in page and "Autopilot" not in script
    assert '<b id="pilotState">JARVIS studies on his own</b>' in page
    assert "<legend>JARVIS studies on his own</legend>" in page
    assert "JARVIS studies on his own: " in script
    assert "It goes to the Recycle Bin." in script  # Delete asks first


def test_every_element_the_orb_script_uses_is_on_the_page():
    import re

    static = Path(__file__).resolve().parents[2] / "src/free_claude_code/api/orb_static"
    script = (static / "orb.js").read_text(encoding="utf-8")
    page = (static / "orb.html").read_text(encoding="utf-8")
    used = set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', script))
    made = set(re.findall(r'id="([A-Za-z0-9_-]+)"', page)) | set(
        re.findall(r'\.id = "([A-Za-z0-9_-]+)"', script)
    )
    assert {
        "liveView",
        "ownerBrowser",
        "webSites",
        "liveDot",
        "autoRecall",
        "pilotCancel",
        "asideList",
    } <= used
    assert used <= made, sorted(used - made)


def test_model_route_reads_and_sets_free_other():
    app, brain = app_with_fake_brain()
    owner = local_client(app)
    assert owner.get("/orb/api/models").json()["free_other"] is True
    changed = owner.post("/orb/api/model", json={"free_other": False})
    assert changed.status_code == 200
    assert changed.json()["free_other"] is False
    assert brain.free_other is False
    assert owner.get("/orb/api/models").json()["free_other"] is False


def test_the_study_helper_hears_what_the_chat_used():
    # The chat's set aside/carry on/delete update the Orb's set-aside list at once.
    from starlette.requests import Request

    from free_claude_code.api.orb_routes import orb_autopilot

    app, _brain = app_with_fake_brain()
    pilot = orb_autopilot(Request({"type": "http", "app": app}))
    assert app.state.orb_studio.after_tool == pilot.chat_used


def test_jarvis_can_say_a_study_is_gone():
    # JARVIS 3.12.3 says so when a study is deleted; its card goes at once, and a late report can't start a new one.
    app, _brain = app_with_fake_brain()
    client = local_client(app)
    card = {"id": "wf-run-0001", "title": "Research: Cafe website colours"}
    client.post("/orb/api/activity", json={**card, "status": "stale"})
    gone = {**card, "status": "cancelled", "detail": "Deleted.", "gone": True}
    for _ in range(2):
        assert client.post("/orb/api/activity", json=gone).status_code == 200
        assert client.get("/orb/api/activity").json()["tasks"] == []
