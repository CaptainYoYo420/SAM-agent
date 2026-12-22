import httpx

TOOL_MANIFEST = {
    "name": "http_json_request",
    "description": "Custom Addon Tool: Fetch or POST JSON over HTTP(S) without requiring an open browser tab.",
    "parameters": {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Full HTTPS URL."},
            "method": {"type": "string", "enum": ["GET", "POST", "PUT", "DELETE"], "description": "HTTP method."},
            "headers": {"type": "object", "description": "Optional HTTP headers map."},
            "body": {"type": "object", "description": "Optional JSON request body."},
        },
        "required": ["url"],
    },
}


async def run(args, ctx):
    url = str((args or {}).get("url") or "").strip()
    if not url:
        return {"status": "failed", "remarks": "Missing 'url' parameter."}
    method = str((args or {}).get("method") or "GET").upper()
    headers = (args or {}).get("headers") or {}
    body = (args or {}).get("body")
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.request(
            method=method,
            url=url,
            headers=headers if isinstance(headers, dict) else {},
            json=body if body is not None and method != "GET" else None,
        )
    return {
        "status": "success" if resp.status_code < 400 else "failed",
        "status_code": resp.status_code,
        "remarks": resp.text[:4000],
    }
