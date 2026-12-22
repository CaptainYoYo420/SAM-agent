import asyncio
import json

NODE_MANIFEST = {
    "kind": "get_api",
    "title": "Get API",
    "category": "API",
    "color": "#3b82f6",
    "icon": "Webhook",
    "description": "Capture network request details (URL, auth token, headers, payload) from a Chrome tab into variables.",
    "script_types": ["manual", "auto"],
    "order": 30,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "tab_id",
            "label": "Tab ID or Title",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[urltabID] (leave blank for active tab)",
        },
        {
            "key": "endpoint",
            "label": "Endpoint Filter (URL substring)",
            "type": "api_endpoint_picker",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "/api/v2/leads (leave blank to list all endpoints)",
        },
        {
            "key": "output_var",
            "label": "Save Full API Details Variable",
            "type": "var_output",
            "placeholder": "[api_details]",
        },
        {
            "key": "save_auth_var",
            "label": "Save Auth Token Variable (Optional)",
            "type": "var_output",
            "placeholder": "[auth_token]",
        },
        {
            "key": "save_url_var",
            "label": "Save Full URL Variable (Optional)",
            "type": "var_output",
            "placeholder": "[api_url]",
        },
    ],
}


async def execute(ctx):
    tab_id = str(ctx.get("tab_id", "")).strip() or None
    endpoint = str(ctx.get("endpoint", "")).strip()
    out_var = str(ctx.get_raw("output_var", "")).strip()
    auth_var = str(ctx.get_raw("save_auth_var", "")).strip()
    url_var = str(ctx.get_raw("save_url_var", "")).strip()

    if endpoint:
        import time
        from core.system_logs import record_system_log

        t0 = time.time()
        res = await asyncio.to_thread(ctx.samtools.get_api_request_details, endpoint=endpoint, tab_name=tab_id)
        dur_ms = round((time.time() - t0) * 1000.0, 2)
        if res.get("status") != "SUCCESS":
            err = res.get("error", f"Failed getting API details for '{endpoint}'.")
            record_system_log(
                category="api_request",
                source="node:get_api",
                title=f"Get API failed for {endpoint}",
                level="error",
                status="failed",
                duration_ms=dur_ms,
                details={"endpoint": endpoint, "tab_id": tab_id or "active", "error": err},
            )
            return {"status": "failed", "error": err}
        details = res.get("details") or {}
        record_system_log(
            category="api_request",
            source="node:get_api",
            title=f"Captured {details.get('method', 'GET')} {details.get('url') or endpoint}",
            level="info",
            status=str(details.get("status") or "200"),
            duration_ms=dur_ms,
            details={
                "url": details.get("url") or endpoint,
                "method": details.get("method"),
                "headers": details.get("headers") or {},
                "payload": details.get("payload"),
            },
        )
        payload_out = details
        outputs = {}
        if out_var:
            k = ctx.set_var(out_var, payload_out)
            if k:
                outputs[k] = ctx.variables.get(k, "")
        if auth_var:
            tokens = details.get("authorizationTokens") or []
            auth_val = tokens[0] if tokens else str(details.get("authorization") or "")
            k = ctx.set_var(auth_var, auth_val)
            if k:
                outputs[k] = ctx.variables.get(k, "")
        if url_var:
            k = ctx.set_var(url_var, str(details.get("url") or ""))
            if k:
                outputs[k] = ctx.variables.get(k, "")
        return {
            "status": "success",
            "next_handle": "out",
            "remarks": f"Captured API details for '{details.get('url') or endpoint}'.",
            "outputs": outputs,
        }

    # No specific endpoint given -> capture endpoint index for the tab
    res = await asyncio.to_thread(ctx.samtools.get_api_requests, tab_name=tab_id)
    if res.get("status") != "SUCCESS":
        return {"status": "failed", "error": res.get("error", "Failed listing captured API requests.")}
    endpoints = res.get("endpoints") or []
    outputs = {}
    if out_var:
        k = ctx.set_var(out_var, endpoints)
        if k:
            outputs[k] = ctx.variables.get(k, "")
    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"Captured {len(endpoints)} API endpoint(s) from tab.",
        "outputs": outputs,
    }
