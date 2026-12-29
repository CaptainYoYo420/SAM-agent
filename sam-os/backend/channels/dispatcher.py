from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

from channels.adapters.base import BaseChannelAdapter
from channels.adapters.instagram import InstagramAdapter
from channels.adapters.telegram import TelegramAdapter
from channels.adapters.webhook import GenericWebhookAdapter
from channels.adapters.whatsapp_cloud import WhatsAppCloudAdapter
from channels.adapters.whatsapp_qr import WhatsAppQRAdapter
from channels.chat_history import get_channel_chat_store, make_thread_id
from channels.models import SenderRouteRule, TriggerBinding, UnifiedInboundMessage, normalize_sender_id, sender_ids_match
from channels.store import get_trigger_store

logger = logging.getLogger("channels.dispatcher")


def _emit_channel_event(event_type: str, payload: Dict[str, Any]) -> None:
    try:
        from core.live_notepad import get_live_event_hub
        get_live_event_hub().emit(event_type, payload)
    except Exception:
        pass


def _build_adapter(binding: TriggerBinding, secrets: Dict[str, str], on_inbound) -> BaseChannelAdapter:
    ch = binding.channel
    if ch == "telegram":
        return TelegramAdapter(binding, secrets, on_inbound)
    if ch == "whatsapp_cloud":
        return WhatsAppCloudAdapter(binding, secrets, on_inbound)
    if ch == "whatsapp_qr":
        return WhatsAppQRAdapter(binding, secrets, on_inbound)
    if ch == "instagram":
        return InstagramAdapter(binding, secrets, on_inbound)
    return GenericWebhookAdapter(binding, secrets, on_inbound)


class ChannelDispatcher:
    """
    Central runtime supervisor for all inbound Webhooks, WhatsApp Cloud/QR, Telegram & Instagram channels.
    Guarantees:
    - Single-owner serialization (`_main_sam_lock`) when routing to Main SAM (`main_sam_owner_only` or owner half of `hybrid`).
    - Parallel execution across distinct external callers (`asyncio.Semaphore(max_concurrent_users)`).
    - Strict per-sender ordering (`asyncio.Lock` per `(trigger_id, normalized_sender)`) + burst coalescing debounce.
    - Deduplication (LRU 5,000 message IDs) + per-sender rate limits + live traffic log ring buffer.
    """

    def __init__(self) -> None:
        self._store = get_trigger_store()
        self._adapters: Dict[str, BaseChannelAdapter] = {}
        self._sender_locks: Dict[str, asyncio.Lock] = {}
        self._trigger_semaphores: Dict[str, asyncio.Semaphore] = {}
        self._main_sam_lock = asyncio.Lock()
        self._main_sam_orchestrator: Any = None

        # Deduplication & rate-limiting state
        self._seen_order: Deque[str] = deque(maxlen=5000)
        self._seen_ids: set[str] = set()
        self._rate_buckets: Dict[str, Deque[float]] = defaultdict(deque)

        # Burst coalescing buffers per sender_key
        self._pending_batches: Dict[str, List[UnifiedInboundMessage]] = {}
        self._pending_timers: Dict[str, asyncio.Task] = {}

        # Live traffic log ring buffer for Channels UI
        self._traffic_log: Deque[Dict[str, Any]] = deque(maxlen=250)
        self._started = False

    def register_main_sam_orchestrator(self, orchestrator_obj: Any) -> None:
        """Bind the singleton Main SAM Orchestrator instance from server.py without circular import."""
        self._main_sam_orchestrator = orchestrator_obj

    async def start_all(self) -> None:
        self._started = True
        for binding in self._store.list_bindings():
            if binding.enabled:
                await self.sync_trigger(binding.id)

    async def stop_all(self) -> None:
        self._started = False
        for t in list(self._pending_timers.values()):
            if not t.done():
                t.cancel()
        self._pending_timers.clear()
        self._pending_batches.clear()
        for adapter in list(self._adapters.values()):
            try:
                await adapter.stop()
            except Exception as exc:
                logger.debug("Adapter stop error: %s", exc)
        self._adapters.clear()

    async def sync_trigger(self, trigger_id: str) -> Optional[BaseChannelAdapter]:
        binding = self._store.get_binding(trigger_id)
        secrets = self._store.get_secrets(trigger_id)
        existing = self._adapters.get(trigger_id)

        if not binding or not binding.enabled:
            if existing:
                await existing.stop()
                self._adapters.pop(trigger_id, None)
            return None

        self._trigger_semaphores[binding.id] = asyncio.Semaphore(binding.max_concurrent_users)

        if existing and existing.binding.channel == binding.channel:
            existing.update_config(binding, secrets)
            if not existing._running:
                await existing.start()
            return existing

        if existing:
            await existing.stop()
            self._adapters.pop(trigger_id, None)

        adapter = _build_adapter(binding, secrets, self.enqueue_inbound)
        self._adapters[binding.id] = adapter
        await adapter.start()
        return adapter

    async def remove_trigger(self, trigger_id: str) -> None:
        adapter = self._adapters.pop(trigger_id, None)
        if adapter:
            await adapter.stop()
        self._trigger_semaphores.pop(trigger_id, None)

    def get_adapter(self, trigger_id: str) -> Optional[BaseChannelAdapter]:
        return self._adapters.get(trigger_id)

    def get_all_statuses(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for b in self._store.list_bindings():
            adp = self._adapters.get(b.id)
            if adp:
                out[b.id] = adp.status_info()
            else:
                out[b.id] = {
                    "trigger_id": b.id,
                    "channel": b.channel,
                    "running": False,
                    "state": "disabled" if not b.enabled else "stopped",
                    "last_error": "",
                }
        return out

    def get_traffic_log(self, trigger_id: Optional[str] = None, limit: int = 80) -> List[Dict[str, Any]]:
        items = list(self._traffic_log)
        if trigger_id:
            items = [i for i in items if i.get("trigger_id") == trigger_id]
        return list(reversed(items[-max(1, limit):]))

    def _record_traffic(self, entry: Dict[str, Any]) -> None:
        rec = {
            "id": uuid.uuid4().hex[:10],
            "timestamp": time.time(),
            **entry,
        }
        self._traffic_log.append(rec)
        _emit_channel_event("channel_traffic", rec)

    def _is_duplicate(self, trigger_id: str, message_id: str) -> bool:
        if not message_id:
            return False
        dedupe_key = f"{trigger_id}:{message_id}"
        if dedupe_key in self._seen_ids:
            return True
        if len(self._seen_order) == self._seen_order.maxlen:
            oldest = self._seen_order.popleft()
            self._seen_ids.discard(oldest)
        self._seen_order.append(dedupe_key)
        self._seen_ids.add(dedupe_key)
        return False

    def _is_rate_limited(self, sender_scope_key: str, limit_per_min: int) -> bool:
        now = time.time()
        bucket = self._rate_buckets[sender_scope_key]
        while bucket and (now - bucket[0]) > 60.0:
            bucket.popleft()
        if len(bucket) >= max(1, limit_per_min):
            return True
        bucket.append(now)
        return False

    @staticmethod
    def _sender_candidates(msg: UnifiedInboundMessage) -> List[str]:
        cands: List[str] = []
        for v in (
            msg.sender_id,
            (msg.raw_payload or {}).get("resolved_phone"),
            (msg.raw_payload or {}).get("lid_id"),
            (msg.raw_payload or {}).get("raw_jid"),
            msg.chat_id,
        ):
            s = str(v or "").strip()
            if s and s not in cands:
                cands.append(s)
        return cands

    @classmethod
    def _matches_any(cls, channel: str, candidates: List[str], targets: List[str]) -> bool:
        for tgt in targets:
            if not str(tgt or "").strip():
                continue
            for cand in candidates:
                if sender_ids_match(channel, cand, tgt):
                    return True
        return False

    @staticmethod
    def _find_sender_route(
        binding: TriggerBinding,
        msg: UnifiedInboundMessage,
        sender_cands: List[str],
    ) -> Optional[SenderRouteRule]:
        routes = list(getattr(binding, "sender_routes", None) or [])
        if not routes:
            return None
        if msg.is_group:
            gid = str(msg.chat_id or "").strip()
            if not gid:
                return None
            for rule in routes:
                if rule.target_type == "group" or rule.target_id.lower().endswith("@g.us"):
                    if sender_ids_match(binding.channel, gid, rule.target_id):
                        return rule
            return None
        for rule in routes:
            if rule.target_type == "group" or rule.target_id.lower().endswith("@g.us"):
                continue
            for cand in sender_cands:
                if sender_ids_match(binding.channel, cand, rule.target_id):
                    return rule
        return None

    @staticmethod
    def _is_group_mentioned(
        binding: TriggerBinding,
        msg: UnifiedInboundMessage,
        text: str,
        route: Optional[SenderRouteRule],
    ) -> bool:
        if not msg.is_group:
            return True
        req_mention = (
            route.require_mention
            if (route is not None and route.require_mention is not None)
            else bool(getattr(binding, "require_mention_in_groups", True))
        )
        if not req_mention:
            return True
        if bool(getattr(msg, "is_mentioned_me", False)) or bool((msg.raw_payload or {}).get("is_mentioned_me")):
            return True
        keywords = list(getattr(binding, "mention_keywords", None) or ["@Sam"])
        case_sensitive = bool(getattr(binding, "mention_case_sensitive", True))
        flags = 0 if case_sensitive else re.IGNORECASE
        for kw in keywords:
            k = str(kw or "").strip()
            if not k:
                continue
            pattern = rf"(?:^|[\s(\[\"',]){re.escape(k)}(?=$|[\s,.;:!?\)\"'\n])"
            if re.search(pattern, text or "", flags=flags):
                return True
        return False

    @staticmethod
    def _scope_id_for_msg(binding: TriggerBinding, msg: UnifiedInboundMessage, sender_norm: str) -> str:
        if msg.is_group and str(msg.chat_id or "").strip():
            return str(msg.chat_id).strip().lower()
        return sender_norm

    async def enqueue_inbound(self, msg: UnifiedInboundMessage, *, bypass_debounce: bool = False) -> None:
        """Accept an inbound message, apply dedupe/debounce, and schedule async worker execution."""
        binding = self._store.get_binding(msg.trigger_id)
        if not binding or not binding.enabled:
            return
        if msg.is_group and not binding.allow_groups:
            return
        if self._is_duplicate(binding.id, msg.message_id):
            return

        raw_resolved = str((msg.raw_payload or {}).get("resolved_phone") or "").strip()
        sender_norm = normalize_sender_id(binding.channel, raw_resolved or msg.sender_id)
        if not sender_norm and not msg.is_group:
            return
        scope_id = self._scope_id_for_msg(binding, msg, sender_norm)
        sender_scope_key = f"{binding.id}:{binding.channel}:{scope_id}"
        sender_cands = self._sender_candidates(msg)

        if self._matches_any(binding.channel, sender_cands, binding.blocked_senders):
            self._record_traffic({
                "trigger_id": binding.id,
                "channel": binding.channel,
                "sender_id": scope_id,
                "sender_name": msg.sender_name,
                "direction": "blocked",
                "text": msg.text[:300],
                "target": "blocked",
            })
            return

        if msg.is_group:
            matched_route = self._find_sender_route(binding, msg, sender_cands)
            if not self._is_group_mentioned(binding, msg, msg.text, matched_route):
                self._record_traffic({
                    "trigger_id": binding.id,
                    "channel": binding.channel,
                    "sender_id": scope_id,
                    "sender_name": msg.sender_name,
                    "direction": "ignored_no_mention",
                    "text": msg.text[:250],
                    "target": "group_mention_required",
                })
                return

        if self._is_rate_limited(sender_scope_key, binding.rate_limit_per_min):
            self._record_traffic({
                "trigger_id": binding.id,
                "channel": binding.channel,
                "sender_id": scope_id,
                "direction": "rate_limited",
                "text": msg.text[:200],
            })
            adapter = self.get_adapter(binding.id)
            if adapter:
                await adapter.send_reply(msg.reply_to_id or msg.sender_id, "Rate limit exceeded. Please wait a moment before sending another message.")
            return

        if bypass_debounce or binding.debounce_ms <= 0:
            asyncio.create_task(self._process_batch(binding.id, scope_id, [msg]))
            return

        batch_key = sender_scope_key
        self._pending_batches.setdefault(batch_key, []).append(msg)
        old_timer = self._pending_timers.get(batch_key)
        if old_timer and not old_timer.done():
            old_timer.cancel()

        delay_sec = binding.debounce_ms / 1000.0

        async def _debounced_flush() -> None:
            try:
                await asyncio.sleep(delay_sec)
                items = self._pending_batches.pop(batch_key, [])
                self._pending_timers.pop(batch_key, None)
                if items:
                    await self._process_batch(binding.id, scope_id, items)
            except asyncio.CancelledError:
                pass

        self._pending_timers[batch_key] = asyncio.create_task(_debounced_flush())

    async def process_immediate(self, msg: UnifiedInboundMessage) -> Dict[str, Any]:
        """Execute one inbound message directly and return the full result (used by /simulate & tests)."""
        binding = self._store.get_binding(msg.trigger_id)
        if not binding:
            return {"status": "failed", "error": "Trigger binding not found."}
        raw_resolved = str((msg.raw_payload or {}).get("resolved_phone") or "").strip()
        sender_norm = normalize_sender_id(binding.channel, raw_resolved or msg.sender_id)
        scope_id = self._scope_id_for_msg(binding, msg, sender_norm)
        return await self._process_batch(binding.id, scope_id, [msg], skip_adapter_reply_if_missing=True)

    async def _process_batch(
        self,
        trigger_id: str,
        sender_norm: str,
        batch: List[UnifiedInboundMessage],
        *,
        skip_adapter_reply_if_missing: bool = False,
    ) -> Dict[str, Any]:
        binding = self._store.get_binding(trigger_id)
        if not binding:
            return {"status": "failed", "error": "Trigger deleted."}

        first = batch[0]
        last = batch[-1]
        combined_text = "\n".join(m.text.strip() for m in batch if m.text.strip()).strip()
        combined_media: List[str] = []
        for m in batch:
            for p in m.media_paths:
                if p and p not in combined_media:
                    combined_media.append(p)

        sender_scope_key = f"{binding.id}:{binding.channel}:{sender_norm}"
        lock = self._sender_locks.setdefault(sender_scope_key, asyncio.Lock())
        sem = self._trigger_semaphores.setdefault(binding.id, asyncio.Semaphore(binding.max_concurrent_users))
        sender_cands = self._sender_candidates(last)

        is_owner = bool(
            (not last.is_group)
            and binding.owner_sender_id
            and self._matches_any(binding.channel, sender_cands, [binding.owner_sender_id])
        )
        matched_route = self._find_sender_route(binding, last, sender_cands)

        # Group gate + mention gate (always enforced for allowed groups too when require_mention is enabled)
        if last.is_group:
            if not binding.allow_groups:
                return {"status": "ignored", "reason": "groups_disabled"}
            allowed_group_ids = list(getattr(binding, "allowed_groups", None) or []) + [
                r.target_id
                for r in (getattr(binding, "sender_routes", None) or [])
                if r.target_type == "group" or r.target_id.lower().endswith("@g.us")
            ] + [x for x in (binding.allowed_senders or []) if str(x).lower().endswith("@g.us")]
            if binding.allowlist_only and not self._matches_any(binding.channel, [last.chat_id], allowed_group_ids):
                self._record_traffic({
                    "trigger_id": binding.id,
                    "channel": binding.channel,
                    "sender_id": sender_norm,
                    "raw_sender_id": last.sender_id,
                    "sender_name": last.sender_name,
                    "direction": "ignored_unlisted",
                    "text": combined_text[:250],
                    "target": "group_allowlist_blocked",
                })
                return {"status": "ignored", "reason": "group_not_in_allowed_list"}
            if not self._is_group_mentioned(binding, last, combined_text, matched_route):
                self._record_traffic({
                    "trigger_id": binding.id,
                    "channel": binding.channel,
                    "sender_id": sender_norm,
                    "raw_sender_id": last.sender_id,
                    "sender_name": last.sender_name,
                    "direction": "ignored_no_mention",
                    "text": combined_text[:250],
                    "target": "group_mention_required",
                })
                return {"status": "ignored", "reason": "group_mention_required"}
        elif binding.allowlist_only and not is_owner:
            # Strict Allowlist enforcement for direct messages (contact routes count as allowlisted entries)
            allowed_contacts = list(binding.allowed_senders or []) + [
                r.target_id
                for r in (getattr(binding, "sender_routes", None) or [])
                if r.target_type == "contact" and not r.target_id.lower().endswith("@g.us")
            ]
            if not self._matches_any(binding.channel, sender_cands, allowed_contacts):
                self._record_traffic({
                    "trigger_id": binding.id,
                    "channel": binding.channel,
                    "sender_id": sender_norm,
                    "raw_sender_id": last.sender_id,
                    "sender_name": last.sender_name,
                    "direction": "ignored_unlisted",
                    "text": combined_text[:250],
                    "target": "allowlist_blocked",
                })
                return {"status": "ignored", "reason": "sender_not_in_allowed_list"}

        # Determine exact target with EXCLUSIVE per-number / per-group subagent routing:
        # Once a contact/group has an explicit route subagent assigned, NO other subagent may reply on that chat.
        route_target = binding.routing_mode
        effective_subagent_handle = binding.subagent_handle
        exclusive_route_active = False

        if matched_route is not None and matched_route.subagent_handle.strip():
            override_handle = matched_route.subagent_handle.strip()
            exclusive_route_active = True
            if override_handle == "__main_sam__":
                if not is_owner:
                    self._record_traffic({
                        "trigger_id": binding.id,
                        "channel": binding.channel,
                        "sender_id": sender_norm,
                        "sender_name": last.sender_name,
                        "direction": "ignored_owner_only_route",
                        "text": combined_text[:250],
                        "target": "__main_sam__",
                    })
                    return {"status": "ignored", "reason": "main_sam_route_owner_only"}
                route_target = "run_main_sam"
                effective_subagent_handle = ""
            elif override_handle == "__chatbot__":
                route_target = "run_chatbot"
                effective_subagent_handle = ""
            else:
                route_target = "run_subagent"
                effective_subagent_handle = override_handle
        elif binding.routing_mode == "main_sam_owner_only":
            if is_owner:
                route_target = "run_main_sam"
            else:
                pol = binding.unauthorized_policy
                if pol == "ignore":
                    self._record_traffic({
                        "trigger_id": binding.id,
                        "channel": binding.channel,
                        "sender_id": sender_norm,
                        "sender_name": last.sender_name,
                        "direction": "ignored_non_owner",
                        "text": combined_text[:250],
                    })
                    return {"status": "ignored", "reason": "main_sam_single_owner_only"}
                if pol == "fixed_reply":
                    reply_txt = binding.unauthorized_reply_text or "Restricted to authorized owner."
                    await self._deliver_reply(binding, last.reply_to_id or last.sender_id, reply_txt, [], skip_adapter_reply_if_missing)
                    self._record_traffic({
                        "trigger_id": binding.id,
                        "channel": binding.channel,
                        "sender_id": sender_norm,
                        "sender_name": last.sender_name,
                        "direction": "rejected_fixed_reply",
                        "text": combined_text[:250],
                        "reply": reply_txt,
                    })
                    return {"status": "rejected", "reply": reply_txt}
                route_target = "run_subagent" if (pol == "subagent" and binding.subagent_handle.strip()) else "run_chatbot"

        elif binding.routing_mode == "hybrid_owner_and_subagent":
            if is_owner:
                route_target = "run_main_sam"
            else:
                route_target = "run_subagent" if binding.subagent_handle.strip() else "run_chatbot"

        elif binding.routing_mode == "subagent_multiuser":
            if not binding.subagent_handle.strip():
                self._record_traffic({
                    "trigger_id": binding.id,
                    "channel": binding.channel,
                    "sender_id": sender_norm,
                    "sender_name": last.sender_name,
                    "direction": "ignored_no_subagent",
                    "text": combined_text[:250],
                })
                return {"status": "ignored", "reason": "no_default_subagent_assigned"}
            route_target = "run_subagent"

        elif binding.routing_mode == "samscript_workflow":
            route_target = "run_samscript"

        self._record_traffic({
            "trigger_id": binding.id,
            "channel": binding.channel,
            "sender_id": sender_norm,
            "sender_name": last.sender_name or sender_norm,
            "is_owner": is_owner,
            "direction": "inbound",
            "target": f"{route_target}:{effective_subagent_handle}" if effective_subagent_handle else route_target,
            "exclusive_route": exclusive_route_active,
            "text": combined_text[:400],
            "media_count": len(combined_media),
        })
        t_start = time.time()

        role_mode = (
            "owner_main_sam"
            if route_target == "run_main_sam"
            else ("chatbot_subagent" if route_target == "run_subagent" else ("workflow" if route_target == "run_samscript" else "chatbot"))
        )
        chat_store = get_channel_chat_store()
        thread_id = make_thread_id(binding.id, binding.channel, sender_norm)
        display_sender_name = (
            (matched_route.label if (last.is_group and matched_route and matched_route.label) else "")
            or (last.chat_id if last.is_group else (last.sender_name or sender_norm))
        )
        user_msg_text = f"[{last.sender_name or last.sender_id}]: {combined_text}" if last.is_group else combined_text
        chat_store.record_message(
            trigger_id=binding.id,
            trigger_name=binding.name,
            channel=binding.channel,
            sender_id=sender_norm,
            raw_sender_id=last.chat_id if last.is_group else last.sender_id,
            reply_to_id=last.reply_to_id or last.chat_id or last.sender_id,
            sender_name=display_sender_name,
            is_owner=is_owner,
            role_mode=role_mode,
            subagent_handle=effective_subagent_handle,
            role="user",
            text=user_msg_text,
            attachments=combined_media,
            message_id=last.message_id,
        )

        async with sem:
            async with lock:
                reply_text = ""
                attachments: List[str] = []
                extra_res: Dict[str, Any] = {}
                try:
                    if route_target == "run_main_sam":
                        main_res = await self._execute_main_sam(binding, last, sender_norm, thread_id, combined_text, combined_media)
                        reply_text = str(main_res.get("reply") or "")
                        extra_res = main_res
                    elif route_target == "run_subagent":
                        sub_res = await self._execute_subagent(
                            binding,
                            last,
                            sender_norm,
                            thread_id,
                            combined_text,
                            combined_media,
                            subagent_handle=effective_subagent_handle,
                        )
                        reply_text = str(sub_res.get("summary") or "")
                        attachments = list(sub_res.get("output_files") or [])
                        extra_res = sub_res
                    elif route_target == "run_chatbot":
                        bot_res = await self._execute_chatbot(
                            binding,
                            last,
                            sender_norm,
                            thread_id,
                            combined_text,
                            combined_media,
                        )
                        reply_text = str(bot_res.get("reply") or "")
                        extra_res = bot_res
                    elif route_target == "run_samscript":
                        wf_res = await self._execute_samscript(
                            binding,
                            last,
                            sender_norm,
                            is_owner,
                            combined_text,
                            combined_media,
                        )
                        reply_text = str(wf_res.get("reply") or wf_res.get("remark") or "")
                        attachments = list(wf_res.get("attachments") or [])
                        extra_res = wf_res
                        if wf_res.get("already_replied"):
                            chat_store.record_message(
                                trigger_id=binding.id,
                                trigger_name=binding.name,
                                channel=binding.channel,
                                sender_id=sender_norm,
                                raw_sender_id=last.chat_id if last.is_group else last.sender_id,
                                reply_to_id=last.reply_to_id or last.chat_id or last.sender_id,
                                sender_name=display_sender_name,
                                is_owner=is_owner,
                                role_mode=role_mode,
                                subagent_handle=effective_subagent_handle,
                                role="assistant",
                                text=reply_text,
                                attachments=attachments,
                                duration_sec=round(time.time() - t_start, 2),
                                delivery_ok=True,
                            )
                            self._record_traffic({
                                "trigger_id": binding.id,
                                "channel": binding.channel,
                                "sender_id": sender_norm,
                                "is_owner": is_owner,
                                "direction": "outbound",
                                "target": route_target,
                                "text": reply_text[:500],
                            })
                            return {"status": "ok", "target": route_target, "subagent_handle": effective_subagent_handle, "thread_id": thread_id, "reply": reply_text, "result": extra_res}
                except Exception as exc:
                    logger.exception("Channel dispatch execution failed for %s: %s", binding.id, exc)
                    reply_text = f"Sorry, I ran into an internal error while processing your message: {exc}"

                if reply_text or attachments:
                    delivery = await self._deliver_reply(
                        binding,
                        last.reply_to_id or last.sender_id,
                        reply_text,
                        attachments,
                        skip_adapter_reply_if_missing,
                    )
                else:
                    delivery = {"ok": True, "note": "empty_reply"}

                if reply_text or attachments:
                    chat_store.record_message(
                        trigger_id=binding.id,
                        trigger_name=binding.name,
                        channel=binding.channel,
                        sender_id=sender_norm,
                        raw_sender_id=last.chat_id if last.is_group else last.sender_id,
                        reply_to_id=last.reply_to_id or last.chat_id or last.sender_id,
                        sender_name=display_sender_name,
                        is_owner=is_owner,
                        role_mode=role_mode,
                        subagent_handle=effective_subagent_handle,
                        role="assistant",
                        text=reply_text,
                        attachments=attachments,
                        steps=extra_res.get("steps") if isinstance(extra_res, dict) else None,
                        status_history=extra_res.get("status_history") if isinstance(extra_res, dict) else None,
                        model_thoughts=extra_res.get("thoughts") if isinstance(extra_res, dict) else None,
                        provider=str(extra_res.get("provider") or "") if isinstance(extra_res, dict) else "",
                        model=str(extra_res.get("model") or "") if isinstance(extra_res, dict) else "",
                        duration_sec=round(time.time() - t_start, 2),
                        delivery_ok=bool(delivery.get("ok", True)),
                        delivery_error=str(delivery.get("error") or ""),
                    )

                self._record_traffic({
                    "trigger_id": binding.id,
                    "channel": binding.channel,
                    "sender_id": sender_norm,
                    "is_owner": is_owner,
                    "direction": "outbound",
                    "target": f"{route_target}:{effective_subagent_handle}" if effective_subagent_handle else route_target,
                    "exclusive_route": exclusive_route_active,
                    "text": reply_text[:500],
                    "attachments": attachments,
                    "delivery_ok": delivery.get("ok", True),
                    "delivery_error": delivery.get("error", ""),
                })

                try:
                    from core.system_logs import record_system_log
                    deliv_ok = bool(delivery.get("ok", True))
                    record_system_log(
                        category="chat",
                        source=f"channel:{binding.channel}",
                        title=f"{display_sender_name} -> {route_target} ({binding.name})",
                        level="success" if deliv_ok else "warning",
                        status="delivered" if deliv_ok else "delivery_issue",
                        duration_ms=round((time.time() - t_start) * 1000.0, 2),
                        details={
                            "trigger_id": binding.id,
                            "thread_id": thread_id,
                            "trigger_name": binding.name,
                            "channel": binding.channel,
                            "sender_id": sender_norm,
                            "sender_name": display_sender_name,
                            "is_owner": is_owner,
                            "target": route_target,
                            "subagent_handle": effective_subagent_handle,
                            "exclusive_route": exclusive_route_active,
                            "inbound_text": combined_text[:1000],
                            "reply_text": reply_text[:1200],
                            "attachments": attachments,
                            "delivery": delivery,
                        },
                    )
                except Exception:
                    pass

                return {
                    "status": "ok",
                    "target": route_target,
                    "subagent_handle": effective_subagent_handle,
                    "exclusive_route": exclusive_route_active,
                    "thread_id": thread_id,
                    "is_owner": is_owner,
                    "sender_id": sender_norm,
                    "reply": reply_text,
                    "attachments": attachments,
                    "delivery": delivery,
                    "result": extra_res,
                }

    async def _deliver_reply(
        self,
        binding: TriggerBinding,
        recipient_id: str,
        text: str,
        attachments: List[str],
        skip_if_unstarted: bool = False,
    ) -> Dict[str, Any]:
        adapter = self.get_adapter(binding.id)
        if not adapter:
            if skip_if_unstarted:
                return {"ok": True, "simulated": True}
            secrets = self._store.get_secrets(binding.id)
            adapter = _build_adapter(binding, secrets, self.enqueue_inbound)
        return await adapter.send_reply(recipient_id, text, attachments=attachments)

    async def _execute_main_sam(
        self,
        binding: TriggerBinding,
        msg: UnifiedInboundMessage,
        sender_norm: str,
        thread_id: str,
        text: str,
        media_paths: List[str],
    ) -> Dict[str, Any]:
        """Execute a full Main SAM turn in a dedicated isolated ContextWindowManager for the verified owner."""
        orch = self._main_sam_orchestrator
        if orch is None:
            return {"reply": "Main SAM Orchestrator is not initialized.", "steps": []}

        from core.context_window_system import (
            ContextWindowManager,
            reset_scoped_context_manager,
            use_scoped_context_manager,
        )

        chat_store = get_channel_chat_store()
        prior_history = chat_store.get_recent_prompt_context(thread_id, limit=12, exclude_last=1)
        media_note = f"\n[Attached Media Files: {', '.join(media_paths)}]" if media_paths else ""
        caller_label = msg.sender_name or sender_norm or msg.sender_id
        prompt = (
            f"[Dedicated {binding.channel.upper()} Owner Channel | Trigger: {binding.name} ({binding.id})]\n"
            f"Verified Owner: {caller_label} (sender_id={sender_norm})\n"
            f"Note: This conversation is stored in your dedicated Channel Chats section separate from the desktop chat panel. "
            f"You have full access to all SAM tools, DevTools, subagents, files, terminal, and automations.\n"
            f"### Previous Messages in This {binding.channel.upper()} Thread:\n{prior_history}\n\n"
            f"### New Message From {caller_label}:\n{text}{media_note}"
        )
        final_answer = ""
        steps: List[Dict[str, Any]] = []
        status_history: List[str] = []
        thoughts: List[str] = []
        provider = ""
        model = ""

        async with self._main_sam_lock:
            ctx_dir = chat_store.get_sam_context_dir(thread_id)
            scoped_mgr = ContextWindowManager(base_dir=str(ctx_dir))
            tok = use_scoped_context_manager(scoped_mgr)
            try:
                async for ev in orch.process(prompt):
                    etype = ev.get("type")
                    if ev.get("provider"):
                        provider = str(ev["provider"])
                    if ev.get("model"):
                        model = str(ev["model"])
                    if etype == "status":
                        st_txt = str(ev.get("data") or ev.get("message") or "").strip()
                        if st_txt and st_txt not in status_history:
                            status_history.append(st_txt)
                        th_txt = str(ev.get("thought") or "").strip()
                        if th_txt and th_txt not in thoughts:
                            thoughts.append(th_txt)
                    elif etype == "step" and isinstance(ev.get("step"), dict):
                        steps.append(ev["step"])
                    elif etype == "complete":
                        final_answer = str(ev.get("text") or ev.get("data") or ev.get("content") or "").strip()
                        if isinstance(ev.get("steps"), list) and ev["steps"]:
                            steps = list(ev["steps"])
                    elif etype == "error":
                        final_answer = f"Main SAM error: {ev.get('data') or ev.get('text') or 'Unknown error'}"
                    elif etype == "chunk" and not final_answer:
                        final_answer = str(ev.get("text") or ev.get("data") or "").strip()
            finally:
                reset_scoped_context_manager(tok)

        return {
            "reply": final_answer or "Done.",
            "steps": steps,
            "status_history": status_history,
            "thoughts": thoughts,
            "provider": provider,
            "model": model,
        }

    async def _execute_subagent(
        self,
        binding: TriggerBinding,
        msg: UnifiedInboundMessage,
        sender_norm: str,
        thread_id: str,
        text: str,
        media_paths: List[str],
        *,
        subagent_handle: Optional[str] = None,
    ) -> Dict[str, Any]:
        from subagents.runtime import get_subagent_runtime

        rt = get_subagent_runtime()
        effective_handle = str(subagent_handle if subagent_handle is not None else binding.subagent_handle).strip()
        if not effective_handle:
            return {"status": "failed", "summary": "No subagent handle assigned for this chat."}
        sender_key = f"{binding.id}:{binding.channel}:{sender_norm}"
        caller_label = msg.sender_name or sender_norm
        prior_ctx = get_channel_chat_store().get_recent_prompt_context(thread_id, limit=12, exclude_last=1)
        group_note = (
            f"Group chat: `{msg.chat_id}` (message sent by {caller_label}, id=`{msg.sender_id}`). "
            "You were explicitly mentioned — reply directly to the group concisely.\n"
            if msg.is_group
            else f"Caller: {caller_label} (id=`{sender_norm}`).\n"
        )
        res = await rt.run(
            handle=effective_handle,
            task=text,
            input_files=media_paths,
            extra_context=(
                f"Inbound message via `{binding.channel}` channel '{binding.name}'.\n"
                f"{group_note}"
                f"Recent conversation transcript:\n{prior_ctx}\n\n"
                "Reply naturally, accurately, and concisely."
            ),
            sender_key=sender_key,
            sender_label=caller_label if not msg.is_group else f"group:{msg.chat_id}",
            channel=binding.channel,
        )
        return res

    async def _execute_chatbot(
        self,
        binding: TriggerBinding,
        msg: UnifiedInboundMessage,
        sender_norm: str,
        thread_id: str,
        text: str,
        media_paths: List[str],
    ) -> Dict[str, Any]:
        """Safe conversational chatbot mode for non-owner WhatsApp/Telegram/Webhook callers."""
        from core.gemini_client import GeminiClient
        from memory.episodic_graph import EpisodicMemory

        caller_label = msg.sender_name or sender_norm
        chat_store = get_channel_chat_store()
        prior_ctx = chat_store.get_recent_prompt_context(thread_id, limit=14, exclude_last=1)

        ep_dir = Path.home() / ".sam" / "channel_chats" / "chatbot_memory"
        ep_dir.mkdir(parents=True, exist_ok=True)
        episodic = EpisodicMemory(db_dir=str(ep_dir))
        scope_key = f"sender:{binding.id}:{binding.channel}:{sender_norm}"
        recalled = episodic.recall(text, top_k=4, scopes=[scope_key])
        recalled_txt = episodic.format_recalled_nodes(recalled) if recalled else "(No long-term facts saved for this caller yet)"

        client = GeminiClient()
        sys_inst = (
            f"You are SAM Chatbot responding via {binding.channel} ('{binding.name}').\n"
            f"You are chatting with external user: {caller_label} (sender_id={sender_norm}).\n"
            "You are in safe external Chatbot mode: answer helpfully using conversation history and caller facts, "
            "and NEVER claim to run shell commands, inspect owner desktop files, or access internal owner systems."
        )
        media_note = f"\n[Attached files: {', '.join(media_paths)}]" if media_paths else ""
        prompt = (
            f"### Recalled Facts About {caller_label}\n{recalled_txt}\n\n"
            f"### Previous Messages in This Chat\n{prior_ctx}\n\n"
            f"### Latest Message From {caller_label}\n{text}{media_note}"
        )
        turn = await client.generate_turn(
            messages=[{"role": "user", "text": prompt}],
            system_instruction=sys_inst,
            tool_schemas=None,
            thinking_budget=512,
        )
        reply = str(turn.get("text") or turn.get("error") or "Hi! How can I help you today?").strip()
        try:
            episodic.add_chat_message("user", text.strip(), scope=scope_key)
            episodic.add_chat_message("assistant", reply, scope=scope_key)
        except Exception:
            pass
        return {
            "reply": reply,
            "provider": turn.get("provider", client.provider),
            "model": turn.get("model", client.model),
            "thoughts": [str(turn.get("thoughts") or "").strip()] if turn.get("thoughts") else [],
        }

    async def send_manual_thread_reply(self, thread_id: str, text: str) -> Dict[str, Any]:
        """Deliver a manual human operator message from the Channel Chats GUI out to WhatsApp/Telegram."""
        chat_store = get_channel_chat_store()
        th = chat_store.get_thread(thread_id)
        if not th:
            return {"status": "failed", "error": "Channel chat thread not found."}
        binding = self._store.get_binding(str(th.get("trigger_id") or ""))
        if not binding:
            return {"status": "failed", "error": "Trigger binding for this chat thread no longer exists."}
        target = str(th.get("reply_to_id") or th.get("raw_sender_id") or th.get("sender_id") or "").strip()
        delivery = await self._deliver_reply(binding, target, text, [], skip_if_unstarted=False)
        rec = chat_store.record_message(
            trigger_id=binding.id,
            trigger_name=binding.name,
            channel=binding.channel,
            sender_id=str(th.get("sender_id") or ""),
            raw_sender_id=str(th.get("raw_sender_id") or ""),
            reply_to_id=target,
            sender_name=str(th.get("sender_name") or ""),
            is_owner=bool(th.get("is_owner")),
            role_mode=str(th.get("role_mode") or "chatbot"),
            subagent_handle=str(th.get("subagent_handle") or ""),
            role="assistant",
            text=text,
            delivery_ok=bool(delivery.get("ok", True)),
            delivery_error=str(delivery.get("error") or ""),
        )
        return {"status": "ok" if delivery.get("ok", True) else "delivery_failed", "delivery": delivery, **rec}

    async def simulate_thread_message(self, thread_id: str, text: str) -> Dict[str, Any]:
        """Simulate a new inbound message from this thread's caller to test Owner SAM or Chatbot response."""
        th = get_channel_chat_store().get_thread(thread_id)
        if not th:
            return {"status": "failed", "error": "Channel chat thread not found."}
        inbound = UnifiedInboundMessage(
            trigger_id=str(th["trigger_id"]),
            channel=th["channel"],
            message_id=f"ui_{uuid.uuid4().hex[:10]}",
            sender_id=str(th.get("raw_sender_id") or th.get("sender_id") or ""),
            sender_name=str(th.get("sender_name") or th.get("sender_id") or ""),
            chat_id=str(th.get("reply_to_id") or th.get("raw_sender_id") or th.get("sender_id") or ""),
            reply_to_id=str(th.get("reply_to_id") or th.get("raw_sender_id") or th.get("sender_id") or ""),
            text=text,
            timestamp=time.time(),
        )
        return await self.process_immediate(inbound)

    async def _execute_samscript(
        self,
        binding: TriggerBinding,
        msg: UnifiedInboundMessage,
        sender_norm: str,
        is_owner: bool,
        text: str,
        media_paths: List[str],
    ) -> Dict[str, Any]:
        from automations.executor import execute_samscript_stream
        from automations.store import get_workflow

        wf = get_workflow(binding.workflow_id)
        if not wf:
            return {"status": "failed", "reply": f"Workflow '{binding.workflow_id}' not found."}

        channel_context: Dict[str, Any] = {
            "trigger_id": binding.id,
            "channel": binding.channel,
            "sender_id": sender_norm,
            "raw_sender_id": msg.sender_id,
            "sender_name": msg.sender_name or sender_norm,
            "chat_id": msg.chat_id,
            "reply_to_id": msg.reply_to_id or msg.sender_id,
            "is_owner": is_owner,
            "replied": False,
            "last_reply_text": "",
            "last_attachments": [],
        }
        initial_inputs: Dict[str, str] = {
            "trigger_id": binding.id,
            "channel": binding.channel,
            "sender_id": sender_norm,
            "sender_name": msg.sender_name or sender_norm,
            "message_text": text,
            "text": text,
            "media_path": media_paths[0] if media_paths else "",
            "media_paths": json.dumps(media_paths),
            "chat_id": msg.chat_id,
            "is_owner": "true" if is_owner else "false",
            "webhook_body": json.dumps(msg.raw_payload, ensure_ascii=False),
            "webhook_headers": json.dumps(msg.headers, ensure_ascii=False),
            "webhook_query": json.dumps(msg.query_params, ensure_ascii=False),
        }

        final_vars: Dict[str, Any] = {}
        final_remark = ""
        async for ev in execute_samscript_stream(
            wf,
            initial_inputs=initial_inputs,
            start_node_id=binding.start_node_id or None,
            channel_context=channel_context,
        ):
            if ev.get("type") == "run_completed":
                final_vars = ev.get("variables") or {}
                final_remark = str(ev.get("remark") or "")

        reply_txt = (
            channel_context.get("last_reply_text")
            or str(final_vars.get("reply_text") or final_vars.get("subagent_reply") or final_remark or "")
        )
        return {
            "status": "ok",
            "reply": reply_txt,
            "attachments": list(channel_context.get("last_attachments") or []),
            "already_replied": bool(channel_context.get("replied")),
            "variables": final_vars,
            "remark": final_remark,
        }


_DISPATCHER = ChannelDispatcher()


def get_channel_dispatcher() -> ChannelDispatcher:
    return _DISPATCHER
