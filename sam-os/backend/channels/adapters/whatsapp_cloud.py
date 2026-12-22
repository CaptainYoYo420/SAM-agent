from __future__ import annotations

import hmac
import json
import mimetypes
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from channels.adapters.base import BaseChannelAdapter, sender_scratch_dir, split_text_chunks, verify_hmac_sha256
from channels.models import UnifiedInboundMessage


_GRAPH_BASE = "https://graph.facebook.com/v21.0"


class WhatsAppCloudAdapter(BaseChannelAdapter):
    """Official Meta WhatsApp Business Cloud API adapter (webhook verify, HMAC check, media & replies)."""

    @property
    def _access_token(self) -> str:
        return str(self.secrets.get("access_token") or "").strip()

    @property
    def _verify_token(self) -> str:
        return str(self.secrets.get("verify_token") or "").strip()

    @property
    def _app_secret(self) -> str:
        return str(self.secrets.get("app_secret") or "").strip()

    @property
    def _phone_number_id(self) -> str:
        return str(self.binding.whatsapp_phone_number_id or "").strip()

    async def start(self) -> None:
        self._running = True
        if not self._access_token or not self._phone_number_id:
            self._state = "needs_credentials"
            self._last_error = "Requires WhatsApp Phone Number ID & Meta Access Token."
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

    async def _download_wa_media(self, client: httpx.AsyncClient, media_id: str, dest_dir: Path, ext_hint: str = "") -> Optional[str]:
        if not self._access_token or not media_id:
            return None
        try:
            headers = {"Authorization": f"Bearer {self._access_token}"}
            meta = (await client.get(f"{_GRAPH_BASE}/{media_id}", headers=headers)).json()
            url = meta.get("url")
            if not url:
                return None
            mime = str(meta.get("mime_type") or "")
            ext = ext_hint or mimetypes.guess_extension(mime) or ".bin"
            dl = await client.get(url, headers=headers)
            if not dl.is_success:
                return None
            out = dest_dir / f"wa_{media_id[:12]}{ext}"
            out.write_bytes(dl.content)
            return str(out)
        except Exception:
            return None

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
        async with httpx.AsyncClient(timeout=25.0) as client:
            for entry in payload.get("entry") or []:
                for change in entry.get("changes") or []:
                    val = change.get("value") or {}
                    contacts = {
                        str(c.get("wa_id") or ""): str(((c.get("profile") or {}).get("name")) or "")
                        for c in (val.get("contacts") or [])
                        if isinstance(c, dict)
                    }
                    messages = val.get("messages") or []
                    for m in messages:
                        if not isinstance(m, dict):
                            continue
                        sender_id = str(m.get("from") or "").strip()
                        if not sender_id:
                            continue
                        msg_id = str(m.get("id") or "")
                        mtype = str(m.get("type") or "text")
                        sender_name = contacts.get(sender_id) or sender_id
                        text = ""
                        media_paths: List[str] = []
                        dest_dir = sender_scratch_dir(self.binding.id, sender_id)

                        if mtype == "text":
                            text = str((m.get("text") or {}).get("body") or "").strip()
                        elif mtype == "interactive":
                            inter = m.get("interactive") or {}
                            btn = inter.get("button_reply") or inter.get("list_reply") or {}
                            text = str(btn.get("title") or btn.get("id") or "").strip()
                        elif mtype in ("image", "audio", "voice", "document", "video"):
                            media_obj = m.get(mtype) or {}
                            text = str(media_obj.get("caption") or "").strip()
                            fn = str(media_obj.get("filename") or "")
                            ext_hint = Path(fn).suffix if fn else ""
                            saved = await self._download_wa_media(client, str(media_obj.get("id") or ""), dest_dir, ext_hint)
                            if saved:
                                media_paths.append(saved)

                        if not text and not media_paths:
                            continue
                        if not text and media_paths:
                            text = f"[Sent {mtype} attachment: {', '.join(Path(p).name for p in media_paths)}]"

                        inbound = UnifiedInboundMessage(
                            trigger_id=self.binding.id,
                            channel="whatsapp_cloud",
                            message_id=msg_id or f"wacloud_{sender_id}_{m.get('timestamp', '')}",
                            sender_id=sender_id,
                            sender_name=sender_name,
                            chat_id=sender_id,
                            reply_to_id=sender_id,
                            text=text,
                            media_paths=media_paths,
                            raw_payload=m,
                        )
                        await self.on_inbound(inbound)
                        dispatched += 1

        self._state = "connected" if dispatched else self._state
        return 200, {"ok": True, "dispatched": dispatched}

    async def send_reply(
        self,
        recipient_id: str,
        text: str,
        attachments: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if not self._access_token or not self._phone_number_id:
            return {"ok": False, "error": "Missing WhatsApp Cloud access_token or phone_number_id."}
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }
        to_clean = "".join(ch for ch in str(recipient_id) if ch.isdigit()) or str(recipient_id).strip()
        url = f"{_GRAPH_BASE}/{self._phone_number_id}/messages"
        responses: List[Dict[str, Any]] = []

        async with httpx.AsyncClient(timeout=30.0) as client:
            for chunk in split_text_chunks(text, max_len=3800):
                if not chunk:
                    continue
                body = {
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": to_clean,
                    "type": "text",
                    "text": {"preview_url": False, "body": chunk},
                }
                r = await client.post(url, headers=headers, json=body)
                try:
                    responses.append(r.json())
                except Exception:
                    responses.append({"status_code": r.status_code})

            # Upload & send media attachments via Meta Media endpoint
            for fpath in attachments or []:
                p = Path(fpath)
                if not p.exists() or not p.is_file():
                    continue
                mime, _ = mimetypes.guess_type(str(p))
                mime = mime or "application/octet-stream"
                wa_type = "document"
                if mime.startswith("image/"):
                    wa_type = "image"
                elif mime.startswith("audio/"):
                    wa_type = "audio"
                elif mime.startswith("video/"):
                    wa_type = "video"
                with p.open("rb") as fh:
                    up = await client.post(
                        f"{_GRAPH_BASE}/{self._phone_number_id}/media",
                        headers={"Authorization": f"Bearer {self._access_token}"},
                        data={"messaging_product": "whatsapp"},
                        files={"file": (p.name, fh, mime)},
                    )
                up_json = up.json()
                media_id = up_json.get("id")
                if media_id:
                    msg_body: Dict[str, Any] = {
                        "messaging_product": "whatsapp",
                        "to": to_clean,
                        "type": wa_type,
                        wa_type: {"id": media_id},
                    }
                    if wa_type == "document":
                        msg_body[wa_type]["filename"] = p.name
                    r = await client.post(url, headers=headers, json=msg_body)
                    responses.append(r.json())

        has_err = any("error" in item for item in responses if isinstance(item, dict))
        return {"ok": not has_err, "responses": responses}
