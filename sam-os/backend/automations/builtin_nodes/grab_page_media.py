import asyncio
from pathlib import Path

NODE_MANIFEST = {
    "kind": "grab_page_media",
    "title": "Grab Page Media",
    "category": "Media",
    "color": "#ec4899",
    "icon": "Film",
    "description": (
        "Grab or list webpage videos/audio/images (.mp4/.mkv/.mov/.mp3/.png/.jpeg/.webp, no SVGs). "
        "Select whether to download available/matching media directly or return media names only. "
        "Images smaller than Min Image Size (default 500 KB) are automatically filtered out."
    ),
    "script_types": ["manual", "auto"],
    "order": 28,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "mode",
            "label": "Action Mode",
            "type": "select",
            "default": "download",
            "options": [
                {"value": "download", "label": "Download Available Media Directly"},
                {"value": "names_only", "label": "Get Media Names Only"},
            ],
        },
        {
            "key": "media_name",
            "label": "Media Name Filter (Optional)",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Optional filter or [var] (blank = all available media)",
        },
        {
            "key": "tab_id",
            "label": "Tab ID or URL",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[tab_id] or chatgpt.com (optional)",
        },
        {
            "key": "media_type",
            "label": "Media Type",
            "type": "select",
            "default": "all",
            "options": [
                {"value": "all", "label": "All Media (Video + Image + Audio)"},
                {"value": "video", "label": "Videos / Reels Only (.mp4/.mkv/.mov)"},
                {"value": "image", "label": "Images Only (.png/.jpeg/.webp)"},
                {"value": "audio", "label": "Audio Only (.mp3/.m4a/.wav)"},
            ],
        },
        {
            "key": "min_image_kb",
            "label": "Min Image Size (KB)",
            "type": "number",
            "default": 500,
        },
        {
            "key": "limit",
            "label": "Max Items",
            "type": "number",
            "default": 20,
        },
        {
            "key": "output_var",
            "label": "Save Media / Names Variable",
            "type": "var_output",
            "placeholder": "[page_media]",
        },
        {
            "key": "first_file_var",
            "label": "Save First File Variable",
            "type": "var_output",
            "placeholder": "[media_file]",
        },
    ],
}


async def execute(ctx):
    media_name = str(ctx.get("media_name", "") or "").strip()
    tab_id = str(ctx.get("tab_id", "") or "").strip() or None
    media_type = str(ctx.get("media_type", "all") or "all").strip().lower()
    raw_limit = str(ctx.get("limit", "20") or "20").strip()
    limit = int(raw_limit) if raw_limit.isdigit() else 20
    raw_min_kb = str(ctx.get("min_image_kb", "500") or "500").strip()
    min_image_kb = int(raw_min_kb) if raw_min_kb.isdigit() else 500
    raw_mode = str(ctx.get("mode", "") or "").strip().lower()
    legacy_dl = str(ctx.get("download", "") or "").strip().lower()

    if raw_mode in ("download", "names_only", "urls_only"):
        effective_mode = raw_mode
    elif not media_name and legacy_dl != "true":
        effective_mode = "names_only"
    elif legacy_dl == "false":
        effective_mode = "urls_only"
    else:
        effective_mode = "download"

    out_var = str(ctx.get_raw("output_var", "")).strip()
    first_file_var = str(ctx.get_raw("first_file_var", "")).strip()

    payload = {
        "media_type": media_type,
        "limit": limit,
        "mode": effective_mode,
        "min_image_kb": max(0, min_image_kb),
    }
    if media_name:
        payload["media_name"] = media_name
    if tab_id:
        payload["tab_name"] = tab_id
        if str(tab_id).isdigit():
            payload["tabId"] = int(tab_id)

    res = await asyncio.to_thread(ctx.samtools.call_action_sync, "GET_PAGE_MEDIA", payload)
    if res.get("status") != "SUCCESS":
        return {"status": "failed", "error": res.get("error", "Failed grabbing page media.")}

    items = res.get("media") or []

    if effective_mode == "names_only":
        names_only = [
            {
                "index": it.get("index", idx),
                "name": it.get("name", ""),
                "type": it.get("type", "media"),
                **({"size_kb": it["size_kb"]} if it.get("size_kb") else {}),
            }
            for idx, it in enumerate(items, 1)
        ]
        outputs = {}
        if out_var:
            k = ctx.set_var(out_var, names_only)
            if k:
                outputs[k] = ctx.variables.get(k, "")
        return {
            "status": "success",
            "next_handle": "out",
            "remarks": f"Listed {len(names_only)} media name(s) (images >= {min_image_kb} KB; no downloads).",
            "outputs": outputs,
        }

    first_local_path = ""
    kept_items = []
    min_image_bytes = max(0, min_image_kb) * 1024
    image_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}

    if effective_mode == "download" and items:
        try:
            from automation.media_downloader import download_page_media
        except ImportError:
            from backend.automation.media_downloader import download_page_media
        for it in items[:min(len(items), max(1, min(limit, 20)))]:
            is_video_item = media_type == "video" or it.get("type") == "video"
            dl_url = str(it.get("url") or "")
            if is_video_item and it.get("link_url") and (not dl_url or dl_url.startswith("blob:")):
                dl_url = str(it.get("link_url") or "")
            if not dl_url:
                kept_items.append(it)
                continue
            item_tab = tab_id or ((res.get("tab") or {}).get("id") and str(res["tab"]["id"])) or None
            dl = await asyncio.to_thread(
                download_page_media,
                url=dl_url,
                media_type=media_type if media_type != "all" else it.get("type", "auto"),
                tab_name=item_tab,
            )
            if dl.get("status") == "success":
                saved_path = Path(str(dl["file_path"]))
                size_bytes = int(dl.get("size_bytes") or (saved_path.stat().st_size if saved_path.exists() else 0))
                is_img = dl.get("media_type") == "image" or it.get("type") == "image" or saved_path.suffix.lower() in image_exts
                is_hd_dom = (
                    it.get("source") == "dom_img"
                    and max(int(it.get("width") or 0), int(it.get("height") or 0)) >= 720
                    and min(int(it.get("width") or 0), int(it.get("height") or 0)) >= 480
                )
                if is_img and min_image_bytes > 0 and size_bytes < min_image_bytes and not (is_hd_dom and size_bytes >= 50 * 1024):
                    saved_path.unlink(missing_ok=True)
                    continue
                it["local_file"] = str(saved_path)
                it["size_bytes"] = size_bytes
                it["size_kb"] = round(size_bytes / 1024.0, 1)
                if not first_local_path:
                    first_local_path = str(saved_path)
                kept_items.append(it)
            else:
                kept_items.append(it)
    else:
        kept_items = list(items)

    outputs = {}
    if out_var:
        k = ctx.set_var(out_var, kept_items)
        if k:
            outputs[k] = ctx.variables.get(k, "")
    if first_file_var and first_local_path:
        k2 = ctx.set_var(first_file_var, first_local_path)
        if k2:
            outputs[k2] = ctx.variables.get(k2, "")

    target_desc = f"'{media_name}'" if media_name else f"available media (images >= {min_image_kb} KB)"
    return {
        "status": "success",
        "next_handle": "out",
        "remarks": (
            f"Matched {len(kept_items)} media item(s) for {target_desc}"
            + (f" (saved {first_local_path})" if first_local_path else ".")
        ),
        "outputs": outputs,
    }
