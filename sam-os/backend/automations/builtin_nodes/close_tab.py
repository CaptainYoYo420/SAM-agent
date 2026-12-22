import asyncio

NODE_MANIFEST = {
    "kind": "close_tab",
    "title": "Close Tab",
    "category": "Browser",
    "color": "#fb7185",
    "icon": "XCircle",
    "description": "Close a Chrome tab by its Tab ID variable or numeric ID.",
    "script_types": ["manual", "auto"],
    "order": 12,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "tab_id",
            "label": "Tab ID to Close",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[urltabID]",
        },
    ],
}


async def execute(ctx):
    tab_id = str(ctx.get("tab_id", "")).strip()
    args = [tab_id] if tab_id else []
    res = await asyncio.to_thread(ctx.commands.handle_close_tab, args)
    if res.get("status") != "success":
        return {"status": "failed", "error": res.get("remarks", f"Failed closing tab {tab_id}")}
    return {"status": "success", "next_handle": "out", "remarks": res.get("remarks", "Closed tab.")}
