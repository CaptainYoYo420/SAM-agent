from __future__ import annotations

import hmac
import json
import uuid
from typing import Any, Dict, List, Optional

from channels.adapters.base import BaseChannelAdapter, verify_hmac_sha256
from channels.models import UnifiedInboundMessage


class GenericWebhookAdapter(BaseChannelAdapter):
    """HTTP webhook receiver supporting shared secret Bearer tokens or HMAC-SHA256 signatures."""

    async def handle_webhook_get(self, query_params: Dict[str, str]) -> tuple[int, str]:
        verify_tok = self.secrets.get("verify_token", "")
        if query_params.get("hub.challenge"):
            if verify_tok and not hmac.compare_digest(str(query_params.get("hub.verify_token") or ""), verify_tok):
                return 403, "Invalid verify token"
            return 200, str(query_params["hub.challenge"])
        return 200, json.dumps({"ok": True, "trigger_id": self.binding.id, "channel": "webhook"})

    async def handle_webhook_post(
        self,
        body_bytes: bytes,
        headers: Dict[str, str],
        query_params: Dict[str, str],
    ) -> tuple[int, Dict[str, Any]]:
        low_headers = {k.lower(): v for k, v in headers.items()}
        wh_secret = self.secrets.get("webhook_secret", "")

        if wh_secret:
            sig = low_headers.get("x-hub-signature-256") or low_headers.get("x-webhook-signature") or ""
            bearer = low_headers.get("authorization", "")
            hdr_tok = low_headers.get("x-webhook-secret", "")
            q_tok = query_params.get("token", "")
            sig_ok = bool(sig and verify_hmac_sha256(body_bytes, sig, wh_secret))
            tok_ok = any(
                cand and hmac.compare_digest(cand, wh_secret)
                for cand in (hdr_tok, q_tok, bearer.removeprefix("Bearer ").strip() if bearer.startswith("Bearer ") else "")
            )
            if not (sig_ok or tok_ok):
                return 401, {"ok": False, "error": "Invalid webhook signature or secret."}

        try:
            payload = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
            if not isinstance(payload, dict):
                payload = {"payload": payload}
        except Exception:
            payload = {"raw_text": body_bytes.decode("utf-8", errors="replace")}

        sender_id = str(
            payload.get("sender_id")
            or payload.get("user_id")
            or payload.get("from")
            or payload.get("phone")
            or payload.get("email")
            or query_params.get("sender_id")
            or "webhook_caller"
        ).strip()
        sender_name = str(payload.get("sender_name") or payload.get("name") or sender_id).strip()
        msg_id = str(payload.get("message_id") or payload.get("event_id") or f"wh_{uuid.uuid4().hex[:10]}")
        text = str(
            payload.get("message")
            or payload.get("text")
            or payload.get("prompt")
            or payload.get("query")
            or ""
        ).strip()
        if not text:
            text = json.dumps(payload, ensure_ascii=False)

        msg = UnifiedInboundMessage(
            trigger_id=self.binding.id,
            channel="webhook",
            message_id=msg_id,
            sender_id=sender_id,
            sender_name=sender_name,
            chat_id=str(payload.get("chat_id") or sender_id),
            reply_to_id=str(payload.get("reply_to") or sender_id),
            text=text,
            raw_payload=payload,
            headers=low_headers,
            query_params=query_params,
        )
        await self.on_inbound(msg)
        return 200, {"ok": True, "accepted": True, "message_id": msg_id}

    async def send_reply(
        self,
        recipient_id: str,
        text: str,
        attachments: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        callback_url = str((self.binding.extra_config or {}).get("callback_url") or "").strip()
        if not callback_url:
            return {"ok": True, "recorded_only": True, "reply": text}
        try:
            import httpx

            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    callback_url,
                    json={
                        "trigger_id": self.binding.id,
                        "recipient_id": recipient_id,
                        "text": text,
                        "attachments": attachments or [],
                    },
                )
            return {"ok": resp.is_success, "status_code": resp.status_code}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
