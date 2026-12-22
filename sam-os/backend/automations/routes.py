from __future__ import annotations

import asyncio
import csv
import io
import json
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict
from sse_starlette.sse import EventSourceResponse

from automation.samtools_bridge import get_samtools_bridge
from automations.addon_registry import get_addon_registry
from automations.decision_engine import LayaLocalEngine
from automations.executor import (
    run_manual_workflow,
    stream_auto_workflow_csv,
    test_live_node_addon,
    test_live_tool_addon,
)
from automations.memorybase import MemorybaseStore, delete_memorybase, list_memorybases
from automations.models import SamscriptWorkflow
from automations.store import (
    delete_workflow,
    generate_sample_csv,
    get_automations_dir,
    get_workflow,
    list_workflows,
    save_workflow,
)

router = APIRouter(prefix="/lab/automations", tags=["SAM Automations"])

_ACTIVE_RUN_CANCELS: Dict[str, asyncio.Event] = {}


def _emit_live_event(event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
    try:
        from core.live_notepad import get_live_event_hub
        get_live_event_hub().emit(event_type, payload)
    except Exception:
        pass


def _rebuild_index_safe() -> None:
    try:
        from automations.automation_index import rebuild_automation_index
        rebuild_automation_index()
    except Exception:
        pass


class WorkflowSaveRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = None
    type: str = "manual"
    name: str
    description: str = ""
    variables: List[Dict[str, Any]] = []
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []


class WorkflowRunRequest(BaseModel):
    variables: Dict[str, Any] = {}
    csv_text: Optional[str] = None


class AddonSourceRequest(BaseModel):
    code: str


class TestNodeAddonRequest(BaseModel):
    config: Dict[str, Any] = {}
    variables: Dict[str, Any] = {}
    input_modes: Dict[str, str] = {}
    code: Optional[str] = None
    locked_vars: List[str] = []


class TestToolAddonRequest(BaseModel):
    args: Dict[str, Any] = {}
    variables: Dict[str, Any] = {}
    code: Optional[str] = None


class TestElementRequest(BaseModel):
    selector: str


class MemorybaseIngestRequest(BaseModel):
    id: Optional[str] = None
    name: str = "Knowledge Rules"
    description: str = ""
    raw_text: str = ""
    append: bool = False


class MemorybaseQueryRequest(BaseModel):
    query: str
    top_k: int = 3


# ---------------------------------------------------------------------------
# Workflow CRUD & Sample CSV
# ---------------------------------------------------------------------------
@router.get("/workflows")
async def api_list_workflows(type: Optional[str] = None):
    return {"status": "ok", "workflows": list_workflows(wf_type=type)}


@router.post("/workflows")
async def api_save_workflow(req: WorkflowSaveRequest):
    payload = req.model_dump()
    if not payload.get("id"):
        payload["id"] = f"wf_{uuid.uuid4().hex[:10]}"
    wf = save_workflow(payload)
    wf_dict = wf.model_dump()
    await asyncio.to_thread(_rebuild_index_safe)
    _emit_live_event("workflow_updated", {"workflow": wf_dict})
    return {"status": "ok", "workflow": wf_dict}


@router.get("/workflows/{workflow_id}")
async def api_get_workflow(workflow_id: str):
    wf = get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return {"status": "ok", "workflow": wf.model_dump()}


@router.delete("/workflows/{workflow_id}")
async def api_delete_workflow(workflow_id: str):
    deleted = delete_workflow(workflow_id)
    if deleted:
        await asyncio.to_thread(_rebuild_index_safe)
        _emit_live_event("workflow_updated", {"deleted_id": workflow_id})
    return {"status": "ok" if deleted else "not_found", "deleted": deleted}


@router.get("/workflows/{workflow_id}/sample-csv")
async def api_sample_csv(workflow_id: str):
    wf = get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    csv_content = generate_sample_csv(wf)
    safe_name = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in wf.name).strip("_") or wf.id
    return PlainTextResponse(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_sample.csv"'},
    )


# ---------------------------------------------------------------------------
# Execution Endpoints (Manual M-samscript & CSV Auto-samscript SSE)
# ---------------------------------------------------------------------------
@router.post("/workflows/{workflow_id}/run")
async def api_run_workflow(workflow_id: str, req: WorkflowRunRequest):
    wf = get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found.")

    run_id = f"run_{uuid.uuid4().hex[:10]}"
    cancel_ev = asyncio.Event()
    _ACTIVE_RUN_CANCELS[run_id] = cancel_ev

    if wf.type == "auto" or req.csv_text is not None:
        csv_text = req.csv_text if (req.csv_text is not None and req.csv_text.strip()) else generate_sample_csv(wf)

        async def auto_gen():
            try:
                async for ev in stream_auto_workflow_csv(wf, csv_text=csv_text, run_id=run_id, cancel_event=cancel_ev):
                    yield {"event": ev.get("type", "message"), "data": json.dumps(ev, default=str)}
            finally:
                _ACTIVE_RUN_CANCELS.pop(run_id, None)

        return EventSourceResponse(auto_gen())

    # M-samscript single execution with live SSE node events
    ev_queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue()
    str_inputs = {str(k): str("" if v is None else v) for k, v in (req.variables or {}).items()}

    async def _runner():
        ev_queue.put_nowait({"type": "run_started", "run_id": run_id, "workflow_id": wf.id, "type_mode": "manual"})
        try:
            res = await run_manual_workflow(
                wf,
                input_values=str_inputs,
                run_id=run_id,
                cancel_event=cancel_ev,
                event_cb=lambda e: ev_queue.put_nowait(e),
            )
            ev_queue.put_nowait({"type": "run_completed", "run_id": run_id, **res})
        except Exception as exc:
            ev_queue.put_nowait({"type": "run_completed", "run_id": run_id, "status": "failed", "error": str(exc), "remark": str(exc)})
        finally:
            ev_queue.put_nowait({"type": "__eof__"})

    async def manual_gen():
        task = asyncio.create_task(_runner())
        try:
            while True:
                item = await ev_queue.get()
                if item.get("type") == "__eof__":
                    break
                yield {"event": item.get("type", "message"), "data": json.dumps(item, default=str)}
            await task
        finally:
            _ACTIVE_RUN_CANCELS.pop(run_id, None)

    return EventSourceResponse(manual_gen())


@router.post("/workflows/{workflow_id}/run-csv")
async def api_run_workflow_csv_upload(workflow_id: str, file: UploadFile = File(...)):
    wf = get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    raw_bytes = await file.read()
    csv_text = raw_bytes.decode("utf-8-sig", errors="replace")
    run_id = f"autorun_{uuid.uuid4().hex[:10]}"
    cancel_ev = asyncio.Event()
    _ACTIVE_RUN_CANCELS[run_id] = cancel_ev

    async def auto_gen():
        try:
            async for ev in stream_auto_workflow_csv(wf, csv_text=csv_text, run_id=run_id, cancel_event=cancel_ev):
                yield {"event": ev.get("type", "message"), "data": json.dumps(ev, default=str)}
        finally:
            _ACTIVE_RUN_CANCELS.pop(run_id, None)

    return EventSourceResponse(auto_gen())


@router.post("/files/upload")
async def api_upload_automation_file(file: UploadFile = File(...)):
    """Upload any media/document file (video/image/xlsx/pdf/etc.) for File Variables in Samscripts."""
    import mimetypes
    import re

    files_dir = get_automations_dir() / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    orig = Path(str(file.filename or "upload.bin")).name
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", orig).strip("._") or "upload.bin"
    dst = files_dir / f"{uuid.uuid4().hex[:8]}_{safe}"
    data = await file.read()
    dst.write_bytes(data)
    mime, _ = mimetypes.guess_type(str(dst))
    return {
        "status": "ok",
        "file_path": str(dst),
        "file_name": orig,
        "size_bytes": len(data),
        "mime_type": mime or file.content_type or "application/octet-stream",
    }


@router.post("/runs/{run_id}/stop")
async def api_stop_run(run_id: str):
    ev = _ACTIVE_RUN_CANCELS.get(run_id)
    if ev:
        ev.set()
        return {"status": "stopping", "run_id": run_id}
    return {"status": "not_active", "run_id": run_id}


@router.get("/runs/{run_id}/output-csv")
async def api_download_output_csv(run_id: str):
    safe_id = "".join(c for c in run_id if c.isalnum() or c in ("_", "-"))
    out_path = get_automations_dir() / "runs" / safe_id / "output.csv"
    if not out_path.exists():
        raise HTTPException(status_code=404, detail="Output CSV not found for run.")
    return FileResponse(str(out_path), media_type="text/csv", filename=f"{safe_id}_output.csv")


@router.get("/runs/{run_id}/output-csv/preview")
async def api_preview_output_csv(run_id: str):
    safe_id = "".join(c for c in run_id if c.isalnum() or c in ("_", "-"))
    out_path = get_automations_dir() / "runs" / safe_id / "output.csv"
    if not out_path.exists():
        return {"status": "not_found", "headers": [], "rows": []}
    with out_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = [r for _, r in zip(range(100), reader)]
        return {"status": "ok", "headers": reader.fieldnames or [], "rows": rows}


# ---------------------------------------------------------------------------
# Pluggable Addons ("Automation Labs": Nodes & Tools)
# ---------------------------------------------------------------------------
@router.get("/addons/nodes")
async def api_list_node_addons():
    reg = get_addon_registry()
    return {
        "status": "ok",
        "nodes": [n["manifest"] for n in reg.list_nodes()],
        "errors": reg._errors,
    }


@router.get("/ai-options")
async def api_list_ai_node_options():
    """Return configured API key profiles & per-key models from ~/.sam-config.json (or SAM_APP_HOME) for AI nodes."""
    from core.gemini_client import GeminiClient
    from automations.store import get_sam_config_path

    cfg_path = get_sam_config_path()
    cfg: Dict[str, Any] = {}
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}

    gc = GeminiClient()
    profiles = cfg.get("keyProfiles") if isinstance(cfg.get("keyProfiles"), list) else gc._key_profiles
    options: List[Dict[str, str]] = []
    seen_vals: set[str] = set()

    prov_labels = {
        "gemini": "Gemini",
        "nvidia": "NVIDIA NIM",
        "openrouter": "OpenRouter",
        "agentrouter": "AgentRouter",
        "local_gguf": "Local GGUF",
    }

    for kp in profiles or []:
        if not isinstance(kp, dict):
            continue
        kid = str(kp.get("id") or "").strip()
        prov = gc._normalize_provider_name(kp.get("provider", "gemini"))
        klabel = str(kp.get("label") or kid or prov_labels.get(prov, prov)).strip()
        has_key = bool(str(kp.get("apiKey") or kp.get("api_key") or "").strip())
        models = kp.get("models") if isinstance(kp.get("models"), list) else []
        for m in models:
            m_str = str(m).strip()
            if not m_str:
                continue
            val = f"{kid}:::{prov}:::{m_str}"
            if val in seen_vals:
                continue
            seen_vals.add(val)
            options.append({
                "value": val,
                "label": f"[{prov_labels.get(prov, prov)} · {klabel}] {m_str}" + ("" if has_key else " (no key)"),
                "key_id": kid,
                "key_label": klabel,
                "provider": prov,
                "model": m_str,
                "has_key": "1" if has_key else "0",
            })

    # Include fallback single-provider models from config when not already covered by a key profile
    for p_id, model_val in [
        ("gemini", str(cfg.get("geminiModel") or gc._gemini_model or "").strip()),
        ("nvidia", str(cfg.get("nvidiaModel") or gc._nvidia_model or "").strip()),
        ("openrouter", str(cfg.get("openrouterModel") or gc._openrouter_model or "").strip()),
        ("agentrouter", str(cfg.get("agentrouterModel") or gc._agentrouter_model or "").strip()),
    ]:
        if not model_val:
            continue
        val = f":::{p_id}:::{model_val}"
        if not any(o["provider"] == p_id and o["model"] == model_val for o in options) and val not in seen_vals:
            seen_vals.add(val)
            options.append({
                "value": val,
                "label": f"[{prov_labels.get(p_id, p_id)} · Default] {model_val}",
                "key_id": "",
                "key_label": "Default",
                "provider": p_id,
                "model": model_val,
                "has_key": "1",
            })

    # Include downloaded Local GGUF LLM models for AI_Scrap & AI_Mind
    local_decision_models: List[Dict[str, Any]] = []
    local_runtime_cfg: Dict[str, Any] = {}
    try:
        from core.local_gguf_engine import get_local_gguf_engine

        eng = get_local_gguf_engine()
        local_runtime_cfg = eng.get_runtime_config()
        for lm in eng.list_models("llm") + eng.list_models("decision"):
            mid = str(lm.get("id") or "").strip()
            if not mid or not lm.get("exists", True):
                continue
            val = f":::local_gguf:::{mid}"
            if val not in seen_vals:
                seen_vals.add(val)
                qtag = lm.get("quant") or "GGUF"
                role_tag = "Decision " if lm.get("model_type") == "decision" else ""
                options.append({
                    "value": val,
                    "label": f"[Local {role_tag}GGUF · {qtag}] {lm.get('label') or mid}",
                    "key_id": "",
                    "key_label": "Local",
                    "provider": "local_gguf",
                    "model": mid,
                    "has_key": "1",
                })
        local_decision_models = [
            m
            for m in (eng.list_models("decision") + eng.list_models("llm"))
            if m.get("exists", True)
        ]
        for em in eng.list_models("extractor"):
            mid = str(em.get("id") or "").strip()
            if not mid or not em.get("exists", True):
                continue
            val = f":::local_gliner:::{mid}"
            if val not in seen_vals:
                seen_vals.add(val)
                options.append({
                    "value": val,
                    "label": f"[GLiNER Extractor] {em.get('label') or mid}",
                    "key_id": "",
                    "key_label": "Local Extractor",
                    "provider": "local_gliner",
                    "model": mid,
                    "has_key": "1",
                })
    except Exception:
        pass

    return {
        "status": "ok",
        "aiNodesKeyId": str(cfg.get("aiNodesKeyId") or cfg.get("ai_nodes_key_id") or "").strip(),
        "aiScrapModel": str(cfg.get("aiScrapModel") or cfg.get("ai_scrap_model") or "").strip(),
        "aiMindModel": str(cfg.get("aiMindModel") or cfg.get("ai_mind_model") or "").strip(),
        "options": options,
        "localDecisionModels": local_decision_models,
        "localModelConfig": local_runtime_cfg,
    }


@router.get("/addons/nodes/{kind}/source")
async def api_get_node_source(kind: str):
    reg = get_addon_registry()
    src = reg.get_node_source(kind)
    if not src:
        raise HTTPException(status_code=404, detail=f"Node addon '{kind}' not found.")
    return {"status": "ok", **src}


@router.post("/addons/nodes/{kind}/source")
async def api_save_node_source(kind: str, req: AddonSourceRequest):
    reg = get_addon_registry()
    try:
        res = reg.save_node_source(kind, req.code)
        await asyncio.to_thread(_rebuild_index_safe)
        _emit_live_event("addons_updated", {"kind": kind})
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/addons/nodes/{kind}")
async def api_delete_node_addon(kind: str):
    reg = get_addon_registry()
    deleted = reg.delete_node(kind)
    if deleted:
        await asyncio.to_thread(_rebuild_index_safe)
        _emit_live_event("addons_updated", {"deleted_kind": kind})
    return {"status": "ok" if deleted else "not_found", "deleted": deleted}


@router.post("/addons/nodes/{kind}/reset")
async def api_reset_node_addon(kind: str):
    reg = get_addon_registry()
    try:
        manifest = reg.reset_builtin_node(kind)
        await asyncio.to_thread(_rebuild_index_safe)
        _emit_live_event("addons_updated", {"kind": kind})
        return {"status": "ok", "manifest": manifest}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/addons/tools")
async def api_list_all_tools():
    from core.tool_registry import TOOL_DEFINITIONS

    reg = get_addon_registry()
    builtin_tools = [
        {
            "name": t["name"],
            "group": t.get("group", "core"),
            "description": t.get("description", ""),
            "parameters": t.get("parameters", {}),
            "is_addon": False,
        }
        for t in TOOL_DEFINITIONS
    ]
    addon_tools = [
        {
            **a["manifest"],
            "group": "addon",
            "is_addon": True,
        }
        for a in reg.list_tools()
    ]
    return {"status": "ok", "builtin_tools": builtin_tools, "addon_tools": addon_tools, "errors": reg._errors}


@router.get("/addons/tools/{name}/source")
async def api_get_tool_source(name: str):
    reg = get_addon_registry()
    src = reg.get_tool_source(name)
    if not src:
        raise HTTPException(status_code=404, detail=f"Tool addon '{name}' not found.")
    return {"status": "ok", **src}


@router.post("/addons/tools/{name}/source")
async def api_save_tool_source(name: str, req: AddonSourceRequest):
    reg = get_addon_registry()
    try:
        res = reg.save_tool_source(name, req.code)
        await asyncio.to_thread(_rebuild_index_safe)
        _emit_live_event("addons_updated", {"tool_name": name})
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/addons/tools/{name}")
async def api_delete_tool_addon(name: str):
    reg = get_addon_registry()
    deleted = reg.delete_tool(name)
    if deleted:
        await asyncio.to_thread(_rebuild_index_safe)
        _emit_live_event("addons_updated", {"deleted_tool": name})
    return {"status": "ok" if deleted else "not_found", "deleted": deleted}


@router.post("/addons/nodes/{kind}/test")
async def api_test_node_addon(kind: str, req: TestNodeAddonRequest):
    return await test_live_node_addon(
        kind=kind,
        config=req.config,
        variables=req.variables,
        input_modes=req.input_modes,
        code=req.code,
        locked_vars=req.locked_vars,
    )


@router.post("/addons/tools/{name}/test")
async def api_test_tool_addon(name: str, req: TestToolAddonRequest):
    return await test_live_tool_addon(
        name=name,
        args=req.args,
        variables=req.variables,
        code=req.code,
    )


# ---------------------------------------------------------------------------
# Live Chrome Tab Picker, Element Tester & Tab API Inspector
# ---------------------------------------------------------------------------
@router.get("/tabs")
async def api_list_chrome_tabs():
    bridge = get_samtools_bridge()
    res = await asyncio.to_thread(bridge.get_tab_info)
    if res.get("status") != "SUCCESS":
        return {"status": "failed", "tabs": [], "error": res.get("error", "SamTools not connected.")}
    tabs = res.get("data") or res.get("tabs") or []
    return {"status": "ok", "tabs": tabs}


@router.get("/tabs/{tab_id}/snapshot")
async def api_get_tab_snapshot(tab_id: str):
    bridge = get_samtools_bridge()
    dom_res = await asyncio.to_thread(bridge.scan_dom_elements, tab_id=tab_id)
    ctx_res = await asyncio.to_thread(bridge.get_page_context, tab_id=tab_id)
    elements = dom_res.get("elements") or []
    return {
        "status": "ok" if (dom_res.get("status") == "SUCCESS" or ctx_res.get("status") == "SUCCESS") else "failed",
        "tab_id": tab_id,
        "elements": elements,
        "summary": ctx_res.get("summary", ""),
        "title": ctx_res.get("title", ""),
        "url": ctx_res.get("url", ""),
        "error": dom_res.get("error") or ctx_res.get("error"),
    }


@router.post("/tabs/{tab_id}/test-element")
async def api_test_tab_element(tab_id: str, req: TestElementRequest):
    bridge = get_samtools_bridge()
    res = await asyncio.to_thread(bridge.test_dom_element, req.selector, tab_id=tab_id)
    return {
        "status": "ok" if res.get("status") == "SUCCESS" else "failed",
        **res,
    }


@router.get("/tabs/{tab_id}/apis")
async def api_list_tab_apis(tab_id: str):
    bridge = get_samtools_bridge()
    res = await asyncio.to_thread(bridge.get_api_requests, tab_name=tab_id)
    return {
        "status": "ok" if res.get("status") == "SUCCESS" else "failed",
        "endpoints": res.get("endpoints") or [],
        "error": res.get("error"),
    }


# ---------------------------------------------------------------------------
# Memorybase 200K+ Token Rules Vector DB Management
# ---------------------------------------------------------------------------
@router.get("/memorybases")
async def api_list_memorybases():
    return {"status": "ok", "memorybases": list_memorybases()}


@router.post("/memorybases")
async def api_ingest_memorybase(req: MemorybaseIngestRequest):
    mb_id = req.id or f"mb_{uuid.uuid4().hex[:8]}"
    store = MemorybaseStore(mb_id)
    meta = await asyncio.to_thread(
        store.ingest_rules,
        req.raw_text,
        req.name,
        req.description,
        req.append,
    )
    return {"status": "ok", "memorybase": meta}


@router.get("/memorybases/{mb_id}")
async def api_get_memorybase(mb_id: str):
    store = MemorybaseStore(mb_id)
    meta = store.get_meta()
    raw_preview = ""
    if store.raw_path.exists():
        raw_preview = store.raw_path.read_text(encoding="utf-8")[:20000]
    return {"status": "ok", "memorybase": meta, "raw_preview": raw_preview}


@router.post("/memorybases/{mb_id}/query")
async def api_query_memorybase(mb_id: str, req: MemorybaseQueryRequest):
    store = MemorybaseStore(mb_id)
    matches = await asyncio.to_thread(store.query_rules, req.query, req.top_k)
    return {"status": "ok", "matches": matches}


@router.delete("/memorybases/{mb_id}")
async def api_delete_memorybase(mb_id: str):
    return {"status": "ok", "deleted": delete_memorybase(mb_id)}


# ---------------------------------------------------------------------------
# In-Process Laya Decision Model Status & Warmup
# ---------------------------------------------------------------------------
@router.get("/laya/status")
async def api_laya_status():
    return {"status": "ok", **LayaLocalEngine.get_instance().status()}


@router.post("/laya/warmup")
async def api_laya_warmup():
    mode = await asyncio.to_thread(LayaLocalEngine.get_instance().ensure_loaded, True)
    return {"status": "ok", "mode": mode, **LayaLocalEngine.get_instance().status()}


# ---------------------------------------------------------------------------
# Phase 2: Auth Vault (JWT / Session Login & Capture), MCP & API Node Generators,
# and ChromaDB Automation Catalog Search Index
# ---------------------------------------------------------------------------
class AuthProfileUpsertRequest(BaseModel):
    id: Optional[str] = None
    label: str = ""
    login_url: str = ""
    domain: str = ""
    auth_type: str = "jwt_bearer"
    header_name: Optional[str] = None
    token_prefix: Optional[str] = None
    token: Optional[str] = None
    cookies: Optional[str] = None
    extra_headers: Optional[Dict[str, str]] = None
    notes: Optional[str] = None


class McpServerSyncRequest(BaseModel):
    id: Optional[str] = None
    label: str = ""
    group: str = ""
    transport: str = "stdio"
    command: str = ""
    args: List[str] = []
    env: Dict[str, str] = {}
    url: str = ""
    headers: Dict[str, str] = {}


class ApiNodesGenerateRequest(BaseModel):
    group: str
    endpoints: Optional[List[Dict[str, Any]]] = None
    spec_text: str = ""
    base_url: str = ""
    auth_profile_id: str = ""
    login_url: str = ""
    auth_type: str = "jwt_bearer"
    api_key_or_token: str = ""


@router.get("/auth-profiles")
async def api_list_auth_profiles():
    from automations.auth_vault import list_auth_profiles

    return {"status": "ok", "profiles": list_auth_profiles(mask_secrets=True)}


@router.post("/auth-profiles")
async def api_save_auth_profile(req: AuthProfileUpsertRequest):
    from automations.auth_vault import save_auth_profile

    prof = save_auth_profile(req.model_dump(exclude_none=True))
    return {"status": "ok", "profile": prof}


@router.delete("/auth-profiles/{profile_id}")
async def api_delete_auth_profile(profile_id: str):
    from automations.auth_vault import delete_auth_profile

    return {"status": "ok", "deleted": delete_auth_profile(profile_id)}


@router.post("/auth-profiles/{profile_id}/capture/start")
async def api_start_auth_capture(profile_id: str):
    from automations.auth_vault import start_login_capture

    res = await asyncio.to_thread(start_login_capture, profile_id)
    if res.get("status") != "ok":
        raise HTTPException(status_code=400, detail=res.get("error") or "Failed to launch Login & Capture.")
    return res


@router.get("/auth-profiles/{profile_id}/capture/poll")
async def api_poll_auth_capture(profile_id: str, session_id: str):
    from automations.auth_vault import poll_login_capture

    return await asyncio.to_thread(poll_login_capture, profile_id, session_id)


@router.post("/auth-profiles/{profile_id}/capture/now")
async def api_capture_auth_now(profile_id: str):
    from automations.auth_vault import capture_auth_now

    res = await asyncio.to_thread(capture_auth_now, profile_id)
    if not res.get("captured"):
        raise HTTPException(status_code=400, detail=res.get("error") or "No credentials found in open Chrome tabs.")
    return res


@router.get("/mcp-servers")
async def api_list_mcp_servers():
    from automations.mcp_bridge import list_mcp_servers

    return {"status": "ok", "servers": list_mcp_servers()}


@router.post("/mcp-servers/sync")
async def api_sync_mcp_server(req: McpServerSyncRequest):
    from automations.mcp_bridge import sync_mcp_server_to_nodes

    try:
        res = await sync_mcp_server_to_nodes(req.model_dump(), group_name=req.group or None)
        _emit_live_event("addons_updated", {"group": req.group})
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api-nodes/generate")
async def api_generate_api_nodes(req: ApiNodesGenerateRequest):
    from automations.api_node_gen import generate_api_nodes_from_spec

    try:
        res = generate_api_nodes_from_spec(**req.model_dump())
        _emit_live_event("addons_updated", {"group": req.group})
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/search")
async def api_search_automations(query: str = "", kind: str = "all", group: str = "", top_k: int = 8):
    from automations.automation_index import search_automations

    return await asyncio.to_thread(search_automations, query, kind, group, top_k)


@router.get("/index/rebuild")
@router.post("/index/rebuild")
async def api_rebuild_automation_index():
    from automations.automation_index import rebuild_automation_index

    return await asyncio.to_thread(rebuild_automation_index)


# ---------------------------------------------------------------------------
# Node, Tool & Samscript Export / Import + Standalone App (.deb / .exe) Builder
# ---------------------------------------------------------------------------
class ImportPayloadRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    payload: Optional[Dict[str, Any]] = None
    code: Optional[str] = None
    kind: Optional[str] = None
    name: Optional[str] = None
    file_name: Optional[str] = None
    overwrite: bool = True
    generate_new_id: bool = False


class ExportAppRequest(BaseModel):
    target_format: str = "deb"
    app_name: str = ""
    app_description: str = ""
    include_memorybases: bool = True


@router.get("/addons/nodes/{kind}/export")
async def api_export_node_addon(kind: str):
    from automations.portability import export_node_package

    try:
        pkg = export_node_package(kind)
        return {"status": "ok", **pkg}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/addons/nodes/import")
async def api_import_node_addon(req: ImportPayloadRequest):
    from automations.portability import import_node_package

    try:
        data = req.payload if isinstance(req.payload, dict) else req.model_dump()
        res = import_node_package(data, overwrite=req.overwrite)
        _emit_live_event("addons_updated", {"kind": res.get("kind")})
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/addons/tools/{name}/export")
async def api_export_tool_addon(name: str):
    from automations.portability import export_tool_package

    try:
        pkg = export_tool_package(name)
        return {"status": "ok", **pkg}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/addons/tools/import")
async def api_import_tool_addon(req: ImportPayloadRequest):
    from automations.portability import import_tool_package

    try:
        data = req.payload if isinstance(req.payload, dict) else req.model_dump()
        res = import_tool_package(data, overwrite=req.overwrite)
        _emit_live_event("addons_updated", {"tool_name": res.get("name")})
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/workflows/{workflow_id}/export")
async def api_export_workflow_bundle(workflow_id: str):
    from automations.portability import export_workflow_package

    try:
        pkg = export_workflow_package(workflow_id)
        return {"status": "ok", **pkg}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/workflows/import")
async def api_import_workflow_bundle(req: ImportPayloadRequest):
    from automations.portability import import_workflow_package

    try:
        data = req.payload if isinstance(req.payload, dict) else req.model_dump()
        res = import_workflow_package(
            data,
            overwrite_addons=req.overwrite,
            generate_new_id=req.generate_new_id,
        )
        _emit_live_event("workflow_updated", {"workflow": res.get("workflow")})
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/workflows/{workflow_id}/export-app")
async def api_export_standalone_app(workflow_id: str, req: ExportAppRequest):
    from automations.app_exporter import export_standalone_app

    try:
        res = await asyncio.to_thread(
            export_standalone_app,
            workflow_id=workflow_id,
            target_format=req.target_format,
            app_name=req.app_name,
            app_description=req.app_description,
            include_memorybases=req.include_memorybases,
        )
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/exports")
async def api_list_exports():
    from automations.app_exporter import list_exported_artifacts

    return {"status": "ok", "exports": list_exported_artifacts()}


@router.get("/exports/{file_name}/download")
async def api_download_export(file_name: str):
    from automations.store import get_exports_dir

    safe = Path(file_name).name
    p = get_exports_dir() / safe
    if not p.exists() or p.is_dir():
        raise HTTPException(status_code=404, detail="Exported file not found.")
    return FileResponse(str(p), filename=safe)


# ---------------------------------------------------------------------------
# Standalone Runner Meta & Config Endpoints (shared between SAM OS & Runner App)
# ---------------------------------------------------------------------------
@router.get("/app-meta")
async def api_shared_app_meta():
    import os
    from automations.store import get_samtools_extension_dir

    get_automations_dir()
    wfs = list_workflows()
    bundle_dir = os.environ.get("SAM_BUNDLE_DIR", "").strip()
    manifest: Dict[str, Any] = {}
    if bundle_dir:
        mp = Path(bundle_dir) / "app-manifest.json"
        if mp.exists():
            try:
                manifest = json.loads(mp.read_text(encoding="utf-8"))
            except Exception:
                manifest = {}

    default_wf_id = (
        os.environ.get("SAM_DEFAULT_WORKFLOW_ID", "").strip()
        or str(manifest.get("default_workflow_id") or "").strip()
        or (wfs[0]["id"] if wfs else "")
    )
    app_name = (
        os.environ.get("SAM_APP_NAME", "").strip()
        or str(manifest.get("app_name") or "").strip()
        or (wfs[0]["name"] if wfs else "SAM Automation Runner")
    )
    ext_dir = get_samtools_extension_dir()
    return {
        "status": "ok",
        "app_name": app_name,
        "description": manifest.get("app_description") or (wfs[0].get("description", "") if wfs else ""),
        "default_workflow_id": default_wf_id,
        "uses_samtools": bool(manifest.get("uses_samtools", True)),
        "samtools_extension_dir": str(ext_dir),
        "samtools_extension_exists": ext_dir.exists(),
        "required_auth_profiles": manifest.get("required_auth_profiles") or [],
        "workflows": wfs,
    }


@router.get("/app-config")
async def api_shared_get_app_config():
    from automations.store import get_sam_config_path

    cfg_path = get_sam_config_path()
    cfg: Dict[str, Any] = {}
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    return {"status": "ok", "config": cfg, "config_path": str(cfg_path)}


@router.post("/app-config")
async def api_shared_save_app_config(payload: Dict[str, Any]):
    from automations.store import get_sam_config_path

    cfg_path = get_sam_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    existing: Dict[str, Any] = {}
    if cfg_path.exists():
        try:
            existing = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    merged = {**existing, **(payload or {})}
    cfg_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"status": "ok", "config": merged, "config_path": str(cfg_path)}


@router.get("/samtools/status")
async def api_shared_samtools_status():
    from automations.store import get_samtools_extension_dir

    bridge = get_samtools_bridge()
    ext_dir = get_samtools_extension_dir()
    return {
        "status": "ok",
        "connected": bool(bridge.is_connected),
        "extension_dir": str(ext_dir),
        "extension_exists": ext_dir.exists(),
    }
