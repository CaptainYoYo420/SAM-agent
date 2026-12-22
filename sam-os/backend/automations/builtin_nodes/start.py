NODE_MANIFEST = {
    "kind": "start",
    "title": "Start",
    "category": "Control",
    "color": "#10b981",
    "icon": "Play",
    "description": "Entry trigger node for a samscript workflow.",
    "script_types": ["manual", "auto"],
    "singleton": True,
    "order": 1,
    "ports": {
        "inputs": [],
        "outputs": [{"id": "out", "label": "Start"}],
    },
    "fields": [],
}


async def execute(ctx):
    reset_info = {}
    if hasattr(ctx, "reset_variables_for_start"):
        reset_info = ctx.reset_variables_for_start() or {}
    cleared = int(reset_info.get("cleared_count", 0))
    locked = reset_info.get("preserved_locked") or []
    fresh = reset_info.get("applied_fresh") or []
    parts = [f"Started workflow '{ctx.workflow.name}'"]
    parts.append(f"reset {cleared} runtime var(s)")
    if locked:
        parts.append(f"kept {len(locked)} initialized constant(s)")
    if fresh:
        parts.append(f"loaded fresh input(s): {', '.join(fresh)}")
    return {
        "status": "success",
        "next_handle": "out",
        "remarks": " · ".join(parts) + ".",
        "outputs": dict(ctx.variables),
    }
