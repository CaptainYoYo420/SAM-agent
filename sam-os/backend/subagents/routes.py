from __future__ import annotations

import asyncio
import mimetypes
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core.workspace import get_sam_workspace_dir
from memory.episodic_graph import EpisodicMemory
from memory.skill_graph import SkillMemory
from subagents.dataset_ingestor import ingest_subagent_dataset, list_subagent_datasets
from subagents.projects import get_project_manager
from subagents.registry import get_subagent_registry
from subagents.room_coordinator import get_team_room_coordinator
from subagents.runtime import get_subagent_runtime
from subagents.validator import validate_subagent

router = APIRouter(prefix="/api/subagents", tags=["subagents"])


class SubagentSaveRequest(BaseModel):
    handle: str
    name: str
    role: str = ""
    status: str = "active"
    system_prompt: str = ""
    playbook_md: str = ""
    workspace_dir: str = ""
    env_dir: str = ""
    terminal: Dict[str, Any] = Field(default_factory=dict)
    allowed_tools: List[str] = Field(default_factory=list)
    allowed_nodes: List[str] = Field(default_factory=list)
    allowed_mcp: Dict[str, List[str]] = Field(default_factory=dict)
    allowed_auth_profiles: List[str] = Field(default_factory=list)
    model_profile: Dict[str, Any] = Field(default_factory=dict)
    execution_policy: Dict[str, Any] = Field(default_factory=dict)
    memory_profile: Dict[str, Any] = Field(default_factory=dict)


class SubagentMemoryTextIngestRequest(BaseModel):
    raw_text: str = ""
    file_path: str = ""
    dataset_name: str = ""
    filename: str = "dataset.txt"
    replace_knowledge: bool = False


class SubagentMemoryQueryRequest(BaseModel):
    query: str
    top_k: int = 6
    scopes: Optional[List[str]] = None


class PreviewDraftUpdateRequest(BaseModel):
    template: Dict[str, Any]
    approve: bool = False


class RunSubagentRequest(BaseModel):
    task: str
    input_files: List[str] = Field(default_factory=list)
    project_id: Optional[str] = None


class ProjectCreateRequest(BaseModel):
    project_id: Optional[str] = None
    title: str
    description: str = ""
    members: List[str] = Field(default_factory=list)
    max_handoffs: int = 10
    coordination_mode: Optional[str] = None


class ProjectSettingsUpdateRequest(BaseModel):
    coordination_mode: Optional[str] = None
    max_handoffs: Optional[int] = None


class TeamMessageRequest(BaseModel):
    content: str
    sender: str = "dev"
    sender_name: str = "Dev"
    input_files: List[str] = Field(default_factory=list)
    wait_for_completion: bool = False


@router.get("")
async def api_list_subagents():
    reg = get_subagent_registry()
    items = [a.model_dump() for a in reg.list_subagents()]
    draft = reg.get_active_preview_draft()
    return {"status": "ok", "subagents": items, "active_preview": draft}


@router.get("/preview/active")
async def api_get_active_preview():
    reg = get_subagent_registry()
    return {"status": "ok", "draft": reg.get_active_preview_draft()}


@router.put("/preview/{draft_id}")
async def api_update_preview_draft(draft_id: str, req: PreviewDraftUpdateRequest):
    reg = get_subagent_registry()
    try:
        if req.approve:
            saved = reg.approve_preview_draft(draft_id=draft_id, overrides=req.template)
            val = validate_subagent(saved["handle"], save_result=True)
            return {"status": "ok", "approved": True, "subagent": saved, "validation": val}
        draft = reg.save_preview_draft(req.template, draft_id=draft_id)
        return {"status": "ok", "draft": draft}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/preview/{draft_id}")
async def api_dismiss_preview_draft(draft_id: str):
    reg = get_subagent_registry()
    ok = reg.dismiss_preview_draft(draft_id)
    return {"status": "ok" if ok else "not_found", "dismissed": ok}


@router.get("/projects")
async def api_list_projects():
    pm = get_project_manager()
    pm.ensure_default_project()
    return {"status": "ok", "projects": pm.list_projects()}


@router.post("/projects")
async def api_create_or_update_project(req: ProjectCreateRequest):
    pm = get_project_manager()
    proj = pm.create_or_update_project(
        title=req.title,
        description=req.description,
        members=req.members,
        project_id=req.project_id,
        max_handoffs=req.max_handoffs,
        coordination_mode=req.coordination_mode,
    )
    return {"status": "ok", "project": proj.model_dump()}


@router.patch("/projects/{project_id}")
async def api_update_project_settings(project_id: str, req: ProjectSettingsUpdateRequest):
    pm = get_project_manager()
    proj = pm.update_project_settings(
        project_id=project_id,
        coordination_mode=req.coordination_mode,
        max_handoffs=req.max_handoffs,
    )
    if not proj:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")
    return {"status": "ok", "project": proj.model_dump()}


@router.delete("/projects/{project_id}")
async def api_delete_project(project_id: str):
    pm = get_project_manager()
    deleted = pm.delete_project(project_id)
    return {"status": "ok" if deleted else "not_found", "deleted": deleted}


@router.get("/projects/{project_id}/feed")
async def api_get_project_feed(project_id: str):
    pm = get_project_manager()
    feed = pm.get_feed(project_id)
    if not feed.get("project"):
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")
    reg = get_subagent_registry()
    coord = get_team_room_coordinator()
    return {
        "status": "ok",
        **feed,
        "active_status": coord.get_room_runtime_state(project_id),
        "roster": [a.model_dump() for a in reg.list_subagents()],
    }


@router.post("/projects/{project_id}/messages")
async def api_post_project_message(project_id: str, req: TeamMessageRequest):
    coord = get_team_room_coordinator()
    res = await coord.handle_user_message(
        project_id=project_id,
        content=req.content,
        sender=req.sender,
        sender_name=req.sender_name,
        input_files=req.input_files,
        wait_for_completion=req.wait_for_completion,
    )
    return {"status": "ok", **res}


@router.post("/projects/{project_id}/stop")
async def api_stop_project_room(project_id: str):
    coord = get_team_room_coordinator()
    coord.stop_project_room(project_id)
    try:
        from core.ask_user_manager import get_ask_user_manager
        get_ask_user_manager().cancel_scope(scope="team_room", project_id=project_id)
    except Exception:
        pass
    return {"status": "ok", "stopped": True}


@router.get("/media")
async def api_serve_shared_media(path: str = Query(..., description="Verified local artifact path")):
    """Stream local shared media/files safely for inline video/image cards inside Team Rooms."""
    target = Path(path).expanduser().resolve()
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Media file not found.")
    allowed_roots = [
        get_sam_workspace_dir().resolve(),
        (Path.home() / ".sam").resolve(),
    ]
    if not any(str(target).startswith(str(r) + "/") or str(target) == str(r) for r in allowed_roots):
        raise HTTPException(status_code=403, detail="Access restricted to SAM workspace and ~/.sam artifacts.")
    mime, _ = mimetypes.guess_type(str(target))
    return FileResponse(str(target), media_type=mime or "application/octet-stream", filename=target.name)


@router.get("/{handle}")
async def api_get_subagent(handle: str):
    reg = get_subagent_registry()
    tpl = reg.get_subagent(handle)
    if not tpl:
        raise HTTPException(status_code=404, detail=f"Subagent '{handle}' not found.")
    mem_dir = reg.memory_dir_for(tpl.handle)
    episodic = EpisodicMemory(db_dir=str(mem_dir))
    skills = SkillMemory(db_dir=str(mem_dir)).get_history(limit=25)
    episodes = episodic.get_history(limit=25)
    return {
        "status": "ok",
        "subagent": tpl.model_dump(),
        "skills": skills,
        "episodes": episodes,
        "memory_stats": episodic.get_stats(),
        "memory_scopes": episodic.list_scopes(),
        "datasets": list_subagent_datasets(mem_dir),
    }


@router.get("/{handle}/memory")
async def api_get_subagent_memory(handle: str, scope: Optional[str] = Query(default=None)):
    reg = get_subagent_registry()
    tpl = reg.get_subagent(handle)
    if not tpl:
        raise HTTPException(status_code=404, detail=f"Subagent '{handle}' not found.")
    mem_dir = reg.memory_dir_for(tpl.handle)
    ep = EpisodicMemory(db_dir=str(mem_dir))
    return {
        "status": "ok",
        "stats": ep.get_stats(),
        "scopes": ep.list_scopes(),
        "datasets": list_subagent_datasets(mem_dir),
        "episodes": ep.get_history(limit=50, scope=scope),
        "recent_chats": ep.get_recent_chat_history(limit=30, scope=scope) if scope else [],
    }


@router.post("/{handle}/memory/ingest-text")
async def api_ingest_subagent_memory_text(handle: str, req: SubagentMemoryTextIngestRequest):
    reg = get_subagent_registry()
    tpl = reg.get_subagent(handle)
    if not tpl:
        raise HTTPException(status_code=404, detail=f"Subagent '{handle}' not found.")
    if tpl.memory_profile.memory_locked:
        raise HTTPException(status_code=423, detail=f"HippoGraph memory is locked for @{tpl.handle}. Unlock memory first.")
    mem_dir = reg.memory_dir_for(tpl.handle)
    try:
        res = await asyncio.to_thread(
            ingest_subagent_dataset,
            mem_dir=mem_dir,
            raw_text=req.raw_text,
            file_path=req.file_path or None,
            filename=req.filename or "dataset.txt",
            dataset_name=req.dataset_name,
            replace_knowledge=req.replace_knowledge,
        )
        return {"status": "ok", **res}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{handle}/memory/ingest-file")
async def api_ingest_subagent_memory_file(
    handle: str,
    file: UploadFile = File(...),
    dataset_name: str = Form(default=""),
    replace_knowledge: bool = Form(default=False),
):
    reg = get_subagent_registry()
    tpl = reg.get_subagent(handle)
    if not tpl:
        raise HTTPException(status_code=404, detail=f"Subagent '{handle}' not found.")
    if tpl.memory_profile.memory_locked:
        raise HTTPException(status_code=423, detail=f"HippoGraph memory is locked for @{tpl.handle}. Unlock memory first.")
    raw_bytes = await file.read()
    mem_dir = reg.memory_dir_for(tpl.handle)
    try:
        res = await asyncio.to_thread(
            ingest_subagent_dataset,
            mem_dir=mem_dir,
            raw_bytes=raw_bytes,
            filename=file.filename or "dataset.txt",
            dataset_name=dataset_name,
            replace_knowledge=replace_knowledge,
        )
        return {"status": "ok", **res}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{handle}/memory/query")
async def api_query_subagent_memory(handle: str, req: SubagentMemoryQueryRequest):
    reg = get_subagent_registry()
    tpl = reg.get_subagent(handle)
    if not tpl:
        raise HTTPException(status_code=404, detail=f"Subagent '{handle}' not found.")
    mem_dir = reg.memory_dir_for(tpl.handle)
    ep = EpisodicMemory(db_dir=str(mem_dir))
    matches = await asyncio.to_thread(ep.recall, req.query, req.top_k, req.scopes)
    return {"status": "ok", "matches": matches, "stats": ep.get_stats()}


@router.delete("/{handle}/memory/scope")
async def api_clear_subagent_memory_scope(handle: str, scope: str = Query(...)):
    reg = get_subagent_registry()
    tpl = reg.get_subagent(handle)
    if not tpl:
        raise HTTPException(status_code=404, detail=f"Subagent '{handle}' not found.")
    if tpl.memory_profile.memory_locked:
        raise HTTPException(status_code=423, detail=f"HippoGraph memory is locked for @{tpl.handle}. Unlock memory first.")
    mem_dir = reg.memory_dir_for(tpl.handle)
    ep = EpisodicMemory(db_dir=str(mem_dir))
    cleared = ep.clear_scope(scope)
    if scope == "knowledge":
        ds_manifest = mem_dir / "datasets.json"
        if ds_manifest.exists():
            ds_manifest.write_text("[]", encoding="utf-8")
    return {"status": "ok", **cleared, "stats": ep.get_stats()}


class SubagentMemoryLockRequest(BaseModel):
    locked: bool


@router.post("/{handle}/memory/lock")
async def api_toggle_subagent_memory_lock(handle: str, req: SubagentMemoryLockRequest):
    reg = get_subagent_registry()
    tpl = reg.get_subagent(handle)
    if not tpl:
        raise HTTPException(status_code=404, detail=f"Subagent '{handle}' not found.")
    tpl.memory_profile.memory_locked = bool(req.locked)
    saved = reg.save_subagent(tpl.model_dump())
    return {
        "status": "ok",
        "memory_locked": saved.memory_profile.memory_locked,
        "subagent": saved.model_dump(),
    }


@router.post("")
async def api_save_subagent(req: SubagentSaveRequest):
    reg = get_subagent_registry()
    saved = reg.save_subagent(req.model_dump())
    val = validate_subagent(saved.handle, save_result=True)
    return {"status": "ok", "subagent": saved.model_dump(), "validation": val}


@router.delete("/{handle}")
async def api_delete_subagent(handle: str):
    reg = get_subagent_registry()
    deleted = reg.delete_subagent(handle)
    return {"status": "ok" if deleted else "not_found", "deleted": deleted}


@router.post("/{handle}/validate")
async def api_validate_subagent(handle: str):
    res = validate_subagent(handle, save_result=True)
    if not res.get("valid") and any("not found" in e.lower() for e in res.get("errors", [])):
        raise HTTPException(status_code=404, detail=res["errors"][0])
    return {"status": "ok", "validation": res}


@router.post("/{handle}/run")
async def api_run_subagent(handle: str, req: RunSubagentRequest):
    rt = get_subagent_runtime()
    res = await rt.run(
        handle=handle,
        task=req.task,
        input_files=req.input_files,
        project_id=req.project_id,
    )
    return {"status": "ok", "result": res}
