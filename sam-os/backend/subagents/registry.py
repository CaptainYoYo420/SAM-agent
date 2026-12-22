from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.workspace import get_sam_workspace_dir
from subagents.models import SubagentTemplate, normalize_handle


def _subagents_root() -> Path:
    root = Path.home() / ".sam" / "subagents"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _previews_file() -> Path:
    p = Path.home() / ".sam" / "context_data" / "subagent_previews.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _builtin_seed_templates() -> List[Dict[str, Any]]:
    """Seed built-in specialist templates: @api_devtools and @automation_builder."""
    ws_base = get_sam_workspace_dir("subagents")
    return [
        {
            "handle": "api_devtools",
            "name": "API & DevTools Specialist",
            "role": "Inspects live browser DOM/network requests, records flows, tests authenticated APIs, and harvests Chrome sessions into Auth Vault.",
            "status": "active",
            "is_builtin": True,
            "system_prompt": (
                "You are @api_devtools, SAM's browser DevTools, DOM inspection, HTTP reverse-engineering, and Auth Vault specialist.\n"
                "Inspect live Chrome requests (`get_api_requests`, `get_api_request_details`), DOM selectors (`scan_dom_elements`, `get_inspect_element`), "
                "and capture authenticated tokens cleanly into Auth Vault (`capture_auth_profile`, `save_auth_profile`) before handing verified specs to @sam or peer agents."
            ),
            "playbook_md": (
                "# API & DevTools Playbook\n\n"
                "## Core Workflow\n"
                "1. Capture network calls with `get_api_requests` and inspect full headers/payloads with `get_api_request_details`.\n"
                "2. Replay requests cleanly with `send_api_request` before reporting endpoints as working.\n"
                "3. Store login URLs and captured tokens/cookies using `capture_auth_profile` or `save_auth_profile` so downstream nodes stay authenticated.\n"
                "4. Pin exact verified CSS selectors, endpoint URLs, and auth_profile IDs in your scoped `notepad` and output summary.\n"
            ),
            "workspace_dir": str(ws_base / "api_devtools"),
            "terminal": {
                "enabled": True,
                "cwd": str(ws_base / "api_devtools"),
                "mode": "scoped",
                "allowed_commands": ["python3", "curl", "jq"],
                "cli_notes": "Use curl/jq strictly for schema verification inside workspace; prefer send_api_request for browser session auth.",
            },
            "allowed_tools": [
                "read_file",
                "write_code",
                "grap_text",
                "explore_folder",
                "find_file",
                "notepad",
                "save_skill",
                "save_memory",
                "get_memories",
                "research",
                "get_tab_info",
                "navigate_tab",
                "get_page_context",
                "execute_dom_action",
                "scroll_page",
                "get_inspect_element",
                "run_console_script",
                "get_console_logs",
                "scan_dom_elements",
                "get_dom_element",
                "get_api_requests",
                "get_api_request_details",
                "send_api_request",
                "start_browser_recording",
                "stop_browser_recording",
                "capture_auth_profile",
                "save_auth_profile",
                "list_auth_profiles",
            ],
            "allowed_nodes": [],
            "execution_policy": {
                "uses_chrome": True,
                "uses_desktop": False,
                "max_steps": 24,
                "allow_self_learning": True,
                "can_mention_agents": ["*"],
            },
        },
        {
            "handle": "automation_builder",
            "name": "Automation & Samscript Builder",
            "role": "Designs M-samscripts and Auto-samscripts, validates node inputs/outputs and DAG edges, tests nodes, and exports automation apps (Main SAM owns node/tool creation).",
            "status": "active",
            "is_builtin": True,
            "system_prompt": (
                "You are @automation_builder, SAM's Samscript workflow architect and Node Input/Output validator.\n"
                "CRITICAL BOUNDARY: You assemble M-samscripts and Auto-samscripts (`save_samscript`, `get_samscript`, `list_samscripts`), "
                "validate node inputs/outputs & edge compatibility (`validate_samscript`, `list_node_addons`, `test_node_addon`), and package workflows (`export_automation_app`).\n"
                "You NEVER create or modify node addons directly—if a required node addon is missing, clearly tell @sam exactly which node `kind`, inputs, outputs, and group need to be created first."
            ),
            "playbook_md": (
                "# Automation Builder Playbook\n\n"
                "## Responsibilities\n"
                "- Inspect available node manifests with `list_node_addons`.\n"
                "- Test individual node inputs/outputs cleanly with `test_node_addon` before assembling a graph.\n"
                "- Build M-samscript (`start -> ... -> end`) or Auto-samscript workflows via `save_samscript`.\n"
                "- Always run `validate_samscript` to prove every edge matches declared `ports`, every `[variable]` exists, and outputs chain cleanly.\n"
                "- Never invent custom Python nodes yourself—escalate missing nodes to `@sam`.\n"
            ),
            "workspace_dir": str(ws_base / "automation_builder"),
            "terminal": {
                "enabled": False,
                "cwd": str(ws_base / "automation_builder"),
                "mode": "none",
                "allowed_commands": ["python3"],
                "cli_notes": "Terminal disabled by default; uses native node testing and Samscript validation tools.",
            },
            "allowed_tools": [
                "read_file",
                "explore_folder",
                "find_file",
                "notepad",
                "save_skill",
                "save_memory",
                "get_memories",
                "list_node_addons",
                "test_node_addon",
                "list_samscripts",
                "get_samscript",
                "save_samscript",
                "validate_samscript",
                "export_automation_app",
                "search_automations",
            ],
            "allowed_nodes": [],
            "execution_policy": {
                "uses_chrome": False,
                "uses_desktop": False,
                "max_steps": 24,
                "allow_self_learning": True,
                "can_mention_agents": ["*"],
            },
        },
    ]


class SubagentRegistry:
    """Stores declarative agent.json + subagent.md templates and editable chat preview drafts."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._seeded_home: str = ""

    def ensure_seeded(self) -> None:
        root = _subagents_root()
        if self._seeded_home == str(root):
            return
        with self._lock:
            for item in _builtin_seed_templates():
                handle = normalize_handle(item["handle"])
                agent_dir = root / handle
                agent_json = agent_dir / "agent.json"
                if not agent_json.exists():
                    tpl = SubagentTemplate.model_validate(item)
                    self._write_template_files(tpl)
            self._seeded_home = str(root)

    def _write_template_files(self, tpl: SubagentTemplate) -> SubagentTemplate:
        root = _subagents_root()
        handle = normalize_handle(tpl.handle)
        tpl.handle = handle
        agent_dir = root / handle
        mem_dir = agent_dir / "memory"
        mem_dir.mkdir(parents=True, exist_ok=True)

        if not tpl.workspace_dir:
            tpl.workspace_dir = str(get_sam_workspace_dir("subagents") / handle)
        Path(tpl.workspace_dir).mkdir(parents=True, exist_ok=True)
        if not tpl.terminal.cwd:
            tpl.terminal.cwd = tpl.workspace_dir

        tpl.playbook_file = "subagent.md"
        playbook_path = agent_dir / tpl.playbook_file
        playbook_path.write_text(tpl.playbook_md or "", encoding="utf-8")

        # Keep agent.json authoritative while also keeping playbook inline snapshot
        payload = tpl.model_dump()
        (agent_dir / "agent.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return tpl

    def _read_template_from_dir(self, agent_dir: Path) -> Optional[SubagentTemplate]:
        cfg_file = agent_dir / "agent.json"
        if not cfg_file.exists():
            return None
        try:
            raw = json.loads(cfg_file.read_text(encoding="utf-8"))
            md_file = agent_dir / str(raw.get("playbook_file") or "subagent.md")
            if md_file.exists():
                raw["playbook_md"] = md_file.read_text(encoding="utf-8")
            return SubagentTemplate.model_validate(raw)
        except Exception:
            return None

    def list_subagents(self) -> List[SubagentTemplate]:
        self.ensure_seeded()
        root = _subagents_root()
        out: List[SubagentTemplate] = []
        for d in sorted(root.iterdir()):
            if not d.is_dir() or d.name.startswith("."):
                continue
            tpl = self._read_template_from_dir(d)
            if tpl:
                out.append(tpl)
        out.sort(key=lambda t: (0 if t.is_builtin else 1, t.name.lower()))
        return out

    def get_subagent(self, handle: str) -> Optional[SubagentTemplate]:
        self.ensure_seeded()
        clean = normalize_handle(handle)
        return self._read_template_from_dir(_subagents_root() / clean)

    def save_subagent(self, data: Dict[str, Any] | SubagentTemplate) -> SubagentTemplate:
        self.ensure_seeded()
        with self._lock:
            now = time.time()
            raw = data.model_dump() if isinstance(data, SubagentTemplate) else dict(data)
            handle = normalize_handle(raw.get("handle") or raw.get("name") or "subagent")
            existing = self.get_subagent(handle)
            raw["handle"] = handle
            if existing:
                raw.setdefault("created_at", existing.created_at)
                raw["version"] = int(raw.get("version") or existing.version) + 1
                raw["is_builtin"] = existing.is_builtin or bool(raw.get("is_builtin", False))
            else:
                raw.setdefault("created_at", now)
                raw.setdefault("version", 1)
            raw["updated_at"] = now
            tpl = SubagentTemplate.model_validate(raw)
            saved = self._write_template_files(tpl)
            self._emit_event("subagents_updated", {"handle": saved.handle, "subagent": saved.model_dump()})
            return saved

    def delete_subagent(self, handle: str) -> bool:
        clean = normalize_handle(handle)
        with self._lock:
            agent_dir = _subagents_root() / clean
            if not agent_dir.exists():
                return False
            shutil.rmtree(agent_dir, ignore_errors=True)
            self._emit_event("subagents_updated", {"deleted_handle": clean})
            return True

    def memory_dir_for(self, handle: str) -> Path:
        clean = normalize_handle(handle)
        d = _subagents_root() / clean / "memory"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def build_roster_directory(self, member_handles: Optional[List[str]] = None) -> str:
        """
        Return a clean roster listing Main SAM (@sam) plus ALL active specialist subagents'
        names, handles, roles, and capabilities so every agent knows every teammate on the team.
        """
        lines = [
            (
                "- `@sam` (Main SAM — Team Leader, Builder & Asset Provider): "
                "Coordinates Dev's goals, supplies or downloads missing prerequisite media/files "
                "into the room shared folder when a specialist lacks input assets, creates/updates "
                "Node Addons, installs CLI dependencies, and resolves blockers."
            ),
        ]
        all_agents = self.list_subagents()
        preferred_set = {normalize_handle(h) for h in member_handles} if member_handles else set()
        for ag in all_agents:
            if ag.status == "paused" and ag.handle not in preferred_set:
                continue
            nodes_summary = ", ".join(ag.allowed_nodes[:6]) if ag.allowed_nodes else "no bound Samscript nodes"
            tools_summary = ", ".join(ag.allowed_tools[:5]) if ag.allowed_tools else "read/workspace tools"
            room_tag = " [room member]" if preferred_set and ag.handle in preferred_set else ""
            lines.append(
                f"- `@{ag.handle}` ({ag.name} [{ag.status}]{room_tag}): "
                f"{ag.role or 'Specialist subagent'} | nodes: {nodes_summary} | tools: {tools_summary}"
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Editable Subagent Preview Drafts (Chat Preview Card flow)
    # ------------------------------------------------------------------
    def _load_previews(self) -> Dict[str, Any]:
        p = _previews_file()
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("drafts"), dict):
                    return data
            except Exception:
                pass
        return {"active_draft_id": "", "drafts": {}}

    def _save_previews(self, data: Dict[str, Any]) -> None:
        p = _previews_file()
        p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def save_preview_draft(
        self,
        template_data: Dict[str, Any],
        draft_id: Optional[str] = None,
        status: str = "pending_review",
    ) -> Dict[str, Any]:
        self.ensure_seeded()
        with self._lock:
            now = time.time()
            tpl_dict = dict(template_data)
            handle = normalize_handle(tpl_dict.get("handle") or tpl_dict.get("name") or "subagent")
            tpl_dict["handle"] = handle
            if not tpl_dict.get("workspace_dir"):
                tpl_dict["workspace_dir"] = str(get_sam_workspace_dir("subagents") / handle)
            tpl = SubagentTemplate.model_validate(tpl_dict)

            data = self._load_previews()
            did = str(draft_id or f"subdraft_{handle}_{uuid.uuid4().hex[:5]}").strip()
            existing = data["drafts"].get(did) or {}
            ver = int(existing.get("version", 0)) + 1
            entry = {
                "draft_id": did,
                "status": status,
                "version": ver,
                "template": tpl.model_dump(),
                "created_at": existing.get("created_at", now),
                "updated_at": now,
            }
            data["drafts"][did] = entry
            data["active_draft_id"] = did if status == "pending_review" else ""
            self._save_previews(data)
            self._emit_event("subagent_preview_updated", {"draft": entry})
            return entry

    def get_active_preview_draft(self, draft_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._load_previews()
            did = (draft_id or data.get("active_draft_id") or "").strip()
            if did and did in data.get("drafts", {}):
                return dict(data["drafts"][did])
            return None

    def approve_preview_draft(self, draft_id: Optional[str] = None, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with self._lock:
            draft = self.get_active_preview_draft(draft_id)
            if not draft:
                raise ValueError("No pending subagent preview draft found.")
            tpl_data = dict(draft["template"])
            if isinstance(overrides, dict):
                tpl_data.update(overrides)
            tpl_data["status"] = "active"
            saved = self.save_subagent(tpl_data)
            data = self._load_previews()
            if draft["draft_id"] in data.get("drafts", {}):
                data["drafts"][draft["draft_id"]]["status"] = "approved"
                data["drafts"][draft["draft_id"]]["template"] = saved.model_dump()
                data["drafts"][draft["draft_id"]]["updated_at"] = time.time()
            if data.get("active_draft_id") == draft["draft_id"]:
                data["active_draft_id"] = ""
            self._save_previews(data)
            self._emit_event(
                "subagent_preview_updated",
                {"draft": data["drafts"].get(draft["draft_id"]), "approved": True, "subagent": saved.model_dump()},
            )
            return saved.model_dump()

    def dismiss_preview_draft(self, draft_id: str) -> bool:
        with self._lock:
            data = self._load_previews()
            if draft_id not in data.get("drafts", {}):
                return False
            data["drafts"][draft_id]["status"] = "dismissed"
            if data.get("active_draft_id") == draft_id:
                data["active_draft_id"] = ""
            self._save_previews(data)
            self._emit_event("subagent_preview_updated", {"draft_id": draft_id, "dismissed": True})
            return True

    @staticmethod
    def _emit_event(event_type: str, payload: Dict[str, Any]) -> None:
        try:
            from core.live_notepad import get_live_event_hub
            get_live_event_hub().emit(event_type, payload)
        except Exception:
            pass


_REGISTRY = SubagentRegistry()


def get_subagent_registry() -> SubagentRegistry:
    _REGISTRY.ensure_seeded()
    return _REGISTRY
