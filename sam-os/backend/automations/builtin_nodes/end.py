from automations.models import normalize_var_name

NODE_MANIFEST = {
    "kind": "end",
    "title": "End Node",
    "category": "Control",
    "color": "#ef4444",
    "icon": "Flag",
    "description": "Terminate workflow execution and return the formatted final remark and optional output variables.",
    "script_types": ["manual", "auto"],
    "order": 99,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [],
    },
    "fields": [
        {
            "key": "remark",
            "label": "Final Remark Template",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "default": "Completed [lead_id]",
            "placeholder": "Summary using variables like [lead_id], [status], [reply_text]",
        },
        {
            "key": "return_variables",
            "label": "Output Variables to Return (Optional)",
            "type": "var_multi_select",
            "default": [],
        },
    ],
}


async def execute(ctx):
    remark = str(ctx.get("remark", "")).strip() or "Completed."
    ret_vars = ctx.get_raw("return_variables") or []
    outputs = {}
    for rv in ret_vars:
        vn = normalize_var_name(str(rv))
        if vn and vn in ctx.variables:
            outputs[vn] = ctx.variables[vn]
    if not outputs:
        outputs = dict(ctx.variables)
    return {
        "status": "success",
        "is_terminal": True,
        "next_handle": "",
        "remarks": remark,
        "outputs": outputs,
    }
