from automations.decision_engine import run_decision_node

NODE_MANIFEST = {
    "kind": "decision",
    "title": "Decision",
    "category": "AI",
    "color": "#8b5cf6",
    "icon": "GitBranch",
    "description": "Route workflow dynamically across multiple branches using Laya (421M local model) or Gemini Decision 1.",
    "script_types": ["manual", "auto"],
    "order": 40,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [],
        "dynamic_outputs_from": "options",
    },
    "fields": [
        {
            "key": "model",
            "label": "Decision Model Engine",
            "type": "select",
            "default": "laya",
            "options": [
                {"value": "laya", "label": "Laya Model (~421M Fast or Vega Reasoning)"},
                {"value": "local_gguf_decision", "label": "Local GGUF Decision Model (Embedded llama.cpp)"},
                {"value": "gemini_decision_1", "label": "Gemini Decision 1 (Deep Context & Reference Memory)"},
            ],
        },
        {
            "key": "laya_reasoning",
            "label": "Enable Laya Reasoning Model (Reduces Errors)",
            "type": "checkbox",
            "default": False,
            "help": "Off: Laya Fast (~421M without reasoning, 512 tokens). On: Laya Vega Reasoning (~0.8B reader + 73k context + conformal verification, higher accuracy).",
            "show_if": {"field": "model", "equals": "laya"},
        },
        {
            "key": "local_decision_model",
            "label": "Local GGUF Model (from Configurations)",
            "type": "local_decision_model_picker",
            "default": "",
            "help": "Shows all downloaded Decision and LLM GGUF models from Configurations -> Local Model Configuration (or Default Decision Model if blank).",
            "show_if": {"field": "model", "equals": "local_gguf_decision"},
        },
        {
            "key": "ai_model",
            "label": "AI Model & Key (from Configurations)",
            "type": "ai_model_picker",
            "default": "",
            "show_if": {"field": "model", "equals": "gemini_decision_1"},
        },
        {
            "key": "question",
            "label": "Decision Question / Rule",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Which action branch applies to this customer inquiry?",
        },
        {
            "key": "data_input",
            "label": "Input Data / Variables",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[web_text]\n\n[gmail_text_scan]",
        },
        {
            "key": "reference_context",
            "label": "Reference Context Memory",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Provide background policies, SOPs, or edge cases for Gemini Decision 1, Laya Reasoning, or Local GGUF...",
            "show_if": {"field": "model", "equals": ["laya", "gemini_decision_1", "local_gguf_decision"]},
        },
        {
            "key": "options",
            "label": "Decision Output Branches",
            "type": "decision_options",
            "default": [
                {"id": "opt_yes", "label": "Approve", "description": "Valid / matches criteria"},
                {"id": "opt_no", "label": "Reject", "description": "Invalid / does not match"},
            ],
        },
        {
            "key": "save_decision_var",
            "label": "Save Chosen Option Label Variable (Optional)",
            "type": "var_output",
            "placeholder": "[decision_choice]",
        },
    ],
}


async def execute(ctx):
    model_choice = str(ctx.get("model", "laya")).strip()
    laya_reasoning = bool(ctx.get_raw("laya_reasoning", False))
    local_decision_model = str(ctx.get("local_decision_model", "")).strip()
    question = str(ctx.get("question", "")).strip()
    data_input = str(ctx.get("data_input", "")).strip()
    ref_context = str(ctx.get("reference_context", "")).strip()
    options = ctx.get_raw("options") or []
    out_var = str(ctx.get_raw("save_decision_var", "")).strip()

    res = await run_decision_node(
        model_choice=model_choice,
        question=question,
        data_input=data_input,
        options=options,
        reference_context=ref_context,
        gemini_client=ctx.gemini,
        local_decision_model=local_decision_model,
        laya_reasoning=laya_reasoning,
    )

    chosen_id = str(res.get("selected_id") or "out")
    chosen_label = str(res.get("selected_label") or chosen_id)
    outputs = {}
    if out_var:
        k = ctx.set_var(out_var, chosen_label)
        if k:
            outputs[k] = ctx.variables.get(k, "")

    return {
        "status": "success",
        "next_handle": chosen_id,
        "remarks": f"[{res.get('engine', model_choice)}] Chosen branch '{chosen_label}': {res.get('reasoning', '')}",
        "outputs": outputs,
        "data": res,
    }
