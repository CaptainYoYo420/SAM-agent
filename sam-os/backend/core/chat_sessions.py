from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


_CHAT_LOCKS_GUARD = threading.Lock()
_CHAT_LOCKS: Dict[str, threading.RLock] = {}


def _get_chat_lock(chat_id: str) -> threading.RLock:
    with _CHAT_LOCKS_GUARD:
        lock = _CHAT_LOCKS.get(chat_id)
        if lock is None:
            lock = threading.RLock()
            _CHAT_LOCKS[chat_id] = lock
        return lock


def _chats_root() -> Path:
    root = Path.home() / ".sam" / "chats"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _index_file() -> Path:
    return _chats_root() / "index.json"


def _sanitize_chat_id(chat_id: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]", "_", str(chat_id or "").strip()).strip("_")
    return clean or "chat_default"


def _legacy_context_dir() -> Path:
    return Path.home() / ".sam" / "context"


def _load_index() -> Dict[str, Any]:
    idx_path = _index_file()
    if idx_path.exists():
        try:
            data = json.loads(idx_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("chats"), dict):
                return data
        except Exception:
            pass

    # Initialize index cleanly, migrating legacy ~/.sam/context into chat_default if present
    now = time.time()
    legacy_dir = _legacy_context_dir()
    first_id = f"chat_{int(now)}_{uuid.uuid4().hex[:4]}"
    title = "New Chat"
    preview = ""
    msg_count = 0

    if (legacy_dir / "recent_chats.json").exists() or (legacy_dir / "context.md").exists():
        first_id = "chat_default"
        dst = _chats_root() / first_id
        dst.mkdir(parents=True, exist_ok=True)
        for fname in (
            "context.md",
            "context_state.json",
            "notepad.json",
            "working_artifacts.json",
            "recent_chats.json",
            "feed.json",
            "context_history_1.json",
            "context_history_2.json",
            "context_history_3.json",
        ):
            src = legacy_dir / fname
            if src.exists() and not (dst / fname).exists():
                try:
                    shutil.copy2(src, dst / fname)
                except Exception:
                    pass
        try:
            rc = json.loads((dst / "recent_chats.json").read_text(encoding="utf-8"))
            if isinstance(rc, list) and rc:
                msg_count = len(rc)
                first_user = next((m.get("text", "") for m in rc if m.get("role") == "user" and m.get("text")), "")
                if first_user:
                    clean_t = first_user.strip().splitlines()[0]
                    title = clean_t[:52] + ("..." if len(clean_t) > 52 else "")
                last_txt = str(rc[-1].get("text") or "").strip()
                preview = last_txt[:100]
        except Exception:
            pass
    else:
        (_chats_root() / first_id).mkdir(parents=True, exist_ok=True)

    data = {
        "active_chat_id": first_id,
        "chats": {
            first_id: {
                "id": first_id,
                "title": title,
                "created_at": now,
                "updated_at": now,
                "message_count": msg_count,
                "preview": preview,
            }
        },
    }
    _save_index(data)
    return data


def _save_index(data: Dict[str, Any]) -> None:
    p = _index_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def get_active_chat_id() -> str:
    idx = _load_index()
    cid = _sanitize_chat_id(str(idx.get("active_chat_id") or ""))
    if cid not in idx["chats"]:
        if idx["chats"]:
            cid = next(iter(idx["chats"].keys()))
        else:
            now = time.time()
            cid = f"chat_{int(now)}_{uuid.uuid4().hex[:4]}"
            idx["chats"][cid] = {
                "id": cid,
                "title": "New Chat",
                "created_at": now,
                "updated_at": now,
                "message_count": 0,
                "preview": "",
            }
        idx["active_chat_id"] = cid
        _save_index(idx)
    (_chats_root() / cid).mkdir(parents=True, exist_ok=True)
    return cid


def get_chat_dir(chat_id: Optional[str] = None) -> Path:
    cid = _sanitize_chat_id(chat_id) if chat_id else get_active_chat_id()
    d = _chats_root() / cid
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_chat_sessions() -> Dict[str, Any]:
    idx = _load_index()
    active_id = get_active_chat_id()
    sessions = []
    for cid, meta in (idx.get("chats") or {}).items():
        sessions.append({
            **meta,
            "id": cid,
            "active": cid == active_id,
        })
    sessions.sort(key=lambda x: float(x.get("updated_at") or x.get("created_at") or 0), reverse=True)
    return {"active_chat_id": active_id, "sessions": sessions}


def _normalize_ui_messages(raw_msgs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Drop greeting placeholders, collapse duplicate stop cards, and enforce unique message IDs."""
    cleaned: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_msgs or []):
        if not isinstance(item, dict) or item.get("id") == "greeting-1":
            continue
        msg = dict(item)
        raw_id = str(msg.get("id") or "").strip()
        if cleaned and raw_id and raw_id == str(cleaned[-1].get("id") or ""):
            prev = cleaned[-1]
            if (
                str(msg.get("text") or "") == str(prev.get("text") or "")
                and len(msg.get("steps") or []) == len(prev.get("steps") or [])
            ):
                continue
        if not raw_id:
            raw_id = f"msg-{idx}-{int(time.time() * 1000)}"
        if raw_id in seen_ids:
            raw_id = f"{raw_id}-dup-{idx}"
        seen_ids.add(raw_id)
        msg["id"] = raw_id
        cleaned.append(msg)
    return cleaned


def _load_chat_ui_messages(chat_id: str) -> List[Dict[str, Any]]:
    chat_dir = get_chat_dir(chat_id)
    ui_path = chat_dir / "ui_messages.json"
    if ui_path.exists():
        try:
            loaded = json.loads(ui_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                return _normalize_ui_messages(loaded)
        except Exception:
            pass

    # Fallback synthesis from recent_chats.json if UI messages weren't saved yet (e.g. migrated legacy session)
    rc_path = chat_dir / "recent_chats.json"
    if rc_path.exists():
        try:
            from core.context_window_system import clean_user_message_syntax

            raw_chats = json.loads(rc_path.read_text(encoding="utf-8"))
            if isinstance(raw_chats, list):
                out: List[Dict[str, Any]] = []
                for idx, c in enumerate(raw_chats):
                    ts = float(c.get("timestamp") or time.time())
                    ts_ms = int(ts * 1000) if ts < 10000000000 else int(ts)
                    out.append({
                        "id": f"chat-{chat_id}-{idx}-{int(ts)}",
                        "role": "user" if c.get("role") == "user" else "sam",
                        "text": clean_user_message_syntax(c.get("text", "")),
                        "timestamp": ts_ms,
                        "steps": [],
                    })
                return out
        except Exception:
            pass
    return []


def memorize_chat_session_pairs(chat_id: str, episodic_memory: Any = None) -> Dict[str, Any]:
    """Flush completed unsaved (user, sam) turn pairs from an inactive chat into shared HippoGraph."""
    from core.context_window_system import ContextWindowManager

    cid = _sanitize_chat_id(chat_id)
    if not cid:
        return {"status": "skipped", "pairs_stored": 0}
    chat_dir = _chats_root() / cid
    if not (chat_dir / "recent_chats.json").exists():
        return {"status": "empty", "pairs_stored": 0}

    idx = _load_index()
    chat_title = str((idx.get("chats") or {}).get(cid, {}).get("title") or "")
    with _get_chat_lock(cid):
        mgr = ContextWindowManager(base_dir=str(chat_dir))
        return mgr.memorize_unsaved_chat_pairs(
            episodic_memory=episodic_memory,
            chat_id=cid,
            chat_title=chat_title,
        )


def memorize_inactive_chat_sessions(
    exclude_chat_id: Optional[str] = None,
    episodic_memory: Any = None,
) -> List[Dict[str, Any]]:
    """Sweep chat threads (excluding active if requested) and memorize any unsaved turn pairs."""
    idx = _load_index()
    results: List[Dict[str, Any]] = []
    excl = _sanitize_chat_id(exclude_chat_id) if exclude_chat_id else None
    for cid in list((idx.get("chats") or {}).keys()):
        if excl and cid == excl:
            continue
        try:
            results.append(memorize_chat_session_pairs(cid, episodic_memory=episodic_memory))
        except Exception:
            pass
    return results


def create_chat_session(title: str = "New Chat") -> Dict[str, Any]:
    from core.context_window_system import switch_context_manager_base_dir

    idx = _load_index()
    prev_cid = str(idx.get("active_chat_id") or "").strip()
    now = time.time()
    cid = f"chat_{int(now)}_{uuid.uuid4().hex[:6]}"
    chat_dir = get_chat_dir(cid)
    (chat_dir / "ui_messages.json").write_text("[]", encoding="utf-8")
    (chat_dir / "recent_chats.json").write_text("[]", encoding="utf-8")

    meta = {
        "id": cid,
        "title": (title or "New Chat").strip() or "New Chat",
        "created_at": now,
        "updated_at": now,
        "message_count": 0,
        "preview": "",
    }
    idx["chats"][cid] = meta
    idx["active_chat_id"] = cid
    _save_index(idx)
    switch_context_manager_base_dir(chat_dir)

    left_mem = None
    if prev_cid and prev_cid != cid and prev_cid in idx["chats"]:
        try:
            left_mem = memorize_chat_session_pairs(prev_cid)
        except Exception:
            left_mem = {"status": "error"}

    return {
        "status": "ok",
        "active_chat_id": cid,
        "session": {**meta, "active": True},
        "messages": [],
        "left_chat_memorization": left_mem,
    }


def activate_chat_session(chat_id: str) -> Dict[str, Any]:
    from core.context_window_system import switch_context_manager_base_dir

    cid = _sanitize_chat_id(chat_id)
    idx = _load_index()
    prev_cid = str(idx.get("active_chat_id") or "").strip()
    if cid not in idx["chats"]:
        now = time.time()
        idx["chats"][cid] = {
            "id": cid,
            "title": "New Chat",
            "created_at": now,
            "updated_at": now,
            "message_count": 0,
            "preview": "",
        }
    idx["active_chat_id"] = cid
    _save_index(idx)

    chat_dir = get_chat_dir(cid)
    switch_context_manager_base_dir(chat_dir)

    left_mem = None
    if prev_cid and prev_cid != cid and prev_cid in idx["chats"]:
        try:
            left_mem = memorize_chat_session_pairs(prev_cid)
        except Exception:
            left_mem = {"status": "error"}

    messages = _load_chat_ui_messages(cid)
    return {
        "status": "ok",
        "active_chat_id": cid,
        "session": {**idx["chats"][cid], "active": True},
        "messages": messages,
        "left_chat_memorization": left_mem,
    }


def save_chat_ui_messages(
    chat_id: str,
    messages: List[Dict[str, Any]],
    sync_recent_chats: bool = False,
) -> Dict[str, Any]:
    cid = _sanitize_chat_id(chat_id)
    idx = _load_index()
    now = time.time()
    chat_dir = get_chat_dir(cid)

    clean_msgs = _normalize_ui_messages(messages or [])
    (chat_dir / "ui_messages.json").write_text(
        json.dumps(clean_msgs, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )

    if sync_recent_chats:
        rc_list = []
        for m in clean_msgs:
            txt = str(m.get("text") or "").strip()
            if not txt:
                continue
            ts_raw = m.get("timestamp")
            try:
                ts_val = float(ts_raw) / 1000.0 if ts_raw and float(ts_raw) > 10000000000 else float(ts_raw or now)
            except Exception:
                ts_val = now
            rc_list.append({
                "role": "user" if m.get("role") == "user" else "assistant",
                "text": txt,
                "timestamp": ts_val,
                "remark": "unsaved",
            })
        (chat_dir / "recent_chats.json").write_text(
            json.dumps(rc_list[-200:], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    meta = idx["chats"].get(cid) or {
        "id": cid,
        "title": "New Chat",
        "created_at": now,
        "updated_at": now,
        "message_count": 0,
        "preview": "",
    }
    meta["message_count"] = len(clean_msgs)
    if clean_msgs:
        meta["updated_at"] = now
        first_user = next(
            (str(m.get("text") or "").strip() for m in clean_msgs if m.get("role") == "user" and str(m.get("text") or "").strip()),
            "",
        )
        if first_user and (not meta.get("title") or meta.get("title") == "New Chat"):
            one_line = first_user.splitlines()[0].strip()
            meta["title"] = one_line[:52] + ("..." if len(one_line) > 52 else "")
        last_txt = str(clean_msgs[-1].get("text") or "").strip()
        if last_txt:
            meta["preview"] = last_txt.splitlines()[0][:100]
    else:
        meta["preview"] = ""

    idx["chats"][cid] = meta
    _save_index(idx)
    return {"status": "ok", "session": meta}


def delete_chat_session(chat_id: str) -> Dict[str, Any]:
    cid = _sanitize_chat_id(chat_id)
    idx = _load_index()
    was_active = idx.get("active_chat_id") == cid
    idx["chats"].pop(cid, None)

    target_dir = _chats_root() / cid
    if target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)

    _save_index(idx)
    if not idx["chats"]:
        return create_chat_session("New Chat")

    if was_active:
        remaining = sorted(
            idx["chats"].values(),
            key=lambda x: float(x.get("updated_at") or x.get("created_at") or 0),
            reverse=True,
        )
        return activate_chat_session(remaining[0]["id"])

    active = activate_chat_session(idx["active_chat_id"])
    return active


def reset_all_chat_sessions() -> Dict[str, Any]:
    root = _chats_root()
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    return create_chat_session("New Chat")
