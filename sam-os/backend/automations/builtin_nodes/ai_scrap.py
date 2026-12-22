from automations.ai_nodes import run_ai_scrap_node

NODE_MANIFEST = {
    "kind": "ai_scrap",
    "title": "AI Scrap",
    "category": "AI",
    "color": "#d946ef",
    "icon": "Sparkles",
    "description": "Extract structured values from raw text or API output variables into multiple variables.",
    "script_types": ["manual", "auto"],
    "order": 41,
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
            "help": "Choose a specific model & API key from Configurations (e.g. Flash for fast scraping), or inherit default.",
        },
        {
            "key": "instructions",
            "label": "Scraping Instructions",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Guidelines to keep in mind while scraping values...",
        },
        {
            "key": "input_data",
            "label": "Raw Input Data (Variables)",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[ticket_responce]\n[web_text]",
            "help": "The source text or API output to search/extract from. Type [var_name] (for example [ticket_responce] from an earlier node) or paste raw text directly.",
        },
        {
            "key": "extractions",
            "label": "Variable Extractions",
            "type": "key_rule_pairs",
            "default": [{"variable_name": "lead_id", "where_to_get": "Find the 6-digit Lead ID mentioned in the text."}],
        },
    ],
}


async def execute(ctx):
    instructions = str(ctx.get("instructions", "")).strip()
    raw_input_tpl = str(ctx.get_raw("input_data", "") or "").strip()
    input_data = str(ctx.get("input_data", "") or "").strip()
    extractions = ctx.get_raw("extractions") or []

    if not input_data:
        if "[" in raw_input_tpl and "]" in raw_input_tpl:
            return {
                "status": "failed",
                "error": (
                    f"AI Scrap 'Raw Input Data (Variables)' evaluated to empty for '{raw_input_tpl}'. "
                    "Verify that an earlier connected node actually wrote to that variable before AI Scrap runs."
                ),
            }
        return {
            "status": "failed",
            "error": "AI Scrap requires source text or a populated [variable] inside 'Raw Input Data (Variables)'.",
        }

    res = await run_ai_scrap_node(
        instructions=instructions,
        input_data=input_data,
        extractions=extractions,
        gemini_client=ctx.gemini,
    )
    if res.get("error"):
        return {"status": "failed", "error": res["error"]}

    written = {}
    for var_name, val in (res.get("outputs") or {}).items():
        k = ctx.set_var(var_name, val)
        if k:
            written[k] = ctx.variables.get(k, "")

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": res.get("remarks", "Extracted variables cleanly."),
        "outputs": written,
    }
