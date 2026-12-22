from __future__ import annotations

import asyncio
import hmac
import json
import mimetypes
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from channels.adapters.base import BaseChannelAdapter, sender_scratch_dir, split_text_chunks
from channels.models import UnifiedInboundMessage


class TelegramAdapter(BaseChannelAdapter):
    """Telegram Bot API adapter supporting zero-tunnel `getUpdates` long polling and webhooks."""

    def __init__(self, binding, secrets, on_inbound) -> None:
        super().__init__(binding, secrets, on_inbound)
        self._poll_task: Optional[asyncio.Task] = None
        self._offset: int = 0
        self._bot_username: str = ""

    @property
    def _token(self) -> str:
        return str(self.secrets.get("bot_token") or "").strip()

    def _api_url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self._token}/{method}"

    async def start(self) -> None:
        if self._poll_task and not self._poll_task.done():
            return
        self._running = True
        self._last_error = ""
        if not self._token:
            self._state = "missing_token"
            self._last_error = "Missing Telegram bot_token."
            return
        if self.binding.telegram_mode == "polling":
            self._state = "connecting"
            self._poll_task = asyncio.create_task(self._poll_loop())
        else:
            self._state = "webhook_ready"

    async def stop(self) -> None:
        self._running = False
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
        self._poll_task = None
        self._state = "stopped"

    def status_info(self) -> Dict[str, Any]:
        info = super().status_info()
        info["bot_username"] = self._bot_username
        info["mode"] = self.binding.telegram_mode
        return info

    async def _poll_loop(self) -> None:
        backoff = 1.5
        async with httpx.AsyncClient(timeout=40.0) as client:
            # Verify bot identity via getMe
            try:
                me_resp = await client.get(self._api_url("getMe"))
                me_data = me_resp.json()
                if me_data.get("ok"):
                    self._bot_username = str((me_data.get("result") or {}).get("username") or "")
                    # Ensure any stale webhook is cleared so getUpdates receives events
                    await client.post(self._api_url("deleteWebhook"), json={"drop_pending_updates": False})
                    self._state = "connected"
                else:
                    self._state = "error"
                    self._last_error = str(me_data.get("description") or "Telegram getMe failed.")
            except Exception as exc:
                self._state = "error"
                self._last_error = str(exc)

            while self._running:
                try:
                    resp = await client.get(
                        self._api_url("getUpdates"),
                        params={"offset": self._offset, "timeout": 25, "allowed_updates": json.dumps(["message"])},
                    )
                    data = resp.json()
                    if not data.get("ok"):
                        self._state = "error"
                        self._last_error = str(data.get("description") or f"HTTP {resp.status_code}")
                        await asyncio.sleep(min(15.0, backoff))
                        backoff = min(15.0, backoff * 1.5)
                        continue

                    self._state = "connected"
                    self._last_error = ""
                    backoff = 1.5
                    for update in data.get("result") or []:
                        upd_id = int(update.get("update_id") or 0)
                        if upd_id >= self._offset:
                            self._offset = upd_id + 1
                        await self._dispatch_update(client, update)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._last_error = str(exc)
                    await asyncio.sleep(min(15.0, backoff))
                    backoff = min(15.0, backoff * 1.5)

    async def handle_webhook_post(
        self,
        body_bytes: bytes,
        headers: Dict[str, str],
        query_params: Dict[str, str],
    ) -> tuple[int, Dict[str, Any]]:
        low_headers = {k.lower(): v for k, v in headers.items()}
        wh_secret = self.secrets.get("webhook_secret", "")
        if wh_secret:
            hdr_tok = low_headers.get("x-telegram-bot-api-secret-token", "")
            if not hmac.compare_digest(hdr_tok, wh_secret):
                return 401, {"ok": False, "error": "Invalid Telegram webhook secret header."}
        try:
            update = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            return 400, {"ok": False, "error": "Invalid JSON"}

        async with httpx.AsyncClient(timeout=20.0) as client:
            await self._dispatch_update(client, update)
        return 200, {"ok": True}

    async def _download_tg_file(self, client: httpx.AsyncClient, file_id: str, dest_dir: Path, fallback_name: str) -> Optional[str]:
        try:
            r = await client.get(self._api_url("getFile"), params={"file_id": file_id})
            j = r.json()
            fpath = (j.get("result") or {}).get("file_path")
            if not fpath:
                return None
            dl = await client.get(f"https://api.telegram.org/file/bot{self._token}/{fpath}")
            if not dl.is_success:
                return None
            ext = Path(fpath).suffix or Path(fallback_name).suffix
            out_path = dest_dir / f"{Path(fallback_name).stem}_{file_id[:8]}{ext}"
            out_path.write_bytes(dl.content)
            return str(out_path)
        except Exception:
            return None

    async def _dispatch_update(self, client: httpx.AsyncClient, update: Dict[str, Any]) -> None:
        msg_obj = update.get("message") or update.get("edited_message")
        if not isinstance(msg_obj, dict):
            return
        chat = msg_obj.get("chat") or {}
        sender = msg_obj.get("from") or {}
        if sender.get("is_bot"):
            return

        chat_type = str(chat.get("type") or "private")
        is_group = chat_type in ("group", "supergroup", "channel")
        sender_id = str(sender.get("id") or chat.get("id") or "").strip()
        chat_id = str(chat.get("id") or sender_id).strip()
        sender_name = " ".join(filter(None, [sender.get("first_name"), sender.get("last_name")])).strip()
        if not sender_name:
            sender_name = str(sender.get("username") or sender_id)

        text = str(msg_obj.get("text") or msg_obj.get("caption") or "").strip()
        media_paths: List[str] = []
        dest_dir = sender_scratch_dir(self.binding.id, sender_id)

        if msg_obj.get("photo"):
            largest = msg_obj["photo"][-1]
            p = await self._download_tg_file(client, largest["file_id"], dest_dir, "photo.jpg")
            if p:
                media_paths.append(p)
        elif msg_obj.get("voice"):
            p = await self._download_tg_file(client, msg_obj["voice"]["file_id"], dest_dir, "voice.ogg")
            if p:
                media_paths.append(p)
        elif msg_obj.get("audio"):
            fn = msg_obj["audio"].get("file_name") or "audio.mp3"
            p = await self._download_tg_file(client, msg_obj["audio"]["file_id"], dest_dir, fn)
            if p:
                media_paths.append(p)
        elif msg_obj.get("document"):
            fn = msg_obj["document"].get("file_name") or "document.bin"
            p = await self._download_tg_file(client, msg_obj["document"]["file_id"], dest_dir, fn)
            if p:
                media_paths.append(p)

        if not text and not media_paths:
            return
        if not text and media_paths:
            text = f"[Sent media attachment: {', '.join(Path(m).name for m in media_paths)}]"

        inbound = UnifiedInboundMessage(
            trigger_id=self.binding.id,
            channel="telegram",
            message_id=f"tg_{chat_id}_{msg_obj.get('message_id')}",
            sender_id=sender_id,
            sender_name=sender_name,
            chat_id=chat_id,
            reply_to_id=chat_id,
            text=text,
            media_paths=media_paths,
            is_group=is_group,
            raw_payload=update,
        )
        await self.on_inbound(inbound)

    async def send_reply(
        self,
        recipient_id: str,
        text: str,
        attachments: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if not self._token:
            return {"ok": False, "error": "Missing Telegram bot_token."}
        chat_id = str(recipient_id).strip()
        results: List[Dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=30.0) as client:
            for chunk in split_text_chunks(text, max_len=3800):
                if not chunk:
                    continue
                r = await client.post(self._api_url("sendMessage"), json={"chat_id": chat_id, "text": chunk})
                results.append(r.json())

            for fpath in attachments or []:
                p = Path(fpath)
                if not p.exists() or not p.is_file():
                    continue
                mime, _ = mimetypes.guess_type(str(p))
                method = "sendDocument"
                field = "document"
                if mime and mime.startswith("image/"):
                    method, field = "sendPhoto", "photo"
                elif mime and mime.startswith("audio/"):
                    method, field = "sendAudio", "audio"
                elif mime and mime.startswith("video/"):
                    method, field = "sendVideo", "video"
                with p.open("rb") as fh:
                    r = await client.post(
                        self._api_url(method),
                        data={"chat_id": chat_id},
                        files={field: (p.name, fh, mime or "application/octet-stream")},
                    )
                results.append(r.json())
        ok = all(bool(item.get("ok")) for item in results) if results else True
        return {"ok": ok, "responses": results}
