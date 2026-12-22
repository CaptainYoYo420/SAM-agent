import asyncio

NODE_MANIFEST = {
    "kind": "coordinate_action",
    "title": "Coordinate Click / Type",
    "category": "Browser",
    "color": "#0ea5e9",
    "icon": "MousePointerClick",
    "description": "Click, type, or clear at (x, y) viewport coordinates — or auto-locate a UI target via screenshot + Gemini Vision when DOM selectors fail.",
    "script_types": ["manual", "auto"],
    "order": 17,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "action",
            "label": "Action",
            "type": "select",
            "default": "click",
            "options": [
                {"value": "click", "label": "Click at Coordinates"},
                {"value": "type", "label": "Click & Type Text"},
                {"value": "clear_and_type", "label": "Clear & Type Text"},
                {"value": "clear", "label": "Clear Input"},
            ],
        },
        {
            "key": "visual_target",
            "label": "Visual Target (Optional Auto-Locate)",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "e.g. Search box or Submit button (leave blank to use X/Y)",
        },
        {
            "key": "x",
            "label": "X Coordinate (px)",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "e.g. 640 (optional if Visual Target is set)",
        },
        {
            "key": "y",
            "label": "Y Coordinate (px)",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "e.g. 360 (optional if Visual Target is set)",
        },
        {
            "key": "text",
            "label": "Text to Type",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Text or [variable] (for type / clear_and_type)",
        },
        {
            "key": "press_enter",
            "label": "Press Enter After",
            "type": "select",
            "default": "false",
            "options": [
                {"value": "false", "label": "No"},
                {"value": "true", "label": "Yes (press Enter)"},
            ],
        },
        {
            "key": "tab_id",
            "label": "Tab ID or URL",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[tab_id] (optional)",
        },
        {
            "key": "output_var",
            "label": "Save Screenshot / Coord Variable",
            "type": "var_output",
            "placeholder": "[coord_result]",
        },
    ],
}


async def execute(ctx):
    try:
        from automation.browser_vision_tools import coordinate_click_and_type
    except ImportError:
        from backend.automation.browser_vision_tools import coordinate_click_and_type

    action = str(ctx.get("action", "click") or "click").strip().lower()
    visual_target = str(ctx.get("visual_target", "") or "").strip()
    raw_x = str(ctx.get("x", "") or "").strip()
    raw_y = str(ctx.get("y", "") or "").strip()
    x = int(float(raw_x)) if raw_x else None
    y = int(float(raw_y)) if raw_y else None
    text = str(ctx.get("text", "") or "")
    press_enter = str(ctx.get("press_enter", "false") or "false").strip().lower() in ("true", "1", "yes")
    tab_id = str(ctx.get("tab_id", "") or "").strip() or None
    out_var = str(ctx.get_raw("output_var", "")).strip()

    res = await asyncio.to_thread(
        coordinate_click_and_type,
        x=x,
        y=y,
        action=action,
        text=text,
        press_enter=press_enter,
        visual_target=visual_target,
        tab_name=tab_id,
    )
    if res.get("status") != "success":
        return {"status": "failed", "error": res.get("error", "Coordinate action failed.")}

    outputs = {}
    if out_var:
        k = ctx.set_var(out_var, res)
        if k:
            outputs[k] = ctx.variables.get(k, "")

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"Executed coordinate {res['action']} at ({res['x']}, {res['y']}).",
        "outputs": outputs,
    }
