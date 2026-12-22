from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.workspace import get_sam_workspace_dir
from subagents.artifacts import resolve_project_workspace_root
from subagents.models import ArtifactRecord, ProjectSession, TeamMessage, normalize_handle


def _projects_root() -> Path:
    root = Path.home() / ".sam" / "projects"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _index_path() -> Path:
    return _projects_root() / "index.json"


class ProjectManager:
    """Manages multi-agent Team Room projects under ~/.sam/projects/<project_id>/."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _load_index(self) -> Dict[str, Any]:
        p = _index_path()
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("projects"), dict):
                    return data
            except Exception:
                pass
        return {"active_project_id": "", "projects": {}}

    def _save_index(self, data: Dict[str, Any]) -> None:
        p = _index_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def _project_dir(self, project_id: str) -> Path:
        d = _projects_root() / normalize_handle(project_id)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def list_projects(self) -> List[Dict[str, Any]]:
        with self._lock:
            idx = self._load_index()
            items = list(idx.get("projects", {}).values())
            items.sort(key=lambda x: float(x.get("updated_at") or 0), reverse=True)
            return items

    def get_project(self, project_id: str) -> Optional[ProjectSession]:
        clean_id = normalize_handle(project_id)
        pfile = _projects_root() / clean_id / "project.json"
        if not pfile.exists():
            return None
        try:
            raw = json.loads(pfile.read_text(encoding="utf-8"))
            return ProjectSession.model_validate(raw)
        except Exception:
            return None

    def create_or_update_project(
        self,
        title: str,
        description: str = "",
        members: Optional[List[str]] = None,
        project_id: Optional[str] = None,
        max_handoffs: int = 10,
        coordination_mode: Optional[str] = None,
    ) -> ProjectSession:
        with self._lock:
            idx = self._load_index()
            raw_pid = project_id or f"proj_{normalize_handle(title)}_{uuid.uuid4().hex[:5]}"
            clean_id = normalize_handle(raw_pid)
            existing = self.get_project(clean_id)
            now = time.time()

            clean_members: List[str] = []
            for m in members or (existing.members if existing else []):
                nh = normalize_handle(m)
                if nh and nh != "sam" and nh not in clean_members:
                    clean_members.append(nh)

            raw_mode = str(
                coordination_mode
                or (existing.coordination_mode if existing else "coordinator_sam")
            ).strip()
            eff_mode = "direct_peer" if raw_mode == "direct_peer" else "coordinator_sam"

            ws_root = resolve_project_workspace_root(project_id=clean_id)
            proj = ProjectSession(
                project_id=clean_id,
                title=str(title or (existing.title if existing else "Untitled Project")).strip(),
                description=str(description if description != "" else (existing.description if existing else "")).strip(),
                members=clean_members,
                max_handoffs=max(1, min(30, int(max_handoffs))),
                coordination_mode=eff_mode,
                status=(existing.status if existing else "idle"),
                workspace_dir=str(ws_root),
                created_at=(existing.created_at if existing else now),
                updated_at=now,
            )

            pdir = self._project_dir(clean_id)
            (pdir / "project.json").write_text(proj.model_dump_json(indent=2), encoding="utf-8")
            feed_file = pdir / "room_feed.json"
            if not feed_file.exists():
                feed_file.write_text(json.dumps({"messages": [], "artifacts": []}, indent=2), encoding="utf-8")

            idx["projects"][clean_id] = proj.model_dump()
            idx["active_project_id"] = clean_id
            self._save_index(idx)
            return proj

    def ensure_default_project(self) -> ProjectSession:
        with self._lock:
            from subagents.registry import get_subagent_registry

            active_handles = [
                a.handle
                for a in get_subagent_registry().list_subagents()
                if a.status != "paused"
            ]
            projs = self.list_projects()
            if projs:
                loaded = self.get_project(projs[0]["project_id"])
                if loaded:
                    # Keep the default general room synced with all active specialists
                    if loaded.project_id == "proj_general_team" and active_handles:
                        missing = [h for h in active_handles if h not in loaded.members]
                        if missing:
                            loaded = self.create_or_update_project(
                                title=loaded.title,
                                description=loaded.description,
                                members=[*loaded.members, *missing],
                                project_id=loaded.project_id,
                                max_handoffs=loaded.max_handoffs,
                            )
                    return loaded
            return self.create_or_update_project(
                title="General Team Workspace",
                description="Default Multi-Project Team Room for specialist subagent collaboration.",
                members=active_handles or ["api_devtools", "automation_builder"],
                project_id="proj_general_team",
            )

    def set_project_status(self, project_id: str, status: str) -> None:
        clean_id = normalize_handle(project_id)
        with self._lock:
            proj = self.get_project(clean_id)
            if not proj:
                return
            proj.status = status
            proj.updated_at = time.time()
            pdir = self._project_dir(clean_id)
            (pdir / "project.json").write_text(proj.model_dump_json(indent=2), encoding="utf-8")
            idx = self._load_index()
            if clean_id in idx.get("projects", {}):
                idx["projects"][clean_id]["status"] = status
                idx["projects"][clean_id]["updated_at"] = proj.updated_at
                self._save_index(idx)

    def update_project_settings(
        self,
        project_id: str,
        coordination_mode: Optional[str] = None,
        max_handoffs: Optional[int] = None,
    ) -> Optional[ProjectSession]:
        clean_id = normalize_handle(project_id)
        with self._lock:
            proj = self.get_project(clean_id)
            if not proj:
                return None
            if coordination_mode is not None:
                proj.coordination_mode = (
                    "direct_peer" if str(coordination_mode).strip() == "direct_peer" else "coordinator_sam"
                )
            if max_handoffs is not None:
                proj.max_handoffs = max(1, min(30, int(max_handoffs)))
            proj.updated_at = time.time()
            pdir = self._project_dir(clean_id)
            (pdir / "project.json").write_text(proj.model_dump_json(indent=2), encoding="utf-8")
            idx = self._load_index()
            if clean_id in idx.get("projects", {}):
                idx["projects"][clean_id] = proj.model_dump()
                self._save_index(idx)
            return proj

    def delete_project(self, project_id: str) -> bool:
        import shutil

        with self._lock:
            clean_id = normalize_handle(project_id)
            idx = self._load_index()
            existed = clean_id in idx.get("projects", {})
            idx.get("projects", {}).pop(clean_id, None)
            if idx.get("active_project_id") == clean_id:
                rem = list(idx.get("projects", {}).keys())
                idx["active_project_id"] = rem[0] if rem else ""
            self._save_index(idx)
            pdir = _projects_root() / clean_id
            if pdir.exists():
                shutil.rmtree(pdir, ignore_errors=True)
            return existed

    def _load_feed_data(self, project_id: str) -> Dict[str, Any]:
        pdir = self._project_dir(project_id)
        f = pdir / "room_feed.json"
        if f.exists():
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("messages", [])
                    data.setdefault("artifacts", [])
                    return data
            except Exception:
                pass
        return {"messages": [], "artifacts": []}

    def _save_feed_data(self, project_id: str, data: Dict[str, Any]) -> None:
        pdir = self._project_dir(project_id)
        (pdir / "room_feed.json").write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def get_feed(self, project_id: str) -> Dict[str, Any]:
        with self._lock:
            proj = self.get_project(project_id)
            if not proj:
                return {"project": None, "messages": [], "artifacts": []}
            data = self._load_feed_data(proj.project_id)
            return {
                "project": proj.model_dump(),
                "messages": data.get("messages", []),
                "artifacts": data.get("artifacts", []),
            }

    def append_message(self, project_id: str, msg: TeamMessage) -> TeamMessage:
        with self._lock:
            proj = self.get_project(project_id)
            if not proj:
                proj = self.create_or_update_project(title=project_id, project_id=project_id)
            data = self._load_feed_data(proj.project_id)
            msgs: List[Dict[str, Any]] = data.get("messages", [])
            msgs.append(msg.model_dump())
            data["messages"] = msgs[-250:]

            arts: List[Dict[str, Any]] = data.get("artifacts", [])
            existing_paths = {a.get("path"): idx for idx, a in enumerate(arts) if isinstance(a, dict)}
            for a in msg.artifacts:
                a_dict = a.model_dump()
                a_dict["project_id"] = proj.project_id
                if a.path in existing_paths:
                    arts[existing_paths[a.path]] = a_dict
                else:
                    arts.append(a_dict)
            data["artifacts"] = arts[-200:]
            self._save_feed_data(proj.project_id, data)

            # Update timestamp in index
            idx = self._load_index()
            if proj.project_id in idx.get("projects", {}):
                idx["projects"][proj.project_id]["updated_at"] = time.time()
                self._save_index(idx)

            try:
                from core.live_notepad import get_live_event_hub
                get_live_event_hub().emit(
                    "team_room_message",
                    {"project_id": proj.project_id, "message": msg.model_dump()},
                )
            except Exception:
                pass
            return msg

    def record_artifact(self, project_id: str, artifact: ArtifactRecord) -> ArtifactRecord:
        with self._lock:
            data = self._load_feed_data(project_id)
            arts = data.get("artifacts", [])
            a_dict = artifact.model_dump()
            a_dict["project_id"] = normalize_handle(project_id)
            arts = [a for a in arts if a.get("path") != artifact.path]
            arts.append(a_dict)
            data["artifacts"] = arts[-200:]
            self._save_feed_data(project_id, data)
            return artifact

    def get_agent_state_dir(
        self,
        handle: str,
        project_id: Optional[str] = None,
        chat_id: Optional[str] = None,
    ) -> Path:
        clean_h = normalize_handle(handle)
        if project_id and str(project_id).strip():
            d = self._project_dir(project_id) / "agents" / clean_h
        else:
            cid = str(chat_id or "").strip()
            if not cid:
                try:
                    from core.chat_sessions import get_active_chat_id
                    cid = get_active_chat_id()
                except Exception:
                    cid = "chat_default"
            d = Path.home() / ".sam" / "chats" / normalize_handle(cid) / "subagent_state" / clean_h
        d.mkdir(parents=True, exist_ok=True)
        return d


_PROJECT_MGR = ProjectManager()


def get_project_manager() -> ProjectManager:
    return _PROJECT_MGR
