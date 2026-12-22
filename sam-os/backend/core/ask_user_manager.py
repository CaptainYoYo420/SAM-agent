"""In-app interactive Ask-User prompt manager replacing OS popups.

Supports single and multi-question prompts routed cleanly to either:
- Main SAM Chat (`scope="main_chat"`)
- Multi-Agent Collaboration Room (`scope="team_room"`, `project_id=...`)
via LiveEventHub SSE + REST response submission.
"""

from __future__ import annotations

import contextvars
import json
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

_ASK_CONTEXT: contextvars.ContextVar[Optional[Dict[str, str]]] = contextvars.ContextVar(
    "sam_ask_user_context", default=None
)


def set_ask_user_context(
    scope: str = "main_chat",
    project_id: str = "",
    agent_handle: str = "",
    agent_name: str = "",
) -> contextvars.Token[Optional[Dict[str, str]]]:
    """Bind caller scope for nested `ask_user` invocations inside subagents or rooms."""
    clean_scope = "team_room" if (scope == "team_room" or str(project_id or "").strip()) else "main_chat"
    return _ASK_CONTEXT.set({
        "scope": clean_scope,
        "project_id": str(project_id or "").strip(),
        "agent_handle": str(agent_handle or "").strip(),
        "agent_name": str(agent_name or "").strip(),
    })


def reset_ask_user_context(token: contextvars.Token[Optional[Dict[str, str]]]) -> None:
    """Restore previous `ask_user` execution scope."""
    _ASK_CONTEXT.reset(token)


def get_ask_user_context() -> Dict[str, str]:
    ctx = _ASK_CONTEXT.get()
    if isinstance(ctx, dict):
        return dict(ctx)
    return {
        "scope": "main_chat",
        "project_id": "",
        "agent_handle": "",
        "agent_name": "",
    }


def _parse_options_list(raw_opts: Any) -> List[str]:
    if not raw_opts:
        return []
    if isinstance(raw_opts, list):
        return [str(o).strip().strip("'\"") for o in raw_opts if str(o).strip()]
    raw_str = str(raw_opts).strip()
    if not raw_str:
        return []
    if raw_str.startswith("[") and raw_str.endswith("]"):
        try:
            parsed = json.loads(raw_str)
            if isinstance(parsed, list):
                return [str(o).strip().strip("'\"") for o in parsed if str(o).strip()]
        except Exception:
            pass
    return [p.strip().strip("'\"") for p in raw_str.split(",") if p.strip()]


def normalize_ask_user_questions(args: List[Any]) -> List[Dict[str, Any]]:
    """
    Normalize single-question `[question, options?, multi_select?]` OR multi-question
    `[questions_json]` payloads into a canonical list of question objects.
    """
    if not args:
        return []

    first = args[0]
    parsed_multi: Any = None
    if isinstance(first, list):
        parsed_multi = first
    elif isinstance(first, dict) and isinstance(first.get("questions"), list):
        parsed_multi = first["questions"]
    else:
        s0 = str(first or "").strip()
        if s0.startswith("[") or (s0.startswith("{") and '"questions"' in s0):
            try:
                loaded = json.loads(s0)
                if isinstance(loaded, list):
                    parsed_multi = loaded
                elif isinstance(loaded, dict) and isinstance(loaded.get("questions"), list):
                    parsed_multi = loaded["questions"]
            except Exception:
                parsed_multi = None

    # Also support questions_json passed in tail arg slots (`native_call_to_args_and_display` arg_order)
    if parsed_multi is None:
        for slot in args:
            if isinstance(slot, list) and slot and isinstance(slot[0], dict):
                parsed_multi = slot
                break
            ss = str(slot or "").strip()
            if ss.startswith("[") or (ss.startswith("{") and '"questions"' in ss):
                try:
                    loaded = json.loads(ss)
                    if isinstance(loaded, list) and loaded and isinstance(loaded[0], dict):
                        parsed_multi = loaded
                        break
                    if isinstance(loaded, dict) and isinstance(loaded.get("questions"), list) and loaded["questions"]:
                        parsed_multi = loaded["questions"]
                        break
                except Exception:
                    pass

    out: List[Dict[str, Any]] = []
    if isinstance(parsed_multi, list):
        for idx, item in enumerate(parsed_multi, 1):
            if isinstance(item, dict):
                q_text = str(item.get("question") or item.get("prompt") or item.get("text") or "").strip()
                if not q_text:
                    continue
                opts = _parse_options_list(item.get("options"))
                ms = bool(item.get("multi_select") or item.get("is_multi_select") or False)
                out.append({
                    "id": str(item.get("id") or f"q_{idx}"),
                    "question": q_text,
                    "options": opts,
                    "multi_select": ms,
                })
            elif str(item or "").strip():
                out.append({
                    "id": f"q_{idx}",
                    "question": str(item).strip(),
                    "options": [],
                    "multi_select": False,
                })
        if out:
            return out

    q_text = str(args[0] or "").strip().strip("'\"")
    if not q_text:
        return []
    opts = _parse_options_list(args[1]) if len(args) > 1 else []
    # Support both legacy `[q, opts, multi]` and 4-slot `arg_order` `[q, opts, questions_json, multi]`
    multi_raw = ""
    if len(args) > 3 and str(args[3]).strip():
        multi_raw = str(args[3]).strip().lower()
    elif len(args) > 2 and str(args[2]).strip().lower() in ("true", "false", "1", "0", "yes", "no"):
        multi_raw = str(args[2]).strip().lower()
    multi = multi_raw in ("true", "1", "yes")
    return [
        {
            "id": "q_1",
            "question": q_text,
            "options": opts,
            "multi_select": multi,
        }
    ]


class AskUserSessionManager:
    """Coordinates live inline `ask_user` prompts between backend tools and UI cards."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def _emit_hub_event(event_type: str, payload: Dict[str, Any]) -> None:
        try:
            try:
                from core.live_notepad import get_live_event_hub
            except ImportError:
                from backend.core.live_notepad import get_live_event_hub
            get_live_event_hub().emit(event_type, payload)
        except Exception:
            pass

    @staticmethod
    def _public_snapshot(entry: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "request_id": entry["request_id"],
            "scope": entry["scope"],
            "project_id": entry["project_id"],
            "agent_handle": entry["agent_handle"],
            "agent_name": entry["agent_name"],
            "questions": entry["questions"],
            "status": entry["status"],
            "created_at": entry["created_at"],
            "answers": entry["answers"],
        }

    def list_pending(
        self,
        scope: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            items: List[Dict[str, Any]] = []
            for entry in self._pending.values():
                if entry.get("status") != "pending":
                    continue
                if scope and entry.get("scope") != scope:
                    continue
                if project_id is not None and entry.get("project_id") != project_id:
                    continue
                items.append(self._public_snapshot(entry))
            items.sort(key=lambda x: x["created_at"])
            return items

    def request_input(
        self,
        questions: List[Dict[str, Any]],
        timeout: int = 300,
        cancel_checker: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        if not questions:
            return {"status": "failed", "answers": {}, "summary": "Missing question."}

        ctx = get_ask_user_context()
        req_id = f"ask_{uuid.uuid4().hex[:10]}"
        ev = threading.Event()
        entry: Dict[str, Any] = {
            "request_id": req_id,
            "scope": ctx["scope"],
            "project_id": ctx["project_id"],
            "agent_handle": ctx["agent_handle"],
            "agent_name": ctx["agent_name"],
            "questions": questions,
            "status": "pending",
            "created_at": time.time(),
            "answers": {},
            "_event": ev,
        }
        snap = self._public_snapshot(entry)
        with self._lock:
            self._pending[req_id] = entry

        self._emit_hub_event("ask_user_requested", {"prompt": snap})

        deadline = time.time() + max(5, int(timeout or 300))
        try:
            while time.time() < deadline:
                if ev.wait(timeout=0.25):
                    break
                if cancel_checker and cancel_checker():
                    with self._lock:
                        if entry["status"] == "pending":
                            entry["status"] = "cancelled"
                    self._emit_hub_event(
                        "ask_user_resolved",
                        {"request_id": req_id, "status": "cancelled", "scope": entry["scope"], "project_id": entry["project_id"]},
                    )
                    return {
                        "status": "cancelled",
                        "cancelled": True,
                        "answers": {},
                        "summary": "User prompt was cancelled before submission.",
                    }
        finally:
            with self._lock:
                cur_status = entry["status"]
                cur_answers = dict(entry.get("answers") or {})
                if cur_status == "pending":
                    entry["status"] = "timed_out"
                # Keep resolved records briefly or prune resolved entries
                if cur_status != "pending":
                    self._pending.pop(req_id, None)

        if cur_status == "pending":
            self._pending.pop(req_id, None)
            self._emit_hub_event(
                "ask_user_resolved",
                {"request_id": req_id, "status": "timed_out", "scope": entry["scope"], "project_id": entry["project_id"]},
            )
            return {
                "status": "failed",
                "timed_out": True,
                "answers": {},
                "summary": "Timed out waiting for user response in the inline prompt card.",
            }

        if cur_status == "cancelled":
            return {
                "status": "cancelled",
                "cancelled": True,
                "answers": {},
                "summary": "User skipped/cancelled the prompt without confirming.",
            }

        lines: List[str] = []
        for idx, q in enumerate(questions, 1):
            qid = q["id"]
            ans = cur_answers.get(qid)
            if ans is None and len(questions) == 1:
                ans = cur_answers.get("answer")
            if isinstance(ans, list):
                ans_text = ", ".join(str(a).strip() for a in ans if str(a).strip()) or "(No answer)"
            else:
                ans_text = str(ans or "").strip() or "(No answer)"
            lines.append(f"Q{idx} ({q['question']}): {ans_text}")

        return {
            "status": "success",
            "answers": cur_answers,
            "summary": "\n".join(lines),
        }

    def submit_response(
        self,
        request_id: str,
        answers: Optional[Dict[str, Any]] = None,
        cancelled: bool = False,
    ) -> Dict[str, Any]:
        clean_id = str(request_id or "").strip()
        with self._lock:
            entry = self._pending.get(clean_id)
            if not entry:
                raise KeyError(f"Prompt '{clean_id}' not found or already resolved.")
            entry["answers"] = dict(answers or {}) if not cancelled else {}
            entry["status"] = "cancelled" if cancelled else "answered"
            ev: threading.Event = entry["_event"]
            snap = self._public_snapshot(entry)
            ev.set()

        self._emit_hub_event(
            "ask_user_resolved",
            {
                "request_id": clean_id,
                "status": snap["status"],
                "scope": snap["scope"],
                "project_id": snap["project_id"],
            },
        )
        return snap

    def cancel_scope(self, scope: Optional[str] = None, project_id: Optional[str] = None) -> int:
        cancelled_ids: List[Dict[str, Any]] = []
        with self._lock:
            for req_id, entry in list(self._pending.items()):
                if entry.get("status") != "pending":
                    continue
                if scope and entry.get("scope") != scope:
                    continue
                if project_id is not None and entry.get("project_id") != project_id:
                    continue
                entry["status"] = "cancelled"
                entry["_event"].set()
                cancelled_ids.append({
                    "request_id": req_id,
                    "scope": entry["scope"],
                    "project_id": entry["project_id"],
                })
        for info in cancelled_ids:
            self._emit_hub_event("ask_user_resolved", {"status": "cancelled", **info})
        return len(cancelled_ids)


_ASK_USER_MGR = AskUserSessionManager()


def get_ask_user_manager() -> AskUserSessionManager:
    return _ASK_USER_MGR
