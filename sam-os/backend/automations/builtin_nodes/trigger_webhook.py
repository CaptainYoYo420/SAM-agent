NODE_MANIFEST = {
    "kind": "trigger_webhook",
    "title": "Webhook Trigger",
    "category": "Triggers",
    "color": "#f59e0b",
    "icon": "Webhook",
    "description": "Entry trigger node activated by an inbound HTTP POST webhook. Injects [webhook_body], [webhook_headers], [webhook_query], and [sender_id].",
    "script_types": ["manual"],
    "singleton": True,
    "order": 2,
    "ports": {
        "inputs": [],
        "outputs": [{"id": "out", "label": "Triggered"}],
    },
    "fields": [
        {
            "key": "trigger_id",
            "label": "Webhook Trigger ID (Optional)",
            "type": "string",
            "supports_vars": True,
            "placeholder": "wh_orders or blank if bound from Channels tab",
        },
        {
            "key": "body_var",
            "label": "Save Body JSON Variable",
            "type": "var_output",
            "default": "webhook_body",
            "placeholder": "[webhook_body]",
        },
        {
            "key": "sender_var",
            "label": "Save Caller / Sender Variable",
            "type": "var_output",
            "default": "sender_id",
            "placeholder": "[sender_id]",
        },
    ],
}


async def execute(ctx):
    if hasattr(ctx, "reset_variables_for_start"):
        ctx.reset_variables_for_start()
    body_val = str(ctx.variables.get("webhook_body") or ctx.variables.get("message_text") or "")
    sender_val = str(ctx.variables.get("sender_id") or "webhook_caller")

    body_var = str(ctx.get("body_var") or "webhook_body").strip() or "webhook_body"
    sender_var = str(ctx.get("sender_var") or "sender_id").strip() or "sender_id"
    ctx.set_var(body_var, body_val)
    ctx.set_var(sender_var, sender_val)

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"Webhook trigger received event from '{sender_val}' ({len(body_val)} chars).",
        "outputs": {body_var: body_val, sender_var: sender_val},
    }
