from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

MAX_SYSTEM_LOGS = 100

_SENSITIVE_KEY_RE = re.compile(
    r"(authorization|auth_token|token|api[_-]?key|secret|password|cookie|set-cookie|bearer|private[_-]?key)",
    re.IGNORECASE,
)
_BEARER_VALUE_RE = re.compile(r"(Bearer|Basic|Token)\s+([^\s\"']+)", re.IGNORECASE)


def _logs_file_path() -> Path:
    base = Path(os.path.expanduser("~")) / ".sam"
    base.mkdir(parents=True, exist_ok=True)
    return base / "system_logs.json"


def _mask_secret_string(val: str) -> str:
    s = str(val or "")
    if len(s) <= 10:
        return f"***({len(s)}ch)"
    return f"{s[:4]}...{s[-4:]}"


def _scrub_inline_tokens(text: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        scheme = match.group(1)
        tok = match.group(2)
        return f"{scheme} {_mask_secret_string(tok)}"

    return _BEARER_VALUE_RE.sub(_repl, text)


def sanitize_log_details(value: Any, *, _depth: int = 0) -> Any:
    """Recursively mask credential values while preserving request/response structure for inspection."""
    if _depth > 6:
        return str(value)[:400]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        cleaned = _scrub_inline_tokens(value)
        if len(cleaned) > 4000:
            return cleaned[:4000] + f"... [+{len(cleaned) - 4000} chars]"
        return cleaned
    if isinstance(value, list):
        return [sanitize_log_details(item, _depth=_depth + 1) for item in value[:50]]
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= 80:
                out["_truncated_keys"] = len(value) - idx
                break
            key_str = str(k)
            if _SENSITIVE_KEY_RE.search(key_str) and isinstance(v, str) and v.strip():
                out[key_str] = _mask_secret_string(_scrub_inline_tokens(v.strip()))
            else:
                out[key_str] = sanitize_log_details(v, _depth=_depth + 1)
        return out
    return str(value)[:1000]


def _atomic_write_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class SystemLogStore:
    """Thread-safe rolling 100-entry system activity store for API calls, chats, subagents, and errors."""

    def __init__(self, max_entries: int = MAX_SYSTEM_LOGS) -> None:
        self._lock = threading.RLock()
        self._max_entries = max(1, int(max_entries or MAX_SYSTEM_LOGS))
        self._entries: Deque[Dict[str, Any]] = deque(maxlen=self._max_entries)
        self._loaded_home: str = ""
        self._load_if_needed()

    def _load_if_needed(self) -> None:
        cur_home = os.path.expanduser("~")
        if self._loaded_home == cur_home:
            return
        self._loaded_home = cur_home
        self._entries.clear()
        fp = _logs_file_path()
        if not fp.exists():
            return
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for item in raw[-self._max_entries :]:
                    if isinstance(item, dict):
                        self._entries.append(item)
        except Exception:
            pass

    def _persist_locked(self) -> None:
        try:
            _atomic_write_json(_logs_file_path(), list(self._entries))
        except Exception:
            pass

    @staticmethod
    def _emit_live(event_type: str, payload: Dict[str, Any]) -> None:
        try:
            from core.live_notepad import get_live_event_hub
            get_live_event_hub().emit(event_type, payload)
        except Exception:
            pass

    def record(
        self,
        *,
        category: str,
        source: str,
        title: str,
        level: str = "info",
        status: str = "",
        duration_ms: Optional[float] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        clean_cat = str(category or "api_request").strip().lower()
        clean_level = str(level or "info").strip().lower()
        entry: Dict[str, Any] = {
            "id": f"log_{uuid.uuid4().hex[:12]}",
            "timestamp": now,
            "iso_time": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
            "category": clean_cat,
            "level": clean_level,
            "source": str(source or "system").strip()[:120],
            "title": str(title or "").strip()[:300],
            "status": str(status or "").strip()[:80],
            "duration_ms": round(float(duration_ms), 2) if duration_ms is not None else None,
            "details": sanitize_log_details(details or {}),
        }
        with self._lock:
            self._load_if_needed()
            self._entries.append(entry)
            self._persist_locked()
        self._emit_live("system_log_added", {"log": entry})
        return entry

    def list_logs(
        self,
        *,
        limit: int = 100,
        category: str = "all",
        level: str = "",
        search: str = "",
        include_details: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            self._load_if_needed()
            snapshot = list(self._entries)

        cat_counts: Counter[str] = Counter()
        err_count = 0
        for row in snapshot:
            cat_counts[str(row.get("category") or "other")] += 1
            if str(row.get("level") or "").lower() == "error" or str(row.get("category") or "").lower() == "error":
                err_count += 1

        clean_cat = str(category or "all").strip().lower()
        clean_level = str(level or "").strip().lower()
        clean_q = str(search or "").strip().lower()

        filtered = []
        for row in reversed(snapshot):
            if clean_cat and clean_cat != "all":
                if clean_cat == "error":
                    if str(row.get("level") or "").lower() != "error" and str(row.get("category") or "").lower() != "error":
                        continue
                elif str(row.get("category") or "").lower() != clean_cat:
                    continue
            if clean_level and str(row.get("level") or "").lower() != clean_level:
                continue
            if clean_q:
                hay = json.dumps(row, ensure_ascii=False).lower()
                if clean_q not in hay:
                    continue
            item = dict(row)
            if not include_details:
                item.pop("details", None)
            filtered.append(item)

        bounded_limit = max(1, min(self._max_entries, int(limit or self._max_entries)))
        return {
            "logs": filtered[:bounded_limit],
            "total_stored": len(snapshot),
            "filtered_count": len(filtered),
            "max_entries": self._max_entries,
            "counts": {
                "all": len(snapshot),
                "api_request": cat_counts.get("api_request", 0),
                "chat": cat_counts.get("chat", 0),
                "subagent": cat_counts.get("subagent", 0),
                "workflow": cat_counts.get("workflow", 0),
                "error": err_count,
            },
        }

    def clear(self) -> Dict[str, Any]:
        with self._lock:
            self._load_if_needed()
            removed = len(self._entries)
            self._entries.clear()
            self._persist_locked()
        self._emit_live("system_logs_cleared", {"cleared": removed})
        return {"status": "ok", "cleared": removed}


_SYSTEM_LOG_STORE = SystemLogStore()


def get_system_log_store() -> SystemLogStore:
    return _SYSTEM_LOG_STORE


def record_system_log(
    *,
    category: str,
    source: str,
    title: str,
    level: str = "info",
    status: str = "",
    duration_ms: Optional[float] = None,
    details: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Best-effort convenience helper that never breaks callers on log failure."""
    try:
        return get_system_log_store().record(
            category=category,
            source=source,
            title=title,
            level=level,
            status=status,
            duration_ms=duration_ms,
            details=details,
        )
    except Exception:
        return None
