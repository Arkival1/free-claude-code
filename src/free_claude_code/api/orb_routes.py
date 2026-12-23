"""JARVIS Orb: a local-only voice page backed by LM Studio and its MCP tools."""

import asyncio
import hmac
import secrets
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from free_claude_code.application.orb import OrbStudio
from free_claude_code.application.orb.advisor import fcc_messages_sender
from free_claude_code.application.orb.apis import ApiError, ApiLibrary
from free_claude_code.application.orb.autopilot import Autopilot
from free_claude_code.application.orb.ears import (
    MAX_AUDIO_BYTES,
    MAX_FILE_BYTES,
    EarsError,
    LocalEars,
)
from free_claude_code.application.orb.helpers import AiHelpers, HelperError
from free_claude_code.application.orb.speakers import SpeakerSplitter
from free_claude_code.application.orb.voice import JarvisVoice, VoiceError
from free_claude_code.application.orb.youtube import YouTubeAudio, YouTubeError
from free_claude_code.config.paths import config_dir_path
from free_claude_code.config.server_urls import local_proxy_root_url
from free_claude_code.core.version import package_version

from .admin_security import require_loopback_admin
from .dependencies import get_services

router = APIRouter()

ORB_STATIC_DIR = Path(__file__).resolve().parent / "orb_static"
APP_ICON = Path(__file__).resolve().parent.parent / "assets" / "app-icon.svg"
_VERSION_PLACEHOLDER = "__FCC_VERSION__"
_OWNER_PLACEHOLDER = "__ORB_OWNER__"


def owner_token(request: Request) -> str:
    """A secret only the orb page knows (it is written into the page). Settings and
    API approvals need it, so JARVIS, which talks to FCC directly, cannot approve itself."""
    token = getattr(request.app.state, "orb_owner_token", None)
    if token is None:
        token = secrets.token_urlsafe(24)
        request.app.state.orb_owner_token = token
    return token


def require_owner(request: Request) -> None:
    require_loopback_admin(request)
    sent = request.headers.get("x-orb-owner", "")
    if not sent or not hmac.compare_digest(sent, owner_token(request)):
        raise HTTPException(
            status_code=403, detail="Only the owner can do this, from the orb window."
        )


_ORB_ASSETS = frozenset(
    {
        "chat.css",
        "chat.js",
        "core-orb.js",
        "orb.css",
        "orb.js",
        "side.css",
        "side.js",
        "sites.css",
        "sites.js",
    }
)


class OrbChatPayload(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    # A screenshot sent with the message (the desktop orb's "What do you think?" and Rec).
    image: str | None = Field(
        default=None,
        max_length=8_000_000,
        pattern=r"^data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$",
    )


class OrbSayPayload(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    source: str = Field(default="jarvis", max_length=40)


class OrbModelPayload(BaseModel):
    model: str | None = Field(default=None, max_length=300)
    # "LM Studio" or "Magnitude" (None: the server in use)
    server: Literal["LM Studio", "Magnitude"] | None = None
    # How much JARVIS thinks (Magnitude's models): auto, off or on (None: unchanged)
    think: Literal["auto", "off", "on"] | None = None
    # Switching Magnitude/LM Studio frees the other app's memory (None: unchanged)
    free_other: bool | None = None


class OrbAdvisorPayload(BaseModel):
    model: str | None = Field(default=None, max_length=300)


class OrbAdvisePayload(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    helper: str = Field(default="", max_length=40)
    compare: bool = False


class OrbHelperPayload(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    model: str = Field(default="", max_length=200)
    base_url: str = Field(default="", max_length=300)
    key: str = Field(default="", max_length=400)


class OrbApiCallPayload(BaseModel):
    api: str = Field(min_length=1, max_length=40)
    params: dict[str, str] = Field(default_factory=dict)
    approval_id: str = Field(default="", max_length=40)


class OrbApiDecidePayload(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    decision: str = Field(pattern="^(once|always|no)$")


class OrbApiConfigPayload(BaseModel):
    api: str = Field(min_length=1, max_length=40)
    enabled: bool | None = None
    always: bool | None = None
    key: str | None = Field(default=None, max_length=300)
    cx: str | None = Field(default=None, max_length=200)


class OrbApiCustomPayload(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    url: str = Field(min_length=12, max_length=400)
    about: str = Field(default="", max_length=200)
    key: str = Field(default="", max_length=300)
    key_param: str = Field(default="", max_length=40)


class OrbVoicePayload(BaseModel):
    voice: str | None = Field(default=None, max_length=40)
    speed: float | None = Field(default=None, ge=0.6, le=1.5)
    effect: bool | None = None


class OrbYouTubePayload(BaseModel):
    url: str = Field(min_length=10, max_length=400)
    speakers: int | None = Field(default=None, ge=1, le=12)
    label_speakers: bool = True


def _speaker_options(request: Request) -> tuple[int | None, bool]:
    """?speakers=3 (how many people talk) and ?label_speakers=0 (plain lines)."""
    raw = request.query_params.get("speakers", "")
    count = int(raw) if raw.isdigit() and 1 <= int(raw) <= 12 else None
    plain = request.query_params.get("label_speakers", "1").lower() in {
        "0",
        "false",
        "no",
    }
    return count, not plain


class OrbActivityPayload(BaseModel):
    id: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, max_length=200)
    source: str | None = Field(default=None, max_length=20)
    status: str | None = Field(default=None, max_length=20)
    step: int | None = Field(default=None, ge=0, le=50)
    steps: int | None = Field(default=None, ge=1, le=50)
    step_name: str | None = Field(default=None, max_length=200)
    detail: str | None = Field(default=None, max_length=400)
    percent: float | None = Field(default=None, ge=0, le=100)
    reset_percent: bool = False
    log: list[str] | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=300)
    gone: bool = False  # JARVIS 3.12.3: the owner deleted this study or project


class OrbPrivacyPayload(BaseModel):
    local_only: bool


class OrbWebPayload(BaseModel):
    live_view: bool | None = None
    owner_browser: bool | None = None
    # The websites JARVIS may always use; on others he only reads.
    web_sites: list[Annotated[str, Field(max_length=300)]] | None = Field(
        default=None, max_length=200
    )


class OrbLiveViewPayload(BaseModel):
    """The gold orb's Live view switch: only that one (never the owner's browser)."""

    model_config = ConfigDict(extra="forbid")
    live_view: bool


class OrbRunPayload(BaseModel):
    """One study or project JARVIS works on by himself (a JARVIS workflow run id)."""

    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(pattern=r"^[\w-]{6,80}$")


class OrbRecallPayload(BaseModel):
    """Use my notes automatically (auto-recall)."""

    model_config = ConfigDict(extra="forbid")
    auto_recall: bool


class OrbSpeakPayload(BaseModel):
    text: str = Field(min_length=1, max_length=1500)


class OrbAutopilotPayload(BaseModel):
    enabled: bool | None = None
    study: bool | None = None
    idle_minutes: int | None = Field(default=None, ge=1, le=240)
    study_hours: str | None = Field(default=None, max_length=20)
    keep_going_while_used: bool | None = None
    plugged_in_only: bool | None = None
    use_apps: bool | None = None


class OrbPausePayload(BaseModel):
    paused: bool


class OrbResumePayload(BaseModel):
    topic: str = Field(default="", max_length=500)


def orb_studio(request: Request) -> OrbStudio:
    """The app's single orb, created the first time it is needed."""
    studio = getattr(request.app.state, "orb_studio", None)
    if studio is None:
        services = get_services(request)

        def base_url() -> str:
            return services.requests.current_settings().lm_studio_base_url

        def advisor_sender():
            settings = services.requests.current_settings()
            return fcc_messages_sender(
                local_proxy_root_url(settings), settings.proxy_auth_token
            )

        studio = OrbStudio(
            base_url,
            advisor_sender=advisor_sender,
            helpers=AiHelpers(config_dir_path(), advisor_sender),
            voice=JarvisVoice(config_dir_path() / "orb_voice"),
            ears=LocalEars(
                config_dir_path() / "orb_ears",
                speakers=SpeakerSplitter(config_dir_path() / "orb_speakers"),
            ),
        )
        request.app.state.orb_studio = studio
    return studio


@router.get("/orb", include_in_schema=False)
def orb_page(request: Request) -> HTMLResponse:
    require_loopback_admin(request)
    orb_autopilot(request).start()  # JARVIS works and studies by itself from now on
    page = (ORB_STATIC_DIR / "orb.html").read_text(encoding="utf-8")
    page = page.replace(_OWNER_PLACEHOLDER, owner_token(request))
    return HTMLResponse(page.replace(_VERSION_PLACEHOLDER, package_version()))


@router.get("/orb/assets/{version}/{filename}", include_in_schema=False)
def orb_asset(version: str, filename: str, request: Request) -> FileResponse:
    require_loopback_admin(request)
    if version != package_version():
        raise HTTPException(status_code=404, detail="Orb asset not found")
    if filename == "app-icon.svg":
        return FileResponse(APP_ICON)
    if filename not in _ORB_ASSETS:
        raise HTTPException(status_code=404, detail="Orb asset not found")
    return FileResponse(ORB_STATIC_DIR / filename)


@router.get("/orb/api/status")
def orb_status(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    return {"version": package_version(), **orb_studio(request).status()}


@router.get("/orb/api/models")
async def orb_models(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    studio = orb_studio(request)
    try:
        models = await asyncio.to_thread(lambda: studio.brain().all_models())
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"{studio.brain().server} is not reachable: {exc}",
        ) from exc
    brain = studio.brain()
    return {
        "models": models,
        "current": brain.model,
        "server": brain.server,
        "think": brain.think,
        "free_other": brain.free_other,
    }


@router.post("/orb/api/model")
async def orb_set_model(
    payload: OrbModelPayload, request: Request
) -> dict[str, object]:
    require_loopback_admin(request)
    studio = orb_studio(request)
    await asyncio.to_thread(
        studio.set_model,
        payload.model,
        payload.server,
        payload.think,
        payload.free_other,
    )
    brain = studio.brain()
    return {
        "model": brain.model,
        "server": brain.server,
        "think": brain.think,
        "free_other": brain.free_other,
    }


@router.post("/orb/api/chat")
async def orb_chat(payload: OrbChatPayload, request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    studio = orb_studio(request)
    try:
        reply = await asyncio.to_thread(
            studio.ask, payload.text.strip(), [payload.image] if payload.image else []
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "reply": reply.text,
        "tools_used": reply.used,
        "compacted": reply.compacted,
        "model": reply.model,
        "thinking": reply.thinking[-4000:],
        "pictures": [p for p in reply.pictures if p.startswith("data:image/")][:4],
    }


@router.get("/orb/api/history")
def orb_history(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    return orb_studio(request).chat_log()


class OrbAddonCheckPayload(BaseModel):
    url: str = Field(min_length=8, max_length=500)


class OrbAddonPayload(BaseModel):
    plan_id: str = Field(default="", max_length=40)
    name: str = Field(default="", max_length=60)


@router.post("/orb/api/addons/check")
async def orb_addon_check(
    payload: OrbAddonCheckPayload, request: Request
) -> dict[str, object]:
    """Look at a GitHub / Hugging Face / npm / PyPI link: what it is and what installing would do.
    Read-only: nothing is installed (JARVIS may call this too)."""
    require_loopback_admin(request)
    studio = orb_studio(request)
    try:
        return await asyncio.to_thread(studio.addons.check, payload.url.strip())
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)[:400]) from exc


@router.post("/orb/api/addons/install")
def orb_addon_install(payload: OrbAddonPayload, request: Request) -> dict[str, object]:
    """Install what a check described. Only the owner's orb window can do this."""
    require_loopback_admin(request)
    require_owner(request)
    if not payload.plan_id:
        raise HTTPException(status_code=422, detail="plan_id is required")
    return orb_studio(request).install_addon(payload.plan_id)


class OrbAddonManyPayload(BaseModel):
    plan_ids: list[str] = Field(min_length=1, max_length=30)


@router.post("/orb/api/addons/install_many")
def orb_addon_install_many(
    payload: OrbAddonManyPayload, request: Request
) -> dict[str, object]:
    """Install all: several checked links, one after another. Owner only."""
    require_owner(request)
    return orb_studio(request).install_addons([p[:40] for p in payload.plan_ids])


@router.post("/orb/api/addons/update_all")
def orb_addon_update_all(request: Request) -> dict[str, object]:
    """Update all: fetch every added link again. Owner only."""
    require_owner(request)
    return orb_studio(request).update_addons()


@router.get("/orb/api/addons")
def orb_addons(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    return orb_studio(request).addon_status()


@router.post("/orb/api/addons/remove")
def orb_addon_remove(payload: OrbAddonPayload, request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    require_owner(request)
    try:
        return orb_studio(request).addons.remove(payload.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class OrbResearchSettingsPayload(BaseModel):
    light_questions: int | None = Field(default=None, ge=0, le=30)
    light_tests: int | None = Field(default=None, ge=0, le=30)
    normal_questions: int | None = Field(default=None, ge=0, le=100)
    normal_tests: int | None = Field(default=None, ge=0, le=100)
    deep_questions: int | None = Field(default=None, ge=0, le=300)
    deep_tests: int | None = Field(default=None, ge=0, le=300)
    pass_mark: int | None = Field(default=None, ge=1, le=100)
    light_level: str | None = Field(default=None, pattern="^(low|medium|high)$")
    local_first: bool | None = None


@router.post("/orb/api/library/open")
async def orb_open_library(request: Request) -> dict[str, object]:
    """Open the JARVIS Library (his own browser shows it; the address is returned as well)."""
    require_owner(request)
    try:
        return await asyncio.to_thread(orb_studio(request).open_library)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)[:300]) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)[:300]) from exc


@router.get("/orb/api/research_settings")
async def orb_research_settings(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    try:
        return await asyncio.to_thread(orb_studio(request).research_settings)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)[:300]) from exc


@router.post("/orb/api/research_settings")
async def orb_set_research_settings(
    payload: OrbResearchSettingsPayload, request: Request
) -> dict[str, object]:
    """Questions and tests per kind of research, pass mark... Only the owner's orb window changes them."""
    require_owner(request)
    values = payload.model_dump(exclude_none=True)
    try:
        return await asyncio.to_thread(orb_studio(request).research_settings, values)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)[:300]) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)[:300]) from exc


@router.post("/orb/api/stop")
def orb_stop(request: Request) -> dict[str, object]:
    """Stop button: JARVIS finishes the step he is on and answers with what he has."""
    require_loopback_admin(request)
    brain = orb_studio(request)._brain
    if brain is not None:
        brain.stop()
    return {"stopping": brain is not None}


@router.post("/orb/api/new")
async def orb_new(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    saved = await asyncio.to_thread(orb_studio(request).brain().new_conversation)
    return {"saved": saved}


@router.post("/orb/api/resume")
async def orb_resume(payload: OrbResumePayload, request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    brain = orb_studio(request).brain()
    memory = await asyncio.to_thread(brain.resume, payload.topic)
    return {"memory": memory, "loaded": bool(brain.memory_note)}


@router.post("/orb/api/tools/reload")
async def orb_reload_tools(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    studio = orb_studio(request)
    await asyncio.to_thread(studio.reload_tools)
    return studio.status()


@router.post("/orb/api/say")
def orb_say(payload: OrbSayPayload, request: Request) -> dict[str, object]:
    """Let JARVIS (running in LM Studio) speak through the orb."""
    require_loopback_admin(request)
    return {"id": orb_studio(request).inbox.say(payload.text, payload.source)}


@router.get("/orb/api/inbox")
def orb_inbox(request: Request, after: int = 0) -> dict[str, object]:
    require_loopback_admin(request)
    studio = orb_studio(request)
    return {"items": studio.inbox.after(after), "state": studio.state}


@router.post("/orb/api/advisor")
def orb_set_advisor(payload: OrbAdvisorPayload, request: Request) -> dict[str, object]:
    """Turn the read-only API advisor on (model name) or off (null)."""
    require_owner(request)
    studio = orb_studio(request)
    try:
        studio.set_advisor(payload.model)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"advisor_model": studio.advisor_model}


@router.post("/orb/api/advise")
async def orb_advise(payload: OrbAdvisePayload, request: Request) -> dict[str, object]:
    """JARVIS (in LM Studio) asks the advisor; it can only read the tool list."""
    require_loopback_admin(request)
    studio = orb_studio(request)
    try:
        advice = await asyncio.to_thread(
            studio.advise, payload.question, payload.helper, payload.compare
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"advice": advice, "advisor_model": studio.advisor_model}


def _voice(request: Request) -> JarvisVoice:
    voice = orb_studio(request).voice
    if voice is None:
        raise HTTPException(status_code=404, detail="This orb has no offline voice.")
    return voice


@router.get("/orb/api/voice")
def orb_voice_status(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    return _voice(request).status()


@router.post("/orb/api/voice/setup")
def orb_voice_setup(request: Request) -> dict[str, object]:
    """Download Jarvis's voice once (about 120 MB); it then works offline."""
    require_loopback_admin(request)
    voice = _voice(request)
    voice.start_download()
    return voice.status()


@router.post("/orb/api/voice/settings")
def orb_voice_settings(payload: OrbVoicePayload, request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    voice = _voice(request)
    try:
        voice.configure(voice=payload.voice, speed=payload.speed, effect=payload.effect)
    except VoiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return voice.status()


@router.post("/orb/api/speak")
async def orb_speak(payload: OrbSpeakPayload, request: Request) -> Response:
    """Speak one sentence with Jarvis's offline voice; returns WAV audio."""
    require_loopback_admin(request)
    voice = _voice(request)
    try:
        audio = await asyncio.to_thread(voice.synthesize, payload.text)
    except VoiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(content=audio, media_type="audio/wav")


@router.post("/orb/api/privacy")
def orb_privacy(payload: OrbPrivacyPayload, request: Request) -> dict[str, object]:
    """Local only (default on): the advisor may only use a model on this PC."""
    require_owner(request)
    studio = orb_studio(request)
    studio.set_local_only(payload.local_only)
    return {"local_only": studio.local_only, "advisor_model": studio.advisor_model}


@router.get("/orb/api/web")
def orb_web(request: Request) -> dict[str, object]:
    """Live view, "JARVIS may use my browser" (both on unless the owner turns them off) and the
    websites he may always use."""
    require_loopback_admin(request)
    return dict(orb_studio(request).web_settings())


@router.post("/orb/api/web")
def orb_set_web(payload: OrbWebPayload, request: Request) -> dict[str, object]:
    """The Orb's settings panel: only the owner's orb window changes his browser switch and his
    list of websites."""
    require_owner(request)
    return dict(
        orb_studio(request).set_web(
            live_view=payload.live_view,
            owner_browser=payload.owner_browser,
            web_sites=payload.web_sites,
        )
    )


@router.post("/orb/api/live_view")
def orb_set_live_view(
    payload: OrbLiveViewPayload, request: Request
) -> dict[str, object]:
    """The gold orb's menu switch (it has no owner token). Live view pictures stay on this
    PC and only go to the local model; web pages on other sites still cannot reach this."""
    require_loopback_admin(request)
    return dict(orb_studio(request).set_web(live_view=payload.live_view))


@router.get("/orb/api/recall")
def orb_recall(request: Request) -> dict[str, object]:
    """Whether JARVIS gets matching notes with each message (on unless the owner turns it off)."""
    require_loopback_admin(request)
    return dict(orb_studio(request).recall_settings())


@router.post("/orb/api/recall")
def orb_set_recall(payload: OrbRecallPayload, request: Request) -> dict[str, object]:
    """The Orb's settings panel: only the owner's orb window changes it."""
    require_owner(request)
    return dict(orb_studio(request).set_recall(payload.auto_recall))


def _ears(request: Request) -> LocalEars:
    ears = orb_studio(request).ears
    if ears is None:
        raise HTTPException(status_code=404, detail="This orb has no offline ears.")
    return ears


@router.get("/orb/api/ears")
def orb_ears_status(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    return _ears(request).status()


@router.post("/orb/api/ears/setup")
def orb_ears_setup(request: Request) -> dict[str, object]:
    """Download Whisper once (about 145 MB); it then works offline."""
    require_loopback_admin(request)
    ears = _ears(request)
    ears.start_download()
    return ears.status()


@router.post("/orb/api/listen")
async def orb_listen(request: Request) -> dict[str, object]:
    """Turn a recording from the orb's microphone into text, on this PC."""
    require_loopback_admin(request)
    ears = _ears(request)
    audio = await request.body()
    if len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="That recording is too long.")
    try:
        text = await asyncio.to_thread(ears.transcribe, audio)
    except EarsError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"text": text}


@router.post("/orb/api/transcribe")
async def orb_transcribe(request: Request) -> dict[str, object]:
    """Transcribe a whole audio file on this PC (used by JARVIS's video notes)."""
    require_loopback_admin(request)
    ears = _ears(request)
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="That audio file is too big.")
    audio = await request.body()
    task_id, report = _progress(
        request, "FCC Whisper transcribing", "Transcribing audio"
    )
    try:
        count, labels = _speaker_options(request)
        out = await asyncio.to_thread(
            lambda: ears.transcribe_file(
                audio, report, speakers=count, label_speakers=labels
            )
        )
    except EarsError as exc:
        orb_studio(request).activity.update(task_id, detail=str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    report(100.0)
    return out


def _youtube(request: Request) -> YouTubeAudio:
    youtube = getattr(request.app.state, "orb_youtube", None)
    if youtube is None:
        youtube = YouTubeAudio(config_dir_path() / "orb_downloads")
        request.app.state.orb_youtube = youtube
    return youtube


@router.post("/orb/api/youtube/audio")
async def orb_youtube_audio(
    payload: OrbYouTubePayload, request: Request
) -> FileResponse:
    """Download one YouTube video's audio (reused if already here) and return it."""
    require_loopback_admin(request)
    task_id, report = _progress(
        request, "FCC downloading the audio", "Downloading YouTube audio"
    )
    board = orb_studio(request).activity
    try:
        got = await asyncio.to_thread(_youtube(request).download, payload.url, report)
    except YouTubeError as exc:
        board.update(task_id, detail=str(exc))
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    report(100.0)
    return FileResponse(
        got["path"],
        media_type="application/octet-stream",
        filename=f"{got['video_id']}.{got['ext']}",
        headers={"X-Audio-Ext": got["ext"], "X-Video-Id": got["video_id"]},
    )


@router.post("/orb/api/youtube/transcript")
async def orb_youtube_transcript(
    payload: OrbYouTubePayload, request: Request
) -> dict[str, object]:
    """Download a YouTube video's audio and transcribe it, all on this PC."""
    require_loopback_admin(request)
    ears = _ears(request)
    _, fetched = _progress(request, "FCC downloading the audio", "YouTube transcript")
    try:
        got = await asyncio.to_thread(_youtube(request).download, payload.url, fetched)
        _, heard = _progress(request, "FCC Whisper transcribing", "YouTube transcript")
        out = await asyncio.to_thread(
            ears.transcribe_file,
            got["path"].read_bytes(),
            heard,
            speakers=payload.speakers,
            label_speakers=payload.label_speakers,
        )
    except YouTubeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except EarsError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "video_id": got["video_id"],
        "title": got["title"],
        "audio_file": str(got["path"]),
        **out,
    }


@router.get("/orb/api/activity")
def orb_activity(request: Request) -> dict[str, object]:
    """Progress bars, the live feed of what JARVIS is doing, and (live) his steps and thoughts."""
    require_loopback_admin(request)
    studio = orb_studio(request)
    return {**studio.activity.snapshot(), "live": studio.live()}


@router.post("/orb/api/activity")
def orb_report_activity(
    payload: OrbActivityPayload, request: Request
) -> dict[str, object]:
    """JARVIS reports a job step or a tool call (from LM Studio or the orb)."""
    require_loopback_admin(request)
    board = orb_studio(request).activity
    if payload.note:
        board.note(payload.note, payload.source or "jarvis")
    if payload.gone:
        board.remove(payload.id or "")
        return {"id": None}
    fields = payload.model_dump(
        exclude={"id", "note", "reset_percent", "gone"}, exclude_none=True
    )
    if payload.reset_percent:
        fields["percent"] = None
    task_id = None
    if payload.id or payload.title:
        task_id = board.update(payload.id, **fields)
    return {"id": task_id}


def _progress(request: Request, label: str, default_title: str):
    """Report FCC's own download/transcribe % on the JARVIS job that asked for it."""
    board = orb_studio(request).activity
    job = request.headers.get("x-jarvis-job") or None
    task_id = board.update(
        job,
        detail=label,
        percent=0.0,
        **({} if job else {"title": default_title, "source": "fcc"}),
    )

    def report(percent: float) -> None:
        board.update(task_id, percent=percent, detail=f"{label} {percent:.0f}%")

    return task_id, report


# ---------- autopilot: workflows and the Study Corner, by itself ----------
def orb_autopilot(request: Request) -> Autopilot:
    pilot = getattr(request.app.state, "orb_autopilot", None)
    if pilot is None:
        studio = orb_studio(request)
        pilot = Autopilot(
            studio,
            config_dir_path() / "orb_autopilot",
            live_frame=studio.live_frame,  # Live view after its desktop steps
        )
        studio.after_tool = (
            pilot.chat_used
        )  # the chat's set aside/carry on/delete show at once
        request.app.state.orb_autopilot = pilot
    return pilot


@router.get("/orb/api/autopilot")
def orb_autopilot_status(request: Request) -> dict[str, object]:
    """What the autopilot is doing, its settings, the journal tail and any study summary."""
    require_loopback_admin(request)
    pilot = orb_autopilot(request)
    pilot.start()
    return pilot.status()


@router.post("/orb/api/autopilot")
def orb_autopilot_settings(
    payload: OrbAutopilotPayload, request: Request
) -> dict[str, object]:
    require_owner(request)
    try:
        settings = orb_autopilot(request).update_settings(
            payload.model_dump(exclude_none=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"settings": settings}


@router.post("/orb/api/autopilot/pause")
def orb_autopilot_pause(
    payload: OrbPausePayload, request: Request
) -> dict[str, object]:
    require_owner(request)
    pilot = orb_autopilot(request)
    pilot.set_paused(payload.paused)
    return {"paused": pilot.paused}


def _set_aside_answer(answer: dict[str, object]) -> dict[str, object]:
    if "error" in answer:
        raise HTTPException(status_code=400, detail=str(answer["error"]))
    return answer


@router.post("/orb/api/autopilot/set_aside")
def orb_autopilot_set_aside(
    payload: OrbRunPayload, request: Request
) -> dict[str, object]:
    """Cancel next to Resume: what he was on is set aside (kept, never picked up by itself)."""
    require_owner(request)
    return _set_aside_answer(orb_autopilot(request).set_aside(payload.run_id))


@router.post("/orb/api/autopilot/carry_on")
def orb_autopilot_carry_on(
    payload: OrbRunPayload, request: Request
) -> dict[str, object]:
    """Carry on with a set-aside study or project from where it stopped."""
    require_owner(request)
    return _set_aside_answer(orb_autopilot(request).carry_on(payload.run_id))


@router.post("/orb/api/autopilot/delete")
def orb_autopilot_delete(payload: OrbRunPayload, request: Request) -> dict[str, object]:
    """Delete a set-aside item (its own notes folder to the Recycle Bin): the owner's button."""
    require_owner(request)
    return _set_aside_answer(orb_autopilot(request).delete(payload.run_id))


@router.post("/orb/api/autopilot/kick")
def orb_autopilot_kick(request: Request) -> dict[str, object]:
    """Look for work now (JARVIS calls this right after starting a workflow)."""
    require_loopback_admin(request)
    pilot = orb_autopilot(request)
    pilot.start()
    pilot.kick()
    return {"kicked": True}


@router.post("/orb/api/autopilot/summary/dismiss")
def orb_autopilot_dismiss(request: Request) -> dict[str, object]:
    require_owner(request)
    orb_autopilot(request).dismiss_summary()
    return {"dismissed": True}


# ---------- AI helpers (advice only) and the API library ----------
def _helpers(request: Request) -> AiHelpers:
    helpers = orb_studio(request).helpers
    if helpers is None:
        raise HTTPException(status_code=503, detail="AI helpers are not available.")
    return helpers


@router.get("/orb/api/helpers")
def orb_helpers(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    return {**_helpers(request).public(), "local_only": orb_studio(request).local_only}


@router.post("/orb/api/helpers")
def orb_helper_add(payload: OrbHelperPayload, request: Request) -> dict[str, object]:
    require_owner(request)
    try:
        out = _helpers(request).add(
            payload.name, payload.model, base_url=payload.base_url, key=payload.key
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    studio = orb_studio(request)
    with studio._lock:
        studio._wire_advisor()
    return out


@router.post("/orb/api/helpers/remove")
def orb_helper_remove(payload: OrbHelperPayload, request: Request) -> dict[str, object]:
    require_owner(request)
    return _helpers(request).remove(payload.name)


@router.post("/orb/api/helpers/test")
async def orb_helper_test(
    payload: OrbHelperPayload, request: Request
) -> dict[str, object]:
    require_owner(request)
    studio = orb_studio(request)
    try:
        answer = await asyncio.to_thread(
            studio.advise,
            "Which of my tools saves a note to long-term memory? One line.",
            payload.name,
        )
    except (HelperError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"ok": True, "answer": answer[:600]}


def _apis(request: Request) -> ApiLibrary:
    library = getattr(request.app.state, "orb_apis", None)
    if library is None:
        library = ApiLibrary(config_dir_path())
        request.app.state.orb_apis = library
    return library


@router.get("/orb/api/apis")
def orb_apis_list(request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    library = _apis(request)
    return {**library.listing(), "pending": library.pending_list()}


@router.post("/orb/api/apis/call")
async def orb_apis_call(
    payload: OrbApiCallPayload, request: Request
) -> dict[str, object]:
    """JARVIS calls an API. Without the owner's OK (or "always allowed") it gets a request id back."""
    require_loopback_admin(request)
    library = _apis(request)
    try:
        out = await asyncio.to_thread(
            library.call, payload.api, payload.params, payload.approval_id
        )
    except ApiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    board = orb_studio(request).activity
    if out.get("needs_ok"):
        board.note(f"JARVIS wants to use {out['api']}: {out['sends']}", "apis")
    else:
        board.note(f"Used {out.get('api')}", "apis")
    return out


@router.get("/orb/api/apis/find")
async def orb_apis_find(q: str, request: Request) -> dict[str, object]:
    require_loopback_admin(request)
    try:
        return await asyncio.to_thread(_apis(request).find, q[:120])
    except ApiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orb/api/apis/decide")
def orb_apis_decide(
    payload: OrbApiDecidePayload, request: Request
) -> dict[str, object]:
    require_owner(request)
    try:
        return _apis(request).decide(payload.id, payload.decision)
    except ApiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orb/api/apis/configure")
def orb_apis_configure(
    payload: OrbApiConfigPayload, request: Request
) -> dict[str, object]:
    require_owner(request)
    extra = {"cx": payload.cx} if payload.cx is not None else None
    try:
        return _apis(request).configure(
            payload.api,
            enabled=payload.enabled,
            always=payload.always,
            key=payload.key,
            extra=extra,
        )
    except ApiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orb/api/apis/custom")
def orb_apis_custom(
    payload: OrbApiCustomPayload, request: Request
) -> dict[str, object]:
    require_owner(request)
    try:
        return _apis(request).add_custom(
            payload.name,
            payload.url,
            about=payload.about,
            key=payload.key,
            key_param=payload.key_param,
        )
    except (ApiError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
