from __future__ import annotations

import ast
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from automations.addon_registry import BUILTIN_NODES_SRC_DIR, BUILTIN_TOOLS_SRC_DIR, get_addon_registry
from automations.auth_vault import get_auth_profile, save_auth_profile
from automations.models import SamscriptWorkflow
from automations.store import get_automations_dir, get_workflow, save_workflow

BROWSER_NODE_KINDS = {
    "navigate",
    "read_text",
    "wait_for_text",
    "tab_action",
    "close_tab",
}


def _extract_manifest_dict_from_ast(code: str, target_var: str) -> Dict[str, Any]:
    tree = ast.parse(code)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == target_var:
                    try:
                        val = ast.literal_eval(node.value)
                        if isinstance(val, dict):
                            return val
                    except Exception:
                        pass
    return {}


def export_node_package(kind: str) -> Dict[str, Any]:
    reg = get_addon_registry()
    src = reg.get_node_source(kind)
    if not src:
        raise FileNotFoundError(f"Node addon '{kind}' not found.")
    return {
        "format": "sam-node-addon-v1",
        "exported_at": time.time(),
        "kind": kind,
        "file_name": f"{kind}.py",
        "manifest": src.get("manifest") or {},
        "code": src.get("code") or "",
    }


def import_node_package(payload: Dict[str, Any], overwrite: bool = True) -> Dict[str, Any]:
    reg = get_addon_registry()
    code = str(payload.get("code") or "").strip()
    if not code:
        raise ValueError("Missing Python source code in node import payload.")

    manifest = _extract_manifest_dict_from_ast(code, "NODE_MANIFEST")
    kind = str(
        payload.get("kind")
        or manifest.get("kind")
        or Path(str(payload.get("file_name") or "")).stem
    ).strip()
    safe_kind = "".join(c for c in kind if c.isalnum() or c == "_").strip("_")
    if not safe_kind:
        raise ValueError("Could not determine valid 'kind' for node import.")

    existing = reg.get_node(safe_kind)
    if existing and not overwrite:
        raise ValueError(f"Node addon '{safe_kind}' already exists.")

    res = reg.save_node_source(safe_kind, code)
    try:
        from automations.automation_index import rebuild_automation_index
        rebuild_automation_index()
    except Exception:
        pass
    return {"status": "ok", "kind": safe_kind, "manifest": res.get("manifest")}


def export_tool_package(name: str) -> Dict[str, Any]:
    reg = get_addon_registry()
    src = reg.get_tool_source(name)
    if not src:
        raise FileNotFoundError(f"Tool addon '{name}' not found.")
    return {
        "format": "sam-tool-addon-v1",
        "exported_at": time.time(),
        "name": name,
        "file_name": f"{name}.py",
        "manifest": src.get("manifest") or {},
        "code": src.get("code") or "",
    }


def import_tool_package(payload: Dict[str, Any], overwrite: bool = True) -> Dict[str, Any]:
    reg = get_addon_registry()
    code = str(payload.get("code") or "").strip()
    if not code:
        raise ValueError("Missing Python source code in tool import payload.")

    manifest = _extract_manifest_dict_from_ast(code, "TOOL_MANIFEST")
    name = str(
        payload.get("name")
        or manifest.get("name")
        or Path(str(payload.get("file_name") or "")).stem
    ).strip()
    safe_name = "".join(c for c in name if c.isalnum() or c == "_").strip("_")
    if not safe_name:
        raise ValueError("Could not determine valid 'name' for tool addon import.")

    existing = reg._tools.get(safe_name)
    if existing and not overwrite:
        raise ValueError(f"Tool addon '{safe_name}' already exists.")

    res = reg.save_tool_source(safe_name, code)
    try:
        from automations.automation_index import rebuild_automation_index
        rebuild_automation_index()
    except Exception:
        pass
    return {"status": "ok", "name": safe_name, "manifest": res.get("manifest")}


def _is_customized_or_custom_node(kind: str, code: str) -> bool:
    builtin = BUILTIN_NODES_SRC_DIR / f"{kind}.py"
    if not builtin.exists():
        return True
    try:
        return builtin.read_text(encoding="utf-8") != code
    except Exception:
        return True


def _sanitize_auth_profile(prof: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": prof.get("id", ""),
        "label": prof.get("label", prof.get("id", "")),
        "login_url": prof.get("login_url", ""),
        "domain": prof.get("domain", ""),
        "auth_type": prof.get("auth_type", "jwt_bearer"),
        "header_name": prof.get("header_name", ""),
        "token_prefix": prof.get("token_prefix", ""),
        "notes": prof.get("notes", ""),
    }


def collect_workflow_closure(workflow_id: str) -> Dict[str, Any]:
    """Collect workflow, child subsamscript workflows, used custom nodes/tools, memorybases, and auth schemas."""
    main_wf = get_workflow(workflow_id)
    if not main_wf:
        raise FileNotFoundError(f"Workflow '{workflow_id}' not found.")

    reg = get_addon_registry()
    visited_wfs: Dict[str, SamscriptWorkflow] = {}
    queue: List[str] = [main_wf.id]

    custom_nodes: Dict[str, Dict[str, Any]] = {}
    custom_tools: Dict[str, Dict[str, Any]] = {}
    memorybase_ids: set[str] = set()
    auth_profile_ids: set[str] = set()
    uses_samtools = False

    while queue:
        cur_id = queue.pop(0)
        if cur_id in visited_wfs:
            continue
        wf = main_wf if cur_id == main_wf.id else get_workflow(cur_id)
        if not wf:
            continue
        visited_wfs[wf.id] = wf

        for node in wf.nodes:
            kind = str(node.kind or "").strip()
            cfg = node.config or {}

            if kind in BROWSER_NODE_KINDS:
                uses_samtools = True

            if kind == "subsamscript":
                child_id = str(cfg.get("workflow_id") or cfg.get("script_id") or "").strip()
                if child_id and child_id not in visited_wfs:
                    queue.append(child_id)

            for mb_key in ("memorybase_id", "memorybase"):
                mb_val = str(cfg.get(mb_key) or "").strip()
                if mb_val:
                    memorybase_ids.add(mb_val)

            for auth_key in ("auth_profile_id", "auth_profile"):
                ap_val = str(cfg.get(auth_key) or "").strip()
                if ap_val:
                    auth_profile_ids.add(ap_val)

            if kind and kind not in custom_nodes:
                src = reg.get_node_source(kind)
                if src:
                    code = str(src.get("code") or "")
                    if _is_customized_or_custom_node(kind, code):
                        custom_nodes[kind] = {
                            "kind": kind,
                            "file_name": f"{kind}.py",
                            "manifest": src.get("manifest") or {},
                            "code": code,
                        }
                    m_ap = re.search(r'_AUTH_PROFILE_ID\s*=\s*[\'"]([^\'"]+)[\'"]', code)
                    if m_ap and m_ap.group(1).strip():
                        auth_profile_ids.add(m_ap.group(1).strip())
                    if "samtools" in code.lower():
                        uses_samtools = True

            # Include custom addon tools referenced in ai_mind tool lists
            allowed_tools = cfg.get("allowed_tools") or cfg.get("tools")
            if isinstance(allowed_tools, list):
                for tname in allowed_tools:
                    tkey = str(tname).strip()
                    if tkey and tkey not in custom_tools and reg._tools.get(tkey):
                        tsrc = reg.get_tool_source(tkey)
                        if tsrc and not (BUILTIN_TOOLS_SRC_DIR / f"{tkey}.py").exists():
                            custom_tools[tkey] = {
                                "name": tkey,
                                "file_name": f"{tkey}.py",
                                "manifest": tsrc.get("manifest") or {},
                                "code": tsrc.get("code") or "",
                            }

    # Gather sanitized required auth profile metadata (never include live secret tokens)
    required_auth_profiles: List[Dict[str, Any]] = []
    for ap_id in sorted(auth_profile_ids):
        prof = get_auth_profile(ap_id)
        if prof:
            sanitized = _sanitize_auth_profile(prof)
            if sanitized.get("login_url"):
                uses_samtools = True
            required_auth_profiles.append(sanitized)
        else:
            required_auth_profiles.append({
                "id": ap_id,
                "label": ap_id,
                "login_url": "",
                "domain": "",
                "auth_type": "jwt_bearer",
            })

    child_workflows = [
        wf.model_dump() for wid, wf in visited_wfs.items() if wid != main_wf.id
    ]

    return {
        "workflow": main_wf.model_dump(),
        "child_workflows": child_workflows,
        "custom_nodes": list(custom_nodes.values()),
        "custom_tools": list(custom_tools.values()),
        "memorybase_ids": sorted(memorybase_ids),
        "required_auth_profiles": required_auth_profiles,
        "uses_samtools": uses_samtools,
    }


def export_workflow_package(workflow_id: str) -> Dict[str, Any]:
    closure = collect_workflow_closure(workflow_id)
    return {
        "format": "sam-samscript-v1",
        "exported_at": time.time(),
        **closure,
    }


def import_workflow_package(
    payload: Dict[str, Any],
    overwrite_addons: bool = True,
    generate_new_id: bool = False,
) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Invalid workflow import payload.")

    # Allow raw SamscriptWorkflow JSON or wrapped sam-samscript-v1 package
    wf_data = payload.get("workflow") if isinstance(payload.get("workflow"), dict) else payload
    if not isinstance(wf_data, dict) or "nodes" not in wf_data:
        raise ValueError("Payload must be a valid Samscript workflow or sam-samscript-v1 bundle.")

    imported_nodes: List[str] = []
    imported_tools: List[str] = []
    imported_children: List[str] = []
    created_auth: List[str] = []

    for node_pkg in payload.get("custom_nodes") or []:
        if isinstance(node_pkg, dict) and node_pkg.get("code"):
            res = import_node_package(node_pkg, overwrite=overwrite_addons)
            imported_nodes.append(res["kind"])

    for tool_pkg in payload.get("custom_tools") or []:
        if isinstance(tool_pkg, dict) and tool_pkg.get("code"):
            res = import_tool_package(tool_pkg, overwrite=overwrite_addons)
            imported_tools.append(res["name"])

    for child_wf in payload.get("child_workflows") or []:
        if isinstance(child_wf, dict) and child_wf.get("id"):
            saved_child = save_workflow(child_wf)
            imported_children.append(saved_child.id)

    for ap in payload.get("required_auth_profiles") or []:
        if isinstance(ap, dict) and ap.get("id"):
            ap_id = str(ap["id"]).strip()
            if not get_auth_profile(ap_id):
                save_auth_profile({
                    "id": ap_id,
                    "label": ap.get("label") or ap_id,
                    "login_url": ap.get("login_url") or "",
                    "domain": ap.get("domain") or "",
                    "auth_type": ap.get("auth_type") or "jwt_bearer",
                    "header_name": ap.get("header_name") or "",
                    "token_prefix": ap.get("token_prefix") or "",
                    "notes": ap.get("notes") or "",
                })
                created_auth.append(ap_id)

    wf_copy = dict(wf_data)
    if generate_new_id or not wf_copy.get("id"):
        wf_copy["id"] = f"wf_{uuid.uuid4().hex[:10]}"
    saved_wf = save_workflow(wf_copy)

    try:
        from automations.automation_index import rebuild_automation_index
        rebuild_automation_index()
    except Exception:
        pass

    return {
        "status": "ok",
        "workflow": saved_wf.model_dump(),
        "imported_nodes": imported_nodes,
        "imported_tools": imported_tools,
        "imported_child_workflows": imported_children,
        "created_auth_placeholders": created_auth,
    }
