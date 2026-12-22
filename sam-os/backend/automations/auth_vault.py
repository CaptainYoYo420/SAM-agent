from __future__ import annotations

import base64
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from automations.store import get_automations_dir

_CAPTURE_SESSIONS: Dict[str, Dict[str, Any]] = {}


def _vault_path() -> Path:
    return get_automations_dir() / "auth_vault.json"


def _load_vault() -> Dict[str, Dict[str, Any]]:
    p = _vault_path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        profiles = data.get("profiles") if isinstance(data, dict) else None
        return profiles if isinstance(profiles, dict) else {}
    except Exception:
        return {}


def _save_vault(profiles: Dict[str, Dict[str, Any]]) -> None:
    p = _vault_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"profiles": profiles}, indent=2, ensure_ascii=False), encoding="utf-8")


def decode_jwt_exp(token: str) -> Optional[float]:
    """Decode JWT payload `exp` timestamp without external dependencies."""
    raw = str(token or "").strip()
    if raw.lower().startswith("bearer "):
        raw = raw[7:].strip()
    parts = raw.split(".")
    if len(parts) != 3:
        return None
    try:
        payload_b64 = parts[1] + "=" * (-len(parts[1]) % 4)
        decoded = base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8")
        obj = json.loads(decoded)
        exp = obj.get("exp")
        if isinstance(exp, (int, float)) and exp > 0:
            return float(exp)
    except Exception:
        return None
    return None


def _mask_secret(secret: str) -> str:
    s = str(secret or "").strip()
    if not s:
        return ""
    if len(s) <= 10:
        return s[:2] + "***" + s[-2:]
    return s[:6] + "…" + s[-4:]


def _profile_status(prof: Dict[str, Any]) -> Dict[str, Any]:
    token = str(prof.get("token") or "").strip()
    cookies = str(prof.get("cookies") or "").strip()
    extra_headers = prof.get("extra_headers") if isinstance(prof.get("extra_headers"), dict) else {}
    has_secret = bool(token or cookies or extra_headers)
    expires_at = prof.get("expires_at")
    now = time.time()
    if not has_secret:
        return {"status": "missing", "expires_in_sec": None}
    if isinstance(expires_at, (int, float)) and expires_at > 0:
        rem = round(float(expires_at) - now)
        if rem <= 0:
            return {"status": "expired", "expires_in_sec": rem}
        if rem <= 900:
            return {"status": "expiring_soon", "expires_in_sec": rem}
        return {"status": "valid", "expires_in_sec": rem}
    return {"status": "valid", "expires_in_sec": None}


def mask_profile(prof: Dict[str, Any]) -> Dict[str, Any]:
    st = _profile_status(prof)
    extra_headers = prof.get("extra_headers") if isinstance(prof.get("extra_headers"), dict) else {}
    cookies_str = str(prof.get("cookies") or "").strip()
    cookie_count = len([c for c in cookies_str.split(";") if "=" in c]) if cookies_str else 0
    return {
        "id": prof.get("id", ""),
        "label": prof.get("label", ""),
        "login_url": prof.get("login_url", ""),
        "domain": prof.get("domain", ""),
        "auth_type": prof.get("auth_type", "jwt_bearer"),
        "header_name": prof.get("header_name", "Authorization"),
        "token_prefix": prof.get("token_prefix", "Bearer "),
        "token_preview": _mask_secret(prof.get("token", "")),
        "has_token": bool(str(prof.get("token") or "").strip()),
        "has_cookies": bool(cookies_str),
        "cookie_count": cookie_count,
        "has_headers": bool(extra_headers),
        "header_keys": sorted(str(k) for k in extra_headers.keys()),
        "expires_at": prof.get("expires_at"),
        "status": st["status"],
        "expires_in_sec": st["expires_in_sec"],
        "notes": prof.get("notes", ""),
        "updated_at": prof.get("updated_at"),
    }


def list_auth_profiles(mask_secrets: bool = True) -> List[Dict[str, Any]]:
    profiles = _load_vault()
    items = list(profiles.values())
    items.sort(key=lambda x: str(x.get("label") or x.get("id") or "").lower())
    return [mask_profile(p) if mask_secrets else p for p in items]


def get_auth_profile(profile_id: str) -> Optional[Dict[str, Any]]:
    clean = re.sub(r"[^a-zA-Z0-9_-]", "_", str(profile_id or "").strip()).strip("_")
    if not clean:
        return None
    return _load_vault().get(clean)


def save_auth_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    raw_id = str(data.get("id") or data.get("label") or f"auth_{uuid.uuid4().hex[:6]}").strip()
    pid = re.sub(r"[^a-zA-Z0-9_-]", "_", raw_id.lower()).strip("_")
    if not pid:
        pid = f"auth_{uuid.uuid4().hex[:6]}"

    profiles = _load_vault()
    existing = profiles.get(pid, {})

    login_url = str(data.get("login_url") if data.get("login_url") is not None else existing.get("login_url", "")).strip()
    domain = str(data.get("domain") or "").strip()
    if not domain and login_url:
        try:
            domain = urlparse(login_url).hostname or ""
        except Exception:
            domain = ""
    if not domain:
        domain = str(existing.get("domain") or "").strip()

    auth_type = str(data.get("auth_type") or existing.get("auth_type") or "jwt_bearer").strip()
    default_header = "Cookie" if auth_type == "session_cookie" else ("X-API-Key" if auth_type == "api_key" else "Authorization")
    default_prefix = "Bearer " if auth_type == "jwt_bearer" else ("Basic " if auth_type == "basic" else "")

    header_name = str(
        data.get("header_name") if data.get("header_name") is not None else existing.get("header_name") or default_header
    ).strip()
    token_prefix = str(
        data.get("token_prefix") if data.get("token_prefix") is not None else existing.get("token_prefix", default_prefix)
    )

    token = str(data.get("token") if data.get("token") is not None else existing.get("token", "")).strip()
    if auth_type == "jwt_bearer" and token.lower().startswith("bearer ") and token_prefix.lower().startswith("bearer"):
        token = token[7:].strip()

    cookies = str(data.get("cookies") if data.get("cookies") is not None else existing.get("cookies", "")).strip()
    raw_extra = data.get("extra_headers") if data.get("extra_headers") is not None else existing.get("extra_headers", {})
    extra_headers: Dict[str, str] = {}
    if isinstance(raw_extra, dict):
        for hk, hv in raw_extra.items():
            hks = str(hk or "").strip()
            hvs = str(hv or "").strip()
            if hks and hvs and hks.lower() != "cookie" and (not token or hks.lower() != header_name.lower()):
                extra_headers[hks] = hvs
    expires_at = data.get("expires_at")
    if token:
        decoded_exp = decode_jwt_exp(token)
        if decoded_exp is not None:
            expires_at = decoded_exp
    elif data.get("token") == "":
        expires_at = None
    else:
        expires_at = existing.get("expires_at")

    prof = {
        "id": pid,
        "label": str(data.get("label") or existing.get("label") or pid).strip(),
        "login_url": login_url,
        "domain": domain,
        "auth_type": auth_type,
        "header_name": header_name,
        "token_prefix": token_prefix,
        "token": token,
        "cookies": cookies,
        "extra_headers": extra_headers,
        "expires_at": expires_at,
        "notes": str(data.get("notes") if data.get("notes") is not None else existing.get("notes", "")).strip(),
        "updated_at": time.time(),
    }
    profiles[pid] = prof
    _save_vault(profiles)
    return mask_profile(prof)


def delete_auth_profile(profile_id: str) -> bool:
    profiles = _load_vault()
    if profile_id in profiles:
        profiles.pop(profile_id)
        _save_vault(profiles)
        return True
    return False


def build_auth_headers(profile: Dict[str, Any]) -> Dict[str, str]:
    headers: Dict[str, str] = {}
    auth_type = str(profile.get("auth_type") or "jwt_bearer").strip()
    token = str(profile.get("token") or "").strip()
    cookies = str(profile.get("cookies") or "").strip()
    header_name = str(profile.get("header_name") or "Authorization").strip()
    prefix = str(profile.get("token_prefix") or "")
    extra_headers = profile.get("extra_headers") if isinstance(profile.get("extra_headers"), dict) else {}

    for hk, hv in extra_headers.items():
        hks = str(hk or "").strip()
        hvs = str(hv or "").strip()
        if hks and hvs and hks.lower() != "cookie" and (not token or hks.lower() != header_name.lower()):
            headers[hks] = hvs

    if token:
        if auth_type == "basic":
            raw_tok = token[6:].strip() if token.lower().startswith("basic ") else token
            b64_val = raw_tok
            # Encode raw `user:pass` / `api_key:X` credentials to Base64 unless already valid Base64 with `:`
            already_encoded = False
            if ":" not in raw_tok:
                try:
                    decoded = base64.b64decode(raw_tok.encode("ascii"), validate=True).decode("utf-8")
                    if ":" in decoded:
                        already_encoded = True
                except Exception:
                    already_encoded = False
            if not already_encoded:
                cred = raw_tok if ":" in raw_tok else f"{raw_tok}:X"
                b64_val = base64.b64encode(cred.encode("utf-8")).decode("ascii")
            headers[header_name] = f"Basic {b64_val}"
        elif auth_type == "jwt_bearer" and header_name.lower() == "authorization" and token.lower().startswith("bearer "):
            headers[header_name] = token
        elif prefix and not token.lower().startswith(prefix.lower().strip()):
            headers[header_name] = f"{prefix}{token}"
        else:
            headers[header_name] = token
    if cookies and header_name.lower() != "cookie":
        headers["Cookie"] = cookies
    elif cookies and not token:
        headers["Cookie"] = cookies
    return headers


_AUTH_HEADER_KEYS = {
    "authorization",
    "proxy-authorization",
    "x-authorization",
    "x-auth-token",
    "x-access-token",
    "x-api-key",
    "apikey",
    "api-key",
    "x-token",
    "x-auth",
    "authtoken",
    "token",
    "connectoid",
    "sessionid",
    "x-session-id",
    "x-csrf-token",
    "x-xsrf-token",
}
_ANALYTICS_COOKIE_PREFIXES = (
    "_ga", "_gid", "_gat", "_fbp", "_gcl_", "__stp", "__sts", "__stdf",
    "__stgeo", "__stbpn", "unbxd.", "cl_device_id", "__cf_bm", "_cfuvid",
    "Optanon", "CookieConsent", "amplitude_", "mp_", "ajs_",
)
_LOGIN_PATH_HINTS = ("/login", "/signin", "/sign-in", "/sso", "/oauth", "/auth/login", "/accounts/login")


def _looks_like_login_url(url: str) -> bool:
    u = str(url or "").strip().lower()
    if not u:
        return False
    try:
        parsed = urlparse(u)
        path = parsed.path or "/"
        return any(h in path for h in _LOGIN_PATH_HINTS)
    except Exception:
        return False


def _non_analytics_cookie_signature(cookie_header: str) -> str:
    kept: List[str] = []
    for part in str(cookie_header or "").split(";"):
        s = part.strip()
        if "=" not in s:
            continue
        name = s.split("=", 1)[0].strip()
        if any(name.startswith(pref) for pref in _ANALYTICS_COOKIE_PREFIXES):
            continue
        kept.append(s)
    return "; ".join(sorted(kept))


def _find_domain_tab(bridge: Any, domain: str, preferred_tab_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    domain_l = (domain or "").lower().strip()
    try:
        res = bridge.get_tab_info()
    except Exception:
        return None
    if res.get("status") != "SUCCESS":
        return None
    tabs = [t for t in (res.get("data") or res.get("tabs") or []) if isinstance(t, dict)]
    if preferred_tab_id and str(preferred_tab_id).isdigit():
        exact = next((t for t in tabs if str(t.get("id") or "") == str(preferred_tab_id)), None)
        if exact:
            u = str(exact.get("url") or "").lower()
            if not domain_l or domain_l in u:
                return exact
    if domain_l:
        matches = [
            t for t in tabs
            if domain_l in str(t.get("url") or "").lower()
            and not str(t.get("url") or "").lower().startswith(("chrome://", "chrome-extension://", "chrome-error://"))
        ]
        if matches:
            matches.sort(key=lambda t: (0 if not t.get("discarded") else 1, 0 if t.get("active") else 1))
            return matches[0]
    return None


def _extract_auth_from_bridge(
    domain: str,
    tab_id: Optional[str] = None,
    login_url: str = "",
) -> Dict[str, Any]:
    """Inspect SamTools native cookies (including HttpOnly), captured headers, and storage on matching domain."""
    from automation.samtools_bridge import get_samtools_bridge

    bridge = get_samtools_bridge()
    if not bridge.is_connected:
        return {}

    found: Dict[str, Any] = {}
    extra_headers: Dict[str, str] = {}
    domain_l = (domain or "").lower().strip()

    matched_tab = _find_domain_tab(bridge, domain_l, preferred_tab_id=tab_id)
    eff_tab = str(matched_tab["id"]) if matched_tab and matched_tab.get("id") is not None else tab_id
    tab_url = str((matched_tab or {}).get("url") or "")

    # 1. Preferred universal snapshot (native chrome.cookies HttpOnly + intercepted headers + storage JSON)
    try:
        snap = bridge.get_auth_snapshot(domain=domain_l, url=login_url, tab_id=eff_tab)
        if isinstance(snap, dict) and snap.get("status") == "SUCCESS":
            if snap.get("url"):
                tab_url = str(snap["url"])
            ck_obj = snap.get("cookies") if isinstance(snap.get("cookies"), dict) else {}
            ck_header = str(ck_obj.get("cookie_header") or "").strip()
            if ck_header:
                found["cookies"] = ck_header
            found["cookie_count"] = int(ck_obj.get("count") or 0)
            found["http_only_count"] = int(ck_obj.get("http_only_count") or 0)

            cap_hdrs = snap.get("captured_headers") if isinstance(snap.get("captured_headers"), dict) else {}
            for hk, hv in cap_hdrs.items():
                hks = str(hk or "").strip()
                hvs = str(hv or "").strip()
                if hks and hvs and hks.lower() != "cookie":
                    extra_headers[hks] = hvs

            auth_obj = snap.get("auth") if isinstance(snap.get("auth"), dict) else {}
            tok = str(auth_obj.get("token") or "").strip()
            hname = str(auth_obj.get("header_name") or "").strip()
            if tok:
                found["token"] = tok
            if hname:
                found["header_name"] = hname
            if not found.get("token"):
                for st_item in (snap.get("storage_tokens") or []):
                    val = str((st_item or {}).get("value") or "").strip()
                    if val:
                        found["token"] = val
                        break
    except Exception:
        pass

    # 2. Fallback / supplement via get_api_requests + get_api_request_details (handles older extension builds too)
    if eff_tab and (not found.get("token") or not extra_headers or not found.get("cookies")):
        try:
            api_res = bridge.get_api_requests(tab_name=eff_tab)
            endpoints = api_res.get("endpoints") or []
            for ep in reversed(endpoints):
                ep_url = str(ep.get("url") or ep.get("endpoint") or "")
                ep_key = str(ep.get("endpoint") or ep_url)
                if not ep_key:
                    continue
                if domain_l and ep_url.startswith("http") and domain_l not in ep_url.lower():
                    continue
                det = bridge.get_api_request_details(ep_key, tab_name=eff_tab)
                # background.js wraps response payload under det["details"]
                details = det.get("details") if isinstance(det.get("details"), dict) else det
                if not isinstance(details, dict):
                    continue
                req_headers = details.get("headers") or details.get("request_headers") or {}
                if isinstance(req_headers, dict):
                    for hk, hv in req_headers.items():
                        hks = str(hk or "").strip()
                        hkl = hks.lower()
                        hvs = str(hv or "").strip()
                        if not hvs:
                            continue
                        if hkl in _AUTH_HEADER_KEYS or "auth" in hkl or "token" in hkl or "session" in hkl:
                            if hkl != "cookie":
                                extra_headers.setdefault(hks, hvs)
                            if (
                                not found.get("token")
                                and hkl in ("authorization", "x-auth-token", "x-access-token", "x-api-key", "token", "authtoken")
                                and len(hvs) > 6
                            ):
                                found["token"] = hvs
                                found["header_name"] = hks
                        if hkl == "cookie" and len(hvs) > 6 and not found.get("cookies"):
                            found["cookies"] = hvs

                det_auth = details.get("auth") if isinstance(details.get("auth"), dict) else {}
                if not found.get("token"):
                    ptok = str(
                        det_auth.get("authorization")
                        or det_auth.get("primary_token")
                        or det_auth.get("bearer_token")
                        or details.get("authorization")
                        or ""
                    ).strip()
                    if ptok:
                        found["token"] = ptok
                det_ck = det_auth.get("cookies") if isinstance(det_auth.get("cookies"), dict) else {}
                if det_ck.get("cookie_header") and not found.get("cookies"):
                    found["cookies"] = str(det_ck["cookie_header"]).strip()
                    http_only = det_ck.get("http_only_cookies") or []
                    found.setdefault("http_only_count", len(http_only) if isinstance(http_only, list) else 0)
                if found.get("token") and found.get("cookies"):
                    break
        except Exception:
            pass

    # 3. Fallback: deep storage & document.cookie JS inspection on matched tab
    if eff_tab and not found.get("token"):
        try:
            script = (
                "(() => {"
                "  const out = { href: location.href, cookie: document.cookie || '', tokens: [] };"
                "  const keyRe = /(token|jwt|auth|session|access|bearer|connectoid|sid|csrf)/i;"
                "  const jwtRe = /eyJ[A-Za-z0-9\\-_=]+\\.[A-Za-z0-9\\-_=]+\\.?[A-Za-z0-9\\-_.+/=]*/;"
                "  const walk = (obj, path, d) => {"
                "    if (d > 4 || obj == null) return;"
                "    if (typeof obj === 'string') {"
                "      const s = obj.trim();"
                "      if (s && s.length < 4000 && (jwtRe.test(s) || (keyRe.test(path) && s.length >= 12))) out.tokens.push({k: path, v: s});"
                "      return;"
                "    }"
                "    if (typeof obj === 'object') { for (const [k, v] of Object.entries(obj)) walk(v, path ? path + '.' + k : k, d + 1); }"
                "  };"
                "  try { for (const [sn, s] of [['local', localStorage], ['session', sessionStorage]]) {"
                "    for (let i = 0; i < s.length; i++) {"
                "      const k = s.key(i); if (!k) continue; const raw = s.getItem(k) || '';"
                "      let parsed = raw;"
                "      if ((raw.startsWith('{') || raw.startsWith('[')) && raw.length < 20000) { try { parsed = JSON.parse(raw); } catch(e) {} }"
                "      walk(parsed, sn + '.' + k, 0);"
                "    }"
                "  }} catch(e) {}"
                "  return out;"
                "})()"
            )
            js_res = bridge.run_console_script(script, tab_name=eff_tab)
            payload = js_res.get("result") or js_res.get("data")
            if isinstance(payload, dict):
                if payload.get("href") and not tab_url:
                    tab_url = str(payload["href"])
                for t in (payload.get("tokens") or []):
                    val = str((t or {}).get("v") or "").strip()
                    if val.count(".") == 2 or len(val) >= 16:
                        found["token"] = val
                        break
                if not found.get("cookies") and payload.get("cookie"):
                    found["cookies"] = str(payload["cookie"])
        except Exception:
            pass

    if extra_headers:
        found["extra_headers"] = extra_headers
    if tab_url:
        found["tab_url"] = tab_url
    return found


def resolve_auth_token(profile_id: str, force_browser_check: bool = False) -> Dict[str, Any]:
    """
    Resolve valid auth headers for an API node; if expired/missing, attempts automatic
    token harvest from an active Chrome session via SamTools before failing cleanly.
    """
    prof = get_auth_profile(profile_id)
    if not prof:
        return {
            "status": "missing",
            "error": f"Auth profile '{profile_id}' not found in Auth Vault.",
            "headers": {},
        }

    st = _profile_status(prof)
    if st["status"] in ("valid", "expiring_soon") and not force_browser_check:
        return {
            "status": "ok",
            "headers": build_auth_headers(prof),
            "token": prof.get("token", ""),
            "profile": mask_profile(prof),
        }

    # Attempt seamless live Chrome session harvest from any already-open domain tab
    harvested = _extract_auth_from_bridge(prof.get("domain", ""), login_url=prof.get("login_url", ""))
    if harvested.get("token") or harvested.get("cookies") or harvested.get("extra_headers"):
        merged_extra = dict(prof.get("extra_headers") or {})
        if isinstance(harvested.get("extra_headers"), dict):
            merged_extra.update(harvested["extra_headers"])
        save_auth_profile({
            "id": prof["id"],
            "token": harvested.get("token") if harvested.get("token") else prof.get("token", ""),
            "cookies": harvested.get("cookies") if harvested.get("cookies") else prof.get("cookies", ""),
            "header_name": harvested.get("header_name") or prof.get("header_name"),
            "extra_headers": merged_extra,
        })
        updated = get_auth_profile(prof["id"]) or prof
        if _profile_status(updated)["status"] in ("valid", "expiring_soon"):
            return {
                "status": "ok",
                "headers": build_auth_headers(updated),
                "token": updated.get("token", ""),
                "profile": mask_profile(updated),
                "refreshed_from_browser": True,
            }

    login_hint = prof.get("login_url") or prof.get("domain") or prof["id"]
    return {
        "status": st["status"],
        "error": (
            f"Auth credentials for '{prof.get('label', prof['id'])}' are {st['status']}. "
            f"Open Auth Vault and click 'Login & Capture' ({login_hint}) or 'Capture Open Tab'."
        ),
        "login_url": prof.get("login_url", ""),
        "headers": {},
    }


def start_login_capture(profile_id: str) -> Dict[str, Any]:
    from automation.samtools_bridge import get_samtools_bridge

    prof = get_auth_profile(profile_id)
    if not prof:
        return {"status": "failed", "error": f"Auth profile '{profile_id}' not found."}
    login_url = str(prof.get("login_url") or "").strip()
    if not login_url:
        return {"status": "failed", "error": f"Auth profile '{profile_id}' has no login_url configured."}

    bridge = get_samtools_bridge()
    if not bridge.is_connected:
        return {
            "status": "failed",
            "error": "SamTools Chrome extension is not connected. Open Chrome with SamTools active and retry.",
        }

    domain = str(prof.get("domain") or "").strip()
    existing_tab = _find_domain_tab(bridge, domain)
    if existing_tab and existing_tab.get("id") is not None:
        tab_id = str(existing_tab["id"])
        bridge.navigate_tab(str(existing_tab.get("url") or login_url))
    else:
        nav_res = bridge.navigate_chrome_window(login_url)
        tab_id = str(nav_res.get("tabId") or nav_res.get("tab_id") or "")

    baseline = _extract_auth_from_bridge(domain, tab_id=tab_id or None, login_url=login_url)
    session_id = f"cap_{uuid.uuid4().hex[:10]}"
    _CAPTURE_SESSIONS[session_id] = {
        "session_id": session_id,
        "profile_id": prof["id"],
        "domain": domain,
        "login_url": login_url,
        "tab_id": tab_id or None,
        "started_at": time.time(),
        "prev_token": str(baseline.get("token") or prof.get("token") or ""),
        "prev_auth_cookies": _non_analytics_cookie_signature(str(baseline.get("cookies") or prof.get("cookies") or "")),
        "prev_headers": dict(baseline.get("extra_headers") or {}),
    }
    return {
        "status": "ok",
        "session_id": session_id,
        "profile_id": prof["id"],
        "login_url": login_url,
        "tab_id": tab_id,
    }


def _persist_harvested_auth(prof: Dict[str, Any], harvested: Dict[str, Any]) -> Dict[str, Any]:
    tok = str(harvested.get("token") or "").strip()
    ck = str(harvested.get("cookies") or "").strip()
    ext = harvested.get("extra_headers") if isinstance(harvested.get("extra_headers"), dict) else {}
    merged_extra = dict(prof.get("extra_headers") or {})
    merged_extra.update(ext)

    auth_type = prof.get("auth_type", "jwt_bearer")
    hname = str(harvested.get("header_name") or prof.get("header_name") or "").strip()
    token_prefix = prof.get("token_prefix")

    if tok:
        hname_l = hname.lower()
        if hname_l == "authorization":
            if tok.lower().startswith("basic "):
                auth_type = "basic"
                token_prefix = "Basic "
            else:
                auth_type = "jwt_bearer"
                token_prefix = "Bearer "
        elif hname_l in ("x-api-key", "apikey", "api-key"):
            auth_type = "api_key"
            token_prefix = ""
        elif hname_l and hname_l != "cookie":
            if auth_type in ("jwt_bearer", "session_cookie"):
                auth_type = "custom_header"
            token_prefix = ""
        elif auth_type == "session_cookie":
            auth_type = "jwt_bearer"
            hname = "Authorization"
            token_prefix = "Bearer "
    elif ck and auth_type == "jwt_bearer":
        # Site authenticates via session cookies only; update from default jwt_bearer cleanly
        auth_type = "session_cookie"
        if not hname or hname.lower() == "authorization":
            hname = "Cookie"
        token_prefix = ""

    return save_auth_profile({
        "id": prof["id"],
        "auth_type": auth_type,
        "token": tok or prof.get("token", ""),
        "cookies": ck or prof.get("cookies", ""),
        "header_name": hname or prof.get("header_name"),
        "token_prefix": token_prefix if token_prefix is not None else prof.get("token_prefix"),
        "extra_headers": merged_extra,
    })


def capture_auth_now(profile_id: str, tab_id: Optional[str] = None) -> Dict[str, Any]:
    """Immediately harvest tokens, HttpOnly cookies, and auth headers from any open matching Chrome tab."""
    from automation.samtools_bridge import get_samtools_bridge

    prof = get_auth_profile(profile_id)
    if not prof:
        return {"status": "failed", "captured": False, "error": f"Auth profile '{profile_id}' not found."}
    bridge = get_samtools_bridge()
    if not bridge.is_connected:
        return {"status": "failed", "captured": False, "error": "SamTools Chrome extension is not connected."}

    harvested = _extract_auth_from_bridge(prof.get("domain", ""), tab_id=tab_id, login_url=prof.get("login_url", ""))
    tok = str(harvested.get("token") or "").strip()
    ck = str(harvested.get("cookies") or "").strip()
    ext = harvested.get("extra_headers") if isinstance(harvested.get("extra_headers"), dict) else {}
    auth_ck = _non_analytics_cookie_signature(ck)
    if tok or ext or auth_ck or harvested.get("http_only_count", 0) > 0:
        saved = _persist_harvested_auth(prof, harvested)
        return {"status": "ok", "captured": True, "profile": saved, "tab_url": harvested.get("tab_url", "")}

    return {
        "status": "failed",
        "captured": False,
        "error": (
            f"No session cookies, headers, or tokens found on open tabs for '{prof.get('domain') or prof['id']}'. "
            "Open the portal in Chrome, log in, or trigger one action in the portal first."
        ),
    }


def poll_login_capture(profile_id: str, session_id: str) -> Dict[str, Any]:
    sess = _CAPTURE_SESSIONS.get(session_id)
    prof = get_auth_profile(profile_id)
    if not prof:
        return {"status": "failed", "captured": False, "error": "Auth profile not found."}

    domain = (sess or {}).get("domain") or prof.get("domain", "")
    login_url = (sess or {}).get("login_url") or prof.get("login_url", "")
    tab_id = (sess or {}).get("tab_id")
    harvested = _extract_auth_from_bridge(domain, tab_id=tab_id, login_url=login_url)

    tok = str(harvested.get("token") or "").strip()
    ck = str(harvested.get("cookies") or "").strip()
    ext = harvested.get("extra_headers") if isinstance(harvested.get("extra_headers"), dict) else {}
    tab_url = str(harvested.get("tab_url") or "")
    http_only_count = int(harvested.get("http_only_count") or 0)
    auth_ck = _non_analytics_cookie_signature(ck)

    prev_tok = (sess or {}).get("prev_token", "")
    prev_auth_ck = (sess or {}).get("prev_auth_cookies", "")
    prev_headers = (sess or {}).get("prev_headers") or {}
    on_login_page = _looks_like_login_url(tab_url)

    has_new_or_valid_jwt = bool(
        tok and (tok != prev_tok or (decode_jwt_exp(tok) or 0) > time.time() or not on_login_page)
    )
    has_captured_headers = bool(ext and (ext != prev_headers or not on_login_page))
    has_session_cookies = bool(
        (auth_ck and auth_ck != prev_auth_ck)
        or (http_only_count > 0 and (auth_ck or not on_login_page))
        or (prof.get("auth_type") == "session_cookie" and auth_ck and not on_login_page)
    )

    if has_new_or_valid_jwt or has_captured_headers or has_session_cookies:
        saved = _persist_harvested_auth(prof, harvested)
        _CAPTURE_SESSIONS.pop(session_id, None)
        return {"status": "ok", "captured": True, "profile": saved}

    return {
        "status": "waiting",
        "captured": False,
        "tab_url": tab_url,
        "cookie_count": int(harvested.get("cookie_count") or 0),
        "http_only_count": http_only_count,
        "header_count": len(ext),
        "has_token": bool(tok),
    }
