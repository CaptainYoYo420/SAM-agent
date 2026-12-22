import asyncio

NODE_MANIFEST = {
    "kind": "read_text",
    "title": "Read Text",
    "category": "Browser",
    "color": "#14b8a6",
    "icon": "FileText",
    "description": "Extract readable webpage text from the target Tab ID into a variable.",
    "script_types": ["manual", "auto"],
    "order": 13,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "tab_id",
            "label": "Tab ID",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[urltabID] (leave blank for active tab)",
        },
        {
            "key": "output_var",
            "label": "Save Text to Variable",
            "type": "var_output",
            "placeholder": "[web_text]",
        },
    ],
}


async def execute(ctx):
    tab_id = str(ctx.get("tab_id", "")).strip() or None
    out_var = str(ctx.get_raw("output_var", "")).strip()

    res = await asyncio.to_thread(ctx.samtools.scan_page_text, tab_id=tab_id)
    text_out = ""
    if res.get("status") == "SUCCESS":
        texts = res.get("texts") or []
        text_out = "\n".join(str(t.get("text", "")).strip() for t in texts if str(t.get("text", "")).strip())

    # Fallback via page context or innerText script if scan_page_text returned empty
    if not text_out:
        ctx_res = await asyncio.to_thread(ctx.samtools.get_page_context, tab_id=tab_id)
        if ctx_res.get("status") == "SUCCESS" and ctx_res.get("summary"):
            text_out = str(ctx_res["summary"])
        elif res.get("status") != "SUCCESS":
            js_res = await asyncio.to_thread(
                ctx.samtools.run_console_script,
                "document.body ? document.body.innerText : ''",
                tab_name=tab_id,
            )
            if js_res.get("status") == "SUCCESS":
                text_out = str(js_res.get("result") or "")
            else:
                return {"status": "failed", "error": res.get("error", "Failed reading webpage text.")}

    outputs = {}
    if out_var:
        written = ctx.set_var(out_var, text_out)
        if written:
            outputs[written] = text_out

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"Read {len(text_out)} chars of webpage text (tab={tab_id or 'active'}).",
        "outputs": outputs,
    }
