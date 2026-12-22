from __future__ import annotations

import asyncio
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from automations.store import get_automations_dir


def _mcp_cfg_path() -> Path:
    return get_automations_dir() / "mcp_servers.json"


def _load_mcp_servers() -> Dict[str, Dict[str, Any]]:
    p = _mcp_cfg_path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        servers = data.get("servers") if isinstance(data, dict) else None
        return servers if isinstance(servers, dict) else {}
    except Exception:
        return {}


def _save_mcp_servers(servers: Dict[str, Dict[str, Any]]) -> None:
    p = _mcp_cfg_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"servers": servers}, indent=2, ensure_ascii=False), encoding="utf-8")


def list_mcp_servers() -> List[Dict[str, Any]]:
    return list(_load_mcp_servers().values())


def save_mcp_server_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    raw_id = str(cfg.get("id") or cfg.get("label") or "mcp_server").strip().lower()
    sid = re.sub(r"[^a-z0-9_]", "_", raw_id).strip("_") or "mcp_server"
    servers = _load_mcp_servers()
    entry = {
        "id": sid,
        "label": str(cfg.get("label") or sid).strip(),
        "group": re.sub(r"[^a-z0-9_-]", "_", str(cfg.get("group") or sid).strip().lower()).strip("_") or sid,
        "transport": str(cfg.get("transport") or ("http" if cfg.get("url") else "stdio")).strip().lower(),
        "command": str(cfg.get("command") or "").strip(),
        "args": list(cfg.get("args") or []),
        "env": dict(cfg.get("env") or {}),
        "url": str(cfg.get("url") or "").strip(),
        "headers": dict(cfg.get("headers") or {}),
    }
    servers[sid] = entry
    _save_mcp_servers(servers)
    return entry


@asynccontextmanager
async def _open_mcp_session(server_cfg: Dict[str, Any]):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    transport = str(server_cfg.get("transport") or "stdio").lower()
    if transport == "stdio":
        params = StdioServerParameters(
            command=str(server_cfg.get("command") or ""),
            args=[str(a) for a in (server_cfg.get("args") or [])],
            env={str(k): str(v) for k, v in (server_cfg.get("env") or {}).items()} or None,
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session
    elif transport in ("sse", "http", "streamable_http"):
        url = str(server_cfg.get("url") or "").strip()
        headers = {str(k): str(v) for k, v in (server_cfg.get("headers") or {}).items()} or None
        if transport == "sse":
            from mcp.client.sse import sse_client

            async with sse_client(url=url, headers=headers) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session
        else:
            from mcp.client.streamable_http import streamablehttp_client

            async with streamablehttp_client(url=url, headers=headers) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session
    else:
        raise ValueError(f"Unsupported MCP transport: {transport}")


async def list_mcp_server_tools(server_id: str) -> List[Dict[str, Any]]:
    cfg = _load_mcp_servers().get(server_id)
    if not cfg:
        raise ValueError(f"MCP server '{server_id}' not registered.")
    async with _open_mcp_session(cfg) as session:
        res = await session.list_tools()
        tools = []
        for t in getattr(res, "tools", []) or []:
            schema = getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {"type": "object", "properties": {}}
            if hasattr(schema, "model_dump"):
                schema = schema.model_dump()
            tools.append({
                "name": t.name,
                "description": t.description or "",
                "inputSchema": schema,
            })
        return tools


async def call_mcp_tool(server_id: str, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = _load_mcp_servers().get(server_id)
    if not cfg:
        return {"status": "failed", "error": f"MCP server '{server_id}' is not configured."}
    try:
        async with _open_mcp_session(cfg) as session:
            res = await session.call_tool(tool_name, arguments=dict(arguments or {}))
            parts: List[str] = []
            for c in getattr(res, "content", []) or []:
                if hasattr(c, "text") and c.text is not None:
                    parts.append(str(c.text))
                else:
                    parts.append(json.dumps(getattr(c, "model_dump", lambda: str(c))(), ensure_ascii=False, default=str))
            text_out = "\n".join(parts).strip()
            is_err = bool(getattr(res, "isError", False) or getattr(res, "is_error", False))
            return {
                "status": "failed" if is_err else "success",
                "remarks": text_out[:4000] or f"MCP tool {tool_name} executed.",
                "raw_text": text_out,
                "error": text_out if is_err else "",
            }
    except Exception as exc:
        return {"status": "failed", "error": f"MCP call failed ({server_id}.{tool_name}): {exc}", "remarks": str(exc)}


def _build_mcp_node_source(
    kind: str,
    server_id: str,
    group_name: str,
    tool_name: str,
    description: str,
    input_schema: Dict[str, Any],
) -> str:
    props = (input_schema or {}).get("properties") or {}
    required = set((input_schema or {}).get("required") or [])
    fields: List[Dict[str, Any]] = []
    arg_keys: List[str] = []

    for pkey, pschema in props.items():
        if not isinstance(pschema, dict):
            continue
        ptype = str(pschema.get("type") or "string")
        arg_keys.append(pkey)
        field_type = "textarea" if ptype in ("object", "array") else "string"
        fields.append({
            "key": pkey,
            "label": f"{pkey}{' *' if pkey in required else ''}",
            "type": field_type,
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": str(pschema.get("description") or f"Enter {pkey} or [var]")[:90],
        })

    fields.append({
        "key": "output_var",
        "label": "Save Output to Variable",
        "type": "var_output",
        "placeholder": "[mcp_result]",
    })

    manifest = {
        "kind": kind,
        "title": f"{group_name}: {tool_name}",
        "category": f"MCP · {group_name}",
        "group": group_name,
        "color": "#06b6d4",
        "icon": "Plug",
        "description": (description or f"MCP tool '{tool_name}' from server '{server_id}'.").strip(),
        "script_types": ["manual", "auto"],
        "order": 75,
        "ports": {
            "inputs": [{"id": "in", "label": "In"}],
            "outputs": [{"id": "out", "label": "Next"}],
        },
        "fields": fields,
    }

    import pprint

    return f'''import json

NODE_MANIFEST = {pprint.pformat(manifest, indent=4, width=100)}

_MCP_SERVER_ID = {repr(server_id)}
_MCP_TOOL_NAME = {repr(tool_name)}
_ARG_KEYS = {repr(arg_keys)}


async def execute(ctx):
    args = {{}}
    for k in _ARG_KEYS:
        val = ctx.get(k, "")
        if val == "" or val is None:
            continue
        if isinstance(val, str):
            s = val.strip()
            if (s.startswith("{{") and s.endswith("}}")) or (s.startswith("[") and s.endswith("]")):
                try:
                    args[k] = json.loads(s)
                    continue
                except Exception:
                    pass
        args[k] = val

    res = await ctx.call_mcp_tool(_MCP_SERVER_ID, _MCP_TOOL_NAME, args)
    if res.get("status") != "success":
        return {{"status": "failed", "error": res.get("error") or res.get("remarks") or "MCP tool failed."}}

    out_var = str(ctx.get_raw("output_var", "")).strip()
    outputs = {{}}
    if out_var:
        k = ctx.set_var(out_var, res.get("raw_text") or res.get("remarks") or "")
        if k:
            outputs[k] = ctx.variables.get(k, "")

    return {{
        "status": "success",
        "next_handle": "out",
        "remarks": str(res.get("remarks") or "")[:400],
        "outputs": outputs,
    }}
'''


async def sync_mcp_server_to_nodes(
    server_cfg: Dict[str, Any],
    group_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Register an MCP server, discover all tools, and generate one grouped node addon per tool."""
    from automations.addon_registry import get_addon_registry
    from automations.automation_index import rebuild_automation_index

    saved_srv = save_mcp_server_config({
        **server_cfg,
        **({"group": group_name} if group_name else {}),
    })
    sid = saved_srv["id"]
    grp = saved_srv["group"]
    tools = await list_mcp_server_tools(sid)

    reg = get_addon_registry()
    created_nodes: List[Dict[str, str]] = []
    for t in tools:
        t_slug = re.sub(r"[^a-z0-9_]", "_", t["name"].lower()).strip("_") or "tool"
        kind = f"mcp_{sid}_{t_slug}"[:60]
        src = _build_mcp_node_source(
            kind=kind,
            server_id=sid,
            group_name=grp,
            tool_name=t["name"],
            description=t.get("description", ""),
            input_schema=t.get("inputSchema") or {},
        )
        reg.save_node_source(kind, src)
        created_nodes.append({"kind": kind, "tool": t["name"], "group": grp})

    rebuild_automation_index()
    return {
        "status": "ok",
        "server": saved_srv,
        "group": grp,
        "created_count": len(created_nodes),
        "nodes": created_nodes,
    }
