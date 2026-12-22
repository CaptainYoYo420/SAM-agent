import asyncio

NODE_MANIFEST = {
    "kind": "tab_action",
    "title": "Tab Action",
    "category": "Browser",
    "color": "#38bdf8",
    "icon": "MousePointerClick",
    "description": "Click or fill an element on a Chrome tab by CSS selector (with live opened-tab element picker).",
    "script_types": ["manual", "auto"],
    "order": 11,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "action",
            "label": "Action Type",
            "type": "select",
            "default": "click",
            "options": [
                {"value": "click", "label": "Click Element"},
                {"value": "fill", "label": "Fill Text Input"},
            ],
        },
        {
            "key": "fill_text",
            "label": "Text to Fill",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Enter text or [variable]",
            "show_if": {"field": "action", "equals": "fill"},
        },
        {
            "key": "selector",
            "label": "Element CSS Selector",
            "type": "selector_with_picker",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "#submit-btn or click 'Select from opened tabs'",
        },
        {
            "key": "tab_id",
            "label": "Target Tab ID",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[urltabID] or numeric tab ID (optional)",
        },
    ],
}


async def execute(ctx):
    action = str(ctx.get("action", "click")).strip().lower()
    selector = str(ctx.get("selector", "")).strip()
    fill_text = str(ctx.get("fill_text", ""))
    tab_id = str(ctx.get("tab_id", "")).strip() or None

    if not selector:
        return {"status": "failed", "error": "Tab Action node requires a CSS selector or element target."}

    res = await asyncio.to_thread(
        ctx.samtools.execute_css_action,
        selector=selector,
        action="type" if action == "fill" else "click",
        value=fill_text if action == "fill" else None,
        tab_id=tab_id,
    )
    if res.get("status") == "SUCCESS":
        return {
            "status": "success",
            "next_handle": "out",
            "remarks": f"Executed '{action}' on '{selector}' (tab={tab_id or 'active'}).",
        }
    return {
        "status": "failed",
        "error": res.get("error", f"Tab action '{action}' on '{selector}' failed."),
    }
