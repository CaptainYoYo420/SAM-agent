from automations.models import interpolate_vars

NODE_MANIFEST = {
    "kind": "subsamscript",
    "title": "Subsamscript",
    "category": "Script",
    "color": "#a855f7",
    "icon": "Workflow",
    "description": "Invoke an existing M-samscript inside an Auto-samscript loop with mapped variable inputs and capture its output.",
    "script_types": ["auto"],
    "order": 50,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "script_and_params",
            "label": "Select M-samscript & Parameters",
            "type": "subsamscript_picker",
        },
        {
            "key": "output_var",
            "label": "Save Sub-script Output Variable",
            "type": "var_output",
            "placeholder": "[sub_output]",
        },
    ],
}


async def execute(ctx):
    script_id = str(ctx.get_raw("script_id", "")).strip()
    if not script_id:
        return {"status": "failed", "error": "Subsamscript node requires selecting an M-samscript."}

    raw_params = ctx.get_raw("param_values") or {}
    resolved_params = {}
    for p_name, p_template in raw_params.items():
        mode = ctx.input_modes.get(f"param:{p_name}", "dynamic")
        resolved_params[p_name] = str(
            interpolate_vars(str(p_template or ""), ctx.variables, field_mode=mode, locked_vars=ctx.locked_vars)
        )

    sub_res = await ctx.run_subworkflow(script_id, resolved_params)
    if sub_res.get("status") != "success":
        return {"status": "failed", "error": sub_res.get("error") or sub_res.get("remark") or "Subsamscript failed."}

    out_var = str(ctx.get_raw("output_var", "")).strip()
    remark_out = str(sub_res.get("remark") or "")
    outputs = {}
    if out_var:
        k = ctx.set_var(out_var, remark_out)
        if k:
            outputs[k] = ctx.variables.get(k, "")

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"Subsamscript completed: {remark_out[:180]}",
        "outputs": outputs,
    }
