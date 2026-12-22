from automation.media_inspector import execute_media_inspection_node

NODE_MANIFEST = {
    "kind": "view_video",
    "title": "View Video",
    "category": "Media",
    "color": "#8b5cf6",
    "icon": "Video",
    "description": "Inspect a local video or [video_variable] on a native video model (fails explicitly on non-video models) and store observations/timeline into a variable.",
    "script_types": ["manual", "auto"],
    "order": 31,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "path",
            "label": "Video File Path / Variable",
            "type": "string",
            "required": True,
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[downloaded_file] or /path/to/clip.mp4",
        },
        {
            "key": "query",
            "label": "Inspection Query / Timeline Focus (Optional)",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "e.g., Extract cut timestamps and spoken lines (optional)",
        },
        {
            "key": "ai_model",
            "label": "Native Video Model & Key",
            "type": "ai_model_picker",
            "default": "",
            "help": "Must be a native video model (e.g. Gemini); non-video models fail explicitly.",
        },
        {
            "key": "output_var",
            "label": "Save Analysis Variable",
            "type": "var_output",
            "placeholder": "[video_analysis]",
        },
    ],
}


async def execute(ctx):
    return await execute_media_inspection_node(ctx, "video")
