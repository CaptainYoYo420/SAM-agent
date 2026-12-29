from __future__ import annotations

import csv
import io
import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


def sheet_file_to_csv_text(sheet_path: str) -> str:
    """Convert a .csv, .xlsx, or .xlsm file into UTF-8 CSV text for Auto-samscript runs."""
    p = Path(str(sheet_path or "").strip()).expanduser()
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"Sheet file not found: {p}")

    ext = p.suffix.lower()
    if ext in (".csv", ".txt"):
        return p.read_text(encoding="utf-8-sig", errors="replace")

    if ext in (".xlsx", ".xlsm", ".xltx"):
        import openpyxl

        wb = openpyxl.load_workbook(str(p), data_only=True, read_only=True)
        ws = wb.active
        buf = io.StringIO()
        writer = csv.writer(buf)
        for row in ws.iter_rows(values_only=True):
            if row is None:
                continue
            vals = ["" if v is None else str(v) for v in row]
            if any(v != "" for v in vals):
                writer.writerow(vals)
        wb.close()
        return buf.getvalue()

    raise ValueError(f"Unsupported sheet extension '{ext}'. Provide a .csv or .xlsx file.")


def _parse_json_arg(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


def exec_search_automations(args: List[str]) -> Dict[str, Any]:
    from automations.automation_index import search_automations

    query = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
    kind = str(args[1]).strip() if len(args) > 1 and args[1] is not None else "all"
    group = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""
    top_k = int(args[3]) if len(args) > 3 and str(args[3]).strip().isdigit() else 8

    res = search_automations(query=query, kind=kind, group=group, top_k=top_k)
    items = res.get("results") or []
    summary_lines = [
        f"- [{it['item_type']}] id={it['id']} | group={it['group']} | title={it['title']} | inputs=({it['inputs']}) | {it['description'][:120]}"
        for it in items
    ]
    return {
        "status": "success",
        "remarks": f"Found {len(items)} automation item(s) (mode={res.get('match_mode')}).\n" + "\n".join(summary_lines),
        "result": res,
    }


def exec_run_node_tool(args: List[str], run_async_fn) -> Dict[str, Any]:
    from automations.executor import test_live_node_addon

    kind = str(args[0]).strip() if len(args) > 0 else ""
    if not kind:
        return {"status": "failed", "remarks": "Missing node 'kind'.", "result": None}
    config = _parse_json_arg(args[1] if len(args) > 1 else None, {})
    variables = _parse_json_arg(args[2] if len(args) > 2 else None, {})
    if not isinstance(config, dict):
        config = {}
    if not isinstance(variables, dict):
        variables = {}

    res = run_async_fn(
        test_live_node_addon(kind=kind, config=config, variables=variables)
    )
    ok = res.get("status") == "success"
    try:
        from subagents.runtime import format_node_tool_detail
        detail_txt = format_node_tool_detail(res, kind=kind, limit=6000)
    except Exception:
        detail_txt = res.get("remarks") or res.get("error") or f"Node {kind} finished."
    return {
        "status": "success" if ok else "failed",
        "remarks": detail_txt,
        "result": res,
    }


def exec_run_samscript_tool(args: List[str], run_async_fn) -> Dict[str, Any]:
    from automations.executor import run_manual_workflow, stream_auto_workflow_csv
    from automations.store import get_workflow, list_workflows

    script_ref = str(args[0]).strip() if len(args) > 0 else ""
    if not script_ref:
        return {"status": "failed", "remarks": "Missing script_id or name.", "result": None}

    wf = get_workflow(script_ref)
    if not wf:
        # Match by clean name/slug too
        ref_l = script_ref.lstrip("/").lower().strip()
        ref_slug = re.sub(r"[^a-z0-9]+", "_", ref_l).strip("_")
        for item in list_workflows():
            nm = str(item.get("name") or "").lower().strip()
            space_slug = re.sub(r"\s+", "_", nm)
            norm_slug = re.sub(r"[^a-z0-9]+", "_", nm).strip("_")
            if (
                item.get("id", "").lower() == ref_l
                or nm == ref_l
                or space_slug == ref_l
                or (ref_slug and norm_slug == ref_slug)
            ):
                wf = get_workflow(item["id"])
                break
    if not wf:
        return {"status": "failed", "remarks": f"Samscript '{script_ref}' not found.", "result": None}

    variables = _parse_json_arg(args[1] if len(args) > 1 else None, {})
    if not isinstance(variables, dict):
        variables = {}
    sheet_path = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""

    if wf.type == "auto" or sheet_path:
        if not sheet_path:
            return {
                "status": "failed",
                "remarks": f"Auto-samscript '{wf.name}' requires an Excel (.xlsx) or CSV (.csv) sheet_path.",
                "result": None,
            }
        csv_text = sheet_file_to_csv_text(sheet_path)
        run_id = f"chat_auto_{uuid.uuid4().hex[:8]}"

        async def _collect_auto():
            summary: Dict[str, Any] = {}
            async for ev in stream_auto_workflow_csv(wf, csv_text=csv_text, run_id=run_id):
                if ev.get("type") == "run_completed":
                    summary = ev
            return summary

        summary = run_async_fn(_collect_auto())
        return {
            "status": "success",
            "remarks": (
                f"Auto-samscript '{wf.name}' completed {summary.get('total_rows', 0)} row(s): "
                f"{summary.get('succeeded_rows', 0)} succeeded, {summary.get('failed_rows', 0)} failed. "
                f"Output CSV: {summary.get('output_csv_path', '')}"
            ),
            "result": summary,
        }

    str_vars = {str(k): str("" if v is None else v) for k, v in variables.items()}
    res = run_async_fn(run_manual_workflow(wf, input_values=str_vars))
    ok = res.get("status") == "success"
    return {
        "status": "success" if ok else "failed",
        "remarks": res.get("remark") or res.get("error") or f"M-samscript '{wf.name}' finished.",
        "result": res,
    }


def exec_list_samscripts(_args: List[str]) -> Dict[str, Any]:
    from automations.store import list_workflows

    wfs = list_workflows()
    compact = [
        {
            "id": w.get("id"),
            "name": w.get("name"),
            "type": w.get("type"),
            "description": w.get("description", ""),
            "variables": [v.get("name") for v in (w.get("variables") or []) if isinstance(v, dict)],
        }
        for w in wfs
    ]
    return {
        "status": "success",
        "remarks": f"Found {len(compact)} saved samscript(s).",
        "result": {"workflows": compact},
    }


def exec_get_samscript(args: List[str]) -> Dict[str, Any]:
    from automations.store import get_workflow

    sid = str(args[0]).strip() if args else ""
    wf = get_workflow(sid)
    if not wf:
        return {"status": "failed", "remarks": f"Samscript '{sid}' not found.", "result": None}
    return {
        "status": "success",
        "remarks": f"Loaded samscript '{wf.name}' ({len(wf.nodes)} nodes, {len(wf.edges)} edges).",
        "result": wf.model_dump(),
    }


def exec_save_samscript(args: List[str]) -> Dict[str, Any]:
    from automations.automation_index import rebuild_automation_index
    from automations.store import save_workflow

    payload = _parse_json_arg(args[0] if args else None, None)
    if not isinstance(payload, dict):
        return {"status": "failed", "remarks": "workflow_json must be a valid JSON object.", "result": None}
    if not payload.get("id"):
        payload["id"] = f"wf_{uuid.uuid4().hex[:10]}"
    wf = save_workflow(payload)
    rebuild_automation_index()
    return {
        "status": "success",
        "remarks": f"Saved samscript '{wf.name}' (id={wf.id}, {len(wf.nodes)} nodes).",
        "result": wf.model_dump(),
    }


def exec_list_node_addons(args: List[str]) -> Dict[str, Any]:
    from automations.addon_registry import get_addon_registry

    group_filter = str(args[0]).strip().lower() if args and args[0] else ""
    reg = get_addon_registry()
    nodes = [n["manifest"] for n in reg.list_nodes()]
    if group_filter:
        nodes = [n for n in nodes if group_filter in str(n.get("group") or n.get("category") or "").lower()]
    return {
        "status": "success",
        "remarks": f"Listed {len(nodes)} node addon(s).",
        "result": {"nodes": nodes},
    }


def _scaffold_node_python(
    kind: str,
    group: str = "Custom",
    title: str = "",
    description: str = "",
    fields: Optional[List[Dict[str, Any]]] = None,
    execute_body: str = "",
    imports: str = "",
) -> str:
    """Build complete NODE_MANIFEST + async def execute(ctx) Python source from structured scaffold args."""
    import pprint

    clean_kind = "".join(c for c in str(kind).strip().lower() if c.isalnum() or c == "_").strip("_") or "custom_node"
    clean_group = str(group or "Custom").strip() or "Custom"
    manifest = {
        "kind": clean_kind,
        "title": str(title or clean_kind.replace("_", " ").title()).strip(),
        "category": clean_group,
        "group": clean_group,
        "color": "#14b8a6",
        "icon": "Sparkles",
        "description": str(description or f"Grouped automation node for {clean_group}.").strip(),
        "script_types": ["manual", "auto"],
        "order": 80,
        "ports": {
            "inputs": [{"id": "in", "label": "In"}],
            "outputs": [{"id": "out", "label": "Next"}],
        },
        "fields": list(fields or []),
    }
    imp_block = f"{imports.strip()}\n\n" if imports and imports.strip() else ""
    body_lines = [ln for ln in (execute_body or "").splitlines()]
    if not body_lines:
        body_lines = ['return {"status": "success", "next_handle": "out", "remarks": "Completed."}']
    indented = "\n".join(f"    {ln}" if ln.strip() else "" for ln in body_lines)
    return (
        "from __future__ import annotations\n\n"
        "import json\n"
        f"{imp_block}"
        f"NODE_MANIFEST = {pprint.pformat(manifest, indent=4, width=100)}\n\n"
        f"async def execute(ctx):\n{indented}\n"
    )


def exec_create_or_update_node_addon(args: List[str]) -> Dict[str, Any]:
    from automations.addon_registry import get_addon_registry
    from automations.automation_index import rebuild_automation_index

    kind = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
    code = str(args[1]) if len(args) > 1 and args[1] is not None else ""
    group = str(args[2]).strip() if len(args) > 2 and args[2] is not None else "Custom"
    title = str(args[3]).strip() if len(args) > 3 and args[3] is not None else ""
    description = str(args[4]).strip() if len(args) > 4 and args[4] is not None else ""
    fields_raw = args[5] if len(args) > 5 else None
    execute_body = str(args[6]) if len(args) > 6 and args[6] is not None else ""
    imports_str = str(args[7]) if len(args) > 7 and args[7] is not None else ""

    if not code and execute_body and kind:
        fields = _parse_json_arg(fields_raw, [])
        if not isinstance(fields, list):
            fields = []
        code = _scaffold_node_python(
            kind=kind,
            group=group,
            title=title,
            description=description,
            fields=fields,
            execute_body=execute_body,
            imports=imports_str,
        )

    if not kind or not code:
        return {
            "status": "failed",
            "remarks": "Provide 'kind' and either complete Python 'code' OR scaffolded 'execute_body' + 'fields_json'.",
            "result": None,
        }
    try:
        reg = get_addon_registry()
        res = reg.save_node_source(kind, code)
        rebuild_automation_index()
        saved_item = reg.get_node(res.get("manifest", {}).get("kind", kind)) or {}
        file_path = str(saved_item.get("file_path") or "")
        return {
            "status": "success",
            "remarks": (
                f"Saved & hot-reloaded node addon '{kind}' at {file_path}."
                if file_path
                else f"Saved & hot-reloaded node addon '{kind}'."
            ),
            "result": {**res, "file_path": file_path},
        }
    except Exception as exc:
        return {
            "status": "failed",
            "remarks": (
                f"Failed saving node addon '{kind}': {exc}. "
                f"CONTRACT CHECK: Ensure valid Python syntax, NODE_MANIFEST['kind'] == '{kind}', "
                f"`async def execute(ctx):` using `ctx.get('field')` (NEVER bare `config.get`), and `ctx.workspace_dir`. "
                f"Run `test_node_addon` after saving."
            ),
            "result": None,
        }


def exec_install_node_dependency(args: List[str]) -> Dict[str, Any]:
    from automations.cli_provisioner import install_node_dependency

    payload = _parse_json_arg(args[0] if args else None, None) if len(args) == 1 else None
    if isinstance(payload, dict):
        pkg = str(payload.get("package_or_binary") or payload.get("package") or "").strip()
        kind = str(payload.get("kind") or "python").strip()
        group = str(payload.get("group") or "custom").strip()
        timeout_sec = int(payload.get("timeout_sec") or 240)
        install_cmd = str(payload.get("install_cmd") or "").strip()
    else:
        pkg = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        kind = str(args[1]).strip() if len(args) > 1 and args[1] is not None else "python"
        group = str(args[2]).strip() if len(args) > 2 and args[2] is not None else "custom"
        timeout_sec = int(args[3]) if len(args) > 3 and str(args[3]).strip().isdigit() else 240
        install_cmd = str(args[4]).strip() if len(args) > 4 and args[4] is not None else ""

    if not pkg:
        return {"status": "failed", "remarks": "Missing 'package_or_binary'.", "result": None}
    try:
        res = install_node_dependency(
            package_or_binary=pkg,
            kind=kind,
            group=group,
            timeout_sec=timeout_sec,
            install_cmd=install_cmd,
        )
        return {
            "status": "success" if res.get("status") in ("success", "missing") else "failed",
            "remarks": res.get("remarks") or "Dependency operation finished.",
            "result": res,
        }
    except Exception as exc:
        return {"status": "failed", "remarks": f"install_node_dependency failed: {exc}", "result": None}


def exec_generate_cli_nodes(args: List[str]) -> Dict[str, Any]:
    from automations.cli_node_gen import generate_cli_nodes_from_spec

    payload = _parse_json_arg(args[0] if args else None, None) if len(args) == 1 else None
    if not isinstance(payload, dict):
        group = str(args[0]).strip() if len(args) > 0 and args[0] is not None else "cli_tools"
        binary = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
        commands = _parse_json_arg(args[2] if len(args) > 2 else None, [])
        env_dir = str(args[3]).strip() if len(args) > 3 and args[3] is not None else ""
        timeout_sec = int(args[4]) if len(args) > 4 and str(args[4]).strip().isdigit() else 180
    else:
        group = str(payload.get("group") or "cli_tools").strip()
        binary = str(payload.get("binary") or "").strip()
        commands = payload.get("commands") or []
        env_dir = str(payload.get("env_dir") or "").strip()
        timeout_sec = int(payload.get("timeout_sec") or 180)

    if not binary or not isinstance(commands, list) or not commands:
        return {
            "status": "failed",
            "remarks": "Provide group, binary executable, and a non-empty commands list.",
            "result": None,
        }
    try:
        res = generate_cli_nodes_from_spec(
            group=group,
            binary=binary,
            commands=commands,
            env_dir=env_dir,
            timeout_sec=timeout_sec,
        )
        kinds = [n["kind"] for n in (res.get("nodes") or [])]
        return {
            "status": "success",
            "remarks": (
                f"Generated {res['created_count']} grouped CLI node(s) in '{res['group']}': {', '.join(kinds)}."
                + ("" if res.get("binary_found") else f" Note: '{binary}' not currently found in isolated PATH.")
            ),
            "result": res,
        }
    except Exception as exc:
        return {"status": "failed", "remarks": f"generate_cli_nodes failed: {exc}", "result": None}


def exec_validate_samscript(args: List[str]) -> Dict[str, Any]:
    """Validate workflow node existence, ports/edges wiring, and variable placeholder bindings."""
    import re as _re
    from automations.addon_registry import get_addon_registry
    from automations.models import SamscriptWorkflow, normalize_var_name
    from automations.store import get_workflow

    raw_arg = args[0] if args else ""
    parsed = _parse_json_arg(raw_arg, None)
    wf: Optional[SamscriptWorkflow] = None
    if isinstance(parsed, dict) and parsed.get("nodes") is not None:
        wf = SamscriptWorkflow.model_validate(parsed)
    else:
        wf = get_workflow(str(raw_arg or "").strip())

    if not wf:
        return {"status": "failed", "remarks": f"Samscript or workflow JSON '{raw_arg}' not found.", "result": None}

    reg = get_addon_registry()
    errors: List[str] = []
    warnings: List[str] = []

    node_map = {n.id: n for n in wf.nodes}
    declared_vars = {normalize_var_name(v.name) for v in wf.variables if normalize_var_name(v.name)}
    output_vars: set[str] = set()

    for n in wf.nodes:
        addon = reg.get_node(n.kind)
        if not addon:
            errors.append(f"Node '{n.id}' uses unknown kind '{n.kind}'.")
            continue
        manifest = addon.get("manifest") or {}
        out_val = str((n.config or {}).get("output_var") or "").strip()
        if out_val:
            output_vars.add(normalize_var_name(out_val))
        # Check required fields
        for f in manifest.get("fields") or []:
            k = str(f.get("key") or "")
            if f.get("required") and not str((n.config or {}).get(k) or "").strip():
                warnings.append(f"Node '{n.id}' ({n.kind}) leaves required field '{k}' empty.")

    known_vars = declared_vars | output_vars
    for n in wf.nodes:
        for k, v in (n.config or {}).items():
            if k == "output_var" or not isinstance(v, str):
                continue
            for m in _re.findall(r"\[([a-zA-Z0-9_]+)\]", v):
                nm = normalize_var_name(m)
                if nm and nm not in known_vars and n.inputModes.get(k, "dynamic") != "static":
                    warnings.append(f"Node '{n.id}' field '{k}' references '[{nm}]' which is not in declared variables or node output_vars.")

    for e in wf.edges:
        if e.source not in node_map:
            errors.append(f"Edge '{e.id}' references missing source node '{e.source}'.")
        if e.target not in node_map:
            errors.append(f"Edge '{e.id}' references missing target node '{e.target}'.")

    if wf.type == "manual" and not any(n.kind == "start" for n in wf.nodes):
        errors.append("M-samscript requires a 'start' entry node.")

    ok = len(errors) == 0
    return {
        "status": "success" if ok else "failed",
        "remarks": (
            f"Validated Samscript '{wf.name}' ({len(wf.nodes)} nodes, {len(wf.edges)} edges): "
            + ("VALID" if ok else f"{len(errors)} error(s)")
            + (f", {len(warnings)} warning(s)." if warnings else ".")
        ),
        "result": {
            "valid": ok,
            "errors": errors,
            "warnings": warnings,
            "known_variables": sorted(known_vars),
        },
    }


def exec_save_auth_profile(args: List[str]) -> Dict[str, Any]:
    from automations.auth_vault import save_auth_profile

    payload: Dict[str, Any] = {}
    if len(args) == 1:
        parsed_single = _parse_json_arg(args[0], None)
        if isinstance(parsed_single, dict):
            payload = parsed_single

    if not payload:
        # Structured arg_order: [id, label, login_url, auth_type, token, header_name, profile_json]
        raw_json = _parse_json_arg(args[6] if len(args) > 6 else None, None)
        if isinstance(raw_json, dict):
            payload.update(raw_json)
        keys = ("id", "label", "login_url", "auth_type", "token", "header_name")
        for idx, k in enumerate(keys):
            if idx < len(args) and str(args[idx] or "").strip():
                payload[k] = str(args[idx]).strip()

    if not payload or not (payload.get("id") or payload.get("login_url") or payload.get("token")):
        return {
            "status": "failed",
            "remarks": "auth_profile fields (id, login_url, auth_type, token) or profile_json object required.",
            "result": None,
        }
    prof = save_auth_profile(payload)
    return {
        "status": "success",
        "remarks": f"Saved Auth Profile '{prof['id']}' (login_url={prof.get('login_url', '')}).",
        "result": prof,
    }


def exec_list_auth_profiles(_args: List[str]) -> Dict[str, Any]:
    from automations.auth_vault import list_auth_profiles

    profs = list_auth_profiles(mask_secrets=True)
    return {
        "status": "success",
        "remarks": f"Found {len(profs)} Auth Profile(s) in Auth Vault.",
        "result": {"profiles": profs},
    }


def exec_capture_auth_profile(args: List[str]) -> Dict[str, Any]:
    from automations.auth_vault import capture_auth_now, get_auth_profile, save_auth_profile

    # arg_order: [profile_id, login_url, tab_id, label, auth_type]
    profile_id = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
    login_url = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
    tab_id = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""
    label = str(args[3]).strip() if len(args) > 3 and args[3] is not None else ""
    auth_type = str(args[4]).strip() if len(args) > 4 and args[4] is not None else ""

    if not profile_id and not login_url:
        return {
            "status": "failed",
            "remarks": "Provide at least 'profile_id' or 'login_url' to capture auth from an open Chrome tab.",
            "result": None,
        }

    if not profile_id or not get_auth_profile(profile_id):
        saved = save_auth_profile({
            "id": profile_id or None,
            "label": label or profile_id or login_url,
            "login_url": login_url,
            "auth_type": auth_type or "jwt_bearer",
        })
        profile_id = saved["id"]
    elif login_url or label or auth_type:
        patch: Dict[str, Any] = {"id": profile_id}
        if login_url:
            patch["login_url"] = login_url
        if label:
            patch["label"] = label
        if auth_type:
            patch["auth_type"] = auth_type
        save_auth_profile(patch)

    cap = capture_auth_now(profile_id, tab_id=tab_id or None)
    if cap.get("captured"):
        prof = cap.get("profile") or {}
        bits = []
        if prof.get("has_token"):
            bits.append(f"token={prof.get('token_preview')}")
        if prof.get("has_cookies"):
            bits.append(f"cookies={prof.get('cookie_count', 0)}")
        if prof.get("header_keys"):
            bits.append(f"headers={','.join(prof['header_keys'])}")
        return {
            "status": "success",
            "remarks": (
                f"Captured & saved Auth Vault profile '{profile_id}' ({prof.get('auth_type')}) "
                f"from open Chrome tab ({'; '.join(bits) or 'session saved'})."
            ),
            "result": cap,
        }
    return {
        "status": "failed",
        "remarks": cap.get("error") or f"Could not capture credentials for '{profile_id}'.",
        "result": cap,
    }


def exec_register_mcp_server_nodes(args: List[str], run_async_fn) -> Dict[str, Any]:
    from automations.mcp_bridge import sync_mcp_server_to_nodes

    cfg = _parse_json_arg(args[0] if args else None, None)
    if not isinstance(cfg, dict):
        return {"status": "failed", "remarks": "server_config JSON object required.", "result": None}
    group_name = str(args[1]).strip() if len(args) > 1 and args[1] else None
    res = run_async_fn(sync_mcp_server_to_nodes(cfg, group_name=group_name))
    return {
        "status": "success",
        "remarks": f"Registered MCP server '{res['server']['id']}' (group={res['group']}) and created {res['created_count']} node(s).",
        "result": res,
    }


def exec_generate_api_nodes(args: List[str]) -> Dict[str, Any]:
    from automations.api_node_gen import generate_api_nodes_from_spec

    payload: Dict[str, Any] = {}
    if len(args) == 1:
        parsed_single = _parse_json_arg(args[0], None)
        if isinstance(parsed_single, dict):
            payload = parsed_single

    if not payload:
        # Structured arg_order:
        # [group, base_url, endpoints, auth_profile_id, login_url, auth_type, api_key_or_token, spec_text, api_spec_json]
        raw_spec = _parse_json_arg(args[8] if len(args) > 8 else None, None)
        if isinstance(raw_spec, dict):
            payload.update(raw_spec)
        str_slots = (
            (0, "group"),
            (1, "base_url"),
            (3, "auth_profile_id"),
            (4, "login_url"),
            (5, "auth_type"),
            (6, "api_key_or_token"),
            (7, "spec_text"),
        )
        for idx, key in str_slots:
            if idx < len(args) and str(args[idx] or "").strip():
                payload[key] = str(args[idx]).strip()
        if len(args) > 2 and str(args[2] or "").strip():
            ep_parsed = _parse_json_arg(args[2], None)
            if isinstance(ep_parsed, list):
                payload["endpoints"] = ep_parsed

    if not isinstance(payload, dict) or not payload:
        return {
            "status": "failed",
            "remarks": "Provide group, base_url, and endpoints (or spec_text / api_spec_json).",
            "result": None,
        }

    allowed_keys = {
        "group", "endpoints", "spec_text", "base_url",
        "auth_profile_id", "login_url", "auth_type", "api_key_or_token",
    }
    call_kwargs = {k: v for k, v in payload.items() if k in allowed_keys}
    if not call_kwargs.get("group"):
        return {"status": "failed", "remarks": "Missing required 'group' for generate_api_nodes.", "result": None}
    if not call_kwargs.get("endpoints") and not call_kwargs.get("spec_text"):
        return {
            "status": "failed",
            "remarks": "Provide at least one endpoint in 'endpoints' or OpenAPI text in 'spec_text'.",
            "result": None,
        }

    try:
        res = generate_api_nodes_from_spec(**call_kwargs)
        raw_nodes = res.get("nodes") or res.get("created_nodes") or []
        created_kinds = [
            (n.get("kind", "") if isinstance(n, dict) else str(n))
            for n in raw_nodes
            if (n.get("kind") if isinstance(n, dict) else n)
        ]
        if res.get("created_count", 0) == 0:
            return {
                "status": "failed",
                "remarks": f"No API nodes were created for group '{res.get('group', call_kwargs['group'])}' — check endpoints/spec_text format.",
                "result": res,
            }
        cap_note = ", live Chrome auth captured!" if res.get("captured_from_chrome") else ""
        return {
            "status": "success",
            "remarks": (
                f"Generated {res['created_count']} API node(s) in group '{res['group']}': "
                f"{', '.join(created_kinds)} (auth_profile={res['auth_profile_id']}{cap_note})."
            ),
            "result": res,
        }
    except Exception as exc:
        return {"status": "failed", "remarks": f"generate_api_nodes failed: {exc}", "result": None}


def exec_export_automation_app(args: List[str]) -> Dict[str, Any]:
    from automations.app_exporter import export_standalone_app
    from automations.store import get_workflow, list_workflows

    script_ref = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
    target_format = str(args[1]).strip() if len(args) > 1 and args[1] else "deb"
    app_name = str(args[2]).strip() if len(args) > 2 and args[2] else ""
    app_description = str(args[3]).strip() if len(args) > 3 and args[3] else ""

    if not script_ref:
        return {"status": "failed", "remarks": "Missing workflow_id or script name.", "result": None}

    wf = get_workflow(script_ref)
    if not wf:
        ref_l = script_ref.lstrip("/").lower()
        for item in list_workflows():
            nm = str(item.get("name") or "").lower()
            if item.get("id", "").lower() == ref_l or nm == ref_l or nm.replace(" ", "_") == ref_l:
                wf = get_workflow(item["id"])
                break
    if not wf:
        return {"status": "failed", "remarks": f"Workflow '{script_ref}' not found.", "result": None}

    try:
        res = export_standalone_app(
            workflow_id=wf.id,
            target_format=target_format,
            app_name=app_name or wf.name,
            app_description=app_description or wf.description,
        )
        ok = res.get("status") in ("ok", "project_ready")
        remarks = (
            f"Exported standalone app ({res.get('target_format')}) to {res.get('artifact_path')}."
            if res.get("status") == "ok"
            else str(res.get("message") or f"Prepared {res.get('target_format')} project at {res.get('artifact_path')}.")
        )
        return {"status": "success" if ok else "failed", "remarks": remarks, "result": res}
    except Exception as exc:
        return {"status": "failed", "remarks": f"Export failed: {exc}", "result": None}
