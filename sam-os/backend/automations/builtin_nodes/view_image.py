from automation.media_inspector import execute_media_inspection_node

NODE_MANIFEST = {
    "kind": "view_image",
    "title": "View Image",
    "category": "Media",
    "color": "#06b6d4",
    "icon": "Image",
    "description": "Inspect a local image or [file_variable] on a native vision model and store the analysis into a variable.",
    "script_types": ["manual", "auto"],
    "order": 30,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "path",
            "label": "Image File Path / Variable",
            "type": "string",
            "required": True,
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[downloaded_file] or /path/to/image.png",
        },
        {
            "key": "query",
            "label": "Inspection Query (Optional)",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "What to extract or inspect (optional)",
        },
        {
            "key": "ai_model",
            "label": "Native Vision Model & Key",
            "type": "ai_model_picker",
            "default": "",
            "help": "Uses a native vision model from Configurations or inherits Media image model defaults.",
        },
        {
            "key": "output_var",
            "label": "Save Analysis Variable",
            "type": "var_output",
            "placeholder": "[image_analysis]",
        },
    ],
}


async def execute(ctx):
    return await execute_media_inspection_node(ctx, "image")
