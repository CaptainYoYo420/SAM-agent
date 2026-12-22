from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core.gemini_client import GeminiClient
from subagents.artifacts import publish_artifact
from subagents.models import ArtifactRecord, TeamMessage, normalize_handle
from subagents.projects import get_project_manager
from subagents.registry import get_subagent_registry
from subagents.runtime import get_subagent_runtime

logger = logging.getLogger(__name__)


_MENTION_RE = re.compile(r"@([a-zA-Z0-9_-]{2,40})")


def _parse_supervisor_json(raw_text: str) -> Optional[Dict[str, Any]]:
    txt = str(raw_text or "").strip()
    if not txt:
        return None
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", txt)
    if fenced:
        txt = fenced.group(1).strip()
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else None
    except Exception:
        start = txt.find("{")
        end = txt.rfind("}")
        if start >= 0 and end > start:
            try:
                obj = json.loads(txt[start : end + 1])
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


def _summarize_shared_vault(proj: Any, proj_mgr: Any) -> tuple[List[Dict[str, Any]], str]:
    feed = proj_mgr.get_feed(proj.project_id)
    arts: List[Dict[str, Any]] = []
    seen_paths: set[str] = set()
    for a in feed.get("artifacts") or []:
        if isinstance(a, dict) and a.get("path") and Path(str(a["path"])).exists():
            p_res = str(Path(str(a["path"])).resolve())
            seen_paths.add(p_res)
            arts.append({**a, "path": p_res})

    ws = str(getattr(proj, "workspace_dir", "") or "").strip()
    if ws:
        shared_root = Path(ws) / "shared"
        if shared_root.exists():
            for p in sorted(shared_root.rglob("*")):
                if p.is_file():
                    p_res = str(p.resolve())
                    if p_res not in seen_paths:
                        seen_paths.add(p_res)
                        ext = p.suffix.lower()
                        kind = (
                            "video"
                            if ext in (".mp4", ".mov", ".mkv", ".webm", ".avi")
                            else ("image" if ext in (".png", ".jpg", ".jpeg", ".webp") else ("audio" if ext in (".mp3", ".wav", ".m4a") else "file"))
                        )
                        arts.append({
                            "kind": kind,
                            "filename": p.name,
                            "path": p_res,
                            "size_bytes": p.stat().st_size,
                            "producer": p.parent.name if p.parent != shared_root else "shared",
                        })

    if not arts:
        return [], "(EMPTY — 0 files in shared/)"
    lines = [
        f"- [{a.get('kind', 'file')}] `{a.get('path')}` ({a.get('filename', '')}, {a.get('size_bytes', 0)} bytes, producer=@{a.get('producer', '?')})"
        for a in arts[-40:]
    ]
    return arts, "\n".join(lines)


def extract_mentions(text: str) -> List[str]:
    """Extract ordered unique @handles mentioned in text."""
    seen: set[str] = set()
    ordered: List[str] = []
    for m in _MENTION_RE.findall(str(text or "")):
        h = normalize_handle(m)
        if h and h not in seen:
            seen.add(h)
            ordered.append(h)
    return ordered


class TeamRoomCoordinator:
    """Orchestrates WhatsApp-group-style @mention handoffs across Multi-Project Team Rooms."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cancel_events: Dict[str, asyncio.Event] = {}
        self._active_tasks: Dict[str, asyncio.Task[Any]] = {}
        self._live_room_states: Dict[str, Dict[str, Any]] = {}

    def _emit_room_event(self, event_type: str, payload: Dict[str, Any]) -> None:
        try:
            from core.live_notepad import get_live_event_hub
            get_live_event_hub().emit(event_type, payload)
        except Exception:
            pass

    def get_room_runtime_state(self, project_id: str) -> Dict[str, Any]:
        """Return the current live execution status, thoughts, and steps for a Team Room."""
        pid = normalize_handle(project_id)
        with self._lock:
            st = self._live_room_states.get(pid)
            if not st:
                return {
                    "project_id": pid,
                    "status": "idle",
                    "running_handles": [],
                    "active_agents": {},
                    "message": "",
                }
            return {
                "project_id": pid,
                "status": str(st.get("status") or "idle"),
                "running_handles": list(st.get("running_handles") or []),
                "active_agents": {
                    k: dict(v) for k, v in (st.get("active_agents") or {}).items()
                },
                "message": str(st.get("message") or ""),
                "updated_at": float(st.get("updated_at") or time.time()),
            }

    def _update_live_agent_status(self, project_id: str, payload: Dict[str, Any]) -> None:
        pid = normalize_handle(project_id)
        handle = normalize_handle(payload.get("handle") or "")
        with self._lock:
            room = self._live_room_states.setdefault(
                pid,
                {
                    "project_id": pid,
                    "status": "running",
                    "running_handles": [],
                    "active_agents": {},
                    "message": "",
                    "updated_at": time.time(),
                },
            )
            room["status"] = "running"
            room["message"] = str(payload.get("message") or room.get("message") or "")
            room["updated_at"] = time.time()
            if handle:
                stage = str(payload.get("stage") or "thinking")
                if stage in ("done", "stopped") and handle in room["running_handles"]:
                    room["running_handles"].remove(handle)
                elif stage not in ("done", "stopped") and handle not in room["running_handles"]:
                    room["running_handles"].append(handle)
                room["active_agents"][handle] = dict(payload)
            snapshot = {
                **payload,
                "project_id": pid,
                "project_status": room["status"],
                "running_handles": list(room["running_handles"]),
                "active_agents": {k: dict(v) for k, v in room["active_agents"].items()},
            }
        self._emit_room_event("team_room_status", snapshot)

    def _finish_live_agent(self, project_id: str, handle: str) -> None:
        pid = normalize_handle(project_id)
        clean_h = normalize_handle(handle)
        with self._lock:
            room = self._live_room_states.get(pid)
            if not room:
                return
            if clean_h in room.get("running_handles", []):
                room["running_handles"].remove(clean_h)
            room.get("active_agents", {}).pop(clean_h, None)
            room["updated_at"] = time.time()
            snapshot = {
                "project_id": pid,
                "handle": clean_h,
                "status": "idle" if not room["running_handles"] else "running",
                "stage": "done",
                "project_status": "idle" if not room["running_handles"] else "running",
                "running_handles": list(room["running_handles"]),
                "active_agents": {k: dict(v) for k, v in room["active_agents"].items()},
                "message": f"@{clean_h} posted response.",
            }
        self._emit_room_event("team_room_status", snapshot)

    def _set_room_idle(self, project_id: str, proj_mgr: Any, status: str = "idle", message: str = "Wave finished.") -> None:
        pid = normalize_handle(project_id)
        with self._lock:
            self._live_room_states[pid] = {
                "project_id": pid,
                "status": status,
                "running_handles": [],
                "active_agents": {},
                "message": message,
                "updated_at": time.time(),
            }
        try:
            proj_mgr.set_project_status(pid, "idle" if status == "stopped" else status)
        except Exception:
            pass
        self._emit_room_event(
            "team_room_status",
            {
                "project_id": pid,
                "status": status,
                "stage": status,
                "project_status": status,
                "running_handles": [],
                "active_agents": {},
                "message": message,
            },
        )

    def stop_project_room(self, project_id: str) -> bool:
        pid = normalize_handle(project_id)
        with self._lock:
            ev = self._cancel_events.get(pid)
            if ev:
                ev.set()
            t = self._active_tasks.get(pid)
            if t and not t.done():
                t.cancel()
        self._set_room_idle(pid, get_project_manager(), status="stopped", message="Room execution stopped by Dev.")
        return True

    async def _run_sam_supervisor_step(
        self,
        proj: Any,
        reg: Any,
        proj_mgr: Any,
        user_goal: str,
        last_batch: List[tuple[str, Dict[str, Any], int]],
        retry_counts: Dict[str, int],
        handoffs_executed: int,
        max_handoffs: int,
        cancel_ev: asyncio.Event,
    ) -> Dict[str, Any]:
        """Ask Main SAM (@sam) to inspect verified shared/ artifacts and pick the next specialist cleanly."""
        t0 = time.time()
        self._update_live_agent_status(
            proj.project_id,
            {
                "handle": "sam",
                "name": "Main SAM (Supervisor)",
                "stage": "thinking",
                "message": "Inspecting shared/ deliverables & coordinating next specialist...",
                "thoughts": [],
                "steps": [],
                "status_logs": ["Evaluating subagent outputs and shared/ artifacts"],
                "elapsed_sec": 0.0,
            },
        )
        try:
            _, vault_summary = _summarize_shared_vault(proj, proj_mgr)
            roster_md = reg.build_roster_directory(proj.members or None)
            feed = proj_mgr.get_feed(proj.project_id)
            recent_msgs = "\n".join(
                f"- [{m.get('sender_name', m.get('sender'))} (@{m.get('sender')}) | status={m.get('status')}]: "
                f"{str(m.get('content', ''))[:900]}"
                for m in (feed.get("messages") or [])[-8:]
            )
            batch_notes = "\n".join(
                f"- @{h}: status={r.get('status')}, published_this_turn={len(r.get('output_files') or [])} "
                f"({r.get('output_files') or 'none'})"
                for h, r, _ in last_batch
            ) or "(Initial routing from user message)"

            sys_prompt = (
                "You are Main SAM (`@sam`), the strict Supervisor & Workflow Coordinator of this Multi-Project Team Room.\n"
                "All specialist subagents report ONLY to you. You inspect ACTUAL verified files on disk in `shared/`, "
                "NEVER trust future-tense promises ('will download once done'), and decide who runs next.\n\n"
                "## Strict Routing Rules\n"
                "1. NEVER dispatch `@video_editor` (or any post-production editor) unless actual required source videos/media exist in the Verified Shared Vault list below.\n"
                "2. If a generator (such as `@google_flow_studio`) finished a turn with 0 video/image files published in `shared/`, decide `retry_incomplete` targeting that generator (unless its retry count is >= 2, in which case choose `need_user` and clearly tell Dev what is blocking).\n"
                "3. When breaking a multi-stage request (script -> video generation -> video editing), dispatch ONLY ONE stage at a time so downstream specialists receive real files from earlier stages.\n"
                "4. Respond strictly as valid JSON matching this schema:\n"
                "{\n"
                '  "action": "delegate" | "retry_incomplete" | "complete" | "need_user",\n'
                '  "targets": [{"handle": "<subagent_handle>", "task": "<clear exact task referencing exact verified file paths from shared/>"}],\n'
                '  "message": "<concise Team Room update mentioning @handles being woken or explaining what Dev should do>"\n'
                "}\n"
            )
            user_prompt = (
                f"## Original User Request\n{user_goal}\n\n"
                f"## Verified Shared Vault Files On Disk (`{proj.workspace_dir}/shared/`)\n{vault_summary}\n\n"
                f"## Latest Turn Results\n{batch_notes}\n\n"
                f"## Retry Counts So Far\n{json.dumps(retry_counts)}\n"
                f"Handoffs executed: {handoffs_executed}/{max_handoffs}\n\n"
                f"## Recent Room Thread\n{recent_msgs}\n\n"
                f"## Team Roster\n{roster_md}\n\n"
                "Return ONLY the JSON decision object."
            )

            client = GeminiClient()
            turn_res = await client.generate_turn(
                messages=[{"role": "user", "text": user_prompt}],
                system_instruction=sys_prompt,
                thinking_budget=1024,
                temperature=0.2,
            )
            parsed = _parse_supervisor_json(turn_res.get("text") or "")
            raw_thoughts = str(turn_res.get("thoughts") or "").strip()
            if not parsed:
                err_txt = str(turn_res.get("error") or turn_res.get("text") or "Unable to parse SAM coordinator decision.")
                return {
                    "action": "need_user",
                    "targets": [],
                    "message": f"⚠️ `@sam` Supervisor paused: {err_txt[:600]}",
                    "thoughts": [raw_thoughts] if raw_thoughts else [],
                    "provider": str(turn_res.get("provider") or ""),
                    "model": str(turn_res.get("model") or ""),
                    "duration_sec": round(time.time() - t0, 2),
                }

            action = str(parsed.get("action") or "complete").strip().lower()
            if action not in ("delegate", "retry_incomplete", "complete", "need_user"):
                action = "need_user"
            known_handles = {a.handle for a in reg.list_subagents()}
            valid_targets: List[Dict[str, str]] = []
            for t in parsed.get("targets") or []:
                if not isinstance(t, dict):
                    continue
                th = normalize_handle(str(t.get("handle") or "").lstrip("@"))
                ttask = str(t.get("task") or "").strip()
                if th and th != "sam" and th in known_handles and ttask:
                    valid_targets.append({"handle": th, "task": ttask})

            if action == "retry_incomplete":
                capped = [t for t in valid_targets if retry_counts.get(t["handle"], 0) < 2]
                if not capped:
                    action = "need_user"
                    valid_targets = []
                else:
                    for t in capped:
                        retry_counts[t["handle"]] = retry_counts.get(t["handle"], 0) + 1
                    valid_targets = capped

            msg_txt = str(parsed.get("message") or "").strip()
            if action in ("delegate", "retry_incomplete") and valid_targets:
                for t in valid_targets:
                    if f"@{t['handle']}" not in msg_txt:
                        msg_txt = f"@{t['handle']} {msg_txt}".strip()
            elif not msg_txt:
                msg_txt = "@sam evaluated room deliverables."

            return {
                "action": action,
                "targets": valid_targets,
                "message": msg_txt,
                "thoughts": [raw_thoughts] if raw_thoughts else [],
                "provider": str(turn_res.get("provider") or ""),
                "model": str(turn_res.get("model") or ""),
                "duration_sec": round(time.time() - t0, 2),
            }
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("SAM supervisor step failed in %s", proj.project_id)
            return {
                "action": "need_user",
                "targets": [],
                "message": f"⚠️ `@sam` Supervisor encountered an error: {exc}",
                "thoughts": [],
                "provider": "",
                "model": "",
                "duration_sec": round(time.time() - t0, 2),
            }
        finally:
            self._finish_live_agent(proj.project_id, "sam")

    async def handle_user_message(
        self,
        project_id: str,
        content: str,
        sender: str = "dev",
        sender_name: str = "Dev",
        input_files: Optional[List[str]] = None,
        wait_for_completion: bool = False,
        status_cb: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ) -> Dict[str, Any]:
        """Post a message to the Team Room and wake any @mentioned agents autonomously."""
        proj_mgr = get_project_manager()
        reg = get_subagent_registry()
        proj = proj_mgr.get_project(project_id)
        if not proj:
            proj = proj_mgr.create_or_update_project(title=project_id, project_id=project_id)

        attached_artifacts: List[ArtifactRecord] = []
        for fpath in input_files or []:
            try:
                art = publish_artifact(
                    producer=sender,
                    file_path=fpath,
                    summary="Uploaded to Team Room",
                    project_id=proj.project_id,
                )
                attached_artifacts.append(art)
            except Exception:
                pass

        mentions = extract_mentions(content)
        user_msg = TeamMessage(
            id=f"msg_{uuid.uuid4().hex[:10]}",
            sender=sender,
            sender_name=sender_name,
            role="coordinator" if sender == "sam" else "user",
            content=content,
            mentions=mentions,
            artifacts=attached_artifacts,
            timestamp=time.time(),
        )
        proj_mgr.append_message(proj.project_id, user_msg)

        known_handles = {a.handle for a in reg.list_subagents()}
        targets = [h for h in mentions if h != "sam" and h in known_handles]
        is_sam_mode = str(getattr(proj, "coordination_mode", "coordinator_sam") or "coordinator_sam") == "coordinator_sam"
        sam_explicit = "sam" in mentions and sender != "sam"
        needs_supervisor_first = is_sam_mode and sender != "sam" and (len(targets) > 1 or (sam_explicit and len(targets) == 0))

        if not targets and not needs_supervisor_first:
            return {"status": "posted", "message": user_msg.model_dump(), "woken_agents": []}

        cancel_ev = asyncio.Event()
        with self._lock:
            old_ev = self._cancel_events.get(proj.project_id)
            if old_ev:
                old_ev.set()
            self._cancel_events[proj.project_id] = cancel_ev

        async def _run_handoff_chain() -> List[Dict[str, Any]]:
            runtime = get_subagent_runtime()
            queue: List[tuple[str, str, int]] = [] if needs_supervisor_first else [(h, content, 0) for h in targets]
            results: List[Dict[str, Any]] = []
            max_handoffs = max(1, int(proj.max_handoffs or 10))
            handoffs_executed = 0
            pair_counts: Dict[tuple[str, str], int] = {}
            retry_counts: Dict[str, int] = {}

            proj_mgr.set_project_status(proj.project_id, "running")

            # In Report-to-@sam mode, multi-agent prompts route through @sam first so Stage 1 runs alone cleanly
            if needs_supervisor_first:
                sup_init = await self._run_sam_supervisor_step(
                    proj=proj,
                    reg=reg,
                    proj_mgr=proj_mgr,
                    user_goal=content,
                    last_batch=[],
                    retry_counts=retry_counts,
                    handoffs_executed=handoffs_executed,
                    max_handoffs=max_handoffs,
                    cancel_ev=cancel_ev,
                )
                sup_mentions = extract_mentions(sup_init["message"])
                sup_msg = TeamMessage(
                    id=f"msg_{uuid.uuid4().hex[:10]}",
                    sender="sam",
                    sender_name="Main SAM",
                    role="coordinator",
                    content=sup_init["message"],
                    mentions=sup_mentions,
                    thoughts=sup_init.get("thoughts") or [],
                    provider=sup_init.get("provider") or "",
                    model=sup_init.get("model") or "",
                    duration_sec=sup_init.get("duration_sec"),
                    status="completed",
                    timestamp=time.time(),
                )
                proj_mgr.append_message(proj.project_id, sup_msg)
                for t in sup_init.get("targets") or []:
                    queue.append((t["handle"], t["task"], 0))

            for h, _, _ in queue:
                tpl0 = reg.get_subagent(h)
                self._update_live_agent_status(
                    proj.project_id,
                    {
                        "handle": h,
                        "name": tpl0.name if tpl0 else h,
                        "stage": "thinking",
                        "message": f"Waking @{h}...",
                        "thoughts": [],
                        "steps": [],
                        "status_logs": [f"Queued @{h} in {proj.project_id}"],
                        "elapsed_sec": 0.0,
                    },
                )

            try:
                while queue and handoffs_executed < max_handoffs:
                    if cancel_ev.is_set():
                        break
                    # Run parallel batch at the current wave if multiple agents were mentioned together
                    wave_targets: List[tuple[str, str, int]] = []
                    if len(queue) > 1 and queue[0][2] == queue[1][2]:
                        cur_depth = queue[0][2]
                        while queue and queue[0][2] == cur_depth and handoffs_executed + len(wave_targets) < max_handoffs:
                            wave_targets.append(queue.pop(0))
                    else:
                        wave_targets.append(queue.pop(0))

                    for th, _, _ in wave_targets:
                        tpl_w = reg.get_subagent(th)
                        self._update_live_agent_status(
                            proj.project_id,
                            {
                                "handle": th,
                                "name": tpl_w.name if tpl_w else th,
                                "stage": "thinking",
                                "message": f"@{th} reading room context & shared files...",
                                "thoughts": [],
                                "steps": [],
                                "status_logs": [f"Starting @{th}"],
                                "elapsed_sec": 0.0,
                            },
                        )

                    async def _exec_one(target_h: str, prompt_txt: str, depth: int) -> tuple[str, Dict[str, Any], int]:
                        t_start = time.time()
                        tpl_local = reg.get_subagent(target_h)
                        tpl_name = tpl_local.name if tpl_local else target_h
                        try:
                            feed = proj_mgr.get_feed(proj.project_id)
                            recent = feed.get("messages", [])[-12:]
                            room_ctx = "\n".join(
                                f"[{m.get('sender_name', m.get('sender'))} (@{m.get('sender')})]: {str(m.get('content', ''))[:1200]}"
                                for m in recent
                            )
                            def _forward_status(st: Dict[str, Any]) -> None:
                                self._update_live_agent_status(proj.project_id, st)
                                if status_cb:
                                    try:
                                        status_cb(st)
                                    except Exception:
                                        pass

                            res = await runtime.run(
                                handle=target_h,
                                task=prompt_txt,
                                project_id=proj.project_id,
                                extra_context=room_ctx,
                                member_roster_filter=proj.members or None,
                                coordination_mode=getattr(proj, "coordination_mode", "coordinator_sam"),
                                cancel_event=cancel_ev,
                                status_cb=_forward_status,
                            )
                            return target_h, res, depth
                        except asyncio.CancelledError:
                            raise
                        except Exception as agent_exc:
                            logger.exception("Team Room agent @%s failed in %s", target_h, proj.project_id)
                            return (
                                target_h,
                                {
                                    "status": "failed",
                                    "handle": target_h,
                                    "name": tpl_name,
                                    "summary": f"⚠️ `@{target_h}` hit an unexpected execution error: {agent_exc}",
                                    "output_files": [],
                                    "artifacts": [],
                                    "thoughts": [],
                                    "steps": [],
                                    "status_logs": [f"Unhandled error in @{target_h}: {agent_exc}"],
                                    "provider": "",
                                    "model": "",
                                    "duration_sec": round(time.time() - t_start, 2),
                                    "error": str(agent_exc),
                                },
                                depth,
                            )

                    batch = await asyncio.gather(*(_exec_one(th, pr, dp) for th, pr, dp in wave_targets))
                    seen_next_wave: set[str] = set()

                    for target_h, res, depth in batch:
                        handoffs_executed += 1
                        results.append(res)
                        self._finish_live_agent(proj.project_id, target_h)
                        tpl = reg.get_subagent(target_h)
                        summary_txt = str(res.get("summary") or "").strip() or f"⚠️ `@{target_h}` finished without text output."
                        reply_mentions = extract_mentions(summary_txt)
                        arts = [ArtifactRecord.model_validate(a) for a in (res.get("artifacts") or [])]

                        agent_msg = TeamMessage(
                            id=f"msg_{uuid.uuid4().hex[:10]}",
                            sender=target_h,
                            sender_name=tpl.name if tpl else target_h,
                            role="subagent",
                            content=summary_txt,
                            mentions=reply_mentions,
                            artifacts=arts,
                            thoughts=[str(t) for t in (res.get("thoughts") or []) if str(t).strip()],
                            internal_steps=res.get("steps") or [],
                            status_logs=res.get("status_logs") or [],
                            provider=str(res.get("provider") or ""),
                            model=str(res.get("model") or ""),
                            duration_sec=res.get("duration_sec"),
                            status=str(res.get("status") or "success"),
                            timestamp=time.time(),
                        )
                        proj_mgr.append_message(proj.project_id, agent_msg)

                        # Notify Main SAM / UI when an agent hands back or escalates to @sam
                        if "sam" in reply_mentions:
                            self._emit_room_event(
                                "team_room_handoff_to_sam",
                                {
                                    "project_id": proj.project_id,
                                    "project_title": proj.title,
                                    "from_handle": target_h,
                                    "from_name": tpl.name if tpl else target_h,
                                    "shared_dir": f"{proj.workspace_dir}/shared" if proj.workspace_dir else "",
                                    "summary": summary_txt[:2000],
                                    "artifacts": res.get("artifacts") or [],
                                },
                            )

                        # Enqueue peer @mentions ONLY in direct_peer mode; in coordinator_sam mode @sam routes every next step
                        if not is_sam_mode and not cancel_ev.is_set() and tpl and tpl.execution_policy.can_mention_agents:
                            can_all = "*" in tpl.execution_policy.can_mention_agents
                            allowed_peers = {normalize_handle(p) for p in tpl.execution_policy.can_mention_agents}
                            latest_handles = {a.handle for a in reg.list_subagents()}
                            for pm in reply_mentions:
                                if pm == target_h or pm == "sam" or pm not in latest_handles:
                                    continue
                                if pm in seen_next_wave:
                                    continue
                                if can_all or pm in allowed_peers:
                                    pair_key = (target_h, pm)
                                    if pair_counts.get(pair_key, 0) >= 2:
                                        continue
                                    pair_counts[pair_key] = pair_counts.get(pair_key, 0) + 1
                                    seen_next_wave.add(pm)
                                    handoff_prompt = (
                                        f"[Team Handoff from @{target_h} — Step {depth + 1}/{max_handoffs}]\n"
                                        f"Shared folder: `{proj.workspace_dir}/shared`\n"
                                        f"- Inspect existing shared files first.\n"
                                        f"- Work strictly within your own bound tools/nodes.\n"
                                        f"- If prerequisite media/inputs required for your tools are missing and you cannot generate them, "
                                        f"STOP immediately and reply mentioning `@sam` requesting the missing files in `shared/`.\n\n"
                                        f"Handoff message from @{target_h}:\n{summary_txt}"
                                    )
                                    queue.append((pm, handoff_prompt, depth + 1))

                    # Report-to-@sam Supervisor gate: inspect actual shared/ deliverables and dispatch next wave cleanly
                    if is_sam_mode and not cancel_ev.is_set() and not queue and handoffs_executed < max_handoffs:
                        next_depth = max((dp for _, _, dp in batch), default=0) + 1
                        sup_dec = await self._run_sam_supervisor_step(
                            proj=proj,
                            reg=reg,
                            proj_mgr=proj_mgr,
                            user_goal=content,
                            last_batch=batch,
                            retry_counts=retry_counts,
                            handoffs_executed=handoffs_executed,
                            max_handoffs=max_handoffs,
                            cancel_ev=cancel_ev,
                        )
                        sup_mentions = extract_mentions(sup_dec["message"])
                        sup_msg = TeamMessage(
                            id=f"msg_{uuid.uuid4().hex[:10]}",
                            sender="sam",
                            sender_name="Main SAM",
                            role="coordinator",
                            content=sup_dec["message"],
                            mentions=sup_mentions,
                            thoughts=sup_dec.get("thoughts") or [],
                            provider=sup_dec.get("provider") or "",
                            model=sup_dec.get("model") or "",
                            duration_sec=sup_dec.get("duration_sec"),
                            status="completed",
                            timestamp=time.time(),
                        )
                        proj_mgr.append_message(proj.project_id, sup_msg)

                        if sup_dec["action"] in ("delegate", "retry_incomplete"):
                            for t in sup_dec.get("targets") or []:
                                queue.append((t["handle"], t["task"], next_depth))
                        elif sup_dec["action"] == "need_user":
                            self._emit_room_event(
                                "team_room_handoff_to_sam",
                                {
                                    "project_id": proj.project_id,
                                    "project_title": proj.title,
                                    "from_handle": batch[-1][0] if batch else "sam",
                                    "from_name": "Main SAM Supervisor",
                                    "shared_dir": f"{proj.workspace_dir}/shared" if proj.workspace_dir else "",
                                    "summary": sup_dec["message"][:2000],
                                    "artifacts": [],
                                },
                            )

                return results
            except asyncio.CancelledError:
                cancel_ev.set()
                logger.info("Team Room wave cancelled in %s", proj.project_id)
                return results
            except Exception as chain_exc:
                logger.exception("Team Room handoff chain failed in %s", proj.project_id)
                err_msg = TeamMessage(
                    id=f"msg_{uuid.uuid4().hex[:10]}",
                    sender="system",
                    sender_name="Team Coordinator",
                    role="system",
                    content=f"⚠️ Team handoff error: {chain_exc}",
                    status="failed",
                    timestamp=time.time(),
                )
                proj_mgr.append_message(proj.project_id, err_msg)
                return results
            finally:
                is_current_wave = True
                with self._lock:
                    cur_t = self._active_tasks.get(proj.project_id)
                    if cur_t is asyncio.current_task():
                        self._active_tasks.pop(proj.project_id, None)
                    cur_ev = self._cancel_events.get(proj.project_id)
                    if cur_ev is not None and cur_ev is not cancel_ev:
                        is_current_wave = False
                if is_current_wave:
                    final_state = "stopped" if cancel_ev.is_set() else "idle"
                    self._set_room_idle(
                        proj.project_id,
                        proj_mgr,
                        status=final_state,
                        message="Stopped." if cancel_ev.is_set() else "Wave finished.",
                    )

        initial_woken = ["sam"] if needs_supervisor_first else targets
        if wait_for_completion:
            res_list = await _run_handoff_chain()
            return {"status": "completed", "message": user_msg.model_dump(), "woken_agents": initial_woken, "results": res_list}

        task = asyncio.create_task(_run_handoff_chain())
        with self._lock:
            self._active_tasks[proj.project_id] = task
        return {"status": "running", "message": user_msg.model_dump(), "woken_agents": initial_woken}


_COORDINATOR = TeamRoomCoordinator()


def get_team_room_coordinator() -> TeamRoomCoordinator:
    return _COORDINATOR
