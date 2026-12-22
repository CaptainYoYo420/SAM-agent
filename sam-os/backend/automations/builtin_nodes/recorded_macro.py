import asyncio
import json

NODE_MANIFEST = {
    "kind": "recorded_macro",
    "title": "Run Recorded Macro",
    "category": "Browser Macros",
    "group": "Browser Macros",
    "color": "#06b6d4",
    "icon": "Play",
    "description": "Execute any saved browser recording (~/.sam/recorded_macros/*.macro.json) with JSON/variable overrides.",
    "script_types": ["manual", "auto"],
    "order": 15,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "macro_name",
            "label": "Recorded Macro Name",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "e.g. recorded_workflow",
        },
        {
            "key": "params_json",
            "label": "Parameters JSON",
            "type": "string",
            "default": "{}",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": '{"param_email": "[email]"}',
        },
        {
            "key": "tab_id",
            "label": "Target Tab ID (Optional)",
            "type": "string",
            "default": "",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[urltabID] or numeric tab ID",
        },
        {
            "key": "save_result_var",
            "label": "Save Output Variable",
            "type": "var_output",
            "placeholder": "[macro_result]",
        },
    ],
}


async def execute(ctx):
    macro_name = str(ctx.get("macro_name", "")).strip()
    params_json = str(ctx.get("params_json", "{}") or "{}").strip()
    tab_id = str(ctx.get("tab_id", "")).strip()
    out_var = str(ctx.get_raw("save_result_var", "")).strip()

    if not macro_name:
        return {"status": "failed", "error": "Recorded Macro node requires 'macro_name'."}

    args = [macro_name, params_json]
    if tab_id:
        args.append(tab_id)

    res = await asyncio.to_thread(ctx.commands.handle_run_recorded_macro, args)
    if res.get("status") != "success":
        return {
            "status": "failed",
            "error": res.get("remarks", f"Recorded macro '{macro_name}' failed."),
        }

    outputs = {}
    if out_var:
        written = ctx.set_var(out_var, res.get("remarks", "ok"))
        if written:
            outputs[written] = res.get("remarks", "ok")

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": res.get("remarks", f"Macro '{macro_name}' completed."),
        "outputs": outputs,
    }
