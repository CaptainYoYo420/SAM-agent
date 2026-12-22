from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


def _channel_chats_root() -> Path:
    root = Path(os.path.expanduser("~")) / ".sam" / "channel_chats"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _sanitize_thread_id(raw: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_.-]", "_", str(raw or "").strip())
    clean = re.sub(r"_+", "_", clean).strip("_.")
    return clean or f"thr_{uuid.uuid4().hex[:8]}"


def make_thread_id(trigger_id: str, channel: str, sender_norm: str) -> str:
    return _sanitize_thread_id(f"{trigger_id}__{channel}__{sender_norm}")


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class ChannelChatStore:
    """Persistent conversation & message manager for WhatsApp, Telegram, Instagram, and Webhook threads."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _index_path(self) -> Path:
        return _channel_chats_root() / "index.json"

    def _thread_dir(self, thread_id: str) -> Path:
        d = _channel_chats_root() / _sanitize_thread_id(thread_id)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def get_sam_context_dir(self, thread_id: str) -> Path:
        """Isolated ContextWindowManager directory for an Owner WhatsApp/Telegram Main SAM thread."""
        d = self._thread_dir(thread_id) / "sam_context"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _load_index(self) -> Dict[str, Any]:
        fp = self._index_path()
        if fp.exists():
            try:
                raw = json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("threads"), dict):
                    return raw
            except Exception:
                pass
        return {"threads": {}}

    def _save_index(self, data: Dict[str, Any]) -> None:
        _atomic_write_json(self._index_path(), data)

    def _load_messages(self, thread_id: str) -> List[Dict[str, Any]]:
        mp = self._thread_dir(thread_id) / "messages.json"
        if not mp.exists():
            return []
        try:
            raw = json.loads(mp.read_text(encoding="utf-8"))
            return [m for m in raw if isinstance(m, dict)] if isinstance(raw, list) else []
        except Exception:
            return []

    def _save_messages(self, thread_id: str, messages: List[Dict[str, Any]]) -> None:
        mp = self._thread_dir(thread_id) / "messages.json"
        # Keep bounded at most 500 messages per thread to stay fast
        _atomic_write_json(mp, messages[-500:])

    @staticmethod
    def _emit_live(event_type: str, payload: Dict[str, Any]) -> None:
        try:
            from core.live_notepad import get_live_event_hub
            get_live_event_hub().emit(event_type, payload)
        except Exception:
            pass

    def ensure_thread(
        self,
        *,
        trigger_id: str,
        trigger_name: str = "",
        channel: str,
        sender_id: str,
        raw_sender_id: str = "",
        reply_to_id: str = "",
        sender_name: str = "",
        is_owner: bool = False,
        role_mode: str = "chatbot",
        subagent_handle: str = "",
    ) -> Dict[str, Any]:
        tid = make_thread_id(trigger_id, channel, sender_id)
        now = time.time()
        with self._lock:
            idx = self._load_index()
            threads = idx.setdefault("threads", {})
            prev = dict(threads.get(tid) or {})
            thread_meta: Dict[str, Any] = {
                "thread_id": tid,
                "trigger_id": trigger_id,
                "trigger_name": trigger_name or prev.get("trigger_name") or trigger_id,
                "channel": channel,
                "sender_id": sender_id,
                "raw_sender_id": raw_sender_id or prev.get("raw_sender_id") or sender_id,
                "reply_to_id": reply_to_id or prev.get("reply_to_id") or raw_sender_id or sender_id,
                "sender_name": (sender_name if sender_name and sender_name != sender_id else prev.get("sender_name")) or sender_name or sender_id,
                "is_owner": bool(is_owner),
                "role_mode": role_mode or prev.get("role_mode") or ("owner_main_sam" if is_owner else "chatbot"),
                "subagent_handle": subagent_handle if subagent_handle != "" else prev.get("subagent_handle", ""),
                "message_count": int(prev.get("message_count") or 0),
                "last_message_preview": prev.get("last_message_preview") or "",
                "last_sender_role": prev.get("last_sender_role") or "",
                "created_at": float(prev.get("created_at") or now),
                "updated_at": float(prev.get("updated_at") or now),
            }
            threads[tid] = thread_meta
            self._save_index(idx)
            return thread_meta

    def record_message(
        self,
        *,
        trigger_id: str,
        trigger_name: str = "",
        channel: str,
        sender_id: str,
        raw_sender_id: str = "",
        reply_to_id: str = "",
        sender_name: str = "",
        is_owner: bool = False,
        role_mode: str = "chatbot",
        subagent_handle: str = "",
        role: str,
        text: str,
        attachments: Optional[List[str]] = None,
        message_id: Optional[str] = None,
        steps: Optional[List[Dict[str, Any]]] = None,
        status_history: Optional[List[str]] = None,
        model_thoughts: Optional[List[str]] = None,
        provider: str = "",
        model: str = "",
        duration_sec: Optional[float] = None,
        delivery_ok: Optional[bool] = None,
        delivery_error: str = "",
    ) -> Dict[str, Any]:
        now = time.time()
        meta = self.ensure_thread(
            trigger_id=trigger_id,
            trigger_name=trigger_name,
            channel=channel,
            sender_id=sender_id,
            raw_sender_id=raw_sender_id,
            reply_to_id=reply_to_id,
            sender_name=sender_name,
            is_owner=is_owner,
            role_mode=role_mode,
            subagent_handle=subagent_handle,
        )
        tid = meta["thread_id"]
        msg_obj: Dict[str, Any] = {
            "id": str(message_id or f"cm_{uuid.uuid4().hex[:12]}"),
            "thread_id": tid,
            "role": role,
            "sender_id": sender_id if role == "user" else ("sam" if is_owner else (subagent_handle or "chatbot")),
            "sender_name": (sender_name or sender_id) if role == "user" else ("SAM" if is_owner else (f"@{subagent_handle}" if subagent_handle else "SAM Chatbot")),
            "text": str(text or ""),
            "attachments": list(attachments or []),
            "timestamp": now,
            "steps": list(steps or []),
            "statusHistory": list(status_history or []),
            "modelThoughts": list(model_thoughts or []),
            "provider": provider,
            "model": model,
            "duration_sec": duration_sec,
            "delivery_ok": delivery_ok,
            "delivery_error": delivery_error,
        }
        with self._lock:
            msgs = self._load_messages(tid)
            msgs.append(msg_obj)
            self._save_messages(tid, msgs)

            idx = self._load_index()
            t = dict((idx.get("threads") or {}).get(tid) or meta)
            t["message_count"] = len(msgs)
            t["last_message_preview"] = str(text or "").strip().replace("\n", " ")[:140]
            t["last_sender_role"] = role
            t["updated_at"] = now
            if reply_to_id:
                t["reply_to_id"] = reply_to_id
            if sender_name and sender_name != sender_id:
                t["sender_name"] = sender_name
            t["is_owner"] = bool(is_owner)
            t["role_mode"] = role_mode
            if subagent_handle:
                t["subagent_handle"] = subagent_handle
            idx.setdefault("threads", {})[tid] = t
            self._save_index(idx)
            meta = t

        self._emit_live("channel_chat_updated", {"thread_id": tid, "thread": meta, "message": msg_obj})
        return {"thread": meta, "message": msg_obj}

    def list_threads(
        self,
        *,
        channel_filter: str = "all",
        trigger_id: str = "",
        search: str = "",
    ) -> List[Dict[str, Any]]:
        cf = str(channel_filter or "all").strip().lower()
        tf = str(trigger_id or "").strip()
        qf = str(search or "").strip().lower()
        with self._lock:
            idx = self._load_index()
            threads = list((idx.get("threads") or {}).values())

        out: List[Dict[str, Any]] = []
        for t in threads:
            ch = str(t.get("channel") or "").lower()
            if cf == "whatsapp" and ch not in ("whatsapp_qr", "whatsapp_cloud"):
                continue
            elif cf == "telegram" and ch != "telegram":
                continue
            elif cf in ("webhook", "webhooks") and ch not in ("webhook", "instagram"):
                continue
            elif cf not in ("all", "whatsapp", "telegram", "webhook", "webhooks", "") and ch != cf:
                continue
            if tf and str(t.get("trigger_id") or "") != tf:
                continue
            if qf:
                hay = f"{t.get('sender_name', '')} {t.get('sender_id', '')} {t.get('trigger_name', '')} {t.get('last_message_preview', '')} {ch}".lower()
                if qf not in hay:
                    continue
            out.append(t)

        out.sort(key=lambda x: float(x.get("updated_at") or x.get("created_at") or 0), reverse=True)
        return out

    def get_thread(self, thread_id: str) -> Optional[Dict[str, Any]]:
        tid = _sanitize_thread_id(thread_id)
        with self._lock:
            idx = self._load_index()
            meta = (idx.get("threads") or {}).get(tid)
            if not meta:
                return None
            msgs = self._load_messages(tid)
            return {**meta, "messages": msgs}

    def get_recent_prompt_context(self, thread_id: str, limit: int = 12, exclude_last: int = 0) -> str:
        """Format recent conversation messages cleanly so Main SAM, Subagents, and Chatbot know sender + prior context."""
        with self._lock:
            msgs = self._load_messages(thread_id)
        if exclude_last > 0 and len(msgs) >= exclude_last:
            msgs = msgs[:-exclude_last]
        if not msgs:
            return "(No prior messages in this conversation)"
        slice_msgs = msgs[-max(1, limit) :]
        lines: List[str] = []
        for m in slice_msgs:
            who = m.get("sender_name") or m.get("sender_id") or ("User" if m.get("role") == "user" else "Assistant")
            role_tag = "Caller" if m.get("role") == "user" else "Assistant"
            txt = str(m.get("text") or "").strip()
            if len(txt) > 500:
                txt = txt[:500] + "..."
            lines.append(f"- [{role_tag}: {who}] {txt}")
        return "\n".join(lines)

    def clear_thread(self, thread_id: str) -> bool:
        tid = _sanitize_thread_id(thread_id)
        with self._lock:
            idx = self._load_index()
            meta = (idx.get("threads") or {}).get(tid)
            if not meta:
                return False
            self._save_messages(tid, [])
            ctx_dir = self._thread_dir(tid) / "sam_context"
            if ctx_dir.exists():
                shutil.rmtree(ctx_dir, ignore_errors=True)
            meta = dict(meta)
            meta["message_count"] = 0
            meta["last_message_preview"] = ""
            meta["updated_at"] = time.time()
            idx["threads"][tid] = meta
            self._save_index(idx)
        self._emit_live("channel_chat_updated", {"thread_id": tid, "thread": meta, "cleared": True})
        return True

    def delete_thread(self, thread_id: str) -> bool:
        tid = _sanitize_thread_id(thread_id)
        with self._lock:
            idx = self._load_index()
            threads = idx.get("threads") or {}
            if tid not in threads:
                return False
            threads.pop(tid, None)
            self._save_index(idx)
            td = _channel_chats_root() / tid
            if td.exists():
                shutil.rmtree(td, ignore_errors=True)
        self._emit_live("channel_chat_updated", {"thread_id": tid, "deleted": True})
        return True


_CHANNEL_CHAT_STORE = ChannelChatStore()


def get_channel_chat_store() -> ChannelChatStore:
    return _CHANNEL_CHAT_STORE
