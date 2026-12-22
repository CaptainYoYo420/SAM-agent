from __future__ import annotations

import json
import shutil
from typing import Any, Dict, List, Optional

from automations.addon_registry import get_addon_registry
from automations.cli_provisioner import resolve_binary_in_env
from core.tool_registry import TOOL_DEFINITIONS
from subagents.models import SubagentTemplate, normalize_handle
from subagents.projects import get_project_manager
from subagents.registry import get_subagent_registry
from subagents.room_coordinator import get_team_room_coordinator
from subagents.runtime import get_subagent_runtime
from subagents.validator import validate_subagent


def _parse_json_arg(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


def _parse_csv_or_list(raw: Any) -> List[str]:
    if raw is None or raw == "":
        return []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    parsed = _parse_json_arg(raw, None)
    if isinstance(parsed, list):
        return [str(x).strip() for x in parsed if str(x).strip()]
    return [p.strip() for p in str(raw).split(",") if p.strip()]


def _inspect_missing_capabilities(
    allowed_nodes: List[str],
    allowed_tools: List[str],
    allowed_commands: List[str],
    env_dir: str = "",
) -> Dict[str, Any]:
    addon_reg = get_addon_registry()
    known_tools = {t["name"] for t in TOOL_DEFINITIONS} | {t["name"] for t in addon_reg.list_tools()}

    missing_nodes: List[str] = []
    broken_nodes: List[Dict[str, Any]] = []
    for k in allowed_nodes:
        if not addon_reg.get_node(k):
            missing_nodes.append(k)
        else:
            audit = addon_reg.audit_node(k)
            if not audit.get("valid"):
                broken_nodes.append({
                    "kind": k,
                    "file_path": audit.get("file_path", ""),
                    "errors": audit.get("errors", []),
                })

    missing_tools = [t for t in allowed_tools if t not in known_tools]
    missing_clis = [
        c for c in allowed_commands
        if not resolve_binary_in_env(c, env_dir=env_dir) and not shutil.which(c)
    ]
    return {
        "missing_nodes": missing_nodes,
        "broken_nodes": broken_nodes,
        "missing_tools": missing_tools,
        "missing_clis": missing_clis,
    }


def exec_list_subagents(_args: List[str]) -> Dict[str, Any]:
    reg = get_subagent_registry()
    items = [
        {
            "handle": a.handle,
            "name": a.name,
            "role": a.role,
            "status": a.status,
            "is_builtin": a.is_builtin,
            "terminal_mode": a.terminal.mode,
            "allowed_commands": a.terminal.allowed_commands,
            "allowed_nodes": a.allowed_nodes,
            "allowed_tools": a.allowed_tools,
            "workspace_dir": a.workspace_dir,
        }
        for a in reg.list_subagents()
    ]
    lines = [
        f"- @{it['handle']} ({it['name']} [{it['status']}]): {it['role'][:120]} | nodes={it['allowed_nodes']}"
        for it in items
    ]
    return {
        "status": "success",
        "remarks": f"Found {len(items)} subagent(s).\n" + "\n".join(lines),
        "result": {"subagents": items},
    }


def exec_get_subagent(args: List[str]) -> Dict[str, Any]:
    reg = get_subagent_registry()
    addon_reg = get_addon_registry()
    handle = str(args[0]).strip() if args else ""
    tpl = reg.get_subagent(handle)
    if not tpl:
        return {"status": "failed", "remarks": f"Subagent '@{handle}' not found.", "result": None}
    if tpl.memory_profile.memory_locked:
        return {
            "status": "failed",
            "remarks": f"@{tpl.handle}'s HippoGraph memory is LOCKED. Unlock memory first before ingesting new datasets.",
            "result": None,
        }
    val = validate_subagent(tpl.handle, save_result=False)
    node_files: Dict[str, str] = {}
    for k in tpl.allowed_nodes:
        src = addon_reg.get_node_source(k)
        if src and src.get("file_path"):
            node_files[k] = str(src["file_path"])
    status_note = (
        "validation=VALID"
        if val.get("valid")
        else f"validation=INVALID ({len(val.get('errors') or [])} error(s): {'; '.join((val.get('errors') or [])[:3])})"
    )
    return {
        "status": "success",
        "remarks": (
            f"Loaded subagent '@{tpl.handle}' ({tpl.name}, status={tpl.status}, {status_note})."
            + (f"\nBound node files: {json.dumps(node_files)}" if node_files else "")
        ),
        "result": {**tpl.model_dump(), "validation": val, "node_files": node_files},
    }


def exec_create_subagent(args: List[str]) -> Dict[str, Any]:
    """
    Create or stage an editable Subagent Preview Card (`confirm_preview=True` default).
    Enforces Tool-First verification: if required domain nodes/CLIs do not exist yet, instructs
    Main SAM to ask Dev permission to install/build tools first before final activation.
    """
    reg = get_subagent_registry()
    payload: Dict[str, Any] = {}
    if len(args) == 1:
        parsed_single = _parse_json_arg(args[0], None)
        if isinstance(parsed_single, dict):
            payload = parsed_single

    if not payload:
        # [handle, name, role, system_prompt, playbook_md, allowed_nodes, allowed_tools, allowed_commands, terminal_mode, confirm_preview, spec_json]
        raw_spec = _parse_json_arg(args[10] if len(args) > 10 else None, None)
        if isinstance(raw_spec, dict):
            payload.update(raw_spec)
        slots = (
            (0, "handle"),
            (1, "name"),
            (2, "role"),
            (3, "system_prompt"),
            (4, "playbook_md"),
            (8, "terminal_mode"),
        )
        for idx, k in slots:
            if len(args) > idx and str(args[idx] or "").strip():
                payload[k] = str(args[idx]).strip()
        if len(args) > 5 and str(args[5] or "").strip():
            payload["allowed_nodes"] = _parse_csv_or_list(args[5])
        if len(args) > 6 and str(args[6] or "").strip():
            payload["allowed_tools"] = _parse_csv_or_list(args[6])
        if len(args) > 7 and str(args[7] or "").strip():
            payload["allowed_commands"] = _parse_csv_or_list(args[7])
        if len(args) > 9 and str(args[9] or "").strip():
            payload["confirm_preview"] = str(args[9]).strip().lower() not in ("false", "0", "no")

    handle = normalize_handle(payload.get("handle") or payload.get("name") or "")
    name = str(payload.get("name") or handle.replace("_", " ").title()).strip()
    if not handle or not name:
        return {"status": "failed", "remarks": "Provide at least 'handle' and 'name'.", "result": None}

    allowed_nodes = _parse_csv_or_list(payload.get("allowed_nodes"))
    allowed_tools = _parse_csv_or_list(payload.get("allowed_tools")) or [
        "read_file", "write_code", "explore_folder", "find_file", "notepad", "save_skill", "save_memory", "get_memories"
    ]
    allowed_commands = _parse_csv_or_list(payload.get("allowed_commands")) or ["python3"]
    if "terminal_command" not in allowed_tools and payload.get("terminal_mode", "scoped") != "none":
        allowed_tools.append("terminal_command")

    t_mode = str(payload.get("terminal_mode") or (payload.get("terminal") or {}).get("mode") or "scoped").strip().lower()
    if t_mode not in ("none", "scoped", "full"):
        t_mode = "scoped"

    env_dir = str(payload.get("env_dir") or "").strip()
    missing_check = _inspect_missing_capabilities(allowed_nodes, allowed_tools, allowed_commands, env_dir=env_dir)

    if (missing_check["missing_nodes"] or missing_check["broken_nodes"] or missing_check["missing_clis"]) and payload.get("force_without_tools") is not True:
        missing_parts = []
        if missing_check["missing_nodes"]:
            missing_parts.append(f"missing nodes: {', '.join(missing_check['missing_nodes'])}")
        if missing_check["broken_nodes"]:
            broken_desc = "; ".join(
                f"{b['kind']} ({b.get('file_path', '')}): {', '.join(b.get('errors') or [])}"
                for b in missing_check["broken_nodes"]
            )
            missing_parts.append(f"broken nodes: {broken_desc}")
        if missing_check["missing_clis"]:
            missing_parts.append(f"missing CLIs/binaries: {', '.join(missing_check['missing_clis'])}")
        return {
            "status": "failed",
            "remarks": (
                f"Cannot finalize @{handle} yet — required domain capabilities have missing or broken components ({'; '.join(missing_parts)}). "
                "TOOL-FIRST RULE: Install missing CLIs (`install_node_dependency`), build or repair nodes "
                "(`generate_cli_nodes` / `create_or_update_node_addon` using `ctx.get(...)` — never bare `config.get`) "
                "and run `test_node_addon` before creating/activating the subagent."
            ),
            "result": {"handle": handle, **missing_check},
        }

    mp_payload = payload.get("model_profile") if isinstance(payload.get("model_profile"), dict) else {}
    for mk_src, mk_dst in (
        ("key_id", "key_id"),
        ("provider", "provider"),
        ("model", "model"),
        ("fallback_to_global_sequence", "fallback_to_global_sequence"),
    ):
        if mk_src in payload and mk_dst not in mp_payload:
            mp_payload[mk_dst] = payload[mk_src]

    mem_payload = payload.get("memory_profile") if isinstance(payload.get("memory_profile"), dict) else {}
    for mem_k in (
        "hippograph_enabled",
        "memory_locked",
        "per_sender_isolation",
        "short_term_window",
        "consolidation_threshold",
        "knowledge_top_k",
        "conversation_top_k",
    ):
        if mem_k in payload and mem_k not in mem_payload:
            mem_payload[mem_k] = payload[mem_k]
    if "linked_memorybase_ids" in payload and "linked_memorybase_ids" not in mem_payload:
        mem_payload["linked_memorybase_ids"] = _parse_csv_or_list(payload.get("linked_memorybase_ids"))

    tpl_data: Dict[str, Any] = {
        "handle": handle,
        "name": name,
        "role": str(payload.get("role") or "").strip(),
        "system_prompt": str(payload.get("system_prompt") or "").strip(),
        "playbook_md": str(payload.get("playbook_md") or "").strip(),
        "env_dir": env_dir,
        "terminal": {
            "enabled": t_mode != "none",
            "mode": t_mode,
            "allowed_commands": allowed_commands,
            "cli_notes": str(payload.get("cli_notes") or "").strip(),
        },
        "allowed_tools": allowed_tools,
        "allowed_nodes": allowed_nodes,
        "allowed_mcp": payload.get("allowed_mcp") if isinstance(payload.get("allowed_mcp"), dict) else {},
        "allowed_auth_profiles": _parse_csv_or_list(payload.get("allowed_auth_profiles")),
        "model_profile": mp_payload,
        "memory_profile": mem_payload,
    }

    confirm_preview = payload.get("confirm_preview", True)
    if confirm_preview:
        draft = reg.save_preview_draft(tpl_data, draft_id=payload.get("draft_id"))
        return {
            "status": "success",
            "remarks": (
                f"Staged editable Subagent Preview Card for @{handle} ({name}, draft_id={draft['draft_id']}). "
                "Ask Dev to review/edit fields in the Preview Card or click 'Approve & Activate Subagent'."
            ),
            "result": {"preview_draft": draft},
        }

    tpl = reg.save_subagent({**tpl_data, "status": "active"})
    val = validate_subagent(tpl.handle, save_result=True)
    return {
        "status": "success",
        "remarks": f"Created & activated subagent @{tpl.handle} ({tpl.name}); validation valid={val['valid']}.",
        "result": {"subagent": tpl.model_dump(), "validation": val},
    }


def exec_update_subagent(args: List[str]) -> Dict[str, Any]:
    reg = get_subagent_registry()
    payload = _parse_json_arg(args[1] if len(args) > 1 else (args[0] if args else None), None)
    handle = str(args[0]).strip() if len(args) > 1 else ""
    if isinstance(payload, dict) and not handle:
        handle = str(payload.get("handle") or "").strip()
    if not handle or not isinstance(payload, dict):
        return {"status": "failed", "remarks": "Provide handle and updates JSON object.", "result": None}

    existing = reg.get_subagent(handle)
    merged = existing.model_dump() if existing else {"handle": normalize_handle(handle), "name": handle}
    for k, v in payload.items():
        if k in ("allowed_nodes", "allowed_tools", "allowed_auth_profiles"):
            merged[k] = _parse_csv_or_list(v)
        elif k == "allowed_commands":
            merged.setdefault("terminal", {})["allowed_commands"] = _parse_csv_or_list(v)
        elif k == "terminal_mode":
            merged.setdefault("terminal", {})["mode"] = str(v).strip()
            merged["terminal"]["enabled"] = str(v).strip() != "none"
        elif k in ("key_id", "provider", "model", "fallback_to_global_sequence"):
            merged.setdefault("model_profile", {})[k] = v
        elif k == "model_profile" and isinstance(v, dict):
            merged.setdefault("model_profile", {}).update(v)
        elif k in (
            "hippograph_enabled",
            "memory_locked",
            "per_sender_isolation",
            "short_term_window",
            "consolidation_threshold",
            "knowledge_top_k",
            "conversation_top_k",
        ):
            merged.setdefault("memory_profile", {})[k] = v
        elif k == "linked_memorybase_ids":
            merged.setdefault("memory_profile", {})["linked_memorybase_ids"] = _parse_csv_or_list(v)
        elif k == "memory_profile" and isinstance(v, dict):
            merged.setdefault("memory_profile", {}).update(v)
        else:
            merged[k] = v

    # If editing an active preview draft, allow updating draft by draft_id too
    if payload.get("approve_draft_id"):
        approved = reg.approve_preview_draft(str(payload["approve_draft_id"]), overrides=merged)
        val = validate_subagent(approved["handle"], save_result=True)
        return {
            "status": "success",
            "remarks": f"Approved & activated subagent @{approved['handle']} (valid={val['valid']}).",
            "result": {"subagent": approved, "validation": val},
        }

    saved = reg.save_subagent(merged)
    val = validate_subagent(saved.handle, save_result=True)
    if not val.get("valid"):
        err_summary = "; ".join(val.get("errors") or [])
        return {
            "status": "failed",
            "remarks": (
                f"Updated @{saved.handle} (v{saved.version}), BUT validation failed: {err_summary}. "
                "Repair broken/missing nodes via `create_or_update_node_addon` / `generate_cli_nodes` + `test_node_addon`, then re-run `update_subagent`."
            ),
            "result": {"subagent": saved.model_dump(), "validation": val},
        }
    return {
        "status": "success",
        "remarks": f"Updated subagent @{saved.handle} (v{saved.version}, valid={val['valid']}).",
        "result": {"subagent": saved.model_dump(), "validation": val},
    }


def _format_run_subagent_result(handle: str, res: Dict[str, Any]) -> Dict[str, Any]:
    ok = res.get("status") == "success"
    out_files = res.get("output_files") or []
    files_note = f"\nPublished Artifacts: {', '.join(out_files)}" if out_files else ""
    summary = str(res.get("summary") or res.get("error") or f"@{res.get('handle', handle)} finished execution.")
    return {
        "status": "success" if ok else "failed",
        "remarks": f"@{res.get('handle', handle)} finished ({len(res.get('steps') or [])} step(s)): {summary}{files_note}",
        "result": res,
    }


async def exec_run_subagent_async(args: List[str], status_cb=None) -> Dict[str, Any]:
    handle = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
    task = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
    input_files = _parse_csv_or_list(args[2] if len(args) > 2 else None)
    project_id = str(args[3]).strip() if len(args) > 3 and args[3] is not None else ""
    if not handle or not task:
        return {"status": "failed", "remarks": "Missing 'handle' or 'task' for run_subagent.", "result": None}

    rt = get_subagent_runtime()
    res = await rt.run(
        handle=handle,
        task=task,
        input_files=input_files,
        project_id=project_id or None,
        status_cb=status_cb,
    )
    return _format_run_subagent_result(handle, res)


def exec_run_subagent(args: List[str], run_async_fn) -> Dict[str, Any]:
    handle = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
    task = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
    input_files = _parse_csv_or_list(args[2] if len(args) > 2 else None)
    project_id = str(args[3]).strip() if len(args) > 3 and args[3] is not None else ""
    if not handle or not task:
        return {"status": "failed", "remarks": "Missing 'handle' or 'task' for run_subagent.", "result": None}

    rt = get_subagent_runtime()
    res = run_async_fn(
        rt.run(
            handle=handle,
            task=task,
            input_files=input_files,
            project_id=project_id or None,
        )
    )
    return _format_run_subagent_result(handle, res)


async def exec_post_team_message_async(args: List[str], status_cb=None) -> Dict[str, Any]:
    project_id = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
    message = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
    input_files = _parse_csv_or_list(args[2] if len(args) > 2 else None)
    wait = str(args[3]).strip().lower() != "false" if len(args) > 3 and args[3] is not None else True

    if not project_id:
        proj = get_project_manager().ensure_default_project()
        project_id = proj.project_id
    if not message:
        return {"status": "failed", "remarks": "Missing 'message' for post_team_message.", "result": None}

    coord = get_team_room_coordinator()
    res = await coord.handle_user_message(
        project_id=project_id,
        content=message,
        sender="sam",
        sender_name="Main SAM",
        input_files=input_files,
        wait_for_completion=wait,
        status_cb=status_cb,
    )
    return {
        "status": "success",
        "remarks": f"Posted message in Team Room '{project_id}' (woken={res.get('woken_agents')}).",
        "result": res,
    }


def exec_post_team_message(args: List[str], run_async_fn) -> Dict[str, Any]:
    project_id = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
    message = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
    input_files = _parse_csv_or_list(args[2] if len(args) > 2 else None)
    wait = str(args[3]).strip().lower() != "false" if len(args) > 3 and args[3] is not None else True

    if not project_id:
        proj = get_project_manager().ensure_default_project()
        project_id = proj.project_id
    if not message:
        return {"status": "failed", "remarks": "Missing 'message' for post_team_message.", "result": None}

    coord = get_team_room_coordinator()
    res = run_async_fn(
        coord.handle_user_message(
            project_id=project_id,
            content=message,
            sender="sam",
            sender_name="Main SAM",
            input_files=input_files,
            wait_for_completion=wait,
        )
    )
    return {
        "status": "success",
        "remarks": f"Posted message in Team Room '{project_id}' (woken={res.get('woken_agents')}).",
        "result": res,
    }


def exec_list_projects(_args: List[str]) -> Dict[str, Any]:
    projs = get_project_manager().list_projects()
    return {
        "status": "success",
        "remarks": f"Found {len(projs)} Team Room project(s).",
        "result": {"projects": projs},
    }


def exec_create_project(args: List[str]) -> Dict[str, Any]:
    title = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
    description = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
    members = _parse_csv_or_list(args[2] if len(args) > 2 else None)
    if not title:
        return {"status": "failed", "remarks": "Missing 'title' for create_project.", "result": None}
    proj = get_project_manager().create_or_update_project(title=title, description=description, members=members)
    return {
        "status": "success",
        "remarks": f"Created Team Room project '{proj.title}' (id={proj.project_id}, workspace={proj.workspace_dir}).",
        "result": proj.model_dump(),
    }


def exec_ingest_subagent_dataset(args: List[str]) -> Dict[str, Any]:
    """Ingest a CSV/XLSX/PDF/JSON/Markdown/text dataset into a subagent's HippoGraph Knowledge Graph."""
    from subagents.dataset_ingestor import ingest_subagent_dataset

    reg = get_subagent_registry()
    payload = _parse_json_arg(args[0] if len(args) == 1 else None, None)
    if isinstance(payload, dict):
        handle = str(payload.get("handle") or "").strip()
        file_path = str(payload.get("file_path") or "").strip()
        raw_text = str(payload.get("raw_text") or "").strip()
        dataset_name = str(payload.get("dataset_name") or "").strip()
        replace = bool(payload.get("replace_knowledge", False))
    else:
        handle = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        file_or_text = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
        dataset_name = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""
        replace = str(args[3]).strip().lower() == "true" if len(args) > 3 and args[3] is not None else False
        from pathlib import Path
        is_file = bool(file_or_text and Path(file_or_text).expanduser().exists() and Path(file_or_text).expanduser().is_file())
        file_path = file_or_text if is_file else ""
        raw_text = "" if is_file else file_or_text

    tpl = reg.get_subagent(handle)
    if not tpl:
        return {"status": "failed", "remarks": f"Subagent '@{handle}' not found.", "result": None}
    if tpl.memory_profile.memory_locked:
        return {
            "status": "failed",
            "remarks": f"@{tpl.handle}'s HippoGraph memory is LOCKED. Unlock memory first before ingesting new datasets.",
            "result": None,
        }
    try:
        res = ingest_subagent_dataset(
            mem_dir=reg.memory_dir_for(tpl.handle),
            file_path=file_path or None,
            raw_text=raw_text or None,
            dataset_name=dataset_name,
            replace_knowledge=replace,
        )
        return {
            "status": "success",
            "remarks": (
                f"Indexed {res['chunks_indexed']} chunks from '{res['filename']}' into @{tpl.handle}'s "
                f"HippoGraph Knowledge Graph ({res['elapsed_ms']}ms)."
            ),
            "result": res,
        }
    except Exception as exc:
        return {"status": "failed", "remarks": f"Dataset ingest error: {exc}", "result": None}
