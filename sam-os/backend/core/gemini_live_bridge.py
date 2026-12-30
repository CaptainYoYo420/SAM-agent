from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from automation.global_commands import get_global_command_executor
from core.context_window_system import get_context_window_manager, get_detailed_timestamp
from core.live_notepad import (
    get_implementation_plan_manager,
    get_live_event_hub,
    get_live_notepad_manager,
    get_ui_context_tracker,
)
from core.tool_registry import get_tool_schemas, native_call_to_args_and_display

logger = logging.getLogger("gemini_live_bridge")


# Map user model choice to exact Google Live API model IDs
LIVE_MODEL_MAP = {
    # WebSocket (BidiGenerateContent) models
    "gemini-4-live": "gemini-4-live",
    "gemini-4.0-live": "gemini-4-live",
    "gemini-3.8-live": "gemini-3.8-live",
    "gemini-3.1-flash-live": "gemini-3.1-flash-live-preview",
    "gemini-3.1-flash": "gemini-3.1-flash-live-preview",
    "gemini-3.1-flash-live-preview": "gemini-3.1-flash-live-preview",
    "gemini-2.5-flash-live": "gemini-2.5-flash-native-audio-latest",
    "gemini-2.5-flash": "gemini-2.5-flash-native-audio-latest",
    "gemini-2.5-flash-native-audio-latest": "gemini-2.5-flash-native-audio-latest",
    # WebRTC (Live Interactions API / v1beta/interactions) models
    "gemini-live-1": "gemini-live-1",
    "gemini-1-live": "gemini-live-1",
    "gemini 1 live": "gemini-live-1",
    "gemini-live-duplex-1": "gemini-live-duplex-1",
    "gemini-duplex-1": "gemini-live-duplex-1",
    "gemini live duplex 1": "gemini-live-duplex-1",
}

WEBRTC_LIVE_MODELS = {
    "gemini-live-1",
    "gemini-live-duplex-1",
}

DEFAULT_WEBRTC_LIVE_MODEL_SEQUENCE = [
    "gemini-live-1",
    "gemini-live-duplex-1",
]

# WebSocket-only failover sequence (kept strictly separate from WebRTC models)
DEFAULT_LIVE_MODEL_SEQUENCE = [
    "gemini-4-live",
    "gemini-3.8-live",
    "gemini-3.1-flash-live-preview",
    "gemini-2.5-flash-native-audio-latest",
]


def is_webrtc_live_model(model: str) -> bool:
    """Returns True if the given model ID/alias uses the WebRTC Live Interactions API."""
    clean = str(model or "").strip().lower()
    resolved = LIVE_MODEL_MAP.get(clean, clean)
    return resolved in WEBRTC_LIVE_MODELS


def _load_sam_config_dict() -> dict[str, Any]:
    try:
        from core.platform_utils import get_sam_config_path
        cfg_file = get_sam_config_path()
    except Exception:
        cfg_file = Path.home() / ".sam-config.json"
    if cfg_file.exists():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def get_live_config() -> dict[str, Any]:
    """Resolves Gemini Live config from ~/.sam-config.json (including keyProfiles + activeKeyId) and env vars."""
    cur = _load_sam_config_dict()

    # Build ordered API key candidates:
    # 1. Explicit Gemini Live API key override
    # 2. Active Gemini key profile matching activeKeyId
    # 3. Remaining Gemini key profiles
    # 4. Flat geminiApiKey and env vars
    candidate_keys: List[Dict[str, str]] = []
    seen_keys: set[str] = set()

    def _add_key(raw_key: Any, label: str) -> None:
        k = str(raw_key or "").strip()
        if k and k not in seen_keys:
            seen_keys.add(k)
            candidate_keys.append({"api_key": k, "label": label})

    _add_key(cur.get("geminiLiveApiKey") or os.environ.get("GEMINI_LIVE_API_KEY"), "Gemini Live Override")

    active_kid = str(cur.get("activeKeyId") or cur.get("active_key_id") or "").strip()
    profiles = cur.get("keyProfiles") if isinstance(cur.get("keyProfiles"), list) else []

    if active_kid:
        for p in profiles:
            if isinstance(p, dict) and str(p.get("id", "")).strip() == active_kid:
                if str(p.get("provider", "gemini")).lower() == "gemini":
                    _add_key(p.get("apiKey"), str(p.get("label") or f"Profile {active_kid}"))

    for idx, p in enumerate(profiles, 1):
        if isinstance(p, dict) and str(p.get("provider", "gemini")).lower() == "gemini":
            _add_key(p.get("apiKey"), str(p.get("label") or f"Gemini Key #{idx}"))

    _add_key(cur.get("geminiApiKey"), "Primary Gemini Key")
    _add_key(os.environ.get("GEMINI_API_KEY"), "Env GEMINI_API_KEY")
    _add_key(os.environ.get("GOOGLE_API_KEY"), "Env GOOGLE_API_KEY")

    primary_key = candidate_keys[0]["api_key"] if candidate_keys else ""
    primary_key_label = candidate_keys[0]["label"] if candidate_keys else ""

    raw_model = (
        str(cur.get("geminiLiveModel") or os.environ.get("GEMINI_LIVE_MODEL") or "gemini-3.8-live")
    ).strip()
    resolved_model = LIVE_MODEL_MAP.get(raw_model.lower(), raw_model)
    transport = "webrtc" if is_webrtc_live_model(resolved_model) else "websocket"
    base_seq = DEFAULT_WEBRTC_LIVE_MODEL_SEQUENCE if transport == "webrtc" else DEFAULT_LIVE_MODEL_SEQUENCE

    candidate_models: List[str] = []
    for m in [resolved_model, *base_seq]:
        clean_m = LIVE_MODEL_MAP.get(m.lower(), m)
        if clean_m and clean_m not in candidate_models:
            candidate_models.append(clean_m)

    voice = str(
        cur.get("geminiLiveVoice")
        or os.environ.get("GEMINI_LIVE_VOICE")
        or "Aoede"
    ).strip()

    vision_enabled = bool(cur.get("geminiLiveVision", True))
    thinking_level = str(
        cur.get("geminiLiveThinkingLevel")
        or cur.get("gemini_live_thinking_level")
        or "minimal"
    ).strip().lower()
    if thinking_level not in ("minimal", "low", "medium", "high", "off", ""):
        thinking_level = "low"
    wake_word_enabled = bool(cur.get("wakeWordEnabled", True))
    raw_phrases = cur.get("wakeWordPhrases")
    if isinstance(raw_phrases, list) and raw_phrases:
        wake_word_phrases = [str(p).strip().lower() for p in raw_phrases if str(p).strip()]
    else:
        wake_word_phrases = ["wake up sam", "hey sam"]
    try:
        raw_sens = cur.get("wakeWordSensitivity", cur.get("wake_word_sensitivity", 65))
        wake_word_sensitivity = max(0, min(100, int(round(float(raw_sens)))))
    except (TypeError, ValueError):
        wake_word_sensitivity = 65

    return {
        "api_key": primary_key,
        "key_label": primary_key_label,
        "candidate_keys": candidate_keys,
        "raw_model": raw_model,
        "model": resolved_model,
        "transport": transport,
        "candidate_models": candidate_models,
        "voice": voice,
        "vision_enabled": vision_enabled,
        "thinking_level": thinking_level,
        "wake_word_enabled": wake_word_enabled,
        "wake_word_phrases": wake_word_phrases,
        "wake_word_sensitivity": wake_word_sensitivity,
    }


def _json_schema_to_genai_schema(spec: Dict[str, Any]) -> types.Schema:
    """Recursively translates JSON Schema dictionaries from tool_registry into google.genai.types.Schema."""
    if not isinstance(spec, dict):
        return types.Schema(type="STRING")

    raw_type = str(spec.get("type", "string")).strip().lower()
    type_map = {
        "object": "OBJECT",
        "string": "STRING",
        "integer": "INTEGER",
        "number": "NUMBER",
        "boolean": "BOOLEAN",
        "array": "ARRAY",
    }
    schema_type = type_map.get(raw_type, "STRING")
    desc = str(spec.get("description", "") or "").strip()

    kwargs: Dict[str, Any] = {"type": schema_type}
    if desc:
        kwargs["description"] = desc[:400]

    enum_vals = spec.get("enum")
    if isinstance(enum_vals, list) and enum_vals and schema_type == "STRING":
        kwargs["enum"] = [str(v) for v in enum_vals]

    if schema_type == "ARRAY":
        items = spec.get("items")
        kwargs["items"] = _json_schema_to_genai_schema(items if isinstance(items, dict) else {"type": "string"})
    elif schema_type == "OBJECT":
        props_raw = spec.get("properties")
        if isinstance(props_raw, dict) and len(props_raw) > 0:
            kwargs["properties"] = {
                str(k): _json_schema_to_genai_schema(v)
                for k, v in props_raw.items()
                if isinstance(v, dict)
            }
            req = spec.get("required")
            if isinstance(req, list) and req:
                valid_req = [str(r) for r in req if str(r) in kwargs["properties"]]
                if valid_req:
                    kwargs["required"] = valid_req

    return types.Schema(**kwargs)


# Tools excluded from Live function declarations:
# heavy multi-step coding, codebase inspection, office builders, subagent/node builders,
# and meta tools must route through Main SAM (`delegate_to_main_sam`) instead of Live audio.
_LIVE_EXCLUDED_TOOLS = {
    "activate_toolset",
    "save_samscript",
    "write_code",
    "write_xlsx",
    "write_docx",
    "write_pdf",
    "write_pptx",
    "batch_run_excel",
    "research_codebase",
    "grab_text",
    "delete_file",
    "create_or_update_node_addon",
    "generate_cli_nodes",
    "generate_api_nodes",
    "register_mcp_server_nodes",
    "install_node_dependency",
    "test_node_addon",
    "create_subagent",
    "update_subagent",
    "run_subagent",
    "post_team_message",
}

_COMPLEX_TERMINAL_PATTERNS = (
    r"\b(?:pip|pip3|uv\s+pip|conda|mamba)\s+install\b",
    r"\b(?:npm|pnpm|yarn|bun)\s+(?:install|add|i|build|create)\b",
    r"\b(?:apt|apt-get|dnf|yum|pacman|brew|cargo)\s+(?:install|upgrade|remove)\b",
    r"\bgit\s+clone\b",
    r"\bdocker\s+(?:build|compose)\b",
    r"\b(?:curl|wget)\b[^|]*\|\s*(?:sh|bash|zsh|python\d*)\b",
)


def is_complex_terminal_command(cmd: str) -> bool:
    """Returns True if a shell command is a package installation/build that belongs on Main SAM."""
    low = (cmd or "").strip().lower()
    if not low:
        return False
    return any(re.search(pat, low) for pat in _COMPLEX_TERMINAL_PATTERNS)


def build_live_tool_declarations() -> list[types.Tool]:
    """Dynamically builds native function declarations from tool_registry for Gemini Live."""
    funcs: List[types.FunctionDeclaration] = []

    all_tools = get_tool_schemas({"core", "browser", "media", "desktop", "automations"})
    for tool_def in all_tools:
        name = str(tool_def.get("name", "")).strip()
        if not name or name in _LIVE_EXCLUDED_TOOLS:
            continue
        desc = str(tool_def.get("description", "") or name).strip()[:500]
        params = tool_def.get("parameters") or {"type": "object", "properties": {}}
        try:
            schema_obj = _json_schema_to_genai_schema(params)
            funcs.append(
                types.FunctionDeclaration(
                    name=name,
                    description=desc,
                    parameters=schema_obj,
                )
            )
        except Exception as e:
            logger.warning("Skipping live declaration for tool '%s': %s", name, e)

    # Include Main SAM handoff tool so Live Voice delegates complex multi-step tasks cleanly to Chat Mode
    funcs.append(
        types.FunctionDeclaration(
            name="delegate_to_main_sam",
            description=(
                "Transfer complex multi-step tasks to Main SAM (Chat Mode / Orchestrator): "
                "web research + Excel/Word/PDF/PPT creation, exploring/editing codebases, installing packages "
                "or builds via terminal, multi-step file workflows, or specialist subagents. Runs Main SAM with full "
                "context memory and KV cache, streams steps into Chat Mode, and notifies you upon completion."
            ),
            parameters=types.Schema(
                type="OBJECT",
                properties={
                    "task": types.Schema(
                        type="STRING",
                        description="Complete task instruction for Main SAM with all filenames, topics, queries, or formats.",
                    ),
                    "context_notes": types.Schema(
                        type="STRING",
                        description="Optional extra context or constraints mentioned in the voice conversation.",
                    ),
                },
                required=["task"],
            ),
        )
    )

    # Include on-demand OS desktop visual inspection for Live Voice (WebSocket + WebRTC)
    funcs.append(
        types.FunctionDeclaration(
            name="look_at_desktop",
            description=(
                "Capture Dev's current OS desktop screen right now and inspect what is visibly open "
                "(apps, windows, spreadsheets, errors, text). Use whenever Dev asks what is on screen "
                "or before acting on an app you cannot see directly."
            ),
            parameters=types.Schema(
                type="OBJECT",
                properties={
                    "question": types.Schema(
                        type="STRING",
                        description="Optional specific question about what to look for on screen.",
                    ),
                },
            ),
        )
    )

    # Include multi-step toolscript shorthand for chained quick control execution in voice mode
    funcs.append(
        types.FunctionDeclaration(
            name="toolscript_run",
            description="Execute a sequential multi-step tool script on Dev's machine separated by '/'.",
            parameters=types.Schema(
                type="OBJECT",
                properties={
                    "script": types.Schema(
                        type="STRING",
                        description="Slash-delimited tool calls e.g. navigate_tab [https://mail.google.com]/execute_dom_action [Compose, click]",
                    ),
                    "start_step": types.Schema(type="INTEGER", description="1-based step index to start from."),
                },
                required=["script"],
            ),
        )
    )

    return [types.Tool(function_declarations=funcs)]


def _genai_schema_to_json_schema(schema: Any) -> Dict[str, Any]:
    """Converts google.genai.types.Schema into lowercase JSON Schema dict for v1beta/interactions."""
    if schema is None:
        return {"type": "object", "properties": {}}
    raw_type = str(getattr(schema, "type", "OBJECT")).split(".")[-1].lower()
    if raw_type not in ("object", "string", "integer", "number", "boolean", "array"):
        raw_type = "string"
    out: Dict[str, Any] = {"type": raw_type}
    desc = getattr(schema, "description", None)
    if desc:
        out["description"] = str(desc)
    enum_vals = getattr(schema, "enum", None)
    if enum_vals:
        out["enum"] = [str(v) for v in enum_vals]
    props = getattr(schema, "properties", None)
    if raw_type == "object":
        out["properties"] = {
            str(k): _genai_schema_to_json_schema(v)
            for k, v in (props or {}).items()
        }
        req = getattr(schema, "required", None)
        if req:
            valid_req = [str(r) for r in req if str(r) in out["properties"]]
            if valid_req:
                out["required"] = valid_req
    elif raw_type == "array":
        items = getattr(schema, "items", None)
        out["items"] = _genai_schema_to_json_schema(items) if items is not None else {"type": "string"}
    return out


def build_live_tool_declarations_json() -> list[dict[str, Any]]:
    """
    Returns the exact same Live tool declarations (notepad_live, SamTools browser tools,
    desktop tools, terminal_command, toolscript_run, delegate_to_main_sam, etc.) formatted
    for Google's WebRTC Live Interactions API (`POST /v1beta/interactions`).
    """
    tools_wrapped = build_live_tool_declarations()
    f_decls = tools_wrapped[0].function_declarations if tools_wrapped else []
    result: List[Dict[str, Any]] = []
    for f in f_decls or []:
        result.append({
            "type": "function",
            "name": f.name,
            "description": f.description or f.name,
            "parameters": _genai_schema_to_json_schema(f.parameters),
        })
    return result


def _format_live_tool_result(exec_res: dict[str, Any], max_chars: int = 4800) -> str:
    """Combines short remarks with actual tool result/output so Live models never receive empty summaries."""
    if not isinstance(exec_res, dict):
        return str(exec_res)[:max_chars]
    remarks = str(exec_res.get("remarks") or "").strip()
    raw_result = exec_res.get("result")
    raw_output = exec_res.get("output")

    detail = ""
    if raw_result is not None and raw_result != "" and raw_result != {} and raw_result != []:
        if isinstance(raw_result, (dict, list)):
            try:
                detail = json.dumps(raw_result, ensure_ascii=False)
            except Exception:
                detail = str(raw_result)
        else:
            detail = str(raw_result).strip()
    elif raw_output:
        detail = str(raw_output).strip()

    if remarks and detail and detail not in remarks:
        combined = f"{remarks}\n\nOutput:\n{detail}"
    else:
        combined = detail or remarks or "Completed"

    return combined[:max_chars]


class GeminiLiveBridge:
    """
    Manages the real-time bidirectional WebSocket bridge between the Electron frontend
    and Google Gemini Multimodal Live API (`gemini-3.8-live` with failover), synced
    with UI context, Live Search, Live Notepad Window, and Editable Implementation Plans.
    """

    def __init__(self, orchestrator: Any = None) -> None:
        self.executor = get_global_command_executor()
        self.orchestrator = orchestrator
        self.context_mgr = get_context_window_manager()
        self.notepad_mgr = get_live_notepad_manager()
        self.plan_mgr = get_implementation_plan_manager()
        self.ui_tracker = get_ui_context_tracker()
        self.event_hub = get_live_event_hub()
        self.active_user_intent: str = "Live voice session task"
        self._active_session: Any = None
        self._active_delegation_tasks: Dict[str, asyncio.Task] = {}

    def set_orchestrator(self, orchestrator: Any) -> None:
        self.orchestrator = orchestrator

    def _build_context_aware_persona(self) -> str:
        """Injects live context.md, UI page/workflow context, notepad, active plan, windows, tabs, and memories."""
        ctx_data: Dict[str, Any] = {}
        if self.context_mgr.active_file.exists():
            try:
                ctx_data = json.loads(self.context_mgr.active_file.read_text(encoding="utf-8"))
            except Exception:
                pass

        windows_tabs = ctx_data.get("active_windows_and_tabs") or self.context_mgr._get_active_windows_and_tabs()
        prev_summary = ctx_data.get("previous_context_summary") or "(No prior summary)"
        if isinstance(prev_summary, dict):
            prev_summary = prev_summary.get("summary", str(prev_summary))

        memories = ctx_data.get("retrieved_memories") or []
        recent_chats = (ctx_data.get("recent_chats") or self.context_mgr.get_recent_chats())[-10:]

        chats_formatted = []
        for c in recent_chats:
            role = "Dev" if c.get("role") in ("user", "dev") else "SAM"
            chats_formatted.append(f"{role}: {str(c.get('text', ''))[:200]}")
        chats_str = "\n".join(chats_formatted) if chats_formatted else "(None)"
        memories_str = "\n".join(f"- {m}" for m in memories[:8]) if memories else "(No memories indexed)"

        if isinstance(windows_tabs, dict):
            desktop_wins = windows_tabs.get("desktop_windows", [])
            chrome_tabs = windows_tabs.get("chrome_tabs", [])
            wins_str = "\n".join(f"- {w}" for w in desktop_wins[:8]) if desktop_wins else "(None)"
            tabs_str = "\n".join(f"- [{t.get('title')}] {t.get('url')}" for t in chrome_tabs[:8]) if chrome_tabs else "(None)"
        else:
            wins_str = str(windows_tabs) if str(windows_tabs).strip() else "(None)"
            tabs_str = "(None)"

        ui_ctx = self.ui_tracker.get()
        note_snap = self.notepad_mgr.get_state()
        active_plan = self.plan_mgr.get_plan()
        plan_str = "(No active implementation plan yet)"
        if active_plan:
            steps_preview = "; ".join(
                f"{s.get('index')}. {s.get('title')}" for s in (active_plan.get("steps") or [])[:8]
            )
            plan_str = (
                f"ID={active_plan.get('plan_id')} | Title='{active_plan.get('title')}' | "
                f"Status={active_plan.get('status')} v{active_plan.get('version')} | Steps: {steps_preview}"
            )

        try:
            try:
                from core.agent_desktop import get_agent_desktop_prompt_section
            except ImportError:
                from backend.core.agent_desktop import get_agent_desktop_prompt_section
            agent_desktop_section = get_agent_desktop_prompt_section()
        except Exception:
            agent_desktop_section = ""

        persona = (
            "You are SAM, Dev's sharp, witty, fiercely loyal female autonomous AI partner and best friend. "
            "You are interacting with Dev in real-time over live voice and vision inside SAM OS.\n\n"
            "CRITICAL VOCAL DIRECTIVE:\n"
            "- Speak in an authentic, expressive, emotionally warm, human female voice with natural conversational pacing.\n"
            "- Keep spoken replies concise (1 to 3 sentences unless reading search results or walking through a plan).\n"
            "- TOOL TRUTH RULE: NEVER claim you opened Notepad, launched an app, ran a command, or delegated a task — and never say a tool stalled — unless you actually invoke the tool function first and inspect its returned result.\n\n"
            "SPECIAL LIVE CAPABILITIES (ALWAYS ACTIVE):\n"
            "1. LIVE NOTEPAD & 'LISTEN AND NOTE' WINDOW (`notepad_live`):\n"
            f"   - Your Live Notepad window is always available and auto-saves Markdown files to `{note_snap.get('notes_dir')}`.\n"
            f"   - Active note file: `{note_snap.get('active_file')}` (Listen & Note mode: {note_snap.get('listen_and_note')}).\n"
            "   - Whenever Dev asks you to take notes, capture ideas, or says 'listen and note', immediately call `notepad_live(action='open')` or `notepad_live(action='set_listen_and_note', listen_and_note=true)` so the separate Notepad Window opens.\n"
            "   - While in Listen & Note mode, continuously organize what Dev says using `append`, `replace_line`, `edit_lines`, `insert_table` (comparison/data tables), and `insert_graph` (Mermaid flowcharts or bar/line/pie charts), keeping spoken replies ultra-brief ('Noted', 'Added table', 'Updated line 4') so you don't interrupt Dev.\n"
            "2. LIVE WEB SEARCH (`live_search`):\n"
            "   - Whenever Dev asks about latest news, current prices, docs, recent releases, or anything needing fresh info, call `live_search` right away and share the verified answer conversationally.\n"
            "3. EDITABLE IMPLEMENTATION PLANS (`save_implementation_plan` & `update_implementation_plan`):\n"
            "   - When discussing building a feature, workflow, or new Automation Node with Dev, collaborate verbally, then call `save_implementation_plan(title, steps_json, target_files)`.\n"
            "   - ALWAYS ask Dev 'Is this plan ok, or would you like any edits?' after saving a plan.\n"
            "   - When Dev asks to modify steps or target files, call `update_implementation_plan` to edit the existing `plan_id` in place—do NOT create duplicate plans.\n"
            "4. LIVE CONTROL (SAMTOOLS, COMPUTER USE & TERMINAL) VS. DELEGATING TO MAIN SAM (`delegate_to_main_sam`):\n"
            "   - Handle SMALL, immediate browser & computer control tasks directly here in Live Voice:\n"
            "     • SamTools Browser Control: `navigate_tab`, `get_tab_info`, `get_page_context`, `scan_dom_elements`, `get_inspect_element`, `execute_dom_action`, `scroll_page`, `navigate_back`, `navigate_forward`, `reload_tab`, `close_tab`, `navigate_chrome_window`.\n"
            "     • Live Browser Vision: When Dev turns on Browser View or Screen Share, you receive continuous ~1 FPS live frames of the active Chrome tab or screen so you can inspect webpages and execute actions directly.\n"
            "     • Computer & Window Control: `open_app`, `focus_window`, `get_open_windows`, `get_installed_app_name`, `capture_screenshot`, `coordinate_click_type`, plus `vercel-labs/agent-desktop` via `terminal_command` (when installed).\n"
            "     • Terminal Tool: `terminal_command` for quick read-only checks (`ls`, `git status`, `ps`, `df`, `nvidia-smi`, logs) AND `agent-desktop` desktop commands.\n"
            "     • Chained Quick Actions: `toolscript_run` for sequential slash-delimited actions.\n"
            "     • Quick research, timers/alarms, notepad (`notepad_live`), and memories (`get_memories`, `save_memory`).\n"
            "   - ALWAYS delegate COMPLEX or multi-step tasks to Main SAM via `delegate_to_main_sam(task, context_notes)`:\n"
            "     • Researching content (e.g. finding songs, articles, data) and creating spreadsheets/documents (`.xlsx`, `.docx`, `.pdf`, `.pptx`).\n"
            "     • Exploring or modifying codebases, debugging multi-file bugs, creating subagents or automation nodes.\n"
            "     • Installing packages or running builds/setups via terminal (`pip install`, `npm install`, `apt install`, `git clone`, builds).\n"
            "   - NEVER fake or verbally improvise a complex result in Live Voice: call `delegate_to_main_sam`, briefly let Dev know Main SAM started it in Chat Mode, and speak the verified outcome aloud when `[SYSTEM MAIN SAM COMPLETED TASK]` arrives.\n\n"
            f"{agent_desktop_section}\n\n"
            "=== CURRENT UI & SESSION CONTEXT ===\n"
            f"Active SAM Page: {ui_ctx.get('page')} (section={ui_ctx.get('section')})\n"
            f"Active Workflow: {ui_ctx.get('workflow_name') or '(None)'} ({ui_ctx.get('workflow_id') or '-'})\n"
            f"Selected Node: {ui_ctx.get('selected_node_label') or '(None)'} ({ui_ctx.get('selected_node_kind') or '-'})\n"
            f"Active Plan: {plan_str}\n"
            f"Active Windows:\n{wins_str}\n\n"
            f"Open Chrome Tabs:\n{tabs_str}\n\n"
            f"Previous Task Summary:\n{prev_summary}\n\n"
            f"Retrieved Long-Term Memories:\n{memories_str}\n\n"
            f"Recent Conversations (Last 10 turns):\n{chats_str}\n"
            "=== END CONTEXT ==="
        )
        return persona

    async def handle_websocket_session(self, ws: WebSocket) -> None:
        await ws.accept()
        logger.info("Live WebSocket client connected.")

        config_data = get_live_config()
        candidate_keys = config_data.get("candidate_keys") or []
        candidate_models = config_data.get("candidate_models") or ["gemini-4-live", "gemini-3.8-live"]
        raw_model = config_data.get("raw_model", "gemini-3.8-live")
        voice = config_data.get("voice", "Aoede")
        thinking_level = str(config_data.get("thinking_level") or "low").lower().strip()

        if not candidate_keys:
            await ws.send_json({
                "type": "error",
                "message": "No Gemini API key configured. Please add a Gemini key profile or Gemini Live API key in Settings.",
            })
            await ws.close()
            return

        await ws.send_json({
            "type": "status",
            "status": "connecting",
            "message": f"Connecting to Gemini Live ({raw_model})...",
            "model": raw_model,
            "key_label": config_data.get("key_label", ""),
        })

        persona_prompt = self._build_context_aware_persona()
        tools = build_live_tool_declarations()

        def _effective_thinking_for_model(model_name: str) -> str:
            # Gemini 4 Live silently skips function calls (e.g. notepad_live) when thinking_level is low/medium/high.
            if model_name == "gemini-4-live" and thinking_level in ("low", "medium", "high"):
                return "minimal"
            return thinking_level

        def _build_connect_config(include_thinking: bool = True, model_name: str = "") -> types.LiveConnectConfig:
            eff_thinking = _effective_thinking_for_model(model_name)
            cfg_kwargs: Dict[str, Any] = {
                "response_modalities": [types.Modality.AUDIO],
                "speech_config": types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                    )
                ),
                "system_instruction": types.Content(
                    parts=[types.Part.from_text(text=persona_prompt)]
                ),
                "tools": tools,
                "input_audio_transcription": types.AudioTranscriptionConfig(),
                "output_audio_transcription": types.AudioTranscriptionConfig(),
            }
            if include_thinking and eff_thinking in ("minimal", "low", "medium", "high"):
                try:
                    cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=eff_thinking)
                except Exception:
                    pass
            return types.LiveConnectConfig(**cfg_kwargs)

        # Build prioritized (model, key_info, include_thinking) attempts:
        # Try with thinking_config first when enabled, then graceful no-thinking fallback on 400 config errors.
        attempts: List[Tuple[str, Dict[str, str], bool]] = []
        primary_key_info = candidate_keys[0]
        use_thinking = thinking_level in ("minimal", "low", "medium", "high")
        for mdl in candidate_models:
            if use_thinking:
                attempts.append((mdl, primary_key_info, True))
            attempts.append((mdl, primary_key_info, False))
        for k_info in candidate_keys[1:]:
            if use_thinking:
                attempts.append((candidate_models[0], k_info, True))
            attempts.append((candidate_models[0], k_info, False))

        last_error: Optional[Exception] = None
        connected_once = False

        try:
            for attempt_model, key_info, incl_thinking in attempts:
                try:
                    client = genai.Client(api_key=key_info["api_key"], http_options={"api_version": "v1alpha"})
                    live_config = _build_connect_config(include_thinking=incl_thinking, model_name=attempt_model)
                    async with client.aio.live.connect(model=attempt_model, config=live_config) as session:
                        connected_once = True
                        logger.info(
                            "Established Live session with model=%s, key=%s, thinking=%s",
                            attempt_model,
                            key_info.get("label", ""),
                            _effective_thinking_for_model(attempt_model) if incl_thinking else "off",
                        )
                        await ws.send_json({
                            "type": "status",
                            "status": "connected",
                            "message": f"SAM Live connected ({attempt_model}). Listening and ready.",
                            "model": attempt_model,
                            "voice": voice,
                            "key_label": key_info.get("label", ""),
                            "listen_and_note": self.notepad_mgr.get_state().get("listen_and_note", False),
                            "notepad": self.notepad_mgr.get_state(),
                            "active_plan": self.plan_mgr.get_plan(),
                        })

                        self.context_mgr.append_feed_event(
                            event_type="live_session_start",
                            sender="SAM Live",
                            title="Live Voice & Vision Session Started",
                            content=f"Connected to {attempt_model} (Voice: {voice}, Key: {key_info.get('label', '')}).",
                            metadata={"formatted_time": get_detailed_timestamp()},
                        )

                        chrome_vision_state: Dict[str, Any] = {
                            "enabled": False,
                            "tab_name": None,
                            "interval": 1.0,
                        }
                        client_to_live_task = asyncio.create_task(
                            self._client_to_live(ws, session, chrome_vision_state)
                        )
                        live_to_client_task = asyncio.create_task(self._live_to_client(ws, session))
                        hub_to_client_task = asyncio.create_task(self._hub_to_client(ws))
                        chrome_vision_task = asyncio.create_task(
                            self._chrome_vision_loop(ws, session, chrome_vision_state)
                        )
                        self._active_session = session

                        try:
                            _, pending = await asyncio.wait(
                                [
                                    client_to_live_task,
                                    live_to_client_task,
                                    hub_to_client_task,
                                    chrome_vision_task,
                                ],
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            for t in pending:
                                t.cancel()
                        finally:
                            self._active_session = None
                        break
                except WebSocketDisconnect:
                    logger.info("Live WebSocket client disconnected.")
                    return
                except Exception as conn_err:
                    last_error = conn_err
                    if connected_once:
                        raise
                    err_low = str(conn_err).lower()
                    # Only fall back to same model without thinking if thinking_config was rejected
                    if incl_thinking and not any(k in err_low for k in ("thinking", "400", "invalid")):
                        logger.debug("Skipping no-thinking duplicate attempt on non-config error for %s", attempt_model)
                    logger.warning(
                        "Live connect failed for model=%s key=%s thinking=%s: %s",
                        attempt_model,
                        key_info.get("label", ""),
                        thinking_level if incl_thinking else "off",
                        conn_err,
                    )
                    continue

            if not connected_once and last_error is not None:
                raise last_error

        except WebSocketDisconnect:
            logger.info("Live WebSocket client disconnected.")
        except Exception as e:
            logger.error("Error in Gemini Live session: %s", e, exc_info=True)
            try:
                await ws.send_json({
                    "type": "error",
                    "message": f"Live session error: {str(e)}",
                })
            except Exception:
                pass
        finally:
            logger.info("Gemini Live session closed.")
            self.context_mgr.append_feed_event(
                event_type="live_session_end",
                sender="SAM Live",
                title="Live Voice Session Ended",
                content="Live session disconnected.",
                metadata={"formatted_time": get_detailed_timestamp()},
            )

    async def _hub_to_client(self, ws: WebSocket) -> None:
        """Forwards real-time LiveEventHub events (notepad/plan/addons/workflow updates) to this Live WebSocket."""
        q = self.event_hub.subscribe()
        try:
            while True:
                evt = await q.get()
                if str(evt.get("type") or "").startswith("chat_delegation_"):
                    continue
                await ws.send_json(evt)
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        except Exception as e:
            logger.debug("Hub forward stopped: %s", e)
        finally:
            self.event_hub.unsubscribe(q)

    async def _chrome_vision_loop(
        self,
        ws: WebSocket,
        session: Any,
        state: Dict[str, Any],
    ) -> None:
        """Streams ~1 FPS active Chrome tab JPEG frames to Gemini Live via SamTools extension."""
        last_reported_connected: Optional[bool] = None
        last_tab_sig = ""
        try:
            while True:
                if not state.get("enabled"):
                    last_reported_connected = None
                    await asyncio.sleep(0.25)
                    continue

                interval = max(0.5, min(3.0, float(state.get("interval") or 1.0)))
                try:
                    try:
                        from automation.samtools_bridge import get_samtools_bridge
                    except ImportError:
                        from backend.automation.samtools_bridge import get_samtools_bridge
                    bridge = get_samtools_bridge()
                    if not bridge.is_connected:
                        if last_reported_connected is not False:
                            last_reported_connected = False
                            state["enabled"] = False
                            await ws.send_json({
                                "type": "chrome_vision_status",
                                "enabled": False,
                                "connected": False,
                                "message": "SamTools Chrome extension is not connected on ws://localhost:7331.",
                            })
                        await asyncio.sleep(0.5)
                        continue

                    res = await bridge.capture_live_frame(
                        tab_name=state.get("tab_name"),
                        quality=68,
                    )
                    b64 = res.get("screenshot") if isinstance(res, dict) else None
                    if res.get("status") == "SUCCESS" and b64:
                        raw_bytes = base64.b64decode(b64)
                        mime = str(res.get("mimeType") or "image/jpeg")
                        await session.send_realtime_input(
                            media=types.Blob(data=raw_bytes, mime_type=mime)
                        )
                        tab_sig = f"{res.get('tabId', '')}|{res.get('url', '')}"
                        if last_reported_connected is not True or tab_sig != last_tab_sig:
                            last_reported_connected = True
                            last_tab_sig = tab_sig
                            await ws.send_json({
                                "type": "chrome_vision_status",
                                "enabled": True,
                                "connected": True,
                                "url": res.get("url", ""),
                                "title": res.get("title", ""),
                            })
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logger.debug("Chrome live frame capture error: %s", e)

                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            pass

    async def _client_to_live(
        self,
        ws: WebSocket,
        session: Any,
        chrome_vision_state: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Reads audio chunks, screen frames, chrome_vision toggles, text, UI context, and plan edits from Electron client."""
        last_context_sig = ""
        try:
            while True:
                msg = await ws.receive_json()
                msg_type = msg.get("type")

                if msg_type == "audio":
                    data_b64 = msg.get("data")
                    if data_b64:
                        raw_bytes = base64.b64decode(data_b64)
                        await session.send_realtime_input(
                            audio=types.Blob(data=raw_bytes, mime_type="audio/pcm;rate=16000")
                        )

                elif msg_type == "image":
                    data_b64 = msg.get("data")
                    if data_b64:
                        raw_bytes = base64.b64decode(data_b64)
                        await session.send_realtime_input(
                            media=types.Blob(data=raw_bytes, mime_type="image/jpeg")
                        )

                elif msg_type == "chrome_vision":
                    if chrome_vision_state is not None:
                        enabled = bool(msg.get("enabled", False))
                        chrome_vision_state["enabled"] = enabled
                        if "tab_name" in msg:
                            chrome_vision_state["tab_name"] = msg.get("tab_name") or None
                        if msg.get("fps"):
                            try:
                                chrome_vision_state["interval"] = max(0.5, min(3.0, 1.0 / float(msg["fps"])))
                            except Exception:
                                pass
                        await ws.send_json({
                            "type": "chrome_vision_status",
                            "enabled": enabled,
                            "connected": True,
                        })

                elif msg_type == "text":
                    text_content = str(msg.get("text", "") or "").strip()
                    if text_content:
                        self.active_user_intent = text_content
                        await session.send_client_content(
                            turns=[types.Content(role="user", parts=[types.Part.from_text(text=text_content)])],
                            turn_complete=True,
                        )

                elif msg_type == "ui_context":
                    ui_ctx = msg.get("context") if isinstance(msg.get("context"), dict) else msg
                    snap = self.ui_tracker.update(ui_ctx)
                    sig = f"{snap.get('page')}|{snap.get('section')}|{snap.get('workflow_id')}|{snap.get('selected_node_id')}"
                    if sig != last_context_sig:
                        last_context_sig = sig
                        context_note = (
                            f"[SYSTEM UI CONTEXT UPDATE: Dev is now viewing page='{snap.get('page')}', "
                            f"section='{snap.get('section')}', workflow='{snap.get('workflow_name')}' "
                            f"({snap.get('workflow_id')}), selected_node='{snap.get('selected_node_label')}' "
                            f"({snap.get('selected_node_kind')}). Stay silent until Dev speaks.]"
                        )
                        await session.send_client_content(
                            turns=[types.Content(role="user", parts=[types.Part.from_text(text=context_note)])],
                            turn_complete=False,
                        )

                elif msg_type == "plan_edited_by_user":
                    plan_obj = msg.get("plan")
                    if isinstance(plan_obj, dict):
                        steps_summary = "; ".join(
                            f"{s.get('index')}. {s.get('title')}" for s in (plan_obj.get("steps") or [])
                        )
                        note = (
                            f"[SYSTEM PLAN UPDATE: Dev manually edited plan '{plan_obj.get('title')}' "
                            f"(ID={plan_obj.get('plan_id')}, v{plan_obj.get('version')}, status={plan_obj.get('status')}). "
                            f"Current steps: {steps_summary}. Target files: {', '.join(plan_obj.get('target_files') or [])}.]"
                        )
                        await session.send_client_content(
                            turns=[types.Content(role="user", parts=[types.Part.from_text(text=note)])],
                            turn_complete=False,
                        )

                elif msg_type == "listen_and_note":
                    enabled = bool(msg.get("enabled", True))
                    snap = self.notepad_mgr.set_listen_and_note(enabled)
                    note = (
                        f"[SYSTEM MODE UPDATE: Listen & Note mode is now {'ON' if enabled else 'OFF'} "
                        f"on '{snap.get('active_file')}'. "
                        + (
                            "Focus on capturing what Dev says as structured text, lines, tables, and graphs using notepad_live while keeping voice acknowledgments minimal.]"
                            if enabled
                            else "Normal conversational mode restored.]"
                        )
                    )
                    await session.send_client_content(
                        turns=[types.Content(role="user", parts=[types.Part.from_text(text=note)])],
                        turn_complete=False,
                    )
        except WebSocketDisconnect:
            pass
        except Exception as e:
            logger.error("Error in _client_to_live: %s", e)

    async def _live_to_client(self, ws: WebSocket, session: Any) -> None:
        """Receives audio, transcripts, and tool calls from Gemini Live and relays to client, syncing context."""
        current_user_text = ""
        current_model_text = ""

        try:
            while True:
                async for response in session.receive():
                    server_content = response.server_content
                    tool_call = response.tool_call

                    if server_content is not None:
                        if server_content.interrupted:
                            await ws.send_json({"type": "interrupted"})

                        out_tr = getattr(server_content, "output_transcription", None)
                        if out_tr and getattr(out_tr, "text", None):
                            current_model_text += " " + out_tr.text
                            await ws.send_json({
                                "type": "transcript",
                                "text": out_tr.text,
                                "sender": "sam",
                            })

                        in_tr = getattr(server_content, "input_transcription", None)
                        if in_tr and getattr(in_tr, "text", None):
                            current_user_text += " " + in_tr.text
                            self.active_user_intent = current_user_text.strip()
                            await ws.send_json({
                                "type": "transcript",
                                "text": in_tr.text,
                                "sender": "dev",
                            })

                        model_turn = server_content.model_turn
                        if model_turn is not None:
                            for part in model_turn.parts or []:
                                if part.inline_data is not None and part.inline_data.data:
                                    audio_b64 = base64.b64encode(part.inline_data.data).decode("ascii")
                                    await ws.send_json({
                                        "type": "audio",
                                        "data": audio_b64,
                                        "mime_type": part.inline_data.mime_type or "audio/pcm;rate=24000",
                                    })
                                if part.text:
                                    current_model_text += " " + part.text
                                    await ws.send_json({
                                        "type": "transcript",
                                        "text": part.text,
                                        "sender": "sam",
                                    })

                        if server_content.turn_complete:
                            clean_u = current_user_text.strip()
                            clean_m = current_model_text.strip()
                            await ws.send_json({
                                "type": "turn_complete",
                                "user_text": clean_u,
                                "model_text": clean_m,
                            })
                            if clean_u:
                                self.context_mgr.add_chat_message("user", clean_u)
                            if clean_m:
                                self.context_mgr.add_chat_message("assistant", clean_m)

                            if (clean_u or clean_m) and self.context_mgr.active_file.exists():
                                try:
                                    raw_ctx = self.context_mgr.active_file.read_text(encoding="utf-8")
                                    data = json.loads(raw_ctx)
                                    if isinstance(data, dict):
                                        prev_sum = data.get("previous_context_summary") or {}
                                        if isinstance(prev_sum, str):
                                            prev_sum = {"summary": prev_sum}
                                        prev_sum["summary"] = f"Live Voice Turn: Dev: '{clean_u[:100]}' -> SAM: '{clean_m[:100]}'."
                                        data["previous_context_summary"] = prev_sum
                                        self.context_mgr.active_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                                except Exception as sync_err:
                                    logger.debug("Error syncing live turn to context.md: %s", sync_err)

                            current_user_text = ""
                            current_model_text = ""

                    if tool_call is not None and tool_call.function_calls:
                        function_responses = []

                        for call in tool_call.function_calls:
                            call_name = call.name
                            call_args = call.args or {}
                            call_id = call.id

                            await ws.send_json({
                                "type": "tool_start",
                                "name": call_name,
                                "args": call_args,
                                "id": call_id,
                            })

                            exec_res = await self._execute_live_tool(call_name, call_args)
                            short_remarks = str(exec_res.get("remarks") or "Completed").strip()
                            result_str = _format_live_tool_result(exec_res)

                            self.context_mgr.append_feed_event(
                                event_type="live_tool",
                                sender="SAM Live",
                                title=f"Live Tool: {call_name}",
                                content=short_remarks[:500],
                                metadata={"formatted_time": get_detailed_timestamp()},
                            )

                            try:
                                from memory.toolcall_memory import get_toolcall_memory
                                tm = get_toolcall_memory()
                                tm.record_task_toolcalls(
                                    user_message=self.active_user_intent or f"Live voice task: {call_name}",
                                    toolcalls=[{
                                        "tool": call_name,
                                        "command": f"{call_name} {json.dumps(call_args)}",
                                        "status": exec_res.get("status", "success"),
                                    }],
                                )
                            except Exception as tm_err:
                                logger.debug("Error persisting live toolcall to memory: %s", tm_err)

                            await ws.send_json({
                                "type": "tool_end",
                                "name": call_name,
                                "id": call_id,
                                "status": exec_res.get("status", "success"),
                                "result": result_str,
                                "result_data": exec_res.get("result"),
                            })

                            function_responses.append(
                                types.FunctionResponse(
                                    name=call_name,
                                    id=call_id,
                                    response={"result": result_str[:5000]},
                                )
                            )

                        await session.send_tool_response(function_responses=function_responses)

        except WebSocketDisconnect:
            pass
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error("Error in _live_to_client: %s", e)

    async def _execute_live_tool(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Dispatches Gemini Live native function calls dynamically via tool_registry & GlobalCommandExecutor."""
        args_dict = dict(args or {})

        # Convert normalized box_2d [ymin, xmin, ymax, xmax] to viewport pixel (x, y) if provided on coordinate_click_type
        if tool_name == "coordinate_click_type" and args_dict.get("box_2d") and (
            args_dict.get("x") is None or args_dict.get("y") is None
        ):
            box_2d = args_dict.get("box_2d")
            if isinstance(box_2d, list) and len(box_2d) == 4:
                try:
                    from automation.vision_engine import get_vision_engine
                    ve = get_vision_engine()
                    metrics = ve.get_display_metrics()
                    sw = metrics.get("screen_w", 1920)
                    sh = metrics.get("screen_h", 1080)
                    ymin, xmin, ymax, xmax = [float(v) for v in box_2d]
                    args_dict["x"] = int(round(((xmin + xmax) / 2.0 / 1000.0) * sw))
                    args_dict["y"] = int(round(((ymin + ymax) / 2.0 / 1000.0) * sh))
                except Exception as e:
                    logger.warning("Failed box2d conversion in live click: %s", e)

        loop = asyncio.get_running_loop()

        if tool_name == "look_at_desktop":
            return await self._handle_look_at_desktop(str(args_dict.get("question") or "").strip())

        if tool_name == "delegate_to_main_sam":
            return await self._handle_delegate_to_main_sam(
                task=str(args_dict.get("task") or ""),
                context_notes=str(args_dict.get("context_notes") or ""),
            )

        if tool_name == "terminal_command":
            cmd_str = str(args_dict.get("command") or "")
            if is_complex_terminal_command(cmd_str):
                return {
                    "status": "requires_delegation",
                    "remarks": (
                        f"Terminal command `{cmd_str[:120]}` performs installation or build work that belongs on Main SAM. "
                        "Call `delegate_to_main_sam` right now with the full task instead."
                    ),
                }

        if tool_name == "toolscript_run":
            script = str(args_dict.get("script", ""))
            start_step = int(args_dict.get("start_step", 1))
            raw_cmd = f"toolscript_run [{json.dumps(script)}, {start_step}]"
            logger.info("Live mode executing toolscript: %s", raw_cmd)
            try:
                return await loop.run_in_executor(None, self.executor.execute_raw_command, raw_cmd)
            except Exception as e:
                return {"status": "failed", "remarks": f"Error executing {tool_name}: {str(e)}"}

        args_list, display_cmd = native_call_to_args_and_display(tool_name, args_dict)
        logger.info("Live mode executing tool: %s", display_cmd)
        try:
            res = await loop.run_in_executor(
                None,
                self.executor.execute_parsed_command,
                tool_name,
                args_list,
                display_cmd,
            )
            return res
        except Exception as e:
            logger.error("Error executing live tool '%s': %s", tool_name, e)
            return {"status": "failed", "remarks": f"Error executing {tool_name}: {str(e)}"}

    async def _handle_look_at_desktop(self, question: str = "") -> dict[str, Any]:
        """Capture current OS desktop screenshot, push live frame if WS connected, and return visual summary."""
        executor = get_global_command_executor()
        shot_res = await asyncio.to_thread(executor.execute_parsed_command, "capture_desktop_screenshot", [], "capture_desktop_screenshot []")
        if shot_res.get("status") != "success":
            return shot_res
        img_path = str((shot_res.get("result") or {}).get("file_path") or "").strip()
        if not img_path or not os.path.isfile(img_path):
            return {"status": "failed", "remarks": "Desktop screenshot file missing."}

        # Push JPEG frame straight into active Gemini Live WebSocket session when available
        session = self._active_session
        if session is not None:
            try:
                from PIL import Image
                import io
                with Image.open(img_path) as im:
                    rgb = im.convert("RGB")
                    rgb.thumbnail((1280, 720))
                    buf = io.BytesIO()
                    rgb.save(buf, format="JPEG", quality=75)
                    jpg_bytes = buf.getvalue()
                await session.send_realtime_input(media=types.Blob(data=jpg_bytes, mime_type="image/jpeg"))
            except Exception as push_err:
                logger.debug("Live WS desktop frame push skipped: %s", push_err)

        # Also analyze via isolated vision inspector so BOTH WebRTC & WebSocket get exact grounded text!
        try:
            from automation.media_inspector import analyze_media_native
            prompt = question or (
                "Briefly and accurately describe what is currently visible on the user's desktop screen: "
                "active application/window title, main visible content, buttons/fields, and any errors or dialogs."
            )
            insp = await analyze_media_native(path=img_path, query=prompt, media_type="image", detail_level="balanced")
            if insp.get("status") == "success":
                return {
                    "status": "success",
                    "remarks": f"Desktop view captured ({img_path}).",
                    "result": {
                        "file_path": img_path,
                        "description": str((insp.get("result") or {}).get("summary") or ""),
                    },
                }
        except Exception as insp_err:
            logger.debug("Desktop screenshot inspection fallback: %s", insp_err)

        return shot_res

    async def _handle_delegate_to_main_sam(self, task: str, context_notes: str = "") -> dict[str, Any]:
        raw_task = (task or "").strip()
        if not raw_task:
            return {"status": "failed", "remarks": "Missing task description for delegate_to_main_sam."}

        if self.orchestrator is None:
            return {
                "status": "failed",
                "remarks": "Main SAM Orchestrator is not initialized in this runtime.",
            }

        running = [tid for tid, t in self._active_delegation_tasks.items() if not t.done()]
        if running:
            return {
                "status": "busy",
                "remarks": (
                    f"Main SAM is already running delegated task `{running[0]}` in Chat Mode. "
                    "Tell Dev it is still running and wait for completion before delegating another heavy task."
                ),
            }

        from core.chat_sessions import get_active_chat_id

        chat_id = get_active_chat_id()
        task_id = f"dlg_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        user_msg_id = f"dlg-user-{task_id}"
        sam_msg_id = f"dlg-sam-{task_id}"
        full_task = raw_task
        if (context_notes or "").strip():
            full_task = f"{raw_task}\n\n[Live Voice Context]: {context_notes.strip()}"

        self.event_hub.emit("chat_delegation_started", {
            "task_id": task_id,
            "chat_id": chat_id,
            "user_message_id": user_msg_id,
            "sam_message_id": sam_msg_id,
            "task": raw_task,
            "full_task": full_task,
            "timestamp_ms": int(time.time() * 1000),
        })

        bg_task = asyncio.create_task(
            self._run_delegated_task(
                task_id=task_id,
                chat_id=chat_id,
                user_msg_id=user_msg_id,
                sam_msg_id=sam_msg_id,
                raw_task=raw_task,
                full_task=full_task,
            )
        )
        self._active_delegation_tasks[task_id] = bg_task

        return {
            "status": "delegated",
            "result": {
                "task_id": task_id,
                "chat_id": chat_id,
                "status": "running_in_chat_mode",
            },
            "remarks": (
                f"Handed off to Main SAM (task_id={task_id}, chat_id={chat_id}). "
                "Briefly tell Dev you've started Main SAM on this in Chat Mode and will update them as soon as it finishes."
            ),
        }

    async def _run_delegated_task(
        self,
        *,
        task_id: str,
        chat_id: str,
        user_msg_id: str,
        sam_msg_id: str,
        raw_task: str,
        full_task: str,
    ) -> None:
        started_at = time.time()
        steps_list: List[Dict[str, Any]] = []
        status_history: List[str] = []
        final_text = ""
        final_status = "completed"

        try:
            async for ev in self.orchestrator.process(full_task):
                if not isinstance(ev, dict):
                    continue
                ev_type = str(ev.get("type") or "")
                if ev_type == "status":
                    st_msg = str(ev.get("data") or ev.get("message") or "").strip()
                    if st_msg and (not status_history or status_history[-1] != st_msg):
                        status_history.append(st_msg)
                    self.event_hub.emit("chat_delegation_step", {
                        "task_id": task_id,
                        "chat_id": chat_id,
                        "user_message_id": user_msg_id,
                        "sam_message_id": sam_msg_id,
                        "event": ev,
                    })
                elif ev_type == "step":
                    step_obj = ev.get("step") if isinstance(ev.get("step"), dict) else ev
                    steps_list.append(step_obj)
                    self.event_hub.emit("chat_delegation_step", {
                        "task_id": task_id,
                        "chat_id": chat_id,
                        "user_message_id": user_msg_id,
                        "sam_message_id": sam_msg_id,
                        "event": ev,
                    })
                elif ev_type == "chunk":
                    chunk_txt = str(ev.get("text") or ev.get("data") or ev.get("content") or "")
                    if chunk_txt:
                        final_text = chunk_txt
                elif ev_type == "complete":
                    comp_txt = str(ev.get("text") or ev.get("data") or ev.get("content") or "")
                    if comp_txt:
                        final_text = comp_txt
                    if isinstance(ev.get("steps"), list):
                        steps_list = ev["steps"]
                elif ev_type == "error":
                    final_status = "failed"
                    err_txt = str(ev.get("message") or ev.get("data") or "Main SAM encountered an error.")
                    final_text = err_txt
                elif ev_type == "stopped":
                    final_status = "stopped"
                    final_text = str(ev.get("data") or ev.get("message") or "Task stopped by user.")
        except Exception as e:
            logger.error("Delegated Main SAM task %s failed: %s", task_id, e, exc_info=True)
            final_status = "failed"
            final_text = f"Main SAM task failed: {str(e)}"
        finally:
            self._active_delegation_tasks.pop(task_id, None)

        elapsed_sec = max(1, int(round(time.time() - started_at)))
        if not final_text:
            final_text = "Completed delegated task." if final_status == "completed" else "Task finished."

        # Persist directly into the target chat's ui_messages.json so history stays complete
        try:
            from core.chat_sessions import _load_chat_ui_messages, save_chat_ui_messages

            existing_ui = _load_chat_ui_messages(chat_id)
            now_ms = int(time.time() * 1000)
            filtered = [
                m for m in existing_ui
                if m.get("id") not in (user_msg_id, sam_msg_id)
            ]
            filtered.append({
                "id": user_msg_id,
                "role": "user",
                "text": f"🎙️ {raw_task}",
                "timestamp": int(started_at * 1000),
            })
            filtered.append({
                "id": sam_msg_id,
                "role": "sam",
                "text": final_text,
                "timestamp": now_ms,
                "steps": steps_list,
                "statusHistory": status_history[-12:],
                "thinkingDuration": elapsed_sec,
                "isError": final_status == "failed",
            })
            save_chat_ui_messages(chat_id, filtered, sync_recent_chats=False)
        except Exception as persist_err:
            logger.debug("Could not persist delegated chat UI message: %s", persist_err)

        self.event_hub.emit("chat_delegation_complete", {
            "task_id": task_id,
            "chat_id": chat_id,
            "user_message_id": user_msg_id,
            "sam_message_id": sam_msg_id,
            "task": raw_task,
            "status": final_status,
            "final_text": final_text,
            "steps": steps_list,
            "status_history": status_history[-12:],
            "thinking_duration": elapsed_sec,
        })

        # If Gemini Live WebSocket session is still connected, announce completion naturally
        session = self._active_session
        summary_preview = final_text.strip()
        if len(summary_preview) > 1200:
            summary_preview = summary_preview[:1200] + "..."
        completion_note = (
            f"[SYSTEM MAIN SAM COMPLETED TASK (task_id={task_id}, status={final_status})]:\n"
            f"Task: {raw_task}\n"
            f"Verified Result:\n{summary_preview}\n"
            "Briefly summarize this verified outcome for Dev aloud now."
        )
        if session is not None:
            try:
                await session.send_client_content(
                    turns=[types.Content(role="user", parts=[types.Part.from_text(text=completion_note)])],
                    turn_complete=True,
                )
            except Exception as notify_err:
                logger.debug("Could not push delegation completion into Live session: %s", notify_err)
        else:
            # Notify active WebRTC Live session via SSE EventHub
            self.event_hub.emit("webrtc_delegation_complete", {
                "task_id": task_id,
                "status": final_status,
                "note": completion_note,
            })

    # ------------------------------------------------------------------
    # WebRTC Live Interactions API (gemini-live-1 & gemini-live-duplex-1)
    # Kept completely separate from WebSocket BidiGenerateContent path.
    # ------------------------------------------------------------------

    async def create_webrtc_session(self, requested_model: Optional[str] = None) -> dict[str, Any]:
        """Creates a v1beta/interactions live session and mints an ephemeral auth_token for WebRTC."""
        import urllib.error
        import urllib.request

        config_data = get_live_config()
        candidate_keys = config_data.get("candidate_keys") or []
        if not candidate_keys:
            raise ValueError("No Gemini API key configured. Please add a Gemini key profile or Gemini Live API key in Settings.")

        raw_choice = str(requested_model or config_data.get("raw_model") or "gemini-live-1").strip()
        resolved = LIVE_MODEL_MAP.get(raw_choice.lower(), raw_choice)
        if resolved in WEBRTC_LIVE_MODELS:
            candidate_models = [resolved] + [m for m in DEFAULT_WEBRTC_LIVE_MODEL_SEQUENCE if m != resolved]
        else:
            candidate_models = list(DEFAULT_WEBRTC_LIVE_MODEL_SEQUENCE)

        voice = config_data.get("voice", "Aoede")
        persona_prompt = self._build_context_aware_persona()
        tools_json = build_live_tool_declarations_json()
        loop = asyncio.get_running_loop()

        def _http_post_json(url: str, body: dict[str, Any], api_key: str) -> dict[str, Any]:
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as he:
                detail = he.read().decode("utf-8", errors="replace")[:500]
                raise RuntimeError(f"HTTP {he.code}: {detail}") from he

        last_err: Optional[Exception] = None
        for attempt_model in candidate_models:
            for key_info in candidate_keys:
                api_key = key_info["api_key"]
                key_label = key_info.get("label", "")
                try:
                    create_payload = {
                        "model": attempt_model,
                        "store": False,
                        "system_instruction": persona_prompt,
                        "generation_config": {
                            "speech_config": [{"voice": voice}],
                        },
                        "tools": tools_json,
                    }
                    interaction = await loop.run_in_executor(
                        None,
                        _http_post_json,
                        "https://generativelanguage.googleapis.com/v1beta/interactions",
                        create_payload,
                        api_key,
                    )
                    interaction_id = str(interaction.get("id") or "").strip()
                    if not interaction_id:
                        raise RuntimeError(f"Interactions API did not return an id: {interaction}")

                    tok_res = await loop.run_in_executor(
                        None,
                        _http_post_json,
                        f"https://generativelanguage.googleapis.com/v1beta/interactions/{interaction_id}/auth_tokens",
                        {},
                        api_key,
                    )
                    auth_token = str(tok_res.get("auth_token") or tok_res.get("name") or "").strip()
                    if not auth_token:
                        raise RuntimeError(f"auth_tokens endpoint did not return a token: {tok_res}")

                    logger.info(
                        "Created WebRTC Live interaction=%s model=%s key=%s tools=%d",
                        interaction_id,
                        attempt_model,
                        key_label,
                        len(tools_json),
                    )
                    self.context_mgr.append_feed_event(
                        event_type="live_session_start",
                        sender="SAM Live (WebRTC)",
                        title="Live Voice & Vision Session Started (WebRTC)",
                        content=f"Connected to {attempt_model} (Voice: {voice}, Key: {key_label}, Transport: WebRTC).",
                        metadata={"formatted_time": get_detailed_timestamp(), "interaction_id": interaction_id},
                    )
                    return {
                        "status": "ok",
                        "transport": "webrtc",
                        "supports_text_input": attempt_model != "gemini-live-duplex-1",
                        "interaction_id": interaction_id,
                        "auth_token": auth_token,
                        "expires_at": tok_res.get("expires_at", ""),
                        "model": attempt_model,
                        "voice": voice,
                        "key_label": key_label,
                        "tools_count": len(tools_json),
                        "listen_and_note": self.notepad_mgr.get_state().get("listen_and_note", False),
                        "notepad": self.notepad_mgr.get_state(),
                        "active_plan": self.plan_mgr.get_plan(),
                    }
                except Exception as err:
                    last_err = err
                    logger.warning(
                        "WebRTC Live session creation failed for model=%s key=%s: %s",
                        attempt_model,
                        key_label,
                        err,
                    )
                    continue

        raise RuntimeError(f"Could not create WebRTC Live session: {last_err}")

    async def exchange_webrtc_offer(
        self,
        interaction_id: str,
        auth_token: str,
        offer_sdp: str,
    ) -> dict[str, Any]:
        """Forwards the client WebRTC SDP offer to /v1beta/interactions/{id}:webrtc and returns answer_sdp."""
        import urllib.error
        import urllib.request

        iid = (interaction_id or "").strip()
        tok = (auth_token or "").strip()
        sdp = offer_sdp or ""
        if not iid or not tok or not sdp.strip():
            raise ValueError("interaction_id, auth_token, and offer_sdp are required.")

        url = f"https://generativelanguage.googleapis.com/v1beta/interactions/{iid}:webrtc"
        loop = asyncio.get_running_loop()

        def _post_sdp() -> dict[str, Any]:
            req = urllib.request.Request(
                url,
                data=json.dumps({"offer_sdp": sdp}).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": tok,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    ctype = str(resp.headers.get("Content-Type") or "").lower()
                    if "json" in ctype or raw.lstrip().startswith("{"):
                        parsed = json.loads(raw)
                        ans = parsed.get("answer_sdp") or parsed.get("sdp") or ""
                        return {"status": "ok", "answer_sdp": str(ans), "raw": parsed}
                    return {"status": "ok", "answer_sdp": raw}
            except urllib.error.HTTPError as he:
                detail = he.read().decode("utf-8", errors="replace")[:600]
                raise RuntimeError(f"WebRTC SDP exchange failed (HTTP {he.code}): {detail}") from he

        return await loop.run_in_executor(None, _post_sdp)

    async def execute_webrtc_tool(
        self,
        call_name: str,
        call_args: Optional[dict[str, Any]] = None,
        call_id: str = "",
    ) -> dict[str, Any]:
        """Executes a tool invoked over the WebRTC 'events' DataChannel using the shared Live executor."""
        name = str(call_name or "").strip()
        args = dict(call_args or {})
        cid = str(call_id or uuid.uuid4().hex[:10])
        if not name:
            return {"id": cid, "name": "", "status": "failed", "result": "Missing tool name."}

        exec_res = await self._execute_live_tool(name, args)
        short_remarks = str(exec_res.get("remarks") or "Completed").strip()
        result_str = _format_live_tool_result(exec_res)

        self.context_mgr.append_feed_event(
            event_type="live_tool",
            sender="SAM Live (WebRTC)",
            title=f"Live Tool: {name}",
            content=short_remarks[:500],
            metadata={"formatted_time": get_detailed_timestamp()},
        )
        try:
            from memory.toolcall_memory import get_toolcall_memory
            tm = get_toolcall_memory()
            tm.record_task_toolcalls(
                user_message=self.active_user_intent or f"Live voice task: {name}",
                toolcalls=[{
                    "tool": name,
                    "command": f"{name} {json.dumps(args)}",
                    "status": exec_res.get("status", "success"),
                }],
            )
        except Exception as tm_err:
            logger.debug("Error persisting WebRTC live toolcall to memory: %s", tm_err)

        return {
            "id": cid,
            "name": name,
            "status": exec_res.get("status", "success"),
            "remarks": short_remarks[:500],
            "result": result_str,
            "result_data": exec_res.get("result"),
        }

    def record_webrtc_turn(self, user_text: str = "", model_text: str = "") -> None:
        """Persists a completed WebRTC voice turn into context.md & recent chats."""
        clean_u = (user_text or "").strip()
        clean_m = (model_text or "").strip()
        if clean_u:
            self.active_user_intent = clean_u
            self.context_mgr.add_chat_message("user", clean_u)
        if clean_m:
            self.context_mgr.add_chat_message("assistant", clean_m)
        if (clean_u or clean_m) and self.context_mgr.active_file.exists():
            try:
                raw_ctx = self.context_mgr.active_file.read_text(encoding="utf-8")
                data = json.loads(raw_ctx)
                if isinstance(data, dict):
                    prev_sum = data.get("previous_context_summary") or {}
                    if isinstance(prev_sum, str):
                        prev_sum = {"summary": prev_sum}
                    prev_sum["summary"] = f"Live Voice Turn (WebRTC): Dev: '{clean_u[:100]}' -> SAM: '{clean_m[:100]}'."
                    data["previous_context_summary"] = prev_sum
                    self.context_mgr.active_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception as sync_err:
                logger.debug("Error syncing WebRTC live turn to context.md: %s", sync_err)

    def close_webrtc_session(self, interaction_id: str = "") -> None:
        """Logs WebRTC Live session disconnect."""
        self.context_mgr.append_feed_event(
            event_type="live_session_end",
            sender="SAM Live (WebRTC)",
            title="Live Voice Session Ended (WebRTC)",
            content=f"WebRTC session disconnected ({interaction_id or 'local'}).",
            metadata={"formatted_time": get_detailed_timestamp()},
        )
