from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shlex
import subprocess
import time
import uuid
import weakref
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from automations.addon_registry import compile_node_to_tool_schema, get_addon_registry
from automations.cli_provisioner import build_isolated_env
from automations.executor import test_live_node_addon
from core.gemini_client import GeminiClient
from core.tool_registry import TOOL_DEFINITIONS, native_call_to_args_and_display
from memory.episodic_graph import EpisodicMemory
from memory.skill_graph import SkillMemory
from memory.toolcall_memory import ToolcallMemory
from subagents.artifacts import (
    ensure_agent_project_folders,
    publish_artifact,
    resolve_allowed_roots,
)
from subagents.models import ArtifactRecord, SubagentTemplate, normalize_handle
from subagents.projects import get_project_manager
from subagents.registry import get_subagent_registry

logger = logging.getLogger("subagents.runtime")

# Per-event-loop hardware mutexes so concurrent Chrome/Desktop subagents never collide across loops or focus/tabs
_CHROME_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = weakref.WeakKeyDictionary()
_DESKTOP_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = weakref.WeakKeyDictionary()


def _get_chrome_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _CHROME_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _CHROME_LOCKS[loop] = lock
    return lock


def _get_desktop_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _DESKTOP_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _DESKTOP_LOCKS[loop] = lock
    return lock

_PUBLISH_ARTIFACT_TOOL: Dict[str, Any] = {
    "name": "publish_artifact",
    "description": (
        "Publish a finished file (video, image, audio, PDF, CSV/XLSX, markdown) into this project/session's "
        "shared/ folder so Dev, Main SAM, and peer subagents receive verified path + media metadata."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "file_path": {"type": "string", "description": "Local file path of finished output to publish."},
            "summary": {"type": "string", "description": "Short human description of this deliverable."},
        },
        "required": ["file_path"],
    },
}

_WAIT_SECONDS_TOOL: Dict[str, Any] = {
    "name": "wait_seconds",
    "description": (
        "Pause for 1 to 60 seconds while an async web render, download, or generation task completes "
        "(e.g. Google Flow Studio generating clips) so you can poll media/DOM in your next turn."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "seconds": {"type": "integer", "description": "Seconds to wait (1..60, default 15)."},
            "reason": {"type": "string", "description": "Brief status message explaining what is rendering/waiting."},
        },
        "required": ["seconds"],
    },
}

_SEARCH_KNOWLEDGE_TOOL: Dict[str, Any] = {
    "name": "search_subagent_knowledge",
    "description": (
        "Search this subagent's HippoGraph Knowledge Graph & linked MemoryBases (large datasets, FAQs, "
        "catalogs, policies) plus the current caller's isolated conversation memories."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Keywords, product name, order ID, or question to recall."},
            "top_k": {"type": "integer", "description": "Max results per source (default 6)."},
            "include_chat_history": {"type": "boolean", "description": "Include caller-specific HippoGraph facts."},
        },
        "required": ["query"],
    },
}


def build_subagent_gemini_client(tpl: SubagentTemplate) -> GeminiClient:
    """
    Create a dedicated GeminiClient instance per subagent execution so it inherits all
    ~/.sam-config.json keyProfiles, modelFailoverSequence, and hardened timeout/retry logic
    without mutating Main SAM's active provider/model.
    """
    client = GeminiClient()
    mp = tpl.model_profile
    if mp.key_id:
        client.set_active_key_id(mp.key_id)
    if mp.model:
        client.set_model(mp.model, provider=mp.provider or None)
    elif mp.provider:
        client.set_provider(mp.provider)
    if not mp.fallback_to_global_sequence:
        client.set_failover_sequence([])
    return client


def _is_within_roots(target: Path, allowed_roots: List[Path]) -> bool:
    """Return True when resolved `target` equals or resides inside any resolved root directory."""
    if not allowed_roots:
        return False
    try:
        resolved_t = target.expanduser().resolve()
    except Exception:
        return False
    for root in allowed_roots:
        try:
            resolved_r = root.expanduser().resolve()
            if resolved_t == resolved_r or str(resolved_t).startswith(str(resolved_r) + "/"):
                return True
        except Exception:
            continue
    return False


def _validate_scoped_command(
    command: str,
    allowed_commands: List[str],
    read_roots: List[Path],
    write_roots: List[Path],
) -> Tuple[bool, str]:
    """Validate bash command against allowed executables and basic boundary checks in 'scoped' mode."""
    cmd_str = str(command or "").strip()
    if not cmd_str:
        return False, "Empty command."
    if not allowed_commands:
        return False, "No allowed_commands configured for scoped terminal."

    for bad_seq in ("$(", "`", ">/etc", ">/usr", ">/bin", "rm -rf /", "sudo "):
        if bad_seq in cmd_str:
            return False, f"Scoped terminal blocked unsafe shell construct '{bad_seq}'."

    allowed_basenames = {Path(str(c).strip()).name for c in allowed_commands if str(c).strip()}
    segments = re.split(r"\s*(?:&&|\|\||;|\|)\s*", cmd_str)
    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue
        try:
            tokens = shlex.split(seg)
        except Exception as e:
            return False, f"Command parse error in scoped terminal: {e}"
        if not tokens:
            continue
        # Skip inline env assignments (VAR=val)
        cmd_idx = 0
        while cmd_idx < len(tokens) and "=" in tokens[cmd_idx] and not tokens[cmd_idx].startswith("-"):
            cmd_idx += 1
        if cmd_idx >= len(tokens):
            continue
        exe_name = Path(tokens[cmd_idx]).name
        if exe_name not in allowed_basenames:
            return (
                False,
                f"Command '{exe_name}' is not in this agent's allowed_commands ({sorted(allowed_basenames)}). "
                "Ask @sam to approve it or toggle terminal mode to 'full' in Subagent Studio.",
            )

        # Guard explicit absolute filesystem writes outside allowed read/write trees
        for tok in tokens[cmd_idx + 1:]:
            if tok.startswith("/") and len(tok) > 1 and not tok.startswith("/dev/null"):
                # Allow paths inside read/write roots or isolated tool_envs / ~/.sam/bin
                try:
                    p = Path(tok).resolve()
                    ok_roots = [*read_roots, *write_roots, (Path.home() / ".sam").resolve()]
                    if not any(str(p) == str(r) or str(p).startswith(str(r) + "/") for r in ok_roots):
                        # Permit referencing standard system binaries/read-only libs only if not destructive
                        if str(p).startswith(("/etc", "/root", "/boot", "/var/lib", "/sys")):
                            return False, f"Scoped terminal blocked access to system path '{tok}'."
                except Exception:
                    pass

    return True, ""


def _read_notepad_dict(notepad_path: Path) -> Dict[str, str]:
    if not notepad_path.exists():
        return {}
    try:
        loaded = json.loads(notepad_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return {str(k): str(v) for k, v in loaded.items()}
    except Exception:
        pass
    return {}


def _exec_scoped_notepad(args: List[str], notepad_path: Path) -> Dict[str, Any]:
    """Isolated per-subagent notepad handler matching GlobalCommandExecutor.handle_notepad."""
    notepad_path.parent.mkdir(parents=True, exist_ok=True)
    notes = _read_notepad_dict(notepad_path)

    if not args or not any(str(a).strip() for a in args):
        return {
            "status": "success",
            "remarks": f"Agent notepad has {len(notes)} section(s).",
            "result": {"notes": notes},
            "output": json.dumps(notes, indent=2, ensure_ascii=False) if notes else "(Notepad is empty)",
        }

    a0 = str(args[0]).strip().lower()
    actions = {"write", "set", "append", "add", "read", "get", "clear", "delete"}
    if a0 in actions:
        action = a0
        section = str(args[1]).strip() if len(args) > 1 and str(args[1]).strip() else "general"
        content = ", ".join(str(x) for x in args[2:]).strip() if len(args) > 2 else ""
    else:
        action = "write"
        section = str(args[0]).strip()
        content = ", ".join(str(x) for x in args[1:]).strip() if len(args) > 1 else ""
        if not content:
            action = "read"

    if action in ("read", "get"):
        if len(args) == 1 or section == "all":
            return {
                "status": "success",
                "remarks": f"Read all {len(notes)} notepad section(s).",
                "result": {"notes": notes},
                "output": json.dumps(notes, indent=2, ensure_ascii=False) if notes else "(Notepad is empty)",
            }
        val = notes.get(section, "")
        return {
            "status": "success",
            "remarks": f"Notepad section '{section}'." if val else f"Notepad section '{section}' is empty.",
            "result": {"section": section, "content": val},
            "output": val or "(empty)",
        }

    if action in ("clear", "delete"):
        if len(args) == 1 or section == "all":
            notes.clear()
            notepad_path.write_text("{}", encoding="utf-8")
            return {"status": "success", "remarks": "Cleared all agent notepad sections.", "result": {"notes": {}}}
        notes.pop(section, None)
        notepad_path.write_text(json.dumps(notes, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"status": "success", "remarks": f"Cleared notepad section '{section}'.", "result": {"section": section}}

    if action in ("append", "add"):
        prev = notes.get(section, "")
        notes[section] = f"{prev}\n{content}".strip() if prev else content
    else:
        notes[section] = content

    notepad_path.write_text(json.dumps(notes, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "status": "success",
        "remarks": f"Saved agent notepad section '{section}' ({len(notes[section])} chars).",
        "result": {"section": section, "content": notes[section]},
    }


def _collect_shared_artifacts_context(
    shared_root: Path,
    project_id: Optional[str] = None,
    explicit_inputs: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], str]:
    items: List[Dict[str, Any]] = []
    if project_id:
        feed = get_project_manager().get_feed(project_id)
        for art in feed.get("artifacts") or []:
            if isinstance(art, dict) and art.get("path") and Path(str(art["path"])).exists():
                items.append(art)

    seen_paths = {str(a.get("path")) for a in items}
    if shared_root.exists():
        for p in sorted(shared_root.rglob("*")):
            if p.is_file() and str(p.resolve()) not in seen_paths:
                seen_paths.add(str(p.resolve()))
                producer = p.parent.name if p.parent != shared_root else "shared"
                items.append({
                    "kind": p.suffix.lstrip(".") or "file",
                    "filename": p.name,
                    "path": str(p.resolve()),
                    "size_bytes": p.stat().st_size,
                    "producer": producer,
                    "summary": p.name,
                })

    lines: List[str] = []
    for it in items[-30:]:
        meta = it.get("meta") or {}
        meta_txt = f" | {meta}" if meta else ""
        lines.append(
            f"- [{it.get('kind', 'file')}] `{it.get('path')}` (by @{it.get('producer', '?')}, "
            f"{it.get('size_bytes', 0)} bytes{meta_txt}) — {it.get('summary', '')}"
        )
    for inp in explicit_inputs or []:
        if str(inp).strip() and str(inp).strip() not in seen_paths:
            lines.append(f"- [input] `{str(inp).strip()}`")

    return items, ("\n".join(lines) if lines else "(No shared artifacts published yet)")


def format_node_tool_detail(res: Any, kind: str = "", limit: int = 6000) -> str:
    """Serialize full custom node execution results (raw_result, outputs, error, logs) cleanly for LLM consumption."""
    if not isinstance(res, dict):
        txt = str(res or "").strip()
        return txt[:limit] if txt else (f"Node {kind} finished." if kind else "Node finished.")

    def _compact(obj: Any, depth: int = 0) -> Any:
        if depth > 6:
            return "..."
        if isinstance(obj, str):
            if len(obj) > 1800:
                return obj[:1800] + f"... ({len(obj)} chars)"
            return obj
        if isinstance(obj, list):
            trimmed = [_compact(item, depth + 1) for item in obj[:50]]
            if len(obj) > 50:
                trimmed.append(f"... ({len(obj) - 50} more items)")
            return trimmed
        if isinstance(obj, dict):
            out: Dict[str, Any] = {}
            for k, v in obj.items():
                kl = str(k).lower()
                if isinstance(v, str) and len(v) > 256 and ("base64" in kl or kl in ("b64", "data_url", "raw_bytes")):
                    out[k] = f"<omitted binary/base64: {len(v)} chars>"
                else:
                    out[k] = _compact(v, depth + 1)
            return out
        return obj

    status = str(res.get("status") or "").strip().lower()
    remarks = str(res.get("remarks") or "").strip()
    error = str(res.get("error") or "").strip()
    outputs = res.get("outputs")
    raw_result = res.get("raw_result")
    logs = res.get("logs") or []

    parts: List[str] = []
    if status == "failed" and error:
        parts.append(error)
    elif remarks:
        parts.append(remarks)

    payload_extras: Dict[str, Any] = {}
    if isinstance(outputs, dict) and outputs:
        payload_extras["outputs"] = _compact(outputs)
    if isinstance(raw_result, dict) and raw_result:
        filtered_raw = {
            k: v
            for k, v in raw_result.items()
            if k not in ("status", "next_handle", "logs")
            and not (k == "remarks" and str(v or "").strip() == remarks)
            and not (k == "outputs" and v == outputs)
            and not (k == "error" and str(v or "").strip() == error)
        }
        if filtered_raw:
            payload_extras["result"] = _compact(filtered_raw)

    if payload_extras:
        # Avoid duplicating identical JSON if executor already put JSON(raw_result) into remarks
        raw_json = ""
        if "result" in payload_extras:
            try:
                raw_json = json.dumps(payload_extras["result"], ensure_ascii=False, default=str)
            except Exception:
                raw_json = str(payload_extras["result"])
        if len(payload_extras) == 1 and "result" in payload_extras and remarks and (
            remarks == raw_json or raw_json.startswith(remarks.replace("... (truncated)", ""))
        ):
            parts = [raw_json]
        else:
            try:
                parts.append(json.dumps(payload_extras, ensure_ascii=False, default=str))
            except Exception:
                parts.append(str(payload_extras))

    if (status == "failed" or not parts) and logs:
        tail_logs = "\n".join(str(x) for x in logs[-12:])
        parts.append(f"Logs:\n{tail_logs}")

    if not parts:
        return f"Node {kind} finished." if kind else "Node finished."
    combined = "\n".join(p for p in parts if p).strip()
    if len(combined) > limit:
        combined = combined[:limit] + f"\n... (truncated at {limit} chars)"
    return combined


class SubagentRuntime:
    """
    Production ReAct execution engine shared by all template-based specialist subagents.
    Provides:
    - Isolated EpisodicMemory / SkillMemory / ToolcallMemory (~/.sam/subagents/<handle>/memory/)
    - Isolated per-agent Notepad (~/.sam/projects/.../agents/<handle>/notepad.json)
    - Dedicated GeminiClient with Main SAM's failover/timeouts
    - Unified Node-as-Tool native compilation + safe scoped terminal
    - KV-cache-safe deterministic prefix + shared Artifact publishing
    """

    def __init__(self) -> None:
        self._registry = get_subagent_registry()
        self._projects = get_project_manager()

    def _compile_toolset(
        self, tpl: SubagentTemplate
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        """Return (tool_schemas, builtin_map, node_map)."""
        addon_reg = get_addon_registry()
        tool_by_name = {t["name"]: t for t in TOOL_DEFINITIONS}

        schemas: List[Dict[str, Any]] = []
        builtin_map: Dict[str, Dict[str, Any]] = {}
        node_map: Dict[str, Dict[str, Any]] = {}
        used_names: set[str] = set()

        # Always allow notepad, scoped read_file, ask_user, publish_artifact, and wait_seconds
        ordered_tools = list(tpl.allowed_tools)
        for always_tool in ("notepad", "read_file", "ask_user"):
            if always_tool not in ordered_tools:
                ordered_tools.append(always_tool)

        for tname in ordered_tools:
            spec = tool_by_name.get(tname)
            if spec and tname not in used_names:
                used_names.add(tname)
                builtin_map[tname] = spec
                schemas.append({
                    "name": spec["name"],
                    "description": spec["description"],
                    "parameters": spec["parameters"],
                })

        for kind in tpl.allowed_nodes:
            addon = addon_reg.get_node(kind)
            if not addon or kind in used_names:
                continue
            compiled = compile_node_to_tool_schema(addon["manifest"])
            used_names.add(kind)
            node_map[kind] = addon
            schemas.append({
                "name": compiled["name"],
                "description": compiled["description"],
                "parameters": compiled["parameters"],
            })

        # Add publish_artifact, wait_seconds, & search_subagent_knowledge cleanly
        if "publish_artifact" not in used_names:
            used_names.add("publish_artifact")
            schemas.append(_PUBLISH_ARTIFACT_TOOL)
        if "wait_seconds" not in used_names:
            used_names.add("wait_seconds")
            schemas.append(_WAIT_SECONDS_TOOL)
        if tpl.memory_profile.hippograph_enabled and "search_subagent_knowledge" not in used_names:
            used_names.add("search_subagent_knowledge")
            schemas.append(_SEARCH_KNOWLEDGE_TOOL)

        return schemas, builtin_map, node_map

    async def _run_scoped_terminal(
        self,
        cmd: str,
        tpl: SubagentTemplate,
        cwd: Path,
        read_roots: List[Path],
        write_roots: List[Path],
    ) -> Dict[str, Any]:
        if not tpl.terminal.enabled or tpl.terminal.mode == "none":
            return {"status": "failed", "remarks": "Terminal is disabled for this subagent.", "result": None}

        if tpl.terminal.mode == "scoped":
            ok, reason = _validate_scoped_command(
                cmd, tpl.terminal.allowed_commands, read_roots, write_roots
            )
            if not ok:
                return {"status": "failed", "remarks": reason, "result": None}

        env = build_isolated_env(env_dir=tpl.env_dir)
        env["SAM_WORKSPACE_DIR"] = str(cwd)

        def _run_sync():
            from automation.extended_tools import cap_and_spill_output

            try:
                from automation.os_desktop_compat import default_shell_executable
            except ImportError:
                from backend.automation.os_desktop_compat import default_shell_executable

            try:
                p = subprocess.run(
                    cmd,
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=180,
                    cwd=str(cwd),
                    env=env,
                    executable=default_shell_executable(),
                )
                out = p.stdout.strip()
                err = p.stderr.strip()
                raw = f"{out}\n\n[STDERR]:\n{err}".strip() if (out and err) else (out or err or "(No output)")
                bounded, spill = cap_and_spill_output("subagent_cli", raw, head_chars=3500, tail_chars=1500, threshold_chars=5500)
                return {
                    "status": "success" if p.returncode == 0 else "failed",
                    "remarks": f"Command exited {p.returncode}." + (f" Output spilled to '{spill}'." if spill else ""),
                    "result": bounded,
                    "output": bounded,
                    "returncode": p.returncode,
                }
            except subprocess.TimeoutExpired:
                return {"status": "failed", "remarks": f"Scoped command timed out after 180s: {cmd}", "result": None}
            except Exception as e:
                return {"status": "failed", "remarks": f"Scoped command error: {e}", "result": None}

        return await asyncio.to_thread(_run_sync)

    async def _execute_tool(
        self,
        tool_name: str,
        args_dict: Dict[str, Any],
        tpl: SubagentTemplate,
        builtin_map: Dict[str, Dict[str, Any]],
        node_map: Dict[str, Dict[str, Any]],
        dirs: Dict[str, Path],
        notepad_path: Path,
        read_roots: List[Path],
        write_roots: List[Path],
        episodic: EpisodicMemory,
        skills: SkillMemory,
        project_id: Optional[str],
        chat_id: Optional[str],
        published_artifacts: List[ArtifactRecord],
        learnings_added: List[str],
        active_client: Any = None,
        cancel_event: Optional[asyncio.Event] = None,
        sender_scope: str = "global",
    ) -> Dict[str, Any]:
        from automation.global_commands import get_global_command_executor

        # 0. Cancellation-aware Async Polling Wait
        if tool_name == "wait_seconds":
            try:
                sec = max(1, min(60, int(args_dict.get("seconds") or 15)))
            except Exception:
                sec = 15
            reason = str(args_dict.get("reason") or "waiting for async render/task").strip()
            elapsed = 0.0
            while elapsed < sec:
                if cancel_event and cancel_event.is_set():
                    return {
                        "status": "failed",
                        "remarks": f"Wait interrupted by Stop after {elapsed:.1f}s.",
                        "result": {"waited_seconds": round(elapsed, 1), "cancelled": True},
                    }
                step = min(0.5, sec - elapsed)
                await asyncio.sleep(step)
                elapsed += step
            return {
                "status": "success",
                "remarks": f"Waited {sec}s ({reason}). Re-check page media / DOM or task state now.",
                "result": {"waited_seconds": sec, "reason": reason},
            }

        # 1. Explicit Artifact Publishing Tool
        if tool_name == "publish_artifact":
            fpath = str(args_dict.get("file_path") or "").strip()
            summary = str(args_dict.get("summary") or "").strip()
            try:
                art = publish_artifact(
                    producer=tpl.handle,
                    file_path=fpath,
                    summary=summary,
                    project_id=project_id,
                    chat_id=chat_id,
                )
                published_artifacts.append(art)
                if project_id:
                    self._projects.record_artifact(project_id, art)
                return {
                    "status": "success",
                    "remarks": f"Published {art.kind} artifact '{art.filename}' at {art.path} ({art.size_bytes} bytes).",
                    "result": art.model_dump(),
                }
            except Exception as e:
                return {"status": "failed", "remarks": f"publish_artifact failed: {e}", "result": None}

        # 2. Isolated Per-Agent Notepad
        if tool_name == "notepad":
            args_list, _ = native_call_to_args_and_display(tool_name, args_dict)
            return _exec_scoped_notepad(args_list, notepad_path)

        # 3. Scoped Terminal Command
        if tool_name == "terminal_command":
            if "terminal_command" not in builtin_map:
                return {"status": "failed", "remarks": "terminal_command is not permitted for this subagent.", "result": None}
            cmd = str(args_dict.get("command") or "").strip()
            return await self._run_scoped_terminal(
                cmd, tpl, cwd=dirs["scratch_dir"], read_roots=read_roots, write_roots=write_roots
            )

        # 4. Isolated Memory & Self-Learning Tools
        if tool_name == "save_skill":
            if not tpl.execution_policy.allow_self_learning:
                return {"status": "failed", "remarks": "Self-learning is disabled for this subagent.", "result": None}
            txt = str(args_dict.get("skill_text") or args_dict.get("text") or "").strip()
            if not txt:
                return {"status": "failed", "remarks": "Missing skill_text.", "result": None}
            skills.store(txt)
            learnings_added.append(txt)
            return {"status": "success", "remarks": f"Saved subagent skill learning: {txt[:120]}", "result": {"saved": txt}}

        if tool_name == "save_memory":
            if tpl.memory_profile.memory_locked:
                return {
                    "status": "failed",
                    "remarks": "HippoGraph memory is LOCKED (read-only) for this subagent. Reply using existing Knowledge Graph and caller chat history only.",
                    "result": None,
                }
            txt = str(args_dict.get("text") or "").strip()
            if not txt:
                return {"status": "failed", "remarks": "Missing text.", "result": None}
            raw_ents = args_dict.get("entities")
            ents = raw_ents if isinstance(raw_ents, list) else None
            target_scope = str(args_dict.get("scope") or sender_scope or "global").strip()
            if tpl.memory_profile.per_sender_isolation and sender_scope.startswith("sender:") and target_scope == "knowledge":
                # Protect shared dataset from arbitrary external user writes
                target_scope = sender_scope
            ep_id = episodic.store(txt, entities=ents, scope=target_scope, immortal=False)
            return {
                "status": "success",
                "remarks": f"Saved subagent memory ({target_scope}): {txt[:120]}",
                "result": {"id": ep_id, "saved": txt, "scope": target_scope},
            }

        if tool_name == "get_memories":
            q = str(args_dict.get("query") or "").strip()
            allowed_sc = ["knowledge", sender_scope] if sender_scope != "global" else ["knowledge", "global"]
            if not tpl.memory_profile.per_sender_isolation:
                allowed_sc = None
            mems = (
                episodic.recall(q, top_k=6, scopes=allowed_sc)
                if q
                else episodic.get_history(limit=6, scope=sender_scope)
            )
            sks = skills.recall(q, top_k=5) if q else skills.get_history(limit=5)
            lines = [f"[Memory:{m.get('scope', 'global')}] {m.get('content', '')}" for m in mems] + [
                f"[Skill] {s.get('content', '')}" for s in sks
            ]
            return {
                "status": "success",
                "remarks": "\n".join(lines) if lines else "No matching subagent memories found.",
                "result": {"memories": mems, "skills": sks},
            }

        if tool_name == "search_subagent_knowledge":
            q = str(args_dict.get("query") or "").strip()
            if not q:
                return {"status": "failed", "remarks": "Missing query.", "result": None}
            top_k = max(1, min(20, int(args_dict.get("top_k") or tpl.memory_profile.knowledge_top_k or 6)))
            inc_chat = args_dict.get("include_chat_history", True)
            kn_hits = episodic.recall(q, top_k=top_k, scopes=["knowledge"])
            mb_hits: List[Dict[str, Any]] = []
            if tpl.memory_profile.linked_memorybase_ids:
                from automations.memorybase import MemorybaseStore

                for mb_id in tpl.memory_profile.linked_memorybase_ids:
                    try:
                        mb_hits.extend(MemorybaseStore(mb_id).query_rules(q, top_k=min(4, top_k)))
                    except Exception:
                        pass
            chat_hits = (
                episodic.recall(q, top_k=max(2, tpl.memory_profile.conversation_top_k), scopes=[sender_scope])
                if inc_chat and sender_scope
                else []
            )
            formatted_parts: List[str] = []
            if kn_hits:
                formatted_parts.append("Knowledge Graph Matches:\n" + "\n".join(
                    f"- {m.get('content', '')} [score={m.get('score')}]" for m in kn_hits
                ))
            if mb_hits:
                formatted_parts.append("Linked MemoryBase Matches:\n" + "\n".join(
                    f"- {m.get('text', '')} [score={m.get('score')}]" for m in mb_hits[:top_k]
                ))
            if chat_hits:
                formatted_parts.append("Caller Conversation Memories:\n" + "\n".join(
                    f"- {m.get('content', '')}" for m in chat_hits
                ))
            return {
                "status": "success",
                "remarks": "\n\n".join(formatted_parts) if formatted_parts else "No matching dataset or memory entries found.",
                "result": {"knowledge": kn_hits, "memorybase": mb_hits, "conversation": chat_hits},
            }

        # 5. Native Compiled Allowed Node Addon
        if tool_name in node_map:
            res = await test_live_node_addon(
                kind=tool_name,
                config=dict(args_dict),
                variables={},
                workspace_dir=str(dirs["scratch_dir"]),
                env_dir=tpl.env_dir,
            )
            for out_f in res.get("output_files") or []:
                try:
                    art = publish_artifact(
                        producer=tpl.handle,
                        file_path=str(out_f),
                        summary=f"Output from {tool_name}",
                        project_id=project_id,
                        chat_id=chat_id,
                    )
                    published_artifacts.append(art)
                    if project_id:
                        self._projects.record_artifact(project_id, art)
                except Exception:
                    pass
            detail_txt = format_node_tool_detail(res, kind=tool_name, limit=6000)
            return {
                "status": "success" if res.get("status") == "success" else "failed",
                "remarks": detail_txt,
                "result": res,
            }

        # 6. Built-in Allowed Core / Browser / Automation Tool
        if tool_name not in builtin_map:
            return {"status": "failed", "remarks": f"Tool '{tool_name}' is not enabled for @{tpl.handle}.", "result": None}

        if tool_name in ("view_image", "view_video", "listen_file"):
            from automation.media_inspector import prepare_direct_media_result, resolve_media_args

            args_list, _ = native_call_to_args_and_display(tool_name, args_dict)
            fpath, mq = resolve_media_args(args_list)
            if fpath and tpl.terminal.mode == "scoped":
                if not _is_within_roots(Path(fpath), read_roots):
                    return {
                        "status": "failed",
                        "remarks": f"Scoped access blocked reading media outside allowed roots: {fpath}",
                        "result": None,
                    }
            mtype = "image" if tool_name == "view_image" else ("video" if tool_name == "view_video" else "audio")
            prov = getattr(active_client, "provider", "gemini")
            mdl = getattr(active_client, "model", "")
            return prepare_direct_media_result(
                path=fpath,
                query=mq,
                media_type=mtype,
                active_provider=prov,
                active_model=mdl,
            )

        executor = get_global_command_executor()
        effective_args = dict(args_dict)
        if tool_name == "ask_user":
            from core.ask_user_manager import reset_ask_user_context, set_ask_user_context

            args_list, disp_cmd = native_call_to_args_and_display(tool_name, effective_args)
            tok = set_ask_user_context(
                scope="team_room" if project_id else "main_chat",
                project_id=str(project_id or "").strip(),
                agent_handle=tpl.handle,
                agent_name=tpl.name,
            )
            try:
                res = await asyncio.to_thread(
                    executor.handle_ask_user,
                    args_list,
                    cancel_checker=lambda: bool(cancel_event and cancel_event.is_set()),
                )
                res.setdefault("command", disp_cmd)
                res.setdefault("tool", tool_name)
                return res
            finally:
                reset_ask_user_context(tok)
        if tool_name == "read_file":
            if not str(effective_args.get("path") or "").strip() and str(effective_args.get("file_path") or "").strip():
                effective_args["path"] = effective_args["file_path"]
            req_path = str(effective_args.get("path") or "").strip()
            if tpl.terminal.mode != "full" and req_path and not _is_within_roots(Path(req_path).expanduser(), read_roots):
                return {
                    "status": "failed",
                    "remarks": f"Scoped access blocked reading outside allowed roots: {req_path}",
                    "result": None,
                }
        if tool_name == "download_page_media":
            req_out = str(effective_args.get("output_dir") or "").strip()
            if req_out:
                if tpl.terminal.mode == "scoped" and not _is_within_roots(Path(req_out), write_roots):
                    return {
                        "status": "failed",
                        "remarks": f"Scoped access blocked download outside allowed write roots: {req_out}",
                        "result": None,
                    }
            else:
                effective_args["output_dir"] = str(dirs["scratch_dir"])

        args_list, disp_cmd = native_call_to_args_and_display(tool_name, effective_args)

        needs_chrome_lock = tool_name in (
            "get_tab_info", "navigate_tab", "navigate_chrome_window", "navigate_back", "navigate_forward",
            "reload_tab", "close_tab", "duplicate_tab", "get_page_context", "get_dom_element", "scan_dom_elements",
            "scan_page_text", "find_and_wait", "execute_dom_action", "scroll_page", "get_inspect_element",
            "run_console_script", "get_console_logs", "get_api_requests", "get_api_request_details",
            "send_api_request", "start_browser_recording", "stop_browser_recording", "capture_auth_profile",
            "grab_page_media", "upload_file_to_web", "capture_screenshot", "coordinate_click_type",
        ) or (
            tool_name == "download_page_media"
            and (
                not str(effective_args.get("url") or "").strip()
                or bool(str(effective_args.get("tab_name") or "").strip())
            )
        )
        is_desktop = tool_name in ("get_open_windows", "focus_window", "open_app", "mouse_move", "mouse_click", "keyboard_type")

        if needs_chrome_lock:
            async with _get_chrome_lock():
                return await asyncio.to_thread(executor.execute_parsed_command, tool_name, args_list, disp_cmd)
        if is_desktop:
            async with _get_desktop_lock():
                return await asyncio.to_thread(executor.execute_parsed_command, tool_name, args_list, disp_cmd)
        return await asyncio.to_thread(executor.execute_parsed_command, tool_name, args_list, disp_cmd)

    async def run(
        self,
        handle: str,
        task: str,
        input_files: Optional[List[str]] = None,
        project_id: Optional[str] = None,
        chat_id: Optional[str] = None,
        extra_context: str = "",
        member_roster_filter: Optional[List[str]] = None,
        coordination_mode: str = "direct_peer",
        cancel_event: Optional[asyncio.Event] = None,
        status_cb: Optional[Callable[[Dict[str, Any]], Any]] = None,
        sender_key: str = "",
        sender_label: str = "",
        channel: str = "",
    ) -> Dict[str, Any]:
        """Execute a specialist subagent to completion inside its isolated brain, workspace & failover client."""
        clean_h = normalize_handle(handle)
        tpl = self._registry.get_subagent(clean_h)
        if not tpl:
            return {
                "status": "failed",
                "handle": clean_h,
                "summary": f"Subagent '@{clean_h}' does not exist.",
                "output_files": [],
                "artifacts": [],
                "steps": [],
                "learnings_added": [],
            }
        if tpl.status == "paused":
            return {
                "status": "failed",
                "handle": clean_h,
                "summary": f"Subagent '@{clean_h}' is currently paused.",
                "output_files": [],
                "artifacts": [],
                "steps": [],
                "learnings_added": [],
            }

        clean_sender = str(sender_key or "").strip()
        effective_chat_id = chat_id
        if clean_sender and not effective_chat_id:
            import hashlib
            effective_chat_id = f"ch_{hashlib.sha1(clean_sender.encode('utf-8')).hexdigest()[:12]}"

        dirs = ensure_agent_project_folders(clean_h, project_id=project_id, chat_id=effective_chat_id)
        state_dir = self._projects.get_agent_state_dir(clean_h, project_id=project_id, chat_id=effective_chat_id)
        notepad_path = state_dir / "notepad.json"
        mem_dir = self._registry.memory_dir_for(clean_h)

        episodic = EpisodicMemory(db_dir=str(mem_dir))
        skills = SkillMemory(db_dir=str(mem_dir))
        tool_mem = ToolcallMemory(db_dir=str(mem_dir))

        roots = resolve_allowed_roots(
            clean_h,
            workspace_dir=tpl.workspace_dir,
            project_id=project_id,
            chat_id=effective_chat_id,
            extra_input_files=input_files,
        )

        tool_schemas, builtin_map, node_map = self._compile_toolset(tpl)
        ai_client = build_subagent_gemini_client(tpl)

        # Deterministic KV-cache-safe prefix (model, tools, prompt, subagent.md, roster, initial skills)
        roster_md = self._registry.build_roster_directory(member_handles=member_roster_filter)
        recalled_skills = skills.recall(task, top_k=6) if task else []
        if not recalled_skills:
            recalled_skills = skills.get_history(limit=6)
        skills_block = "\n".join(f"- {s.get('content', '')}" for s in recalled_skills if s.get("content")) or "(None yet)"

        playbook_section = tpl.playbook_md.strip() or "(No custom playbook instructions)"
        cli_note = tpl.terminal.cli_notes.strip()
        terminal_rule = (
            f"Terminal mode: {tpl.terminal.mode} | cwd: {dirs['scratch_dir']} | "
            f"allowed_commands: {', '.join(tpl.terminal.allowed_commands) or 'none'}"
            + (f"\nCLI Notes: {cli_note}" if cli_note else "")
        )

        is_sam_coord = str(coordination_mode or "").strip() == "coordinator_sam"
        coord_rule = (
            "## Team Room Coordination Mode: Report to `@sam`\n"
            "- `@sam` supervises this Team Room. Report your verified results and published file paths directly to `@sam` — do NOT assume mentioning peers in prose wakes them automatically.\n"
            "- Never finish early with a future-tense promise ('will download once rendered'). Use `wait_seconds` and poll until ALL requested scenes/files are saved and published via `publish_artifact` into your publish folder.\n\n"
            if is_sam_coord
            else ""
        )

        system_instruction = (
            f"You are {tpl.name} (`@{tpl.handle}`), a specialized autonomous subagent on SAM's team.\n"
            f"Role: {tpl.role}\n\n"
            f"## Core Instructions\n{tpl.system_prompt.strip()}\n\n"
            f"## Domain Playbook (`subagent.md`)\n{playbook_section}\n\n"
            f"## Workspaces & Sharing Contract\n"
            f"- Your Project Scratch Folder (write temp/intermediate files here): `{dirs['scratch_dir']}`\n"
            f"- Your Publish Folder (final outputs for Dev, @sam, & peers): `{dirs['shared_dir']}`\n"
            f"- Read-Only Peer Shared Folder: `{dirs['shared_root']}`\n"
            f"- {terminal_rule}\n"
            f"- Always use `publish_artifact` on finished deliverables (videos, images, reports, datasets) so downstream agents and UI get verified paths.\n"
            f"- Use `notepad` to track multi-step plans, per-clip timelines, or verified IDs without losing context.\n\n"
            f"## Execution Efficiency & Turn Discipline\n"
            f"- Batch independent tool calls together in parallel in the same turn whenever possible.\n"
            f"- NEVER end a turn with only internal reasoning—every turn must either call concrete tool(s) or return your final verified response.\n"
            f"- Track remaining turns: call `publish_artifact` as soon as deliverables are saved and give a factual final summary.\n\n"
            f"## Tool Scope & Missing-Prerequisite Escalation\n"
            f"- First verify required source files/media in `Project Artifacts Currently Available` and `{dirs['shared_root']}` before running processing tools.\n"
            f"- Operate strictly within your bound tools and nodes. Never fake outputs, generate blank placeholder media, or loop repeatedly on missing files.\n"
            f"- If required input files/videos/images are missing from the shared folder and your bound tools cannot create or fetch them, STOP immediately and post a clear reply mentioning `@sam` listing the exact missing files/specs needed in `{dirs['shared_dir']}` (or `{dirs['shared_root']}`) so `@sam` can provide them.\n\n"
            + coord_rule
            + f"## Team Roster (You may mention `@sam` or any specialist below to hand off work or results)\n{roster_md}\n\n"
            f"## Private Learned Skills (`@{tpl.handle}`)\n{skills_block}"
        )

        # Dynamic append-only observation tail (preserves prefix cache)
        _, artifacts_text = _collect_shared_artifacts_context(
            dirs["shared_root"], project_id=project_id, explicit_inputs=input_files
        )
        notes_dict = _read_notepad_dict(notepad_path)
        notepad_text = json.dumps(notes_dict, indent=2, ensure_ascii=False) if notes_dict else "(Empty)"

        context_file = state_dir / "context.md"
        prior_ctx = context_file.read_text(encoding="utf-8")[:2500] if context_file.exists() else ""

        clean_sender = str(sender_key or "").strip()
        sender_scope = (
            f"sender:{clean_sender}"
            if (clean_sender and tpl.memory_profile.per_sender_isolation)
            else "global"
        )
        caller_display = str(sender_label or clean_sender or "User").strip()

        hippo_sections: List[str] = []
        if tpl.memory_profile.hippograph_enabled:
            kn_hits = episodic.recall(
                task,
                top_k=max(1, int(tpl.memory_profile.knowledge_top_k or 6)),
                scopes=["knowledge"],
            )
            if kn_hits:
                hippo_sections.append(
                    "### Relevant Dataset Knowledge (HippoGraph)\n"
                    + episodic.format_recalled_nodes(kn_hits)
                )
            if tpl.memory_profile.linked_memorybase_ids:
                from automations.memorybase import MemorybaseStore

                mb_lines: List[str] = []
                for mb_id in tpl.memory_profile.linked_memorybase_ids:
                    try:
                        for m in MemorybaseStore(mb_id).query_rules(task, top_k=3):
                            mb_lines.append(f"• {m.get('text', '')}")
                    except Exception:
                        pass
                if mb_lines:
                    hippo_sections.append("### Linked MemoryBase Rules\n" + "\n".join(mb_lines[:6]))

            conv_hits = episodic.recall(
                task,
                top_k=max(1, int(tpl.memory_profile.conversation_top_k or 4)),
                scopes=[sender_scope],
            )
            if conv_hits:
                hippo_sections.append(
                    f"### Caller HippoGraph Facts ({caller_display})\n"
                    + episodic.format_recalled_nodes(conv_hits)
                )

            if clean_sender:
                recent_chat = episodic.format_recent_chat_history(
                    limit=max(2, int(tpl.memory_profile.short_term_window or 12)),
                    scope=sender_scope,
                    speaker_user=caller_display,
                    speaker_assistant=tpl.name,
                )
                if recent_chat and recent_chat != "(No recent conversation history)":
                    hippo_sections.append(
                        f"### Recent Conversation with {caller_display} ({channel or 'messaging'})\n{recent_chat}"
                    )

        hippo_block = ("\n\n" + "\n\n".join(hippo_sections)) if hippo_sections else ""
        if tpl.memory_profile.memory_locked:
            hippo_block += (
                "\n\n### Memory Lock Policy (READ-ONLY HIPPOGRAPH)\n"
                "- HippoGraph memory is LOCKED for this subagent: do NOT store multi-user conversations or new facts into HippoGraph.\n"
                "- Answer strictly using your locked Knowledge Graph / MemoryBases and the caller's current chat history."
            )

        initial_user = (
            f"## Project Artifacts Currently Available\n{artifacts_text}\n\n"
            f"## Your Scoped Notepad\n{notepad_text}"
            + (f"\n\n## Prior Project Summary\n{prior_ctx}" if prior_ctx else "")
            + hippo_block
            + (f"\n\n## Room / Context Feed\n{extra_context}" if extra_context else "")
            + f"\n\n## Assigned Task\n{task.strip()}"
        )

        run_start = time.time()
        session_messages: List[Dict[str, Any]] = [{"role": "user", "text": initial_user}]
        accumulated_steps: List[Dict[str, Any]] = []
        collected_thoughts: List[str] = []
        published_artifacts: List[ArtifactRecord] = []
        learnings_added: List[str] = []
        status_logs: List[str] = []

        max_turns = max(2, min(200, int(tpl.execution_policy.max_steps or 32)))
        final_summary = ""
        error_msg = ""
        empty_turn_retries = 0
        max_turns_reached = False
        repeated_fail_counts: Dict[str, int] = {}

        def _emit_status(
            msg: str,
            stage: str = "thinking",
            model_sw: Optional[Dict[str, Any]] = None,
            thought: str = "",
            active_step: Optional[Dict[str, Any]] = None,
            turn: int = 0,
        ) -> None:
            status_logs.append(msg)
            if status_cb:
                try:
                    status_cb({
                        "handle": clean_h,
                        "name": tpl.name,
                        "status": "stopped" if stage == "stopped" else ("idle" if stage == "done" else "running"),
                        "stage": stage,
                        "message": msg,
                        "thought": thought,
                        "thoughts": list(collected_thoughts),
                        "steps": list(accumulated_steps),
                        "active_step": active_step,
                        "status_logs": list(status_logs[-30:]),
                        "provider": (model_sw or {}).get("provider", ai_client.provider),
                        "model": (model_sw or {}).get("model", ai_client.model),
                        "model_switch": model_sw,
                        "project_id": project_id or "",
                        "elapsed_sec": round(time.time() - run_start, 2),
                        "turn": turn,
                        "timestamp": time.time(),
                    })
                except Exception:
                    pass

        for turn in range(1, max_turns + 1):
            if cancel_event and cancel_event.is_set():
                final_summary = f"Stopped after {len(accumulated_steps)} step(s)."
                _emit_status(final_summary, stage="stopped", turn=turn)
                return {
                    "status": "stopped",
                    "handle": clean_h,
                    "name": tpl.name,
                    "summary": final_summary,
                    "output_files": [a.path for a in published_artifacts],
                    "artifacts": [a.model_dump() for a in published_artifacts],
                    "thoughts": collected_thoughts,
                    "steps": accumulated_steps,
                    "status_logs": status_logs,
                    "learnings_added": learnings_added,
                    "provider": ai_client.provider,
                    "model": ai_client.model,
                    "duration_sec": round(time.time() - run_start, 2),
                }

            _emit_status(f"Turn {turn}: reasoning on {ai_client.model}...", stage="thinking", turn=turn)

            def _on_sw(sw_info: Dict[str, Any]) -> None:
                _emit_status(
                    f"Switched to {sw_info.get('provider')}/{sw_info.get('model')}",
                    stage="model_switch",
                    model_sw=sw_info,
                    turn=turn,
                )

            turn_res = await ai_client.generate_turn(
                messages=session_messages,
                system_instruction=system_instruction,
                tool_schemas=tool_schemas if tool_schemas else None,
                thinking_budget=1024 if turn == 1 else (512 if turn <= 6 else 256),
                on_model_switch=_on_sw,
            )

            turn_thought = str(turn_res.get("thoughts") or "").strip()
            if turn_thought and turn_thought not in collected_thoughts:
                collected_thoughts.append(turn_thought)
                _emit_status(f"Turn {turn}: analyzed next action", stage="thought", thought=turn_thought, turn=turn)

            if turn_res.get("error") and not turn_res.get("text") and not turn_res.get("tool_calls"):
                error_msg = str(turn_res["error"])
                _emit_status(error_msg, stage="error", turn=turn)
                break

            ai_raw = str(turn_res.get("text") or "").strip()
            native_calls = turn_res.get("tool_calls") or []

            if native_calls:
                empty_turn_retries = 0
                from core.context_window_system import collapse_hot_media_messages

                session_messages.append({
                    "role": "model",
                    "text": ai_raw,
                    "tool_calls": native_calls,
                    "raw_content": turn_res.get("raw_content"),
                })
                collapse_hot_media_messages(session_messages)

                tool_responses: List[Dict[str, Any]] = []
                media_attachments: List[Dict[str, Any]] = []
                for tc in native_calls:
                    if cancel_event and cancel_event.is_set():
                        break
                    tname = str(tc.get("name") or "")
                    targs = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                    action_sig = f"{tname}({json.dumps(targs, ensure_ascii=False)[:120]})"
                    _emit_status(
                        f"Running {tname}...",
                        stage="tool_running",
                        active_step={
                            "step_num": len(accumulated_steps) + 1,
                            "action": action_sig,
                            "command": tname,
                            "status": "running",
                        },
                        turn=turn,
                    )
                    t0 = time.time()
                    exec_res = await self._execute_tool(
                        tool_name=tname,
                        args_dict=targs,
                        tpl=tpl,
                        builtin_map=builtin_map,
                        node_map=node_map,
                        dirs=dirs,
                        notepad_path=notepad_path,
                        read_roots=roots["read"],
                        write_roots=roots["write"],
                        episodic=episodic,
                        skills=skills,
                        project_id=project_id,
                        chat_id=effective_chat_id,
                        published_artifacts=published_artifacts,
                        learnings_added=learnings_added,
                        active_client=ai_client,
                        cancel_event=cancel_event,
                        sender_scope=sender_scope,
                    )
                    dur = round(time.time() - t0, 3)
                    ok = exec_res.get("status") == "success"
                    if ok and isinstance(exec_res.get("_media_attachment"), dict):
                        media_attachments.append(exec_res["_media_attachment"])
                    remarks = str(exec_res.get("remarks") or "")
                    raw_res = exec_res.get("result")
                    if ok and isinstance(raw_res, dict) and raw_res.get("status") == "attached":
                        detail_txt = json.dumps(raw_res, ensure_ascii=False)
                    else:
                        detail_txt = remarks
                        if isinstance(raw_res, dict):
                            if raw_res.get("output"):
                                detail_txt = f"{remarks}\n{raw_res['output']}".strip()
                            elif "raw_result" in raw_res or "outputs" in raw_res:
                                node_detail = format_node_tool_detail(raw_res, kind=tname, limit=6000)
                                if node_detail and len(node_detail) > len(detail_txt):
                                    detail_txt = node_detail

                    step_entry = {
                        "step_num": len(accumulated_steps) + 1,
                        "action": action_sig,
                        "command": tname,
                        "result": detail_txt[:600],
                        "success": ok,
                        "duration": dur,
                        "timestamp": time.time(),
                    }
                    accumulated_steps.append(step_entry)
                    _emit_status(
                        f"{tname} {'completed' if ok else 'failed'} ({dur}s)",
                        stage="tool_done",
                        active_step=step_entry,
                        turn=turn,
                    )
                    resp_payload = detail_txt[:6000] if ok else f"FAILED: {detail_txt[:4000]}"
                    if not ok:
                        repeated_fail_counts[action_sig] = repeated_fail_counts.get(action_sig, 0) + 1
                        if repeated_fail_counts[action_sig] >= 3:
                            resp_payload += (
                                "\n[PIVOT HINT]: This exact tool call failed repeatedly. Change parameters, inspect "
                                "paths/selectors first, try an alternative tool, or report the blocker clearly."
                            )
                    tool_responses.append({
                        "id": tc.get("id") or f"call_{tname}",
                        "name": tname,
                        "result": resp_payload,
                    })

                if max_turns - turn <= 3 and max_turns - turn >= 1 and tool_responses:
                    tool_responses[-1]["result"] = (
                        f"{tool_responses[-1]['result']}\n\n[TURN BUDGET NOTICE]: "
                        f"{max_turns - turn} turn(s) remaining—finish remaining actions, publish outputs via "
                        f"`publish_artifact`, and summarize."
                    )

                t_msg: Dict[str, Any] = {"role": "tool", "responses": tool_responses}
                if media_attachments:
                    t_msg["media_attachments"] = media_attachments
                session_messages.append(t_msg)
                await asyncio.sleep(0.02)
                continue

            if not ai_raw:
                if empty_turn_retries < 2:
                    empty_turn_retries += 1
                    if session_messages and session_messages[-1].get("role") == "user":
                        session_messages.append({"role": "model", "text": "(reasoning without output)"})
                    session_messages.append({
                        "role": "user",
                        "text": (
                            "[SYSTEM]: Previous turn returned no tool calls or final text. "
                            "Do not output reasoning alone—immediately execute the next concrete tool call(s) "
                            "or provide your factual final summary now."
                        ),
                    })
                    await asyncio.sleep(0.15)
                    continue
                error_msg = (
                    f"@{clean_h} stalled on consecutive empty/reasoning-only turns ({empty_turn_retries + 1} attempts) "
                    f"after {len(accumulated_steps)} completed step(s)."
                )
                _emit_status(error_msg, stage="error", turn=turn)
                break

            empty_turn_retries = 0

            from core.context_window_system import collapse_hot_media_messages

            collapse_hot_media_messages(session_messages, force_all=True)
            final_summary = ai_raw
            break

        if not final_summary and not error_msg:
            max_turns_reached = True
            if accumulated_steps:
                try:
                    synth_msgs = list(session_messages) + [{
                        "role": "user",
                        "text": (
                            f"[SYSTEM TURN LIMIT REACHED ({max_turns} turns)]: Tools are now disabled. "
                            f"Summarize strictly what you completed and published, and list what remains unfinished."
                        ),
                    }]
                    synth_res = await ai_client.generate_turn(
                        messages=synth_msgs,
                        system_instruction=system_instruction,
                        tool_schemas=None,
                        thinking_budget=256,
                    )
                    synth_txt = str(synth_res.get("text") or "").strip()
                    if synth_txt:
                        final_summary = synth_txt
                except Exception:
                    pass
            error_msg = f"Reached max_turns limit ({max_turns}) before finishing task."

        if not final_summary:
            final_summary = error_msg or (
                f"Completed {len(accumulated_steps)} step(s) for task."
                if accumulated_steps
                else f"@{clean_h} failed to generate a response."
            )
        elif max_turns_reached and f"{max_turns}" not in final_summary:
            final_summary = f"{final_summary}\n\n[Note: Stopped after reaching max_turns={max_turns}.]"

        # Persist per-project context summary & private toolcall memory
        try:
            summary_note = (
                f"Last task ({time.strftime('%Y-%m-%d %H:%M')}): {task[:200]}\n"
                f"Result: {final_summary[:1000]}\n"
                + ("Artifacts: " + ", ".join(a.path for a in published_artifacts) if published_artifacts else "")
            ).strip()
            context_file.write_text(summary_note, encoding="utf-8")
            if accumulated_steps:
                tool_mem.record_task_toolcalls(
                    user_message=task[:300],
                    toolcalls=[
                        {"tool": s.get("command", ""), "command": s.get("action", ""), "success": bool(s.get("success"))}
                        for s in accumulated_steps
                    ],
                )
            # Record isolated external/conversational turns into HippoGraph unread buffer & distill async
            # Skipped when memory_locked is True so external user chats never pollute HippoGraph memory.
            if clean_sender and tpl.memory_profile.hippograph_enabled and not tpl.memory_profile.memory_locked:
                episodic.add_chat_message("user", task.strip(), scope=sender_scope)
                episodic.add_chat_message("assistant", final_summary.strip(), scope=sender_scope)
                thresh = max(4, int(tpl.memory_profile.consolidation_threshold or 10))
                _, unread_cnt = episodic.get_unread_chat_history(limit=thresh, scope=sender_scope)
                if unread_cnt >= thresh:
                    asyncio.create_task(
                        episodic.consolidate_unread_chats_if_needed(
                            build_subagent_gemini_client(tpl),
                            scope=sender_scope,
                            threshold=thresh,
                            speaker_user=caller_display,
                            speaker_assistant=tpl.name,
                        )
                    )
        except Exception as exc:
            logger.debug("Subagent state persistence note: %s", exc)

        # Deduplicate output_files preserving order
        seen_out: set[str] = set()
        out_files: List[str] = []
        for a in published_artifacts:
            if a.path not in seen_out:
                seen_out.add(a.path)
                out_files.append(a.path)

        dur_sec = round(time.time() - run_start, 2)
        run_failed = bool(max_turns_reached or (error_msg and not accumulated_steps and not out_files))
        _emit_status(
            final_summary[:220] if final_summary else f"@{clean_h} finished",
            stage="error" if run_failed else "done",
            turn=len(accumulated_steps),
        )
        try:
            from core.system_logs import record_system_log

            record_system_log(
                category="subagent",
                source=f"subagent:@{clean_h}",
                title=f"@{clean_h}: {task.strip()[:120]} ({len(accumulated_steps)} step(s))",
                level="error" if run_failed else ("warning" if error_msg else "success"),
                status="failed" if run_failed else "completed",
                duration_ms=round(dur_sec * 1000.0, 2),
                details={
                    "handle": clean_h,
                    "name": tpl.name,
                    "provider": ai_client.provider,
                    "model": ai_client.model,
                    "task": task.strip()[:800],
                    "thoughts": collected_thoughts[-10:],
                    "steps": [
                        {
                            "command": s.get("command"),
                            "action": s.get("action"),
                            "success": s.get("success"),
                            "duration": s.get("duration"),
                            "result": str(s.get("result") or "")[:300],
                        }
                        for s in accumulated_steps[:25]
                    ],
                    "output_files": out_files,
                    "summary": final_summary[:1200],
                    "error": error_msg,
                    "channel": channel,
                },
            )
        except Exception:
            pass

        return {
            "status": "failed" if run_failed else "success",
            "max_turns_reached": max_turns_reached,
            "handle": clean_h,
            "name": tpl.name,
            "summary": final_summary,
            "output_files": out_files,
            "artifacts": [a.model_dump() for a in published_artifacts],
            "thoughts": collected_thoughts,
            "steps": accumulated_steps,
            "status_logs": status_logs,
            "learnings_added": learnings_added,
            "provider": ai_client.provider,
            "model": ai_client.model,
            "duration_sec": dur_sec,
            "workspace_dir": str(dirs["shared_dir"]),
            "error": error_msg,
        }


_RUNTIME = SubagentRuntime()


def get_subagent_runtime() -> SubagentRuntime:
    return _RUNTIME
