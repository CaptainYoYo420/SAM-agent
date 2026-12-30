"""
Context Window Management System for SAM-OS.

Implements the 3-file rolling context architecture:
1. context.md (Live, active structured JSON file shared with AI)
2. context_history_1.md (Previous turn)
3. context_history_2.md & context_history_3.md (Prior turns)

Assembles structured JSON context:
- Timestamp (Day, Month, Year, Time in Min, Hours, Seconds, Timezone)
- System Instructions
- Tools Schema (Structured categories)
- Recent Chats (Last 6 chats with timestamps)
- Previous context.md Summary
- Active User Message
- Retrieved Memories (HippoGraph / Episodic Memory)
- Related Available Script Tools
- Tool Invocations stream (with step-level timestamps and duration)

Supports interactive multi-turn tool calling and automatic collapsing:
- When next tool or response is invoked: previous get_page_context, browser_get_snapshot and screen_capture outputs collapsed to "viewed"
- On final response: Read tool outputs collapsed to "readed", snapshots to "viewed"
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


def get_detailed_timestamp(t: Optional[float] = None) -> str:
    """Returns timestamp format: 'Thursday, 12 November 2026, 18:55:30 IST'."""
    dt = datetime.fromtimestamp(t) if t else datetime.now()
    tz = ""
    try:
        tz = time.tzname[time.daylight] if time.daylight and time.tzname else (time.tzname[0] if time.tzname else "")
    except Exception:
        pass
    formatted = dt.strftime("%A, %d %B %Y, %H:%M:%S")
    return f"{formatted} {tz}".strip() if tz else formatted


def strip_large_data_urls(text: str) -> str:
    """Strips data:image/..., data:video/..., data:audio/... base64 blobs and long base64 strings so only text is output."""
    if not text or not isinstance(text, str):
        return text if text is not None else ""
    text = re.sub(r"data:(?:image|video|audio)/[a-zA-Z0-9\+\-\.]+;base64,[A-Za-z0-9+/=]{40,}", "[DATA_URL_EXCLUDED]", text)
    text = re.sub(r'("(?:[a-zA-Z0-9_]*)(?:base64|image|video|audio|screenshot)(?:[a-zA-Z0-9_]*)"\s*:\s*")[A-Za-z0-9+/=]{40,}(")', r'\1[MEDIA_DATA_EXCLUDED]\2', text)
    return text


COLLAPSIBLE_VIEW_TOOLS = {
    "get_page_context",
    "get_dom_element",
    "scan_dom_elements",
    "scan_page_text",
    "get_inspect_element",
}
COLLAPSIBLE_READ_TOOLS = COLLAPSIBLE_VIEW_TOOLS
COLLAPSIBLE_MEDIA_TOOLS = {
    "view_image",
    "view_video",
    "listen_file",
}


def collapse_hot_media_messages(
    session_messages: List[Dict[str, Any]],
    force_all: bool = False,
) -> bool:
    """
    Collapse any direct `media_attachments` on tool messages into a compact
    `[viewed: ...]` stub so raw images/video/audio only stay hot for one inspection turn.
    """
    if not session_messages:
        return False
    if not force_all and len(session_messages) < 2:
        return False

    try:
        from automation.media_inspector import build_viewed_collapse_stub
    except ImportError:
        from backend.automation.media_inspector import build_viewed_collapse_stub

    changed = False
    last_idx = len(session_messages) - 1
    for idx, msg in enumerate(session_messages):
        if (not force_all and idx >= last_idx) or not isinstance(msg, dict):
            continue
        if msg.get("role") != "tool":
            continue
        atts = msg.get("media_attachments")
        if not atts:
            continue

        stub_by_tool: Dict[str, List[str]] = {}
        for att in atts:
            if not isinstance(att, dict):
                continue
            mtype = str(att.get("media_type") or "")
            tkey = (
                "view_image"
                if mtype == "image"
                else ("view_video" if mtype == "video" else ("listen_file" if mtype == "audio" else ""))
            )
            stub_txt = build_viewed_collapse_stub(att)
            stub_by_tool.setdefault(tkey, []).append(stub_txt)

        fallback_stub = build_viewed_collapse_stub(atts[0]) if isinstance(atts[0], dict) else "[viewed: media]"
        responses = msg.get("responses")
        if isinstance(responses, list):
            new_resps = []
            for resp in responses:
                if not isinstance(resp, dict):
                    new_resps.append(resp)
                    continue
                tname = str(resp.get("name") or "").lower().replace("-", "_")
                if any(cm in tname for cm in COLLAPSIBLE_MEDIA_TOOLS):
                    bucket = next((stub_by_tool[k] for k in stub_by_tool if k and k in tname), None)
                    stub_val = bucket.pop(0) if bucket else fallback_stub
                    new_resps.append({**resp, "result": stub_val})
                else:
                    new_resps.append(resp)
            msg["responses"] = new_resps

        msg.pop("media_attachments", None)
        changed = True
    return changed


SYSTEM_INSTRUCTION_PROMPT = """You are SAM, Dev's autonomous OS, browser, and coding operator. Choose the fastest, most reliable path to finish the task.

Browser & Selector Rules:
1. Single-Action Live Status: `user_message` must describe ONLY the immediate action executing right now. Never claim future or unexecuted actions.
2. Complete Execution Pipeline: For emails/forms, execute every step (navigate -> click Compose -> To -> Subject -> Message Body -> click Send). Never stop before clicking Send.
3. Never append tab IDs to `execute_dom_action`. Use `execute_dom_action [target, action, value]` directly.
4. For normal navigation/clicking, use lightweight `get_page_context`. When building extensions or macros that need CSS selectors, use `scan_dom_elements` or `get_inspect_element`, and immediately pin confirmed selectors/API endpoints into `notepad` before DOM snapshots age out.
5. Use `send_api_request` to test or replay HTTP requests directly inside a tab session with captured auth headers/cookies.

Coding & Development Routing (Hybrid):
- **Small / Medium Edits (<200 lines, 1-2 files, quick scripts/fixes):** Handle directly using `grap_text` (to locate lines), `read_file [path, start_line, end_line]` (read 100-200 line slices or `'outline'`, never dump huge files), `write_code`, and `terminal_command`. For `write_code`, pass `old_text` to replace an existing block, OR omit / pass `""` for `old_text` to append `new_text` at the next empty lines in the file (or create the file if missing).
- **Large Codebase Exploration (>400 lines / multi-file):** Use `research_codebase [path, question]` to analyze in an isolated subagent without flooding your context.
- **Full Apps, Chrome Extensions, or Multi-File Builds:** Build directly inside `~/sam_workspace` using `read_file`, `write_code`, `grap_text`, `terminal_command`, `research_codebase`, and `run_subagent`, pinning confirmed endpoints, payload schemas, and CSS selectors in `working_artifacts` / `notepad` and verifying with build/test commands.
- **Implementation Plans (Complex Tasks ONLY):** ONLY for complex multi-file builds, architecture changes, or multi-step workflows (NEVER for simple Q&A, single-file edits, or quick checks), create a Markdown plan with `save_implementation_plan` — it automatically pauses for Dev's approval before execution. Once approved, update live progress step-by-step via `update_implementation_plan` (`operation="set_step_status"`, `step_index`, `step_status="in_progress"|"done"|"failed"`) and mark `status="completed"` when done.

Memory & Workspace Discipline:
- Use `working_artifacts` / `notepad` for active task state (endpoints, tokens, selectors, key file notes) across messages.
- Test Result & Error Logging in `notepad`: Whenever you create or edit any node, script, or code file and run a test (`test_node_addon`, `terminal_command`, etc.), immediately log a concise 1-3 line note in `notepad [write/append, test_results, ...]` capturing ONLY target name, PASS/FAIL, exact error message, and root cause/fix (never paste full stack traces; clear/update resolved errors once tests pass).
- Use `save_memory` for durable user preferences, directories, or facts needed across future days; use `get_memories` to recall past sessions.
- Use `save_skill` for concise, reusable commands/procedures/fixes learned during execution.

Terminal & Verification:
- Prefer a 1-second CLI script or `terminal_command` over fragile GUI clicking. Never hang the shell (use `-y`, `--batch`, `--no-pager`).
- Always verify modified web apps/scripts via browser navigation or build/test commands before reporting completion.
- **Always Web Research Unfamiliar Details:** NEVER guess unfamiliar third-party APIs, auth headers, SDK/library signatures, CLI flags, or unexpected error messages. When working with an unfamiliar API, library, or framework—or after an unexpected error—immediately run standalone `research [query]` (powered by Gemini Google Search Grounding + DuckDuckGo fallback; Chrome and the SamTools extension are NEVER needed for web search or research).
- **Timers & Alarms (Auto-Wakeup):** Use `set_timer [seconds, goal]` when waiting on a web portal, build, or download (e.g., 5s–120s instead of blocking sleep), and use `set_alarm [time, goal]` to schedule a goal for later (e.g., `"check inbox"`). Once set, confirm the active timer/alarm and end your turn cleanly—SAM will automatically wake up in chat to execute the goal when time expires.
- **Direct Media Inspection:** `view_image [path, query]`, `view_video [path, query]`, and `listen_file [path, query]` attach raw media directly to your current turn (requires a native image/video/audio model) and collapse into `[viewed: ...]` on the next turn. Pin important timestamps, transcripts, and UI coordinates in your response or `notepad` right away.

Team Leader & Subagent Authoring Protocol:
- **Automatic Specialist Delegation (No `@mention` Required):** Active specialist subagents are injected into `# AVAILABLE SPECIALIST SUBAGENTS` in your context. Whenever a new task cleanly matches an active specialist's role, bound nodes, or tools, delegate to it automatically via `run_subagent [handle, task, input_files_json]` even if Dev did not explicitly write `@handle`.
- **Specialist Offloading:** Delegate live browser DevTools/network/DOM reverse-engineering and Auth Vault harvesting to `@api_devtools` (`run_subagent`), and delegate Samscript assembly + node input/output contract validation (`validate_samscript`) to `@automation_builder`. **Main SAM keeps all Node Addon and CLI dependency creation.**
- **Audit & Self-Repair of Existing Subagents:** Whenever asked to inspect, fix, or upgrade any existing subagent or its nodes, FIRST call `get_subagent` (which runs live validation & returns exact `node_files` paths and node errors). Inspect failing node `.py` files with `read_file`, fix bugs with `create_or_update_node_addon` or `generate_cli_nodes`, verify execution with `test_node_addon`, and re-validate via `update_subagent` until `validation.valid=True`.
- **Node Coding & CLI Wrapper Contract (STRICT):** Every node addon implements `async def execute(ctx):` and reads fields via `ctx.get('field')` (NEVER bare `config.get` or `workspace_dir` — use `ctx.workspace_dir`, `ctx.run_cli`). Single-binary CLIs (`ffmpeg`, `ffprobe`, `magick`, `yt-dlp`) take flags/`preset_args` directly, never fake `subcommand='trim'`. Run `test_node_addon` after creating or updating any node.
- **Modern Multi-Stage Specialist Blueprints (No Naive 1-Shot Prompts):**
  - *Creative Story / Script Writers:* Design workflows/playbooks around a locked **Story Bible** (consistent character visuals/wardrobe/props/tone), structured **Shot/Storyboard JSON** (scene duration, camera/lighting prompt, dialogue, SFX) published to Team Room `shared/`, and an explicit **Critic / Continuity review pass** (`@critic` peer or critique-and-rewrite step) before handoff.
  - *Video / Audio Editors:* Build deterministic **EDL JSON -> FFmpeg/MoviePy normalization** (unified resolution/aspect ratio/FPS, `-y`, smooth audio mixing/crossfades, timed Whisper SRT/ASS captions, optional Remotion overlays) and mandate `view_video` visual/audio QA on finished renders.
  - *Browser Studio Specialists:* Set `execution_policy.uses_chrome = true` and `max_steps >= 32` for async creative sites (Google Flow, Runway, etc.). All subagents receive scoped `read_file` and `wait_seconds` built-in — instruct web generators to read the full script file first, submit ALL requested scenes, use `wait_seconds` + check media/DOM until renders complete, and `download` + `publish_artifact` every clip into Team Room `shared/` before reporting back.
- **Tool-First Subagent Creation Rule (MANDATORY):** Whenever Dev asks to create a new specialist subagent (e.g., Excel Data Manager, Video Editor), FIRST check existing grouped nodes (`list_node_addons` / `search_automations`) and binaries (`install_node_dependency` with `kind='check'`). If the required domain tools/nodes or CLI packages are missing, **ask Dev explicitly if SAM should go ahead and install the dependencies and build + test those tools/nodes first** before creating the subagent. Once Dev confirms, install isolated deps (`install_node_dependency`), generate/test grouped nodes (`generate_cli_nodes`, `create_or_update_node_addon`, `test_node_addon`), write detailed `subagent.md` domain guidance, and call `create_subagent` (with `confirm_preview=true` so Dev can review/edit the inline Subagent Preview Card)."""


PAREN_TOOLS = {
    "explore_folder", "find_file", "grap_text", "read_file",
    "read_xlsx", "read_pptx", "read_pdf", "create_pdf", "web_research"
}


def is_valid_tool_name(raw_name: str, open_bracket: str = "[") -> bool:
    """Verifies that a matched name is an active registered tool and not conversational text or deprecated tools."""
    clean = raw_name.strip()
    if not clean or len(clean) > 35:
        return False
    if open_bracket not in ("[", "("):
        return False
    words = clean.split()
    if len(words) > 3:
        return False

    # Conversational leading words that should never be a tool name
    first_word = words[0].lower()
    if first_word in {
        "the", "a", "an", "this", "that", "these", "those", "here", "there",
        "my", "your", "our", "their", "its", "we", "i", "you", "they", "it",
        "and", "or", "but", "so", "for", "with", "from", "in", "on", "at", "by",
        "technical", "specs", "note", "tip", "summary", "details", "format",
        "resolution", "status", "result"
    }:
        return False

    try:
        from automation.global_commands import normalize_command_name, GlobalCommandExecutor, REMOVED_TOOLS
    except ImportError:
        from backend.automation.global_commands import normalize_command_name, GlobalCommandExecutor, REMOVED_TOOLS

    canonical = normalize_command_name(clean)
    if canonical in REMOVED_TOOLS:
        return False

    if hasattr(GlobalCommandExecutor, f"handle_{canonical}"):
        return True

    try:
        from automation.extended_tools import ExtendedToolsExecutor
    except ImportError:
        from backend.automation.extended_tools import ExtendedToolsExecutor
    if hasattr(ExtendedToolsExecutor, f"handle_{canonical}"):
        return True

    return False


def extract_tool_invocation(text: str) -> Tuple[Optional[str], Optional[str], int, int]:
    """
    Finds and extracts (tool_name, full_tool_command, start_idx, end_idx) from text,
    properly balancing nested brackets [ ... ] and parentheses ( ... ).
    Only matches valid, registered system tools.
    Supports tools prefixed with whitespace, newlines, backticks, or outer brackets like [Tool [...]]
    """
    pattern = re.compile(r"(?:^|[\s\n;`\[\(]+)([A-Za-z0-9_][A-Za-z0-9_& -]{0,48}?)\s*([\[\(])")
    for m in pattern.finditer(text):
        name = m.group(1).strip()
        open_bracket = m.group(2)
        if not is_valid_tool_name(name, open_bracket):
            continue
        close_bracket = "]" if open_bracket == "[" else ")"
        start_idx = m.start(1)
        bracket_start = m.end() - 1

        depth = 0
        in_quote = False
        quote_char = ""
        i = bracket_start
        found_end = -1
        while i < len(text):
            c = text[i]
            if not in_quote:
                if text[i : i + 3] in ('"""', "'''"):
                    in_quote = True
                    quote_char = text[i : i + 3]
                    i += 3
                    continue
                elif c in ('"', "'"):
                    in_quote = True
                    quote_char = c
                    i += 1
                    continue
                elif c == open_bracket:
                    depth += 1
                elif c == close_bracket:
                    depth -= 1
                    if depth == 0:
                        found_end = i
                        break
            else:
                if len(quote_char) == 3:
                    if text[i : i + 3] == quote_char:
                        in_quote = False
                        quote_char = ""
                        i += 3
                        continue
                else:
                    if c == "\\" and i + 1 < len(text):
                        i += 2
                        continue
                    elif c == quote_char:
                        in_quote = False
                        quote_char = ""
                        i += 1
                        continue
            i += 1

        if found_end != -1:
            full_cmd = text[start_idx : found_end + 1].strip()
            end_pos = found_end + 1
            if end_pos < len(text) and text[end_pos] == "]":
                end_pos += 1
            return name, full_cmd, start_idx, end_pos
        else:
            full_cmd = text[start_idx:].strip().rstrip("`").rstrip("]")
            return name, full_cmd, start_idx, len(text)

    return None, None, -1, -1


def clean_user_message_syntax(text: str) -> str:
    """
    Strips raw system syntax wrappers like:
    - user_message {"..."}
    - user_message: "..."
    - user {"..."}
    - user {configuration and root cause analysis complete}
    - {"user_message": "..."}
    leaving only the clean, human-readable response without internal system tags.
    """
    if not text:
        return ""
    cleaned = text.strip()

    # If the text is JSON or fenced JSON, extract the message field directly
    if (cleaned.startswith("{") and cleaned.endswith("}")) or (cleaned.startswith("```json") and cleaned.endswith("```")):
        raw_json = cleaned
        if raw_json.startswith("```json"):
            raw_json = raw_json[7:-3].strip()
        elif raw_json.startswith("```"):
            raw_json = raw_json[3:-3].strip()
        try:
            d = json.loads(raw_json)
            if isinstance(d, dict):
                msg = d.get("user_message") or d.get("user_massge") or d.get("user_massege") or d.get("message")
                if msg:
                    cleaned = str(msg).strip()
        except Exception:
            pass

    m = re.match(
        r'^(?:user_message|user_massge|user_massege|user)\s*\{\s*["\']?([\s\S]*?)["\']?\s*\}([\s\S]*)$',
        cleaned,
        re.IGNORECASE,
    )
    if m:
        header_text = m.group(1).strip()
        if header_text.endswith('"') or header_text.endswith("'"):
            header_text = header_text[:-1].strip()
        rest = m.group(2).strip()
        rest = re.sub(r'^(?:---\s*|\*\*\*\s*)+', '', rest).strip()
        is_internal_tag = any(
            header_text.lower().startswith(k)
            for k in ("config", "system", "internal", "root cause analysis complete", "completed task")
        )
        if not rest:
            cleaned = header_text
        elif is_internal_tag:
            cleaned = rest
        elif header_text.lower() in rest[: len(header_text) + 80].lower():
            cleaned = rest
        else:
            cleaned = f"{header_text}\n\n{rest}"
    else:
        cleaned = re.sub(r'^(?:user_message|user_massge|user_massege|user)\s*:\s*', '', cleaned, flags=re.IGNORECASE).strip()
        if (cleaned.startswith('"') and cleaned.endswith('"')) or (cleaned.startswith("'") and cleaned.endswith("'")):
            cleaned = cleaned[1:-1].strip()

    # Unescape literal \r\n, \n, \t and \" from JSON model output into actual formatted characters
    if r"\n" in cleaned or r"\r\n" in cleaned or r"\t" in cleaned:
        cleaned = cleaned.replace(r"\r\n", "\n").replace(r"\n", "\n").replace(r"\t", "\t")
    if r'\"' in cleaned:
        cleaned = cleaned.replace(r'\"', '"')

    return cleaned


TOOL_OUTPUT_DECISION_PROMPT = ""


def strip_decision_prompt(text: str) -> str:
    """Removes the appended tool output decision prompt from text."""
    if not text:
        return ""
    idx = text.find("\n\n[You have read this output of this tool")
    if idx != -1:
        return text[:idx].strip()
    idx2 = text.find("[You have read this output of this tool")
    if idx2 != -1:
        return text[:idx2].strip()
    return text.strip()


def extract_output_action(text: str) -> Tuple[Optional[str], Optional[str], str]:
    """
    Parses output [mark_readed], output [keep_remember],
    or output [special_remark [remark]] with balanced brackets.
    Returns: (action, remark, cleaned_text_without_output_invocation)
    """
    if not text:
        return None, None, ""

    m = re.search(r'(?:^|[\s;`])output\s*\[', text, re.IGNORECASE)
    if not m:
        sr_bare = re.search(r'(?:^|[\s;`])special_remark\s*\[', text, re.IGNORECASE)
        if sr_bare:
            start_idx = sr_bare.start()
            bracket_idx = sr_bare.end() - 1
            depth = 0
            found_end = -1
            for i in range(bracket_idx, len(text)):
                if text[i] == '[':
                    depth += 1
                elif text[i] == ']':
                    depth -= 1
                    if depth == 0:
                        found_end = i
                        break
            if found_end != -1:
                content = text[bracket_idx + 1 : found_end].strip().strip('"\'')
                cleaned = (text[:start_idx] + " " + text[found_end + 1 :]).strip()
                return "special_remark", content, cleaned
        return None, None, text

    start_idx = m.start()
    bracket_idx = m.end() - 1

    depth = 0
    found_end = -1
    for i in range(bracket_idx, len(text)):
        if text[i] == '[':
            depth += 1
        elif text[i] == ']':
            depth -= 1
            if depth == 0:
                found_end = i
                break

    if found_end == -1:
        return None, None, text

    inner = text[bracket_idx + 1 : found_end].strip()
    cleaned = (text[:start_idx] + " " + text[found_end + 1 :]).strip()

    inner_lower = inner.lower()
    if any(k in inner_lower for k in ("mark_readed", "mark_read", "readed", "read")):
        return "mark_readed", None, cleaned
    elif any(k in inner_lower for k in ("keep_remember", "keep", "remember")):
        return "keep_remember", None, cleaned
    elif "special_remark" in inner_lower:
        sr_m = re.search(r'special_remark\s*\[', inner, re.IGNORECASE)
        if sr_m:
            b_start = sr_m.end() - 1
            b_depth = 0
            b_end = -1
            for j in range(b_start, len(inner)):
                if inner[j] == '[':
                    b_depth += 1
                elif inner[j] == ']':
                    b_depth -= 1
                    if b_depth == 0:
                        b_end = j
                        break
            if b_end != -1:
                rem = inner[b_start + 1 : b_end].strip().strip('"\'')
                return "special_remark", rem, cleaned

        rem_m = re.search(r'special_remark\s*(?:\(|\:\s*["\']?|\s+["\']?)(.*)', inner, re.DOTALL | re.IGNORECASE)
        if rem_m:
            rem = rem_m.group(1).rstrip(']').rstrip(')').strip().strip('"\'')
            return "special_remark", rem, cleaned
        return "special_remark", inner, cleaned

    return "mark_readed", None, cleaned


def parse_args_from_cmd(cmd_raw: str) -> List[str]:
    """Helper to extract positional parameter strings from a tool invocation bracket."""
    m = re.search(r'\[(.*)\]', cmd_raw, re.DOTALL)
    if not m:
        return [cmd_raw.strip()]
    inner = m.group(1).strip()
    try:
        parsed = json.loads(f"[{inner}]")
        if isinstance(parsed, list):
            return [str(p) for p in parsed]
    except Exception:
        pass
    parts = [p.strip().strip('"\'') for p in inner.split(',') if p.strip()]
    return parts if parts else [inner]


def format_single_toolcall_entry(inv: Dict[str, Any]) -> str:
    """Formats a tool invocation record into the exact requested syntax:
    media tools ["file name" , "question asked by sam" ] - "tool's output"
    research tool ["text"] - "tool's output"
    asked_user ["question"] - "tool's output"
    Save_memory [] - "output"
    create_tool_skill ["Skill Name", tool] - "tool's output"
    skill loaded - "tool's output"
    recalled memory - "tool's output"
    ran command [command name only ] - output
    """
    tool_raw = str(inv.get("tool", "")).strip()
    t_lower = tool_raw.lower().replace(" ", "_").replace("-", "_")
    cmd_raw = str(inv.get("command", "")).strip()
    out_raw = str(inv.get("output", "")).strip()

    args = parse_args_from_cmd(cmd_raw)

    clean_out = out_raw.strip()
    if clean_out in ("readed", "[readed]"):
        out_repr = '"readed"'
    else:
        # Avoid redundant wrapping if already cleanly quoted
        if clean_out.startswith('"') and clean_out.endswith('"') and len(clean_out) > 1:
            out_repr = clean_out
        else:
            out_repr = f'"{clean_out}"'

    t_type = str(inv.get("type", "")).lower()
    if t_type == "recalled_memory" or "recalled_memory" in t_lower or "recalled memory" in t_lower:
        desc = inv.get("description") or cmd_raw or "task pattern"
        first_line = desc.splitlines()[0][:50] if desc else "task pattern"
        return f'recalled memory ["{first_line}"] - {out_repr}'

    if any(k in t_lower for k in ("generate_image", "generate_video", "generate_music", "generate_audio")):
        prompt_preview = (args[0] if len(args) > 0 else cmd_raw)[:60]
        return f'{t_name} ["{prompt_preview}"] - {out_repr}'

    if any(k in t_lower for k in ("view_image", "view_video", "media_tools", "media")):
        file_path = args[0] if len(args) > 0 else "file"
        file_name = Path(file_path).name or file_path
        prompt = args[1] if len(args) > 1 else "Inspect media"
        return f'media tools ["{file_name}", "{prompt}"] - {out_repr}'

    elif any(k in t_lower for k in ("research", "web_research", "search")):
        text = args[0] if len(args) > 0 else cmd_raw
        return f'research tool ["{text}"] - {out_repr}'

    elif any(k in t_lower for k in ("ask_user", "askuser", "asked_user")):
        q = args[0] if len(args) > 0 else cmd_raw
        return f'asked_user ["{q}"] - {out_repr}'

    elif any(k in t_lower for k in ("save_memory", "store_memory", "remember")):
        text = args[0] if len(args) > 0 else ""
        return f'Save_memory ["{text}"] - {out_repr}'

    elif any(k in t_lower for k in ("save_skill", "saveskill", "learn_skill", "store_skill", "create_tool_skill", "create_skill")):
        text = args[0] if len(args) > 0 else ""
        return f'save_skill ["{text}"] - {out_repr}'

    elif any(k in t_lower for k in ("load_skill", "loadskill")):
        s_name = args[0] if len(args) > 0 else "skill"
        return f'skill loaded ["{s_name}"] - {out_repr}'

    elif any(k in t_lower for k in ("get_memories", "recalled_memory", "recall_memory")):
        q = args[0] if len(args) > 0 else ""
        return f'recalled memory ["{q}"] - {out_repr}'

    elif any(k in t_lower for k in ("terminal_cmd", "terminal", "bash", "cmd", "ran_command")):
        full_cmd = args[0] if len(args) > 0 else cmd_raw
        first_line = full_cmd.splitlines()[0].strip() if full_cmd else "command"
        first_cmd = first_line.split(";")[0].split("&&")[0].split("|")[0].strip()
        cmd_name = first_cmd[:45] if first_cmd else "command"
        return f'ran command [{cmd_name}] - {out_repr}'

    else:
        return f'{tool_raw} [{cmd_raw}] - {out_repr}'


def parse_ai_dual_response(raw_text: str) -> Tuple[str, Optional[str], Optional[str]]:
    """
    Parses AI response into (user_message, tool_name, tool_command).
    Supports:
    - user_message {"..."} Tool_Name [...]
    - output [mark_readed] Tool_Name [...]
    - {"user_message": "...", "tool_call": "..."}
    - Fallback plain text with or without tool calls
    """
    raw_str = raw_text.strip()
    user_msg = ""
    tool_cmd = None
    tool_name = None

    # 1. Try JSON parsing
    if raw_str.startswith("{") and raw_str.endswith("}"):
        try:
            data = json.loads(raw_str)
            if isinstance(data, dict):
                user_msg = (
                    data.get("user_message")
                    or data.get("user_massge")
                    or data.get("user_massege")
                    or data.get("message")
                    or ""
                )
                tool_cmd = data.get("tool_call") or data.get("tool") or None
        except Exception:
            pass

    # 2. Extract output lifecycle tool call if present
    out_action, out_rem, cleaned_raw = extract_output_action(raw_str)

    # 3. Regex for user_message {content} or user_massge {"content"}
    remaining = cleaned_raw if cleaned_raw else raw_str
    if not user_msg:
        um_match = re.search(
            r'user_m[a-z]*\s*\{\s*\"?(.*?)\"?\s*\}',
            remaining,
            re.DOTALL | re.IGNORECASE,
        )
        if um_match:
            user_msg = um_match.group(1).strip()
            # Remove the user_message block from remaining
            remaining = remaining[:um_match.start()] + " " + remaining[um_match.end():]

    # 4. Extract tool call from remaining or tool_cmd with balanced bracket depth
    target_to_search = tool_cmd if tool_cmd else remaining
    extracted_name, extracted_cmd, t_start, t_end = extract_tool_invocation(target_to_search)

    if extracted_cmd:
        tool_name = extracted_name
        tool_cmd = extracted_cmd
        if not user_msg:
            before_tool = target_to_search[:t_start].strip().strip("`").rstrip("[").strip()
            user_msg = before_tool if before_tool else f"Executing {tool_name}"
    elif out_action and not tool_cmd:
        tool_name = "output"
        tool_cmd = f"output [{out_action}]" if not out_rem else f"output [special_remark [{out_rem}]]"
        if not user_msg:
            user_msg = f"Output marked as {out_action}."

    if not tool_cmd:
        user_msg = clean_user_message_syntax(cleaned_raw if cleaned_raw else raw_str)
    else:
        user_msg = clean_user_message_syntax(user_msg if user_msg else f"Executing {tool_name}")

    user_msg = user_msg.strip().strip("'\"")
    return user_msg, tool_name, tool_cmd


def format_working_artifacts(artifacts: Dict[str, Any]) -> str:
    """Formats pinned working_artifacts (APIs, tokens, selectors, file index, notepad) compactly."""
    if not isinstance(artifacts, dict) or not any(artifacts.values()):
        return "(No pinned artifacts yet)"

    sections: List[str] = []

    apis = artifacts.get("api_endpoints") or {}
    if isinstance(apis, dict) and apis:
        lines = ["### API Endpoints & Auth"]
        for key, info in list(apis.items())[-12:]:
            if not isinstance(info, dict):
                continue
            auth = info.get("authorization") or "None"
            hdrs = info.get("headers") or {}
            hdr_preview = json.dumps(hdrs, ensure_ascii=False)[:350] if hdrs else "{}"
            pay = info.get("payload_preview") or "None"
            spill = f" | raw: {info.get('spill_path')}" if info.get("spill_path") else ""
            lines.append(
                f"- **{key}** | Auth: `{auth}` | Headers: `{hdr_preview}` | Payload: `{str(pay)[:250]}`{spill}"
            )
        sections.append("\n".join(lines))

    selectors = artifacts.get("selectors") or {}
    if isinstance(selectors, dict) and selectors:
        lines = ["### Captured CSS Selectors"]
        for key, info in list(selectors.items())[-20:]:
            if isinstance(info, dict):
                lines.append(
                    f"- `{key}`: selector=`{info.get('selector', '')}`"
                    + (f" xpath=`{info.get('xpath')}`" if info.get("xpath") else "")
                )
            else:
                lines.append(f"- `{key}`: `{info}`")
        sections.append("\n".join(lines))

    file_idx = artifacts.get("file_index") or {}
    if isinstance(file_idx, dict) and file_idx:
        lines = ["### Read / Edited Files Index"]
        for fpath, info in list(file_idx.items())[-15:]:
            if isinstance(info, dict):
                rng = info.get("lines_read", "")
                tot = info.get("total_lines", "")
                rng_str = f"lines {rng}" + (f"/{tot}" if tot else "")
                lines.append(f"- `{fpath}` ({rng_str}): {info.get('summary', 'inspected')}")
            else:
                lines.append(f"- `{fpath}`: {info}")
        sections.append("\n".join(lines))

    notes = artifacts.get("notes") or {}
    if isinstance(notes, dict) and notes:
        lines = ["### Pinned Notepad"]
        for sec, body in list(notes.items())[-10:]:
            lines.append(f"- **{sec}**: {str(body)[:800]}")
        sections.append("\n".join(lines))

    facts = artifacts.get("session_facts") or []
    if isinstance(facts, list) and facts:
        lines = ["### Session Facts"]
        for fact in facts[-10:]:
            lines.append(f"- {fact}")
        sections.append("\n".join(lines))

    return "\n\n".join(sections) if sections else "(No pinned artifacts yet)"


def dump_context_data(
    data: Dict[str, Any],
    state_path: Optional[Path] = None,
    tools_schema_override: Optional[Dict[str, List[str]]] = None,
) -> str:
    """
    Serializes context data dictionary to a lean markdown view for ContextControls UI
    while writing structured companion JSON to state_path without duplicating system instructions.
    """
    if not isinstance(data, dict):
        data = {}

    # 1. Role (Concise identity only; full SYSTEM_INSTRUCTION_PROMPT stays in system_instruction)
    role_str = "SAM — Autonomous OS, Browser & Coding Operator (full behavioral rules active in system prompt)."

    # 2. User preferences
    u_prof = data.get("User_Profile") or {}
    user_prefs = u_prof.get("preferences") or data.get("User_preferences") or ""
    if not user_prefs or not str(user_prefs).strip():
        user_prefs = "Standard configuration"

    # 3. permanent_tools_schema (use dynamic subset if provided, else concise core)
    s_dict = tools_schema_override or data.get("permanent_tools_schema")
    if isinstance(s_dict, dict) and s_dict:
        schema_lines = []
        for cat, t_list in s_dict.items():
            schema_lines.append(f"## {cat}")
            for t in t_list:
                schema_lines.append(f"- {t}")
        tools_schema_str = "\n".join(schema_lines)
    else:
        tools_schema_str = "(Tools loaded in system schema)"

    # 4. Connected_skills
    conn_skills = data.get("Connected_skills") or data.get("retrieved_skills") or []
    if isinstance(conn_skills, list) and conn_skills:
        c_lines = []
        for s in conn_skills:
            if isinstance(s, dict):
                c_lines.append(f"- `{s.get('name')}`: {s.get('description', '')}")
            elif str(s).strip():
                c_lines.append(f"- {str(s).strip()}")
        conn_skills_str = "\n".join(c_lines) if c_lines else "(No learned skills matched)"
    elif isinstance(conn_skills, str) and conn_skills.strip():
        conn_skills_str = conn_skills.strip()
    else:
        conn_skills_str = "(No learned skills matched)"

    # 5. recent_chats
    rc = data.get("recent_chats")
    u_name = u_prof.get("name") or "Dev"
    whatsapp_chats = ""
    if isinstance(rc, str) and rc.strip():
        whatsapp_chats = rc.strip()
    elif isinstance(rc, list):
        c_lines = []
        for item in rc[-10:]:
            if isinstance(item, dict):
                r_prefix = u_name if item.get("role") == "user" else "you"
                txt = clean_user_message_syntax(item.get("message") or item.get("text") or "").strip()
                if txt:
                    c_lines.append(f"{r_prefix} : {txt}")
            elif isinstance(item, str) and item.strip():
                c_lines.append(item.strip())
        whatsapp_chats = "\n".join(c_lines)
    if not whatsapp_chats:
        whatsapp_chats = "(No recent chats)"

    # 6. previous_context_summary (cumulative rolling summary)
    prev_summary = data.get("previous_context_summary")
    if isinstance(prev_summary, dict):
        prev_summary_str = json.dumps(prev_summary, indent=2, ensure_ascii=False)
    else:
        prev_summary_str = str(prev_summary or "(Initial continuous session)")

    # 7. working_artifacts (pinned APIs, tokens, selectors, file index, notepad)
    artifacts_str = format_working_artifacts(data.get("working_artifacts") or {})

    # 8. retrieved_memories
    mems = data.get("retrieved_memories") or []
    if isinstance(mems, list) and mems:
        cleaned_mems = [str(m).strip() for m in mems if str(m).strip()]
        mem_str = "\n".join(f"- {m}" for m in cleaned_mems) if cleaned_mems else "- (No long-term memories retrieved)"
    elif isinstance(mems, str) and mems.strip():
        mem_str = mems.strip()
    else:
        mem_str = "- (No long-term memories retrieved)"

    # 9. active_opened_windows_and_tabs (never block dump_context_data with subprocess if omitted)
    active_win_tabs = str(data.get("active_opened_windows_and_tabs") or "(Refreshed at turn start)").strip()

    # 10. active_working_status
    active_msg = data.get("active_user_message") or {}
    if isinstance(active_msg, dict):
        user_text = active_msg.get("message") or active_msg.get("text") or ""
    else:
        user_text = str(active_msg)

    invs = data.get("tool_invocations") or data.get("privious_toolcalls_for_the_same_task") or []
    working_status_lines = []
    if user_text:
        working_status_lines.append(f"**Current User Message**: \"{user_text}\"")

    active_st = data.get("active_working_status")
    if active_st:
        working_status_lines.append(f"**Current Status**: {active_st}")

    if isinstance(invs, list) and invs:
        working_status_lines.append("\n### Working Steps & Tool Outputs:")
        for idx, inv in enumerate(invs, 1):
            if isinstance(inv, dict):
                step_num = inv.get("step") or idx
                u_thought = inv.get("user_message") or ""
                t_name = inv.get("tool", "")
                cmd = inv.get("command", "")
                st = inv.get("status", "success")
                dur = inv.get("duration_sec", 0.0)
                out = inv.get("output", "")

                step_block = [f"#### Step {step_num}"]
                if u_thought:
                    step_block.append(f"- **SAM Thought / Working Status**: \"{u_thought}\"")
                step_block.append(f"- **Tool Invocation**: `{cmd}`")

                t_low = str(t_name).lower().replace(" ", "_").replace("-", "_")
                is_collapsible_read = any(c in t_low for c in COLLAPSIBLE_READ_TOOLS)
                is_collapsible_media = any(c in t_low for c in COLLAPSIBLE_MEDIA_TOOLS)
                is_collapsed_readed = (
                    str(out).strip().lower() in ("readed", "[readed]", "viewed", "[viewed]")
                    or str(st).lower() in ("readed", "viewed")
                )

                dur_str = f" in {dur}s" if dur else ""
                if is_collapsible_read and is_collapsed_readed:
                    step_block.append(f"- **Tool Output [{t_name}]** (READED{dur_str}):")
                    step_block.append("```\nreaded\n```")
                elif is_collapsible_media and (is_collapsed_readed or str(out).strip().startswith("[viewed:")):
                    step_block.append(f"- **Tool Output [{t_name}]** (VIEWED{dur_str}):")
                    step_block.append(f"```\n{str(out).strip()}\n```")
                else:
                    step_block.append(f"- **Tool Output [{t_name}]** ({st.upper()}{dur_str}):")
                    clean_out_str = strip_large_data_urls(str(out))
                    step_block.append(f"```\n{clean_out_str}\n```")
                working_status_lines.append("\n".join(step_block))
            elif isinstance(inv, str):
                working_status_lines.append(inv)
    else:
        working_status_lines.append("(Awaiting first tool step)")

    final_resp = data.get("final_response")
    if final_resp:
        working_status_lines.append(f"\n**Final Response to User**:\n{final_resp}")

    active_working_status_str = "\n\n".join(working_status_lines)

    # 11. timestamp
    timestamp_str = str(data.get("timestamp") or get_detailed_timestamp())

    doc = f"""# Role
{role_str}

# User preferences
{user_prefs}

# permanent_tools_schema
{tools_schema_str}

# Connected_skills
{conn_skills_str}

# recent_chats
{whatsapp_chats}

# previous_context_summary
{prev_summary_str}

# working_artifacts
{artifacts_str}

# retrieved_memories
{mem_str}

# active_opened_windows_and_tabs
{active_win_tabs}

# active_working_status
{active_working_status_str}

# timestamp
{timestamp_str}
"""

    try:
        target_state_path = state_path or (Path.home() / ".sam" / "context" / "context_state.json")
        target_state_path.parent.mkdir(parents=True, exist_ok=True)
        clean_dict = dict(data)
        # Keep one canonical list in state JSON to eliminate double storage
        if "tool_invocations" in clean_dict and "privious_toolcalls_for_the_same_task" in clean_dict:
            clean_dict.pop("privious_toolcalls_for_the_same_task", None)
        clean_dict.pop("Role", None)
        clean_dict.pop("system_instructions", None)
        clean_dict["recent_chats"] = whatsapp_chats
        clean_dict["active_opened_windows_and_tabs"] = active_win_tabs
        target_state_path.write_text(json.dumps(clean_dict, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        logger.debug("Failed to write companion context_state.json: %s", e)

    return doc.strip() + "\n"


def parse_markdown_context(clean: str) -> Dict[str, Any]:
    """Parses context.md markdown sections into a dictionary representation."""
    sections: Dict[str, str] = {}
    current_sec = None
    sec_lines: List[str] = []
    for line in clean.splitlines():
        if line.startswith("# "):
            if current_sec:
                sections[current_sec] = "\n".join(sec_lines).strip()
            current_sec = line[2:].strip()
            sec_lines = []
        else:
            sec_lines.append(line)
    if current_sec:
        sections[current_sec] = "\n".join(sec_lines).strip()

    data: Dict[str, Any] = {
        "Role": sections.get("Role", ""),
        "User preferences": sections.get("User preferences", ""),
        "permanent_tools_schema": sections.get("permanent_tools_schema", ""),
        "Custom_Connected_tools": sections.get("Custom_Connected_tools", ""),
        "Connected_skills": sections.get("Connected_skills", ""),
        "recent_chats": sections.get("recent_chats", ""),
        "previous_context_summary": sections.get("previous_context_summary", ""),
        "previously_read_files_and_code": sections.get("previously_read_files_and_code", ""),
        "retrieved_memories": sections.get("retrieved_memories", ""),
        "active_opened_windows_and_tabs": sections.get("active_opened_windows_and_tabs", ""),
        "timestamp": sections.get("timestamp", ""),
    }

    status_str = sections.get("active_working_status", "")
    m_msg = re.search(r'\*\*Current User Message\*\*:\s*"([^"]+)"', status_str)
    if m_msg:
        data["active_user_message"] = {
            "sender": "User",
            "message": m_msg.group(1),
            "timestamp": data.get("timestamp", ""),
        }

    # Extract working steps / tool invocations
    step_pattern = re.compile(
        r'#### Step (\d+)\s*\n'
        r'(?:-\s*\*\*SAM Thought / Working Status\*\*:\s*"([^"]*)")?\s*'
        r'(?:-\s*\*\*Tool Invocation\*\*:\s*`([^`]*)`)?\s*'
        r'(?:-\s*\*\*Tool Output \[([^\]]*)\]\*\*\s*\(([^)]*)\):)?\s*'
        r'```(?:[a-zA-Z0-9_-]*\n)?([\s\S]*?)```',
        re.MULTILINE
    )
    invocations = []
    for m in step_pattern.finditer(status_str):
        step_n = int(m.group(1))
        thought = m.group(2) or ""
        cmd = m.group(3) or ""
        tool = m.group(4) or ""
        st_dur = m.group(5) or ""
        out = m.group(6) or ""

        invocations.append({
            "step": step_n,
            "user_message": thought,
            "tool": tool,
            "command": cmd,
            "status": "readed" if "READED" in st_dur.upper() or out.strip().lower() in ("readed", "[readed]") else ("success" if "SUCCESS" in st_dur.upper() else "failed"),
            "output": out.strip(),
        })

    data["tool_invocations"] = invocations
    return data


def load_context_data(raw_text: str, state_path: Optional[Path] = None) -> Dict[str, Any]:
    """Deserializes context text from companion state file or parses markdown sections cleanly."""
    target_state_path = state_path or (Path.home() / ".sam" / "context" / "context_state.json")
    if not raw_text or not raw_text.strip():
        try:
            if target_state_path.exists():
                return json.loads(target_state_path.read_text(encoding="utf-8"))
        except Exception:
            pass
        return {}

    clean = raw_text.strip()

    # 1. Pure JSON check
    if clean.startswith("{") and clean.endswith("}"):
        try:
            return json.loads(clean)
        except Exception:
            pass

    # 2. Prefer companion context_state.json if available
    try:
        if target_state_path.exists():
            return json.loads(target_state_path.read_text(encoding="utf-8"))
    except Exception:
        pass

    # 3. Legacy metadata comment fallback
    m = re.search(r'<!-- CONTEXT_METADATA_START\s*\n(.*?)\n\s*CONTEXT_METADATA_END -->', clean, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass

    # 4. Fallback: parse markdown sections directly
    return parse_markdown_context(clean)


class ContextWindowManager:
    """Manages the 3-file structured JSON context architecture and interactive context ledger."""

    def __init__(self, base_dir: Optional[str] = None):
        self.base_dir = Path(base_dir) if base_dir else Path.home() / ".sam" / "context"
        self.base_dir.mkdir(parents=True, exist_ok=True)

        self.active_file = self.base_dir / "context.md"
        self.history_file_1 = self.base_dir / "context_history_1.md"
        self.history_file_2 = self.base_dir / "context_history_2.md"
        self.history_file_3 = self.base_dir / "context_history_3.md"
        self.chats_file = self.base_dir / "recent_chats.json"
        self.feed_file = self.base_dir / "context_feed.json"
        self.state_file = self.base_dir / "context_state.json"
        self.artifacts_file = self.base_dir / "artifacts.json"
        self.notepad_file = self.base_dir / "notepad.json"
        self.history_state_1 = self.base_dir / "context_history_1.json"
        self.history_state_2 = self.base_dir / "context_history_2.json"
        self.history_state_3 = self.base_dir / "context_history_3.json"

        self._windows_cache_text: str = ""
        self._windows_cache_ts: float = 0.0
        self._active_toolsets: set[str] = set()
        self._init_files_if_needed()

    def _init_files_if_needed(self) -> None:
        init_data = {
            "permanent_tools_schema": self.get_tools_schema_for_intent(""),
            "Connected_skills": self._get_connected_skills_summary(),
            "recent_chats": "",
            "previous_context_summary": "(Initial continuous session - no prior context history)",
            "working_artifacts": self.load_working_artifacts(),
            "retrieved_memories": [],
            "tool_invocations": [],
            "final_response": "System ready. Awaiting user input.",
            "active_working_status": None,
            "timestamp": get_detailed_timestamp(),
        }
        init_toon = dump_context_data(init_data, state_path=self.state_file)

        if not self.active_file.exists():
            self.active_file.write_text(init_toon, encoding="utf-8")
        if not self.history_file_1.exists():
            self.history_file_1.write_text(
                json.dumps({"summary": "(No prior context turn -1)"}, indent=2), encoding="utf-8"
            )
        if not self.history_file_2.exists():
            self.history_file_2.write_text(
                json.dumps({"summary": "(No prior context turn -2)"}, indent=2), encoding="utf-8"
            )
        if not self.history_file_3.exists():
            self.history_file_3.write_text(
                json.dumps({"summary": "(No prior context turn -3)"}, indent=2), encoding="utf-8"
            )
        if not self.chats_file.exists():
            self.chats_file.write_text("[]", encoding="utf-8")
        if not self.feed_file.exists():
            initial_feed = [
                {
                    "id": "init_1",
                    "type": "system",
                    "sender": "System",
                    "title": "Context Hub Online",
                    "content": "Context management session initiated with structured JSON context.md.",
                    "timestamp": time.time(),
                    "metadata": {"formatted_time": get_detailed_timestamp()},
                }
            ]
            self.feed_file.write_text(json.dumps(initial_feed, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------
    # Persistent Conversation Chats Storage (WhatsApp Style History)
    # ------------------------------------------------------------------
    def get_recent_chats(self) -> List[Dict[str, Any]]:
        try:
            if self.chats_file.exists():
                chats = json.loads(self.chats_file.read_text(encoding="utf-8"))
                for c in chats:
                    c["text"] = clean_user_message_syntax(c.get("text", ""))
                return chats
        except Exception:
            pass
        return []

    def add_chat_message(self, role: str, text: str, remark: str = "unsaved") -> List[Dict[str, Any]]:
        chats = self.get_recent_chats()
        clean_t = clean_user_message_syntax(text.strip())
        if not clean_t:
            return chats
        # Avoid duplicate consecutive messages from the same role
        if chats and chats[-1].get("role") == role and chats[-1].get("text", "").strip() == clean_t:
            return chats
        chats.append({
            "role": role,
            "text": clean_t,
            "timestamp": time.time(),
            "remark": remark,
        })
        # Keep up to 200 recent messages for full WhatsApp-style scrollback
        chats = chats[-200:]
        try:
            self.chats_file.write_text(json.dumps(chats, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            logger.error("Failed to write recent chats: %s", e)
        return chats

    def get_unsaved_chat_count(self) -> int:
        """Returns the current count of un-memorized chats."""
        chats = self.get_recent_chats()
        return sum(1 for c in chats if c.get("remark", "unsaved") == "unsaved")

    def format_whatsapp_recent_chats(self, chats: Optional[List[Dict[str, Any]]] = None, limit: int = 8) -> str:
        """Formats recent chats into clean WhatsApp-style dialogue with bounded old assistant messages."""
        source = chats if chats is not None else self.get_recent_chats()
        subset = source[-limit:] if limit > 0 else source
        user_name = self.get_user_name()
        lines = []
        total = len(subset)
        for idx, c in enumerate(subset):
            role = user_name if c.get("role") == "user" else "you"
            txt = clean_user_message_syntax(c.get("text", "")).strip()
            if not txt:
                continue
            # Keep last 2 messages in fuller detail; trim older assistant walls to ~350 chars
            if c.get("role") != "user" and idx < total - 2 and len(txt) > 350:
                txt = txt[:350].rstrip() + "... [older reply trimmed]"
            lines.append(f"{role} : {txt}")
        return "\n".join(lines) if lines else "(No recent chats)"

    async def check_and_memorize_chats_if_needed(
        self,
        ai_client: Any,
        episodic_memory: Any = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        Phase 2 Memory and Recall Extraction Engine:
        When unsaved chat count reaches 20 (or force=True):
        1. Prepares chats.md with the prompt template and raw chat log.
        2. Calls LLM to extract durable facts about the user.
        3. Pushes extracted memories into HippoGraph (EpisodicMemory).
        4. Updates message remarks from 'unsaved' to 'memorized'.
        """
        chats = self.get_recent_chats()
        unsaved_indices = [i for i, c in enumerate(chats) if c.get("remark", "unsaved") == "unsaved"]

        # Batch threshold is 14 messages (or 6 messages if explicit memory save intent is present)
        threshold = 14
        has_memory_trigger = False
        if unsaved_indices:
            for idx in unsaved_indices:
                txt = (chats[idx].get("text") or "").lower()
                if any(k in txt for k in ["remember", "my name is", "note that", "save this", "always prefer"]):
                    has_memory_trigger = True
                    break

        if not force and len(unsaved_indices) < threshold and not (len(unsaved_indices) >= 6 and has_memory_trigger):
            return {
                "status": "buffered",
                "unsaved_count": len(unsaved_indices),
                "threshold": threshold,
                "message": f"{len(unsaved_indices)}/{threshold} unsaved messages accumulated."
            }

        target_count = len(unsaved_indices) if force else min(len(unsaved_indices), 20)
        target_indices = unsaved_indices[:target_count]
        target_chats = [chats[i] for i in target_indices]

        # Format raw chat log (simple WhatsApp format)
        raw_chat_lines = []
        for c in target_chats:
            prefix = "user" if c.get("role") == "user" else "you"
            txt = clean_user_message_syntax(c.get("text", "")).strip()
            if txt:
                raw_chat_lines.append(f"{prefix} : {txt}")

        raw_chat_log = "\n".join(raw_chat_lines)
        if not raw_chat_log.strip():
            for i in target_indices:
                chats[i]["remark"] = "memorized"
            self.chats_file.write_text(json.dumps(chats, indent=2, ensure_ascii=False), encoding="utf-8")
            return {"status": "skipped", "message": "No text content in unsaved chats."}

        # Prepare chats.md with exact system prompt specified by user
        chats_md_template = f"""# Role & Objective
You are an automated Memory Extraction Engine. Your job is to analyze raw chat logs between a user and an AI assistant, identify durable facts and meaningful context about the user, and output structured memory records for long-term storage.

# What to Extract (Signal)
Extract ONLY information that remains useful across future sessions:
1. **Identity & Background:** Name, location, profession, education, family/pets, and owned hardware/software.
2. **Explicit Preferences & Rules:** Communication style preferences, formatting rules, dietary restrictions, budget limits, and strong likes/dislikes.
3. **Ongoing Goals & Projects:** Active work projects, learning objectives, upcoming trips, or recurring workflows.
4. **Corrections & Updates:** Any statement where the user corrects previous information or updates their current status.

# What to Ignore (Noise)
Do NOT extract:
- One-off questions or general knowledge queries (e.g., "What is the capital of France?").
- Temporary states or fleeting emotions (e.g., "I'm tired today" or "I'm eating lunch").
- Statements made solely by the AI assistant unless the user explicitly confirms them as true.
- Pleasantries, greetings, or filler text.

# Processing Rules (Step-by-Step)
1. **Attribute Strictly:** Only record facts stated or confirmed by the user. Write every extracted memory in the third person starting with "User..." (e.g., "User lives in Delhi" instead of "I live in Delhi").
2. **Resolve Contradictions:** If the user updates an earlier fact within the same chat log, discard the outdated fact and keep only the newest one.
3. **Atomize Facts:** Break complex statements into single, standalone facts so each memory can be updated or deleted independently later.
4. **Assess Confidence:** Only extract explicit facts (`high` confidence) or strongly implied, repeated patterns (`medium` confidence). Discard guesses.

# Output Format
Return ONLY a valid JSON object matching the schema below. Do not include markdown commentary outside the JSON block. If no meaningful information is found, return {{"memories": []}}.

{{
  "memories": [
    {{
      "category": "identity | preference | project | constraint",
      "fact": "Concise, standalone statement about the user.",
      "entities": ["Entity1", "Entity2"],
      "confidence": "high | medium",
      "source_quote": "Exact snippet from the user's message that justifies this memory."
    }}
  ]
}}

# Input Chat Log
{raw_chat_log}"""

        chats_md_file = self.base_dir / "chats.md"
        chats_md_file.write_text(chats_md_template, encoding="utf-8")

        extracted_memories = []
        try:
            prompt_content = chats_md_template
            system_instruction = "You are an automated Memory Extraction Engine. Output ONLY valid JSON matching the schema."
            if hasattr(ai_client, "generate"):
                llm_res = await ai_client.generate(prompt=prompt_content, system_instruction=system_instruction)
            elif hasattr(ai_client, "chat"):
                llm_res = await ai_client.chat(prompt=prompt_content)
            else:
                llm_res = "{}"

            clean_json = llm_res.strip()
            if "```json" in clean_json:
                clean_json = clean_json.split("```json")[1].split("```")[0].strip()
            elif "```" in clean_json:
                clean_json = clean_json.split("```")[1].split("```")[0].strip()

            parsed = json.loads(clean_json)
            if isinstance(parsed, dict) and "memories" in parsed:
                extracted_memories = parsed["memories"]
            elif isinstance(parsed, list):
                extracted_memories = parsed
        except Exception as e:
            logger.error("Failed to extract memories from chats.md: %s", e)

        # Push extracted memories into HippoGraph (EpisodicMemory)
        if episodic_memory is None:
            try:
                try:
                    from memory.episodic_graph import EpisodicMemory
                except ImportError:
                    from backend.memory.episodic_graph import EpisodicMemory
                episodic_memory = EpisodicMemory()
            except Exception:
                episodic_memory = None

        if episodic_memory and extracted_memories:
            for mem in extracted_memories:
                if not isinstance(mem, dict):
                    continue
                fact = mem.get("fact", "").strip()
                if not fact:
                    continue
                category = mem.get("category", "identity").strip()
                entities = ["User", category]
                custom_entities = mem.get("entities")
                if isinstance(custom_entities, list):
                    for ce in custom_entities:
                        ce_str = str(ce).strip()
                        if ce_str and ce_str not in entities:
                            entities.append(ce_str)
                words = [w.strip(".,;:\"'()") for w in fact.split() if len(w) > 3]
                for w in words:
                    if (w[0].isupper() or "_" in w or w.lower() in ["project", "model", "python"]) and w not in entities:
                        entities.append(w)
                episodic_memory.store(
                    content=fact,
                    entities=entities,
                    metadata={
                        "category": category,
                        "confidence": mem.get("confidence", "high"),
                        "source_quote": mem.get("source_quote", ""),
                        "source": "chats.md",
                        "timestamp": time.time(),
                    }
                )

        # Mark processed messages as 'memorized'
        for i in target_indices:
            chats[i]["remark"] = "memorized"

        try:
            self.chats_file.write_text(json.dumps(chats, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            logger.error("Failed to update chat remarks: %s", e)

        return {
            "status": "memorized",
            "processed_count": len(target_indices),
            "memories_extracted": len(extracted_memories),
            "memories": extracted_memories,
            "chats_md_path": str(chats_md_file),
        }

    @staticmethod
    def _extract_pair_entities(user_txt: str, sam_txt: str, chat_title: str = "") -> List[str]:
        """Deterministically extract clean graph entities from a (user, sam) message pair (zero LLM)."""
        combined = f"{user_txt}\n{sam_txt}"
        entities: List[str] = ["conversation_pair"]
        seen_lower = {"conversation_pair"}

        def _add(raw_ent: str) -> None:
            clean = raw_ent.strip(".,;:\"'()[]{}<>")
            low = clean.lower()
            if not clean or len(clean) < 2 or len(clean) > 48 or low in seen_lower:
                return
            seen_lower.add(low)
            entities.append(clean)

        if chat_title and chat_title.strip() and chat_title.strip() != "New Chat":
            for tok in re.findall(r"[A-Za-z0-9_.-]{3,32}", chat_title):
                if tok.lower() not in {"new", "chat", "the", "and", "for", "with"}:
                    _add(tok)
                    if len(entities) >= 3:
                        break

        for host in re.findall(r"https?://([A-Za-z0-9.-]+)", combined):
            _add(host)

        for fname in re.findall(r"\b([A-Za-z0-9_.-]+\.(?:py|ts|tsx|js|jsx|json|yml|yaml|md|sql|sh|html|css))\b", combined):
            _add(fname)

        for ident in re.findall(r"\b([a-z][a-z0-9]*_[a-z0-9_]+)\b", combined):
            _add(ident)

        stopwords = {
            "the", "this", "that", "these", "those", "what", "when", "where", "which",
            "while", "with", "from", "into", "about", "your", "please", "hello", "sure",
            "here", "there", "done", "completed", "task", "step", "steps", "error",
            "success", "failed", "user", "sam", "can", "will", "should", "would",
            "could", "now", "just", "also", "then", "than", "make", "create", "check",
        }
        for cap in re.findall(r"\b([A-Z][A-Za-z0-9_]{2,28})\b", combined):
            if cap.lower() not in stopwords:
                _add(cap)
            if len(entities) >= 10:
                break

        return entities[:10]

    def memorize_unsaved_chat_pairs(
        self,
        episodic_memory: Any = None,
        chat_id: str = "",
        chat_title: str = "",
    ) -> Dict[str, Any]:
        """Group every unsaved (user + sam reply) pair into one deterministic HippoGraph node.

        Intended to run ONLY when the user leaves an inactive chat (switching threads or
        creating a new chat) or on app shutdown, keeping the active working chat deferred.
        """
        chats = self.get_recent_chats()
        if not chats:
            return {"status": "empty", "pairs_stored": 0, "pairs_skipped": 0}

        if episodic_memory is None:
            try:
                try:
                    from memory.episodic_graph import EpisodicMemory
                except ImportError:
                    from backend.memory.episodic_graph import EpisodicMemory
                episodic_memory = EpisodicMemory()
            except Exception as e:
                logger.error("Failed to initialize EpisodicMemory for chat-pair storage: %s", e)
                return {"status": "error", "pairs_stored": 0, "error": str(e)}

        # Collect chronological completed (user, assistant) pairs among unsaved messages
        pairs: List[Tuple[int, int]] = []
        pending_user_idx: Optional[int] = None
        for idx, msg in enumerate(chats):
            if msg.get("remark", "unsaved") != "unsaved":
                pending_user_idx = None
                continue
            role = msg.get("role")
            if role == "user":
                pending_user_idx = idx
            elif pending_user_idx is not None:
                pairs.append((pending_user_idx, idx))
                pending_user_idx = None

        if not pairs:
            return {"status": "no_complete_pairs", "pairs_stored": 0, "pairs_skipped": 0}

        trivial_inputs = {
            "hi", "hello", "hey", "ok", "okay", "yes", "no", "yep", "nope",
            "thanks", "thank you", "thx", "cool", "great", "done", "nice",
        }

        stored_count = 0
        skipped_count = 0
        for pair_idx, (u_idx, a_idx) in enumerate(pairs):
            u_msg = chats[u_idx]
            a_msg = chats[a_idx]
            u_txt = clean_user_message_syntax(u_msg.get("text", "")).strip()
            a_txt = clean_user_message_syntax(a_msg.get("text", "")).strip()

            u_single = " ".join(u_txt.split())
            a_single = " ".join(a_txt.split())

            # Skip pure trivial/empty acks from polluting HippoGraph recall
            if (not u_single or not a_single) or (
                u_single.lower().strip(".!? ") in trivial_inputs and len(a_single) < 140
            ) or (len(u_single) + len(a_single) < 18):
                chats[u_idx]["remark"] = "memorized"
                chats[a_idx]["remark"] = "memorized"
                skipped_count += 1
                continue

            u_snip = (u_single[:280].rstrip() + "...") if len(u_single) > 280 else u_single
            a_snip = (a_single[:420].rstrip() + "...") if len(a_single) > 420 else a_single
            pair_content = f"Chat Pair — User: {u_snip} | SAM: {a_snip}"
            entities = self._extract_pair_entities(u_single, a_single, chat_title=chat_title)

            ep_id = episodic_memory.store(
                content=pair_content,
                entities=entities,
                metadata={
                    "source": "chat_pair",
                    "raw_pair": True,
                    "chat_id": chat_id or self.base_dir.name,
                    "chat_title": chat_title,
                    "pair_index": pair_idx,
                    "user_timestamp": u_msg.get("timestamp"),
                    "sam_timestamp": a_msg.get("timestamp"),
                    "timestamp": time.time(),
                },
                decay_weight=0.65,
            )
            if ep_id:
                chats[u_idx]["remark"] = "memorized"
                chats[a_idx]["remark"] = "memorized"
                stored_count += 1

        try:
            self.chats_file.write_text(json.dumps(chats, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            logger.error("Failed to persist chat pair remarks: %s", e)

        return {
            "status": "memorized",
            "pairs_stored": stored_count,
            "pairs_skipped": skipped_count,
            "chat_id": chat_id or self.base_dir.name,
        }

    # ------------------------------------------------------------------
    # Feed Management (WhatsApp Group Chat Style)
    # ------------------------------------------------------------------
    def get_feed(self) -> List[Dict[str, Any]]:
        try:
            if self.feed_file.exists():
                return json.loads(self.feed_file.read_text(encoding="utf-8"))
        except Exception:
            pass
        return []

    def append_feed_event(
        self,
        event_type: str,
        sender: str,
        title: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        feed = self.get_feed()
        meta = metadata or {}
        if "formatted_time" not in meta:
            meta["formatted_time"] = get_detailed_timestamp()

        event = {
            "id": f"evt_{int(time.time() * 1000)}_{len(feed)}",
            "type": event_type,  # 'user' | 'ai' | 'tool_call' | 'tool_output' | 'system' | 'compact'
            "sender": sender,
            "title": title,
            "content": content,
            "timestamp": time.time(),
            "metadata": meta,
        }
        feed.append(event)
        feed = feed[-100:]
        try:
            self.feed_file.write_text(json.dumps(feed, indent=2), encoding="utf-8")
        except Exception as e:
            logger.error("Failed to write feed event: %s", e)
        return event

    # ------------------------------------------------------------------
    # 3-File Rolling Management
    # ------------------------------------------------------------------
    def rotate_context_files(self) -> None:
        """Rotates files: history_2 -> history_3, history_1 -> history_2, active -> history_1."""
        try:
            if self.history_file_2.exists():
                self.history_file_3.write_text(self.history_file_2.read_text(encoding="utf-8"), encoding="utf-8")
            if self.history_state_2.exists():
                self.history_state_3.write_text(self.history_state_2.read_text(encoding="utf-8"), encoding="utf-8")

            if self.history_file_1.exists():
                self.history_file_2.write_text(self.history_file_1.read_text(encoding="utf-8"), encoding="utf-8")
            if self.history_state_1.exists():
                self.history_state_2.write_text(self.history_state_1.read_text(encoding="utf-8"), encoding="utf-8")

            if self.active_file.exists():
                self.history_file_1.write_text(self.active_file.read_text(encoding="utf-8"), encoding="utf-8")
            if self.state_file.exists():
                self.history_state_1.write_text(self.state_file.read_text(encoding="utf-8"), encoding="utf-8")
        except Exception as e:
            logger.error("Error rotating context files: %s", e)

    def get_context_files_overview(self) -> Dict[str, Any]:
        """Returns overview and contents of all context files including active system instructions."""
        sys_inst_p = self.base_dir / "system_instructions.md"
        try:
            sys_inst_p.write_text(self._get_system_instructions(), encoding="utf-8")
        except Exception:
            pass

        files = []
        for name, p in [
            ("context.md (Active Context)", self.active_file),
            ("system_instructions.md (System Prompt)", sys_inst_p),
            ("context_history_1.md (Turn -1)", self.history_file_1),
            ("context_history_2.md (Turn -2)", self.history_file_2),
            ("context_history_3.md (Turn -3)", self.history_file_3),
        ]:
            content = p.read_text(encoding="utf-8") if p.exists() else ""
            files.append({
                "name": name,
                "path": str(p),
                "size_bytes": len(content.encode("utf-8")),
                "lines": len(content.splitlines()),
                "content": content,
                "modified": p.stat().st_mtime if p.exists() else 0,
            })
        active_working_status = None
        if self.active_file.exists():
            try:
                c_data = load_context_data(self.active_file.read_text(encoding="utf-8"), state_path=self.state_file)
                if isinstance(c_data, dict):
                    active_working_status = c_data.get("active_working_status")
            except Exception:
                pass

        return {
            "active_file": str(self.active_file),
            "files": files,
            "feed": self.get_feed(),
            "recent_chats": self.get_recent_chats(),
            "timestamp": get_detailed_timestamp(),
            "active_working_status": active_working_status,
        }

    # ------------------------------------------------------------------
    # Knowledge & Context Builders
    # ------------------------------------------------------------------
    def _read_config_json(self) -> Dict[str, Any]:
        """Read config JSON from the shared SAM config path."""
        try:
            try:
                from core.platform_utils import get_sam_config_path
            except ImportError:
                from backend.core.platform_utils import get_sam_config_path
            cfg_file = get_sam_config_path()
        except Exception:
            cfg_file = Path.home() / ".sam-config.json"
        if cfg_file.exists():
            try:
                data = json.loads(cfg_file.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
            except Exception:
                pass
        return {}

    def get_user_name(self) -> str:
        """Returns configured user name from ~/.sam-config.json, defaulting to 'Dev'."""
        data = self._read_config_json()
        name = data.get("userName") or data.get("user_name")
        if name and str(name).strip():
            return str(name).strip()
        return "Dev"

    def get_user_preferences(self) -> str:
        """Returns configured user preferences from ~/.sam-config.json."""
        data = self._read_config_json()
        pref = data.get("userPreferences") or data.get("user_preferences")
        if pref and str(pref).strip():
            return str(pref).strip()
        return ""

    def _get_role(self) -> str:
        return SYSTEM_INSTRUCTION_PROMPT

    def _get_system_instructions(self, native_tools: bool = False) -> str:
        user_name = self.get_user_name()
        user_prefs = self.get_user_preferences()

        instructions = [
            "# USER PROFILE",
            f"- User Name: {user_name}",
            f"- User Preferences: {user_prefs if user_prefs else 'Standard configuration'}",
            "",
        ]

        if not native_tools:
            instructions.extend([
                "# OUTPUT PROTOCOL (STRICT, EVERY TURN)",
                "Every response MUST follow this structure:",
                'user_message {"<live status message to user, or final answer>"}',
                "Tool_Name [arg1, arg2, ...]  (Omit tool when finished; write Tool_Name [...] directly without outer brackets.)",
                "- While working: `user_message` describes ONLY the immediate action executing in THIS turn, followed by the tool call.",
                "- Finished: output ONLY `user_message` (no tool call) with the complete, factual answer. Never stop with a stub like 'Analyzing...'.",
                "- Email/Form flows: execute every step sequentially through clicking Send.",
                "",
            ])
        else:
            instructions.extend([
                "# EXECUTION & RESPONSE RULES",
                "- Use native function/tool calls for all actions. You may emit multiple independent read/lookup tool calls in parallel in a single turn.",
                "- Keep progress remarks brief and truthful to only the actions currently running.",
                "- When done with tools, write your complete, well-structured final answer directly to Dev.",
                "",
            ])

        instructions.extend([
            SYSTEM_INSTRUCTION_PROMPT,
            "",
            "# MAIN BUILD WORKSPACE & ARTIFACT HYGIENE",
            f"- **Main Build Workspace (`{Path.home() / 'sam_workspace'}`):** Whenever you build or generate ANY deliverable (PDFs, Excel/CSV spreadsheets, PowerPoint decks, apps, websites, web projects, or standalone scripts/installers), ALWAYS save it inside `{Path.home() / 'sam_workspace'}` (unless Dev explicitly specifies another full path).",
            "- Browser DOM snapshots collapse after being read; pin needed CSS selectors or notes with `notepad` before moving on.",
            "- Large tool outputs spill to `~/.sam/spill/`; inspect slices with `read_file [path, start_line, end_line]` or `grap_text`.",
            "- Discovered API endpoints, auth headers, tokens, selectors, and read file summaries are retained in `working_artifacts` across turns.",
        ])

        try:
            try:
                from core.agent_desktop import get_agent_desktop_prompt_section
            except ImportError:
                from backend.core.agent_desktop import get_agent_desktop_prompt_section
            instructions.extend(["", get_agent_desktop_prompt_section()])
        except Exception:
            pass

        data = self._read_config_json()
        inst = data.get("userInstructions") or data.get("customInstructions") or []
        custom_rules = [f"- {i}" for i in inst if str(i).strip()]
        if custom_rules:
            instructions.append("\nUser Core Instructions (Always Obeyed):")
            instructions.extend(custom_rules)

        return "\n".join(instructions)

    def _get_permanent_tools_schema(self) -> Dict[str, List[str]]:
        return {
            "Files & Code Tools": [
                "read_file [path, start_line, end_line]: Read 100-200 line slices with line numbers, or pass 'outline' for symbol headers.",
                "write_code [file_path, old_text, new_text]: Surgical find-and-replace edit OR omit/empty old_text to append new_text to next empty line (or create file).",
                "grap_text [path, query]: Search regex/text in files or folders to locate exact line numbers.",
                "explore_folder [path, folder_name]: List folder entries and file sizes.",
                "find_file [name]: Locate files/folders across disk or workspace.",
                "research_codebase [path, question]: Run isolated subagent to analyze large multi-file codebases (>400 lines) and return a concise summary.",
                "create_pdf [html, output_path]: Render HTML/CSS string to PDF inside ~/sam_workspace.",
                "terminal_command [command]: Run shell commands inside ~/sam_workspace (auto-spills large output to ~/.sam/spill/).",
                "notepad [action, section, content]: Persistent task notepad (write | append | read | clear) pinned in working_artifacts.",
                "compact_context []: Compact older context steps into rolling summary.",
            ],
            "Memory, Research & OS Tools": [
                "get_memories [query]: Recall stored long-term HippoGraph memories.",
                "save_memory [text]: Store durable cross-session user/project facts.",
                "save_skill [skill_text]: Save reusable learned commands/procedures in plain text.",
                "research [query]: Perform browser-free live web research via Gemini Search Grounding + DuckDuckGo fallback (zero Chrome extension needed).",
                "ask_user [question, options, questions_json, multi_select]: Ask Dev one or more clarifying questions inline inside SAM Chat or Multi-Agent Room.",
                "get_open_windows []: List active OS window names.",
                "focus_window [window_name]: Bring window to foreground.",
                "get_installed_app_name []: List installed desktop app names.",
                "open_app [app_name]: Launch a desktop app.",
                "set_timer [seconds, goal, wakeup_prompt]: Set non-blocking auto-wakeup countdown timer.",
                "cancel_timer [timer_id]: Cancel an active timer.",
                "set_alarm [time, goal, wakeup_prompt]: Schedule an auto-wakeup alarm with a specific goal (e.g. 'check inbox').",
                "cancel_alarm [alarm_id]: Cancel an active alarm.",
                "list_schedules []: List active timers and alarms.",
                "get_system_logs [limit, category, search, include_details]: Inspect the rolling last 100 system logs (API requests, chats, subagents, errors).",
                "activate_toolset [group]: Load additional toolset ('browser', 'media', 'desktop', 'devtools', 'automations', or 'all').",
            ],
            "Team Leader & Subagent Tools": [
                "list_subagents []: List all specialist subagents (handles, roles, allowed nodes/tools).",
                "get_subagent [handle]: Inspect agent.json template & subagent.md playbook.",
                "create_subagent [handle, name, role, system_prompt, playbook_md, allowed_nodes, allowed_tools, allowed_commands, terminal_mode, confirm_preview]: Stage an editable Subagent Preview Card or save active template (checks missing tools first).",
                "update_subagent [handle, updates_json]: Update template/playbook or approve preview draft.",
                "run_subagent [handle, task, input_files, project_id]: Delegate task to specialist (uses isolated memory, shared artifacts & SAM failover).",
                "create_project [title, description, members]: Create Multi-Project Team Room.",
                "list_projects []: List Team Rooms.",
                "post_team_message [project_id, message, input_files, wait_for_completion]: Post @mention wave in Team Room.",
            ],
            "Automations & Node Creation Tools": [
                "list_node_addons [group]: List installed node addons (~/.sam/automations/nodes/*.py).",
                "install_node_dependency [package_or_binary, kind, group, timeout_sec, install_cmd]: Check or install isolated Python/npm/CLI dependencies under ~/.sam/tool_envs/<group> or ~/.sam/bin.",
                "generate_cli_nodes [group, binary, commands, env_dir, timeout_sec]: Generate grouped shell=False CLI wrapper nodes from binary/subcommands.",
                "create_or_update_node_addon [kind, code, group, title, description, fields_json, execute_body, imports]: Create/update grouped Python node addon (full code OR Scaffold Mode) and hot-reload.",
                "generate_api_nodes [group, base_url, endpoints, auth_profile_id, login_url, auth_type, api_key_or_token, spec_text]: Convert API endpoints or OpenAPI spec into grouped API node addons wired to Auth Vault.",
                "register_mcp_server_nodes [server_config_json, group]: Register an MCP server and create grouped MCP node addons.",
                "test_node_addon [kind, config_json, variables_json]: Live-test a node addon before assigning or wiring.",
                "search_automations [query, kind, group, top_k]: Semantic search over samscripts, nodes, and tools.",
                "run_node_tool [kind, config_json, variables_json]: Execute a node addon directly.",
                "run_samscript_tool [script_id, variables_json, sheet_path]: Execute an M-samscript or Auto-samscript.",
                "ingest_subagent_dataset / create_trigger_binding / list_trigger_bindings / get_channel_chats / simulate_trigger_message: Channels, WhatsApp/Telegram chats & HippoGraph.",
            ],
            "Browser & API DevTools (Active Directly on Main SAM)": [
                "get_api_requests [tab_name]: List captured fetch/XHR API requests made by a browser tab.",
                "get_api_request_details [endpoint, tab_name]: Get full URL, method, auth tokens, headers, and payloads (pinned to working_artifacts).",
                "send_api_request [tab_name, endpoint, method, auth_type, auth_token, body_type, body, headers, timeout]: Replay or test an HTTP request through tab cookies or Bearer auth.",
                "capture_auth_profile / save_auth_profile / list_auth_profiles: Harvest Chrome session auth into Auth Vault or manage profiles.",
                "scan_dom_elements / get_dom_element / get_inspect_element: Inspect exact verified Chrome CSS/XPath/Playwright selectors (and optional click/type recovery).",
                "run_console_script [script, tab_name] / get_console_logs [tab_name]: Run MAIN-world JS or read DevTools console logs/errors.",
                "start_browser_recording / stop_browser_recording: Record Chrome actions & compile into parameterized `macro_<slug>` nodes runnable via `run_node_tool` or Excel Auto-Samscripts.",
            ],
            "Subagent Specialist Tools (Offloaded; activate via activate_toolset or run_subagent)": [
                "list_samscripts / get_samscript / save_samscript / validate_samscript / export_automation_app (@automation_builder).",
            ],
            "Media Explore Tools": [
                "view_image [path, query]: Attach a small image directly (1-turn). Use `inspect_media_notes` for permanent OCR/design notes.",
                "view_video / listen_file [path, query]: Isolated FFmpeg-proxy inspector returning permanent timestamped notes.",
                "inspect_media_notes [path, context_prompt, detail_level, start_sec, end_sec, save_notes_path, pin_to_notepad]: Analyze image/video/audio with context, save permanent .md notes, and remember them across turns.",
                "extract_video_frames [path, mode, interval_sec, timestamps, scene_threshold, start_sec, end_sec, max_frames, width, contact_sheet]: Slice video into PNG/JPG frames + labeled contact-sheet grid.",
                "render_html_to_image [html, html_path, output_path, width, height, full_page]: Render HTML code or file to PNG for visual inspection.",
                "download_page_media [url, media_type, tab_name, max_height, filename, output_dir]: Download video/Reel/image/audio/file from YouTube, Instagram, Facebook, or direct URL.",
                "generate_image / generate_video / generate_music / generate_audio: Generate images, videos (Veo/Omni), music tracks (Lyria 3.5/3), or speech audio (TTS) into ~/sam_workspace/media/.",
            ],
            "Browser Tools": [
                "grab_page_media [media_name, tab_name, media_type, limit, download, mode, min_image_kb]: Select mode='names_only' (list media names) or mode='download' (download available/matching media directly); automatically filters out images below 500 KB.",
                "upload_file_to_web [file_path, selector, target_label, tab_name]: Upload a local file (video/image/xlsx/pdf) into a webpage <input type='file'>.",
                "capture_screenshot [find_target, tab_name]: Capture browser screenshot PNG + viewport size and optionally locate a UI element's (x, y) coordinates via Vision when DOM scan misses it.",
                "coordinate_click_type [x, y, action, text, press_enter, visual_target, tab_name]: Click/type/clear at (x, y) coordinates (or auto-locate via visual_target) when DOM scan fails.",
                "get_tab_info []: List open tabs, IDs, titles, and URLs.",
                "navigate_tab [url_or_title]: Switch to existing tab or open URL.",
                "navigate_chrome_window [window_id, state]: Set window state.",
                "navigate_back [tab_id]: Go back in tab history.",
                "navigate_forward [tab_id]: Go forward in tab history.",
                "reload_tab [bypass_cache, tab_id]: Reload tab.",
                "close_tab [tab_id]: Close tab.",
                "duplicate_tab [tab_id]: Duplicate tab.",
                "get_page_context [tab_id, window_id]: Lightweight markdown of page info, text, and interactive labels.",
                "scan_page_text [tab_id, window_id]: Extract clean visible page text.",
                "find_and_wait [element_name, timeout]: Poll DOM until element appears.",
                "execute_dom_action [target, action, value]: Click, type, clear, press_key, or wait_for on target label/selector (no tab IDs).",
                "scroll_page [direction, amount, selector, tab_id]: Scroll page.",
            ],
        }

    def get_tools_schema_for_intent(
        self,
        user_text: str = "",
        active_toolsets: Optional[set[str]] = None,
    ) -> Dict[str, List[str]]:
        """Progressive tool disclosure: always includes core + memory; adds browser/media when relevant or activated."""
        full = self._get_permanent_tools_schema()
        toolsets = set(active_toolsets or self._active_toolsets or set())
        q = (user_text or "").lower()

        need_browser = (
            "browser" in toolsets
            or "all" in toolsets
            or any(
                k in q
                for k in (
                    "http", "www.", ".com", ".in", ".org", "tab", "chrome", "browser", "website", "webpage", "web page",
                    "page", "site", "portal", "gmail", "email", "mail", "login", "click",
                    "selector", "dom", "api", "endpoint", "token", "extension", "scrape", "leads",
                )
            )
        )
        need_media = (
            "media" in toolsets
            or "all" in toolsets
            or any(k in q for k in ("image", "photo", "screenshot", "png", "jpg", "video", "mp4", "audio", "mp3", "wav", "transcribe"))
        )

        selected: Dict[str, List[str]] = {
            "Files & Code Tools": full["Files & Code Tools"],
            "Team Leader & Subagent Tools": full["Team Leader & Subagent Tools"],
            "Automations & Node Creation Tools": full["Automations & Node Creation Tools"],
            "Browser & API DevTools (Active Directly on Main SAM)": full["Browser & API DevTools (Active Directly on Main SAM)"],
            "Memory, Research & OS Tools": full["Memory, Research & OS Tools"],
        }
        if need_media:
            selected["Media Explore Tools"] = full["Media Explore Tools"]
        if need_browser:
            selected["Browser Tools"] = full["Browser Tools"]
        return selected

    def _get_active_windows_and_tabs(self, force_refresh: bool = False) -> str:
        """Collects active desktop windows and open Chrome tabs with a 5-second TTL cache."""
        now = time.time()
        if not force_refresh and self._windows_cache_text and (now - self._windows_cache_ts) < 5.0:
            return self._windows_cache_text

        sections = []
        # 1. Desktop windows across X11 / Windows
        win_lines = []
        try:
            try:
                from automation.os_desktop_compat import list_open_windows
            except ImportError:
                from backend.automation.os_desktop_compat import list_open_windows
            for w in list_open_windows(timeout=1.5):
                wid = w.get("id", "")
                wm_class = w.get("wm_class", "")
                title = w.get("title", "")
                if wm_class in ("desktop_window.Nautilus", "gnome-shell.Gnome-shell"):
                    continue
                win_lines.append(f"- Window {wid}: [{wm_class}] \"{title}\"")
        except Exception:
            pass

        if win_lines:
            sections.append("### Active Desktop Windows\n" + "\n".join(win_lines[:15]))
        else:
            sections.append("### Active Desktop Windows\n(No external desktop windows active)")

        # 2. Browser tabs via SamTools bridge
        tab_lines = []
        try:
            from automation.samtools_bridge import get_samtools_bridge
            bridge = get_samtools_bridge()
            if bridge and bridge.is_connected:
                res = bridge.get_tab_info()
                tabs = res.get("result", {}).get("tabs") or res.get("data") or []
                for t in tabs[:12]:
                    tid = t.get("id") or t.get("tabId")
                    ttitle = t.get("title", "Untitled")
                    turl = t.get("url", "")
                    tab_lines.append(f"- Tab #{tid}: \"{ttitle}\" ({turl})")
        except Exception:
            pass

        if tab_lines:
            sections.append("### Active Browser Tabs (SamTools Bridge)\n" + "\n".join(tab_lines))
        else:
            sections.append("### Active Browser Tabs\n(SamTools Chrome tabs idle or not yet connected)")

        result_text = "\n\n".join(sections)
        self._windows_cache_text = result_text
        self._windows_cache_ts = now
        return result_text

    def _get_tools_schema_dict(self) -> Dict[str, List[str]]:
        return self._get_permanent_tools_schema()

    def _get_permanent_skills(self) -> List[Any]:
        data = self._read_config_json()
        skills = data.get("permanentSkills") or data.get("permanent_skills")
        if isinstance(skills, list):
            return [s for s in skills[:3] if str(s).strip()]
        return []

    def _get_connected_skills_summary(self) -> List[Dict[str, str]]:
        skills = []
        data = self._read_config_json()
        raw_skills = data.get("connectedSkills") or data.get("connected_skills") or []
        if isinstance(raw_skills, list):
            for s in raw_skills:
                if isinstance(s, dict) and s.get("name"):
                    skills.append({
                        "name": s.get("name", "").strip(),
                        "description": s.get("description", "").strip(),
                    })
        return skills

    def _get_available_subagents_summary(self) -> List[Dict[str, str]]:
        """Return compact, deterministic summary of active specialist subagents for context injection."""
        items: List[Dict[str, str]] = []
        try:
            try:
                from subagents.registry import get_subagent_registry
            except ImportError:
                from backend.subagents.registry import get_subagent_registry
            reg = get_subagent_registry()
            agents = sorted(reg.list_subagents(), key=lambda a: a.handle)
            for ag in agents:
                if getattr(ag, "status", "active") == "paused":
                    continue
                nodes = ", ".join((ag.allowed_nodes or [])[:6]) or "none"
                tools = ", ".join((ag.allowed_tools or [])[:6]) or "built-in"
                items.append({
                    "handle": ag.handle,
                    "name": ag.name,
                    "role": (ag.role or "Specialist subagent").strip()[:160],
                    "nodes": nodes,
                    "tools": tools,
                })
        except Exception as e:
            logger.debug("Subagent roster lookup skipped: %s", e)
        return items

    def _get_favorites_summary(self) -> Dict[str, List[str]]:
        """Read pinned Daily Favorites (max 15 nodes/tools, max 5 tool groups) as names only."""
        data = self._read_config_json()
        raw_nt = data.get("favoriteNodesTools") or data.get("favorite_nodes_tools") or []
        raw_tg = data.get("favoriteToolGroups") or data.get("favorite_tool_groups") or []
        nodes_tools: List[str] = []
        if isinstance(raw_nt, list):
            for x in raw_nt:
                s = str(x or "").strip()
                if s and s not in nodes_tools:
                    nodes_tools.append(s)
                if len(nodes_tools) >= 15:
                    break
        groups: List[str] = []
        if isinstance(raw_tg, list):
            for x in raw_tg:
                s = str(x or "").strip()
                if s and s not in groups:
                    groups.append(s)
                if len(groups) >= 5:
                    break
        return {"nodes_tools": nodes_tools, "groups": groups}

    def _get_custom_connected_tools_summary(self) -> List[Dict[str, str]]:
        tools = []
        data = self._read_config_json()
        raw_tools = data.get("customConnectedTools") or data.get("custom_connected_tools") or []
        if isinstance(raw_tools, list):
            for t in raw_tools:
                if isinstance(t, dict) and t.get("name"):
                    tools.append({
                        "name": t.get("name", "").strip(),
                        "description": t.get("description", "").strip(),
                    })
        return tools

    def get_active_user_message(self, data: Optional[Dict[str, Any]] = None) -> str:
        if data is None:
            if not self.active_file.exists():
                return ""
            try:
                data = load_context_data(self.active_file.read_text(encoding="utf-8"))
            except Exception:
                return ""
        if not isinstance(data, dict):
            return ""

        recent = data.get("recent_chats", [])
        if isinstance(recent, list):
            # 1. Prefer message explicitly tagged as current user request
            for msg in reversed(recent):
                if isinstance(msg, dict) and msg.get("role") == "user":
                    if msg.get("remark") == "[CURRENT_USER_REQUEST]" or msg.get("is_current_turn") or msg.get("tag") == "[CURRENT_USER_REQUEST]":
                        return msg.get("message") or msg.get("text") or ""
            # 2. Fall back to the most recent user message
            for msg in reversed(recent):
                if isinstance(msg, dict) and msg.get("role") == "user":
                    return msg.get("message") or msg.get("text") or ""

        # 3. Fall back to legacy active_user_message field if present
        active_u = data.get("active_user_message")
        if isinstance(active_u, dict):
            return active_u.get("message", "")
        if active_u:
            return str(active_u)

        return ""

    def _get_tools_schema(self) -> str:
        s_dict = self._get_tools_schema_dict()
        lines = ["### Available Tool Categories:"]
        for cat, tools in s_dict.items():
            lines.append(f"{cat}:")
            for t in tools:
                lines.append(f"  - {t}")
        return "\n".join(lines)

    def _get_memories_for_query(self, query: str) -> List[str]:
        try:
            try:
                from memory.episodic_graph import EpisodicMemory
            except ImportError:
                from backend.memory.episodic_graph import EpisodicMemory
            ep = EpisodicMemory()
            recalled = ep.recall(query, top_k=5)
            if not recalled:
                # Fallback to recent durable memories so prompt always has relevant context
                history = ep.get_history(limit=5)
                if history:
                    lines = []
                    for h in history:
                        c = h.get("content", "").strip()
                        if c:
                            meta = h.get("metadata", {})
                            cat = meta.get("category", "")
                            prefix = f"[{cat.title()}] " if cat else ""
                            lines.append(f"{prefix}{c}")
                    if lines:
                        return lines
                return ["(No long-term memories recorded yet)"]

            lines = []
            for item in recalled:
                content = item.get("content") or item.get("summary") or item.get("label") or str(item)
                meta = item.get("metadata", {})
                cat = meta.get("category", "")
                prefix = f"[{cat.title()}] " if cat else ""
                lines.append(f"{prefix}{str(content)}")
            return lines
        except Exception as e:
            return [f"(Episodic memory search unavailable: {str(e)[:60]})"]

    def _get_skills_for_query(self, query: str, top_k: int = 2) -> List[str]:
        """Matches user query against HippoGraph Skill Memory and returns top_k (default 2) skills in plain text."""
        try:
            try:
                from memory.skill_graph import SkillMemory
            except ImportError:
                from backend.memory.skill_graph import SkillMemory
            sm = SkillMemory()
            recalled = sm.recall(query, top_k=top_k)
            if not recalled:
                history = sm.get_history(limit=top_k)
                if history:
                    return [h["content"].strip() for h in history if h.get("content", "").strip()]
                return []
            return [r["content"].strip() for r in recalled if r.get("content", "").strip()]
        except Exception as e:
            logger.warning(f"Error querying SkillMemory: {e}")
            return []

    def _get_related_script_tools(self) -> List[str]:
        try:
            from automation.global_commands import get_global_command_executor
        except ImportError:
            from backend.automation.global_commands import get_global_command_executor
            executor = get_global_command_executor()
            tools = executor.list_script_tools()
            if not tools:
                return ["(No custom script tools currently saved)"]
            lines = []
            for t in tools:
                params = ", ".join(p.get("name", "") for p in t.get("parameters", []))
                lines.append(f"{t.get('name')} [{params}] : {t.get('description', '')[:100]}")
            return lines
        except Exception as e:
            return [f"(Could not load script tools: {str(e)[:60]})"]

    def _get_previous_toolcalls_for_task(self, query: str) -> Dict[str, Any]:
        """Queries ToolcallMemory for the highest-matching previous task and returns formatted toolcalls."""
        try:
            try:
                from memory.toolcall_memory import get_toolcall_memory
            except ImportError:
                from backend.memory.toolcall_memory import get_toolcall_memory
            tm = get_toolcall_memory()
            matched = tm.find_matching_task(query, min_score=0.25)
            formatted_text = tm.format_matched_toolcalls_for_context(matched)
            return {
                "matched_task": matched["matched_task"] if matched else None,
                "confidence": matched["score"] if matched else 0.0,
                "tool_count": matched["tool_count"] if matched else 0,
                "formatted": formatted_text,
                "raw_toolcalls": matched["toolcalls"] if matched else [],
            }
        except Exception as e:
            logger.warning(f"Failed to query toolcall memory: {e}")
            return {
                "matched_task": None,
                "confidence": 0.0,
                "tool_count": 0,
                "formatted": "(No prior one-by-one toolcalls found for this specific task)",
                "raw_toolcalls": [],
            }

    # ------------------------------------------------------------------
    # Persistent Working Artifacts (APIs, Tokens, Selectors, File Index, Notepad)
    # ------------------------------------------------------------------
    def _empty_artifacts(self) -> Dict[str, Any]:
        return {
            "api_endpoints": {},
            "selectors": {},
            "file_index": {},
            "notes": {},
            "session_facts": [],
        }

    def load_working_artifacts(self) -> Dict[str, Any]:
        artifacts = self._empty_artifacts()
        if self.artifacts_file.exists():
            try:
                loaded = json.loads(self.artifacts_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    for k in artifacts:
                        if k in loaded and isinstance(loaded[k], type(artifacts[k])):
                            artifacts[k] = loaded[k]
            except Exception:
                pass
        if self.notepad_file.exists():
            try:
                notes = json.loads(self.notepad_file.read_text(encoding="utf-8"))
                if isinstance(notes, dict):
                    artifacts["notes"] = {str(k): str(v) for k, v in notes.items()}
            except Exception:
                pass
        return artifacts

    def save_working_artifacts(self, artifacts: Dict[str, Any]) -> None:
        try:
            self.artifacts_file.parent.mkdir(parents=True, exist_ok=True)
            self.artifacts_file.write_text(
                json.dumps(artifacts, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception as e:
            logger.debug("Failed to save artifacts.json: %s", e)

    def _extract_artifacts_from_tool(
        self,
        tool_name: str,
        tool_cmd: str,
        res: Dict[str, Any],
        artifacts: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Deterministically captures API endpoints, tokens, selectors, file indices, and notepad into working_artifacts."""
        if not isinstance(artifacts, dict):
            artifacts = self._empty_artifacts()
        if res.get("status") != "success":
            return artifacts

        t_lower = str(tool_name).lower().replace(" ", "_").replace("-", "_")
        result_val = res.get("result")

        # 1. API Request Details -> capture exact URL, method, auth token, headers, payload preview
        if "get_api_request_details" in t_lower and isinstance(result_val, dict):
            details = result_val.get("details") or result_val
            if isinstance(details, dict):
                url = str(details.get("url") or "").strip()
                method = str(details.get("method") or "GET").upper()
                if url:
                    key = f"{method} {url[:140]}"
                    raw_hdrs = details.get("headers") or {}
                    keep_hdrs = {
                        k: v for k, v in raw_hdrs.items()
                        if str(k).lower() in ("authorization", "content-type", "x-csrf-token", "x-api-key", "cookie", "origin", "referer")
                        or str(k).lower().startswith("x-")
                    } if isinstance(raw_hdrs, dict) else {}
                    auth = details.get("authorization") or (keep_hdrs.get("Authorization") or keep_hdrs.get("authorization") or "")
                    pay = details.get("payload")
                    pay_prev = json.dumps(pay, ensure_ascii=False)[:400] if pay else ""
                    apis = artifacts.setdefault("api_endpoints", {})
                    apis[key] = {
                        "url": url,
                        "method": method,
                        "authorization": str(auth)[:800] if auth else "",
                        "headers": keep_hdrs,
                        "payload_preview": pay_prev,
                        "spill_path": result_val.get("spill_path") or res.get("spill_path"),
                        "updated_at": get_detailed_timestamp(),
                    }
                    if len(apis) > 20:
                        for old_k in list(apis.keys())[:-20]:
                            apis.pop(old_k, None)

        elif "send_api_request" in t_lower:
            args = parse_args_from_cmd(tool_cmd)
            if len(args) >= 2:
                ep = args[1]
                method = (args[2] if len(args) >= 3 else "GET").upper()
                auth_t = args[3] if len(args) >= 4 else ""
                auth_tok = args[4] if len(args) >= 5 else ""
                key = f"{method} {ep[:140]}"
                apis = artifacts.setdefault("api_endpoints", {})
                existing = apis.get(key) or {}
                if auth_tok:
                    existing["authorization"] = f"{auth_t} {auth_tok}".strip()[:800]
                existing.update({"url": ep, "method": method, "updated_at": get_detailed_timestamp()})
                apis[key] = existing

        # 2. CSS Selectors from inspect_element / browser recording
        elif "get_inspect_element" in t_lower and isinstance(result_val, dict):
            elements = result_val.get("elements") or []
            sels = artifacts.setdefault("selectors", {})
            for el in elements[:8]:
                if isinstance(el, dict) and el.get("selector"):
                    lbl = str(el.get("id") or el.get("tag") or el.get("selector"))[:60]
                    sels[lbl] = {
                        "selector": el.get("selector"),
                        "xpath": el.get("xpath", ""),
                        "tag": el.get("tag", ""),
                    }
            if len(sels) > 30:
                for old_k in list(sels.keys())[:-30]:
                    sels.pop(old_k, None)

        # 3. File Index from read_file / write_code / grap_text
        elif any(k in t_lower for k in ("read_file", "write_code")) and isinstance(result_val, dict):
            fpath = result_val.get("path") or result_val.get("file_path")
            if fpath:
                fidx = artifacts.setdefault("file_index", {})
                if "start_line" in result_val and "end_line" in result_val:
                    rng = f"{result_val['start_line']}-{result_val['end_line']}"
                    summary = f"Read lines {rng} of {result_val.get('total_lines', '?')}"
                elif "replacements_count" in result_val:
                    rng = fidx.get(fpath, {}).get("lines_read", "edited")
                    summary = f"Edited ({result_val['replacements_count']} replacement(s))"
                else:
                    rng = "full"
                    summary = str(res.get("remarks", "inspected"))[:140]
                fidx[str(fpath)] = {
                    "lines_read": rng,
                    "total_lines": result_val.get("total_lines", ""),
                    "summary": summary,
                    "updated_at": get_detailed_timestamp(),
                }
                if len(fidx) > 25:
                    for old_k in list(fidx.keys())[:-25]:
                        fidx.pop(old_k, None)

        # 4. Notepad sync
        elif "notepad" in t_lower:
            if self.notepad_file.exists():
                try:
                    artifacts["notes"] = json.loads(self.notepad_file.read_text(encoding="utf-8"))
                except Exception:
                    pass

        # 5. Dynamic toolset activation
        elif "activate_toolset" in t_lower:
            args = parse_args_from_cmd(tool_cmd)
            if args:
                self._active_toolsets.add(args[0].strip().lower())

        self.save_working_artifacts(artifacts)
        return artifacts

    def _age_tool_invocations(
        self, invs: List[Dict[str, Any]], hot_keep: int = 4, is_final: bool = False
    ) -> List[Dict[str, Any]]:
        """3-tier output aging: collapse ephemeral DOM reads; replace >hot_keep heavy outputs with 1-line pointers."""
        if not isinstance(invs, list):
            return []
        total = len(invs)
        for idx, inv in enumerate(invs):
            if not isinstance(inv, dict):
                continue
            t_lower = str(inv.get("tool", "")).lower().replace(" ", "_").replace("-", "_")
            is_older_step = idx < max(0, total - 1)
            is_cold_step = is_final or (idx < max(0, total - hot_keep))

            # Tier 1: Ephemeral browser DOM snapshots collapse to 'readed' immediately on next step
            if (is_older_step or is_final) and any(c in t_lower for c in COLLAPSIBLE_READ_TOOLS):
                if inv.get("output") != "readed":
                    inv["output"] = "readed"
                    inv["remarks"] = "readed"
                    inv["status"] = "readed"
                continue

            # Tier 1b: Direct media inspections collapse to '[viewed: filename (meta)]' after inspection turn
            if (is_older_step or is_final) and any(c in t_lower for c in COLLAPSIBLE_MEDIA_TOOLS):
                cur_out = str(inv.get("output") or "").strip()
                if not cur_out.startswith("[viewed:") and inv.get("status") != "viewed":
                    stub = str(inv.get("_media_stub") or "").strip() or f"[viewed: {inv.get('command') or t_lower}]"
                    inv["output"] = stub
                    inv["remarks"] = stub
                    inv["status"] = "viewed"
                continue

            # Tier 2: Older non-ephemeral heavy tool outputs (>hot_keep ago) age to a compact pointer
            if is_cold_step and inv.get("type") != "recalled_memory":
                out_str = str(inv.get("output") or "")
                if len(out_str) > 550 and not out_str.startswith("[Compacted pointer]"):
                    rem = str(inv.get("remarks") or "").splitlines()[0][:180]
                    inv["output"] = f"[Compacted pointer] {rem or 'Completed'} (see working_artifacts / ~/.sam/spill/)"
        return invs

    # ------------------------------------------------------------------
    # Assemble Continuous context.md on New User Chat
    # ------------------------------------------------------------------
    def handle_user_chat(self, user_message: str) -> Dict[str, Any]:
        """Updates continuous context.md for a new user message without wiping earlier session artifacts or rolling summary."""
        clean_msg = user_message.strip()

        # 1. Add to recent chats
        recent_chats = self.add_chat_message("user", clean_msg)

        # 2. Load existing continuous state instead of wiping Turn -2/-3/-4
        existing_data: Dict[str, Any] = {}
        if self.active_file.exists() or self.state_file.exists():
            try:
                raw_prev = self.active_file.read_text(encoding="utf-8") if self.active_file.exists() else ""
                existing_data = load_context_data(raw_prev, state_path=self.state_file)
            except Exception:
                existing_data = {}

        prev_summary = "(Initial continuous session - no prior context history)"
        carried_invs: List[Dict[str, Any]] = []
        if isinstance(existing_data, dict) and existing_data:
            old_summary = existing_data.get("previous_context_summary")
            if (
                old_summary
                and "(Initial" not in str(old_summary)
                and "(priviously used" not in str(old_summary)
            ):
                prev_summary = old_summary

            old_invs = existing_data.get("tool_invocations") or existing_data.get("privious_toolcalls_for_the_same_task") or []
            if isinstance(old_invs, list) and old_invs:
                # Age completed previous-turn invocations to lean pointers and keep last 4 steps
                aged = self._age_tool_invocations(list(old_invs), hot_keep=2, is_final=True)
                carried_invs = [
                    inv for inv in aged[-4:]
                    if isinstance(inv, dict) and inv.get("type") != "recalled_memory"
                ]

        # 3. Load persistent working_artifacts (survives across all user messages and compactions)
        working_artifacts = self.load_working_artifacts()
        if isinstance(existing_data, dict) and isinstance(existing_data.get("working_artifacts"), dict):
            # Merge any in-state artifacts with disk artifacts
            for k in ("api_endpoints", "selectors", "file_index", "notes"):
                merged = dict(existing_data["working_artifacts"].get(k) or {})
                merged.update(working_artifacts.get(k) or {})
                working_artifacts[k] = merged
            for f_item in existing_data["working_artifacts"].get("session_facts") or []:
                if f_item not in working_artifacts["session_facts"]:
                    working_artifacts["session_facts"].append(f_item)

        # 4. Recall memories & skills enriched with active window/tab context
        active_win_tabs = self._get_active_windows_and_tabs()
        memories = self._get_memories_for_query(f"{clean_msg} {active_win_tabs[:200]}")
        toolcall_memory_data = self._get_previous_toolcalls_for_task(clean_msg)
        matched_skills = self._get_skills_for_query(clean_msg, top_k=2)

        # 5. Format recent chats (last 8 messages, old assistant replies bounded)
        whatsapp_chats = self.format_whatsapp_recent_chats(recent_chats, limit=8)
        timestamp_str = get_detailed_timestamp()

        initial_toolcalls = list(carried_invs)
        if toolcall_memory_data.get("raw_toolcalls"):
            initial_toolcalls.insert(0, {
                "step": 0,
                "type": "recalled_memory",
                "description": toolcall_memory_data["formatted"],
                "output": toolcall_memory_data["formatted"][:1500],
            })

        user_name = self.get_user_name()
        connected_skills_payload = list(matched_skills)
        for cs in self._get_connected_skills_summary():
            if cs not in connected_skills_payload:
                connected_skills_payload.append(cs)
        available_subagents = self._get_available_subagents_summary()

        tools_schema = self.get_tools_schema_for_intent(clean_msg)

        context_data = {
            "User_Profile": {
                "name": user_name,
                "preferences": self.get_user_preferences(),
            },
            "permanent_tools_schema": tools_schema,
            "Connected_skills": connected_skills_payload,
            "Available_subagents": available_subagents,
            "retrieved_skills": matched_skills,
            "recent_chats": whatsapp_chats,
            "previous_context_summary": prev_summary,
            "working_artifacts": working_artifacts,
            "retrieved_memories": memories,
            "active_opened_windows_and_tabs": active_win_tabs,
            "final_response": None,
            "active_working_status": "Processing user request...",
            "timestamp": timestamp_str,
            "active_user_message": {
                "sender": f"{user_name} (User)",
                "message": clean_msg,
                "timestamp": timestamp_str,
            },
            "tool_invocations": initial_toolcalls,
        }

        context_toon = dump_context_data(
            context_data, state_path=self.state_file, tools_schema_override=tools_schema
        )
        self.active_file.write_text(context_toon, encoding="utf-8")

        feed_event = self.append_feed_event(
            event_type="user",
            sender=f"{user_name} (User)",
            title="User Message",
            content=clean_msg,
            metadata={
                "file": "context.md",
                "turn_time": time.strftime("%H:%M:%S"),
                "formatted_time": timestamp_str,
            },
        )

        return {
            "status": "success",
            "active_context": context_toon,
            "user_message": clean_msg,
            "feed_event": feed_event,
            "recent_chats": recent_chats,
            "timestamp": timestamp_str,
        }

    # ------------------------------------------------------------------
    # Handle AI Response & Tool Execution
    # ------------------------------------------------------------------
    def handle_ai_response(
        self, response_text: str, is_manual: bool = True
    ) -> Dict[str, Any]:
        """Processes AI message or toolcall, extracts working_artifacts, and ages older outputs."""
        clean_resp = response_text.strip()
        if not self.active_file.exists():
            self._init_files_if_needed()

        raw_context = self.active_file.read_text(encoding="utf-8")
        is_json = False
        try:
            context_data = load_context_data(raw_context, state_path=self.state_file)
            if isinstance(context_data, dict) and bool(context_data):
                is_json = True
        except Exception:
            context_data = {}

        # 1. Extract output lifecycle tool action if present
        out_action, out_rem, cleaned_ai_resp = extract_output_action(clean_resp)
        if is_json and out_action:
            invs = context_data.get("tool_invocations")
            if not isinstance(invs, list):
                invs = context_data.get("privious_toolcalls_for_the_same_task", [])
            if invs and isinstance(invs[-1], dict):
                last_inv = invs[-1]
                if out_action == "mark_readed":
                    last_inv["output"] = "readed"
                    last_inv["status"] = "readed"
                elif out_action == "special_remark":
                    last_inv["output"] = out_rem or "remarked"
                elif out_action == "keep_remember":
                    last_inv["output"] = strip_decision_prompt(str(last_inv.get("output", "")))

        # Extract user_message and tool call via dual-response protocol
        user_msg, tool_name, tool_cmd = parse_ai_dual_response(clean_resp)
        has_tool_call = bool(tool_cmd)

        current_time_str = get_detailed_timestamp()

        if has_tool_call:
            if tool_name == "output":
                if is_json:
                    context_data["active_working_status"] = user_msg
                    context_data["timestamp"] = current_time_str
                    new_context_content = dump_context_data(context_data, state_path=self.state_file)
                    self.active_file.write_text(new_context_content, encoding="utf-8")
                return {
                    "type": "tool_executed",
                    "user_message": user_msg,
                    "is_transient": True,
                    "active_working_status": user_msg,
                    "tool": "output",
                    "command": tool_cmd,
                    "status": "success",
                    "remarks": f"Output lifecycle action recorded: {out_action or 'managed'}",
                    "result": {"action": out_action, "remark": out_rem},
                    "duration_sec": 0.01,
                    "timestamp": current_time_str,
                    "active_context": self.active_file.read_text(encoding="utf-8"),
                }

            call_event = self.append_feed_event(
                event_type="tool_call",
                sender="SAM (AI)" if not is_manual else "Dev (Manual AI Mimic)",
                title=f"Tool Call: {tool_name}",
                content=clean_resp,
                metadata={
                    "tool": tool_name,
                    "raw_command": tool_cmd,
                    "user_message": user_msg,
                    "is_transient": True,
                    "formatted_time": current_time_str,
                },
            )

            try:
                from automation.global_commands import get_global_command_executor
            except ImportError:
                from backend.automation.global_commands import get_global_command_executor
            executor = get_global_command_executor()

            start_t = time.time()
            res = executor.execute_raw_command(tool_cmd)
            duration = round(time.time() - start_t, 3)

            res_str = self._format_tool_result_text(tool_name, res)
            status = res.get("status", "failed")
            remarks = strip_large_data_urls(res.get("remarks", ""))

            if is_json:
                artifacts = context_data.get("working_artifacts") or self.load_working_artifacts()
                artifacts = self._extract_artifacts_from_tool(tool_name, tool_cmd, res, artifacts)
                context_data["working_artifacts"] = artifacts

                context_data["active_working_status"] = user_msg
                context_data["timestamp"] = current_time_str
                inv_list = context_data.setdefault("tool_invocations", [])
                inv_record = {
                    "step": len(inv_list) + 1,
                    "user_message": user_msg,
                    "tool": tool_name,
                    "command": tool_cmd,
                    "timestamp": current_time_str,
                    "status": status,
                    "duration_sec": duration,
                    "remarks": remarks,
                    "output": res_str if status == "success" else f"ERROR: {remarks}",
                }
                inv_list.append(inv_record)
                self._age_tool_invocations(inv_list, hot_keep=4, is_final=False)
                context_data["tool_invocations"] = inv_list

                active_u = self.get_active_user_message(context_data)
                tools_schema = self.get_tools_schema_for_intent(active_u)
                context_data["permanent_tools_schema"] = tools_schema
                new_context_content = dump_context_data(
                    context_data, state_path=self.state_file, tools_schema_override=tools_schema
                )
            else:
                tool_call_section = (
                    f"\n\n### ⚡ Tool Call Invocated [{current_time_str}]:\n"
                    f"**SAM Working Message**: \"{user_msg}\"\n"
                    f"`{tool_cmd}`\n"
                    f"**Tool Result [{tool_name}]** ({status.upper()} in {duration}s):\n"
                    f"```\n{res_str}\n```\n"
                )
                new_context_content = raw_context + tool_call_section

            self.active_file.write_text(new_context_content, encoding="utf-8")

            clean_res_feed = res
            if isinstance(res, dict):
                clean_res_feed = {
                    k: v for k, v in res.items()
                    if not any(img_key in k.lower() for img_key in ("base64", "jpeg", "png", "screenshot"))
                }

            out_event = self.append_feed_event(
                event_type="tool_output",
                sender="Tool Engine",
                title=f"Output: {tool_name} ({status.upper()})",
                content=remarks or res_str[:250],
                metadata={
                    "tool": tool_name,
                    "status": status,
                    "duration_sec": duration,
                    "formatted_time": current_time_str,
                    "full_result": clean_res_feed,
                },
            )

            return {
                "type": "tool_executed",
                "user_message": user_msg,
                "is_transient": True,
                "active_working_status": user_msg,
                "tool": tool_name,
                "command": tool_cmd,
                "status": status,
                "remarks": remarks,
                "result": res,
                "duration_sec": duration,
                "timestamp": current_time_str,
                "call_event": call_event,
                "out_event": out_event,
                "active_context": new_context_content,
            }

        else:
            final_user_msg = user_msg or clean_resp
            self.add_chat_message("assistant", final_user_msg)

            ai_event = self.append_feed_event(
                event_type="ai",
                sender="SAM (AI)" if not is_manual else "Dev (Manual AI Mimic)",
                title="Final Response to Dev",
                content=final_user_msg,
                metadata={"final": True, "formatted_time": current_time_str, "is_transient": False},
            )

            if is_json:
                context_data["active_working_status"] = None
                context_data["final_response"] = final_user_msg
                context_data["timestamp"] = current_time_str
                invs = context_data.get("tool_invocations")
                if not isinstance(invs, list):
                    invs = context_data.get("privious_toolcalls_for_the_same_task", [])
                self._age_tool_invocations(invs, hot_keep=2, is_final=True)
                context_data["tool_invocations"] = invs
                compacted_context = dump_context_data(context_data, state_path=self.state_file)
            else:
                current_context = raw_context + f"\n\n### 💬 Final Response to Dev [{current_time_str}]:\n{final_user_msg}\n"
                compacted_context = self.compact_context_text(current_context)

            self.active_file.write_text(compacted_context, encoding="utf-8")

            try:
                active_user_text = self.get_active_user_message(context_data) if is_json else ""
                tool_invs = (
                    context_data.get("tool_invocations")
                    or context_data.get("privious_toolcalls_for_the_same_task", [])
                ) if is_json else []
                if active_user_text and tool_invs:
                    try:
                        from memory.toolcall_memory import get_toolcall_memory
                    except ImportError:
                        from backend.memory.toolcall_memory import get_toolcall_memory
                    tm = get_toolcall_memory()
                    tm.record_task_toolcalls(active_user_text, tool_invs)
            except Exception as e:
                logger.warning(f"Error persisting to ToolcallMemory: {e}")

            compact_event = self.append_feed_event(
                event_type="compact",
                sender="Context Manager",
                title="Context Finalized",
                content="Ephemeral DOM reads collapsed; working_artifacts and file indices preserved.",
                metadata={"formatted_time": current_time_str},
            )

            return {
                "type": "final_response",
                "user_message": final_user_msg,
                "response": final_user_msg,
                "is_transient": False,
                "timestamp": current_time_str,
                "ai_event": ai_event,
                "compact_event": compact_event,
                "active_context": compacted_context,
            }

    def _format_tool_result_text(self, tool_name: str, res: Dict[str, Any]) -> str:
        """Formats tool execution result cleanly for LLM consumption without redundant JSON wrappers."""
        t_lower = str(tool_name).lower().replace(" ", "_")
        remarks = strip_large_data_urls(res.get("remarks", ""))
        output_val = res.get("result")

        if any(k in t_lower for k in ("view_image", "view_video", "listen_file")):
            if isinstance(output_val, dict):
                clean_media_dict = {
                    k: v for k, v in output_val.items()
                    if not any(img_key in k.lower() for img_key in ("image", "base64", "jpeg", "png", "screenshot", "video", "audio", "data_url", "bytes"))
                }
                res_str = clean_media_dict.get("summary") or remarks or json.dumps(clean_media_dict, indent=2, ensure_ascii=False)
            else:
                res_str = str(output_val) if output_val is not None else remarks
        elif any(k in t_lower for k in ("terminal", "shell", "bash", "exec", "cmd")):
            if isinstance(output_val, dict):
                out_t = output_val.get("output") or output_val.get("stdout") or ""
                err_t = output_val.get("stderr") or ""
                ret_c = output_val.get("returncode", 0)
                if ret_c == 0:
                    res_str = str(out_t) if str(out_t).strip() else "(Command executed successfully with no output)"
                else:
                    res_str = f"Exit code {ret_c}\n{err_t}\n{out_t}".strip()
            elif isinstance(output_val, str):
                res_str = output_val
            else:
                res_str = str(output_val) if output_val is not None else remarks
        elif "read_file" in t_lower and isinstance(output_val, dict) and "content" in output_val:
            hdr = remarks or f"File: {output_val.get('path', '')}"
            res_str = f"{hdr}\n{output_val['content']}"
        elif isinstance(output_val, dict):
            clean_output_val = {
                k: v for k, v in output_val.items()
                if not any(img_key in k.lower() for img_key in ("base64", "jpeg", "png", "screenshot", "data_url"))
            }
            if "stdout" in clean_output_val and "output" in clean_output_val and clean_output_val["stdout"] == clean_output_val["output"]:
                del clean_output_val["stdout"]
            res_str = json.dumps(clean_output_val, indent=2, ensure_ascii=False, default=str)
        elif isinstance(output_val, list):
            res_str = json.dumps(output_val, indent=2, ensure_ascii=False, default=str)
        else:
            res_str = str(output_val) if output_val is not None else remarks

        res_str = strip_large_data_urls(res_str)
        if len(res_str) > 4000:
            res_str = res_str[:2600].rstrip() + f"\n\n[... pruned {len(res_str) - 3800:,} middle chars ...]\n\n" + res_str[-1200:].lstrip()
        return res_str

    def record_native_tool_step(
        self,
        tool_name: str,
        tool_cmd: str,
        res: Dict[str, Any],
        user_thought: str = "",
        duration: float = 0.0,
    ) -> str:
        """Records a native function-call execution into context_state.json, context.md, feed, and working_artifacts."""
        if not self.active_file.exists():
            self._init_files_if_needed()
        raw = self.active_file.read_text(encoding="utf-8")
        context_data = load_context_data(raw, state_path=self.state_file)
        if not isinstance(context_data, dict):
            context_data = {}

        current_time_str = get_detailed_timestamp()
        status = res.get("status", "failed")
        remarks = strip_large_data_urls(res.get("remarks", ""))
        res_str = self._format_tool_result_text(tool_name, res)

        artifacts = context_data.get("working_artifacts") or self.load_working_artifacts()
        artifacts = self._extract_artifacts_from_tool(tool_name, tool_cmd, res, artifacts)
        context_data["working_artifacts"] = artifacts
        context_data["active_working_status"] = user_thought or f"Executed {tool_name}"
        context_data["timestamp"] = current_time_str

        inv_list = context_data.setdefault("tool_invocations", [])
        digest_body = (remarks or res_str or "").replace("\n", " ").strip()[:180]
        summary_digest = f"[{status.upper()}] {tool_cmd[:110]} -> {digest_body}".strip()
        inv_entry: Dict[str, Any] = {
            "step": len(inv_list) + 1,
            "user_message": user_thought,
            "tool": tool_name,
            "command": tool_cmd,
            "timestamp": current_time_str,
            "status": status,
            "duration_sec": round(duration, 3),
            "remarks": remarks,
            "summary_digest": summary_digest,
            "output": res_str if status == "success" else f"ERROR: {remarks}",
        }
        if isinstance(res.get("_media_attachment"), dict):
            try:
                from automation.media_inspector import build_viewed_collapse_stub
            except ImportError:
                from backend.automation.media_inspector import build_viewed_collapse_stub
            inv_entry["_media_stub"] = build_viewed_collapse_stub(res["_media_attachment"])
        inv_list.append(inv_entry)
        self._age_tool_invocations(inv_list, hot_keep=4, is_final=False)
        context_data["tool_invocations"] = inv_list

        active_u = self.get_active_user_message(context_data)
        tools_schema = self.get_tools_schema_for_intent(active_u)
        context_data["permanent_tools_schema"] = tools_schema
        new_ctx = dump_context_data(
            context_data, state_path=self.state_file, tools_schema_override=tools_schema
        )
        self.active_file.write_text(new_ctx, encoding="utf-8")

        self.append_feed_event(
            event_type="tool_call",
            sender="SAM (AI)",
            title=f"Tool Call: {tool_name}",
            content=tool_cmd,
            metadata={"tool": tool_name, "raw_command": tool_cmd, "user_message": user_thought, "is_transient": True, "formatted_time": current_time_str},
        )
        self.append_feed_event(
            event_type="tool_output",
            sender="Tool Engine",
            title=f"Output: {tool_name} ({status.upper()})",
            content=remarks or res_str[:250],
            metadata={"tool": tool_name, "status": status, "duration_sec": round(duration, 3), "formatted_time": current_time_str},
        )
        return res_str if status == "success" else f"ERROR: {remarks}\n{res_str}".strip()

    # ------------------------------------------------------------------
    # Context Collapsing / Compaction Engine
    # ------------------------------------------------------------------
    def compact_snapshot_tools_only(self, text: str) -> str:
        """Collapses DOM and page inspection tools to 'readed' remark (preserves code & all other tool outputs)."""
        lines = text.splitlines()
        output_lines = []
        i = 0
        n = len(lines)

        while i < n:
            line = lines[i]
            view_match = re.search(
                r"(?:-\s*)?\*\*Tool (?:Result|Output) \[(get_page_context|get_dom_element|scan_dom_elements|scan_page_text|get_inspect_element)\]\*\*",
                line,
                re.IGNORECASE,
            )
            if view_match:
                t_name = view_match.group(1)
                output_lines.append(f"- **Tool Output [{t_name}]** (READED):")
                output_lines.append("```\nreaded\n```")
                i += 1
                if i < n and (lines[i].strip().startswith("```") or lines[i].strip().startswith("(")):
                    if lines[i].strip().startswith("```"):
                        i += 1
                        while i < n and not lines[i].strip().startswith("```"):
                            i += 1
                        i += 1
                    else:
                        i += 1
                        if i < n and lines[i].strip().startswith("```"):
                            i += 1
                            while i < n and not lines[i].strip().startswith("```"):
                                i += 1
                            i += 1
                continue

            output_lines.append(line)
            i += 1

        return "\n".join(output_lines)

    def compact_context_text(self, text: str) -> str:
        """Collapses DOM and page inspection tools to 'readed' remark while preserving all other tool outputs."""
        lines = text.splitlines()
        output_lines = []
        i = 0
        n = len(lines)

        while i < n:
            line = lines[i]

            view_match = re.search(
                r"(?:-\s*)?\*\*Tool (?:Result|Output) \[(get_page_context|get_dom_element|scan_dom_elements|scan_page_text|get_inspect_element)\]\*\*",
                line,
                re.IGNORECASE,
            )
            if view_match:
                t_name = view_match.group(1)
                output_lines.append(f"- **Tool Output [{t_name}]** (READED):")
                output_lines.append("```\nreaded\n```")
                i += 1
                if i < n and (lines[i].strip().startswith("```") or lines[i].strip().startswith("(")):
                    if lines[i].strip().startswith("```"):
                        i += 1
                        while i < n and not lines[i].strip().startswith("```"):
                            i += 1
                        i += 1
                    else:
                        i += 1
                        if i < n and lines[i].strip().startswith("```"):
                            i += 1
                            while i < n and not lines[i].strip().startswith("```"):
                                i += 1
                            i += 1
                continue

            output_lines.append(line)
            i += 1

        return "\n".join(output_lines)

    def compact_active_context_now(self) -> str:
        """Manually trigger compaction on the active context.md."""
        if not self.active_file.exists():
            return ""
        raw = self.active_file.read_text(encoding="utf-8")
        try:
            data = load_context_data(raw, state_path=self.state_file)
            if isinstance(data, dict):
                invs = data.get("tool_invocations") or data.get("privious_toolcalls_for_the_same_task", [])
                self._age_tool_invocations(invs, hot_keep=2, is_final=True)
                data["tool_invocations"] = invs
                compacted = dump_context_data(data, state_path=self.state_file)
                self.active_file.write_text(compacted, encoding="utf-8")
                self.append_feed_event(
                    event_type="compact",
                    sender="Context Manager",
                    title="Manual Compaction Triggered",
                    content="Active context compressed: DOM tools -> readed, old steps -> pointers, working_artifacts preserved.",
                    metadata={"formatted_time": get_detailed_timestamp()},
                )
                return compacted
        except Exception:
            pass

        compacted = self.compact_context_text(raw)
        self.active_file.write_text(compacted, encoding="utf-8")
        self.append_feed_event(
            event_type="compact",
            sender="Context Manager",
            title="Manual Compaction Triggered",
            content="Active context.md compressed: DOM tools -> [viewed]. All other tool outputs preserved.",
            metadata={"formatted_time": get_detailed_timestamp()},
        )
        return compacted

    def get_context_window_limit(self) -> int:
        """Loads user-configured context window limit (in tokens, min 16,000 to max 100,000) from ~/.sam-config.json. Default is 24,000 tokens."""
        cfg = self._read_config_json()
        val = cfg.get("contextWindowLimit") or cfg.get("context_window_limit")
        if val:
            try:
                return max(16000, min(100000, int(val)))
            except Exception:
                pass
        return 24000

    def soft_prune_active_context(self) -> bool:
        """Deterministic zero-LLM pruning pass at ~12,000 tokens to relieve pressure before LLM summarization."""
        if not self.active_file.exists():
            return False
        try:
            raw = self.active_file.read_text(encoding="utf-8")
            if len(raw) < 48000:
                return False
            data = load_context_data(raw, state_path=self.state_file)
            if not isinstance(data, dict):
                return False
            invs = data.get("tool_invocations") or data.get("privious_toolcalls_for_the_same_task", [])
            if len(invs) <= 4:
                return False
            self._age_tool_invocations(invs, hot_keep=3, is_final=False)
            data["tool_invocations"] = invs
            pruned = dump_context_data(data, state_path=self.state_file)
            self.active_file.write_text(pruned, encoding="utf-8")
            return True
        except Exception:
            return False

    @staticmethod
    def estimate_session_chars(session_messages: Optional[List[Dict[str, Any]]]) -> int:
        """Estimate serialized character length of in-flight LLM `session_messages`."""
        total = 0
        for msg in session_messages or []:
            if not isinstance(msg, dict):
                continue
            if msg.get("text"):
                total += len(str(msg["text"]))
            for tc in msg.get("tool_calls") or []:
                if isinstance(tc, dict):
                    total += len(str(tc.get("name", ""))) + len(json.dumps(tc.get("args") or {}, ensure_ascii=False))
            for resp in msg.get("responses") or []:
                if isinstance(resp, dict):
                    total += len(str(resp.get("name", ""))) + len(str(resp.get("result", "")))
        return total

    def prune_session_messages_batch(
        self,
        session_messages: List[Dict[str, Any]],
        hot_keep_turns: int = 3,
    ) -> tuple[List[Dict[str, Any]], bool]:
        """
        Deterministic zero-LLM aging of older tool responses in `session_messages`.
        Preserves initial request (`idx == 0`), `model` `raw_content` (thought signatures),
        and the latest `hot_keep_turns` pairs untouched for KV-cache & working memory.
        """
        if not session_messages or len(session_messages) <= (1 + hot_keep_turns * 2):
            return session_messages, False

        cutoff = max(1, len(session_messages) - (hot_keep_turns * 2))
        changed = False
        pruned: List[Dict[str, Any]] = []

        for idx, msg in enumerate(session_messages):
            if idx == 0 or idx >= cutoff or not isinstance(msg, dict):
                pruned.append(msg)
                continue

            role = msg.get("role")
            if role == "tool" and isinstance(msg.get("responses"), list):
                new_resps = []
                media_atts = msg.get("media_attachments") or []
                for resp in msg["responses"]:
                    if not isinstance(resp, dict):
                        new_resps.append(resp)
                        continue
                    t_name = str(resp.get("name") or "")
                    t_low = t_name.lower().replace(" ", "_").replace("-", "_")
                    raw_res = str(resp.get("result") or "")
                    if any(c in t_low for c in COLLAPSIBLE_READ_TOOLS):
                        if raw_res != "readed":
                            new_resps.append({**resp, "result": "readed"})
                            changed = True
                        else:
                            new_resps.append(resp)
                    elif any(c in t_low for c in COLLAPSIBLE_MEDIA_TOOLS):
                        if not raw_res.startswith("[viewed:") and raw_res != "viewed":
                            stub = "[viewed: media unloaded]"
                            if media_atts and isinstance(media_atts[0], dict):
                                try:
                                    from automation.media_inspector import build_viewed_collapse_stub
                                except ImportError:
                                    from backend.automation.media_inspector import build_viewed_collapse_stub
                                stub = build_viewed_collapse_stub(media_atts[0])
                            new_resps.append({**resp, "result": stub})
                            changed = True
                        else:
                            new_resps.append(resp)
                    elif len(raw_res) > 550 and not raw_res.startswith("[Compacted pointer]"):
                        first_line = raw_res.splitlines()[0][:160]
                        new_resps.append({
                            **resp,
                            "result": f"[Compacted pointer] {first_line} (see working_artifacts / ~/.sam/spill/)",
                        })
                        changed = True
                    else:
                        new_resps.append(resp)
                updated_msg = {**msg, "responses": new_resps}
                if "media_attachments" in updated_msg:
                    updated_msg.pop("media_attachments", None)
                    changed = True
                pruned.append(updated_msg)
            elif role == "user" and isinstance(msg.get("text"), str):
                txt = msg["text"]
                if txt.startswith("[Tool Output") and len(txt) > 550 and "[Compacted pointer]" not in txt:
                    first_line = txt.splitlines()[0][:160]
                    pruned.append({**msg, "text": f"[Compacted pointer] {first_line} (see working_artifacts)"})
                    changed = True
                else:
                    pruned.append(msg)
            else:
                pruned.append(msg)

        return pruned, changed

    def should_auto_ai_compact(
        self,
        session_messages: Optional[List[Dict[str, Any]]] = None,
        last_prompt_tokens: int = 0,
    ) -> bool:
        """Runs soft pruning first, then returns True when configured `contextWindowLimit` is genuinely reached."""
        if not self.active_file.exists():
            return False
        try:
            self.soft_prune_active_context()
            raw = self.active_file.read_text(encoding="utf-8")
            limit_tokens = self.get_context_window_limit()
            trigger_tokens = int(limit_tokens * 0.88)
            limit_chars = trigger_tokens * 4

            data = load_context_data(raw, state_path=self.state_file)
            if not isinstance(data, dict):
                return len(raw) > limit_chars

            tool_invs = data.get("tool_invocations") or data.get("privious_toolcalls_for_the_same_task", [])
            if len(tool_invs) < 4:
                return False

            if last_prompt_tokens > 0 and last_prompt_tokens >= trigger_tokens:
                return True

            if session_messages is not None:
                # Account for baseline system instructions + active tool schemas (~18k chars / ~4.5k tokens)
                if (self.estimate_session_chars(session_messages) + 18000) > limit_chars:
                    return True

            if len(raw) > limit_chars:
                return True

            # Safety step ceiling scales with user budget (~15 steps at 24K, ~25 at 40K, ~62 at 100K)
            step_threshold = max(12, min(65, int(limit_tokens / 1600)))
            if len(tool_invs) >= step_threshold:
                return True
        except Exception:
            pass
        return False

    async def auto_ai_compact(self, ai_client: Optional[Any] = None, preserve_count: int = 4) -> bool:
        """Compacts older tool invocations cumulatively into previous_context_summary without losing completed steps."""
        if not self.active_file.exists():
            return False
        try:
            raw = self.active_file.read_text(encoding="utf-8")
            data = load_context_data(raw, state_path=self.state_file)
            if not isinstance(data, dict):
                return False

            tool_invs = data.get("tool_invocations") or data.get("privious_toolcalls_for_the_same_task", [])
            if len(tool_invs) <= preserve_count:
                return False

            # Rotate pre-compaction snapshot into context_history_1/2/3 archives
            self.rotate_context_files()

            recent_invs = tool_invs[-preserve_count:]
            older_invs = tool_invs[:-preserve_count]

            # Prefer immutable pre-aging `summary_digest` so steps aged to "readed" never lose what they accomplished
            compact_input_steps = []
            for inv in older_invs:
                if not isinstance(inv, dict):
                    continue
                digest = str(inv.get("summary_digest") or "").strip()
                out_raw = str(inv.get("output") or "")
                if out_raw in ("readed", "") and digest:
                    out_effective = digest
                elif digest and "[Compacted pointer]" in out_raw:
                    out_effective = digest
                else:
                    out_effective = out_raw[:1200]
                compact_input_steps.append({
                    "step": inv.get("step"),
                    "tool": inv.get("tool"),
                    "command": inv.get("command"),
                    "status": inv.get("status"),
                    "digest": digest,
                    "remarks": digest if str(inv.get("remarks") or "") == "readed" and digest else str(inv.get("remarks") or "")[:300],
                    "output": out_effective,
                })

            existing_compact_summary = data.get("previous_context_summary") or ""
            user_msg_text = self.get_active_user_message(data)

            prompt = (
                "You are the Context Compression Engine for SAM OS.\n"
                "Merge the prior summary and the older execution steps below into one crisp, cumulative summary that prevents re-running completed work.\n\n"
                f"### Active Goal / Request:\n{user_msg_text}\n\n"
            )
            if (
                existing_compact_summary
                and "(priviously used" not in str(existing_compact_summary)
                and "(Initial" not in str(existing_compact_summary)
            ):
                prompt += f"### Existing Rolling Summary (MUST preserve COMPLETED checklist & key facts):\n{str(existing_compact_summary)[:4500]}\n\n"

            prompt += (
                f"### Older Execution Steps to Merge ({len(compact_input_steps)} steps):\n"
                f"{json.dumps(compact_input_steps, indent=2, ensure_ascii=False)}\n\n"
                "### Instructions:\n"
                "Output TWO exact sections (max ~1,100 words total):\n"
                "1. ### COMPLETED STEPS (DO NOT REPEAT)\n"
                "   Bullet checklist of every file read/edited, node/script created, API call or DOM action that already succeeded, with exact outcomes.\n"
                "2. ### DISCOVERED FACTS & REMAINING WORK\n"
                "   Exact URLs, HTTP methods, tokens/auth profiles, selectors, IDs, errors fixed, and only the remaining unfinished work."
            )

            if ai_client is None:
                try:
                    from core.gemini_client import GeminiClient
                    ai_client = GeminiClient()
                except Exception:
                    pass

            ai_summary = ""
            if ai_client:
                try:
                    system_inst = "You are SAM's Context Compression Engine. Preserve exact completed-step checklists and technical facts cleanly."
                    # Never let a background compaction hiccup overwrite the user's active chat model/key.
                    gen_kwargs: Dict[str, Any] = {"prompt": prompt, "system_instruction": system_inst}
                    try:
                        import inspect
                        sig = inspect.signature(ai_client.generate).parameters
                        if "persist_switch" in sig:
                            gen_kwargs["persist_switch"] = False
                    except Exception:
                        pass
                    cand_summary = await asyncio.wait_for(
                        ai_client.generate(**gen_kwargs),
                        timeout=35.0,
                    )
                    cand_summary = (cand_summary or "").strip()
                    if cand_summary and not cand_summary.startswith("⚠️") and not cand_summary.lower().startswith("error calling"):
                        ai_summary = cand_summary
                except Exception as e:
                    logger.warning(f"[ContextWindowManager] Compaction AI call failed or timed out: {e}")

            if not ai_summary:
                step_notes = []
                if existing_compact_summary and "(Initial" not in str(existing_compact_summary):
                    step_notes.append(str(existing_compact_summary)[:2200])
                for inv in compact_input_steps:
                    info = inv.get("digest") or inv.get("remarks") or str(inv.get("output") or "")[:200]
                    step_notes.append(
                        f"- Step {inv.get('step')}: `{inv.get('tool')}` -> {info}"
                    )
                ai_summary = "### COMPLETED STEPS (DO NOT REPEAT):\n" + "\n".join(step_notes)

            if len(ai_summary) > 4500:
                ai_summary = ai_summary[:4450].rstrip() + "\n[... summary trimmed ...]"
            data["previous_context_summary"] = ai_summary
            data["tool_invocations"] = recent_invs
            data["working_artifacts"] = self.load_working_artifacts() if not data.get("working_artifacts") else data["working_artifacts"]

            compacted_doc = dump_context_data(data, state_path=self.state_file)
            self.active_file.write_text(compacted_doc, encoding="utf-8")

            limit_tokens = self.get_context_window_limit()
            self.append_feed_event(
                event_type="compact",
                sender="Context Manager",
                title="Context Auto-Compacted",
                content=f"Merged {len(older_invs)} older steps into cumulative summary. Retained {len(recent_invs)} active steps and all working_artifacts.",
                metadata={
                    "formatted_time": get_detailed_timestamp(),
                    "steps_compacted": len(older_invs),
                    "limit_tokens": limit_tokens,
                    "summary_preview": ai_summary[:200],
                },
            )
            return True
        except Exception as e:
            logger.error(f"[ContextWindowManager] Error in auto_ai_compact: {e}")
            return False

    def build_prompt_components(
        self,
        user_text: str,
        active_toolsets: Optional[set[str]] = None,
        native_tools: bool = False,
    ) -> Dict[str, Any]:
        """Builds KV-cache-friendly components for append-only multi-turn LLM calls."""
        data: Dict[str, Any] = {}
        if self.active_file.exists():
            try:
                data = load_context_data(self.active_file.read_text(encoding="utf-8"), state_path=self.state_file)
            except Exception:
                data = {}
        if not isinstance(data, dict):
            data = {}

        system_inst = self._get_system_instructions(native_tools=native_tools)
        tools_schema = self.get_tools_schema_for_intent(user_text, active_toolsets=active_toolsets)

        prefix_parts = []
        if not native_tools:
            s_lines = ["# AVAILABLE TOOLS"]
            for cat, items in tools_schema.items():
                s_lines.append(f"## {cat}")
                s_lines.extend(f"- {it}" for it in items)
            prefix_parts.append("\n".join(s_lines))

        skills = data.get("Connected_skills") or data.get("retrieved_skills") or []
        if skills:
            sk_lines = ["# MATCHED SKILLS"]
            for s in skills:
                if isinstance(s, dict):
                    sk_lines.append(f"- `{s.get('name')}`: {s.get('description', '')}")
                elif str(s).strip():
                    sk_lines.append(f"- {str(s).strip()}")
            prefix_parts.append("\n".join(sk_lines))

        subagents_list = data.get("Available_subagents")
        if not isinstance(subagents_list, list):
            subagents_list = self._get_available_subagents_summary()
        if subagents_list:
            sa_lines = [
                "# AVAILABLE SPECIALIST SUBAGENTS (auto-delegate matching tasks via run_subagent [handle, task])"
            ]
            for sa in subagents_list:
                if isinstance(sa, dict) and sa.get("handle"):
                    sa_lines.append(
                        f"- `@{sa.get('handle')}` ({sa.get('name', sa.get('handle'))}): {sa.get('role', '')} | nodes=[{sa.get('nodes', 'none')}] | tools=[{sa.get('tools', 'built-in')}]"
                    )
            if len(sa_lines) > 1:
                prefix_parts.append("\n".join(sa_lines))

        favs = self._get_favorites_summary()
        if favs.get("nodes_tools") or favs.get("groups"):
            fav_lines = [
                "# PINNED DAILY FAVORITES (Names Only — Call search_automations or activate_toolset to load full schemas)"
            ]
            if favs.get("nodes_tools"):
                fav_lines.append(f"- Favorite Nodes/Tools ({len(favs['nodes_tools'])}/15): {', '.join(favs['nodes_tools'])}")
            if favs.get("groups"):
                fav_lines.append(f"- Favorite Tool Groups ({len(favs['groups'])}/5): {', '.join(favs['groups'])}")
            prefix_parts.append("\n".join(fav_lines))

        mems = data.get("retrieved_memories") or []
        if mems:
            if isinstance(mems, list):
                m_str = "\n".join(f"- {m}" for m in mems if str(m).strip())
            else:
                m_str = str(mems).strip()
            if m_str:
                prefix_parts.append(f"# RETRIEVED LONG-TERM MEMORIES\n{m_str}")

        rc = data.get("recent_chats")
        if isinstance(rc, str) and rc.strip() and rc.strip() != "(No recent chats)":
            prefix_parts.append(f"# RECENT CONVERSATION\n{rc.strip()}")

        prev_sum = data.get("previous_context_summary")
        if prev_sum and "(Initial" not in str(prev_sum):
            prefix_parts.append(f"# PREVIOUS CONTEXT SUMMARY\n{prev_sum}")

        artifacts = data.get("working_artifacts") or self.load_working_artifacts()
        art_text = format_working_artifacts(artifacts)
        if art_text != "(No pinned artifacts yet)":
            prefix_parts.append(f"# WORKING ARTIFACTS (PINNED)\n{art_text}")

        tail_obs = (
            f"# LIVE ENVIRONMENT SNAPSHOT\n"
            f"Timestamp: {get_detailed_timestamp()}\n"
            f"{self._get_active_windows_and_tabs()}"
        )

        return {
            "system_instruction": system_inst,
            "tools_schema": tools_schema,
            "stable_prefix": "\n\n".join(prefix_parts),
            "prior_tool_invocations": data.get("tool_invocations") or [],
            "tail_observation": tail_obs,
            "working_artifacts": artifacts,
        }

    def build_lean_synthesis_payload(self) -> Dict[str, Any]:
        """
        Constructs a minimal JSON object containing ONLY:
        - active_user_message
        - previous_context_summary
        - working_artifacts
        - tool_invocations
        Strictly excludes: system_instructions, tools_schema, active_windows_and_tabs, recent_chats.
        """
        if not self.active_file.exists():
            return {}
        try:
            raw = self.active_file.read_text(encoding="utf-8")
            data = load_context_data(raw, state_path=self.state_file)
            if not isinstance(data, dict):
                return {}
        except Exception:
            return {}

        current_user_msg = self.get_active_user_message(data)
        tool_invs = data.get("tool_invocations") or data.get("privious_toolcalls_for_the_same_task", [])

        lean_payload: Dict[str, Any] = {
            "active_user_message": current_user_msg,
            "previous_context_summary": data.get("previous_context_summary", ""),
            "tool_invocations": tool_invs,
        }
        if data.get("working_artifacts"):
            lean_payload["working_artifacts"] = data["working_artifacts"]
        if data.get("ai_compacted_prior_summary"):
            lean_payload["ai_compacted_prior_summary"] = data["ai_compacted_prior_summary"]

        return lean_payload

    async def generate_final_response(self, ai_client: Any) -> str:
        """Sends the stripped lean synthesis payload to AI to generate a rich, complete final answer."""
        if not self.active_file.exists():
            return ""

        lean_payload = self.build_lean_synthesis_payload()
        active_u = lean_payload.get("active_user_message")
        user_req = ""
        if isinstance(active_u, dict):
            user_req = active_u.get("message", "")
        elif isinstance(active_u, str):
            user_req = active_u
        if not user_req:
            user_req = self.get_active_user_message()

        tool_invs = lean_payload.get("tool_invocations", [])

        if not user_req and not tool_invs:
            return ""

        payload_str = strip_large_data_urls(json.dumps(lean_payload, indent=2, ensure_ascii=False))
        prompt = (
            f"### Dev's Request:\n\"{user_req}\"\n\n"
            f"### Executed Tool Invocations & Findings:\n```json\n{payload_str}\n```\n\n"
            "Deliver your complete, comprehensive, and direct final answer to Dev based on the request and findings above."
        )

        system_instruction = (
            "You are SAM, Dev's sharp, loyal, direct AI operator. Based strictly on Dev's request and the executed tool_invocations "
            "and working_artifacts, write a complete, direct, well-structured response covering all real findings and actions taken. "
            "CRITICAL FACTUAL INTEGRITY RULE: NEVER claim you created, updated, or saved a node, file, samscript, or Auth Vault profile "
            "unless an entry in tool_invocations literally executed that creation/save tool (`create_or_update_node_addon`, "
            "`generate_api_nodes`, `register_mcp_server_nodes`, `save_samscript`, `write_code`, `save_auth_profile`, `capture_auth_profile`) with status='SUCCESS'. "
            "If no creation tool succeeded, report honestly what was executed so far and what still has not been created. "
            "Do NOT output any user_message {...} wrappers, raw `cat >` heredocs pretending creation happened, or tool calls."
        )

        try:
            if hasattr(ai_client, "generate"):
                resp = await ai_client.generate(prompt=prompt, system_instruction=system_instruction)
            elif hasattr(ai_client, "chat"):
                resp = await ai_client.chat(prompt=prompt)
            else:
                resp = ""

            cleaned = clean_user_message_syntax(resp or "")
            return cleaned
        except Exception as e:
            print(f"[ContextWindowManager] generate_final_response error: {e}")
            return ""

    def save_final_response(self, final_text: str) -> None:
        """Saves the comprehensive final response into context.md, feed, and chat history."""
        if not self.active_file.exists():
            return
        clean_final = clean_user_message_syntax(final_text)
        try:
            raw = self.active_file.read_text(encoding="utf-8")
            data = load_context_data(raw, state_path=self.state_file)
            if isinstance(data, dict):
                data["final_response"] = clean_final
                data["active_working_status"] = None
                self.active_file.write_text(dump_context_data(data, state_path=self.state_file), encoding="utf-8")
        except Exception as e:
            print(f"[ContextWindowManager] save_final_response error: {e}")

        self.append_feed_event(
            event_type="ai",
            sender="SAM (AI)",
            title="Final Response to Dev",
            content=clean_final,
            metadata={"final": True, "formatted_time": get_detailed_timestamp(), "is_transient": False},
        )
        self.add_chat_message("assistant", clean_final)

    def reset_context(self) -> None:
        """Wipes active session files, artifacts, notepad, and resets feed."""
        self._active_toolsets.clear()
        empty_artifacts = self._empty_artifacts()
        self.save_working_artifacts(empty_artifacts)
        try:
            if self.notepad_file.exists():
                self.notepad_file.write_text("{}", encoding="utf-8")
        except Exception:
            pass

        init_data = {
            "User_Profile": {
                "name": self.get_user_name(),
                "preferences": self.get_user_preferences(),
            },
            "permanent_tools_schema": self._get_permanent_tools_schema(),
            "Connected_skills": self._get_connected_skills_summary(),
            "recent_chats": "",
            "previous_context_summary": "(Initial continuous session - no prior context history)",
            "working_artifacts": empty_artifacts,
            "retrieved_memories": [],
            "tool_invocations": [],
            "final_response": "System ready. Awaiting user input.",
            "active_working_status": None,
            "timestamp": get_detailed_timestamp(),
        }
        init_toon = dump_context_data(init_data, state_path=self.state_file)

        self.active_file.write_text(init_toon, encoding="utf-8")
        self.history_file_1.write_text(json.dumps({"summary": "(No prior context)"}, indent=2), encoding="utf-8")
        self.history_file_2.write_text(json.dumps({"summary": "(No prior context)"}, indent=2), encoding="utf-8")
        self.history_file_3.write_text(json.dumps({"summary": "(No prior context)"}, indent=2), encoding="utf-8")
        self.chats_file.write_text("[]", encoding="utf-8")
        t_str = get_detailed_timestamp()
        reset_feed = [
            {
                "id": f"reset_{int(time.time())}",
                "type": "system",
                "sender": "System",
                "title": "Context Cleared & Reset",
                "content": "Active context.md, working_artifacts, notepad, and history archives reset. Fresh session ready.",
                "timestamp": time.time(),
                "metadata": {"formatted_time": t_str},
            }
        ]
        self.feed_file.write_text(json.dumps(reset_feed, indent=2), encoding="utf-8")


_context_manager: Optional[ContextWindowManager] = None
_context_home: Optional[str] = None
_SCOPED_CTX_VAR: contextvars.ContextVar[Optional[ContextWindowManager]] = contextvars.ContextVar(
    "sam_scoped_context_manager", default=None
)


def use_scoped_context_manager(mgr: ContextWindowManager) -> contextvars.Token:
    """Temporarily bind a thread-local/task-local ContextWindowManager (e.g. for isolated WhatsApp/Telegram owner chats)."""
    return _SCOPED_CTX_VAR.set(mgr)


def reset_scoped_context_manager(token: contextvars.Token) -> None:
    """Restore the previous scoped ContextWindowManager binding."""
    _SCOPED_CTX_VAR.reset(token)


def switch_context_manager_base_dir(base_dir: Path) -> ContextWindowManager:
    """Switch the active global ContextWindowManager singleton to the given chat session folder."""
    global _context_manager, _context_home
    _context_home = str(Path.home())
    _context_manager = ContextWindowManager(base_dir=str(base_dir))
    return _context_manager


def get_context_window_manager() -> ContextWindowManager:
    scoped = _SCOPED_CTX_VAR.get()
    if scoped is not None:
        return scoped
    global _context_manager, _context_home
    curr_home = str(Path.home())
    if _context_manager is None or _context_home != curr_home:
        from core.chat_sessions import get_chat_dir

        _context_home = curr_home
        _context_manager = ContextWindowManager(base_dir=str(get_chat_dir()))
    return _context_manager
