import asyncio

NODE_MANIFEST = {
    "kind": "upload_file",
    "title": "Upload File to Web",
    "category": "Browser",
    "color": "#06b6d4",
    "icon": "Upload",
    "description": "Upload a local file or [file_variable] (video, image, .xlsx, .csv, .pdf) directly into a webpage <input type='file'> upload field.",
    "script_types": ["manual", "auto"],
    "order": 16,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "file_path",
            "label": "File Path / File Variable",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[downloaded_file] or /path/to/file.mp4",
        },
        {
            "key": "selector",
            "label": "Upload Input Selector",
            "type": "selector_with_picker",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "input[type='file'] (optional)",
        },
        {
            "key": "target_label",
            "label": "Fallback Label / Button Text",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Upload Video / Choose File (optional)",
        },
        {
            "key": "tab_id",
            "label": "Tab ID or URL",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[tab_id] (optional)",
        },
        {
            "key": "output_var",
            "label": "Save Upload Result Variable",
            "type": "var_output",
            "placeholder": "[upload_result]",
        },
    ],
}


async def execute(ctx):
    file_path = str(ctx.get("file_path", "") or "").strip()
    selector = str(ctx.get("selector", "") or "").strip()
    target_label = str(ctx.get("target_label", "") or "").strip()
    tab_id = str(ctx.get("tab_id", "") or "").strip() or None
    out_var = str(ctx.get_raw("output_var", "")).strip()

    if not file_path:
        return {"status": "failed", "error": "Missing File Path / File Variable."}

    if hasattr(ctx.samtools, "upload_file_to_input"):
        res = await asyncio.to_thread(
            ctx.samtools.upload_file_to_input,
            file_path=file_path,
            selector=selector,
            target=target_label,
            tab_name=tab_id,
        )
    else:
        import base64
        import mimetypes
        from pathlib import Path

        p = Path(file_path).expanduser()
        if not p.exists() or not p.is_file():
            return {"status": "failed", "error": f"File not found: {p}"}
        mime, _ = mimetypes.guess_type(str(p))
        payload = {
            "selector": selector,
            "target": target_label,
            "fileName": p.name,
            "mimeType": mime or "application/octet-stream",
            "base64Data": base64.b64encode(p.read_bytes()).decode("ascii"),
        }
        if tab_id:
            payload["tab_name"] = tab_id
            if str(tab_id).isdigit():
                payload["tabId"] = int(tab_id)
        res = await asyncio.to_thread(ctx.samtools.call_action_sync, "UPLOAD_FILE_TO_INPUT", payload, timeout=45.0)
    if res.get("status") != "SUCCESS":
        return {"status": "failed", "error": res.get("error", "Web file upload failed.")}

    outputs = {}
    if out_var:
        k = ctx.set_var(out_var, res.get("fileName", file_path))
        if k:
            outputs[k] = ctx.variables.get(k, "")

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"Uploaded '{res.get('fileName')}' ({res.get('sizeBytes', 0)} bytes) into web file input.",
        "outputs": outputs,
    }
