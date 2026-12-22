from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional


def parse_openapi_endpoints(spec_text: str) -> List[Dict[str, Any]]:
    """Extract endpoint definitions from OpenAPI/Swagger JSON (or YAML when pyyaml is available)."""
    raw = str(spec_text or "").strip()
    if not raw:
        return []
    doc: Optional[Dict[str, Any]] = None
    try:
        doc = json.loads(raw)
    except Exception:
        try:
            import yaml  # type: ignore

            loaded = yaml.safe_load(raw)
            if isinstance(loaded, dict):
                doc = loaded
        except Exception:
            doc = None

    if not isinstance(doc, dict) or not isinstance(doc.get("paths"), dict):
        return []

    base_url = ""
    servers = doc.get("servers")
    if isinstance(servers, list) and servers and isinstance(servers[0], dict):
        base_url = str(servers[0].get("url") or "").rstrip("/")

    endpoints: List[Dict[str, Any]] = []
    for path, methods in doc["paths"].items():
        if not isinstance(methods, dict):
            continue
        for method, meta in methods.items():
            ml = str(method).lower()
            if ml not in ("get", "post", "put", "patch", "delete") or not isinstance(meta, dict):
                continue
            params: List[str] = []
            for p in meta.get("parameters") or []:
                if isinstance(p, dict) and p.get("name"):
                    params.append(str(p["name"]))
            body_fields: List[str] = []
            req_body = meta.get("requestBody") or {}
            if isinstance(req_body, dict):
                content = req_body.get("content") or {}
                app_json = content.get("application/json") or {}
                schema = app_json.get("schema") or {}
                props = schema.get("properties") or {}
                if isinstance(props, dict):
                    body_fields = [str(k) for k in props.keys()]
            op_id = str(meta.get("operationId") or f"{ml}_{path}").strip()
            endpoints.append({
                "name": op_id,
                "method": ml.upper(),
                "url": f"{base_url}{path}" if base_url else str(path),
                "description": str(meta.get("summary") or meta.get("description") or f"{ml.upper()} {path}").strip(),
                "params": params,
                "body_fields": body_fields,
            })
    return endpoints


_API_NODE_BODY = '''
async def execute(ctx):
    url = str(ctx.get("url", "")).strip()
    if not url:
        return {"status": "failed", "error": "API node missing URL."}

    headers = {"Accept": "application/json"}
    if _AUTH_PROFILE_ID:
        auth_res = ctx.resolve_auth(_AUTH_PROFILE_ID)
        if auth_res.get("status") != "ok":
            return {"status": "failed", "error": auth_res.get("error") or "Auth failed."}
        headers.update(auth_res.get("headers") or {})

    query_params = {}
    for p in _PARAM_KEYS:
        val = str(ctx.get(f"param_{p}", "")).strip()
        placeholder = "{" + p + "}"
        if placeholder in url:
            if not val:
                return {"status": "failed", "error": f"Missing required URL path parameter: {p}"}
            url = url.replace(placeholder, val)
        elif val:
            query_params[p] = val

    body_payload = None
    if _BODY_KEYS:
        body_payload = {}
        for b in _BODY_KEYS:
            v = ctx.get(f"body_{b}", "")
            if v != "":
                body_payload[b] = v
    elif _METHOD != "GET":
        raw_b = str(ctx.get("json_body", "")).strip()
        if raw_b:
            try:
                body_payload = json.loads(raw_b)
            except Exception:
                body_payload = raw_b

    async with httpx.AsyncClient(timeout=25.0) as client:
        resp = await client.request(
            method=_METHOD,
            url=url,
            headers=headers,
            params=query_params or None,
            json=body_payload if isinstance(body_payload, (dict, list)) else None,
            content=body_payload if isinstance(body_payload, str) else None,
        )
        need_refresh = resp.status_code in (401, 403)
        if not need_refresh and resp.status_code >= 400:
            low_txt = (resp.text or "").lower()
            need_refresh = any(m in low_txt for m in ("no auth token", "unauthorized", "invalid token", "token expired", "session expired"))
        if need_refresh and _AUTH_PROFILE_ID:
            refreshed = ctx.resolve_auth(_AUTH_PROFILE_ID, force_browser_check=True)
            if refreshed.get("status") == "ok":
                headers.update(refreshed.get("headers") or {})
                resp = await client.request(
                    method=_METHOD,
                    url=url,
                    headers=headers,
                    params=query_params or None,
                    json=body_payload if isinstance(body_payload, (dict, list)) else None,
                    content=body_payload if isinstance(body_payload, str) else None,
                )

    out_var = str(ctx.get_raw("output_var", "")).strip()
    outputs = {}
    if out_var:
        k = ctx.set_var(out_var, resp.text)
        if k:
            outputs[k] = ctx.variables.get(k, "")

    if resp.status_code >= 400:
        return {
            "status": "failed",
            "error": f"HTTP {resp.status_code}: {resp.text[:400]}",
            "outputs": outputs,
        }

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": f"HTTP {resp.status_code} ({len(resp.text)} chars)",
        "outputs": outputs,
    }
'''


def _build_api_node_source(
    kind: str,
    group_name: str,
    method: str,
    url_template: str,
    description: str,
    auth_profile_id: str,
    params: List[str],
    body_fields: List[str],
) -> str:
    # Auto-detect path params like `{ticket_id}` in `url_template` so UI inputs are always generated
    detected_params = re.findall(r"\{([A-Za-z0-9_]+)\}", url_template or "")
    merged_params: List[str] = []
    for p in list(params or []) + detected_params:
        p_clean = str(p).strip()
        if p_clean and p_clean not in merged_params:
            merged_params.append(p_clean)

    fields: List[Dict[str, Any]] = [
        {
            "key": "url",
            "label": "Endpoint URL",
            "type": "string",
            "default": url_template,
            "supports_vars": True,
            "supports_mode": True,
        }
    ]
    for p in merged_params:
        fields.append({
            "key": f"param_{p}",
            "label": f"Param: {p}",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": f"[{p}]",
        })
    for bf in body_fields:
        fields.append({
            "key": f"body_{bf}",
            "label": f"Body: {bf}",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": f"[{bf}]",
        })
    if method != "GET" and not body_fields:
        fields.append({
            "key": "json_body",
            "label": "JSON Body",
            "type": "textarea",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": '{"key": "[val]"}',
        })
    fields.append({
        "key": "output_var",
        "label": "Save Response Variable",
        "type": "var_output",
        "placeholder": "[api_response]",
    })

    _method_colors = {
        "GET": "#0284c7",
        "POST": "#059669",
        "PUT": "#d97706",
        "PATCH": "#d97706",
        "DELETE": "#dc2626",
    }
    manifest = {
        "kind": kind,
        "title": f"{group_name}: {method} {url_template.split('/')[-1] or kind}",
        "category": f"API · {group_name}",
        "group": group_name,
        "color": _method_colors.get(method, "#0284c7"),
        "icon": "Webhook",
        "description": description or f"{method} {url_template}",
        "script_types": ["manual", "auto"],
        "order": 70,
        "ports": {
            "inputs": [{"id": "in", "label": "In"}],
            "outputs": [{"id": "out", "label": "Next"}],
        },
        "fields": fields,
    }

    import pprint

    header = (
        "import json\n"
        "import httpx\n\n"
        f"NODE_MANIFEST = {pprint.pformat(manifest, indent=4, width=100)}\n\n"
        f"_METHOD = {repr(method)}\n"
        f"_AUTH_PROFILE_ID = {repr(auth_profile_id)}\n"
        f"_PARAM_KEYS = {repr(merged_params)}\n"
        f"_BODY_KEYS = {repr(body_fields)}\n"
    )
    return header + _API_NODE_BODY


def generate_api_nodes_from_spec(
    group: str,
    endpoints: Optional[List[Dict[str, Any]]] = None,
    spec_text: str = "",
    base_url: str = "",
    auth_profile_id: str = "",
    login_url: str = "",
    auth_type: str = "jwt_bearer",
    api_key_or_token: str = "",
) -> Dict[str, Any]:
    """
    Create an Auth Vault profile (preserving login_url for JWT/Session portals) and
    generate one grouped Node Addon per API endpoint.
    """
    from urllib.parse import urlparse
    from automations.addon_registry import get_addon_registry
    from automations.auth_vault import save_auth_profile
    from automations.automation_index import rebuild_automation_index

    grp = re.sub(r"[^a-z0-9_-]", "_", str(group or "custom_api").strip().lower()).strip("_") or "custom_api"

    resolved_auth_id = auth_profile_id.strip()
    captured_from_chrome = False
    if login_url or base_url or api_key_or_token or resolved_auth_id:
        profile_payload: Dict[str, Any] = {
            "id": resolved_auth_id or f"{grp}_auth",
            "label": f"{grp} Auth",
            "auth_type": auth_type,
        }
        if login_url or base_url:
            profile_payload["login_url"] = login_url or base_url
        if api_key_or_token:
            profile_payload["token"] = api_key_or_token
        saved_auth = save_auth_profile(profile_payload)
        resolved_auth_id = saved_auth["id"]
        # Automatically harvest live Chrome JWTs, HttpOnly cookies, and custom headers when portal is open
        try:
            from automations.auth_vault import capture_auth_now

            cap_res = capture_auth_now(resolved_auth_id)
            captured_from_chrome = bool(cap_res.get("captured"))
        except Exception:
            pass

    eff_base = str(base_url or "").strip().rstrip("/")
    if not eff_base and login_url.startswith(("http://", "https://")):
        parsed = urlparse(login_url)
        if parsed.scheme and parsed.netloc:
            eff_base = f"{parsed.scheme}://{parsed.netloc}"

    ep_list = list(endpoints or [])
    if not ep_list and spec_text.strip():
        ep_list = parse_openapi_endpoints(spec_text)

    if not ep_list:
        raise ValueError("Provide either 'endpoints' list or valid OpenAPI JSON/YAML 'spec_text'.")

    reg = get_addon_registry()
    created: List[Dict[str, str]] = []
    for idx, ep in enumerate(ep_list):
        method = str(ep.get("method") or "GET").upper()
        ep_url = str(ep.get("url") or ep.get("path") or "").strip()
        if ep_url and not ep_url.startswith(("http://", "https://")):
            if not eff_base:
                raise ValueError(
                    f"Endpoint '{ep_url}' is missing 'https://' protocol and no 'base_url' was provided."
                )
            ep_url = f"{eff_base}/{ep_url.lstrip('/')}"
        raw_name = str(ep.get("name") or f"{method.lower()}_{idx + 1}").lower()
        ep_slug = re.sub(r"[^a-z0-9_]", "_", raw_name).strip("_") or f"ep_{idx + 1}"
        kind = f"api_{grp}_{ep_slug}"[:60]
        src = _build_api_node_source(
            kind=kind,
            group_name=grp,
            method=method,
            url_template=ep_url,
            description=str(ep.get("description") or ""),
            auth_profile_id=resolved_auth_id,
            params=[str(p) for p in (ep.get("params") or [])],
            body_fields=[str(b) for b in (ep.get("body_fields") or [])],
        )
        reg.save_node_source(kind, src)
        created.append({"kind": kind, "method": method, "url": ep_url, "group": grp})

    rebuild_automation_index()
    return {
        "status": "ok",
        "group": grp,
        "auth_profile_id": resolved_auth_id,
        "captured_from_chrome": captured_from_chrome,
        "created_count": len(created),
        "nodes": created,
    }
