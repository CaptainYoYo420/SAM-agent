from __future__ import annotations

import re
import time
import uuid
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


ChannelType = Literal["webhook", "telegram", "whatsapp_cloud", "whatsapp_qr", "instagram"]
RoutingMode = Literal[
    "subagent_multiuser",
    "main_sam_owner_only",
    "hybrid_owner_and_subagent",
    "samscript_workflow",
]
UnauthorizedPolicy = Literal["ignore", "fixed_reply", "subagent", "chatbot"]


def normalize_trigger_id(raw: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]", "_", str(raw or "").strip().lower())
    clean = re.sub(r"_+", "_", clean).strip("_-")
    return clean or f"trig_{uuid.uuid4().hex[:8]}"


def normalize_sender_id(channel: str, raw_sender: str) -> str:
    """
    Normalize channel sender identities consistently for owner matching and HippoGraph isolation.
    - WhatsApp Cloud / QR: strip `@s.whatsapp.net`, `@c.us`, `@lid`, spaces, dashes, `+`
      so `+91 98765-43210`, `919876543210`, and `919876543210@s.whatsapp.net` match identically.
    - Telegram / Instagram / Webhook: trimmed lowercase handle without leading `@`.
    """
    txt = str(raw_sender or "").strip()
    if not txt:
        return ""
    ch = str(channel or "").lower()
    if ch in ("whatsapp", "whatsapp_cloud", "whatsapp_qr"):
        base = txt.split("@", 1)[0].split(":", 1)[0]
        digits = re.sub(r"[^\d]", "", base)
        return digits if digits else base.lower()
    return txt.lstrip("@").lower()


def sender_ids_match(channel: str, candidate: str, target: str) -> bool:
    """Compare normalized channel identities with country-code tolerant matching for WhatsApp phones.

    Group JIDs (`@g.us`) are matched strictly as exact group IDs so they never collide with phone numbers.
    E.g. `7078778561`, `+917078778561`, and `917078778561@s.whatsapp.net` all match safely.
    """
    cand_raw = str(candidate or "").strip().lower()
    tgt_raw = str(target or "").strip().lower()
    if not cand_raw or not tgt_raw:
        return False
    if cand_raw.endswith("@g.us") or tgt_raw.endswith("@g.us"):
        return cand_raw == tgt_raw

    cand = normalize_sender_id(channel, candidate)
    tgt = normalize_sender_id(channel, target)
    if not cand or not tgt:
        return False
    if cand == tgt:
        return True
    ch = str(channel or "").lower()
    if ch in ("whatsapp", "whatsapp_cloud", "whatsapp_qr"):
        if cand.isdigit() and tgt.isdigit() and len(cand) >= 10 and len(tgt) >= 10:
            return cand[-10:] == tgt[-10:]
    return False


def split_owner_list(raw: Any) -> List[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str):
        return [p.strip() for p in re.split(r"[,;\n]+", raw) if p.strip()]
    return []


class SenderRouteRule(BaseModel):
    """Per-number or per-group exclusive routing rule."""

    target_id: str
    target_type: Literal["contact", "group"] = "contact"
    label: str = ""
    # "" = use trigger default; "__main_sam__" = Main SAM (owner only); "__chatbot__" = safe chatbot; else specialist handle
    subagent_handle: str = ""
    require_mention: Optional[bool] = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_target_type(cls, data: Any) -> Any:
        if isinstance(data, dict):
            d = dict(data)
            tid = str(d.get("target_id") or "").strip()
            d["target_id"] = tid
            if tid.lower().endswith("@g.us"):
                d["target_type"] = "group"
            elif d.get("target_type") not in ("contact", "group"):
                d["target_type"] = "contact"
            d["subagent_handle"] = str(d.get("subagent_handle") or "").strip()
            d["label"] = str(d.get("label") or "").strip()
            return d
        return data


class TriggerBinding(BaseModel):
    """Configuration binding a webhook or messaging account to Main SAM (owner-only) or a Subagent."""

    id: str = Field(default_factory=lambda: f"trig_{uuid.uuid4().hex[:8]}")
    name: str
    channel: ChannelType
    enabled: bool = True
    routing_mode: RoutingMode = "subagent_multiuser"

    # Targets
    subagent_handle: str = ""
    workflow_id: str = ""
    start_node_id: str = ""

    # Single-owner Main SAM governance
    owner_sender_id: str = ""
    allow_self_chat: bool = False  # For WhatsApp QR "Message Yourself" self-control mode
    unauthorized_policy: UnauthorizedPolicy = "ignore"
    unauthorized_reply_text: str = "This assistant is restricted to its authorized owner."

    # Multi-user access & concurrency guardrails
    allowlist_only: bool = False
    allowed_senders: List[str] = Field(default_factory=list)
    allowed_groups: List[str] = Field(default_factory=list)
    blocked_senders: List[str] = Field(default_factory=list)
    allow_groups: bool = False
    require_mention_in_groups: bool = True
    mention_keywords: List[str] = Field(default_factory=lambda: ["@Sam"])
    mention_case_sensitive: bool = True
    sender_routes: List[SenderRouteRule] = Field(default_factory=list)
    debounce_ms: int = 1200
    rate_limit_per_min: int = 20
    max_concurrent_users: int = 8

    # Non-secret channel metadata (tokens/secrets live in ~/.sam/trigger_secrets/)
    auth_profile_id: str = ""
    telegram_mode: Literal["polling", "webhook"] = "polling"
    whatsapp_phone_number_id: str = ""
    instagram_page_id: str = ""
    public_webhook_base_url: str = ""
    extra_config: Dict[str, Any] = Field(default_factory=dict)

    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

    @model_validator(mode="before")
    @classmethod
    def _coerce_allowlist_defaults(cls, data: Any) -> Any:
        if isinstance(data, dict):
            d = dict(data)
            if "allowed_senders" in d:
                d["allowed_senders"] = split_owner_list(d["allowed_senders"])
            if "allowed_groups" in d:
                d["allowed_groups"] = split_owner_list(d["allowed_groups"])
            if "blocked_senders" in d:
                d["blocked_senders"] = split_owner_list(d["blocked_senders"])
            if "mention_keywords" in d:
                d["mention_keywords"] = split_owner_list(d["mention_keywords"])
            # Auto-enable allowlist_only if caller supplied allowed_senders/allowed_groups without explicitly setting allowlist_only=False
            if d.get("allowlist_only") is None:
                d["allowlist_only"] = bool(d.get("allowed_senders") or d.get("allowed_groups"))
            return d
        return data

    @model_validator(mode="after")
    def _validate_single_owner_vs_multiuser(self) -> "TriggerBinding":
        # Guard against multi-owner ambiguity on Main SAM
        owners = split_owner_list(self.owner_sender_id)
        if len(owners) > 1:
            raise ValueError(
                "Main SAM control supports ONLY ONE verified owner_sender_id. "
                "For multiple users chatting concurrently, configure a Subagent."
            )
        self.owner_sender_id = owners[0] if owners else ""

        if self.routing_mode == "main_sam_owner_only":
            if not self.owner_sender_id:
                raise ValueError(
                    "routing_mode='main_sam_owner_only' requires a single verified owner_sender_id. "
                    "Multiple unverified users cannot share Main SAM."
                )
            if self.unauthorized_policy == "subagent" and not self.subagent_handle.strip():
                raise ValueError(
                    "unauthorized_policy='subagent' requires selecting a subagent_handle for non-owner users."
                )
            self.max_concurrent_users = 1

        elif self.routing_mode == "hybrid_owner_and_subagent":
            if not self.owner_sender_id:
                raise ValueError("routing_mode='hybrid_owner_and_subagent' requires owner_sender_id for owner Main SAM control.")
            # subagent_handle is optional: when omitted, non-owner callers route to the safe built-in Chatbot.

        elif self.routing_mode == "subagent_multiuser":
            if not self.subagent_handle.strip():
                raise ValueError("Multi-user chat requires creating/selecting a subagent_handle.")

        elif self.routing_mode == "samscript_workflow":
            if not self.workflow_id.strip():
                raise ValueError("routing_mode='samscript_workflow' requires workflow_id.")

        self.debounce_ms = max(0, min(10000, int(self.debounce_ms or 0)))
        self.rate_limit_per_min = max(1, min(300, int(self.rate_limit_per_min or 20)))
        self.max_concurrent_users = max(1, min(64, int(self.max_concurrent_users or 8)))
        return self


class UnifiedInboundMessage(BaseModel):
    """Normalized inbound message/webhook event emitted by every adapter."""

    trigger_id: str
    channel: ChannelType
    message_id: str = Field(default_factory=lambda: f"msg_{uuid.uuid4().hex[:12]}")
    sender_id: str
    sender_name: str = ""
    chat_id: str = ""
    reply_to_id: str = ""  # Exact target JID / chat_id to reply to
    text: str = ""
    media_paths: List[str] = Field(default_factory=list)
    is_group: bool = False
    is_from_self: bool = False
    mentioned_jids: List[str] = Field(default_factory=list)
    is_mentioned_me: bool = False
    raw_payload: Dict[str, Any] = Field(default_factory=dict)
    headers: Dict[str, str] = Field(default_factory=dict)
    query_params: Dict[str, str] = Field(default_factory=dict)
    timestamp: float = Field(default_factory=time.time)
