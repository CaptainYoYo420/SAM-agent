"""
Live Notepad, Editable Implementation Plan Manager & Real-Time Live Event Hub for SAM-OS.

Manages:
1. Thread-safe / async LiveEventHub so synchronous tool handlers and async FastAPI
   endpoints can push real-time events (`notepad_updated`, `open_notepad_window`,
   `plan_updated`, `addons_updated`, `workflow_updated`, `listen_and_note_changed`,
   `ui_context_updated`) across Main Chat, Automations Studio, and Live Notepad Window.
2. LiveNotepadManager saving `.md` files automatically to `~/sam_workspace/notes/`
   with line-level editing, Markdown tables, and Mermaid / `sam-chart` graph blocks.
3. ImplementationPlanManager (`save_implementation_plan` & `update_implementation_plan`)
   for creating and iteratively editing implementation plans via voice or UI.
4. Shared UIContextTracker recording what page/workflow/node the user is viewing.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.workspace import get_sam_workspace_dir


# ---------------------------------------------------------------------------
# Thread-safe Real-Time Event Hub
# ---------------------------------------------------------------------------
class LiveEventHub:
    """Broadcasts JSON events from any thread to all subscribed async SSE/WS streams."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: List[Tuple[asyncio.AbstractEventLoop, asyncio.Queue[Dict[str, Any]]]] = []

    def subscribe(self) -> asyncio.Queue[Dict[str, Any]]:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subscribers.append((loop, q))
        return q

    def unsubscribe(self, q: asyncio.Queue[Dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers = [(lp, sub) for (lp, sub) in self._subscribers if sub is not q]

    def emit(self, event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
        event = {
            "type": event_type,
            "timestamp": time.time(),
            **(payload or {}),
        }
        with self._lock:
            subs = list(self._subscribers)
        for loop, q in subs:
            try:
                if loop.is_closed():
                    continue
                if loop.is_running():
                    loop.call_soon_threadsafe(self._safe_put, q, event)
            except Exception:
                pass

    @staticmethod
    def _safe_put(q: asyncio.Queue[Dict[str, Any]], event: Dict[str, Any]) -> None:
        if q.full():
            try:
                q.get_nowait()
            except Exception:
                pass
        try:
            q.put_nowait(event)
        except Exception:
            pass


_EVENT_HUB = LiveEventHub()


def get_live_event_hub() -> LiveEventHub:
    return _EVENT_HUB


# ---------------------------------------------------------------------------
# Shared Active UI Context State
# ---------------------------------------------------------------------------
class UIContextTracker:
    """Tracks what screen, workflow, node, or browser tab Dev is actively inspecting."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: Dict[str, Any] = {
            "page": "chat",
            "section": "chat",
            "workflow_id": "",
            "workflow_name": "",
            "selected_node_id": "",
            "selected_node_kind": "",
            "selected_node_label": "",
            "nodes_summary": [],
            "updated_at": time.time(),
        }

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            for k, v in (patch or {}).items():
                if v is not None:
                    self._state[k] = v
            self._state["updated_at"] = time.time()
            snap = dict(self._state)
        _EVENT_HUB.emit("ui_context_updated", {"ui_context": snap})
        return snap

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._state)


_UI_CONTEXT = UIContextTracker()


def get_ui_context_tracker() -> UIContextTracker:
    return _UI_CONTEXT


# ---------------------------------------------------------------------------
# Live Notepad Manager (Auto-saved to ~/sam_workspace/notes/)
# ---------------------------------------------------------------------------
def _slugify(name: str, fallback: str = "live_notes") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_\-\s]", "", (name or "").strip())
    cleaned = re.sub(r"[\s\-]+", "_", cleaned).strip("_").lower()
    return (cleaned or fallback)[:64]


def _normalize_note_filename(file_name: Optional[str], title: Optional[str] = None) -> str:
    raw = (file_name or "").strip()
    if raw:
        # Strip directory traversal, preserve .md/.txt/.html/.htm or default to .md
        base = Path(raw).name
        if not base.lower().endswith((".md", ".txt", ".html", ".htm")):
            base = f"{_slugify(base)}.md"
        return base
    date_prefix = datetime.now().strftime("%Y-%m-%d")
    slug = _slugify(title or "live_session", fallback="live_session")
    return f"{date_prefix}_{slug}.md"


class LiveNotepadManager:
    """Manages Markdown notes in ~/sam_workspace/notes/ with real-time UI sync."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state_file = Path.home() / ".sam" / "context_data" / "live_notepad_state.json"
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        self._notes_dir = get_sam_workspace_dir("notes")
        self._active_file: str = ""
        self._listen_and_note: bool = False
        self._last_edited_lines: List[int] = []
        self._load_meta()

    @property
    def notes_dir(self) -> Path:
        self._notes_dir.mkdir(parents=True, exist_ok=True)
        return self._notes_dir

    def _load_meta(self) -> None:
        if self._state_file.exists():
            try:
                data = json.loads(self._state_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._active_file = str(data.get("active_file", "") or "")
                    self._listen_and_note = bool(data.get("listen_and_note", False))
            except Exception:
                pass
        if not self._active_file:
            self._active_file = _normalize_note_filename(None, "live_notes")

    def _save_meta(self) -> None:
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            self._state_file.write_text(
                json.dumps(
                    {
                        "active_file": self._active_file,
                        "listen_and_note": self._listen_and_note,
                        "updated_at": time.time(),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _resolve_note_path(self, file_name: Optional[str] = None, title: Optional[str] = None) -> Path:
        if file_name and str(file_name).strip():
            fname = _normalize_note_filename(str(file_name), title)
            self._active_file = fname
        elif not self._active_file:
            fname = _normalize_note_filename(None, title or "live_notes")
            self._active_file = fname
        target = (self.notes_dir / self._active_file).resolve()
        # Keep strictly inside notes_dir
        if self.notes_dir.resolve() not in target.parents and target != self.notes_dir.resolve():
            target = (self.notes_dir / _normalize_note_filename(self._active_file)).resolve()
        return target

    def _ensure_file_exists(self, path: Path, title: Optional[str] = None) -> str:
        if not path.exists():
            heading = (title or path.stem.replace("_", " ").title()).strip()
            if path.suffix.lower() in (".html", ".htm"):
                initial = (
                    "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n"
                    f"  <meta charset=\"utf-8\" />\n  <title>{heading}</title>\n"
                    "  <style>body{font-family:system-ui,sans-serif;padding:24px;background:#0f172a;color:#e2e8f0;}</style>\n"
                    "</head>\n<body>\n"
                    f"  <h1>{heading}</h1>\n  <p>Live HTML Design Canvas ready.</p>\n"
                    "</body>\n</html>\n"
                )
            else:
                initial = f"# {heading}\n\n"
            path.write_text(initial, encoding="utf-8")
            return initial
        return path.read_text(encoding="utf-8")

    def _write_note(self, path: Path, content: str, edited_lines: Optional[List[int]] = None, open_window: bool = False) -> Dict[str, Any]:
        normalized = content if content.endswith("\n") or content == "" else content + "\n"
        path.write_text(normalized, encoding="utf-8")
        self._active_file = path.name
        self._last_edited_lines = list(edited_lines or [])
        self._save_meta()
        snap = self._snapshot_unlocked(path)
        _EVENT_HUB.emit("notepad_updated", {"notepad": snap})
        if open_window:
            _EVENT_HUB.emit("open_notepad_window", {"notepad": snap})
        return snap

    def _snapshot_unlocked(self, path: Optional[Path] = None) -> Dict[str, Any]:
        target = path or self._resolve_note_path()
        content = self._ensure_file_exists(target)
        lines = content.splitlines()
        return {
            "active_file": target.name,
            "active_path": str(target),
            "notes_dir": str(self.notes_dir),
            "content": content,
            "lines": lines,
            "line_count": len(lines),
            "listen_and_note": self._listen_and_note,
            "last_edited_lines": list(self._last_edited_lines),
            "updated_at": time.time(),
            "notes": self._list_notes_unlocked(),
        }

    def _list_notes_unlocked(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        try:
            files = sorted(
                [p for p in self.notes_dir.iterdir() if p.is_file() and p.suffix.lower() in (".md", ".txt", ".html", ".htm")],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for p in files[:50]:
                st = p.stat()
                preview = ""
                try:
                    for ln in p.read_text(encoding="utf-8").splitlines():
                        stripped = ln.strip().lstrip("#").strip()
                        if stripped:
                            preview = stripped[:80]
                            break
                except Exception:
                    pass
                items.append({
                    "file_name": p.name,
                    "path": str(p),
                    "size": st.st_size,
                    "updated_at": st.st_mtime,
                    "preview": preview,
                })
        except Exception:
            pass
        return items

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return self._snapshot_unlocked()

    def list_notes(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._list_notes_unlocked()

    def open_note(self, file_name: Optional[str] = None, title: Optional[str] = None, listen_and_note: Optional[bool] = None) -> Dict[str, Any]:
        with self._lock:
            if listen_and_note is not None:
                self._listen_and_note = bool(listen_and_note)
            path = self._resolve_note_path(file_name=file_name, title=title)
            content = self._ensure_file_exists(path, title=title)
            if title and not path.read_text(encoding="utf-8").strip():
                content = f"# {title.strip()}\n\n"
                path.write_text(content, encoding="utf-8")
            self._save_meta()
            snap = self._snapshot_unlocked(path)
            _EVENT_HUB.emit("notepad_updated", {"notepad": snap})
            _EVENT_HUB.emit("open_notepad_window", {"notepad": snap})
            if listen_and_note is not None:
                _EVENT_HUB.emit("listen_and_note_changed", {"listen_and_note": self._listen_and_note})
            return snap

    def load_note(self, file_name: str) -> Dict[str, Any]:
        with self._lock:
            path = self._resolve_note_path(file_name=file_name)
            self._ensure_file_exists(path)
            self._last_edited_lines = []
            self._save_meta()
            snap = self._snapshot_unlocked(path)
            _EVENT_HUB.emit("notepad_updated", {"notepad": snap})
            return snap

    def set_listen_and_note(self, enabled: bool, file_name: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            self._listen_and_note = bool(enabled)
            path = self._resolve_note_path(file_name=file_name)
            self._ensure_file_exists(path)
            self._save_meta()
            snap = self._snapshot_unlocked(path)
            _EVENT_HUB.emit("listen_and_note_changed", {"listen_and_note": self._listen_and_note})
            _EVENT_HUB.emit("notepad_updated", {"notepad": snap})
            if self._listen_and_note:
                _EVENT_HUB.emit("open_notepad_window", {"notepad": snap})
            return snap

    def append_text(self, content: str, file_name: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            path = self._resolve_note_path(file_name=file_name)
            existing = self._ensure_file_exists(path)
            block = str(content or "").rstrip()
            # Never append plain Markdown bullets after </html> on an .html/.htm file!
            if path.suffix.lower() in (".html", ".htm") and existing.strip():
                stripped_b = block.lstrip().lower()
                is_html_snippet = stripped_b.startswith("<") or "<!doctype" in stripped_b
                import html as _html_esc
                import re as _re
                safe_insert = (
                    block
                    if is_html_snippet
                    else (
                        '<div class="sam-note-entry" style="margin:10px 0;padding:8px 12px;'
                        'border-left:3px solid #06b6d4;background:#f8fafc;color:#0f172a;'
                        'white-space:pre-wrap;font-family:system-ui,sans-serif;">'
                        + _html_esc.escape(block)
                        + "</div>"
                    )
                )
                if _re.search(r"</body\s*>", existing, _re.IGNORECASE):
                    next_content = _re.sub(
                        r"</body\s*>",
                        f"{safe_insert}\n</body>",
                        existing,
                        count=1,
                        flags=_re.IGNORECASE,
                    )
                elif _re.search(r"</html\s*>", existing, _re.IGNORECASE):
                    next_content = _re.sub(
                        r"</html\s*>",
                        f"{safe_insert}\n</html>",
                        existing,
                        count=1,
                        flags=_re.IGNORECASE,
                    )
                else:
                    next_content = existing.rstrip() + "\n" + safe_insert + "\n"
                end_line = len(next_content.splitlines())
                return self._write_note(path, next_content, edited_lines=[max(1, end_line - 1)])

            start_line = len(existing.splitlines()) + 1
            if existing.strip():
                next_content = existing.rstrip() + "\n" + block + "\n"
            else:
                next_content = block + "\n"
            end_line = len(next_content.splitlines())
            edited = list(range(start_line, max(start_line, end_line) + 1))
            return self._write_note(path, next_content, edited_lines=edited)

    def replace_line(self, line_number: int, content: str, file_name: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            path = self._resolve_note_path(file_name=file_name)
            existing = self._ensure_file_exists(path)
            lines = existing.splitlines()
            idx = max(1, int(line_number)) - 1
            while len(lines) <= idx:
                lines.append("")
            new_lines = str(content or "").splitlines() or [""]
            lines[idx : idx + 1] = new_lines
            edited = list(range(idx + 1, idx + 1 + len(new_lines)))
            return self._write_note(path, "\n".join(lines) + "\n", edited_lines=edited)

    def edit_lines(self, start_line: int, end_line: Optional[int], content: str, file_name: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            path = self._resolve_note_path(file_name=file_name)
            existing = self._ensure_file_exists(path)
            lines = existing.splitlines()
            s_idx = max(1, int(start_line)) - 1
            e_idx = max(s_idx + 1, int(end_line if end_line is not None else start_line))
            while len(lines) < s_idx:
                lines.append("")
            new_lines = str(content or "").splitlines()
            lines[s_idx:e_idx] = new_lines
            edited = list(range(s_idx + 1, s_idx + 1 + max(1, len(new_lines))))
            return self._write_note(path, "\n".join(lines) + "\n", edited_lines=edited)

    def set_content(self, content: str, file_name: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            path = self._resolve_note_path(file_name=file_name)
            text = str(content or "")
            total = len(text.splitlines())
            edited = list(range(1, total + 1)) if total <= 25 else []
            return self._write_note(path, text, edited_lines=edited)

    def clear_note(self, file_name: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            path = self._resolve_note_path(file_name=file_name)
            heading = f"# {path.stem.replace('_', ' ').title()}\n\n"
            return self._write_note(path, heading, edited_lines=[1])

    def delete_note(self, file_name: str) -> Dict[str, Any]:
        with self._lock:
            path = self._resolve_note_path(file_name=file_name)
            if path.exists():
                path.unlink()
            notes = self._list_notes_unlocked()
            if notes:
                self._active_file = notes[0]["file_name"]
            else:
                self._active_file = _normalize_note_filename(None, "live_notes")
            snap = self._snapshot_unlocked()
            _EVENT_HUB.emit("notepad_updated", {"notepad": snap})
            return snap

    def insert_table(
        self,
        headers: List[str],
        rows: List[List[Any]],
        title: Optional[str] = None,
        file_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_headers = [str(h).replace("|", "\\|").strip() or f"Col {i + 1}" for i, h in enumerate(headers or [])]
        if not clean_headers and rows and isinstance(rows[0], list):
            clean_headers = [f"Column {i + 1}" for i in range(len(rows[0]))]
        if not clean_headers:
            clean_headers = ["Item", "Details"]

        col_count = len(clean_headers)
        md_lines: List[str] = []
        if title and str(title).strip():
            md_lines.append(f"### {str(title).strip()}")
        md_lines.append("| " + " | ".join(clean_headers) + " |")
        md_lines.append("| " + " | ".join("---" for _ in clean_headers) + " |")
        for row in rows or []:
            vals = [str(v).replace("|", "\\|").replace("\n", " ").strip() for v in (row if isinstance(row, list) else [row])]
            while len(vals) < col_count:
                vals.append("")
            md_lines.append("| " + " | ".join(vals[:col_count]) + " |")
        return self.append_text("\n".join(md_lines), file_name=file_name)

    def insert_graph(
        self,
        kind: str = "bar",
        title: str = "Chart",
        mermaid_code: Optional[str] = None,
        labels: Optional[List[str]] = None,
        values: Optional[List[float]] = None,
        series: Optional[List[Dict[str, Any]]] = None,
        file_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_kind = (kind or "bar").strip().lower()
        clean_title = (title or "Chart").strip()
        blocks: List[str] = [f"### {clean_title}"]

        if mermaid_code and str(mermaid_code).strip():
            code = str(mermaid_code).strip()
            blocks.append(f"```mermaid\n{code}\n```")
        elif clean_kind == "mermaid":
            code = str(mermaid_code or "flowchart LR\n    A[Start] --> B[End]").strip()
            blocks.append(f"```mermaid\n{code}\n```")
        else:
            chart_payload: Dict[str, Any] = {
                "kind": clean_kind if clean_kind in ("bar", "line", "pie", "area") else "bar",
                "title": clean_title,
                "labels": [str(x) for x in (labels or [])],
                "values": [float(v) for v in (values or [])],
            }
            if series:
                chart_payload["series"] = series
            blocks.append(f"```sam-chart\n{json.dumps(chart_payload, indent=2, ensure_ascii=False)}\n```")

        return self.append_text("\n".join(blocks), file_name=file_name)

    def write_html(
        self,
        html_content: str,
        file_name: Optional[str] = None,
        title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Write/update a live rendered HTML design note in ~/sam_workspace/notes/*.html and open Live Notepad."""
        raw = str(html_content or "").strip()
        if not raw:
            raw = "<div style='padding:24px;font-family:system-ui;'><h1>Design Preview</h1></div>"
        if "<html" not in raw.lower() and "<!doctype" not in raw.lower():
            doc_title = (title or "Live Design Preview").strip()
            raw = (
                "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n"
                f"  <meta charset=\"utf-8\" />\n  <title>{doc_title}</title>\n"
                "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n"
                "</head>\n<body>\n"
                f"{raw}\n"
                "</body>\n</html>\n"
            )
        with self._lock:
            target_name = file_name
            if not target_name:
                if self._active_file.lower().endswith((".html", ".htm")):
                    target_name = self._active_file
                else:
                    date_prefix = datetime.now().strftime("%Y-%m-%d")
                    slug = _slugify(title or "design_preview", fallback="design_preview")
                    target_name = f"{date_prefix}_{slug}.html"
            elif not str(target_name).lower().endswith((".html", ".htm")):
                target_name = f"{_slugify(str(target_name))}.html"
            path = self._resolve_note_path(file_name=target_name, title=title)
            lines = raw.splitlines()
            edited = list(range(1, min(len(lines) + 1, 50)))
            return self._write_note(path, raw, edited_lines=edited, open_window=True)


_NOTEPAD_MGR = LiveNotepadManager()


def get_live_notepad_manager() -> LiveNotepadManager:
    return _NOTEPAD_MGR


# ---------------------------------------------------------------------------
# Editable Implementation Plan Manager
# ---------------------------------------------------------------------------
_VALID_STEP_STATUSES = {"pending", "in_progress", "done", "failed", "skipped"}


def _normalize_step_status(raw_status: Any, done_flag: Any = False) -> str:
    st = str(raw_status or "").strip().lower().replace("-", "_").replace(" ", "_")
    if st in _VALID_STEP_STATUSES:
        return st
    return "done" if bool(done_flag) else "pending"


def _parse_steps_input(raw_steps: Any) -> List[Dict[str, Any]]:
    parsed: Any = raw_steps
    if isinstance(raw_steps, str):
        s = raw_steps.strip()
        if s:
            try:
                parsed = json.loads(s)
            except Exception:
                # Fall back to newline-separated lines
                lines = [re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", ln).strip() for ln in s.splitlines()]
                parsed = [ln for ln in lines if ln]
        else:
            parsed = []

    if not isinstance(parsed, list):
        parsed = [parsed] if parsed else []

    normalized: List[Dict[str, Any]] = []
    for idx, item in enumerate(parsed, 1):
        if isinstance(item, dict):
            title = str(item.get("title") or item.get("step") or item.get("name") or f"Step {idx}").strip()
            desc = str(item.get("description") or item.get("details") or "").strip()
            st = _normalize_step_status(item.get("status"), item.get("done", False))
            done = st == "done"
            sid = str(item.get("id") or f"step_{idx}_{uuid.uuid4().hex[:6]}")
            normalized.append({
                "id": sid,
                "index": idx,
                "title": title,
                "description": desc,
                "status": st,
                "done": done,
            })
        else:
            text = str(item).strip()
            if text:
                normalized.append({
                    "id": f"step_{idx}_{uuid.uuid4().hex[:6]}",
                    "index": idx,
                    "title": text,
                    "description": "",
                    "status": "pending",
                    "done": False,
                })
    return normalized


def _parse_target_files_input(raw_targets: Any) -> List[str]:
    if isinstance(raw_targets, list):
        return [str(t).strip() for t in raw_targets if str(t).strip()]
    if isinstance(raw_targets, str):
        s = raw_targets.strip()
        if not s:
            return []
        if s.startswith("["):
            try:
                arr = json.loads(s)
                if isinstance(arr, list):
                    return [str(t).strip() for t in arr if str(t).strip()]
            except Exception:
                pass
        return [part.strip() for part in re.split(r"[,\n]+", s) if part.strip()]
    return []


class ImplementationPlanManager:
    """Stores, edits, scopes by chat, awaits approval, and broadcasts implementation plans."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._approval_lock = threading.Lock()
        self._pending_approvals: Dict[str, Dict[str, Any]] = {}
        self._file = Path.home() / ".sam" / "context_data" / "implementation_plans.json"
        self._file.parent.mkdir(parents=True, exist_ok=True)
        self._plans_dir = get_sam_workspace_dir("plans")

    @staticmethod
    def _current_chat_id() -> str:
        try:
            from core.chat_sessions import get_active_chat_id
            return str(get_active_chat_id() or "").strip()
        except Exception:
            return ""

    def _load(self) -> Dict[str, Any]:
        if self._file.exists():
            try:
                data = json.loads(self._file.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("plans"), list):
                    return data
            except Exception:
                pass
        return {"active_plan_id": "", "plans": []}

    def _save(self, data: Dict[str, Any]) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        self._file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def _export_plan_markdown(self, plan: Dict[str, Any]) -> str:
        lines = [f"# {plan.get('title', 'Implementation Plan')}", ""]
        chat_part = f" | **Chat ID:** `{plan.get('chat_id')}`" if plan.get("chat_id") else ""
        lines.append(
            f"**Plan ID:** `{plan.get('plan_id')}` | **Status:** `{plan.get('status', 'pending_approval')}`"
            f" | **Version:** {plan.get('version', 1)}{chat_part}"
        )
        lines.append("")
        lines.append("## Steps")
        box_map = {
            "done": "x",
            "in_progress": "/",
            "failed": "!",
            "skipped": "-",
            "pending": " ",
        }
        for st in plan.get("steps", []):
            st_status = _normalize_step_status(st.get("status"), st.get("done", False))
            box = box_map.get(st_status, " ")
            title = st.get("title", "")
            desc = st.get("description", "")
            line = f"- [{box}] **{st.get('index')}. {title}**"
            if desc:
                line += f" — {desc}"
            lines.append(line)
        lines.append("")
        lines.append("## Target Files")
        for tf in plan.get("target_files", []):
            lines.append(f"- `{tf}`")
        lines.append("")
        self._plans_dir.mkdir(parents=True, exist_ok=True)
        md_path = self._plans_dir / f"{_slugify(plan.get('title', 'plan'))}_{plan.get('plan_id')}.md"
        try:
            md_path.write_text("\n".join(lines), encoding="utf-8")
            return str(md_path)
        except Exception:
            return ""

    def list_plans(self, chat_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            plans = list(self._load().get("plans", []))
            if chat_id:
                cid = str(chat_id).strip()
                return [p for p in plans if str(p.get("chat_id") or "").strip() == cid]
            return plans

    def get_plan(
        self,
        plan_id: Optional[str] = None,
        chat_id: Optional[str] = None,
        include_inactive: bool = False,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._load()
            plans = data.get("plans", [])
            if not plans:
                return None

            if plan_id and str(plan_id).strip():
                pid = str(plan_id).strip()
                for p in plans:
                    if p.get("plan_id") == pid:
                        return dict(p)
                return None

            eff_chat_id = str(chat_id if chat_id is not None else self._current_chat_id()).strip()
            for p in plans:
                p_cid = str(p.get("chat_id") or "").strip()
                if eff_chat_id and p_cid != eff_chat_id:
                    continue
                if not include_inactive:
                    if p.get("dismissed"):
                        continue
                    if str(p.get("status") or "").lower() in ("completed", "archived", "rejected"):
                        continue
                return dict(p)
            return None

    def save_plan(
        self,
        title: str,
        steps_json: Any,
        target_files: Any = None,
        plan_id: Optional[str] = None,
        status: str = "pending_approval",
        source: str = "sam",
        chat_id: Optional[str] = None,
        awaiting_approval: Optional[bool] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            plans: List[Dict[str, Any]] = data.get("plans", [])
            steps = _parse_steps_input(steps_json)
            targets = _parse_target_files_input(target_files)
            now = time.time()
            eff_chat_id = str(chat_id if chat_id is not None else self._current_chat_id()).strip()

            existing_idx = -1
            if plan_id:
                for idx, p in enumerate(plans):
                    if p.get("plan_id") == plan_id:
                        existing_idx = idx
                        break

            eff_status = (status or "pending_approval").strip().lower()
            is_waiting = (
                bool(awaiting_approval)
                if awaiting_approval is not None
                else eff_status in ("draft", "pending_approval")
            )

            if existing_idx >= 0:
                existing = dict(plans[existing_idx])
                existing["title"] = (title or existing.get("title") or "Untitled Plan").strip()
                existing["steps"] = steps
                existing["target_files"] = targets
                existing["status"] = eff_status or existing.get("status", "pending_approval")
                existing["chat_id"] = eff_chat_id or str(existing.get("chat_id") or "")
                existing["dismissed"] = False
                existing["awaiting_approval"] = is_waiting
                existing["version"] = int(existing.get("version", 1)) + 1
                existing["updated_at"] = now
                existing["last_edited_by"] = source
                plans[existing_idx] = existing
                plan = existing
            else:
                new_id = (plan_id or f"plan_{uuid.uuid4().hex[:8]}").strip()
                plan = {
                    "plan_id": new_id,
                    "chat_id": eff_chat_id,
                    "title": (title or "Implementation Plan").strip(),
                    "steps": steps,
                    "target_files": targets,
                    "status": eff_status,
                    "dismissed": False,
                    "awaiting_approval": is_waiting,
                    "version": 1,
                    "created_at": now,
                    "updated_at": now,
                    "last_edited_by": source,
                }
                plans.insert(0, plan)

            plan["markdown_path"] = self._export_plan_markdown(plan)
            data["plans"] = plans[:50]
            data["active_plan_id"] = plan["plan_id"]
            self._save(data)
            _EVENT_HUB.emit("plan_updated", {"plan": plan})
            return dict(plan)

    def update_plan(
        self,
        plan_id: Optional[str] = None,
        title: Optional[str] = None,
        steps_json: Any = None,
        target_files: Any = None,
        operation: Optional[str] = None,
        step_index: Optional[int] = None,
        step_text: Optional[str] = None,
        status: Optional[str] = None,
        step_status: Optional[str] = None,
        feedback: Optional[str] = None,
        dismissed: Optional[bool] = None,
        source: str = "sam",
    ) -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            plans: List[Dict[str, Any]] = data.get("plans", [])
            if not plans:
                raise ValueError("No saved implementation plan found to edit. Call save_implementation_plan first.")

            target_id = (plan_id or data.get("active_plan_id") or plans[0].get("plan_id")).strip()
            match_idx = -1
            for idx, p in enumerate(plans):
                if p.get("plan_id") == target_id:
                    match_idx = idx
                    break
            if match_idx < 0:
                raise ValueError(f"Implementation plan '{target_id}' not found.")

            plan = dict(plans[match_idx])
            steps = [dict(s) for s in plan.get("steps", [])]
            for s in steps:
                s["status"] = _normalize_step_status(s.get("status"), s.get("done", False))
                s["done"] = s["status"] == "done"
            targets = list(plan.get("target_files", []))

            if title is not None and str(title).strip():
                plan["title"] = str(title).strip()

            if steps_json is not None and str(steps_json).strip() != "":
                steps = _parse_steps_input(steps_json)

            if target_files is not None:
                parsed_targets = _parse_target_files_input(target_files)
                if parsed_targets or (isinstance(target_files, list) and len(target_files) == 0):
                    targets = parsed_targets

            op = (operation or "").strip().lower()
            if op == "add_step" and step_text:
                new_step = {
                    "id": f"step_{len(steps) + 1}_{uuid.uuid4().hex[:6]}",
                    "index": len(steps) + 1,
                    "title": str(step_text).strip(),
                    "description": "",
                    "status": "pending",
                    "done": False,
                }
                if step_index is not None and 1 <= int(step_index) <= len(steps) + 1:
                    steps.insert(int(step_index) - 1, new_step)
                else:
                    steps.append(new_step)
            elif op == "edit_step" and step_index is not None:
                idx_0 = int(step_index) - 1
                if 0 <= idx_0 < len(steps):
                    if step_text is not None:
                        steps[idx_0]["title"] = str(step_text).strip()
                else:
                    raise ValueError(f"step_index {step_index} out of range (1..{len(steps)}).")
            elif op == "remove_step" and step_index is not None:
                idx_0 = int(step_index) - 1
                if 0 <= idx_0 < len(steps):
                    steps.pop(idx_0)
                else:
                    raise ValueError(f"step_index {step_index} out of range (1..{len(steps)}).")
            elif op == "toggle_step" and step_index is not None:
                idx_0 = int(step_index) - 1
                if 0 <= idx_0 < len(steps):
                    next_done = not bool(steps[idx_0].get("done", False))
                    steps[idx_0]["done"] = next_done
                    steps[idx_0]["status"] = "done" if next_done else "pending"
                else:
                    raise ValueError(f"step_index {step_index} out of range (1..{len(steps)}).")
            elif op == "set_step_status" and step_index is not None:
                idx_0 = int(step_index) - 1
                if 0 <= idx_0 < len(steps):
                    raw_st = step_status or step_text or status or "in_progress"
                    norm_st = _normalize_step_status(raw_st)
                    steps[idx_0]["status"] = norm_st
                    steps[idx_0]["done"] = norm_st == "done"
                    if op == "set_step_status" and not step_status and status in _VALID_STEP_STATUSES:
                        # Do not overwrite overall plan status when caller passed step status in `status` slot
                        status = None
                else:
                    raise ValueError(f"step_index {step_index} out of range (1..{len(steps)}).")
            elif op == "add_target" and step_text:
                tf = str(step_text).strip()
                if tf and tf not in targets:
                    targets.append(tf)
            elif op == "remove_target" and step_text:
                tf = str(step_text).strip()
                targets = [t for t in targets if t != tf]
            elif op == "approve":
                status = "approved"
                plan["dismissed"] = False
                plan["awaiting_approval"] = False
            elif op == "reject":
                status = "rejected"
                plan["awaiting_approval"] = False
            elif op == "dismiss":
                plan["dismissed"] = True
                plan["awaiting_approval"] = False
            elif op == "complete":
                status = "completed"
                plan["awaiting_approval"] = False

            # Re-number steps cleanly
            for i, s in enumerate(steps, 1):
                s["index"] = i

            plan["steps"] = steps
            plan["target_files"] = targets
            if dismissed is not None:
                plan["dismissed"] = bool(dismissed)
            if status:
                clean_status = str(status).strip().lower()
                plan["status"] = clean_status
                if clean_status in ("approved", "completed", "rejected"):
                    plan["awaiting_approval"] = False
            if feedback is not None and str(feedback).strip():
                plan["user_feedback"] = str(feedback).strip()
            plan["version"] = int(plan.get("version", 1)) + 1
            plan["updated_at"] = time.time()
            plan["last_edited_by"] = source
            plan["markdown_path"] = self._export_plan_markdown(plan)

            plans[match_idx] = plan
            data["plans"] = plans
            data["active_plan_id"] = plan["plan_id"]
            self._save(data)
            _EVENT_HUB.emit("plan_updated", {"plan": plan})

        # Resolve waiting Orchestrator approval gate outside self._lock
        if op == "approve" or (status and str(status).strip().lower() == "approved"):
            self.resolve_approval(plan["plan_id"], approved=True, plan=plan, feedback=str(feedback or ""))
        elif op == "reject" or (status and str(status).strip().lower() == "rejected"):
            self.resolve_approval(plan["plan_id"], approved=False, plan=plan, feedback=str(feedback or ""))
        elif op == "dismiss" or dismissed is True:
            self.resolve_approval(plan["plan_id"], approved=False, plan=plan, feedback="Dismissed by user.", cancelled=True)

        return dict(plan)

    def has_pending_approval(self, plan_id: str) -> bool:
        with self._approval_lock:
            return plan_id in self._pending_approvals

    def request_approval(
        self,
        plan_id: str,
        timeout: float = 600.0,
        cancel_checker: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Block cleanly until Dev approves, rejects/edits, or stops execution."""
        ev = threading.Event()
        entry: Dict[str, Any] = {
            "event": ev,
            "approved": False,
            "cancelled": False,
            "feedback": "",
            "plan": None,
        }
        with self._approval_lock:
            self._pending_approvals[plan_id] = entry

        deadline = time.time() + max(1.0, float(timeout))
        try:
            while not ev.is_set():
                if cancel_checker is not None:
                    try:
                        if cancel_checker():
                            entry["cancelled"] = True
                            entry["feedback"] = "Execution stopped by Dev while awaiting plan approval."
                            break
                    except Exception:
                        pass
                if time.time() >= deadline:
                    entry["cancelled"] = True
                    entry["feedback"] = "Timed out waiting for plan approval."
                    break
                ev.wait(timeout=0.25)
            return {
                "approved": bool(entry.get("approved")),
                "cancelled": bool(entry.get("cancelled")),
                "feedback": str(entry.get("feedback") or ""),
                "plan": entry.get("plan"),
            }
        finally:
            with self._approval_lock:
                self._pending_approvals.pop(plan_id, None)

    def resolve_approval(
        self,
        plan_id: str,
        approved: bool,
        plan: Optional[Dict[str, Any]] = None,
        feedback: str = "",
        cancelled: bool = False,
    ) -> bool:
        with self._approval_lock:
            entry = self._pending_approvals.get(plan_id)
            if not entry:
                return False
            entry["approved"] = bool(approved)
            entry["cancelled"] = bool(cancelled)
            entry["feedback"] = str(feedback or "")
            entry["plan"] = dict(plan) if isinstance(plan, dict) else None
            entry["event"].set()
            return True

    def cancel_active_approvals(self) -> int:
        count = 0
        with self._approval_lock:
            for entry in self._pending_approvals.values():
                entry["cancelled"] = True
                entry["approved"] = False
                entry["feedback"] = "Cancelled by user stop."
                entry["event"].set()
                count += 1
        return count

    def delete_plan(self, plan_id: str) -> bool:
        with self._lock:
            data = self._load()
            plans = data.get("plans", [])
            next_plans = [p for p in plans if p.get("plan_id") != plan_id]
            if len(next_plans) == len(plans):
                return False
            data["plans"] = next_plans
            if data.get("active_plan_id") == plan_id:
                data["active_plan_id"] = next_plans[0]["plan_id"] if next_plans else ""
            self._save(data)
            _EVENT_HUB.emit("plan_deleted", {"plan_id": plan_id})
            return True


_PLAN_MGR = ImplementationPlanManager()


def get_implementation_plan_manager() -> ImplementationPlanManager:
    return _PLAN_MGR


_PLAN_WAIT_CONTEXT: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar(
    "sam_plan_wait_context", default=None
)


def set_plan_wait_context(
    wait_for_approval: bool = True,
    cancel_checker: Optional[Any] = None,
    chat_id: str = "",
) -> contextvars.Token[Optional[Dict[str, Any]]]:
    return _PLAN_WAIT_CONTEXT.set({
        "wait_for_approval": bool(wait_for_approval),
        "cancel_checker": cancel_checker,
        "chat_id": str(chat_id or "").strip(),
    })


def reset_plan_wait_context(token: contextvars.Token[Optional[Dict[str, Any]]]) -> None:
    _PLAN_WAIT_CONTEXT.reset(token)


def get_plan_wait_context() -> Dict[str, Any]:
    ctx = _PLAN_WAIT_CONTEXT.get()
    return dict(ctx) if isinstance(ctx, dict) else {"wait_for_approval": False, "cancel_checker": None, "chat_id": ""}
