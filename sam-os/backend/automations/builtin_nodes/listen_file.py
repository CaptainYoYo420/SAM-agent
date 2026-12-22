from automation.media_inspector import execute_media_inspection_node

NODE_MANIFEST = {
    "kind": "listen_file",
    "title": "Listen Audio",
    "category": "Media",
    "color": "#10b981",
    "icon": "AudioLines",
    "description": "Transcribe or query a local audio file or [audio_variable] on a native audio model and store the output into a variable.",
    "script_types": ["manual", "auto"],
    "order": 32,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "path",
            "label": "Audio File Path / Variable",
            "type": "string",
            "required": True,
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[audio_file] or /path/to/voice.mp3",
        },
        {
            "key": "query",
            "label": "Transcription / Query Focus (Optional)",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "e.g., Verbatim timestamped transcript (optional)",
        },
        {
            "key": "ai_model",
            "label": "Native Audio Model & Key",
            "type": "ai_model_picker",
            "default": "",
            "help": "Must be a native audio model (e.g. Gemini); non-audio models fail explicitly.",
        },
        {
            "key": "output_var",
            "label": "Save Transcript / Output Variable",
            "type": "var_output",
            "placeholder": "[audio_transcript]",
        },
    ],
}


async def execute(ctx):
    return await execute_media_inspection_node(ctx, "audio")
