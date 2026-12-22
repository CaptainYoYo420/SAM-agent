import asyncio

NODE_MANIFEST = {
    "kind": "navigate",
    "title": "Navigate",
    "category": "Browser",
    "color": "#06b6d4",
    "icon": "Globe",
    "description": "Open or focus a URL in Chrome via SamTools and store its Tab ID into a variable.",
    "script_types": ["manual", "auto"],
    "order": 10,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "url",
            "label": "Target URL",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "https://example.com or [target_url]",
        },
        {
            "key": "save_tab_id_var",
            "label": "Save Tab ID Variable",
            "type": "var_output",
            "placeholder": "[urltabID]",
            "help": "Stores the opened tab ID (e.g. [urltabID]).",
        },
    ],
}


async def execute(ctx):
    url = str(ctx.get("url", "")).strip()
    out_var = str(ctx.get_raw("save_tab_id_var", "")).strip()
    if not url:
        return {"status": "failed", "error": "Navigate node requires a URL."}

    res = await asyncio.to_thread(ctx.commands.handle_navigate_tab, [url])
    if res.get("status") != "success":
        return {"status": "failed", "error": res.get("remarks", f"Failed to open {url}")}

    result_obj = res.get("result") or {}
    tab_id = str(result_obj.get("tabId") or (result_obj.get("tab") or {}).get("id") or "")
    outputs = {}
    if out_var:
        written = ctx.set_var(out_var, tab_id)
        if written:
            outputs[written] = tab_id

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": res.get("remarks", f"Navigated to {url} (tabId={tab_id})."),
        "outputs": outputs,
    }
