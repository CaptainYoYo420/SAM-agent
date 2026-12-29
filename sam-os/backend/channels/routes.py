from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from channels.chat_history import get_channel_chat_store
from channels.dispatcher import get_channel_dispatcher
from channels.models import TriggerBinding, UnifiedInboundMessage, normalize_sender_id
from channels.store import get_trigger_store, mask_secrets
from channels.tunnel import get_tunnel_manager

router = APIRouter(tags=["channels"])


class TriggerUpsertRequest(BaseModel):
    id: Optional[str] = None
    name: str
    channel: str
    enabled: bool = True
    routing_mode: str = "subagent_multiuser"
    subagent_handle: str = ""
    workflow_id: str = ""
    start_node_id: str = ""
    owner_sender_id: str = ""
    allow_self_chat: bool = False
    unauthorized_policy: str = "ignore"
    unauthorized_reply_text: str = "This assistant is restricted to its authorized owner."
    allowlist_only: Optional[bool] = None
    allowed_senders: List[str] = Field(default_factory=list)
    allowed_groups: List[str] = Field(default_factory=list)
    blocked_senders: List[str] = Field(default_factory=list)
    allow_groups: bool = False
    require_mention_in_groups: bool = True
    mention_keywords: List[str] = Field(default_factory=lambda: ["@Sam"])
    mention_case_sensitive: bool = True
    sender_routes: List[Dict[str, Any]] = Field(default_factory=list)
    debounce_ms: int = 1200
    rate_limit_per_min: int = 20
    max_concurrent_users: int = 8
    auth_profile_id: str = ""
    telegram_mode: str = "polling"
    whatsapp_phone_number_id: str = ""
    instagram_page_id: str = ""
    public_webhook_base_url: str = ""
    extra_config: Dict[str, Any] = Field(default_factory=dict)
    secrets: Dict[str, str] = Field(default_factory=dict)


class SimulateInboundRequest(BaseModel):
    sender_id: str
    sender_name: str = ""
    text: str
    media_paths: List[str] = Field(default_factory=list)
    message_id: Optional[str] = None
    chat_id: str = ""
    is_group: bool = False
    is_mentioned_me: bool = False


def _serialize_binding(binding: TriggerBinding) -> Dict[str, Any]:
    store = get_trigger_store()
    disp = get_channel_dispatcher()
    tunnel = get_tunnel_manager()
    secrets = store.get_secrets(binding.id)
    status = disp.get_all_statuses().get(binding.id, {})
    base = (binding.public_webhook_base_url or tunnel.public_url or "http://127.0.0.1:8765").rstrip("/")
    webhook_url = f"{base}/webhooks/{binding.channel}/{binding.id}"
    return {
        **binding.model_dump(),
        "secrets_meta": mask_secrets(secrets),
        "runtime": status,
        "webhook_url": webhook_url,
    }


# ---------------------------------------------------------------------------
# Public Webhook Ingress (/webhooks/{channel}/{trigger_id})
# ---------------------------------------------------------------------------
@router.get("/webhooks/{channel}/{trigger_id}")
async def webhook_verify_get(channel: str, trigger_id: str, request: Request):
    store = get_trigger_store()
    disp = get_channel_dispatcher()
    binding = store.get_binding(trigger_id)
    if not binding:
        raise HTTPException(status_code=404, detail="Webhook trigger not found.")
    adapter = disp.get_adapter(binding.id)
    if not adapter:
        adapter = await disp.sync_trigger(binding.id)
    if not adapter:
        raise HTTPException(status_code=403, detail="Trigger is disabled.")
    code, body = await adapter.handle_webhook_get(dict(request.query_params))
    return PlainTextResponse(content=str(body), status_code=code)


@router.post("/webhooks/{channel}/{trigger_id}")
async def webhook_receive_post(channel: str, trigger_id: str, request: Request):
    store = get_trigger_store()
    disp = get_channel_dispatcher()
    binding = store.get_binding(trigger_id)
    if not binding:
        raise HTTPException(status_code=404, detail="Webhook trigger not found.")
    if not binding.enabled:
        raise HTTPException(status_code=403, detail="Trigger is disabled.")
    adapter = disp.get_adapter(binding.id) or await disp.sync_trigger(binding.id)
    if not adapter:
        raise HTTPException(status_code=503, detail="Channel adapter unavailable.")
    body_bytes = await request.body()
    code, resp = await adapter.handle_webhook_post(
        body_bytes=body_bytes,
        headers=dict(request.headers),
        query_params=dict(request.query_params),
    )
    if code >= 400:
        raise HTTPException(status_code=code, detail=resp.get("error") or "Webhook rejected")
    return resp


# ---------------------------------------------------------------------------
# Trigger Management APIs (/api/triggers/*)
# ---------------------------------------------------------------------------
@router.get("/api/triggers")
async def api_list_triggers():
    store = get_trigger_store()
    items = [_serialize_binding(b) for b in store.list_bindings()]
    return {
        "status": "ok",
        "triggers": items,
        "tunnel": get_tunnel_manager().get_status(),
    }


@router.post("/api/triggers")
async def api_save_trigger(req: TriggerUpsertRequest):
    store = get_trigger_store()
    disp = get_channel_dispatcher()
    payload = req.model_dump()
    secrets = payload.pop("secrets", {})
    if not payload.get("id"):
        payload["id"] = f"{payload['channel']}_{uuid.uuid4().hex[:6]}"
    try:
        saved = store.save_binding(payload, secrets=secrets)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    await disp.sync_trigger(saved.id)
    return {"status": "ok", "trigger": _serialize_binding(saved)}


@router.get("/api/triggers/traffic")
async def api_get_trigger_traffic(trigger_id: Optional[str] = Query(default=None), limit: int = Query(default=80)):
    disp = get_channel_dispatcher()
    return {"status": "ok", "traffic": disp.get_traffic_log(trigger_id=trigger_id, limit=limit)}


@router.get("/api/triggers/tunnel")
async def api_get_tunnel_status():
    return {"status": "ok", "tunnel": get_tunnel_manager().get_status()}


@router.post("/api/triggers/tunnel/start")
async def api_start_tunnel(port: int = Query(default=8765)):
    st = await get_tunnel_manager().start(local_port=port)
    return {"status": "ok", "tunnel": st}


@router.post("/api/triggers/tunnel/stop")
async def api_stop_tunnel():
    st = await get_tunnel_manager().stop()
    return {"status": "ok", "tunnel": st}


@router.delete("/api/triggers/{trigger_id}")
async def api_delete_trigger(trigger_id: str):
    disp = get_channel_dispatcher()
    store = get_trigger_store()
    await disp.remove_trigger(trigger_id)
    deleted = store.delete_binding(trigger_id)
    return {"status": "ok" if deleted else "not_found", "deleted": deleted}


@router.post("/api/triggers/{trigger_id}/start")
async def api_start_trigger(trigger_id: str):
    store = get_trigger_store()
    disp = get_channel_dispatcher()
    b = store.get_binding(trigger_id)
    if not b:
        raise HTTPException(status_code=404, detail="Trigger not found.")
    if not b.enabled:
        b = store.save_binding({**b.model_dump(), "enabled": True})
    await disp.sync_trigger(b.id)
    return {"status": "ok", "trigger": _serialize_binding(b)}


@router.post("/api/triggers/{trigger_id}/stop")
async def api_stop_trigger(trigger_id: str):
    store = get_trigger_store()
    disp = get_channel_dispatcher()
    b = store.get_binding(trigger_id)
    if not b:
        raise HTTPException(status_code=404, detail="Trigger not found.")
    b = store.save_binding({**b.model_dump(), "enabled": False})
    await disp.sync_trigger(b.id)
    return {"status": "ok", "trigger": _serialize_binding(b)}


@router.get("/api/triggers/{trigger_id}/qr")
async def api_get_trigger_qr(trigger_id: str):
    disp = get_channel_dispatcher()
    store = get_trigger_store()
    b = store.get_binding(trigger_id)
    if not b:
        raise HTTPException(status_code=404, detail="Trigger not found.")
    adp = disp.get_adapter(trigger_id) or await disp.sync_trigger(trigger_id)
    return {"status": "ok", "runtime": adp.status_info() if adp else {"state": "stopped"}}


@router.get("/api/triggers/{trigger_id}/whatsapp-groups")
async def api_list_whatsapp_groups(trigger_id: str):
    disp = get_channel_dispatcher()
    store = get_trigger_store()
    b = store.get_binding(trigger_id)
    if not b:
        raise HTTPException(status_code=404, detail="Trigger not found.")
    if b.channel != "whatsapp_qr":
        return {"status": "ok", "ok": False, "error": "Group loading is supported for WhatsApp QR channels.", "groups": []}
    adp = disp.get_adapter(trigger_id) or await disp.sync_trigger(trigger_id)
    if not adp or not hasattr(adp, "list_groups"):
        return {"status": "ok", "ok": False, "error": "WhatsApp QR adapter is not running.", "groups": []}
    res = await adp.list_groups()
    return {"status": "ok", **res}


@router.post("/api/triggers/{trigger_id}/logout")
async def api_logout_trigger(trigger_id: str):
    disp = get_channel_dispatcher()
    adp = disp.get_adapter(trigger_id)
    if adp:
        res = await adp.logout()
        return {"status": "ok", **res, "runtime": adp.status_info()}
    return {"status": "ok"}


class ChannelChatSendRequest(BaseModel):
    text: str
    mode: str = "manual_reply"  # "manual_reply" | "simulate_inbound"


@router.get("/api/channel-chats")
async def api_list_channel_chats(
    channel: str = Query(default="all"),
    trigger_id: str = Query(default=""),
    q: str = Query(default=""),
):
    store = get_channel_chat_store()
    threads = store.list_threads(channel_filter=channel, trigger_id=trigger_id, search=q)
    all_threads = store.list_threads(channel_filter="all")
    wa_cnt = sum(1 for t in all_threads if str(t.get("channel") or "").lower() in ("whatsapp_qr", "whatsapp_cloud"))
    tg_cnt = sum(1 for t in all_threads if str(t.get("channel") or "").lower() == "telegram")
    wh_cnt = sum(1 for t in all_threads if str(t.get("channel") or "").lower() in ("webhook", "instagram"))
    return {
        "status": "ok",
        "threads": threads,
        "counts": {
            "all": len(all_threads),
            "whatsapp": wa_cnt,
            "telegram": tg_cnt,
            "webhook": wh_cnt,
        },
    }


@router.get("/api/channel-chats/{thread_id}")
async def api_get_channel_chat(thread_id: str):
    th = get_channel_chat_store().get_thread(thread_id)
    if not th:
        raise HTTPException(status_code=404, detail="Channel chat thread not found.")
    return {"status": "ok", "thread": th}


@router.post("/api/channel-chats/{thread_id}/send")
async def api_send_channel_chat(thread_id: str, req: ChannelChatSendRequest):
    txt = str(req.text or "").strip()
    if not txt:
        raise HTTPException(status_code=400, detail="Message text cannot be empty.")
    disp = get_channel_dispatcher()
    if req.mode == "simulate_inbound":
        res = await disp.simulate_thread_message(thread_id, txt)
    else:
        res = await disp.send_manual_thread_reply(thread_id, txt)
    if res.get("status") == "failed":
        raise HTTPException(status_code=404, detail=res.get("error") or "Failed to send message.")
    return res


@router.post("/api/channel-chats/{thread_id}/clear")
async def api_clear_channel_chat(thread_id: str):
    ok = get_channel_chat_store().clear_thread(thread_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Channel chat thread not found.")
    return {"status": "ok", "cleared": True}


@router.delete("/api/channel-chats/{thread_id}")
async def api_delete_channel_chat(thread_id: str):
    ok = get_channel_chat_store().delete_thread(thread_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Channel chat thread not found.")
    return {"status": "ok", "deleted": True}


@router.post("/api/triggers/{trigger_id}/simulate")
async def api_simulate_trigger_inbound(trigger_id: str, req: SimulateInboundRequest):
    store = get_trigger_store()
    disp = get_channel_dispatcher()
    b = store.get_binding(trigger_id)
    if not b:
        raise HTTPException(status_code=404, detail="Trigger not found.")

    norm_s = normalize_sender_id(b.channel, req.sender_id)
    is_grp = bool(req.is_group or str(req.chat_id or "").lower().endswith("@g.us"))
    effective_chat_id = req.chat_id or (norm_s or req.sender_id)
    inbound = UnifiedInboundMessage(
        trigger_id=b.id,
        channel=b.channel,
        message_id=req.message_id or f"sim_{uuid.uuid4().hex[:10]}",
        sender_id=req.sender_id,
        sender_name=req.sender_name or norm_s or req.sender_id,
        chat_id=effective_chat_id,
        reply_to_id=effective_chat_id if is_grp else req.sender_id,
        text=req.text,
        media_paths=req.media_paths,
        is_group=is_grp,
        is_mentioned_me=bool(req.is_mentioned_me),
        timestamp=time.time(),
    )
    res = await disp.process_immediate(inbound)
    return {"status": "ok", **res}
