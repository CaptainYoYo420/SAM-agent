import asyncio
import json

NODE_MANIFEST = {
    "kind": "send_api",
    "title": "Send API",
    "category": "API",
    "color": "#1d4ed8",
    "icon": "Send",
    "description": "Dispatch an HTTP/API request via Chrome tab session (SamTools) or direct HTTP and store response in a variable.",
    "script_types": ["manual", "auto"],
    "order": 31,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "execution_mode",
            "label": "Transport Mode",
            "type": "select",
            "default": "chrome_tab",
            "options": [
                {"value": "chrome_tab", "label": "Chrome Tab Context (with browser cookies/session)"},
                {"value": "direct_http", "label": "Direct HTTP Request (httpx, no tab needed)"},
            ],
        },
        {
            "key": "tab_id",
            "label": "Tab ID or Title",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[urltabID] or Portal Title",
            "show_if": {"field": "execution_mode", "equals": "chrome_tab"},
        },
        {
            "key": "endpoint",
            "label": "Endpoint / URL",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "https://api.example.com/leads/[lead_id]",
        },
        {
            "key": "method",
            "label": "HTTP Method",
            "type": "select",
            "default": "GET",
            "options": [
                {"value": "GET", "label": "GET"},
                {"value": "POST", "label": "POST"},
                {"value": "PUT", "label": "PUT"},
                {"value": "PATCH", "label": "PATCH"},
                {"value": "DELETE", "label": "DELETE"},
            ],
        },
        {
            "key": "auth_type",
            "label": "Auth Type",
            "type": "select",
            "default": "none",
            "options": [
                {"value": "none", "label": "None"},
                {"value": "Bearer", "label": "Bearer Token"},
                {"value": "Basic", "label": "Basic"},
            ],
        },
        {
            "key": "auth_token",
            "label": "Auth Token",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[auth_token]",
        },
        {
            "key": "headers",
            "label": "Headers (JSON)",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": '{"Accept": "application/json"}',
        },
        {
            "key": "body_type",
            "label": "Body Type",
            "type": "select",
            "default": "json",
            "options": [
                {"value": "json", "label": "JSON"},
                {"value": "form", "label": "Form"},
                {"value": "text", "label": "Raw Text"},
            ],
        },
        {
            "key": "body",
            "label": "Request Body",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": '{"month": "[month]", "leadId": "[lead_id]"}',
        },
        {
            "key": "output_var",
            "label": "Save Response Variable",
            "type": "var_output",
            "placeholder": "[api_response]",
        },
        {
            "key": "status_var",
            "label": "Save HTTP Status Variable (Optional)",
            "type": "var_output",
            "placeholder": "[http_status]",
        },
    ],
}


async def execute(ctx):
    mode = str(ctx.get("execution_mode", "chrome_tab")).strip()
    tab_id = str(ctx.get("tab_id", "")).strip()
    endpoint = str(ctx.get("endpoint", "")).strip()
    method = str(ctx.get("method", "GET")).strip().upper()
    auth_type = str(ctx.get("auth_type", "none")).strip()
    auth_token = str(ctx.get("auth_token", "")).strip()
    body_type = str(ctx.get("body_type", "json")).strip().lower()
    raw_headers = str(ctx.get("headers", "")).strip()
    raw_body = str(ctx.get("body", "")).strip()
    out_var = str(ctx.get_raw("output_var", "")).strip()
    status_var = str(ctx.get_raw("status_var", "")).strip()

    if not endpoint:
        return {"status": "failed", "error": "Send API node requires an endpoint URL."}

    headers_dict = {}
    if raw_headers:
        try:
            headers_dict = json.loads(raw_headers)
        except Exception:
            headers_dict = {}

    parsed_body = None
    if raw_body:
        if body_type == "json":
            try:
                parsed_body = json.loads(raw_body)
            except Exception:
                parsed_body = raw_body
        else:
            parsed_body = raw_body

    outputs = {}
    if mode == "direct_http":
        import time
        import httpx
        from core.system_logs import record_system_log

        t0 = time.time()
        req_headers = dict(headers_dict)
        if auth_type.lower() == "bearer" and auth_token:
            req_headers["Authorization"] = f"Bearer {auth_token}"
        elif auth_type.lower() == "basic" and auth_token:
            req_headers["Authorization"] = f"Basic {auth_token}"

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                kwargs = {"method": method, "url": endpoint, "headers": req_headers}
                if parsed_body is not None and method not in ("GET", "HEAD"):
                    if isinstance(parsed_body, (dict, list)) and body_type == "json":
                        kwargs["json"] = parsed_body
                    elif isinstance(parsed_body, dict) and body_type == "form":
                        kwargs["data"] = parsed_body
                    else:
                        kwargs["content"] = str(parsed_body)
                resp = await client.request(**kwargs)
        except Exception as req_exc:
            dur_ms = round((time.time() - t0) * 1000.0, 2)
            record_system_log(
                category="api_request",
                source="node:send_api:direct_http",
                title=f"{method} {endpoint} EXCEPTION: {req_exc}",
                level="error",
                status="failed",
                duration_ms=dur_ms,
                details={"method": method, "endpoint": endpoint, "headers": req_headers, "error": str(req_exc)},
            )
            return {"status": "failed", "error": f"HTTP request failed: {req_exc}", "outputs": outputs}

        dur_ms = round((time.time() - t0) * 1000.0, 2)
        resp_payload = resp.text
        http_status = str(resp.status_code)
        if out_var:
            k = ctx.set_var(out_var, resp_payload)
            if k:
                outputs[k] = ctx.variables.get(k, "")
        if status_var:
            k = ctx.set_var(status_var, http_status)
            if k:
                outputs[k] = ctx.variables.get(k, "")
        record_system_log(
            category="api_request",
            source="node:send_api:direct_http",
            title=f"{method} {endpoint} -> HTTP {resp.status_code}",
            level="error" if resp.status_code >= 400 else "success",
            status=f"HTTP {resp.status_code}",
            duration_ms=dur_ms,
            details={
                "method": method,
                "endpoint": endpoint,
                "request_headers": req_headers,
                "request_body": parsed_body,
                "status_code": resp.status_code,
                "response_headers": dict(resp.headers),
                "response_preview": resp_payload[:1500],
            },
        )
        if resp.status_code >= 400:
            return {"status": "failed", "error": f"HTTP {resp.status_code}: {resp.text[:300]}", "outputs": outputs}
        return {
            "status": "success",
            "next_handle": "out",
            "remarks": f"HTTP {resp.status_code} from {method} {endpoint}",
            "outputs": outputs,
        }

    # Default: execute via SamTools in browser tab context
    args = [
        tab_id or "active",
        endpoint,
        method,
        auth_type,
        auth_token,
        body_type,
        json.dumps(parsed_body) if isinstance(parsed_body, (dict, list)) else (raw_body or ""),
        json.dumps(headers_dict) if headers_dict else "{}",
    ]
    res = await asyncio.to_thread(ctx.commands.handle_send_api_request, args)
    if res.get("status") != "success":
        return {"status": "failed", "error": res.get("remarks", "Send API failed.")}
    result_obj = res.get("result") or {}
    resp_body = result_obj.get("body") if isinstance(result_obj, dict) and "body" in result_obj else result_obj
    http_status = str(result_obj.get("statusCode") or result_obj.get("status") or "200")
    if out_var:
        k = ctx.set_var(out_var, resp_body)
        if k:
            outputs[k] = ctx.variables.get(k, "")
    if status_var:
        k = ctx.set_var(status_var, http_status)
        if k:
            outputs[k] = ctx.variables.get(k, "")
    return {
        "status": "success",
        "next_handle": "out",
        "remarks": res.get("remarks", f"Sent {method} {endpoint}."),
        "outputs": outputs,
    }
