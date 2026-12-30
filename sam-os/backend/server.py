from __future__ import annotations

import os
import sys

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

# Ensure backend directory is in sys.path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

os.environ["ANONYMIZED_TELEMETRY"] = "False"
os.environ["CHROMA_TELEMETRY"] = "False"

# Ensure SSL certificates resolve cleanly inside PyInstaller frozen Windows/Linux bundles
try:
    import certifi as _certifi
    _ca_path = _certifi.where()
    if _ca_path and os.path.isfile(_ca_path):
        os.environ.setdefault("SSL_CERT_FILE", _ca_path)
        os.environ.setdefault("REQUESTS_CA_BUNDLE", _ca_path)
except Exception:
    pass

# Suppress ChromaDB PostHog telemetry capture parameter mismatch errors
try:
    import chromadb.telemetry.product.posthog as _chroma_posthog
    _chroma_posthog.Posthog.capture = lambda *args, **kwargs: None
except Exception:
    pass

import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from sse_starlette.sse import EventSourceResponse
from pydantic import BaseModel, ConfigDict
from typing import Any, Optional
import asyncio
import json
import time

from core.gemini_client import GeminiClient
from core.orchestrator import Orchestrator
from memory.episodic_graph import EpisodicMemory
from memory.procedural_store import ProceduralStore
from memory.skill_graph import SkillMemory
from automation.terminal_runner import TerminalRunner
from core.workspace import get_sam_workspace_dir
from pathlib import Path

# Ensure main user workspace exists in ~/sam_workspace on boot
SAM_WORKSPACE_PATH = get_sam_workspace_dir()

app = FastAPI(title="SAM 9.1 Sidecar")

# Access Lock Gate: enforced when Electron spawns sidecar with SAM_ACCESS_LOCK_ENABLED=1
_ACCESS_LOCK_ENABLED = os.environ.get("SAM_ACCESS_LOCK_ENABLED", "0") == "1"
_ACCESS_GATE_SECRET = os.environ.get("SAM_ACCESS_TOKEN", "")
_access_gate_state: dict[str, Any] = {
    "unlocked": not _ACCESS_LOCK_ENABLED,
    "email": "",
    "role": "",
}


@app.middleware("http")
async def _sam_access_gate_middleware(request: Request, call_next):
    if _ACCESS_LOCK_ENABLED and not _access_gate_state.get("unlocked"):
        path = request.url.path
        if path not in ("/health", "/auth/access-gate", "/docs", "/openapi.json"):
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=403,
                content={"detail": "SAM OS is locked. Sign in with an authorized Google account to unlock."},
            )
    return await call_next(request)


@app.post("/auth/access-gate")
async def update_access_gate(request: Request, payload: dict[str, Any] = Body(...)):
    if _ACCESS_GATE_SECRET:
        provided = request.headers.get("X-SAM-Gate-Secret", "")
        if provided != _ACCESS_GATE_SECRET:
            raise HTTPException(status_code=403, detail="Forbidden")
    _access_gate_state["unlocked"] = bool(payload.get("unlocked"))
    _access_gate_state["email"] = str(payload.get("email") or "")
    _access_gate_state["role"] = str(payload.get("role") or "")
    return {"status": "ok", **_access_gate_state}


# CORS for Electron renderer
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize components
episodic = EpisodicMemory()
procedural = ProceduralStore()
skill_memory = SkillMemory()
gemini = GeminiClient()
terminal = TerminalRunner()
orchestrator = Orchestrator(
    episodic, procedural, gemini, terminal
)


class ChatRequest(BaseModel):
    text: str = ""
    message: str = ""
    prompt: str = ""
    provider: str | None = None
    model: str | None = None
    apiKey: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    baseUrl: str | None = None
    userInstructions: list[str] | None = None
    user_instructions: list[str] | None = None
    viewImageModel: str | None = None
    view_image_model: str | None = None
    viewImageProvider: str | None = None
    view_image_provider: str | None = None
    viewVideoModel: str | None = None
    view_video_model: str | None = None
    listenFileModel: str | None = None
    listen_file_model: str | None = None
    listenFileProvider: str | None = None
    listen_file_provider: str | None = None
    summarizerProvider: str | None = None
    summarizer_provider: str | None = None
    summarizerModel: str | None = None
    summarizer_model: str | None = None
    geminiLiveApiKey: str | None = None
    gemini_live_api_key: str | None = None
    geminiLiveModel: str | None = None
    gemini_live_model: str | None = None
    geminiLiveVoice: str | None = None
    gemini_live_voice: str | None = None
    geminiLiveThinkingLevel: str | None = None
    gemini_live_thinking_level: str | None = None
    geminiLiveVision: bool | None = None
    gemini_live_vision: bool | None = None
    imageGenProvider: str | None = None
    image_gen_provider: str | None = None
    imageGenModel: str | None = None
    image_gen_model: str | None = None
    videoGenProvider: str | None = None
    video_gen_provider: str | None = None
    videoGenModel: str | None = None
    video_gen_model: str | None = None
    musicGenProvider: str | None = None
    music_gen_provider: str | None = None
    musicGenModel: str | None = None
    music_gen_model: str | None = None
    audioGenProvider: str | None = None
    audio_gen_provider: str | None = None
    audioGenModel: str | None = None
    audio_gen_model: str | None = None
    favoriteNodesTools: list[str] | None = None
    favorite_nodes_tools: list[str] | None = None
    favoriteToolGroups: list[str] | None = None
    favorite_tool_groups: list[str] | None = None
    wakeWordEnabled: bool | None = None
    wake_word_enabled: bool | None = None
    wakeWordPhrases: list[str] | None = None
    wake_word_phrases: list[str] | None = None
    wakeWordSensitivity: float | None = None
    wake_word_sensitivity: float | None = None
    contextWindowLimit: int | None = None
    context_window_limit: int | None = None
    permanentSkills: list[Any] | None = None
    permanent_skills: list[Any] | None = None
    connectedSkills: list[Any] | None = None
    connected_skills: list[Any] | None = None
    customConnectedTools: list[Any] | None = None
    custom_connected_tools: list[Any] | None = None
    skillCreationProvider: str | None = None
    skill_creation_provider: str | None = None
    skillCreationModel: str | None = None
    skill_creation_model: str | None = None
    userName: str | None = None
    user_name: str | None = None
    userPreferences: str | None = None
    user_preferences: str | None = None
    keyProfiles: list[Any] | None = None
    key_profiles: list[Any] | None = None
    activeKeyId: str | None = None
    active_key_id: str | None = None
    modelFailoverSequence: list[Any] | None = None
    model_failover_sequence: list[Any] | None = None
    aiNodesKeyId: str | None = None
    ai_nodes_key_id: str | None = None
    aiScrapModel: str | None = None
    ai_scrap_model: str | None = None
    aiMindModel: str | None = None
    ai_mind_model: str | None = None
    chatId: str | None = None
    chat_id: str | None = None


class LabTerminalRequest(BaseModel):
    command: str


class LabResearchRequest(BaseModel):
    query: str


class LabCreateSkillRequest(BaseModel):
    skill_name: str
    tool_name: str


class LabLoadSkillRequest(BaseModel):
    skill_name: str


class ConfigUpdate(BaseModel):
    provider: str | None = None
    model: str | None = None
    apiKey: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    baseUrl: str | None = None
    geminiApiKey: str | None = None
    gemini_api_key: str | None = None
    geminiModel: str | None = None
    gemini_model: str | None = None
    nvidiaApiKey: str | None = None
    nvidia_api_key: str | None = None
    localModel: str | None = None
    local_model: str | None = None
    localModelConfig: dict[str, Any] | None = None
    local_model_config: dict[str, Any] | None = None
    nvidiaModel: str | None = None
    nvidia_model: str | None = None
    nvidiaBaseUrl: str | None = None
    nvidia_base_url: str | None = None
    openrouterApiKey: str | None = None
    openrouter_api_key: str | None = None
    openrouterModel: str | None = None
    openrouter_model: str | None = None
    openrouterBaseUrl: str | None = None
    openrouter_base_url: str | None = None
    agentrouterApiKey: str | None = None
    agentrouter_api_key: str | None = None
    agentrouterModel: str | None = None
    agentrouter_model: str | None = None
    agentrouterBaseUrl: str | None = None
    agentrouter_base_url: str | None = None
    userInstructions: list[str] | None = None
    user_instructions: list[str] | None = None
    viewImageModel: str | None = None
    view_image_model: str | None = None
    viewImageProvider: str | None = None
    view_image_provider: str | None = None
    viewVideoModel: str | None = None
    view_video_model: str | None = None
    listenFileModel: str | None = None
    listen_file_model: str | None = None
    listenFileProvider: str | None = None
    listen_file_provider: str | None = None
    summarizerProvider: str | None = None
    summarizer_provider: str | None = None
    summarizerModel: str | None = None
    summarizer_model: str | None = None
    geminiLiveApiKey: str | None = None
    gemini_live_api_key: str | None = None
    geminiLiveModel: str | None = None
    gemini_live_model: str | None = None
    geminiLiveVoice: str | None = None
    gemini_live_voice: str | None = None
    geminiLiveThinkingLevel: str | None = None
    gemini_live_thinking_level: str | None = None
    geminiLiveVision: bool | None = None
    gemini_live_vision: bool | None = None
    imageGenProvider: str | None = None
    image_gen_provider: str | None = None
    imageGenModel: str | None = None
    image_gen_model: str | None = None
    videoGenProvider: str | None = None
    video_gen_provider: str | None = None
    videoGenModel: str | None = None
    video_gen_model: str | None = None
    musicGenProvider: str | None = None
    music_gen_provider: str | None = None
    musicGenModel: str | None = None
    music_gen_model: str | None = None
    audioGenProvider: str | None = None
    audio_gen_provider: str | None = None
    audioGenModel: str | None = None
    audio_gen_model: str | None = None
    favoriteNodesTools: list[str] | None = None
    favorite_nodes_tools: list[str] | None = None
    favoriteToolGroups: list[str] | None = None
    favorite_tool_groups: list[str] | None = None
    wakeWordEnabled: bool | None = None
    wake_word_enabled: bool | None = None
    wakeWordPhrases: list[str] | None = None
    wake_word_phrases: list[str] | None = None
    wakeWordSensitivity: float | None = None
    wake_word_sensitivity: float | None = None
    contextWindowLimit: int | None = None
    context_window_limit: int | None = None
    permanentSkills: list[Any] | None = None
    permanent_skills: list[Any] | None = None
    connectedSkills: list[Any] | None = None
    connected_skills: list[Any] | None = None
    customConnectedTools: list[Any] | None = None
    custom_connected_tools: list[Any] | None = None
    skillCreationProvider: str | None = None
    skill_creation_provider: str | None = None
    skillCreationModel: str | None = None
    skill_creation_model: str | None = None
    userName: str | None = None
    user_name: str | None = None
    userPreferences: str | None = None
    user_preferences: str | None = None
    keyProfiles: list[Any] | None = None
    key_profiles: list[Any] | None = None
    activeKeyId: str | None = None
    active_key_id: str | None = None
    modelFailoverSequence: list[Any] | None = None
    model_failover_sequence: list[Any] | None = None
    aiNodesKeyId: str | None = None
    ai_nodes_key_id: str | None = None
    aiScrapModel: str | None = None
    ai_scrap_model: str | None = None
    aiMindModel: str | None = None
    ai_mind_model: str | None = None
    chatId: str | None = None
    chat_id: str | None = None


class LabTerminalRequest(BaseModel):
    command: str


class LabResearchRequest(BaseModel):
    query: str


class LabCreateSkillRequest(BaseModel):
    skill_name: str
    tool_name: str


class LabLoadSkillRequest(BaseModel):
    skill_name: str


class LabMemoriesRequest(BaseModel):
    query: str
    top_k: int = 5


class LabSaveMemoryRequest(BaseModel):
    text: str
    category: str = "durable_fact"


class LabViewImageRequest(BaseModel):
    file_path: str
    prompt: str = "Describe this image in detail and provide a clear summary."


class LabViewVideoRequest(BaseModel):
    file_path: str
    prompt: str = "Describe every part of this video in detail with a clear timeline breakdown, audio observations, and summary."


class LabAskUserRequest(BaseModel):
    question: str = ""
    options: list[str] = []
    questions: list[dict[str, Any]] | None = None
    multi_select: bool = False


class AskUserRespondRequest(BaseModel):
    answers: dict[str, Any] = {}
    cancelled: bool = False


class ActionRequest(BaseModel):
    action: str
    params: dict | None = None


class TimerRequest(BaseModel):
    seconds: float = 60.0
    reason: str = ""
    goal: str = ""
    chat_id: str = ""
    auto_wakeup: bool = True
    wakeup_prompt: str = ""


class AlarmRequest(BaseModel):
    time: str
    reason: str = ""
    goal: str = ""
    chat_id: str = ""
    auto_wakeup: bool = True
    wakeup_prompt: str = ""


@app.post("/chat")
async def chat(request: ChatRequest):
    """Process a chat message through the 4-step pipeline and return SSE stream."""
    req_profiles = request.keyProfiles if request.keyProfiles is not None else request.key_profiles
    if req_profiles is not None:
        gemini.set_key_profiles(req_profiles)
    req_seq = request.modelFailoverSequence if request.modelFailoverSequence is not None else request.model_failover_sequence
    if req_seq is not None:
        gemini.set_failover_sequence(req_seq)
    req_active_kid = request.activeKeyId if request.activeKeyId is not None else request.active_key_id
    if req_active_kid is not None:
        gemini.set_active_key_id(req_active_kid)

    if request.provider:
        gemini.set_provider(request.provider)
    if request.model:
        gemini.set_model(request.model, provider=request.provider)
    key = request.apiKey or request.api_key
    if key:
        gemini.set_api_key(key, provider=request.provider)
    base_url = request.base_url or request.baseUrl
    if base_url:
        gemini.set_base_url(base_url, provider=request.provider)
    instructions = request.userInstructions or request.user_instructions
    if instructions is not None:
        orchestrator.set_user_instructions(instructions)

    req_chat_id = request.chatId or request.chat_id
    if req_chat_id:
        try:
            from core.chat_sessions import activate_chat_session
            activate_chat_session(req_chat_id)
        except Exception as e:
            print(f"[ChatSession] Error activating {req_chat_id}: {e}")

    user_text = (request.message or request.text or request.prompt or "").strip()

    async def event_generator():
        ev_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        async def _pump() -> None:
            try:
                async for event in orchestrator.process(user_text):
                    await ev_queue.put(("ev", event))
                await ev_queue.put(("end", None))
            except Exception as exc:
                await ev_queue.put(("err", exc))

        pump_task = asyncio.create_task(_pump())
        try:
            while True:
                try:
                    kind, item = await asyncio.wait_for(ev_queue.get(), timeout=10.0)
                except asyncio.TimeoutError:
                    yield {"event": "keepalive", "data": json.dumps({"type": "keepalive", "done": False})}
                    continue

                if kind == "end":
                    break
                if kind == "err":
                    raise item

                event = item
                payload = {
                    "type": event.get("type", "chunk"),
                    "text": str(event.get("data", "")),
                    "data": str(event.get("data", "")),
                    "content": str(event.get("data", "")),
                    "done": event.get("type") in ("complete", "error", "stopped"),
                }
                for k in (
                    "step", "steps", "message", "stage", "code", "command",
                    "duration", "ai_duration", "timestamp", "thought", "thoughts",
                    "stdout", "stderr", "timer", "alarm", "turn", "label", "stages",
                    "provider", "model", "key_id", "key_label",
                    "from_provider", "from_model", "switched",
                    "subagent_handle", "subagent_name", "subagent_model",
                    "subagent_provider", "subagent_turn", "subagent_stage",
                    "subagent_thought", "subagent_thoughts", "subagent_step",
                    "subagent_steps", "subagent_elapsed",
                    "error", "retryable", "can_retry", "attempts",
                ):
                    if k in event:
                        payload[k] = event[k]
                yield {"event": event.get("type", "message"), "data": json.dumps(payload)}
        except Exception as e:
            err_msg = f"Inference engine error: {str(e)}"
            print(f"[Chat SSE] Error: {err_msg}")
            yield {
                "event": "error",
                "data": json.dumps({
                    "type": "error",
                    "error": err_msg,
                    "text": err_msg,
                    "data": err_msg,
                    "done": True,
                })
            }
        finally:
            if not pump_task.done():
                pump_task.cancel()

    return EventSourceResponse(event_generator())


@app.post("/chat/stop")
async def stop_chat():
    """Immediately halts the active ReAct loop and terminates child processes."""
    orchestrator.request_stop()
    return {"status": "stopped", "message": "Stop requested."}


@app.get("/scheduler/status")
async def get_scheduler_status():
    from automation.scheduler_tools import scheduler_tools
    return scheduler_tools.get_status()


@app.post("/scheduler/timer")
async def create_timer(req: TimerRequest):
    from automation.scheduler_tools import scheduler_tools
    return scheduler_tools.set_timer(
        seconds=req.seconds,
        reason=req.reason,
        auto_wakeup=req.auto_wakeup,
        wakeup_prompt=req.wakeup_prompt,
        goal=req.goal,
        chat_id=req.chat_id,
    )


@app.delete("/scheduler/timer/{timer_id}")
async def cancel_timer(timer_id: str):
    from automation.scheduler_tools import scheduler_tools
    return scheduler_tools.cancel_timer(timer_id=timer_id)


@app.post("/scheduler/alarm")
async def create_alarm(req: AlarmRequest):
    from automation.scheduler_tools import scheduler_tools
    return scheduler_tools.set_alarm(
        time_str=req.time,
        reason=req.reason,
        auto_wakeup=req.auto_wakeup,
        wakeup_prompt=req.wakeup_prompt,
        goal=req.goal,
        chat_id=req.chat_id,
    )


@app.delete("/scheduler/alarm/{alarm_id}")
async def cancel_alarm(alarm_id: str):
    from automation.scheduler_tools import scheduler_tools
    return scheduler_tools.cancel_alarm(alarm_id=alarm_id)


@app.post("/scheduler/wakeups/claim")
async def claim_scheduler_wakeups():
    from automation.scheduler_tools import scheduler_tools
    return {"wakeups": scheduler_tools.claim_pending_wakeups()}


@app.post("/config")
async def update_config(config: ConfigUpdate):
    req_profiles = config.keyProfiles if config.keyProfiles is not None else config.key_profiles
    if req_profiles is not None:
        gemini.set_key_profiles(req_profiles)
    req_seq = config.modelFailoverSequence if config.modelFailoverSequence is not None else config.model_failover_sequence
    if req_seq is not None:
        gemini.set_failover_sequence(req_seq)
    req_active_kid = config.activeKeyId if config.activeKeyId is not None else config.active_key_id
    if req_active_kid is not None:
        gemini.set_active_key_id(req_active_kid)

    if config.provider:
        gemini.set_provider(config.provider)
    if config.model:
        gemini.set_model(config.model, provider=config.provider)
    key = config.apiKey or config.api_key
    if key:
        gemini.set_api_key(key, provider=config.provider)
    g_key = config.geminiApiKey or config.gemini_api_key
    if g_key:
        gemini.set_api_key(g_key, provider="gemini")
    g_model = config.geminiModel or config.gemini_model
    if g_model:
        gemini.set_model(g_model, provider="gemini")
    n_key = config.nvidiaApiKey or config.nvidia_api_key
    if n_key:
        gemini.set_api_key(n_key, provider="nvidia")
    n_model = config.nvidiaModel or config.nvidia_model
    if n_model:
        gemini.set_model(n_model, provider="nvidia")
    base_url = config.base_url or config.baseUrl or config.nvidia_base_url or config.nvidiaBaseUrl
    if base_url:
        gemini.set_base_url(base_url)

    # OpenRouter fields
    or_key = config.openrouterApiKey or config.openrouter_api_key
    if or_key:
        gemini.set_api_key(or_key, provider="openrouter")
    or_model = config.openrouterModel or config.openrouter_model
    if or_model:
        gemini.set_model(or_model, provider="openrouter")
    or_base_url = config.openrouterBaseUrl or config.openrouter_base_url
    if or_base_url:
        gemini.set_base_url(or_base_url, provider="openrouter")

    # AgentRouter fields
    ar_key = config.agentrouterApiKey or config.agentrouter_api_key
    if ar_key:
        gemini.set_api_key(ar_key, provider="agentrouter")
    ar_model = config.agentrouterModel or config.agentrouter_model
    if ar_model:
        gemini.set_model(ar_model, provider="agentrouter")
    ar_base_url = config.agentrouterBaseUrl or config.agentrouter_base_url
    if ar_base_url:
        gemini.set_base_url(ar_base_url, provider="agentrouter")

    instructions = config.userInstructions or config.user_instructions
    if instructions is not None:
        orchestrator.set_user_instructions(instructions)

    # Persist all configuration fields to unified SAM config path
    from core.platform_utils import get_sam_config_path
    cfg_file = get_sam_config_path()
    try:
        cur = json.loads(cfg_file.read_text(encoding="utf-8")) if cfg_file.exists() else {}
        if instructions is not None:
            cur["userInstructions"] = orchestrator.user_instructions
        if config.provider:
            cur["provider"] = config.provider
        if config.model:
            cur["model"] = config.model
        if g_key:
            cur["geminiApiKey"] = g_key
        if g_model:
            cur["geminiModel"] = g_model
        if n_key:
            cur["nvidiaApiKey"] = n_key
        if n_model:
            cur["nvidiaModel"] = n_model
        if base_url:
            cur["nvidiaBaseUrl"] = base_url
        if or_key:
            cur["openrouterApiKey"] = or_key
        if or_model:
            cur["openrouterModel"] = or_model
        if or_base_url:
            cur["openrouterBaseUrl"] = or_base_url
        if ar_key:
            cur["agentrouterApiKey"] = ar_key
        if ar_model:
            cur["agentrouterModel"] = ar_model
        if ar_base_url:
            cur["agentrouterBaseUrl"] = ar_base_url

        # Tool-specific multimodal model configurations
        v_img_m = config.viewImageModel or config.view_image_model
        if v_img_m:
            cur["viewImageModel"] = v_img_m
        v_img_p = config.viewImageProvider or config.view_image_provider
        if v_img_p:
            cur["viewImageProvider"] = v_img_p
        v_vid_m = config.viewVideoModel or config.view_video_model
        if v_vid_m:
            cur["viewVideoModel"] = v_vid_m
        l_file_m = config.listenFileModel or config.listen_file_model
        if l_file_m:
            cur["listenFileModel"] = l_file_m
        l_file_p = config.listenFileProvider or config.listen_file_provider
        if l_file_p:
            cur["listenFileProvider"] = l_file_p

        s_prov = config.summarizerProvider or config.summarizer_provider
        if s_prov:
            cur["summarizerProvider"] = s_prov
            gemini._summarizer_provider = s_prov
        s_model = config.summarizerModel or config.summarizer_model
        if s_model:
            cur["summarizerModel"] = s_model
            gemini._summarizer_model = s_model

        sk_prov = config.skillCreationProvider or config.skill_creation_provider
        if sk_prov:
            cur["skillCreationProvider"] = sk_prov
            gemini._skill_creation_provider = sk_prov
        sk_model = config.skillCreationModel or config.skill_creation_model
        if sk_model:
            cur["skillCreationModel"] = sk_model
            gemini._skill_creation_model = sk_model

        # Dedicated Gemini Live Configuration
        live_key = config.geminiLiveApiKey or config.gemini_live_api_key
        if live_key is not None:
            cur["geminiLiveApiKey"] = live_key
        live_model = config.geminiLiveModel or config.gemini_live_model
        if live_model is not None:
            cur["geminiLiveModel"] = live_model
        live_voice = config.geminiLiveVoice or config.gemini_live_voice
        if live_voice is not None:
            cur["geminiLiveVoice"] = live_voice
        live_vis = config.geminiLiveVision if config.geminiLiveVision is not None else config.gemini_live_vision
        if live_vis is not None:
            cur["geminiLiveVision"] = live_vis
        wake_en = config.wakeWordEnabled if config.wakeWordEnabled is not None else config.wake_word_enabled
        if wake_en is not None:
            cur["wakeWordEnabled"] = bool(wake_en)
        wake_ph = config.wakeWordPhrases if config.wakeWordPhrases is not None else config.wake_word_phrases
        if wake_ph is not None:
            cur["wakeWordPhrases"] = [str(p).strip() for p in wake_ph if str(p).strip()]
        wake_sens = (
            config.wakeWordSensitivity
            if config.wakeWordSensitivity is not None
            else config.wake_word_sensitivity
        )
        if wake_sens is not None:
            try:
                cur["wakeWordSensitivity"] = max(0, min(100, int(round(float(wake_sens)))))
            except (TypeError, ValueError):
                pass

        ctx_limit = config.contextWindowLimit or config.context_window_limit
        if ctx_limit is not None:
            cur["contextWindowLimit"] = int(ctx_limit)
            cur["context_window_limit"] = int(ctx_limit)

        perm_skills = config.permanentSkills if config.permanentSkills is not None else config.permanent_skills
        if perm_skills is not None:
            cur["permanentSkills"] = perm_skills

        # Media Generation models (Image, Video, Music/Lyria, Audio/TTS)
        for camel_k, snake_k, client_attr in (
            ("imageGenProvider", "image_gen_provider", "_image_gen_provider"),
            ("imageGenModel", "image_gen_model", "_image_gen_model"),
            ("videoGenProvider", "video_gen_provider", "_video_gen_provider"),
            ("videoGenModel", "video_gen_model", "_video_gen_model"),
            ("musicGenProvider", "music_gen_provider", "_music_gen_provider"),
            ("musicGenModel", "music_gen_model", "_music_gen_model"),
            ("audioGenProvider", "audio_gen_provider", "_audio_gen_provider"),
            ("audioGenModel", "audio_gen_model", "_audio_gen_model"),
        ):
            val = getattr(config, camel_k, None)
            if val is None:
                val = getattr(config, snake_k, None)
            if val is not None and str(val).strip():
                clean_v = str(val).strip()
                cur[camel_k] = clean_v
                setattr(gemini, client_attr, clean_v.lower() if "Provider" in camel_k else clean_v)

        live_tl = (
            config.geminiLiveThinkingLevel
            if config.geminiLiveThinkingLevel is not None
            else config.gemini_live_thinking_level
        )
        if live_tl is not None:
            cur["geminiLiveThinkingLevel"] = str(live_tl).strip().lower()

        fav_nt = (
            config.favoriteNodesTools
            if config.favoriteNodesTools is not None
            else config.favorite_nodes_tools
        )
        if fav_nt is not None:
            dedup_nt: list[str] = []
            for item in fav_nt:
                s = str(item or "").strip()
                if s and s not in dedup_nt:
                    dedup_nt.append(s)
                if len(dedup_nt) >= 15:
                    break
            cur["favoriteNodesTools"] = dedup_nt

        fav_tg = (
            config.favoriteToolGroups
            if config.favoriteToolGroups is not None
            else config.favorite_tool_groups
        )
        if fav_tg is not None:
            dedup_tg: list[str] = []
            for item in fav_tg:
                s = str(item or "").strip()
                if s and s not in dedup_tg:
                    dedup_tg.append(s)
                if len(dedup_tg) >= 5:
                    break
            cur["favoriteToolGroups"] = dedup_tg

        conn_skills = config.connectedSkills if config.connectedSkills is not None else config.connected_skills
        if conn_skills is not None:
            cur["connectedSkills"] = conn_skills

        cust_tools = config.customConnectedTools if config.customConnectedTools is not None else config.custom_connected_tools
        if cust_tools is not None:
            cur["customConnectedTools"] = cust_tools

        u_name = config.userName or config.user_name
        if u_name is not None:
            cur["userName"] = str(u_name).strip()
            cur["user_name"] = str(u_name).strip()

        u_prefs = config.userPreferences if config.userPreferences is not None else config.user_preferences
        if u_prefs is not None:
            cur["userPreferences"] = str(u_prefs).strip()
            cur["user_preferences"] = str(u_prefs).strip()

        if req_profiles is not None:
            cur["keyProfiles"] = gemini._key_profiles
        if req_active_kid is not None:
            cur["activeKeyId"] = gemini._active_key_id
        if req_seq is not None:
            cur["modelFailoverSequence"] = gemini._failover_sequence

        ai_nodes_kid = config.aiNodesKeyId if config.aiNodesKeyId is not None else config.ai_nodes_key_id
        if ai_nodes_kid is not None:
            cur["aiNodesKeyId"] = str(ai_nodes_kid).strip()
        ai_scrap_m = config.aiScrapModel if config.aiScrapModel is not None else config.ai_scrap_model
        if ai_scrap_m is not None:
            cur["aiScrapModel"] = str(ai_scrap_m).strip()
        ai_mind_m = config.aiMindModel if config.aiMindModel is not None else config.ai_mind_model
        if ai_mind_m is not None:
            cur["aiMindModel"] = str(ai_mind_m).strip()

        loc_m = config.localModel if config.localModel is not None else config.local_model
        if loc_m is not None:
            cur["localModel"] = str(loc_m).strip()
            if (config.provider or "").lower() in ("local", "local_gguf"):
                gemini.set_model(str(loc_m).strip(), provider="local_gguf")

        loc_cfg = config.localModelConfig if config.localModelConfig is not None else config.local_model_config
        if isinstance(loc_cfg, dict):
            from core.local_gguf_engine import get_local_gguf_engine
            merged_loc = get_local_gguf_engine().update_runtime_config(loc_cfg)
            cur["localModelConfig"] = merged_loc

        cfg_file.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    except Exception:
        pass

    return {
        "status": "ok",
        "provider": gemini.provider,
        "model": gemini.model,
        "is_configured": gemini.is_configured,
        "userInstructions": orchestrator.user_instructions,
    }


@app.get("/config")
async def get_config_endpoint():
    from core.platform_utils import get_sam_config_path
    cfg_file = get_sam_config_path()
    cur = {}
    try:
        cur = json.loads(cfg_file.read_text(encoding="utf-8")) if cfg_file.exists() else {}
    except Exception:
        pass
    return {
        "status": "ok",
        "provider": gemini.provider,
        "model": gemini.model,
        "activeKeyId": gemini._active_key_id or cur.get("activeKeyId", ""),
        "activeKeyLabel": getattr(gemini, "_active_key_label", ""),
        "keyProfiles": cur.get("keyProfiles", gemini._key_profiles),
        "modelFailoverSequence": cur.get("modelFailoverSequence", gemini._failover_sequence),
        "aiNodesKeyId": cur.get("aiNodesKeyId", ""),
        "aiScrapModel": cur.get("aiScrapModel", ""),
        "aiMindModel": cur.get("aiMindModel", ""),
        "localModel": cur.get("localModel", gemini._local_model),
        "localModelConfig": cur.get("localModelConfig", {}),
        "is_configured": gemini.is_configured,
        "geminiApiKey": cur.get("geminiApiKey", gemini._gemini_api_key),
        "geminiModel": cur.get("geminiModel", gemini._gemini_model),
        "nvidiaApiKey": cur.get("nvidiaApiKey", gemini._nvidia_api_key),
        "nvidiaModel": cur.get("nvidiaModel", gemini._nvidia_model),
        "nvidia_base_url": gemini._nvidia_base_url,
        "openrouter_base_url": gemini._openrouter_base_url,
        "agentrouter_base_url": gemini._agentrouter_base_url,
        "openrouterApiKey": cur.get("openrouterApiKey", gemini._openrouter_api_key),
        "openrouterModel": cur.get("openrouterModel", gemini._openrouter_model),
        "agentrouterApiKey": cur.get("agentrouterApiKey", gemini._agentrouter_api_key),
        "agentrouterModel": cur.get("agentrouterModel", gemini._agentrouter_model),
        "userInstructions": orchestrator.user_instructions,
        "viewImageModel": cur.get("viewImageModel", "gemini-2.5-flash"),
        "viewImageProvider": cur.get("viewImageProvider", "gemini"),
        "viewVideoModel": cur.get("viewVideoModel", "gemini-2.5-flash"),
        "listenFileModel": cur.get("listenFileModel", "gemini-2.5-flash"),
        "listenFileProvider": cur.get("listenFileProvider", "gemini"),
        "summarizerModel": cur.get("summarizerModel", "gemini-2.5-flash"),
        "summarizerProvider": cur.get("summarizerProvider", "gemini"),
        "geminiLiveApiKey": cur.get("geminiLiveApiKey", ""),
        "geminiLiveModel": cur.get("geminiLiveModel", "gemini-3.8-live"),
        "geminiLiveVoice": cur.get("geminiLiveVoice", "Aoede"),
        "geminiLiveThinkingLevel": cur.get("geminiLiveThinkingLevel", "minimal"),
        "geminiLiveVision": cur.get("geminiLiveVision", True),
        "imageGenProvider": cur.get("imageGenProvider", "gemini"),
        "imageGenModel": cur.get("imageGenModel", "imagen-4.0-generate-001"),
        "videoGenProvider": cur.get("videoGenProvider", "gemini"),
        "videoGenModel": cur.get("videoGenModel", "veo-3.1-generate-preview"),
        "musicGenProvider": cur.get("musicGenProvider", "gemini"),
        "musicGenModel": cur.get("musicGenModel", "lyria-3.5"),
        "audioGenProvider": cur.get("audioGenProvider", "gemini"),
        "audioGenModel": cur.get("audioGenModel", "gemini-3.8-flash-tts"),
        "favoriteNodesTools": (cur.get("favoriteNodesTools") or [])[:15],
        "favoriteToolGroups": (cur.get("favoriteToolGroups") or [])[:5],
        "wakeWordEnabled": cur.get("wakeWordEnabled", True),
        "wakeWordPhrases": cur.get("wakeWordPhrases", ["wake up sam", "hey sam"]),
        "wakeWordSensitivity": cur.get("wakeWordSensitivity", 65),
        "contextWindowLimit": cur.get("contextWindowLimit", 24000),
        "skillCreationProvider": cur.get("skillCreationProvider", "gemini"),
        "skillCreationModel": cur.get("skillCreationModel", "gemini-2.5-flash"),
        "userName": cur.get("userName") or cur.get("user_name") or "Dev",
        "userPreferences": cur.get("userPreferences") or cur.get("user_preferences") or "",
    }


@app.post("/action")
async def execute_action(request: ActionRequest):
    if request.action in ("laboratory", "open-laboratory"):
        return {"status": "ok", "data": "Laboratory mode activated"}
    return {"status": "unknown_action"}


# --- Laboratory & Developer Workbench Models ---


class LabEpisodicQuery(BaseModel):
    query: str
    top_k: int = 5


class LabEpisodicStore(BaseModel):
    content: str
    entities: list[str] = []
    metadata: dict = {}


class LabSkillQuery(BaseModel):
    query: str
    top_k: int = 2


class LabSkillStore(BaseModel):
    content: str
    metadata: Optional[Dict[str, Any]] = None


class LabProceduralQuery(BaseModel):
    task: str
    target_app: str = ""
    top_k: int = 5


class LabProceduralStore(BaseModel):
    task_intent: str
    target_app: str = ""
    accessibility_name: str = ""
    control_type: str = ""
    control_id: str = ""


@app.post("/lab/episodic/query")
async def lab_episodic_query(req: LabEpisodicQuery):
    episodic._ensure_fresh_graph()
    results = episodic.recall(req.query, top_k=req.top_k)
    return {
        "status": "ok",
        "query": req.query,
        "results": results,
        "count": len(results),
    }


@app.post("/lab/episodic/store")
async def lab_episodic_store(req: LabEpisodicStore):
    episode_id = episodic.store(req.content, req.entities, req.metadata)
    return {"status": "ok", "episode_id": episode_id}


@app.get("/lab/episodic/stats")
async def lab_episodic_stats():
    episodic._ensure_fresh_graph()
    cur = episodic._conn.cursor()
    ep_count = cur.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
    edge_count = cur.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
    recent = cur.execute(
        "SELECT id, timestamp, content, decay_weight FROM episodes ORDER BY timestamp DESC LIMIT 10"
    ).fetchall()
    recent_list = [
        {
            "id": r[0],
            "timestamp": r[1],
            "content": r[2],
            "decay_weight": r[3],
        }
        for r in recent
    ]
    node_count = episodic._graph.number_of_nodes()
    return {
        "status": "ok",
        "total_episodes": ep_count,
        "total_edges": edge_count,
        "in_memory_nodes": node_count,
        "recent_episodes": recent_list,
    }


@app.post("/lab/skills/query")
async def lab_skills_query(req: LabSkillQuery):
    skill_memory._ensure_fresh_graph()
    results = skill_memory.recall(req.query, top_k=req.top_k)
    return {
        "status": "ok",
        "query": req.query,
        "results": results,
        "count": len(results),
    }


@app.post("/lab/skills/store")
async def lab_skills_store(req: LabSkillStore):
    skill_id = skill_memory.store(req.content, req.metadata)
    return {"status": "ok", "skill_id": skill_id}


@app.get("/lab/skills/stats")
async def lab_skills_stats():
    skill_memory._ensure_fresh_graph()
    cur = skill_memory._conn.cursor()
    skill_count = cur.execute("SELECT COUNT(*) FROM skills").fetchone()[0]
    edge_count = cur.execute("SELECT COUNT(*) FROM skill_edges").fetchone()[0]
    recent = cur.execute(
        "SELECT id, timestamp, content, decay_weight FROM skills ORDER BY timestamp DESC LIMIT 10"
    ).fetchall()
    recent_list = [
        {
            "id": r[0],
            "timestamp": r[1],
            "content": r[2],
            "decay_weight": r[3],
        }
        for r in recent
    ]
    node_count = skill_memory._graph.number_of_nodes()
    return {
        "status": "ok",
        "total_skills": skill_count,
        "total_edges": edge_count,
        "in_memory_nodes": node_count,
        "recent_skills": recent_list,
    }


@app.get("/lab/skills/list")
async def lab_skills_list(limit: int = 200):
    from memory.skill_graph import extract_skill_entities
    skill_memory._ensure_fresh_graph()
    cur = skill_memory._conn.cursor()
    rows = cur.execute(
        "SELECT id, timestamp, content, decay_weight, metadata_json FROM skills ORDER BY timestamp DESC LIMIT ?",
        (max(1, min(1000, int(limit))),),
    ).fetchall()
    items = []
    for r in rows:
        meta = {}
        try:
            meta = json.loads(r[4] or "{}")
        except Exception:
            meta = {}
        content = r[2] or ""
        items.append({
            "id": r[0],
            "timestamp": r[1],
            "content": content,
            "decay_weight": r[3],
            "metadata": meta,
            "entities": extract_skill_entities(content),
        })
    return {"status": "ok", "count": len(items), "skills": items}


@app.delete("/lab/skills/{skill_id}")
async def lab_skills_delete(skill_id: str):
    skill_memory._ensure_fresh_graph()
    cur = skill_memory._conn.cursor()
    cur.execute("DELETE FROM skill_edges WHERE source_id = ? OR target_id = ?", (skill_id, skill_id))
    res = cur.execute("DELETE FROM skills WHERE id = ?", (skill_id,))
    skill_memory._conn.commit()
    skill_memory._graph.clear()
    skill_memory._load_from_db()
    return {"status": "ok", "deleted": res.rowcount > 0, "id": skill_id}


@app.post("/lab/skills/clear")
async def lab_skills_clear():
    skill_memory.clear()
    return {"status": "ok", "message": "Skill memory (Hippograph) cleared."}


@app.post("/lab/episodic/clear")
async def lab_episodic_clear():
    episodic.clear()
    return {"status": "ok", "message": "Episodic memory (Brain 1) cleared."}


@app.post("/lab/procedural/clear")
async def lab_procedural_clear():
    procedural.clear()
    return {"status": "ok", "message": "Procedural memory (Brain 2) cleared."}


@app.post("/lab/agents/clear")
async def lab_agents_clear():
    return {"status": "ok", "message": "Subagent memories cleared."}


@app.post("/lab/memory/clear")
async def lab_memory_clear():
    episodic.clear()
    procedural.clear()
    return {
        "status": "ok",
        "message": "All memories cleared: Episodic and Procedural stores.",
    }


@app.post("/memory/clear-all")
@app.post("/lab/memory/clear-all")
@app.post("/chats/clear")
async def clear_all_chats_and_memory():
    """Completely wipe all chat history, context files, and HippoGraph episodic & procedural memories."""
    try:
        episodic.clear()
    except Exception as e:
        print(f"[ClearAll] Error clearing episodic memory: {e}")

    try:
        procedural.clear()
    except Exception as e:
        print(f"[ClearAll] Error clearing procedural memory: {e}")

    try:
        skill_memory.clear()
    except Exception as e:
        print(f"[ClearAll] Error clearing skill memory: {e}")

    try:
        from core.context_window_system import get_context_window_manager
        from core.chat_sessions import reset_all_chat_sessions
        mgr = get_context_window_manager()
        mgr.reset_context()
        reset_all_chat_sessions()
    except Exception as e:
        print(f"[ClearAll] Error resetting context manager: {e}")

    return {
        "status": "ok",
        "message": "All chat history and HippoGraph memory have been completely cleared."
    }


@app.get("/lab/memory/status")
async def lab_memory_status():
    from core.context_window_system import get_context_window_manager
    mgr = get_context_window_manager()
    chats = mgr.get_recent_chats()
    unsaved = sum(1 for c in chats if c.get("remark", "unsaved") == "unsaved")
    memorized = sum(1 for c in chats if c.get("remark") == "memorized")
    cur = episodic._conn.cursor()
    ep_count = cur.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
    return {
        "status": "ok",
        "total_chats": len(chats),
        "unsaved_chats": unsaved,
        "memorized_chats": memorized,
        "threshold": 14,
        "hippograph_episodes": ep_count,
    }


@app.post("/lab/memory/consolidate")
async def lab_memory_consolidate(force: bool = True):
    from core.context_window_system import get_context_window_manager
    mgr = get_context_window_manager()
    return await mgr.check_and_memorize_chats_if_needed(gemini, episodic, force=force)


class ChatSessionCreateRequest(BaseModel):
    title: str = "New Chat"


class ChatSessionMessagesRequest(BaseModel):
    messages: list[dict[str, Any]] = []
    sync_recent_chats: bool = False


@app.get("/chats/history")
@app.get("/chats")
async def get_chat_history(limit: int = 100):
    from core.chat_sessions import activate_chat_session, get_active_chat_id
    state = activate_chat_session(get_active_chat_id())
    msgs = state.get("messages") or []
    if limit and len(msgs) > limit:
        msgs = msgs[-limit:]
    return {
        "status": "ok",
        "active_chat_id": state.get("active_chat_id"),
        "session": state.get("session"),
        "count": len(msgs),
        "chats": msgs,
        "messages": msgs,
        "history": msgs,
    }


@app.get("/chats/sessions")
async def get_chat_sessions_list():
    from core.chat_sessions import list_chat_sessions
    res = list_chat_sessions()
    return {"status": "ok", **res}


@app.post("/chats/sessions/new")
async def create_new_chat_session(payload: ChatSessionCreateRequest | None = None):
    from core.chat_sessions import create_chat_session
    title = (payload.title if payload else "New Chat") or "New Chat"
    return create_chat_session(title=title)


@app.post("/chats/sessions/{chat_id}/activate")
async def activate_existing_chat_session(chat_id: str):
    from core.chat_sessions import activate_chat_session
    return activate_chat_session(chat_id)


@app.post("/chats/sessions/{chat_id}/messages")
async def save_existing_chat_messages(chat_id: str, payload: ChatSessionMessagesRequest):
    from core.chat_sessions import save_chat_ui_messages
    return save_chat_ui_messages(
        chat_id,
        payload.messages,
        sync_recent_chats=payload.sync_recent_chats,
    )


@app.delete("/chats/sessions/{chat_id}")
async def delete_existing_chat_session(chat_id: str):
    from core.chat_sessions import delete_chat_session
    return delete_chat_session(chat_id)


@app.get("/history")
@app.get("/lab/history")
async def get_history(limit: int = 50):
    from core.context_window_system import get_context_window_manager, clean_user_message_syntax
    mgr = get_context_window_manager()
    history = episodic.get_history(limit=limit) or []

    # Assemble conversation episodes from stored chats so history is never empty
    raw_chats = mgr.get_recent_chats()
    chat_sessions = []
    i = 0
    while i < len(raw_chats):
        if raw_chats[i].get("role") == "user":
            user_text = raw_chats[i].get("text", "")
            assistant_text = ""
            if i + 1 < len(raw_chats) and raw_chats[i + 1].get("role") == "assistant":
                assistant_text = raw_chats[i + 1].get("text", "")
                i += 1
            chat_sessions.append({
                "id": f"sess-{len(chat_sessions)+1}",
                "content": user_text,
                "timestamp": raw_chats[i].get("timestamp") or time.time(),
                "metadata": {
                    "task": user_text,
                    "turns": 1,
                    "scratchpad": clean_user_message_syntax(assistant_text),
                },
            })
        i += 1

    combined = history if history else chat_sessions
    if not combined:
        combined = chat_sessions

    return {
        "status": "ok",
        "count": len(combined),
        "history": combined,
        "sessions": chat_sessions,
    }


@app.post("/lab/procedural/query")
async def lab_procedural_query(req: LabProceduralQuery):
    results = procedural.query(req.task, target_app=req.target_app, top_k=req.top_k)
    return {"status": "ok", "query": req.task, "results": results}


@app.post("/lab/procedural/store")
async def lab_procedural_store(req: LabProceduralStore):
    proc_id = procedural.store_procedure(
        task_intent=req.task_intent,
        target_app=req.target_app,
        accessibility_name=req.accessibility_name,
        control_type=req.control_type,
        control_id=req.control_id,
    )
    return {"status": "ok", "procedure_id": proc_id}


@app.get("/lab/procedural/all")
async def lab_procedural_all():
    cur = procedural._conn.cursor()
    rows = cur.execute(
        "SELECT * FROM procedures ORDER BY success_count DESC, last_used DESC LIMIT 50"
    ).fetchall()
    results = [
        {
            "id": r["id"],
            "task_intent": r["task_intent"],
            "target_app": r["target_app"],
            "accessibility_name": r["accessibility_name"],
            "control_type": r["control_type"],
            "control_id": r["control_id"],
            "last_used": r["last_used"],
            "success_count": r["success_count"],
        }
        for r in rows
    ]
    return {"status": "ok", "count": len(results), "procedures": results}


# --- Laya & Terminal Laboratory Models & Routes ---


class LabLayaChoose(BaseModel):
    goal: str
    options: list[Any]
    context: str = ""


class LabLayaDecide(BaseModel):
    prompt: str
    choices: list[str] | None = None
    goal: str = ""
    context: str = ""


class LabLayaEvaluate(BaseModel):
    condition: str
    data: Any
    context: str = ""


class LabTerminalRun(BaseModel):
    command: str
    timeout: float = 60.0
    cwd: str | None = None


class LabGlobalCommandRequest(BaseModel):
    command: str
    model_config = ConfigDict(extra="allow")


class LabScriptExecutionRequest(BaseModel):
    script: str
    stop_on_failure: bool = True
    default_delay_ms: int = 500
    variables: Optional[dict[str, Any]] = None
    start_step: int = 1
    model_config = ConfigDict(extra="allow")


class LabContextUserChatRequest(BaseModel):
    message: str
    model_config = ConfigDict(extra="allow")


class LabContextAiChatRequest(BaseModel):
    response: str
    is_manual: bool = True
    model_config = ConfigDict(extra="allow")


class LabContextAiGenerateRequest(BaseModel):
    system_instruction: str = ""
    model_config = ConfigDict(extra="allow")


class LabScriptToolSaveRequest(BaseModel):
    name: str
    script: str
    description: Optional[str] = ""
    parameters: Optional[list[Any]] = None
    model_config = ConfigDict(extra="allow")


class LabScriptToolRunRequest(BaseModel):
    tool_name: str
    parameters: Optional[dict[str, Any]] = None
    args: Optional[list[Any]] = None
    stop_on_failure: bool = True
    default_delay_ms: int = 500
    model_config = ConfigDict(extra="allow")


@app.post("/lab/laya/choose")
async def lab_laya_choose(req: LabLayaChoose):
    return {
        "status": "deprecated",
        "message": "Laya decision nodes have been decommissioned in favor of direct subagent ReAct loops.",
        "selected": req.options[0] if req.options else None,
        "duration_sec": 0.0,
    }


@app.post("/lab/laya/decide")
async def lab_laya_decide(req: LabLayaDecide):
    return {
        "status": "deprecated",
        "message": "Laya decision nodes have been decommissioned.",
        "decision": req.choices[0] if req.choices else "ok",
        "duration_sec": 0.0,
    }


@app.post("/lab/laya/evaluate")
async def lab_laya_evaluate(req: LabLayaEvaluate):
    return {
        "status": "deprecated",
        "message": "Laya decision nodes have been decommissioned.",
        "result": True,
        "duration_sec": 0.0,
    }


@app.post("/lab/terminal/run")
async def lab_terminal_run(req: LabTerminalRun):
    res = await terminal.run_command(
        command=req.command,
        timeout=req.timeout,
        cwd=req.cwd,
    )
    return res


@app.get("/lab/terminal/history")
async def lab_terminal_history():
    return {
        "status": "ok",
        "cwd": terminal.current_directory,
        "history": terminal.get_history(),
    }


@app.post("/lab/global/execute")
async def lab_global_execute(req: LabGlobalCommandRequest):
    """Execute a text-based global command across desktop, browser, or terminal."""
    from automation.global_commands import get_global_command_executor
    executor = get_global_command_executor()
    return executor.execute_raw_command(req.command)


# -----------------------------------------------------------------------------
# Phase 3: Dedicated Universal Tools & Skills Laboratory Endpoints
# -----------------------------------------------------------------------------

@app.post("/lab/tools/terminal")
async def lab_tool_terminal(req: LabTerminalRequest):
    """Execute terminal command via terminal_cmd."""
    from automation.global_commands import get_global_command_executor
    return get_global_command_executor().handle_terminal_cmd([req.command])


@app.post("/lab/tools/research")
async def lab_tool_research(req: LabResearchRequest):
    """Execute live web research via Gemini search grounding (with fallback)."""
    from automation.global_commands import get_global_command_executor
    return get_global_command_executor().handle_research([req.query])


@app.post("/lab/tools/create-skill")
async def lab_tool_create_skill(req: LabCreateSkillRequest):
    """Inspect tool CLI schema, perform research, synthesize SKILL.md, and register skill."""
    from automation.global_commands import get_global_command_executor
    return get_global_command_executor().handle_create_tool_skill([req.skill_name, req.tool_name])


@app.post("/lab/tools/load-skill")
async def lab_tool_load_skill(req: LabLoadSkillRequest):
    """Load skill instructions into context."""
    from automation.global_commands import get_global_command_executor
    return get_global_command_executor().handle_load_skill([req.skill_name])


class LabWorkspaceSkillRequest(BaseModel):
    name: str
    description: str = ""
    content: str
    save_to_graph: bool = True


@app.post("/lab/tools/skills")
async def lab_save_workspace_skill(req: LabWorkspaceSkillRequest):
    """Create or update a named skill (.md + connectedSkills) and optionally index into SkillMemory."""
    raw_name = (req.name or "").strip()
    content = (req.content or "").strip()
    desc = (req.description or "").strip() or "Custom user skill"
    if not raw_name or not content:
        raise HTTPException(status_code=400, detail="Both name and content are required.")

    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw_name.lower()).strip("-") or "custom-skill"
    skill_dir = Path.home() / ".sam" / "skills" / slug
    skill_dir.mkdir(parents=True, exist_ok=True)
    md_path = skill_dir / "SKILL.md"
    if content.lstrip().startswith("---"):
        md_text = content + ("\n" if not content.endswith("\n") else "")
    else:
        md_text = f"---\nname: {raw_name}\ndescription: {desc}\n---\n\n{content}\n"
    md_path.write_text(md_text, encoding="utf-8")

    from core.platform_utils import get_sam_config_path
    cfg_file = get_sam_config_path()
    try:
        cfg = json.loads(cfg_file.read_text(encoding="utf-8")) if cfg_file.exists() else {}
        if not isinstance(cfg, dict):
            cfg = {}
        conn = cfg.get("connectedSkills") if isinstance(cfg.get("connectedSkills"), list) else []
        entry = {"name": raw_name, "description": desc, "content": content, "path": str(md_path)}
        updated = False
        for i, s in enumerate(conn):
            if isinstance(s, dict) and str(s.get("name", "")).strip().lower() == raw_name.lower():
                conn[i] = entry
                updated = True
                break
        if not updated:
            conn.append(entry)
        cfg["connectedSkills"] = conn
        cfg_file.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        logger.warning(f"Failed syncing connectedSkills in config: {e}")

    graph_id = None
    if req.save_to_graph:
        try:
            graph_id = skill_memory.store(
                content=f"{raw_name}: {desc} — {content[:400]}",
                metadata={"source": "lab_ui", "name": raw_name},
            )
        except Exception:
            pass

    return {
        "status": "success",
        "skill": {"name": raw_name, "description": desc, "content": md_text, "path": str(md_path)},
        "graph_id": graph_id,
    }


@app.get("/lab/tools/skills")
async def lab_list_skills():
    """Retrieve all created and connected skills with full contents."""
    skills_dir = Path.home() / ".sam" / "skills"
    items = []
    seen = set()
    if skills_dir.exists():
        for f in sorted(skills_dir.rglob("*.md")):
            name = f.stem if f.name != "SKILL.md" else f.parent.name
            if name in seen or name == "skill_creation":
                continue
            seen.add(name)
            content = f.read_text(encoding="utf-8")
            desc = ""
            m = re.search(r"description:\s*([^\n]+)", content)
            if m:
                desc = m.group(1).strip().strip("'\"")
            items.append({
                "name": name,
                "description": desc or "Local workspace skill",
                "path": str(f),
                "content": content,
            })
    from core.platform_utils import get_sam_config_path
    cfg_file = get_sam_config_path()
    if cfg_file.exists():
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            for s in cfg.get("connectedSkills", []):
                if s.get("name") and s["name"] not in seen:
                    seen.add(s["name"])
                    items.append(s)
        except Exception:
            pass
    return {"status": "success", "count": len(items), "skills": items}


@app.delete("/lab/tools/skills/{skill_name}")
async def lab_delete_skill(skill_name: str):
    """Delete a created skill file and unregister from configuration."""
    clean_name = skill_name.strip().lower().replace(" ", "-").replace("_", "-")
    skills_dir = Path.home() / ".sam" / "skills"
    deleted = []
    folder = skills_dir / clean_name
    if folder.exists() and folder.is_dir():
        import shutil
        shutil.rmtree(folder)
        deleted.append(str(folder))
    file1 = skills_dir / f"{clean_name}.md"
    if file1.exists():
        file1.unlink()
        deleted.append(str(file1))
    file2 = skills_dir / f"{clean_name.replace('-', '_')}.md"
    if file2.exists():
        file2.unlink()
        deleted.append(str(file2))

    from core.platform_utils import get_sam_config_path
    cfg_file = get_sam_config_path()
    if cfg_file.exists():
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            conn = cfg.get("connectedSkills") or []
            conn = [s for s in conn if str(s.get("name", "")).lower().replace(" ", "-").replace("_", "-") != clean_name]
            cfg["connectedSkills"] = conn
            cfg_file.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        except Exception:
            pass
    return {"status": "success", "deleted": deleted, "skill_name": clean_name}


@app.post("/lab/tools/memories")
async def lab_tool_memories(req: LabMemoriesRequest):
    """Recall durable memories from HippoGraph."""
    from automation.global_commands import get_global_command_executor
    return get_global_command_executor().handle_get_memories([req.query, str(req.top_k)])


@app.post("/lab/tools/save-memory")
async def lab_tool_save_memory(req: LabSaveMemoryRequest):
    """Save durable memory directly into HippoGraph."""
    from automation.global_commands import get_global_command_executor
    return get_global_command_executor().handle_save_memory([req.text, req.category])


@app.post("/lab/tools/view-image")
async def lab_tool_view_image(req: LabViewImageRequest):
    """Inspect local image file using multimodal AI."""
    from automation.global_commands import get_global_command_executor
    return get_global_command_executor().handle_view_image([req.file_path, req.prompt])


@app.post("/lab/tools/view-video")
async def lab_tool_view_video(req: LabViewVideoRequest):
    """Inspect local video file using multimodal AI with timeline breakdown."""
    from automation.global_commands import get_global_command_executor
    return get_global_command_executor().handle_view_video([req.file_path, req.prompt])


@app.post("/lab/tools/ask-user")
async def lab_tool_ask_user(req: LabAskUserRequest):
    """Test inline ask_user card interaction without external OS popups."""
    from automation.global_commands import get_global_command_executor
    executor = get_global_command_executor()
    if req.questions:
        return await asyncio.to_thread(executor.handle_ask_user, [json.dumps(req.questions)])
    opts_str = ", ".join(req.options) if req.options else ""
    return await asyncio.to_thread(
        executor.handle_ask_user,
        [req.question, opts_str, "", "true" if req.multi_select else "false"],
    )


@app.get("/api/ask-user/pending")
async def api_ask_user_pending(scope: str | None = None, project_id: str | None = None):
    """List pending inline ask_user prompt cards, optionally filtered by scope or project_id."""
    from core.ask_user_manager import get_ask_user_manager
    prompts = get_ask_user_manager().list_pending(scope=scope, project_id=project_id)
    return {"status": "ok", "prompts": prompts}


@app.post("/api/ask-user/{request_id}/respond")
async def api_ask_user_respond(request_id: str, req: AskUserRespondRequest):
    """Submit user answers or skip/cancel an active inline ask_user prompt card."""
    from core.ask_user_manager import get_ask_user_manager
    try:
        snap = get_ask_user_manager().submit_response(
            request_id=request_id,
            answers=req.answers,
            cancelled=req.cancelled,
        )
        return {"status": "ok", "prompt": snap}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))



@app.post("/lab/global/execute_script")
async def lab_global_execute_script(req: LabScriptExecutionRequest):
    """Execute a multi-line sequential script of global text commands."""
    from automation.global_commands import get_global_command_executor
    executor = get_global_command_executor()
    return executor.execute_script(
        script_text=req.script,
        stop_on_failure=req.stop_on_failure,
        default_delay_ms=req.default_delay_ms,
        variables=req.variables,
        start_step=getattr(req, "start_step", 1) or 1
    )


@app.get("/lab/script-tools")
async def get_script_tools():
    """Retrieve all saved reusable script tools."""
    from automation.global_commands import get_global_command_executor
    executor = get_global_command_executor()
    return {
        "status": "success",
        "tools": executor.list_script_tools()
    }


@app.post("/lab/script-tools")
async def save_script_tool_endpoint(req: LabScriptToolSaveRequest):
    """Save or update a reusable script tool."""
    from automation.global_commands import get_global_command_executor
    executor = get_global_command_executor()
    return executor.save_script_tool(
        name=req.name,
        script=req.script,
        description=req.description or "",
        parameters=req.parameters
    )


@app.delete("/lab/script-tools/{tool_id}")
async def delete_script_tool_endpoint(tool_id: str):
    """Delete a saved script tool."""
    from automation.global_commands import get_global_command_executor
    executor = get_global_command_executor()
    return executor.delete_script_tool(tool_id)


@app.post("/lab/script-tools/run")
async def run_script_tool_endpoint(req: LabScriptToolRunRequest):
    """Run a saved script tool with parameter overrides."""
    from automation.global_commands import get_global_command_executor
    executor = get_global_command_executor()
    return executor.execute_script_tool(
        name_or_id=req.tool_name,
        params_dict=req.parameters,
        args_list=req.args,
        stop_on_failure=req.stop_on_failure,
        default_delay_ms=req.default_delay_ms
    )


# --- Context Window System Routes ---

@app.get("/lab/context/status")
async def lab_context_status():
    """Retrieve overview of 3 context.md files, live feed events, and recent chats."""
    from core.context_window_system import get_context_window_manager
    mgr = get_context_window_manager()
    return mgr.get_context_files_overview()


@app.post("/lab/context/user_chat")
async def lab_context_user_chat(req: LabContextUserChatRequest):
    """Process a user chat message: creates new context.md with 7 mandatory sections and updates history files."""
    from core.context_window_system import get_context_window_manager
    mgr = get_context_window_manager()
    return mgr.handle_user_chat(req.message)


@app.post("/lab/context/ai_chat")
async def lab_context_ai_chat(req: LabContextAiChatRequest):
    """Process an AI response or toolcall (manual mimic or actual AI): executes tool or compacts context."""
    from core.context_window_system import get_context_window_manager
    mgr = get_context_window_manager()
    return mgr.handle_ai_response(req.response, is_manual=req.is_manual)


@app.post("/lab/context/ai_generate")
async def lab_context_ai_generate(req: LabContextAiGenerateRequest):
    """Auto-generates AI step from active context.md using configured LLM, then executes tool or delivers final response."""
    import time
    from core.context_window_system import get_context_window_manager
    mgr = get_context_window_manager()
    if not mgr.active_file.exists():
        mgr._init_files_if_needed()
    active_prompt = mgr.active_file.read_text(encoding="utf-8")

    start_t = time.time()
    ai_raw = await gemini.generate(
        prompt=active_prompt,
        system_instruction=req.system_instruction or mgr._get_system_instructions()
    )
    res = mgr.handle_ai_response(ai_raw, is_manual=False)
    res["raw_llm_output"] = ai_raw
    res["ai_duration"] = round(time.time() - start_t, 3)
    return res


@app.post("/lab/context/compact")
async def lab_context_compact():
    """Manually collapses all read tools to [readed] and grep/DOM snapshots to [viewed] in context.md."""
    from core.context_window_system import get_context_window_manager
    mgr = get_context_window_manager()
    compacted = mgr.compact_active_context_now()
    return {"status": "success", "compacted_context": compacted}


@app.post("/lab/context/reset")
async def lab_context_reset():
    """Wipes active session files and resets feed and 3 history files."""
    from core.context_window_system import get_context_window_manager
    mgr = get_context_window_manager()
    mgr.reset_context()
    return {"status": "success", "message": "Context window and 3 history files reset."}


@app.get("/lab/favorites/catalog")
async def lab_favorites_catalog():
    """Return available Tools, Automation Nodes, and Tool/Node Groups for Daily Favorites selection."""
    from core.tool_registry import TOOL_DEFINITIONS
    tools: list[dict[str, str]] = []
    tool_group_items: dict[str, list[str]] = {}
    for td in TOOL_DEFINITIONS:
        name = str(td.get("name") or "").strip()
        grp = str(td.get("group") or "core").strip()
        if name:
            if grp:
                tool_group_items.setdefault(grp, []).append(name)
            tools.append({
                "name": name,
                "kind": "tool",
                "group": grp,
                "description": str(td.get("description") or "")[:140],
            })

    nodes: list[dict[str, str]] = []
    node_group_items: dict[str, list[str]] = {}
    try:
        from automations.addon_registry import get_addon_registry
        reg = get_addon_registry()
        for n in reg.list_nodes():
            m = n.get("manifest") or {}
            nkind = str(n.get("kind") or m.get("kind") or "").strip()
            grp = str(m.get("category") or m.get("group") or "custom").strip()
            if nkind:
                if grp:
                    node_group_items.setdefault(grp, []).append(nkind)
                nodes.append({
                    "name": nkind,
                    "title": str(m.get("title") or nkind),
                    "kind": "node",
                    "group": grp,
                    "description": str(m.get("description") or "")[:140],
                })
    except Exception:
        pass

    groups: list[dict[str, Any]] = []
    for g in sorted(tool_group_items.keys()):
        items_g = tool_group_items[g]
        groups.append({
            "name": g,
            "source": "tool_group",
            "count": len(items_g),
            "items_preview": items_g[:5],
        })
    for g in sorted(node_group_items.keys()):
        items_g = node_group_items[g]
        if not any(x["name"] == g for x in groups):
            groups.append({
                "name": g,
                "source": "node_group",
                "count": len(items_g),
                "items_preview": items_g[:5],
            })
        else:
            for x in groups:
                if x["name"] == g:
                    merged_count = int(x.get("count") or 0) + len(items_g)
                    merged_prev = list(x.get("items_preview") or [])
                    for nm in items_g:
                        if len(merged_prev) >= 5:
                            break
                        if nm not in merged_prev:
                            merged_prev.append(nm)
                    x["count"] = merged_count
                    x["items_preview"] = merged_prev
                    break

    from core.platform_utils import get_sam_config_path
    cfg_file = get_sam_config_path()
    cur: dict[str, Any] = {}
    try:
        cur = json.loads(cfg_file.read_text(encoding="utf-8")) if cfg_file.exists() else {}
    except Exception:
        cur = {}
    return {
        "status": "ok",
        "tools": tools,
        "nodes": nodes,
        "groups": groups,
        "favoriteNodesTools": (cur.get("favoriteNodesTools") or [])[:15],
        "favoriteToolGroups": (cur.get("favoriteToolGroups") or [])[:5],
    }


@app.get("/api/files/search")
async def api_search_files(q: str = "", limit: int = 20):
    """Fast search for files & folders across common directories for @ mentions."""
    import os
    from pathlib import Path
    home = Path.home()
    search_dirs = [
        home / "Downloads",
        home / "Desktop",
        home / "Documents",
        Path(__file__).resolve().parent.parent,
        home,
    ]
    seen = set()
    results = []
    q_lower = q.lower().strip()

    for sdir in search_dirs:
        if not sdir.exists():
            continue
        try:
            for root, dirs, files in os.walk(sdir):
                dirs[:] = [
                    d for d in dirs
                    if not d.startswith(".")
                    and d not in ("node_modules", "venv", "__pycache__", "dist", "build", ".git")
                ]
                for d in dirs:
                    if not q_lower or q_lower in d.lower():
                        full_p = os.path.join(root, d)
                        if full_p not in seen:
                            seen.add(full_p)
                            results.append({"name": d, "path": full_p, "isDirectory": True})
                            if len(results) >= limit:
                                return {"status": "ok", "files": results}
                for f in files:
                    if not f.startswith(".") and (not q_lower or q_lower in f.lower()):
                        full_p = os.path.join(root, f)
                        if full_p not in seen:
                            seen.add(full_p)
                            sz = 0
                            try:
                                sz = os.path.getsize(full_p)
                            except Exception:
                                pass
                            results.append({"name": f, "path": full_p, "isDirectory": False, "size": sz})
                            if len(results) >= limit:
                                return {"status": "ok", "files": results}
                rel = os.path.relpath(root, sdir)
                if rel != "." and rel.count(os.sep) >= 2:
                    dirs.clear()
        except Exception:
            pass

    return {"status": "ok", "files": results}


def _is_blocked_artifact_path(target: Path) -> bool:
    name_l = target.name.lower()
    blocked_names = {
        ".sam-config.json",
        ".env",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "credentials.json",
        "token.json",
    }
    if (
        name_l in blocked_names
        or name_l.startswith(".env.")
        or name_l.endswith((".pem", ".key"))
    ):
        return True
    blocked_parts = {".ssh", ".gnupg", ".aws", "trigger_secrets", "wa_auth", "auth_vault"}
    return any(part in blocked_parts for part in target.parts)


def _allowed_artifact_roots() -> list[Path]:
    import tempfile
    roots = [
        get_sam_workspace_dir().resolve(),
        (Path.home() / "sam_workspace").resolve(),
        (Path.home() / ".sam").resolve(),
        Path.home().resolve(),
        Path(tempfile.gettempdir()).resolve(),
        Path("/tmp").resolve(),
    ]
    uniq: list[Path] = []
    for r in roots:
        if r not in uniq:
            uniq.append(r)
    return uniq


def _encode_dir_token(folder: Path) -> str:
    import base64
    raw = str(folder.resolve()).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_dir_token(token: str) -> Path:
    import base64
    padded = str(token or "").strip()
    if not padded:
        raise HTTPException(status_code=400, detail="Missing asset directory token")
    padded += "=" * ((4 - (len(padded) % 4)) % 4)
    try:
        folder_str = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid asset directory token")
    folder = Path(folder_str).expanduser().resolve()
    if _is_blocked_artifact_path(folder):
        raise HTTPException(status_code=403, detail="Access denied")
    if not any(folder == r or r in folder.parents for r in _allowed_artifact_roots()):
        raise HTTPException(status_code=403, detail="Directory outside allowed workspace roots")
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=404, detail="Asset directory not found")
    return folder


def _resolve_safe_artifact_path(raw_path: str) -> Path:
    """Resolve user-created workspace/artifact path while blocking sensitive config/system files."""
    import re
    import urllib.parse

    clean = str(raw_path or "").strip()
    if re.match(r"^file:///[A-Za-z]:", clean):
        clean = clean[8:]
    elif clean.startswith("file://localhost/"):
        clean = clean[16:]
    elif clean.startswith("file://"):
        clean = clean[7:]
    clean = urllib.parse.unquote(clean)
    if not clean:
        raise HTTPException(status_code=400, detail="Missing file path")

    target = Path(clean).expanduser().resolve()
    if _is_blocked_artifact_path(target):
        raise HTTPException(status_code=403, detail="Access denied")

    if not any(target == r or r in target.parents for r in _allowed_artifact_roots()):
        raise HTTPException(status_code=403, detail="Path outside allowed workspace directories")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {target.name}")
    return target


def _serve_artifact_response(request: Request, target: Path):
    import mimetypes

    ext = target.suffix.lower()
    mime_overrides = {
        ".html": "text/html; charset=utf-8",
        ".htm": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".mjs": "application/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
        ".md": "text/markdown; charset=utf-8",
        ".ts": "text/plain; charset=utf-8",
        ".tsx": "text/plain; charset=utf-8",
        ".py": "text/plain; charset=utf-8",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".pdf": "application/pdf",
        ".woff2": "font/woff2",
        ".woff": "font/woff",
        ".ttf": "font/ttf",
    }
    mime_type = mime_overrides.get(ext)
    if not mime_type:
        guessed, _ = mimetypes.guess_type(str(target))
        mime_type = guessed or "application/octet-stream"

    file_size = target.stat().st_size
    range_header = request.headers.get("range")
    if range_header and range_header.startswith("bytes="):
        byte_spec = range_header[6:].split(",")[0].strip()
        parts = byte_spec.split("-")
        start = int(parts[0]) if parts[0] else 0
        end = int(parts[1]) if len(parts) > 1 and parts[1] else file_size - 1
        start = max(0, min(start, max(0, file_size - 1)))
        end = max(start, min(end, max(0, file_size - 1)))
        chunk_len = (end - start) + 1

        def _iter_range():
            with open(target, "rb") as f:
                f.seek(start)
                remaining = chunk_len
                while remaining > 0:
                    buf = f.read(min(65536, remaining))
                    if not buf:
                        break
                    remaining -= len(buf)
                    yield buf

        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_len),
        }
        return StreamingResponse(_iter_range(), status_code=206, media_type=mime_type, headers=headers)

    return FileResponse(
        str(target),
        media_type=mime_type,
        headers={
            "Accept-Ranges": "bytes",
            "Content-Disposition": "inline",
        },
    )


@app.get("/workspace/file")
async def serve_workspace_file(request: Request, path: str):
    """Serve workspace artifact binary/text cleanly with HTTP Range support for video/audio seeking."""
    target = _resolve_safe_artifact_path(path)
    return _serve_artifact_response(request, target)


@app.get("/workspace/asset/{dir_token}/{subpath:path}")
async def serve_workspace_asset(request: Request, dir_token: str, subpath: str):
    """Serve HTML & relative local assets (CSS/JS/images/fonts) cleanly from a verified parent folder."""
    import urllib.parse

    base_dir = _decode_dir_token(dir_token)
    clean_sub = urllib.parse.unquote(subpath or "").lstrip("/\\")
    if not clean_sub:
        raise HTTPException(status_code=400, detail="Missing asset subpath")
    candidate = (base_dir / clean_sub).resolve()
    if candidate != base_dir and base_dir not in candidate.parents:
        raise HTTPException(status_code=403, detail="Asset path traversal blocked")
    target = _resolve_safe_artifact_path(str(candidate))
    return _serve_artifact_response(request, target)


@app.post("/workspace/preview-inline")
async def preview_inline_html(request: Request):
    """Save an inline HTML code snippet to ~/.sam/media_cache/html_previews/ for live ArtifactViewerPanel rendering."""
    import hashlib
    import re
    import urllib.parse

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")
    html_code = str(body.get("html") or "")
    if not html_code.strip():
        raise HTTPException(status_code=400, detail="Missing HTML content")
    raw_name = str(body.get("name") or "snippet.html").strip()
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(raw_name).stem).strip("_") or "snippet"
    digest = hashlib.sha256(html_code.encode("utf-8")).hexdigest()[:10]
    out_dir = Path.home() / ".sam" / "media_cache" / "html_previews"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = (out_dir / f"{safe_stem}_{digest}.html").resolve()
    target.write_text(html_code, encoding="utf-8")

    base_url = str(request.base_url).rstrip("/")
    quoted_path = urllib.parse.quote(str(target), safe="")
    dir_token = _encode_dir_token(target.parent)
    quoted_name = urllib.parse.quote(target.name, safe="")
    return {
        "status": "ok",
        "path": str(target),
        "name": target.name,
        "kind": "html",
        "file_url": f"{base_url}/workspace/file?path={quoted_path}",
        "preview_url": f"{base_url}/workspace/asset/{dir_token}/{quoted_name}",
    }


@app.get("/workspace/preview")
async def preview_workspace_artifact(
    request: Request,
    path: str,
    offset: int = 0,
    limit: int = 200,
):
    """Return structured preview data for PDF, Excel/CSV (paginated), Word, PowerPoint, Code, HTML, and Media."""
    import csv
    import urllib.parse

    eff_offset = max(0, int(offset or 0))
    eff_limit = max(10, min(500, int(limit or 200)))

    target = _resolve_safe_artifact_path(path)
    ext = target.suffix.lower()
    stat = target.stat()
    base_url = str(request.base_url).rstrip("/")
    quoted_path = urllib.parse.quote(str(target), safe="")
    dir_token = _encode_dir_token(target.parent)
    quoted_name = urllib.parse.quote(target.name, safe="")
    base_meta = {
        "status": "ok",
        "path": str(target),
        "name": target.name,
        "ext": ext,
        "size_bytes": stat.st_size,
        "file_url": f"{base_url}/workspace/file?path={quoted_path}",
        "preview_url": f"{base_url}/workspace/asset/{dir_token}/{quoted_name}",
        "offset": eff_offset,
        "limit": eff_limit,
    }

    try:
        if ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(str(target), data_only=True, read_only=True)
            sheets = []
            for sname in wb.sheetnames[:16]:
                ws = wb[sname]
                headers: list[str] = []
                body: list[list[str]] = []
                data_idx = 0
                total_rows = 0
                for idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if idx == 0:
                        headers = ["" if v is None else str(v) for v in row[:40]]
                        continue
                    total_rows += 1
                    if data_idx >= eff_offset and len(body) < eff_limit:
                        body.append(["" if v is None else str(v) for v in row[:40]])
                    data_idx += 1
                    if total_rows >= 50000 and len(body) >= eff_limit:
                        break
                sheets.append({
                    "name": sname,
                    "headers": headers,
                    "rows": body,
                    "total_rows": total_rows,
                    "has_more": (eff_offset + len(body)) < total_rows,
                })
            wb.close()
            return {**base_meta, "kind": "spreadsheet", "sheets": sheets}

        if ext in (".csv", ".tsv"):
            delim = "\t" if ext == ".tsv" else ","
            headers = []
            body = []
            total_rows = 0
            with open(target, "r", encoding="utf-8-sig", errors="replace", newline="") as cf:
                reader = csv.reader(cf, delimiter=delim)
                for idx, row in enumerate(reader):
                    if idx == 0:
                        headers = row[:40]
                        continue
                    total_rows += 1
                    if (idx - 1) >= eff_offset and len(body) < eff_limit:
                        body.append(row[:40])
            return {
                **base_meta,
                "kind": "spreadsheet",
                "sheets": [{
                    "name": target.name,
                    "headers": headers,
                    "rows": body,
                    "total_rows": total_rows,
                    "has_more": (eff_offset + len(body)) < total_rows,
                }],
            }

        if ext == ".docx":
            import docx
            doc = docx.Document(str(target))
            blocks = []
            for p in doc.paragraphs:
                txt = p.text.strip()
                if txt:
                    style_name = getattr(p.style, "name", "") or ""
                    blocks.append({"type": "heading" if "Heading" in style_name else "paragraph", "style": style_name, "text": txt})
            tables = []
            for tbl in doc.tables[:15]:
                t_rows = [[cell.text.strip() for cell in row.cells[:20]] for row in tbl.rows[:100]]
                if t_rows:
                    tables.append(t_rows)
            return {**base_meta, "kind": "docx", "blocks": blocks[:400], "tables": tables}

        if ext == ".pptx":
            from pptx import Presentation
            prs = Presentation(str(target))
            slides = []
            for idx, slide in enumerate(prs.slides, 1):
                texts = []
                for shape in slide.shapes:
                    if hasattr(shape, "text") and str(shape.text or "").strip():
                        texts.append(str(shape.text).strip())
                notes = ""
                try:
                    if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                        notes = slide.notes_slide.notes_text_frame.text.strip()
                except Exception:
                    pass
                slides.append({"slide_num": idx, "texts": texts, "notes": notes})
            return {**base_meta, "kind": "pptx", "slides": slides}

        if ext == ".pdf":
            pages = []
            total_pages = 0
            try:
                try:
                    import fitz
                    doc = fitz.open(str(target))
                    total_pages = doc.page_count
                    for idx in range(min(total_pages, 60)):
                        pages.append({"page": idx + 1, "text": (doc.load_page(idx).get_text("text") or "").strip()})
                    doc.close()
                except Exception:
                    from pypdf import PdfReader
                    reader = PdfReader(str(target))
                    total_pages = len(reader.pages)
                    for idx, page in enumerate(reader.pages[:60], 1):
                        pages.append({"page": idx, "text": (page.extract_text() or "").strip()})
            except Exception as pdf_err:
                pages = [{"page": 1, "text": f"(Text extraction unavailable: {pdf_err})"}]
            return {**base_meta, "kind": "pdf", "total_pages": total_pages, "pages": pages}

        if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"):
            svg_text = target.read_text(encoding="utf-8", errors="replace") if ext == ".svg" else ""
            return {**base_meta, "kind": "image", "content": svg_text}

        if ext in (".mp4", ".webm", ".mov", ".mkv"):
            return {**base_meta, "kind": "video"}

        if ext in (".mp3", ".wav", ".ogg", ".m4a", ".flac"):
            return {**base_meta, "kind": "audio"}

        content = target.read_text(encoding="utf-8", errors="replace")
        if len(content) > 250_000:
            content = content[:250_000] + "\n... (truncated at 250KB for preview)"
        kind = "html" if ext in (".html", ".htm") else ("markdown" if ext == ".md" else "code")
        return {**base_meta, "kind": kind, "content": content}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Preview failed: {str(e)}")


@app.get("/health")
async def health():
    return {"status": "ok", "version": "9.1.0"}


# --- Gemini 3.8 Live WebSocket Bridge ---
_live_bridge: Optional[Any] = None

def get_live_bridge():
    global _live_bridge
    if _live_bridge is None:
        from core.gemini_live_bridge import GeminiLiveBridge
        _live_bridge = GeminiLiveBridge(orchestrator=orchestrator)
    elif getattr(_live_bridge, "orchestrator", None) is None:
        _live_bridge.set_orchestrator(orchestrator)
    return _live_bridge


@app.websocket("/live/ws")
async def live_websocket_endpoint(websocket: WebSocket):
    bridge = get_live_bridge()
    await bridge.handle_websocket_session(websocket)


# --- Live Voice Config, Real-Time Events, Notepad Window & Editable Plans ---

class NotepadActionRequest(BaseModel):
    action: str = "open"
    file_name: Optional[str] = None
    title: Optional[str] = None
    content: Optional[str] = None
    line_number: Optional[int] = None
    end_line: Optional[int] = None
    headers: Optional[list[str]] = None
    rows: Optional[list[list[Any]]] = None
    graph_kind: Optional[str] = None
    mermaid_code: Optional[str] = None
    labels: Optional[list[str]] = None
    values: Optional[list[float]] = None
    listen_and_note: Optional[bool] = None


class PlanSaveRequest(BaseModel):
    title: str = "Implementation Plan"
    steps_json: Any = []
    target_files: Any = []
    plan_id: Optional[str] = None
    status: str = "draft"
    source: str = "ui"


class PlanUpdateRequest(BaseModel):
    title: Optional[str] = None
    steps_json: Optional[Any] = None
    target_files: Optional[Any] = None
    operation: Optional[str] = None
    step_index: Optional[int] = None
    step_text: Optional[str] = None
    status: Optional[str] = None
    step_status: Optional[str] = None
    feedback: Optional[str] = None
    dismissed: Optional[bool] = None
    source: str = "ui"


class PlanRespondRequest(BaseModel):
    approved: bool = True
    feedback: str = ""
    title: Optional[str] = None
    steps_json: Optional[Any] = None
    target_files: Optional[Any] = None
    source: str = "ui"


class WakeWordCheckRequest(BaseModel):
    audio_b64: str
    mime_type: str = "audio/wav"
    phrases: list[str] = ["wake up sam", "hey sam"]


@app.get("/live/config")
async def get_live_runtime_config():
    from core.gemini_live_bridge import get_live_config
    cfg = get_live_config()
    return {
        "status": "ok",
        "configured": bool(cfg.get("api_key")),
        "key_label": cfg.get("key_label", ""),
        "raw_model": cfg.get("raw_model", "gemini-3.8-live"),
        "model": cfg.get("model", "gemini-3.8-live"),
        "transport": cfg.get("transport", "websocket"),
        "candidate_models": cfg.get("candidate_models", []),
        "voice": cfg.get("voice", "Aoede"),
        "vision_enabled": cfg.get("vision_enabled", True),
        "wake_word_enabled": cfg.get("wake_word_enabled", True),
        "wake_word_phrases": cfg.get("wake_word_phrases", ["wake up sam", "hey sam"]),
        "wake_word_sensitivity": cfg.get("wake_word_sensitivity", 65),
    }


# --- WebRTC Live Interactions API (gemini-live-1 & gemini-live-duplex-1) ---

class WebRTCSessionRequest(BaseModel):
    model: Optional[str] = None


class WebRTCOfferRequest(BaseModel):
    interaction_id: str
    auth_token: str
    offer_sdp: str


class WebRTCToolRequest(BaseModel):
    name: str
    args: dict[str, Any] = {}
    id: str = ""


class WebRTCTurnRequest(BaseModel):
    user_text: str = ""
    model_text: str = ""


class WebRTCCloseRequest(BaseModel):
    interaction_id: str = ""


@app.post("/live/webrtc/session")
async def create_live_webrtc_session(req: WebRTCSessionRequest = WebRTCSessionRequest()):
    bridge = get_live_bridge()
    try:
        return await bridge.create_webrtc_session(requested_model=req.model)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/live/webrtc/offer")
async def exchange_live_webrtc_offer(req: WebRTCOfferRequest):
    bridge = get_live_bridge()
    try:
        return await bridge.exchange_webrtc_offer(
            interaction_id=req.interaction_id,
            auth_token=req.auth_token,
            offer_sdp=req.offer_sdp,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/live/webrtc/tool")
async def execute_live_webrtc_tool(req: WebRTCToolRequest):
    bridge = get_live_bridge()
    return await bridge.execute_webrtc_tool(
        call_name=req.name,
        call_args=req.args,
        call_id=req.id,
    )


@app.post("/live/webrtc/turn")
async def record_live_webrtc_turn(req: WebRTCTurnRequest):
    bridge = get_live_bridge()
    bridge.record_webrtc_turn(user_text=req.user_text, model_text=req.model_text)
    return {"status": "ok"}


@app.post("/live/webrtc/close")
async def close_live_webrtc_session(req: WebRTCCloseRequest = WebRTCCloseRequest()):
    bridge = get_live_bridge()
    bridge.close_webrtc_session(interaction_id=req.interaction_id)
    return {"status": "ok"}


# --- Computer Use: vercel-labs/agent-desktop status & installer ---

class AgentDesktopInstallRequest(BaseModel):
    method: str = "auto"
    target_os: str = "auto"


@app.get("/api/agent-desktop/status")
async def get_agent_desktop_status_endpoint(refresh: bool = False):
    from core.agent_desktop import get_agent_desktop_status
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, get_agent_desktop_status, refresh)


@app.post("/api/agent-desktop/install")
async def install_agent_desktop_endpoint(req: AgentDesktopInstallRequest = AgentDesktopInstallRequest()):
    from core.agent_desktop import install_agent_desktop
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, install_agent_desktop, req.method, req.target_os)
    return res


@app.get("/live/events")
async def live_events_sse(request: Request):
    """SSE broadcast channel syncing Notepad Window, Implementation Plans & Automations Canvas."""
    from core.live_notepad import get_live_event_hub

    hub = get_live_event_hub()
    q = hub.subscribe()

    async def gen():
        try:
            yield {"event": "ready", "data": json.dumps({"type": "ready", "timestamp": time.time()})}
            while True:
                if await request.is_disconnected():
                    break
                try:
                    evt = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield {"event": evt.get("type", "message"), "data": json.dumps(evt, default=str)}
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": json.dumps({"type": "ping", "timestamp": time.time()})}
        finally:
            hub.unsubscribe(q)

    return EventSourceResponse(gen())


@app.post("/live/context")
async def update_live_ui_context(payload: dict[str, Any]):
    from core.live_notepad import get_ui_context_tracker
    snap = get_ui_context_tracker().update(payload)
    return {"status": "ok", "ui_context": snap}


def match_wake_phrase_transcript(
    raw_transcript: str, phrases: list[str] | None = None
) -> tuple[str, str]:
    """Normalize wake-word transcript (stripping punctuation) and return (matched_phrase, normalized_transcript)."""
    import re as _re

    norm_transcript = _re.sub(
        r"\s+", " ", _re.sub(r"[^a-z0-9\s]", " ", (raw_transcript or "").strip().lower())
    ).strip()
    if not norm_transcript:
        return "", ""
    words = set(norm_transcript.split())
    base_phrases = list(phrases or ["wake up sam", "hey sam"])
    extra_variants = ["wakeup sam", "wake up some", "sam wake up", "hey some", "ok sam", "okay sam"]
    for ph in [*base_phrases, *extra_variants]:
        clean_ph = _re.sub(r"\s+", " ", _re.sub(r"[^a-z0-9\s]", " ", str(ph).strip().lower())).strip()
        if clean_ph and clean_ph in norm_transcript:
            return clean_ph, norm_transcript
    if ("sam" in words or "some" in words) and any(
        w in words for w in ("wake", "wakeup", "hey", "hello", "start", "listen", "hi", "ok", "okay")
    ):
        return "wake up sam", norm_transcript
    return "", norm_transcript


@app.post("/live/wakeword/check")
async def check_wake_word_audio(req: WakeWordCheckRequest):
    """Lightweight fallback wake-phrase recognizer when Chromium Web Speech API is unavailable."""
    import base64
    from core.gemini_live_bridge import get_live_config
    from google import genai
    from google.genai import types

    if not req.audio_b64:
        return {"status": "ok", "woken": False, "transcript": ""}

    cfg = get_live_config()
    api_key = cfg.get("api_key", "")
    if not api_key:
        return {"status": "ok", "woken": False, "transcript": "", "reason": "no_api_key"}

    try:
        raw_audio = base64.b64decode(req.audio_b64)
        client = genai.Client(api_key=api_key)
        phrase_list = ", ".join(f'"{p}"' for p in (req.phrases or ["wake up sam", "hey sam"]))
        prompt = (
            f"Listen briefly to this short audio clip. Transcribe ONLY what was spoken verbatim in lowercase plain text "
            f"(no extra commentary). Especially notice if the speaker said any of: {phrase_list}."
        )
        resp = await client.aio.models.generate_content(
            model="gemini-2.5-flash",
            contents=[
                types.Part.from_bytes(data=raw_audio, mime_type=req.mime_type),
                prompt,
            ],
            config=types.GenerateContentConfig(temperature=0.0, max_output_tokens=40),
        )
        raw_transcript = (resp.text or "").strip().lower()
        matched, norm_transcript = match_wake_phrase_transcript(raw_transcript, req.phrases)
        return {
            "status": "ok",
            "woken": bool(matched),
            "phrase_matched": matched,
            "matched_phrase": matched,
            "transcript": norm_transcript or raw_transcript,
        }
    except Exception as e:
        return {"status": "error", "woken": False, "transcript": "", "error": str(e)}


@app.get("/notepad/state")
async def get_live_notepad_state():
    from core.live_notepad import get_live_notepad_manager
    return {"status": "ok", **get_live_notepad_manager().get_state()}


@app.post("/notepad/action")
async def perform_live_notepad_action(req: NotepadActionRequest):
    from core.live_notepad import get_live_notepad_manager

    mgr = get_live_notepad_manager()
    act = (req.action or "open").strip().lower()
    if act == "open":
        snap = mgr.open_note(file_name=req.file_name, title=req.title, listen_and_note=req.listen_and_note)
    elif act == "load_note":
        if not req.file_name:
            raise HTTPException(status_code=400, detail="file_name required")
        snap = mgr.load_note(req.file_name)
    elif act == "set_listen_and_note":
        enabled = True if req.listen_and_note is None else bool(req.listen_and_note)
        snap = mgr.set_listen_and_note(enabled, file_name=req.file_name)
    elif act == "append":
        snap = mgr.append_text(req.content or "", file_name=req.file_name)
    elif act == "replace_line":
        if req.line_number is None:
            raise HTTPException(status_code=400, detail="line_number required")
        snap = mgr.replace_line(req.line_number, req.content or "", file_name=req.file_name)
    elif act == "edit_lines":
        if req.line_number is None:
            raise HTTPException(status_code=400, detail="line_number required")
        snap = mgr.edit_lines(req.line_number, req.end_line, req.content or "", file_name=req.file_name)
    elif act == "insert_table":
        snap = mgr.insert_table(headers=req.headers or [], rows=req.rows or [], title=req.title, file_name=req.file_name)
    elif act == "insert_graph":
        snap = mgr.insert_graph(
            kind=req.graph_kind or "bar",
            title=req.title or "Chart",
            mermaid_code=req.mermaid_code,
            labels=req.labels,
            values=req.values,
            file_name=req.file_name,
        )
    elif act == "write_html":
        snap = mgr.write_html(req.content or "", file_name=req.file_name, title=req.title)
    elif act == "set_content":
        snap = mgr.set_content(req.content or "", file_name=req.file_name)
    elif act == "clear":
        snap = mgr.clear_note(file_name=req.file_name)
    elif act == "delete_note":
        if not req.file_name:
            raise HTTPException(status_code=400, detail="file_name required")
        snap = mgr.delete_note(req.file_name)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported notepad action '{act}'")

    return {"status": "ok", **snap}


@app.get("/plans")
async def list_implementation_plans(chat_id: str | None = None):
    from core.live_notepad import get_implementation_plan_manager
    mgr = get_implementation_plan_manager()
    return {
        "status": "ok",
        "plans": mgr.list_plans(chat_id=chat_id),
        "active_plan": mgr.get_plan(chat_id=chat_id),
    }


@app.post("/plans")
async def save_implementation_plan_endpoint(req: PlanSaveRequest):
    from core.live_notepad import get_implementation_plan_manager
    plan = get_implementation_plan_manager().save_plan(
        title=req.title,
        steps_json=req.steps_json,
        target_files=req.target_files,
        plan_id=req.plan_id,
        status=req.status,
        source=req.source,
    )
    return {"status": "ok", "plan": plan}


@app.put("/plans/{plan_id}")
async def update_implementation_plan_endpoint(plan_id: str, req: PlanUpdateRequest):
    from core.live_notepad import get_implementation_plan_manager
    mgr = get_implementation_plan_manager()
    was_waiting = mgr.has_pending_approval(plan_id)
    try:
        plan = mgr.update_plan(
            plan_id=plan_id,
            title=req.title,
            steps_json=req.steps_json,
            target_files=req.target_files,
            operation=req.operation,
            step_index=req.step_index,
            step_text=req.step_text,
            status=req.status,
            step_status=req.step_status,
            feedback=req.feedback,
            dismissed=req.dismissed,
            source=req.source,
        )
        return {"status": "ok", "plan": plan, "resumed_in_turn": was_waiting}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/plans/{plan_id}/respond")
async def respond_implementation_plan_endpoint(plan_id: str, req: PlanRespondRequest):
    from core.live_notepad import get_implementation_plan_manager
    mgr = get_implementation_plan_manager()
    was_waiting = mgr.has_pending_approval(plan_id)
    try:
        plan = mgr.update_plan(
            plan_id=plan_id,
            title=req.title,
            steps_json=req.steps_json,
            target_files=req.target_files,
            operation="approve" if req.approved else "reject",
            feedback=req.feedback,
            source=req.source,
        )
        return {"status": "ok", "plan": plan, "resumed_in_turn": was_waiting}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.delete("/plans/{plan_id}")
async def delete_implementation_plan_endpoint(plan_id: str):
    from core.live_notepad import get_implementation_plan_manager
    deleted = get_implementation_plan_manager().delete_plan(plan_id)
    return {"status": "ok" if deleted else "not_found", "deleted": deleted}


# --- SamTools Extension & Connected Tools Control Endpoints ---

class SamToolsActionRequest(BaseModel):
    action: str
    payload: dict[str, Any] = {}
    timeout: float = 15.0


class LabToolExecuteRequest(BaseModel):
    command: str


@app.get("/lab/samtools/status")
def get_samtools_status():
    try:
        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge(7331)
        return bridge.get_status()
    except Exception as e:
        return {"running": False, "connected": False, "error": str(e), "port": 7331}


@app.post("/lab/samtools/connect")
def connect_samtools_bridge():
    try:
        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge(7331)
        if not bridge._is_running:
            bridge.start()
        return {"status": "ok", "bridge_status": bridge.get_status()}
    except Exception as e:
        return {"status": "error", "error": str(e)}


@app.post("/lab/samtools/action")
def execute_samtools_action(req: SamToolsActionRequest):
    try:
        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge(7331)
        if not bridge.is_connected:
            return {
                "status": "failed",
                "remarks": "SamTools extension is not connected on ws://localhost:7331. Please launch Chrome with the SamTools extension.",
            }
        res = bridge.call_action_sync(req.action, req.payload, timeout=req.timeout)
        return res
    except Exception as e:
        return {"status": "failed", "remarks": f"Error executing SamTools action: {e}"}


@app.post("/lab/samtools/launch-chrome")
def launch_chrome_with_samtools():
    from automations.store import get_sam_app_home, get_samtools_extension_dir
    from automation.chrome_connector import find_chrome_executable
    from core.platform_utils import subprocess_kwargs

    ext_path = get_samtools_extension_dir()
    if not ext_path.exists():
        return {"status": "failed", "remarks": f"Extension directory not found at {ext_path}"}
    try:
        import subprocess
        chrome_bin = find_chrome_executable()
        cmd = [chrome_bin, f"--load-extension={str(ext_path)}"]
        app_home = get_sam_app_home()
        if app_home is not None:
            prof_dir = app_home / "chrome-profile"
            prof_dir.mkdir(parents=True, exist_ok=True)
            cmd.append(f"--user-data-dir={str(prof_dir)}")
        cmd.append("about:blank")
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **subprocess_kwargs(detached=True),
        )
        return {
            "status": "success",
            "remarks": f"Chrome launched with SamTools extension from {ext_path} (PID: {proc.pid})",
            "pid": proc.pid,
            "extension_dir": str(ext_path),
        }
    except Exception as e:
        return {"status": "failed", "remarks": f"Failed to launch Chrome: {e}"}


@app.get("/lab/tools/connected")
def get_connected_tools():
    try:
        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge(7331)
        sam_status = bridge.get_status()
    except Exception as e:
        sam_status = {"running": False, "connected": False, "port": 7331, "error": str(e)}

    return {
        "samtools": {
            "name": "SamTools Chrome Extension",
            "port": 7331,
            "connected": sam_status.get("connected", False),
            "running": sam_status.get("running", False),
            "agent": sam_status.get("agent", "SamTools"),
            "version": sam_status.get("version", "1.0.0"),
            "capabilities": sam_status.get("capabilities", []),
            "client_remote": sam_status.get("client_remote"),
            "connected_at": sam_status.get("connected_at"),
            "tools": [
                {"name": "browser_openurl", "description": "Open URL in Chrome tab", "usage": "browser_openurl [url]"},
                {"name": "get_page_context", "description": "Get current page DOM snapshot, title, inputs", "usage": "get_page_context []"},
                {"name": "scan_dom_elements", "description": "Scan interactive DOM elements", "usage": "scan_dom_elements [selector]"},
                {"name": "scan_page_text", "description": "Extract full page readable text", "usage": "scan_page_text []"},
                {"name": "execute_dom_action", "description": "Execute click/fill/hover on DOM element", "usage": "execute_dom_action [action, element_id, value]"},
                {"name": "browser_click", "description": "Click element by element_id", "usage": "browser_click [element_id]"},
                {"name": "browser_fill", "description": "Fill input with text", "usage": "browser_fill [element_id, text]"},
                {"name": "get_api_requests", "description": "Fetch captured network requests", "usage": "get_api_requests [limit]"},
                {"name": "get_api_request_details", "description": "Get request/response headers & body", "usage": "get_api_request_details [request_id]"},
                {"name": "send_api_request", "description": "Dispatch API request from page origin", "usage": "send_api_request [method, url, headers, body]"},
                {"name": "get_console_logs", "description": "Inspect JavaScript console logs & errors", "usage": "get_console_logs [limit]"},
                {"name": "run_console_script", "description": "Execute JavaScript in console", "usage": "run_console_script [script]"},
                {"name": "scroll_page", "description": "Scroll page", "usage": "scroll_page [direction, amount]"},
                {"name": "capture_browser_screenshot", "description": "Capture browser tab screenshot", "usage": "capture_browser_screenshot []"},
                {"name": "close_tab", "description": "Close browser tab", "usage": "close_tab [tab_name]"},
                {"name": "reload_tab", "description": "Reload browser tab", "usage": "reload_tab [tab_name]"},
                {"name": "duplicate_tab", "description": "Duplicate browser tab", "usage": "duplicate_tab [tab_name]"},
            ]
        },
        "desktop": {
            "name": "Desktop Window Tools",
            "connected": True,
            "tools": [
                {"name": "open_app", "description": "Launch desktop application", "usage": "open_app [app_name]"},
                {"name": "get_open_windows", "description": "List all active desktop windows", "usage": "get_open_windows []"},
                {"name": "get_opened_windows", "description": "Alias for listing opened windows", "usage": "get_opened_windows []"},
                {"name": "focus_window", "description": "Focus window by title or class", "usage": "focus_window [window_title]"},
                {"name": "get_installed_app_name", "description": "Search installed applications", "usage": "get_installed_app_name [search_query]"}
            ]
        },
        "universal": {
            "name": "Universal Agent Tools",
            "connected": True,
            "tools": [
                {"name": "research", "description": "Google Gemini web research", "usage": "research [query]"},
                {"name": "ask_user", "description": "Ask user for confirmation or choices", "usage": "ask_user [question, options]"},
                {"name": "save_memory", "description": "Save fact directly into HippoGraph memory", "usage": "save_memory [text]"},
                {"name": "compact_context", "description": "Compact earlier context steps using Gemini model", "usage": "compact_context [preserve_steps]"}
            ]
        },
        "script_batch": {
            "name": "Script Terminal & Batch Automation (20 Tools)",
            "connected": True,
            "tools": [
                {"name": "run_script", "description": "Run Python script in isolated subprocess", "usage": "run_script [script]"},
                {"name": "save_script", "description": "Save reusable script tool", "usage": "save_script [name, script, parameters]"},
                {"name": "toolscript_run", "description": "Execute sequential tool chain", "usage": "toolscript_run [script, start_step]"},
                {"name": "batch_run_excel", "description": "High-throughput spreadsheet batch processor", "usage": "batch_run_excel [excel_path, mode, config_json]"},
                {"name": "explore_folder", "description": "List files and directories in folder", "usage": "explore_folder [folder_path, recursive]"},
                {"name": "find_file", "description": "Find files by pattern across directory", "usage": "find_file [folder_path, pattern]"},
                {"name": "grap_text", "description": "Fast regex/grep search across files", "usage": "grap_text [target_path, search_query]"},
                {"name": "read_file", "description": "Read file text and code", "usage": "read_file [file_path, max_lines]"},
                {"name": "read_pdf", "description": "Extract text and metadata from PDF", "usage": "read_pdf [pdf_path, pages]"},
                {"name": "create_pdf", "description": "Render HTML/CSS to PDF via WeasyPrint", "usage": "create_pdf [html_code, output_path]"},
                {"name": "read_xlsx", "description": "Read Excel/CSV tables via pandas", "usage": "read_xlsx [xlsx_path, sheet, rows]"},
                {"name": "write_xlsx", "description": "Modify or create Excel files via pandas", "usage": "write_xlsx [script]"},
                {"name": "read_pptx", "description": "Read PowerPoint slide presentation", "usage": "read_pptx [pptx_path, slides]"},
                {"name": "write_pptx", "description": "Create or edit PowerPoint presentation", "usage": "write_pptx [script]"},
                {"name": "edit_video", "description": "Video editing script via ffmpeg", "usage": "edit_video [file_path, script]"},
                {"name": "listen_file", "description": "Inspect and verify audio files", "usage": "listen_file [file_path]"},
                {"name": "web_research", "description": "DuckDuckGo web search query", "usage": "web_research [query]"},
                {"name": "write_code", "description": "Surgical find-and-replace code modifier", "usage": "write_code [file_path, old_text, new_text]"},
                {"name": "view_image", "description": "Inspect local image with multimodal AI", "usage": "view_image [file_path, prompt]"},
                {"name": "view_video", "description": "Inspect local video with timeline breakdown", "usage": "view_video [file_path, prompt]"}
            ]
        }
    }


@app.post("/lab/tools/execute")
def execute_lab_tool(req: LabToolExecuteRequest):
    try:
        from automation.global_commands import get_global_command_executor
        executor = get_global_command_executor()
        return executor.execute_raw_command(req.command)
    except Exception as e:
        return {"status": "failed", "remarks": f"Tool execution failed: {e}", "result": None}


from automations.routes import router as automations_router
app.include_router(automations_router)

from subagents.routes import router as subagents_router
app.include_router(subagents_router)

from channels.routes import router as channels_router
from channels.dispatcher import get_channel_dispatcher
get_channel_dispatcher().register_main_sam_orchestrator(orchestrator)
app.include_router(channels_router)


# ---------------------------------------------------------------------------
# Embedded Local Model (llama.cpp / GGUF + Hugging Face Downloader) Routes
# ---------------------------------------------------------------------------
class LocalRepoInspectRequest(BaseModel):
    repo_id: str
    hf_token: str | None = None
    model_type: str = "llm"


class LocalDownloadRequest(BaseModel):
    repo_id: str
    filename: str = ""
    model_type: str = "llm"  # "decision" | "llm" | "extractor"
    label: str = ""
    quant_hint: str = "Q4_K_M"
    hf_token: str | None = None


class LocalModelIdRequest(BaseModel):
    model_id: str
    keep_existing: bool | None = None


class LocalMultiLoadRequest(BaseModel):
    model_ids: list[str]
    enable_multi_mode: bool = True


class LocalUnloadRequest(BaseModel):
    model_id: str | None = None


class LocalRuntimeSettingsRequest(BaseModel):
    executionMode: str | None = None
    gpuLayers: int | None = None
    contextSize: int | None = None
    kvCacheType: str | None = None
    flashAttn: bool | None = None
    threads: int | None = None
    hfToken: str | None = None
    defaultDecisionModelId: str | None = None
    defaultLlmModelId: str | None = None
    defaultExtractorModelId: str | None = None
    multiModelEnabled: bool | None = None
    maxLoadedModels: int | None = None


@app.get("/local-models/status")
async def get_local_models_status():
    from core.local_gguf_engine import get_local_gguf_engine

    return {"status": "ok", **get_local_gguf_engine().get_status()}


@app.get("/local-models/catalog")
async def get_local_models_catalog():
    from core.local_gguf_engine import CURATED_CATALOG

    return {
        "status": "ok",
        "decision": [c for c in CURATED_CATALOG if c["model_type"] == "decision"],
        "llm": [c for c in CURATED_CATALOG if c["model_type"] == "llm"],
        "extractor": [c for c in CURATED_CATALOG if c["model_type"] == "extractor"],
    }


@app.post("/local-models/inspect-repo")
async def inspect_local_hf_repo(req: LocalRepoInspectRequest):
    from core.local_gguf_engine import get_local_gguf_engine

    try:
        res = await asyncio.to_thread(
            get_local_gguf_engine().inspect_hf_repo, req.repo_id, req.hf_token, req.model_type
        )
        return {"status": "ok", **res}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/local-models/download")
async def start_local_model_download(req: LocalDownloadRequest):
    from core.local_gguf_engine import get_local_gguf_engine

    try:
        job = get_local_gguf_engine().start_download(
            repo_id=req.repo_id,
            filename=req.filename,
            model_type=req.model_type,
            label=req.label,
            quant_hint=req.quant_hint,
            hf_token=req.hf_token,
        )
        return {"status": "ok", "download": job}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/local-models/downloads/{download_id}/cancel")
async def cancel_local_model_download(download_id: str):
    from core.local_gguf_engine import get_local_gguf_engine

    ok = get_local_gguf_engine().cancel_download(download_id)
    return {"status": "ok" if ok else "not_found", "cancelled": ok}


@app.post("/local-models/load")
async def load_local_model_endpoint(req: LocalModelIdRequest):
    from core.local_gguf_engine import get_local_gguf_engine

    try:
        eng = get_local_gguf_engine()
        entry = eng.get_model_entry(req.model_id)
        if entry and (entry.get("model_type") == "extractor" or entry.get("engine") == "gliner"):
            await asyncio.to_thread(eng.load_gliner_model, req.model_id, req.keep_existing)
        else:
            await asyncio.to_thread(eng.load_model, req.model_id, req.keep_existing)
        return {"status": "ok", **eng.get_status()}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/local-models/load-multiple")
async def load_multiple_local_models_endpoint(req: LocalMultiLoadRequest):
    from core.local_gguf_engine import get_local_gguf_engine

    try:
        eng = get_local_gguf_engine()
        res = await asyncio.to_thread(
            eng.load_multiple_models, req.model_ids, req.enable_multi_mode
        )
        return {"status": "ok", **res, **eng.get_status()}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/local-models/unload")
async def unload_local_model_endpoint(req: LocalUnloadRequest | None = Body(default=None)):
    from core.local_gguf_engine import get_local_gguf_engine

    eng = get_local_gguf_engine()
    target_id = str(req.model_id or "").strip() if req else ""
    if target_id:
        await asyncio.to_thread(eng.unload_single_model, target_id)
    else:
        await asyncio.to_thread(eng.unload_all)
    return {"status": "ok", **eng.get_status()}


@app.delete("/local-models/{model_id}")
async def delete_local_model_endpoint(model_id: str):
    from core.local_gguf_engine import get_local_gguf_engine

    deleted = get_local_gguf_engine().delete_model(model_id)
    return {"status": "ok" if deleted else "not_found", "deleted": deleted}


@app.post("/local-models/settings")
async def update_local_model_settings(req: LocalRuntimeSettingsRequest):
    from core.local_gguf_engine import get_local_gguf_engine

    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    cfg = get_local_gguf_engine().update_runtime_config(patch)
    return {"status": "ok", "runtime_config": cfg}


@app.get("/local-models/engine/status")
async def get_local_llama_engine_status(job_id: Optional[str] = None):
    from core.llama_runtime import get_runtime_installer
    from core.local_gguf_engine import get_local_gguf_engine

    eng = get_local_gguf_engine()
    return {
        "status": "ok",
        "job": get_runtime_installer().get_status(job_id=job_id),
        "hardware": eng.detect_hardware(),
    }


@app.post("/local-models/install-cuda-backend")
async def install_cuda_llama_backend(sync: bool = False):
    """Download and activate prebuilt NVIDIA CUDA llama.cpp runtime into ~/.sam/engines/llama_cpp/cuda."""
    from core.llama_runtime import get_runtime_installer
    from core.local_gguf_engine import get_local_gguf_engine

    eng = get_local_gguf_engine()
    hw = eng.detect_hardware()
    if not hw.get("has_nvidia_gpu"):
        return {
            "status": "skipped",
            "remarks": "No NVIDIA GPU detected on this machine; CPU backend is active.",
            "hardware": hw,
        }

    eng.unload_model()
    installer = get_runtime_installer()
    cuda_ver = str(hw.get("cuda_version") or "")
    if sync:
        try:
            meta = await asyncio.to_thread(installer.install_sync, "cuda", cuda_ver)
            return {
                "status": "ok",
                "installed": True,
                "runtime": meta,
                "hardware": eng.detect_hardware(),
                "restart_required": False,
            }
        except Exception as exc:
            return {
                "status": "failed",
                "error": str(exc),
                "hardware": eng.detect_hardware(),
            }

    job = installer.start_background_install(variant="cuda", driver_cuda_str=cuda_ver)
    return {
        "status": "ok",
        "started": True,
        "job": job,
        "hardware": hw,
        "restart_required": False,
    }


@app.post("/local-models/install-cpu-backend")
async def install_cpu_llama_backend(sync: bool = False):
    """Download and activate prebuilt CPU llama.cpp runtime into ~/.sam/engines/llama_cpp/cpu."""
    from core.llama_runtime import get_runtime_installer
    from core.local_gguf_engine import get_local_gguf_engine

    eng = get_local_gguf_engine()
    installer = get_runtime_installer()
    if sync:
        try:
            meta = await asyncio.to_thread(installer.install_sync, "cpu")
            return {
                "status": "ok",
                "installed": True,
                "runtime": meta,
                "hardware": eng.detect_hardware(),
                "restart_required": False,
            }
        except Exception as exc:
            return {
                "status": "failed",
                "error": str(exc),
                "hardware": eng.detect_hardware(),
            }
    job = installer.start_background_install(variant="cpu")
    return {
        "status": "ok",
        "started": True,
        "job": job,
        "hardware": eng.detect_hardware(),
        "restart_required": False,
    }


@app.get("/api/system-logs")
async def get_system_logs_endpoint(
    limit: int = 100,
    category: str = "all",
    level: str = "",
    q: str = "",
    include_details: bool = True,
):
    from core.system_logs import get_system_log_store
    return get_system_log_store().list_logs(
        limit=limit,
        category=category,
        level=level,
        search=q,
        include_details=include_details,
    )


@app.delete("/api/system-logs")
async def clear_system_logs_endpoint():
    from core.system_logs import get_system_log_store
    return get_system_log_store().clear()


@app.on_event("startup")
async def startup_event():
    print("[SAM] Core backend initialized.")
    try:
        from core.chat_sessions import get_active_chat_id, memorize_inactive_chat_sessions
        memorize_inactive_chat_sessions(exclude_chat_id=get_active_chat_id(), episodic_memory=episodic)
    except Exception as e:
        print(f"[SAM] Warning: Inactive chat-pair sweep error: {e}")
    try:
        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge(7331)
        bridge.start()
        print("[SAM] SamTools WebSocket Bridge started on ws://localhost:7331")
    except Exception as e:
        print(f"[SAM] Warning: Failed to start SamToolsBridge on startup: {e}")
    try:
        await get_channel_dispatcher().start_all()
        print("[SAM] Channels & Webhooks Dispatcher started.")
    except Exception as e:
        print(f"[SAM] Warning: Failed to start ChannelDispatcher: {e}")


@app.on_event("shutdown")
async def shutdown_event():
    try:
        from channels.tunnel import get_tunnel_manager
        await get_channel_dispatcher().stop_all()
        await get_tunnel_manager().stop()
    except Exception as e:
        print(f"[SAM] Warning: ChannelDispatcher shutdown error: {e}")
    try:
        from core.chat_sessions import memorize_inactive_chat_sessions
        memorize_inactive_chat_sessions(exclude_chat_id=None, episodic_memory=episodic)
    except Exception as e:
        print(f"[SAM] Warning: Shutdown chat-pair flush error: {e}")
    try:
        from core.llama_runtime import _cleanup_all_native_servers
        _cleanup_all_native_servers()
    except Exception as e:
        print(f"[SAM] Warning: Native llama-server shutdown error: {e}")


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="info")
