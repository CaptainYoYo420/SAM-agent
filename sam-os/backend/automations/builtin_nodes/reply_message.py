NODE_MANIFEST = {
    "kind": "reply_message",
    "title": "Reply Message",
    "category": "Messaging",
    "color": "#22c55e",
    "icon": "Send",
    "description": "Send [subagent_reply] or custom text (and optional file attachments) back to the active messaging caller via WhatsApp, Telegram, Instagram, or Webhook.",
    "script_types": ["manual", "auto"],
    "order": 16,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Sent"}],
    },
    "fields": [
        {
            "key": "text",
            "label": "Reply Text",
            "type": "textarea",
            "required": True,
            "supports_vars": True,
            "supports_mode": True,
            "default": "[subagent_reply]",
            "placeholder": "[subagent_reply] or Hello [sender_name]!",
        },
        {
            "key": "attachments",
            "label": "Attachment Paths / JSON Array (Optional)",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "default": "[subagent_artifacts]",
            "placeholder": "[subagent_artifacts] or /path/to/file.pdf",
        },
        {
            "key": "trigger_id",
            "label": "Override Trigger ID (Optional)",
            "type": "string",
            "supports_vars": True,
            "placeholder": "Leave blank to reply on active inbound channel",
        },
        {
            "key": "recipient_id",
            "label": "Override Recipient ID (Optional)",
            "type": "string",
            "supports_vars": True,
            "placeholder": "Leave blank to reply to active [sender_id]",
        },
    ],
}


async def execute(ctx):
    import json
    from channels.dispatcher import get_channel_dispatcher

    text = str(ctx.get("text") or "").strip()
    raw_att = str(ctx.get("attachments") or "").strip()
    attachments = []
    if raw_att and not (raw_att.startswith("[") and raw_att.endswith("]") and "," not in raw_att and "/" not in raw_att and "\\" not in raw_att):
        try:
            parsed = json.loads(raw_att)
            if isinstance(parsed, list):
                attachments = [str(p).strip() for p in parsed if str(p).strip()]
            elif raw_att:
                attachments = [p.strip() for p in raw_att.split(",") if p.strip()]
        except Exception:
            attachments = [p.strip() for p in raw_att.split(",") if p.strip()]
    elif raw_att.startswith('["') or raw_att.startswith("['"):
        try:
            parsed = json.loads(raw_att)
            if isinstance(parsed, list):
                attachments = [str(p).strip() for p in parsed if str(p).strip()]
        except Exception:
            pass

    ch_ctx = getattr(ctx, "channel_context", None) or {}
    trigger_id = str(ctx.get("trigger_id") or ch_ctx.get("trigger_id") or ctx.variables.get("trigger_id") or "").strip()
    recipient_id = str(ctx.get("recipient_id") or ch_ctx.get("reply_to_id") or ch_ctx.get("sender_id") or ctx.variables.get("sender_id") or "").strip()

    if not text and not attachments:
        return {"status": "failed", "error": "Nothing to send (text and attachments empty).", "remarks": "Empty reply."}

    ch_ctx["last_reply_text"] = text
    ch_ctx["last_attachments"] = attachments

    if trigger_id and recipient_id:
        disp = get_channel_dispatcher()
        adapter = disp.get_adapter(trigger_id)
        if adapter:
            res = await adapter.send_reply(recipient_id, text, attachments=attachments)
            ch_ctx["replied"] = True
            return {
                "status": "success" if res.get("ok", True) else "failed",
                "next_handle": "out",
                "remarks": f"Replied via {trigger_id} to {recipient_id} ({len(text)} chars).",
                "error": str(res.get("error") or ""),
                "outputs": {"reply_text": text},
            }

    # Simulated or non-live channel context
    ch_ctx["replied"] = bool(ch_ctx)
    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"Prepared outbound reply ({len(text)} chars, {len(attachments)} attachment(s)).",
        "outputs": {"reply_text": text},
    }
