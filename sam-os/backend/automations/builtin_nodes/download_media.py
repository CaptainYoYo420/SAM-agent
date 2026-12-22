import asyncio

NODE_MANIFEST = {
    "kind": "download_media",
    "title": "Download Media / File",
    "category": "Media",
    "color": "#8b5cf6",
    "icon": "Download",
    "description": "Download a Reel, YouTube/Facebook video, image, audio, or file URL into a local File Variable for inspection or uploading.",
    "script_types": ["manual", "auto"],
    "order": 29,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "url",
            "label": "Media / Reel / Page URL",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "https://www.instagram.com/reel/... or [media_url]",
        },
        {
            "key": "media_type",
            "label": "Media Type",
            "type": "select",
            "default": "auto",
            "options": [
                {"value": "auto", "label": "Auto Detect"},
                {"value": "video", "label": "Video (MP4)"},
                {"value": "image", "label": "Image"},
                {"value": "audio", "label": "Audio (MP3)"},
                {"value": "file", "label": "Document / File"},
            ],
        },
        {
            "key": "max_height",
            "label": "Max Video Quality",
            "type": "select",
            "default": "720",
            "options": [
                {"value": "720", "label": "720p (Recommended for AI)"},
                {"value": "1080", "label": "1080p HD"},
                {"value": "480", "label": "480p Fast"},
                {"value": "best", "label": "Best Available"},
            ],
        },
        {
            "key": "tab_id",
            "label": "Chrome Tab (Cookies/Fallback)",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[tab_id] or domain (optional)",
        },
        {
            "key": "output_var",
            "label": "Save File Variable",
            "type": "var_output",
            "placeholder": "[downloaded_file]",
        },
    ],
}


async def execute(ctx):
    url = str(ctx.get("url", "") or "").strip()
    media_type = str(ctx.get("media_type", "auto") or "auto").strip().lower()
    max_height = str(ctx.get("max_height", "720") or "720").strip()
    tab_id = str(ctx.get("tab_id", "") or "").strip() or None
    out_var = str(ctx.get_raw("output_var", "")).strip()

    try:
        from automation.media_downloader import download_page_media
    except ImportError:
        from backend.automation.media_downloader import download_page_media

    res = await asyncio.to_thread(
        download_page_media,
        url=url,
        media_type=media_type,
        tab_name=tab_id,
        max_height=max_height,
    )
    if res.get("status") != "success":
        return {"status": "failed", "error": res.get("error", "Media download failed.")}

    outputs = {}
    if out_var:
        k = ctx.set_var(out_var, res["file_path"])
        if k:
            outputs[k] = ctx.variables.get(k, "")

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"Downloaded {res.get('media_type', 'media')} to {res.get('file_path')} ({res.get('size_bytes', 0)} bytes).",
        "outputs": outputs,
    }
