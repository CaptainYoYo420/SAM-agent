from __future__ import annotations

import hmac
import json
from typing import Any, Dict, List, Optional

import httpx

from channels.adapters.base import BaseChannelAdapter, split_text_chunks, verify_hmac_sha256
from channels.models import UnifiedInboundMessage


_IG_GRAPH_BASE = "https://graph.facebook.com/v21.0"


class InstagramAdapter(BaseChannelAdapter):
    """Meta Instagram Messaging API adapter (webhook verify, anti-echo, & Graph DM replies)."""

    @property
    def _access_token(self) -> str:
        return str(self.secrets.get("access_token") or "").strip()

    @property
    def _verify_token(self) -> str:
        return str(self.secrets.get("verify_token") or "").strip()

    @property
    def _app_secret(self) -> str:
        return str(self.secrets.get("app_secret") or "").strip()

    async def start(self) -> None:
        self._running = True
        if not self._access_token:
            self._state = "needs_credentials"
            self._last_error = "Requires Instagram / Meta Page Access Token."
        else:
            self._state = "webhook_ready"
            self._last_error = ""

    async def handle_webhook_get(self, query_params: Dict[str, str]) -> tuple[int, str]:
        mode = str(query_params.get("hub.mode") or "")
        token = str(query_params.get("hub.verify_token") or "")
        challenge = str(query_params.get("hub.challenge") or "")
        if mode == "subscribe" and challenge:
            if self._verify_token and not hmac.compare_digest(token, self._verify_token):
                return 403, "Invalid verify_token"
            return 200, challenge
        return 400, "Missing hub.challenge"

    async def handle_webhook_post(
        self,
        body_bytes: bytes,
        headers: Dict[str, str],
        query_params: Dict[str, str],
    ) -> tuple[int, Dict[str, Any]]:
        low_headers = {k.lower(): v for k, v in headers.items()}
        if self._app_secret:
            sig = low_headers.get("x-hub-signature-256") or ""
            if not verify_hmac_sha256(body_bytes, sig, self._app_secret):
                return 401, {"ok": False, "error": "Invalid X-Hub-Signature-256"}

        try:
            payload = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            return 400, {"ok": False, "error": "Invalid JSON body"}

        dispatched = 0
        for entry in payload.get("entry") or []:
            for event in entry.get("messaging") or []:
                if not isinstance(event, dict):
                    continue
                msg_obj = event.get("message") or {}
                if msg_obj.get("is_echo"):
                    continue
                sender_id = str((event.get("sender") or {}).get("id") or "").strip()
                if not sender_id:
                    continue
                text = str(msg_obj.get("text") or "").strip()
                attachments = msg_obj.get("attachments") or []
                if not text and attachments:
                    text = f"[Instagram attachment(s): {len(attachments)}]"
                if not text:
                    continue
                msg_id = str(msg_obj.get("mid") or f"ig_{sender_id}_{event.get('timestamp', '')}")
                inbound = UnifiedInboundMessage(
                    trigger_id=self.binding.id,
                    channel="instagram",
                    message_id=msg_id,
                    sender_id=sender_id,
                    sender_name=sender_id,
                    chat_id=sender_id,
                    reply_to_id=sender_id,
                    text=text,
                    raw_payload=event,
                )
                await self.on_inbound(inbound)
                dispatched += 1

        return 200, {"ok": True, "dispatched": dispatched}

    async def send_reply(
        self,
        recipient_id: str,
        text: str,
        attachments: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if not self._access_token:
            return {"ok": False, "error": "Missing Instagram access_token."}
        target = self.binding.instagram_page_id.strip() or "me"
        url = f"{_IG_GRAPH_BASE}/{target}/messages"
        results: List[Dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=25.0) as client:
            for chunk in split_text_chunks(text, max_len=950):
                if not chunk:
                    continue
                r = await client.post(
                    url,
                    params={"access_token": self._access_token},
                    json={"recipient": {"id": recipient_id}, "message": {"text": chunk}},
                )
                try:
                    results.append(r.json())
                except Exception:
                    results.append({"status_code": r.status_code})
        has_err = any("error" in x for x in results if isinstance(x, dict))
        return {"ok": not has_err, "responses": results}
