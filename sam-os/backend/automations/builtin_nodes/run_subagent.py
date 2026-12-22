NODE_MANIFEST = {
    "kind": "run_subagent",
    "title": "Run Subagent",
    "category": "Agents",
    "color": "#06b6d4",
    "icon": "Bot",
    "description": "Invoke an isolated Subagent (with its 2-scope HippoGraph dataset + per-sender memory) on [message_text] or a custom task prompt.",
    "script_types": ["manual", "auto"],
    "order": 15,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "handle",
            "label": "Subagent @handle",
            "type": "string",
            "required": True,
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "support_agent",
        },
        {
            "key": "task",
            "label": "Task / Prompt",
            "type": "textarea",
            "required": True,
            "supports_vars": True,
            "supports_mode": True,
            "default": "[message_text]",
            "placeholder": "Answer caller query: [message_text]",
        },
        {
            "key": "input_files",
            "label": "Input Files / [media_path] (Optional)",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "default": "[media_path]",
            "placeholder": "[media_path]",
        },
        {
            "key": "output_var",
            "label": "Save Reply Variable",
            "type": "var_output",
            "default": "subagent_reply",
            "placeholder": "[subagent_reply]",
        },
        {
            "key": "artifacts_var",
            "label": "Save Attachment Paths Variable",
            "type": "var_output",
            "default": "subagent_artifacts",
            "placeholder": "[subagent_artifacts]",
        },
    ],
}


async def execute(ctx):
    import json
    from subagents.runtime import get_subagent_runtime

    handle = str(ctx.get("handle") or "").strip().lstrip("@")
    task = str(ctx.get("task") or "").strip()
    if not handle or not task:
        return {"status": "failed", "error": "Subagent handle and task are required.", "remarks": "Missing handle or task."}

    raw_files = str(ctx.get("input_files") or "").strip()
    input_files = [p.strip() for p in raw_files.split(",") if p.strip() and not p.strip().startswith("[")] if raw_files else []

    ch_ctx = getattr(ctx, "channel_context", None) or {}
    trigger_id = str(ch_ctx.get("trigger_id") or ctx.variables.get("trigger_id") or "").strip()
    channel = str(ch_ctx.get("channel") or ctx.variables.get("channel") or "").strip()
    sender_id = str(ch_ctx.get("sender_id") or ctx.variables.get("sender_id") or "").strip()
    sender_name = str(ch_ctx.get("sender_name") or ctx.variables.get("sender_name") or sender_id).strip()
    sender_key = f"{trigger_id}:{channel}:{sender_id}" if (trigger_id and sender_id) else (f"{channel}:{sender_id}" if sender_id else "")

    res = await get_subagent_runtime().run(
        handle=handle,
        task=task,
        input_files=input_files,
        sender_key=sender_key,
        sender_label=sender_name,
        channel=channel,
        cancel_event=ctx.cancel_event,
    )
    if res.get("status") != "success":
        return {
            "status": "failed",
            "error": str(res.get("error") or res.get("summary") or "Subagent run failed"),
            "remarks": str(res.get("summary") or "Subagent failed."),
        }

    reply = str(res.get("summary") or "")
    out_files = res.get("output_files") or []
    out_var = str(ctx.get("output_var") or "subagent_reply").strip() or "subagent_reply"
    art_var = str(ctx.get("artifacts_var") or "subagent_artifacts").strip() or "subagent_artifacts"
    ctx.set_var(out_var, reply)
    ctx.set_var(art_var, json.dumps(out_files))

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"@{handle} replied ({len(reply)} chars, {len(out_files)} attachment(s)).",
        "outputs": {out_var: reply, art_var: json.dumps(out_files)},
    }
