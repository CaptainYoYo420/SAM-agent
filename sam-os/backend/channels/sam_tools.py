from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, List

from channels.dispatcher import get_channel_dispatcher
from channels.models import UnifiedInboundMessage, normalize_sender_id
from channels.store import get_trigger_store, mask_secrets


def _parse_json_arg(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


def exec_list_trigger_bindings(_args: List[str]) -> Dict[str, Any]:
    store = get_trigger_store()
    disp = get_channel_dispatcher()
    statuses = disp.get_all_statuses()
    out = []
    for b in store.list_bindings():
        out.append({
            **b.model_dump(),
            "secrets_meta": mask_secrets(store.get_secrets(b.id)),
            "runtime": statuses.get(b.id, {}),
        })
    return {
        "status": "success",
        "remarks": f"Found {len(out)} channel/webhook trigger binding(s).",
        "result": {"triggers": out},
    }


def exec_create_or_update_trigger_binding(args: List[str], run_async_fn) -> Dict[str, Any]:
    """Create or update a WhatsApp/Telegram/Instagram/Webhook binding with Single-Owner vs Subagent validation."""
    store = get_trigger_store()
    disp = get_channel_dispatcher()

    payload: Dict[str, Any] = {}
    if len(args) == 1:
        parsed = _parse_json_arg(args[0], None)
        if isinstance(parsed, dict):
            payload = parsed
    if not payload:
        # [channel, name, routing_mode, subagent_handle, owner_sender_id, unauthorized_policy, workflow_id, spec_json]
        spec = _parse_json_arg(args[7] if len(args) > 7 else None, None)
        if isinstance(spec, dict):
            payload.update(spec)
        slots = (
            (0, "channel"),
            (1, "name"),
            (2, "routing_mode"),
            (3, "subagent_handle"),
            (4, "owner_sender_id"),
            (5, "unauthorized_policy"),
            (6, "workflow_id"),
        )
        for idx, k in slots:
            if len(args) > idx and str(args[idx] or "").strip():
                payload[k] = str(args[idx]).strip()

    if not payload.get("channel") or not payload.get("name"):
        return {
            "status": "failed",
            "remarks": "Provide at least 'channel' and 'name' (plus 'subagent_handle' for multi-user bots or 'owner_sender_id' for Main SAM owner control).",
            "result": None,
        }

    secrets = payload.pop("secrets", {}) if isinstance(payload.get("secrets"), dict) else {}
    if not payload.get("id"):
        payload["id"] = f"{payload['channel']}_{uuid.uuid4().hex[:6]}"

    try:
        saved = store.save_binding(payload, secrets=secrets)
        run_async_fn(disp.sync_trigger(saved.id))
        return {
            "status": "success",
            "remarks": (
                f"Configured {saved.channel} trigger '{saved.name}' (id={saved.id}, "
                f"mode={saved.routing_mode}, subagent=@{saved.subagent_handle or '-'}, "
                f"owner={saved.owner_sender_id or '-'})."
            ),
            "result": {"trigger": saved.model_dump()},
        }
    except Exception as exc:
        return {"status": "failed", "remarks": f"Trigger configuration invalid: {exc}", "result": None}


def exec_simulate_trigger_message(args: List[str], run_async_fn) -> Dict[str, Any]:
    """Simulate an inbound WhatsApp/Telegram/Webhook message through Dispatcher + HippoGraph immediately."""
    store = get_trigger_store()
    disp = get_channel_dispatcher()

    payload = _parse_json_arg(args[0] if len(args) == 1 else None, None)
    if isinstance(payload, dict):
        trigger_id = str(payload.get("trigger_id") or "").strip()
        sender_id = str(payload.get("sender_id") or "").strip()
        text = str(payload.get("text") or "").strip()
        sender_name = str(payload.get("sender_name") or "").strip()
    else:
        trigger_id = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        sender_id = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
        text = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""
        sender_name = str(args[3]).strip() if len(args) > 3 and args[3] is not None else ""

    binding = store.get_binding(trigger_id)
    if not binding:
        return {"status": "failed", "remarks": f"Trigger '{trigger_id}' not found.", "result": None}
    if not sender_id or not text:
        return {"status": "failed", "remarks": "Provide trigger_id, sender_id, and text.", "result": None}

    norm_s = normalize_sender_id(binding.channel, sender_id)
    inbound = UnifiedInboundMessage(
        trigger_id=binding.id,
        channel=binding.channel,
        message_id=f"sim_{uuid.uuid4().hex[:10]}",
        sender_id=sender_id,
        sender_name=sender_name or norm_s or sender_id,
        chat_id=norm_s or sender_id,
        reply_to_id=sender_id,
        text=text,
        timestamp=time.time(),
    )
    res = run_async_fn(disp.process_immediate(inbound))
    return {
        "status": "success" if res.get("status") in ("ok", "ignored", "rejected") else "failed",
        "remarks": f"Simulated trigger '{binding.id}' [{res.get('status')}] -> reply: {str(res.get('reply') or res.get('reason') or '')[:240]}",
        "result": res,
    }


def exec_get_channel_chats(args: List[str]) -> Dict[str, Any]:
    """List or inspect persisted WhatsApp, Telegram, Instagram, and Webhook conversation threads & previous messages."""
    from channels.chat_history import get_channel_chat_store

    channel = str(args[0]).strip() if len(args) > 0 and args[0] is not None and str(args[0]).strip() else "all"
    thread_id = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
    search = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""
    limit = 20
    if len(args) > 3 and args[3] is not None and str(args[3]).strip():
        try:
            limit = max(1, min(100, int(str(args[3]).strip())))
        except Exception:
            limit = 20

    store = get_channel_chat_store()
    if thread_id:
        th = store.get_thread(thread_id)
        if not th:
            return {"status": "failed", "remarks": f"Channel chat thread '{thread_id}' not found.", "result": None}
        msgs = list(th.get("messages") or [])[-limit:]
        lines = [
            f"Channel Thread {th.get('thread_id')} ({th.get('channel')} / {th.get('sender_name')} [{th.get('sender_id')}], mode={th.get('role_mode')}):"
        ]
        for m in msgs:
            lines.append(f"- [{m.get('sender_name') or m.get('role')}]: {str(m.get('text') or '')[:300]}")
        return {
            "status": "success",
            "remarks": "\n".join(lines),
            "result": {**th, "messages": msgs},
        }

    threads = store.list_threads(channel_filter=channel, search=search)[:limit]
    lines = [f"Found {len(threads)} channel chat thread(s) (filter={channel}):"]
    for t in threads:
        lines.append(
            f"- {t.get('thread_id')} [{t.get('channel')} | {t.get('role_mode')}] "
            f"{t.get('sender_name')} ({t.get('sender_id')}) msgs={t.get('message_count')}: "
            f"{str(t.get('last_message_preview') or '')[:100]}"
        )
    return {
        "status": "success",
        "remarks": "\n".join(lines),
        "result": {"threads": threads},
    }
