import asyncio

NODE_MANIFEST = {
    "kind": "wait",
    "title": "Wait",
    "category": "Control",
    "color": "#f97316",
    "icon": "Clock",
    "description": "Hold execution cleanly for the specified duration in seconds.",
    "script_types": ["manual", "auto"],
    "order": 20,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "seconds",
            "label": "Wait Duration (seconds)",
            "type": "number",
            "default": "3",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "e.g. 5 or [delay_sec]",
        },
    ],
}


async def execute(ctx):
    try:
        seconds = max(0.0, min(600.0, float(ctx.get("seconds", "1") or 1)))
    except Exception:
        return {"status": "failed", "error": f"Invalid wait seconds: {ctx.get('seconds')}"}

    remaining = seconds
    while remaining > 0:
        if ctx.cancel_event.is_set():
            return {"status": "failed", "error": "Stopped during Wait timer."}
        step = min(0.25, remaining)
        await asyncio.sleep(step)
        remaining -= step

    return {"status": "success", "next_handle": "out", "remarks": f"Waited {seconds}s."}
