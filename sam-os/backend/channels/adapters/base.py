from __future__ import annotations

import hashlib
import hmac
from pathlib import Path
from typing import Any, Callable, Coroutine, Dict, List, Optional

from channels.models import TriggerBinding, UnifiedInboundMessage


InboundCallback = Callable[[UnifiedInboundMessage], Coroutine[Any, Any, None]]


def verify_hmac_sha256(body_bytes: bytes, signature_header: str, secret: str) -> bool:
    """Verify `sha256=<hex>` webhook signatures (Meta WhatsApp/Instagram & generic HMAC)."""
    if not secret:
        return True
    sig = str(signature_header or "").strip()
    if not sig:
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig.lower(), expected.lower())


def sender_scratch_dir(trigger_id: str, sender_id: str) -> Path:
    safe_tid = "".join(c for c in trigger_id if c.isalnum() or c in ("_", "-")) or "trigger"
    safe_sid = "".join(c for c in sender_id if c.isalnum() or c in ("_", "-", ".")) or "anon"
    p = Path.home() / ".sam" / "trigger_sessions" / safe_tid / safe_sid[:64] / "media"
    p.mkdir(parents=True, exist_ok=True)
    return p


def split_text_chunks(text: str, max_len: int = 3800) -> List[str]:
    clean = str(text or "").strip()
    if not clean:
        return [""]
    if len(clean) <= max_len:
        return [clean]
    chunks: List[str] = []
    while clean:
        if len(clean) <= max_len:
            chunks.append(clean)
            break
        split_at = clean.rfind("\n", 0, max_len)
        if split_at < max_len // 2:
            split_at = clean.rfind(" ", 0, max_len)
        if split_at < max_len // 3:
            split_at = max_len
        chunks.append(clean[:split_at].rstrip())
        clean = clean[split_at:].lstrip()
    return chunks


class BaseChannelAdapter:
    """Common async interface implemented by every webhook/messaging transport."""

    def __init__(
        self,
        binding: TriggerBinding,
        secrets: Dict[str, str],
        on_inbound: InboundCallback,
    ) -> None:
        self.binding = binding
        self.secrets = secrets
        self.on_inbound = on_inbound
        self._running = False
        self._last_error = ""
        self._state = "stopped"

    def update_config(self, binding: TriggerBinding, secrets: Dict[str, str]) -> None:
        self.binding = binding
        self.secrets = secrets

    async def start(self) -> None:
        self._running = True
        self._state = "ready"

    async def stop(self) -> None:
        self._running = False
        self._state = "stopped"

    def status_info(self) -> Dict[str, Any]:
        return {
            "trigger_id": self.binding.id,
            "channel": self.binding.channel,
            "running": self._running,
            "state": self._state,
            "last_error": self._last_error,
        }

    async def handle_webhook_get(self, query_params: Dict[str, str]) -> tuple[int, str]:
        return 405, "GET verification not applicable for this channel."

    async def handle_webhook_post(
        self,
        body_bytes: bytes,
        headers: Dict[str, str],
        query_params: Dict[str, str],
    ) -> tuple[int, Dict[str, Any]]:
        return 405, {"ok": False, "error": "POST webhook not supported for this channel."}

    async def send_reply(
        self,
        recipient_id: str,
        text: str,
        attachments: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        return {"ok": True, "note": "No outbound transport configured."}

    async def logout(self) -> Dict[str, Any]:
        return {"ok": True}
