NODE_MANIFEST = {
    "kind": "trigger_message",
    "title": "Messaging Trigger",
    "category": "Triggers",
    "color": "#10b981",
    "icon": "MessageSquare",
    "description": "Entry trigger node for WhatsApp, Telegram, or Instagram inbound messages. Injects [sender_id], [sender_name], [message_text], [media_path], and [channel].",
    "script_types": ["manual"],
    "singleton": True,
    "order": 3,
    "ports": {
        "inputs": [],
        "outputs": [{"id": "out", "label": "Message Received"}],
    },
    "fields": [
        {
            "key": "channel_filter",
            "label": "Expected Channel",
            "type": "select",
            "options": ["any", "whatsapp_cloud", "whatsapp_qr", "telegram", "instagram"],
            "default": "any",
        },
        {
            "key": "text_var",
            "label": "Save Message Text Variable",
            "type": "var_output",
            "default": "message_text",
            "placeholder": "[message_text]",
        },
        {
            "key": "sender_var",
            "label": "Save Sender ID Variable",
            "type": "var_output",
            "default": "sender_id",
            "placeholder": "[sender_id]",
        },
    ],
}


async def execute(ctx):
    if hasattr(ctx, "reset_variables_for_start"):
        ctx.reset_variables_for_start()
    ch_ctx = getattr(ctx, "channel_context", None) or {}
    msg_text = str(ctx.variables.get("message_text") or ctx.variables.get("text") or "").strip()
    sender_id = str(ch_ctx.get("sender_id") or ctx.variables.get("sender_id") or "").strip()
    channel = str(ch_ctx.get("channel") or ctx.variables.get("channel") or "manual").strip()

    expected = str(ctx.get("channel_filter") or "any").strip().lower()
    if expected != "any" and channel != expected:
        return {
            "status": "failed",
            "error": f"Expected channel '{expected}', received '{channel}'.",
            "remarks": f"Channel filter mismatch ({channel} != {expected}).",
        }

    text_var = str(ctx.get("text_var") or "message_text").strip() or "message_text"
    sender_var = str(ctx.get("sender_var") or "sender_id").strip() or "sender_id"
    if msg_text:
        ctx.set_var(text_var, msg_text)
    if sender_id:
        ctx.set_var(sender_var, sender_id)

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"Inbound {channel} message from '{sender_id or 'unknown'}' ({len(msg_text)} chars).",
        "outputs": {text_var: msg_text, sender_var: sender_id},
    }
