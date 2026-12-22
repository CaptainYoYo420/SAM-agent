from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any, Dict, List

from automations.addon_registry import compile_node_to_tool_schema, get_addon_registry
from automations.cli_provisioner import resolve_binary_in_env
from core.tool_registry import TOOL_DEFINITIONS
from subagents.models import SubagentTemplate
from subagents.registry import get_subagent_registry


def validate_subagent(handle: str, save_result: bool = True) -> Dict[str, Any]:
    """
    Validate a declarative subagent template:
    - Verify system_prompt & playbook_md
    - Verify allowed_tools exist in TOOL_DEFINITIONS or legacy addon tools
    - Verify allowed_nodes exist in AddonRegistry and compile cleanly to native JSON schemas
    - Verify scoped terminal allowed_commands resolve in isolated PATH (~/.sam/bin + env_dir)
    - Ensure workspace_dir exists
    """
    reg = get_subagent_registry()
    tpl = reg.get_subagent(handle)
    if not tpl:
        return {"valid": False, "status": "failed", "errors": [f"Subagent '@{handle}' not found."], "warnings": []}

    addon_reg = get_addon_registry()
    builtin_names = {t["name"] for t in TOOL_DEFINITIONS}
    legacy_tool_names = {t["name"] for t in addon_reg.list_tools()}

    errors: List[str] = []
    warnings: List[str] = []
    missing_deps: List[str] = []
    compiled_nodes: List[str] = []

    if not tpl.name.strip():
        errors.append("Missing subagent 'name'.")
    if not tpl.system_prompt.strip() and not tpl.playbook_md.strip():
        warnings.append("Both system_prompt and subagent.md are empty; specialist guidance is recommended.")

    if tpl.workspace_dir:
        try:
            Path(tpl.workspace_dir).expanduser().mkdir(parents=True, exist_ok=True)
        except Exception as e:
            errors.append(f"Cannot create workspace_dir '{tpl.workspace_dir}': {e}")

    for tname in tpl.allowed_tools:
        if tname not in builtin_names and tname not in legacy_tool_names:
            errors.append(f"Unknown tool in allowed_tools: '{tname}'.")

    for kind in tpl.allowed_nodes:
        addon = addon_reg.get_node(kind)
        if not addon:
            errors.append(f"Missing node addon in allowed_nodes: '{kind}'.")
            missing_deps.append(f"node:{kind}")
            continue
        node_audit = addon_reg.audit_node(kind)
        if not node_audit.get("valid"):
            fpath = node_audit.get("file_path") or str(addon.get("file_path") or "")
            for err in node_audit.get("errors") or []:
                errors.append(
                    f"Node '{kind}' ({fpath}) has runtime contract error: {err} "
                    f"— repair it with create_or_update_node_addon or generate_cli_nodes."
                )
            missing_deps.append(f"node_bug:{kind}")
            continue
        try:
            schema = compile_node_to_tool_schema(addon["manifest"])
            if not schema.get("name"):
                raise ValueError("Empty compiled tool name.")
            compiled_nodes.append(kind)
        except Exception as exc:
            errors.append(f"Node '{kind}' failed tool schema compilation: {exc}")

    browser_tool_set = {
        "get_page_context",
        "execute_dom_action",
        "coordinate_click_type",
        "grab_page_media",
        "navigate_tab",
        "scroll_page",
        "upload_file_to_web",
    }
    if any(t in browser_tool_set for t in tpl.allowed_tools) and not tpl.execution_policy.uses_chrome:
        warnings.append(
            "Agent uses Chrome DOM/media tools while execution_policy.uses_chrome is False; "
            "consider setting uses_chrome=True for accurate capability metadata."
        )

    if tpl.terminal.enabled and tpl.terminal.mode == "scoped" and not tpl.terminal.allowed_commands:
        warnings.append(
            "terminal.mode is 'scoped' with empty allowed_commands; shell commands will be blocked unless allowed_commands is populated."
        )

    if tpl.terminal.enabled and tpl.terminal.mode != "none":
        for cmd in tpl.terminal.allowed_commands:
            c = str(cmd or "").strip()
            if not c:
                continue
            found = resolve_binary_in_env(c, env_dir=tpl.env_dir) or shutil.which(c)
            if not found:
                warnings.append(f"Allowed CLI command '{c}' was not found on PATH or ~/.sam/bin.")
                missing_deps.append(f"cli:{c}")

    if tpl.allowed_mcp:
        from automations.mcp_bridge import list_mcp_servers

        known_mcp = {s.get("id") for s in list_mcp_servers()}
        for sid in tpl.allowed_mcp.keys():
            if sid not in known_mcp:
                warnings.append(f"MCP server '{sid}' is not registered in mcp_servers.json yet.")

    is_valid = len(errors) == 0
    summary = {
        "valid": is_valid,
        "handle": tpl.handle,
        "errors": errors,
        "warnings": warnings,
        "missing_dependencies": missing_deps,
        "compiled_node_tools": compiled_nodes,
        "checked_at": time.time(),
    }

    if save_result:
        tpl.missing_dependencies = missing_deps
        tpl.last_validation = summary
        if is_valid and tpl.status == "draft":
            tpl.status = "validated"
        reg.save_subagent(tpl)

    return summary
