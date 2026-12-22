from __future__ import annotations

from automations.ai_nodes import run_ai_node

NODE_MANIFEST = {
    "kind": "ai_node",
    "title": "AI Node",
    "category": "AI",
    "color": "#6366f1",
    "icon": "Bot",
    "description": "Single-instruction AI prompt node (with or without [variables]) that captures the response into one output variable.",
    "script_types": ["manual", "auto"],
    "order": 43,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "ai_model",
            "label": "AI Model & Key (from Configurations)",
            "type": "ai_model_picker",
            "default": "",
            "help": "Choose any Local GGUF or Cloud model from Configurations, or leave on Config Default.",
        },
        {
            "key": "instruction",
            "label": "Instruction (With or Without Variables)",
            "type": "textarea",
            "default": "",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Summarize [lead_remark] in 2 lines, or enter any direct instruction without variables...",
            "help": "Use [variable_name] placeholders to inject workflow values, or write a standalone prompt.",
        },
        {
            "key": "output_var",
            "label": "Output Variable",
            "type": "var_output",
            "default": "[ai_output]",
            "placeholder": "[ai_output]",
            "help": "Workflow variable where the AI output will be saved.",
        },
    ],
}


async def execute(ctx):
    instruction = str(ctx.get("instruction", "")).strip()
    if not instruction:
        return {"status": "failed", "error": "AI Node requires an Instruction."}

    out_var = str(ctx.get_raw("output_var", "")).strip() or "ai_output"

    res = await run_ai_node(
        instruction=instruction,
        gemini_client=ctx.gemini,
    )
    if res.get("error"):
        return {"status": "failed", "error": res["error"]}

    output_text = str(res.get("output", "") or "")
    written = {}
    k = ctx.set_var(out_var, output_text)
    if k:
        written[k] = ctx.variables.get(k, output_text)

    var_tag = f"[{k or out_var.strip('[] ')}]"
    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"AI Node saved {len(output_text)} char(s) to {var_tag}: {output_text[:90]}",
        "outputs": written,
    }
