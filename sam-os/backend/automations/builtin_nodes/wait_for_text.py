import asyncio
import time

NODE_MANIFEST = {
    "kind": "wait_for_text",
    "title": "Wait For Text",
    "category": "Browser",
    "color": "#eab308",
    "icon": "SearchCheck",
    "description": "Pause automation until specified text loads on the webpage tab.",
    "script_types": ["manual", "auto"],
    "order": 14,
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
            "placeholder": "[urltabID]",
        },
        {
            "key": "target_text",
            "label": "Text to Wait For",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Dashboard or Lead Details",
        },
        {
            "key": "timeout_sec",
            "label": "Timeout (seconds)",
            "type": "number",
            "default": "15",
            "supports_mode": True,
        },
    ],
}


async def execute(ctx):
    tab_id = str(ctx.get("tab_id", "")).strip() or None
    target_text = str(ctx.get("target_text", "")).strip()
    if not target_text:
        return {"status": "failed", "error": "Wait For Text requires target text."}

    try:
        timeout_sec = max(1.0, min(120.0, float(ctx.get("timeout_sec", "15") or 15)))
    except Exception:
        timeout_sec = 15.0

    deadline = time.time() + timeout_sec
    needle = target_text.lower()

    while time.time() < deadline:
        if ctx.cancel_event.is_set():
            return {"status": "failed", "error": "Stopped while waiting for text."}

        p_ctx = await asyncio.to_thread(ctx.samtools.get_page_context, tab_id=tab_id)
        if needle in str(p_ctx.get("summary", "")).lower():
            return {"status": "success", "next_handle": "out", "remarks": f"Matched text '{target_text}'."}

        p_txt = await asyncio.to_thread(ctx.samtools.scan_page_text, tab_id=tab_id)
        joined = " ".join(str(t.get("text", "")) for t in (p_txt.get("texts") or [])).lower()
        if needle in joined:
            return {"status": "success", "next_handle": "out", "remarks": f"Matched text '{target_text}'."}

        await asyncio.sleep(0.5)

    return {"status": "failed", "error": f"Timed out after {timeout_sec}s waiting for '{target_text}'."}
