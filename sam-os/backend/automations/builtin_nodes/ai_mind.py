from automations.ai_nodes import run_ai_mind_node

NODE_MANIFEST = {
    "kind": "ai_mind",
    "title": "AI Mind",
    "category": "AI",
    "color": "#ec4899",
    "icon": "Brain",
    "description": "Autonomous agent node with isolated context.md, SAM tools, 200K+ token vector Memorybase (top-3 rules), and multi-variable outputs.",
    "script_types": ["manual", "auto"],
    "order": 42,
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
            "help": "Choose a specific model & API key from Configurations (e.g. Pro/reasoning model for AI Mind), or inherit default.",
        },
        {
            "key": "task_input",
            "label": "Task Input / Mission",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Analyze [web_text] using rules and compose final response...",
        },
        {
            "key": "data_input",
            "label": "Row / Variable Data Context (Used for Memorybase Query)",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[lead_id] [web_text] [api_details]",
        },
        {
            "key": "tools",
            "label": "Enabled Tools (SAM + Addon Tools)",
            "type": "tool_multi_select",
            "default": [],
        },
        {
            "key": "memorybase_id",
            "label": "Memorybase (200K+ Token Vector Rules DB)",
            "type": "memorybase_picker",
            "default": "",
        },
        {
            "key": "inline_rules",
            "label": "Inline Rules Fallback (Optional lines if no saved Memorybase selected)",
            "type": "textarea",
            "supports_vars": False,
            "placeholder": "One rule per line (or manage huge 200K+ token rules in Memorybase picker above)...",
        },
        {
            "key": "variable_inits",
            "label": "Variable Initialization Outputs",
            "type": "key_rule_pairs",
            "default": [{"variable_name": "reply_text", "where_to_get": "Write the concise final summary reply."}],
        },
    ],
}


async def execute(ctx):
    task_input = str(ctx.get("task_input", "")).strip()
    if not task_input:
        return {"status": "failed", "error": "AI Mind node requires Task Input."}

    data_input = str(ctx.get("data_input", "")).strip()
    selected_tools = ctx.get_raw("tools") or []
    memorybase_id = str(ctx.get("memorybase_id", "")).strip()
    inline_rules = str(ctx.get_raw("inline_rules", "") or "")
    variable_inits = ctx.get_raw("variable_inits") or []

    res = await run_ai_mind_node(
        node_id=ctx.node.id,
        run_id=ctx.run_id,
        task_input=task_input,
        data_input=data_input,
        selected_tools=selected_tools,
        memorybase_id=memorybase_id,
        inline_rules_text=inline_rules,
        variable_inits=variable_inits,
        gemini_client=ctx.gemini,
        addon_registry=ctx.addon_registry,
        global_executor=ctx.commands,
        on_log=ctx.log,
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
        "remarks": res.get("remarks", "AI Mind finished."),
        "outputs": written,
        "data": {
            "retrieved_rules": res.get("retrieved_rules", []),
            "steps": res.get("steps", []),
            "context_file": res.get("context_file", ""),
        },
    }
