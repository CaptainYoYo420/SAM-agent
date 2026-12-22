from __future__ import annotations

import asyncio
import base64
import collections
import concurrent.futures
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional
import urllib.request

from playwright.sync_api import sync_playwright, Browser, BrowserContext, Page, Locator, Error as PlaywrightError

# Universal Selenium / Playwright Compatibility Shims for LLM Code-Mode
def _safe_locator_text(loc: Locator) -> str:
    try:
        if loc.count() == 0:
            return ""
        return loc.first.inner_text(timeout=2500)
    except Exception:
        return ""

if not hasattr(Locator, "text"):
    Locator.text = property(_safe_locator_text)
if not hasattr(Locator, "is_displayed"):
    Locator.is_displayed = lambda self: self.is_visible() if self.count() > 0 else False
if not hasattr(Locator, "send_keys"):
    Locator.send_keys = lambda self, text: self.fill(text)
if not hasattr(Locator, "find_element"):
    Locator.find_element = lambda self, by_or_sel, val=None: self.locator(val if val else by_or_sel).first
if not hasattr(Locator, "find_elements"):
    Locator.find_elements = lambda self, by_or_sel, val=None: self.locator(val if val else by_or_sel).all()

if not hasattr(Page, "find_element"):
    Page.find_element = lambda self, by_or_sel, val=None: self.locator(val if val else by_or_sel).first
if not hasattr(Page, "find_elements"):
    Page.find_elements = lambda self, by_or_sel, val=None: self.locator(val if val else by_or_sel).all()
if not hasattr(Page, "get"):
    Page.get = lambda self, url: self.goto(url)

# Persistent Active Tab File Path
ACTIVE_TAB_FILE = Path.home() / ".config" / "sam-os" / "active_chrome_tab.json"


def save_active_tab_state(url: str, title: str = "", target_id: str = "") -> None:
    """Save the active Chrome tab state so subprocesses can resolve the target page."""
    try:
        ACTIVE_TAB_FILE.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "url": url,
            "title": title,
            "target_id": target_id,
            "timestamp": time.time(),
        }
        ACTIVE_TAB_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def load_active_tab_state() -> dict[str, Any]:
    """Load the last active Chrome tab state."""
    try:
        if ACTIVE_TAB_FILE.exists():
            return json.loads(ACTIVE_TAB_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def find_chrome_executable() -> str:
    """Locate the Google Chrome (or Edge/Chromium fallback on Windows) binary."""
    if sys.platform == "win32":
        for cmd in ("chrome.exe", "chrome", "msedge.exe"):
            path = shutil.which(cmd)
            if path:
                return path
        win_candidates = [
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        ]
        for cand in win_candidates:
            if cand.is_file():
                return str(cand)
        raise FileNotFoundError("Could not find chrome.exe or msedge.exe executable on Windows.")

    for cmd in ["google-chrome", "google-chrome-stable", "chromium-browser", "chromium"]:
        path = shutil.which(cmd)
        if path:
            return path
    for fallback in [
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium-browser",
        "/usr/bin/chromium",
        "/snap/bin/chromium",
    ]:
        if os.path.isfile(fallback) and os.access(fallback, os.X_OK):
            return fallback
    raise FileNotFoundError("Could not find google-chrome or chromium executable.")


def get_actual_profile_dir() -> Path:
    """Return the real Chrome user profile directory."""
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app) if local_app else (Path.home() / "AppData" / "Local")
        return base / "Google" / "Chrome" / "User Data"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Google" / "Chrome"
    return Path.home() / ".config" / "google-chrome"


def get_debug_profile_dir() -> Path:
    """Return the dedicated profile directory configured with remote debugging."""
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app) if local_app else (Path.home() / "AppData" / "Local")
        return base / "sam-chrome-profile"
    return Path.home() / ".config" / "sam-chrome-profile"


def get_display_env() -> dict[str, str]:
    """Detect and return current X11/Wayland display environment variables on POSIX."""
    env = os.environ.copy()
    if sys.platform == "win32" or sys.platform == "darwin":
        return env
    if "DISPLAY" not in env or not env["DISPLAY"]:
        env["DISPLAY"] = ":1" if os.path.exists("/tmp/.X11-unix/X1") else ":0"
    if "XAUTHORITY" not in env or not env["XAUTHORITY"]:
        default_xauth = Path.home() / ".Xauthority"
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        gdm_xauth = f"/run/user/{uid}/gdm/Xauthority"
        if os.path.exists(gdm_xauth):
            env["XAUTHORITY"] = gdm_xauth
        elif default_xauth.exists():
            env["XAUTHORITY"] = str(default_xauth)
    if "DBUS_SESSION_BUS_ADDRESS" not in env or not env["DBUS_SESSION_BUS_ADDRESS"]:
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        user_bus = f"/run/user/{uid}/bus"
        if os.path.exists(user_bus):
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={user_bus}"
    return env


def sync_actual_profile(target_dir: Optional[Path] = None, force_reseed: bool = False) -> Path:
    """Initialize or update debugging profile directory without breaking active user sessions."""
    src = get_actual_profile_dir()
    dst = target_dir or get_debug_profile_dir()
    dst.mkdir(parents=True, exist_ok=True)

    # Clean up any leftover lock files from improper shutdowns
    for lock_name in ["SingletonLock", "SingletonCookie", "SingletonSocket"]:
        lock_path = dst / lock_name
        if lock_path.exists() or lock_path.is_symlink():
            try:
                lock_path.unlink(missing_ok=True)
            except Exception:
                pass

    # If first time seeding or forced, copy base profile
    is_seeded = (dst / "Default" / "Preferences").exists()
    if force_reseed or not is_seeded:
        if src.exists():
            for root, dirs, files in os.walk(src):
                dirs[:] = [d for d in dirs if d not in {
                    "Cache", "Code Cache", "GPUCache", "Crashpad", "GrShaderCache",
                    "ShaderCache", "DawnCache", "Service Worker/CacheStorage", "Media Cache"
                }]
                rel_path = os.path.relpath(root, src)
                dest_dir = dst / rel_path

                for f in files:
                    if f.endswith(".lock") or f in {"SingletonLock", "SingletonCookie", "SingletonSocket"}:
                        continue
                    src_file = Path(root) / f
                    dest_file = dest_dir / f

                    if f.endswith(("-wal", "-journal", "-shm")):
                        continue

                    try:
                        dest_dir.mkdir(parents=True, exist_ok=True)
                        if not dest_file.exists():
                            if f.endswith((".db", ".sqlite")) or f in {"History", "Cookies", "Web Data", "Login Data", "Bookmarks", "Favicons"}:
                                try:
                                    src_conn = sqlite3.connect(f"file:{src_file}?mode=ro&immutable=1", uri=True, timeout=0.5)
                                    dest_conn = sqlite3.connect(str(dest_file), timeout=0.5)
                                    src_conn.backup(dest_conn)
                                    dest_conn.close()
                                    src_conn.close()
                                    continue
                                except Exception:
                                    pass
                            shutil.copy2(src_file, dest_file)
                    except Exception:
                        pass

    # CRITICAL FIX FOR GMAIL / LOGIN PERSISTENCE:
    # Always sanitize exit_type and clean flags across ALL profile directories in dst
    # so Chrome NEVER treats sessions as crashed and never invalidates Google authentication!
    for pref_path in dst.glob("**/Preferences"):
        try:
            txt = pref_path.read_text(encoding="utf-8", errors="ignore")
            data = json.loads(txt)
            profile = data.setdefault("profile", {})
            profile["exit_type"] = "Normal"
            profile["exited_cleanly"] = True
            pref_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    return dst


def is_port_open(port: int = 9222, host: str = "127.0.0.1") -> bool:
    """Check if Chrome DevTools Protocol port is listening."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.6)
        return s.connect_ex((host, port)) == 0


def get_chrome_pids() -> list[int]:
    """Find running Chrome/Chromium PIDs."""
    pids = []
    try:
        out = subprocess.check_output(["pgrep", "-f", "chrome"], text=True).strip()
        if out:
            pids = [int(p) for p in out.splitlines() if p.isdigit()]
    except Exception:
        pass
    return pids


def query_cdp_http(endpoint: str, port: int = 9222, method: str = "GET", timeout: float = 3.0) -> Any:
    """Direct HTTP query against Chrome DevTools Protocol."""
    url = f"http://127.0.0.1:{port}/{endpoint.lstrip('/')}"
    req = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read().decode("utf-8")
            if not data:
                return True
            try:
                return json.loads(data)
            except Exception:
                return data
    except Exception:
        return None


def get_chrome_status(port: int = 9222) -> dict[str, Any]:
    """Inspect live Chrome browser state and open tabs."""
    port_listening = is_port_open(port)
    pids = get_chrome_pids()

    chrome_bin = None
    try:
        chrome_bin = find_chrome_executable()
    except Exception:
        pass

    tabs = []
    version_info = None
    if port_listening:
        tabs_raw = query_cdp_http("json/list", port=port)
        if isinstance(tabs_raw, list):
            for t in tabs_raw:
                if t.get("type") == "page":
                    tabs.append({
                        "id": t.get("id"),
                        "title": t.get("title", ""),
                        "url": t.get("url", ""),
                        "websocket_url": t.get("webSocketDebuggerUrl"),
                    })
        version_info = query_cdp_http("json/version", port=port)

    return {
        "connected": port_listening and len(tabs) > 0,
        "port": port,
        "port_listening": port_listening,
        "chrome_installed": chrome_bin is not None,
        "chrome_binary": chrome_bin,
        "profile_dir": str(get_actual_profile_dir()),
        "running": len(pids) > 0,
        "pids_count": len(pids),
        "root_pid": pids[0] if pids else None,
        "browser_version": version_info.get("Browser") if version_info else None,
        "user_agent": version_info.get("User-Agent") if version_info else None,
        "tabs_count": len(tabs),
        "tabs": tabs,
    }


def connect_or_launch_actual_chrome(
    port: int = 9222,
    mode: str = "relaunch",
    restore_session: bool = True,
    timeout: float = 12.0,
) -> dict[str, Any]:
    """Launch or attach to Chrome with CDP debugging enabled."""
    status = get_chrome_status(port=port)
    if status["connected"]:
        return {"status": "connected", "message": f"Already connected to Chrome on port {port}.", "data": status}

    chrome_bin = find_chrome_executable()
    env = get_display_env()

    if status["running"] and mode == "relaunch":
        # Only kill previous sam-chrome-profile instances to avoid terminating user's personal browser
        subprocess.run(["pkill", "-TERM", "-f", "sam-chrome-profile"], check=False)
        time.sleep(0.5)

    profile_dir = sync_actual_profile() if restore_session else get_debug_profile_dir()

    cmd = [
        chrome_bin,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate,OptimizationHints",
        "--disable-component-update",
        "--restore-last-session",
    ]

    proc = subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        preexec_fn=os.setsid,
    )

    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.4)
        st = get_chrome_status(port=port)
        if st["connected"] or (st["port_listening"] and st["pids_count"] > 0):
            return {
                "status": "connected",
                "message": f"Chrome connected on port {port} with PID {proc.pid}.",
                "data": st,
            }

    return {
        "status": "error",
        "message": f"Chrome was started (PID {proc.pid}), but port {port} did not respond within {timeout}s.",
        "data": get_chrome_status(port=port),
    }

# -----------------------------------------------------------------------------
# JavaScript Injection Payloads for In-Page Shadow-DOM & DOM Indexing
# -----------------------------------------------------------------------------

INJECT_FINDER_JS = r"""() => {
    if (!window.__samConsoleErrors) {
        window.__samConsoleErrors = [];
        const origErr = console.error;
        console.error = function(...args) {
            try {
                window.__samConsoleErrors.push({
                    time: Date.now(),
                    message: args.map(a => typeof a === 'object' ? JSON.stringify(a) : String(a)).join(' ')
                });
                if (window.__samConsoleErrors.length > 50) window.__samConsoleErrors.shift();
            } catch(e) {}
            origErr.apply(console, args);
        };
        window.addEventListener('error', (evt) => {
            try {
                window.__samConsoleErrors.push({
                    time: Date.now(),
                    message: `${evt.message} at ${evt.filename}:${evt.lineno}`
                });
                if (window.__samConsoleErrors.length > 50) window.__samConsoleErrors.shift();
            } catch(e) {}
        });
    }

    window.__samFindElement = function(target) {
        if (target === null || target === undefined) return null;
        let t = String(target).trim();
        if (!t) return null;

        // 1. Unbracket "[12]" -> "12"
        if (t.startsWith('[') && t.endsWith(']')) {
            const inner = t.slice(1, -1).trim();
            if (/^\d+$/.test(inner)) t = inner;
        }
        // 2. Remove leading "id:" or "sam-id:"
        t = t.replace(/^(?:sam-?id|id)[:=]\s*/i, '').trim();

        // 3. Extract rawId without leading "#"
        let rawId = null;
        if (t.startsWith('#')) {
            rawId = t.slice(1);
        }

        function searchRoot(root) {
            if (!root) return null;
            // A. Check data-sam-id attribute
            try {
                let found = root.querySelector(`[data-sam-id="${t}"]`);
                if (found) return found;
                if (rawId !== null) {
                    found = root.querySelector(`[data-sam-id="${rawId}"]`);
                    if (found) return found;
                }
            } catch(e) {}

            // B. Check standard ID attribute (with and without '#')
            try {
                const idCandidates = rawId !== null ? [rawId, t] : [t];
                for (const cand of idCandidates) {
                    if (root.getElementById) {
                        const byId = root.getElementById(cand);
                        if (byId) return byId;
                    }
                    const safeCand = cand.replace(/["\\]/g, '\\$&');
                    const byIdAttr = root.querySelector(`[id="${safeCand}"]`);
                    if (byIdAttr) return byIdAttr;
                }
            } catch(e) {}

            // C. Check name or data-testid
            try {
                const nameCand = rawId !== null ? rawId : t;
                const safeName = nameCand.replace(/["\\]/g, '\\$&');
                const byName = root.querySelector(`[name="${safeName}"]`);
                if (byName) return byName;
                const byTestId = root.querySelector(`[data-testid="${safeName}"], [data-test-id="${safeName}"]`);
                if (byTestId) return byTestId;
            } catch(e) {}

            // D. Check valid CSS selector
            try {
                const bySel = root.querySelector(t);
                if (bySel) return bySel;
            } catch(e) {}

            // D2. If selector failed and started with '#', try CSS.escape
            if (rawId !== null) {
                try {
                    const escapedSel = '#' + CSS.escape(rawId);
                    const byEscaped = root.querySelector(escapedSel);
                    if (byEscaped) return byEscaped;
                } catch(e) {}
            }

            // E. Recurse into Shadow DOM and IFRAMEs
            try {
                const all = root.querySelectorAll('*');
                for (const n of all) {
                    if (n.shadowRoot) {
                        const res = searchRoot(n.shadowRoot);
                        if (res) return res;
                    }
                    if (n.tagName === 'IFRAME') {
                        try {
                            if (n.contentDocument) {
                                const res = searchRoot(n.contentDocument);
                                if (res) return res;
                            }
                        } catch(e) {}
                    }
                }
            } catch(e) {}
            return null;
        }

        let el = searchRoot(document);
        if (el) return el;

        // F. Fallback for text/placeholder/label
        // Prioritize visible elements over 0x0 hidden elements (e.g. Gmail Message Body div vs textarea)
        const lower = (rawId !== null ? rawId : t).toLowerCase();
        try {
            const candidates = Array.from(document.querySelectorAll('button, a, input, textarea, select, [role="button"], [role="link"], [role="textbox"], [contenteditable="true"], span, div, li'));

            function isBetter(elem) {
                const r = elem.getBoundingClientRect();
                return (r.width > 0 && r.height > 0) ? 2 : (elem.offsetParent !== null ? 1 : 0);
            }

            let matches = candidates.filter(e => {
                const txt = (e.innerText || e.value || '').trim().toLowerCase();
                const al = (e.getAttribute('aria-label') || '').trim().toLowerCase();
                const ph = (e.getAttribute('placeholder') || '').trim().toLowerCase();
                return txt === lower || al === lower || ph === lower;
            });
            if (matches.length > 0) {
                matches.sort((a, b) => isBetter(b) - isBetter(a));
                return matches[0];
            }

            matches = candidates.filter(e => {
                const txt = (e.innerText || e.value || '').trim().toLowerCase();
                const al = (e.getAttribute('aria-label') || '').trim().toLowerCase();
                const ph = (e.getAttribute('placeholder') || '').trim().toLowerCase();
                return (txt && txt.includes(lower)) || (al && al.includes(lower)) || (ph && ph.includes(lower));
            });
            if (matches.length > 0) {
                matches.sort((a, b) => isBetter(b) - isBetter(a));
                return matches[0];
            }
        } catch(e) {}

        return null;
    };
    window.__samFindElementById = window.__samFindElement;
}"""

COLLECT_DOM_JS = r"""(maxEls) => {
    // ─── Universal framework ID/label junk patterns ───────────────────────────
    const JUNK_ID_RE = /^(ember|ng|mat|mdc|cdk|v-uid|uid-|el-id|p-id|chakra|rc-|ant-id|__vue|slds-uid|lwc-uid)\d*[-\d]*$/i;
    const JUNK_LABEL_RE = /(editor|component|wrapper|container|widget|froala|ember-basic|trigger|overlay|portal|dropdown|cdk-overlay)/i;

    function getCleanLabel(el) {
        if (!el) return "";
        let lbl = "";

        // 0. Get ownerDocument for cross-frame label lookups
        const doc = el.ownerDocument || document;

        // 1. Standard <label for="..."> association
        if (el.id) {
            try {
                const l = doc.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                if (l) lbl = l.innerText.replace(/\s*\*\s*$/, "").trim();
            } catch(e) {}
        }
        // 2. Enclosing <label>
        if (!lbl) {
            const p = el.closest("label");
            if (p) lbl = p.innerText.replace(/\s*\*\s*$/, "").trim();
        }
        // 3. aria-labelledby — most reliable ARIA association (MUI, Angular Material, LWC, etc.)
        if (!lbl) {
            const llby = el.getAttribute("aria-labelledby");
            if (llby) {
                const parts = llby.split(/\s+/).map(id => {
                    try { const e = doc.getElementById(id); return e ? e.innerText.trim() : ""; } catch(e) { return ""; }
                }).filter(Boolean);
                lbl = parts.join(" ");
            }
        }
        // 4. Ember Power-Select: .ember-power-select-placeholder sibling
        if (!lbl) {
            const parent = el.parentElement;
            if (parent) {
                const ps = parent.querySelector(".ember-power-select-placeholder");
                if (ps && ps !== el) lbl = ps.getAttribute("title") || ps.innerText || "";
            }
        }
        // 5. Angular Material: mat-form-field ancestor → mat-label
        if (!lbl) {
            const matField = el.closest("mat-form-field, [class*='mat-form-field']");
            if (matField) {
                const ml = matField.querySelector("mat-label, label, .mat-form-field-label, .mat-mdc-form-field-label");
                if (ml && ml !== el) lbl = ml.innerText.replace(/\s*\*\s*$/, "").trim();
            }
        }
        // 6. Salesforce LWC: lightning-* component label attribute / .slds-form-element__label
        if (!lbl) {
            const lwcField = el.closest("lightning-input, lightning-combobox, lightning-select, lightning-textarea, lightning-search, .slds-form-element, lightning-base-combobox");
            if (lwcField) {
                const ll = lwcField.querySelector(".slds-form-element__label, label, abbr[title]");
                if (ll && ll !== el) lbl = ll.innerText.replace(/\s*\*\s*$/, "").trim() || ll.getAttribute("title") || "";
                if (!lbl) lbl = lwcField.getAttribute("label") || lwcField.getAttribute("field-label") || "";
            }
        }
        // 7. Vue (Vuetify / Element UI / PrimeVue / Quasar): .v-label, .el-form-item__label, .p-float-label
        if (!lbl) {
            const vueField = el.closest(".v-input, .v-field, .el-form-item, .p-field, .p-float-label, .q-field, .b-form-group");
            if (vueField) {
                const vl = vueField.querySelector(".v-label, .el-form-item__label, .p-field-label, label, .q-field__label, .b-form-group label");
                if (vl && vl !== el) lbl = vl.innerText.replace(/\s*\*\s*$/, "").trim();
            }
        }
        // 8. Ant Design: .ant-form-item-label label
        if (!lbl) {
            const antField = el.closest(".ant-form-item, .ant-select, .ant-picker, .ant-cascader");
            if (antField) {
                const al = antField.querySelector(".ant-form-item-label label, .ant-form-item-label");
                if (al && al !== el) lbl = al.innerText.replace(/\s*[:\*]\s*$/, "").trim();
            }
        }
        // 9. data-test-id / data-testid / data-cy / data-qa (framework-agnostic field wrapper)
        if (!lbl) {
            const wrap = el.closest("[data-test-id], [data-testid], [data-cy], [data-qa]");
            if (wrap) {
                const tid = wrap.getAttribute("data-test-id") || wrap.getAttribute("data-testid") || wrap.getAttribute("data-cy") || wrap.getAttribute("data-qa") || "";
                if (tid && !/^(trigger|btn|button|action|icon|ticket|submit|cancel|close|toggle|item|modal)/i.test(tid)) {
                    lbl = tid.replace(/[-_]/g, " ").replace(/\b\w/g, c => c.toUpperCase());
                }
            }
        }
        // 10. Child element with aria-label (inner combobox / trigger div pattern)
        if (!lbl) {
            const childWithAria = el.querySelector("[aria-label]");
            if (childWithAria) {
                lbl = (childWithAria.getAttribute("aria-label") || "").replace(/\s*combo\s*box\s*$/i, "").trim();
            }
        }
        // 11. aria-label / data-hint / data-tooltip / title on the element itself
        if (!lbl) {
            lbl = el.getAttribute("aria-label") || el.getAttribute("data-hint") || el.getAttribute("data-tooltip") || el.getAttribute("title") || "";
            lbl = lbl.replace(/\s*combo\s*box\s*$/i, "").replace(/\s*\(required\)\s*$/i, "").trim();
            // Skip framework-internal generated aria-labels (ember, ng, mat, etc.)
            if (JUNK_ID_RE.test(lbl) || /^ember[-a-z]+-input\s+ember\d+/i.test(lbl)) lbl = "";
        }
        // 12. Generic form-group ancestor label scan (Bootstrap, Tailwind, custom)
        if (!lbl) {
            const grp = el.closest(".form-group, .control-group, .field, .form-field, .input-group, .form-item, .__ui-form__select-field, [class*='field'], [class*='form-row']");
            if (grp) {
                const l = grp.querySelector("label, .control-label, .field-label, .label, .form-label, .input-label, .ember-power-select-placeholder");
                if (l && l !== el) lbl = l.getAttribute("title") || l.innerText.replace(/\s*\*\s*$/, "").trim() || "";
            }
        }
        // 13. Humanize name attribute (strip common framework prefixes)
        if (!lbl && el.name) {
            lbl = el.name.replace(/^(customFields\.|cf_|field_|input_|ng-|mat-)/, "").replace(/[_-]?(ember|ng|mat|vue|react)\d+$/, "").replace(/[_-]/g, " ");
            lbl = lbl.charAt(0).toUpperCase() + lbl.slice(1);
        }
        // 14. Contenteditable rich text editors (Froala, Quill, TipTap, ProseMirror, Draft.js, Lexical, Redactor)
        if (el.isContentEditable) {
            const ph = el.getAttribute("aria-placeholder") || el.getAttribute("data-placeholder") || (el.dataset && el.dataset.placeholder) || "";
            if (ph) lbl = ph;
            if (!lbl) {
                const editorWrap = el.closest("[class*='reply'], [class*='editor'], [class*='compose'], .ticket-compose-pane, .fr-box, .ql-container, .ProseMirror-wrapper, .DraftEditor-root, .tiptap, .redactor-editor, [class*='redactor'], [class*='cke_'], .note-editable, .jodit-wysiwyg, [class*='ck-editor'], [class*='mce-content-body']");
                if (editorWrap) lbl = "Rich Text Editor";
            }
            if (!lbl) lbl = "Text Editor";
        }
        // 15. Sanitize: remove labels that look like internal framework component class names
        if (lbl && JUNK_LABEL_RE.test(lbl) && /^[a-z][a-z0-9]*(-[a-z0-9]+){1,}$/.test(lbl)) lbl = "";
        // 16. Last resort: humanize element ID if it's not a framework-generated one
        if (!lbl) {
            const rawId = el.id || "";
            if (rawId && !JUNK_ID_RE.test(rawId) && rawId.length < 60) {
                lbl = rawId.replace(/[-_]/g, " ").replace(/\b\w/g, c => c.toUpperCase());
            }
        }
        return (lbl || "").replace(/\s+/g, " ").trim();
    }
    function collectFromTree(root, set, depth) {
        if (!root || depth > 8) return;
        const sel = [
            "button", "input", "select", "textarea", "a[href]", "[contenteditable]", "[contenteditable='true']", "summary", "details",
            "[role='button']", "[role='link']", "[role='textbox']", "[role='searchbox']", "[role='combobox']", "[role='listbox']", "[role='option']",
            "[role='tab']", "[role='menuitem']", "[role='menuitemcheckbox']", "[role='menuitemradio']", "[role='checkbox']", "[role='radio']", "[role='switch']", "[role='treeitem']",
            "[role='navigation']", "[role='dialog']", "[role='alertdialog']", "[role='tooltip']",
            "[data-ember-action]", "[data-test-id]", "[data-testid]", "[data-cy]", "[data-qa]", "[data-action]", "[onclick]", "[jsaction]",
            ".ember-power-select-trigger", ".ember-power-select-search-input", ".ember-power-select-option", ".ember-text-field", ".ember-text-area",
            ".slds-combobox__input", ".slds-button", "lightning-button", "lightning-combobox", "lightning-input",
            ".MuiSelect-select", ".MuiButton-root", ".MuiInputBase-input", ".MuiIconButton-root", ".MuiAutocomplete-input",
            ".ant-select-selector", ".ant-btn", ".ant-input", ".ant-picker-input",
            ".v-select__selection", ".v-btn", ".v-field__input",
            ".el-select__wrapper", ".el-button", ".el-input__inner",
            "mat-select", ".mat-mdc-select-trigger", ".mat-mdc-button-base",
            "*[class*='btn']", "*[class*='button']",
            "[tabindex]:not([tabindex='-1'])",
            ".fr-element", ".fr-box", ".ql-editor", ".ProseMirror", ".DraftEditor-editorContainer", ".tiptap",
            ".redactor-editor", ".note-editable", ".jodit-wysiwyg", ".ck-editor__editable", ".mce-content-body",
            ".compose-body", ".reply-editor", ".ticket-reply", "[class*='reply-editor']", "[class*='compose']",
            "[class*='editor-container']", "[class*='message-body']", "[class*='email-body']",
            "[draggable='true']", "[data-drag]", "[data-drop]"
        ].join(", ");

        try {
            const matches = Array.from(root.querySelectorAll(sel));
            for (const el of matches) set.add(el);
        } catch(e) {}

        // Also collect elements with cursor:pointer that aren't already matched
        try {
            const allClickable = root.querySelectorAll("div, span, li, td, th, section, article, header, footer, nav, label, img, svg");
            for (const el of allClickable) {
                if (set.has(el)) continue;
                try {
                    const cs = window.getComputedStyle(el);
                    if (cs.cursor === "pointer" && cs.display !== "none" && cs.visibility !== "hidden") {
                        const r = el.getBoundingClientRect();
                        if (r.width > 8 && r.height > 8) {
                            set.add(el);
                        }
                    }
                } catch(e) {}
            }
        } catch(e) {}

        try {
            const allNodes = Array.from(root.querySelectorAll("*"));
            for (const node of allNodes) {
                const tag = node.tagName.toLowerCase();
                if (tag.includes("-")) {
                    set.add(node);
                }
                if (node.shadowRoot) {
                    collectFromTree(node.shadowRoot, set, depth + 1);
                }
                if (node.tagName === "IFRAME") {
                    try {
                        if (node.contentDocument) {
                            collectFromTree(node.contentDocument, set, depth + 1);
                        }
                    } catch(e) {}
                }
            }
        } catch(e) {}
    }

    const candidatesSet = new Set();
    collectFromTree(document, candidatesSet, 0);

    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const candidates = Array.from(candidatesSet);

    const elements = [];
    let samIndex = 0;
    const seenPositions = new Set();

    for (const el of candidates) {
        const tag = el.tagName.toLowerCase();
        const role = (el.getAttribute("role") || "").toLowerCase();
        const type = (el.type || "").toLowerCase();
        let rect;
        try { rect = el.getBoundingClientRect(); } catch(e) { continue; }
        let style;
        try { style = window.getComputedStyle(el); } catch(e) { continue; }

        // Skip aria-hidden elements (they are meant to be invisible to assistive technology)
        if (el.getAttribute("aria-hidden") === "true" && !el.querySelector("[aria-hidden='false']")) {
            continue;
        }

        // Filter: deduplicate ember-power-select trigger vs inner trigger-power-select div
        // The outer .ember-power-select-trigger is the ACTUAL clickable, skip its inner .trigger-power-select div
        if (el.className && typeof el.className === "string" && el.className.includes("trigger-power-select") && !el.className.includes("ember-power-select-trigger")) {
            continue; // Skip the inner decorative div; we keep the outer .ember-power-select-trigger
        }
        // Filter: skip ember-power-select-trigger-multiple-input (hidden input inside multi-select trigger)
        // These are internal Ember inputs; the trigger itself is already captured as a 'select'
        if (tag === "input" && el.className && typeof el.className === "string" && el.className.includes("ember-power-select-trigger-multiple-input")) {
            continue;
        }

        const cls = (el.className && typeof el.className === "string") ? el.className : "";
        const isContentEditable = el.isContentEditable && el.getAttribute("contenteditable") !== "false";
        const isInput = (tag === "input" && !["button", "submit", "reset", "checkbox", "radio", "hidden", "image"].includes(type)) || tag === "textarea" || role === "textbox" || role === "searchbox" || isContentEditable || tag.endsWith("-input") || tag.endsWith("-textarea") || cls.includes("ember-text-field") || cls.includes("MuiInputBase-input") || cls.includes("MuiAutocomplete-input") || cls.includes("ant-input") || cls.includes("el-input__inner") || cls.includes("v-field__input") || tag.startsWith("lightning-input") || cls.includes("fr-element") || cls.includes("ql-editor") || cls.includes("ProseMirror") || cls.includes("redactor-editor") || cls.includes("note-editable") || cls.includes("jodit-wysiwyg") || cls.includes("ck-editor__editable") || cls.includes("mce-content-body");
        const isCheckbox = (tag === "input" && ["checkbox", "radio"].includes(type)) || role === "checkbox" || role === "radio" || role === "switch" || tag.endsWith("-checkbox") || tag.endsWith("-toggle") || cls.includes("ant-checkbox") || cls.includes("v-checkbox");
        const isSelect = tag === "select" || role === "combobox" || role === "listbox" || tag.endsWith("-select") || tag === "mat-select" || tag === "lightning-combobox" || cls.includes("ember-power-select-trigger") || cls.includes("ember-power-select-search") || cls.includes("MuiSelect-select") || cls.includes("ant-select") || cls.includes("el-select") || cls.includes("v-select") || cls.includes("slds-combobox");
        const isButton = tag === "button" || role === "button" || (tag === "input" && ["button", "submit", "reset"].includes(type)) || (cls.includes("btn") && !cls.includes("btn-group")) || cls.includes("MuiButton") || cls.includes("MuiIconButton") || cls.includes("ant-btn") || cls.includes("el-button") || cls.includes("v-btn") || tag === "lightning-button" || el.hasAttribute("data-ember-action") || tag.endsWith("-button");
        const isLink = tag === "a" || role === "link";
        const isTab = role === "tab" || role === "menuitem" || role === "menuitemcheckbox" || role === "menuitemradio" || role === "treeitem" || role === "option";
        const isInteractive = isInput || isCheckbox || isSelect || isButton || isLink || isTab || style.cursor === "pointer" || el.hasAttribute("onclick") || el.hasAttribute("data-action") || el.getAttribute("draggable") === "true";

        if (!isInteractive) continue;

        // Skip hidden input[type=hidden]
        if (tag === "input" && type === "hidden") continue;

        const isVisible = rect.width > 0 && rect.height > 0 && style.display !== "none" && style.visibility !== "hidden" && parseFloat(style.opacity) > 0;
        const inViewport = isVisible && (rect.bottom >= 0 && rect.top <= vh && rect.right >= 0 && rect.left <= vw);

        // Skip elements with pointerEvents: none (non-clickable overlays)
        if (style.pointerEvents === "none" && !isInput) continue;

        // Deduplicate: skip elements at the exact same position with same size (overlapping wrappers)
        const posKey = `${Math.round(rect.left)},${Math.round(rect.top)},${Math.round(rect.width)},${Math.round(rect.height)},${tag}`;
        if (seenPositions.has(posKey) && !isInput && !isSelect) continue;
        seenPositions.add(posKey);

        let label = getCleanLabel(el);
        let text = "";
        try {
            text = (el.innerText || el.value || el.placeholder || el.getAttribute("aria-label") || el.getAttribute("title") || "").trim();
        } catch(e) {
            text = el.getAttribute("aria-label") || el.getAttribute("title") || "";
        }
        if (!text && isButton) {
            const svg = el.querySelector("svg title, [data-tooltip], [title]");
            if (svg) text = (svg.getAttribute("title") || svg.getAttribute("data-tooltip") || svg.textContent || "").trim();
            if (!text) {
                const childSpan = el.querySelector("span, div, b, strong, i, em");
                if (childSpan) text = (childSpan.innerText || childSpan.textContent || "").trim();
            }
            if (!text) {
                // Icon-only buttons: check for sr-only text or aria attributes
                const srOnly = el.querySelector(".sr-only, .visually-hidden, .a11y-hidden");
                if (srOnly) text = srOnly.textContent.trim();
            }
        }
        // For links, try to get meaningful text
        if (!text && isLink) {
            text = (el.textContent || "").trim();
        }

        // Skip completely blank generic containers that aren't inputs or buttons
        if (!isInput && !isSelect && !isCheckbox && !text && !label && !el.id && !el.getAttribute("data-test-id") && !el.getAttribute("data-testid")) {
            continue;
        }

        el.setAttribute("data-sam-id", String(samIndex));

        const category = isInput ? "input" : (isCheckbox ? "checkbox" : (isSelect ? "select" : (isButton ? "button" : (isLink ? "link" : (isTab ? "tab" : "other")))));

        // Generate robust CSS selector
        let selector = `[data-sam-id="${samIndex}"]`;
        if (el.id) {
            try {
                // If ID is a standard CSS identifier (letters, digits, _, -) without colons
                if (/^[a-zA-Z_][a-zA-Z0-9_\-]*$/.test(el.id)) {
                    if (document.querySelectorAll("#" + el.id).length === 1) {
                        selector = "#" + el.id;
                    }
                } else {
                    const safeId = el.id.replace(/["\\]/g, '\\$&');
                    if (document.querySelectorAll(`[id="${safeId}"]`).length === 1) {
                        selector = `[id="${safeId}"]`;
                    }
                }
            } catch(e) {}
        }
        if (selector.startsWith("[data-sam-id") && el.getAttribute("data-test-id")) {
            selector = `[data-test-id="${el.getAttribute("data-test-id")}"]`;
        } else if (selector.startsWith("[data-sam-id") && el.getAttribute("data-testid")) {
            selector = `[data-testid="${el.getAttribute("data-testid")}"]`;
        } else if (selector.startsWith("[data-sam-id") && el.name) {
            selector = `${tag}[name="${el.name}"]`;
        }

        // Additional context: is this a contenteditable / rich text editor?
        const isRichText = isContentEditable && tag !== "input" && tag !== "textarea";

        elements.push({
            id: samIndex,
            tag: tag,
            type: type || undefined,
            role: role || undefined,
            category: category,
            label: label || undefined,
            text: text.slice(0, 80) || undefined,
            placeholder: el.placeholder || el.getAttribute("data-placeholder") || el.getAttribute("aria-placeholder") || undefined,
            value: (el.value || (isContentEditable ? (el.innerText || "").slice(0, 120) : "") || "").slice(0, 120) || undefined,
            name: el.name || undefined,
            element_id: el.id || undefined,
            classes: el.className && typeof el.className === "string" ? el.className.slice(0, 80) : undefined,
            selector: selector,
            is_rich_text: isRichText || undefined,
            is_editable: isContentEditable || undefined,
            x: Math.round(rect.left + rect.width / 2),
            y: Math.round(rect.top + rect.height / 2),
            bounds: {
                left: Math.round(rect.left),
                top: Math.round(rect.top),
                width: Math.round(rect.width),
                height: Math.round(rect.height)
            },
            in_viewport: inViewport,
            is_visible: isVisible
        });

        samIndex++;
        if (elements.length >= maxEls) break;
    }

    // Sort: visible in viewport first, then visible, then reading order
    elements.sort((a, b) => {
        if (a.in_viewport && !b.in_viewport) return -1;
        if (!a.in_viewport && b.in_viewport) return 1;
        if (a.is_visible && !b.is_visible) return -1;
        if (!a.is_visible && b.is_visible) return 1;
        if (Math.abs(a.y - b.y) > 10) return a.y - b.y;
        return a.x - b.x;
    });

    const scrollY = window.scrollY || window.pageYOffset || 0;
    const scrollX = window.scrollX || window.pageXOffset || 0;
    const scrollHeight = document.documentElement.scrollHeight || document.body.scrollHeight || 0;
    const scrollWidth = document.documentElement.scrollWidth || document.body.scrollWidth || 0;

    let pageText = (document.body ? document.body.innerText : "") || "";
    pageText = pageText.replace(/\\s+/g, " ").trim().slice(0, 2000);

    return {
        title: document.title,
        url: window.location.href,
        elements_count: elements.length,
        elements: elements,
        scroll: {
            scroll_y: Math.round(scrollY),
            scroll_x: Math.round(scrollX),
            scroll_height: Math.round(scrollHeight),
            scroll_width: Math.round(scrollWidth),
            viewport_height: vh,
            viewport_width: vw,
            at_top: scrollY <= 10,
            at_bottom: (scrollY + vh) >= (scrollHeight - 25)
        },
        page_text_summary: pageText
    };
}"""


# -----------------------------------------------------------------------------
# ActualChromeDriver: Pure Playwright CDP Controller (Port 9222)
# -----------------------------------------------------------------------------


class ActualChromeDriver:
    """Unified Chrome Browser Controller via Playwright CDP (port 9222) and browser-use.

    Zero Puppeteer dependencies, zero Node.js execution.
    Directly binds to the authentic persistent Chrome profile.
    Uses thread-local Playwright instances to ensure 100% thread safety across
    FastAPI worker threads and isolated Code-Mode subprocesses.
    """

    _shared_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="sam_chrome_pool")

    def __init__(self, port: int = 9222, auto_connect: bool = False):
        self.port = port
        self._local = threading.local()
        if auto_connect:
            self.ensure_connected()

    @staticmethod
    def _in_async_loop() -> bool:
        try:
            asyncio.get_running_loop()
            return True
        except RuntimeError:
            return False

    def _dispatch(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        """Safely dispatches Playwright sync calls to background thread if inside an active asyncio loop."""
        if self._in_async_loop():
            return self._shared_pool.submit(fn, *args, **kwargs).result(timeout=120.0)
        return fn(*args, **kwargs)

    def _ensure_playwright(self) -> Browser:
        """Ensure Playwright instance is active on the current thread and connected over CDP."""
        self.ensure_connected()
        if not hasattr(self._local, "playwright") or self._local.playwright is None:
            self._local.playwright = sync_playwright().start()
        if (
            not hasattr(self._local, "browser")
            or self._local.browser is None
            or not self._local.browser.is_connected()
        ):
            try:
                self._local.browser = self._local.playwright.chromium.connect_over_cdp(
                    f"http://127.0.0.1:{self.port}",
                    timeout=6000
                )
            except Exception:
                # Clean up any stale iframe targets that could block CDP auto-attach
                try:
                    targets = query_cdp_http("json/list", port=self.port)
                    if isinstance(targets, list):
                        for t in targets:
                            if t.get("type") == "iframe":
                                query_cdp_http(f"json/close/{t.get('id')}", port=self.port)
                except Exception:
                    pass
                try:
                    self._local.playwright.stop()
                except Exception:
                    pass
                self._local.playwright = sync_playwright().start()
                self._local.browser = self._local.playwright.chromium.connect_over_cdp(
                    f"http://127.0.0.1:{self.port}",
                    timeout=12000
                )
        return self._local.browser

    def _get_current_page(self) -> Page:
        """Retrieve current active Playwright Page matching active tab state."""
        browser = self._ensure_playwright()
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        pages = context.pages
        if not pages:
            return context.new_page()

        # In-memory safe URL filtering (never call p.title() or sub-CDP sessions in a loop)
        valid_pages = []
        for p in pages:
            try:
                u = p.url
                if u and not u.startswith(("chrome://", "chrome-extension://", "about:blank")):
                    valid_pages.append(p)
            except Exception:
                pass

        if not valid_pages:
            valid_pages = pages

        active_page = None
        saved = load_active_tab_state()
        saved_url = (saved.get("url") or "").strip().lower()
        if saved_url and saved_url != "about:blank":
            for p in valid_pages:
                try:
                    if saved_url in p.url.lower():
                        active_page = p
                        break
                except Exception:
                    pass

        # Match frontmost CDP tab from list_tabs() if possible
        if not active_page:
            tabs = self.list_tabs()
            if tabs:
                front_url = tabs[0].get("url", "").lower()
                if front_url:
                    for p in valid_pages:
                        try:
                            if front_url in p.url.lower() or p.url.lower() in front_url:
                                active_page = p
                                break
                        except Exception:
                            pass

        if not active_page:
            active_page = valid_pages[0] if valid_pages else pages[0]

        try:
            self._attach_network_listeners(active_page)
        except Exception:
            pass
        return active_page

    # ---- Properties for Clean Python / Sandbox Access ----
    @property
    def page(self) -> Page:
        """Direct access to the underlying active Playwright Page object."""
        return self._get_current_page()

    @property
    def browser(self) -> Browser:
        """Direct access to connected Playwright Browser."""
        return self._ensure_playwright()

    @property
    def url(self) -> str:
        try:
            return self.page.url
        except Exception:
            return ""

    @property
    def title(self) -> str:
        try:
            return self.page.title()
        except Exception:
            return ""

    # ---- Selenium & General Automation Compatibility Shims ----
    def Chrome(self, *args, **kwargs) -> "ActualChromeDriver":
        """Allow `browser = chrome.Chrome()` to return self seamlessly."""
        return self

    def get(self, url: str) -> dict[str, Any]:
        """Selenium alias for navigate()."""
        return self.navigate(url)

    def find_element(self, by_or_selector: str, value: Optional[str] = None) -> Any:
        """Selenium compatibility locator."""
        sel = value if value else by_or_selector
        return self.page.locator(sel).first

    def find_elements(self, by_or_selector: str, value: Optional[str] = None) -> list[Any]:
        """Selenium compatibility locators."""
        sel = value if value else by_or_selector
        return self.page.locator(sel).all()

    def locator(self, selector: str) -> Any:
        """Direct locator query on active Playwright page."""
        return self.page.locator(selector)

    def query_selector(self, selector: str) -> Any:
        return self.page.query_selector(selector)

    def query_selector_all(self, selector: str) -> list[Any]:
        return self.page.query_selector_all(selector)

    def content(self) -> str:
        return self.page.content()

    def reload(self) -> Any:
        return self.page.reload()

    def go_back(self) -> Any:
        return self.page.go_back()

    def go_forward(self) -> Any:
        return self.page.go_forward()

    # ---- Connection & Tab Management ----
    def is_connected(self) -> bool:
        try:
            status = get_chrome_status(self.port)
            return bool(status.get("connected"))
        except Exception:
            return False

    def ensure_connected(self) -> dict[str, Any]:
        status = get_chrome_status(self.port)
        if not status["connected"]:
            return connect_or_launch_actual_chrome(port=self.port)
        return {"status": "connected", "data": status}

    def list_tabs(self) -> list[dict[str, Any]]:
        status = get_chrome_status(self.port)
        return status.get("tabs", [])

    def get_active_tab(self) -> Optional[dict[str, Any]]:
        saved = load_active_tab_state()
        tabs = self.list_tabs()
        if saved.get("url"):
            for t in tabs:
                if t.get("url") == saved["url"] or (saved["url"] != "about:blank" and saved["url"] in t.get("url", "")):
                    return t
        return tabs[0] if tabs else None

    def new_tab(self, url: str = "https://google.com") -> dict[str, Any]:
        return self._dispatch(self._new_tab_impl, url)

    def _new_tab_impl(self, url: str = "https://google.com") -> dict[str, Any]:
        self.ensure_connected()
        browser = self._ensure_playwright()
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=35000)
        t = page.title()
        u = page.url
        save_active_tab_state(url=u, title=t)
        return {"success": True, "url": u, "title": t}

    def activate_tab(self, tab_identifier: Any) -> bool:
        """Activate a tab by tab_id, url substring, title substring, or 0-based index."""
        self.ensure_connected()
        tabs = self.list_tabs()
        if not tabs:
            return False

        target_tab = None
        if isinstance(tab_identifier, int) or (isinstance(tab_identifier, str) and tab_identifier.isdigit()):
            idx = int(tab_identifier)
            if 0 <= idx < len(tabs):
                target_tab = tabs[idx]
        else:
            ident_str = str(tab_identifier).strip().lower()
            # 1. Exact match on ID
            for t in tabs:
                if t.get("id", "").lower() == ident_str:
                    target_tab = t
                    break
            # 2. Substring match on URL
            if not target_tab:
                for t in tabs:
                    if ident_str in t.get("url", "").lower():
                        target_tab = t
                        break
            # 3. Substring match on Title
            if not target_tab:
                for t in tabs:
                    if ident_str in t.get("title", "").lower():
                        target_tab = t
                        break
            # 4. Multi-word match on Title or URL
            if not target_tab:
                words = [w for w in re.split(r"[\s_.-]+", ident_str) if len(w) > 2]
                if words:
                    for t in tabs:
                        combined = (t.get("title", "") + " " + t.get("url", "")).lower()
                        if any(w in combined for w in words):
                            target_tab = t
                            break

        if target_tab:
            tid = target_tab.get("id", "")
            res = query_cdp_http(f"json/activate/{tid}", port=self.port)
            save_active_tab_state(url=target_tab.get("url", ""), title=target_tab.get("title", ""), target_id=tid)
            # Also bring matching Playwright Page to front
            try:
                browser = self._ensure_playwright()
                context = browser.contexts[0] if browser.contexts else None
                if context:
                    for p in context.pages:
                        if target_tab.get("url") and target_tab["url"] in (p.url or ""):
                            p.bring_to_front()
                            break
            except Exception:
                pass
            return res is not None
        return False

    def switch_tab(self, tab_identifier: Any) -> bool:
        """Alias for activate_tab."""
        return self.activate_tab(tab_identifier)

    def close_tab(self, tab_id: str) -> bool:
        self.ensure_connected()
        res = query_cdp_http(f"json/close/{tab_id}", port=self.port)
        return res is not None

    # ---- Core Playwright Browser Actions ----
    def evaluate(self, script: str) -> Any:
        """Execute JavaScript inside the active page directly via Playwright CDP."""
        return self._dispatch(self._evaluate_impl, script)

    def _evaluate_impl(self, script: str) -> Any:
        page = self._get_current_page()
        script_stripped = script.strip()
        if script_stripped.startswith("return "):
            js = f"() => {{ {script_stripped} }}"
        else:
            js = script_stripped
        return page.evaluate(js)

    def navigate(self, url: str) -> dict[str, Any]:
        """Navigate active page to URL via Playwright."""
        return self._dispatch(self._navigate_impl, url)

    def _navigate_impl(self, url: str) -> dict[str, Any]:
        self.ensure_connected()
        page = self._get_current_page()
        page.goto(url, wait_until="domcontentloaded", timeout=15000)
        page.wait_for_timeout(50)
        t = page.title()
        u = page.url
        save_active_tab_state(url=u, title=t)
        return {"title": t, "url": u}

    def open_or_focus(self, url_keyword: str, target_url: Optional[str] = None) -> dict[str, Any]:
        """Find an existing tab matching url_keyword and bring to front, or navigate to target_url."""
        browser = self._ensure_playwright()
        kw = url_keyword.lower().strip()
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        for idx, p in enumerate(context.pages):
            try:
                u = (p.url or "").lower()
                if kw in u:
                    p.bring_to_front()
                    save_active_tab_state(url=p.url, title="")
                    return {"found": True, "index": idx, "url": p.url, "title": ""}
            except Exception:
                pass
        url_to_open = target_url or (f"https://{url_keyword}" if "." in url_keyword else f"https://www.google.com/search?q={url_keyword}")
        page = self._get_current_page()
        page.goto(url_to_open, wait_until="domcontentloaded", timeout=35000)
        page.bring_to_front()
        page.wait_for_timeout(200)
        save_active_tab_state(url=page.url, title=page.title())
        return {"found": False, "opened": True, "url": page.url, "title": page.title()}

    def _resolve_selector(self, target: Any) -> str:
        """Resolve a CSS selector, data-sam-id, or text locator into a robust Playwright selector."""
        if target is None:
            return ""
        s = str(target).strip()
        # Handle [12] -> [data-sam-id='12']
        if s.startswith("[") and s.endswith("]"):
            inner = s[1:-1].strip()
            if inner.isdigit():
                return f"[data-sam-id='{inner}']"
        # Handle id:12 or sam-id:12
        m = re.match(r"^(?:sam-?id|id)[:=]\s*(\d+)$", s, re.IGNORECASE)
        if m:
            return f"[data-sam-id='{m.group(1)}']"
        # Pure digits like "12" or 12
        if s.isdigit():
            return f"[data-sam-id='{s}']"
        # #12 -> [data-sam-id='12']
        if s.startswith("#") and s[1:].isdigit():
            return f"[data-sam-id='{s[1:]}']"
        # Handle #with_colons or #special_chars like #:201, #:1qu -> [id=":201"], [id=":1qu"]
        if s.startswith("#"):
            raw_id = s[1:]
            if re.match(r"^[a-zA-Z_][a-zA-Z0-9_\-]*$", raw_id):
                return s
            safe_id = raw_id.replace('"', '\\"')
            return f'[id="{safe_id}"]'
        # Handle bare :201, :1qu (Gmail-style colon IDs passed without #)
        if s.startswith(":") and len(s) > 1 and not s.startswith("::"):
            safe_id = s.replace('"', '\\"')
            return f'[id="{safe_id}"]'
        return s

    def click(self, target: Any) -> dict[str, Any]:
        """Click an element by integer data-sam-id, CSS selector, or visible text via lightning-fast Playwright CDP."""
        return self._dispatch(self._click_impl, target)

    def _click_impl(self, target: Any) -> dict[str, Any]:
        page = self._get_current_page()
        page.evaluate(INJECT_FINDER_JS)
        sel = self._resolve_selector(target)

        # 1. Ultra-fast direct JS click via universal finder
        js_click_code = """(t) => {
            try {
                if (window.__samFindElement) {
                    const el = window.__samFindElement(t);
                    if (el) {
                        el.scrollIntoView({block: 'nearest'});
                        try { el.focus(); } catch(e) {}
                        el.click();
                        return {
                            success: true,
                            mode: 'finder',
                            tag: el.tagName ? el.tagName.toLowerCase() : 'el',
                            id: el.id || el.getAttribute('data-sam-id') || null,
                            text: (el.innerText || el.value || '').slice(0, 40)
                        };
                    }
                }
            } catch(e) {}
            return {success: false};
        }"""
        try:
            js_res = page.evaluate(js_click_code, str(target).strip())
            if isinstance(js_res, dict) and js_res.get("success"):
                save_active_tab_state(url=page.url, title=page.title())
                return {
                    "clicked": True,
                    "target": str(target),
                    "mode": js_res.get("mode"),
                    "tag": js_res.get("tag"),
                    "id": js_res.get("id"),
                    "text": js_res.get("text"),
                    "url": page.url,
                    "title": page.title(),
                }
        except Exception as e:
            if "destroyed" in str(e).lower():
                try:
                    page.wait_for_timeout(300)
                    page.evaluate(INJECT_FINDER_JS)
                    js_res = page.evaluate(js_click_code, str(target).strip())
                    if isinstance(js_res, dict) and js_res.get("success"):
                        save_active_tab_state(url=page.url, title=page.title())
                        return {
                            "clicked": True,
                            "target": str(target),
                            "mode": js_res.get("mode"),
                            "tag": js_res.get("tag"),
                            "id": js_res.get("id"),
                            "text": js_res.get("text"),
                            "url": page.url,
                            "title": page.title(),
                        }
                except Exception:
                    pass

        # 2. Fallback: Fast Playwright Locator click (timeout=1500ms)
        try:
            loc = page.locator(sel).first
            loc.click(timeout=1500, force=True)
            save_active_tab_state(url=page.url, title=page.title())
            return {"clicked": True, "target": str(target), "mode": "locator", "url": page.url, "title": page.title()}
        except Exception:
            pass

        # 3. Fallback: text search if not a selector
        if isinstance(target, str) and not any(c in target for c in "<>[]#."):
            try:
                page.get_by_text(target, exact=False).first.click(timeout=1500, force=True)
                save_active_tab_state(url=page.url, title=page.title())
                return {"clicked": True, "target": str(target), "mode": "text", "url": page.url, "title": page.title()}
            except Exception:
                pass

        # 4. Fallback: ARIA role-based search (getByRole)
        if isinstance(target, str) and not any(c in target for c in "<>[]#."):
            for role_name in ["button", "link", "textbox", "menuitem", "tab", "checkbox", "radio", "combobox"]:
                try:
                    page.get_by_role(role_name, name=target).first.click(timeout=1000, force=True)
                    save_active_tab_state(url=page.url, title=page.title())
                    return {"clicked": True, "target": str(target), "mode": f"role_{role_name}", "url": page.url, "title": page.title()}
                except Exception:
                    continue

        # 5. Fallback: coordinate-based click via JS bounding rect
        try:
            coords = page.evaluate("""(t) => {
                if (window.__samFindElement) {
                    const el = window.__samFindElement(t);
                    if (el) {
                        let r = el.getBoundingClientRect();
                        if (r.width > 0 && r.height > 0) {
                            return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
                        }
                        // If collapsed (0x0), find closest ancestor with visible dimensions
                        let anc = el.parentElement;
                        while (anc && anc !== document.body && anc !== document.documentElement) {
                            const ar = anc.getBoundingClientRect();
                            if (ar.width > 20 && ar.height > 10) {
                                return { x: Math.round(ar.left + Math.min(60, ar.width / 2)), y: Math.round(ar.top + ar.height / 2) };
                            }
                            anc = anc.parentElement;
                        }
                    }
                }
                return null;
            }""", str(target).strip())
            if coords:
                page.mouse.click(coords["x"], coords["y"])
                save_active_tab_state(url=page.url, title=page.title())
                return {"clicked": True, "target": str(target), "mode": "coordinates", "x": coords["x"], "y": coords["y"], "url": page.url, "title": page.title()}
        except Exception:
            pass

        return {
            "clicked": False,
            "error": f"Element '{target}' not found or could not be clicked in active page.",
            "target": str(target),
            "url": page.url,
            "title": page.title(),
        }

    def click_text(self, text: str) -> dict[str, Any]:
        """Click an element matching visible innerText or aria-label."""
        return self.click(text)

    def click_at(self, x: int, y: int) -> dict[str, Any]:
        """Click at exact (x, y) viewport coordinates."""
        return self._dispatch(self._click_at_impl, x, y)

    def _click_at_impl(self, x: int, y: int) -> dict[str, Any]:
        page = self._get_current_page()
        page.mouse.click(x, y)
        return {"clicked": True, "x": x, "y": y, "url": page.url, "title": page.title()}

    def type_text(self, target: Any, text: str, press_enter: bool = False) -> dict[str, Any]:
        """Focus an element and type text. Handles Froala/contenteditable, standard inputs, textareas."""
        return self._dispatch(self._type_text_impl, target, text, press_enter)

    def _type_text_impl(self, target: Any, text: str, press_enter: bool = False) -> dict[str, Any]:
        page = self._get_current_page()
        page.evaluate(INJECT_FINDER_JS)
        sel = self._resolve_selector(target)

        # 1. Fast direct typing / fill through universal finder
        # For contenteditable elements (rich text editors like Froala, Quill, Redactor in
        # Freshdesk/Ember apps), comboboxes, and Gmail PeopleKit inputs, we MUST use
        # keyboard typing, not innerHTML/innerText assignment, because frameworks like
        # Ember.js/React track state via native input/keydown/composition events.
        js_type_code = """(args) => {
            const [t, val] = args;
            try {
                if (window.__samFindElement) {
                    let el = window.__samFindElement(t);
                    if (el) {
                        // Check if element is collapsed or has zero dimensions (like Gmail collapsed To recipient input)
                        const r = el.getBoundingClientRect();
                        if (r.width === 0 || r.height === 0 || el.offsetParent === null) {
                            // Find nearest visible ancestor or placeholder in the row/container to click and expand it
                            let anc = el.parentElement;
                            while (anc && anc !== document.body && anc !== document.documentElement) {
                                const ar = anc.getBoundingClientRect();
                                if (ar.width > 20 && ar.height > 10) {
                                    const ph = anc.querySelector('.oL, .aDm, [role="button"], span, div');
                                    const clickTarget = (ph && ph.getBoundingClientRect().width > 0) ? ph : anc;
                                    try {
                                        clickTarget.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, cancelable: true}));
                                        clickTarget.click();
                                        clickTarget.dispatchEvent(new MouseEvent('mouseup', {bubbles: true, cancelable: true}));
                                    } catch(e) {}
                                    break;
                                }
                                anc = anc.parentElement;
                            }
                        }

                        el.scrollIntoView({block: 'nearest'});
                        try { el.focus(); } catch(e) {}

                        // Rich text editor / contenteditable (Gmail body, Freshdesk Froala, Redactor, Quill, ProseMirror)
                        if (el.isContentEditable) {
                            el.click();
                            try { el.focus(); } catch(e) {}
                            return { success: true, mode: 'contenteditable_keyboard', tag: el.tagName.toLowerCase() };
                        }

                        // Combobox, PeopleKit recipient input, or custom dropdown search input
                        const isComboboxOrSpecial = el.getAttribute('role') === 'combobox' ||
                            el.getAttribute('peoplekit-id') ||
                            (el.className && typeof el.className === 'string' && (
                                el.className.includes('agP') ||
                                el.className.includes('select2') ||
                                el.className.includes('ember-power-select')
                            ));
                        if (isComboboxOrSpecial) {
                            try { el.focus(); el.click(); } catch(e) {}
                            return { success: true, mode: 'input_keyboard', tag: el.tagName.toLowerCase() };
                        }

                        // Standard native input, textarea, select
                        if ('value' in el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT')) {
                            const nativeInputValueSetter = Object.getOwnPropertyDescriptor(
                                el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype, 'value'
                            );
                            if (nativeInputValueSetter && nativeInputValueSetter.set) {
                                nativeInputValueSetter.set.call(el, val);
                            } else {
                                el.value = val;
                            }
                            el.dispatchEvent(new Event('input', { bubbles: true }));
                            el.dispatchEvent(new Event('change', { bubbles: true }));
                            try {
                                el.dispatchEvent(new Event('blur', { bubbles: true }));
                                el.dispatchEvent(new Event('focus', { bubbles: true }));
                            } catch(e) {}

                            if (el.value !== val) {
                                return { success: true, mode: 'input_keyboard', tag: el.tagName.toLowerCase() };
                            }
                            return { success: true, mode: 'value', tag: el.tagName.toLowerCase() };
                        }

                        el.click();
                        return { success: true, mode: 'clicked_for_input', tag: el.tagName.toLowerCase() };
                    }
                }
            } catch(e) {}
            return { success: false };
        }"""
        js_typed = False
        try:
            js_res = page.evaluate(js_type_code, [str(target).strip(), text])
            if isinstance(js_res, dict) and js_res.get("success"):
                mode = js_res.get("mode", "")
                if mode in ("contenteditable_keyboard", "clicked_for_input", "input_keyboard"):
                    page.keyboard.press("Control+A")
                    page.keyboard.press("Backspace")
                    page.wait_for_timeout(50)
                    page.keyboard.type(text, delay=8)
                js_typed = True
        except Exception as e:
            if "destroyed" in str(e).lower():
                try:
                    page.wait_for_timeout(300)
                    page.evaluate(INJECT_FINDER_JS)
                    js_res = page.evaluate(js_type_code, [str(target).strip(), text])
                    if isinstance(js_res, dict) and js_res.get("success"):
                        mode = js_res.get("mode", "")
                        if mode in ("contenteditable_keyboard", "clicked_for_input", "input_keyboard"):
                            page.keyboard.press("Control+A")
                            page.keyboard.press("Backspace")
                            page.wait_for_timeout(50)
                            page.keyboard.type(text, delay=8)
                        js_typed = True
                except Exception:
                    pass

        # 2. Playwright locator fallback — try fill first, then click+type for contenteditable
        if not js_typed:
            try:
                loc = page.locator(sel).first
                # Check if element is contenteditable before trying fill()
                is_ce = loc.evaluate("el => el.isContentEditable") if loc.count() > 0 else False
                if is_ce:
                    loc.click(timeout=2000, force=True)
                    page.keyboard.press("Control+A")
                    page.keyboard.press("Backspace")
                    page.wait_for_timeout(50)
                    page.keyboard.type(text, delay=8)
                    js_typed = True
                else:
                    loc.fill(text, timeout=2000)
                    js_typed = True
            except Exception:
                try:
                    page.click(sel, timeout=1000, force=True)
                    page.keyboard.press("Control+A")
                    page.keyboard.press("Backspace")
                    page.wait_for_timeout(50)
                    page.keyboard.type(text, delay=8)
                    js_typed = True
                except Exception:
                    pass

        # 3. Fallback: coordinate-based typing via JS bounding rect or visible ancestor
        if not js_typed:
            try:
                coords = page.evaluate("""(t) => {
                    if (window.__samFindElement) {
                        const el = window.__samFindElement(t);
                        if (el) {
                            let r = el.getBoundingClientRect();
                            if (r.width > 0 && r.height > 0) {
                                return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
                            }
                            let anc = el.parentElement;
                            while (anc && anc !== document.body && anc !== document.documentElement) {
                                const ar = anc.getBoundingClientRect();
                                if (ar.width > 20 && ar.height > 10) {
                                    return { x: Math.round(ar.left + Math.min(60, ar.width / 2)), y: Math.round(ar.top + ar.height / 2) };
                                }
                                anc = anc.parentElement;
                            }
                        }
                    }
                    return null;
                }""", str(target).strip())
                if coords:
                    page.mouse.click(coords["x"], coords["y"])
                    page.wait_for_timeout(100)
                    page.keyboard.press("Control+A")
                    page.keyboard.press("Backspace")
                    page.wait_for_timeout(50)
                    page.keyboard.type(text, delay=8)
                    js_typed = True
            except Exception:
                pass

        if not js_typed:
            return {
                "typed": False,
                "error": f"Could not find or type into element '{target}'.",
                "target": str(target),
                "url": page.url,
                "title": page.title(),
            }

        if press_enter:
            page.keyboard.press("Enter")

        save_active_tab_state(url=page.url, title=page.title())
        return {"typed": True, "target": str(target), "text": text, "url": page.url, "title": page.title()}

    def select_power_option(self, trigger_selector: str, option_text: str) -> dict[str, Any]:
        """
        Select an option in an Ember Power-Select or similar custom dropdown.
        Strategy: click the trigger, then find the matching option LI by screen coordinates
        and use page.mouse.click() — the only reliable approach since the dropdown content
        is rendered in a floating portal detached from the trigger's subtree.
        """
        return self._dispatch(self._select_power_option_impl, trigger_selector, option_text)

    def _select_power_option_impl(self, trigger_selector: str, option_text: str) -> dict[str, Any]:
        page = self._get_current_page()
        sel = self._resolve_selector(trigger_selector)

        # Step 1: Click the trigger to open dropdown
        try:
            trigger_loc = page.locator(sel).first
            if trigger_loc.count() == 0:
                return {"success": False, "error": f"Trigger not found: {trigger_selector}"}
            trigger_loc.click(timeout=3000)
            page.wait_for_timeout(400)
        except Exception as e:
            return {"success": False, "error": f"Could not locate trigger '{trigger_selector}': {e}"}

        # Step 2: Try to write/type into the dropdown input directly
        # Many framework dropdowns (Ember Power-Select, Salesforce LWC, Ant Design, MUI Autocomplete,
        # Vuetify, Select2) put an input field either:
        # A) inside the active trigger itself (<input class="ember-power-select-search-input-trigger">)
        # B) inside the opened dropdown portal / menu
        # C) or focus document.activeElement directly as an input
        search_typed = False
        search_inp = page.evaluate("""() => {
            // Check active element first (most common when trigger auto-focuses search)
            if (document.activeElement && (document.activeElement.tagName === 'INPUT' || document.activeElement.tagName === 'TEXTAREA')) {
                const r = document.activeElement.getBoundingClientRect();
                return { cx: Math.round(r.left + r.width/2), cy: Math.round(r.top + r.height/2), source: 'activeElement' };
            }

            // Check inside opened dropdown portal or trigger
            const selectors = [
                '.ember-power-select-search-input',
                '.ember-power-select-dropdown input',
                '.ember-basic-dropdown-content input',
                '.ant-select-dropdown input',
                '.ant-select-selection-search-input',
                '.el-select-dropdown input',
                '.el-select__input',
                '.v-field__input input',
                '.v-select input',
                '.MuiAutocomplete-input',
                '.slds-combobox input[type="text"]',
                '.slds-combobox input[role="combobox"]',
                '[role="combobox"] input',
                '[role="listbox"] input[type="search"]',
                'input[type="search"]'
            ];
            for (const s of selectors) {
                const inp = document.querySelector(s);
                if (inp) {
                    const r = inp.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0) {
                        return { cx: Math.round(r.left + r.width/2), cy: Math.round(r.top + r.height/2), source: s };
                    }
                }
            }
            return null;
        }""")

        if search_inp:
            # Click the search input, clear existing content, and type option_text
            page.mouse.click(search_inp["cx"], search_inp["cy"])
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            page.keyboard.type(option_text, delay=40)
            # Give debounce / API fetch time to load options (800ms)
            page.wait_for_timeout(800)
            search_typed = True
        else:
            # If no explicit input element, still try typing into keyboard directly
            # Many dropdowns listen to keydown events on the focused container
            page.keyboard.type(option_text, delay=30)
            page.wait_for_timeout(600)
            search_typed = True

        # Step 3: Now fetch all visible option elements from portal/dropdown
        options_info = page.evaluate("""() => {
            const selectors = [
                'li.ember-power-select-option',
                '.ember-power-select-dropdown li',
                '.ember-basic-dropdown-content li',
                '[role="option"]',
                '.MuiMenuItem-root',
                '.ant-select-item-option',
                '.el-select-dropdown__item',
                '.v-list-item',
                'mat-option',
                '.slds-listbox__item',
                '.slds-listbox__option'
            ];
            const opts = document.querySelectorAll(selectors.join(', '));
            return Array.from(opts).map((li, idx) => {
                const r = li.getBoundingClientRect();
                return {
                    index: idx,
                    text: li.textContent.trim(),
                    cx: Math.round(r.left + r.width / 2),
                    cy: Math.round(r.top + r.height / 2),
                    visible: r.width > 0 && r.height > 0
                };
            }).filter(o => o.visible && o.text.length > 0);
        }""")

        q = option_text.strip().lower()
        matched = None

        if options_info:
            # Find matching option: exact match first, then starts-with, then substring
            for opt in options_info:
                if opt["text"].lower() == q:
                    matched = opt
                    break
            if not matched:
                for opt in options_info:
                    if opt["text"].lower().startswith(q):
                        matched = opt
                        break
            if not matched:
                for opt in options_info:
                    if q in opt["text"].lower():
                        matched = opt
                        break

        # Step 4: Click the matched option or press Enter if typed
        if matched:
            page.mouse.click(matched["cx"], matched["cy"])
            page.wait_for_timeout(500)
            selected_text = matched["text"]
        elif search_typed and options_info and len(options_info) > 0:
            # If filtered down and only 1 or top option remains, pick the top one
            top_opt = options_info[0]
            page.mouse.click(top_opt["cx"], top_opt["cy"])
            page.wait_for_timeout(500)
            selected_text = top_opt["text"]
        elif search_typed:
            # Press Enter as fallback (many dropdowns select highlighted option on Enter)
            page.keyboard.press("Enter")
            page.wait_for_timeout(500)
            selected_text = option_text
        else:
            page.keyboard.press("Escape")
            available = [o["text"] for o in (options_info or [])]
            return {
                "success": False,
                "error": f"Option '{option_text}' not found. Available: {available[:10]}",
                "available_options": available[:20]
            }

        # Step 5: Read current selected value from trigger
        current_val = page.evaluate(f"""() => {{
            const t = document.querySelector({repr(trigger_selector)});
            return t ? t.textContent.trim().replace(/\\s+/g, ' ') : '';
        }}""")

        return {
            "success": True,
            "selected": selected_text,
            "trigger": trigger_selector,
            "current_value": current_val,
            "url": page.url
        }


    def screenshot(self, path: Optional[str] = None) -> dict[str, Any]:
        """Capture targeted page screenshot via Playwright."""
        page = self._get_current_page()
        shot_bytes = page.screenshot(path=path)
        b64 = base64.b64encode(shot_bytes).decode("utf-8")
        return {"data_uri": f"data:image/png;base64,{b64}", "base64": b64, "size": len(shot_bytes)}

    def scroll(
        self,
        direction: str = "down",
        amount: int = 600,
        element_id: Optional[Any] = None,
    ) -> dict[str, Any]:
        """Smoothly scroll the page or a specific container element via Playwright."""
        self.ensure_connected()
        page = self._get_current_page()
        dir_clean = direction.lower().strip()
        delta_y = -amount if dir_clean in ("up", "top") else amount
        page.mouse.wheel(0, delta_y)
        page.evaluate(
            "(args) => { const [d, a] = args; const s = window; if (d==='down') s.scrollBy({top:a, behavior:'smooth'}); else if (d==='up') s.scrollBy({top:-a, behavior:'smooth'}); else if (d==='bottom') s.scrollTo({top: document.body.scrollHeight, behavior:'smooth'}); else s.scrollTo({top: 0, behavior:'smooth'}); }",
            [dir_clean, amount],
        )
        page.wait_for_timeout(250)
        return {"scrolled": True, "direction": dir_clean, "amount": amount, "url": page.url}

    def _attach_network_listeners(self, page: Page) -> None:
        """Attach live network request and response interceptors to Page."""
        if getattr(page, "_sam_net_attached", False):
            return
        page._sam_net_attached = True
        if not hasattr(self, "_network_logs") or self._network_logs is None:
            self._network_logs = collections.deque(maxlen=300)

        def on_request(req):
            try:
                self._network_logs.append({
                    "id": str(id(req)),
                    "timestamp": time.time(),
                    "time_str": time.strftime("%H:%M:%S"),
                    "url": req.url,
                    "method": req.method,
                    "resource_type": req.resource_type,
                    "status": None,
                    "status_text": None,
                    "content_type": None,
                    "duration_ms": None,
                    "_start_time": time.time(),
                    "failure": None,
                })
            except Exception:
                pass

        def on_response(res):
            try:
                for item in reversed(self._network_logs):
                    if item.get("url") == res.url and item.get("status") is None:
                        item["status"] = res.status
                        item["status_text"] = res.status_text
                        item["content_type"] = res.headers.get("content-type", "").split(";")[0]
                        start = item.get("_start_time", time.time())
                        item["duration_ms"] = round((time.time() - start) * 1000.0, 1)
                        break
            except Exception:
                pass

        def on_request_failed(req):
            try:
                for item in reversed(self._network_logs):
                    if item.get("url") == req.url and item.get("status") is None:
                        item["failure"] = req.failure or "Failed"
                        start = item.get("_start_time", time.time())
                        item["duration_ms"] = round((time.time() - start) * 1000.0, 1)
                        break
            except Exception:
                pass

        try:
            page.on("request", on_request)
            page.on("response", on_response)
            page.on("requestfailed", on_request_failed)
        except Exception:
            pass

    def get_network_logs(
        self,
        limit: int = 100,
        filter_type: Optional[str] = None,
        search: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Retrieve recent network requests and responses captured by Playwright."""
        return self._dispatch(self._get_network_logs_impl, limit, filter_type, search)

    def _get_network_logs_impl(
        self,
        limit: int = 100,
        filter_type: Optional[str] = None,
        search: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        page = self._get_current_page()
        self._attach_network_listeners(page)
        logs = list(getattr(self, "_network_logs", []))
        if filter_type and filter_type.lower() != "all":
            ft = filter_type.lower()
            if ft in ("fetch", "xhr", "fetch_xhr"):
                logs = [l for l in logs if l.get("resource_type") in ("fetch", "xhr")]
            elif ft in ("failed", "error"):
                logs = [l for l in logs if (l.get("status") and l.get("status") >= 400) or l.get("failure")]
            elif ft in ("js", "javascript"):
                logs = [l for l in logs if l.get("resource_type") in ("script", "js")]
            elif ft in ("css", "stylesheet"):
                logs = [l for l in logs if l.get("resource_type") in ("stylesheet", "css")]
            elif ft in ("doc", "document"):
                logs = [l for l in logs if l.get("resource_type") in ("document", "iframe")]
            else:
                logs = [l for l in logs if l.get("resource_type") == ft]
        if search:
            s = search.lower().strip()
            logs = [l for l in logs if s in l.get("url", "").lower()]
        return logs[-limit:]

    def clear_network_logs(self) -> dict[str, Any]:
        """Clear captured network logs."""
        if hasattr(self, "_network_logs") and self._network_logs is not None:
            self._network_logs.clear()
        return {"success": True, "cleared": True}

    def inspect_element(
        self,
        selector: Optional[str] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
    ) -> dict[str, Any]:
        """Deeply inspect a DOM element attributes, computed CSS, bounding box, and HTML."""
        return self._dispatch(self._inspect_element_impl, selector, x, y)

    def _inspect_element_impl(
        self,
        selector: Optional[str] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
    ) -> dict[str, Any]:
        self.ensure_connected()
        page = self._get_current_page()
        page.evaluate(INJECT_FINDER_JS)

        script = """(args) => {
            const [sel, px, py] = args;
            let el = null;
            if (px !== null && py !== null && px !== undefined && py !== undefined) {
                el = document.elementFromPoint(px, py);
            }
            if (!el && sel) {
                if (sel.startsWith('[data-sam-id=')) {
                    const m = sel.match(/\\[data-sam-id="?(\\d+)"?\\]/);
                    if (m && window.__samFindElementById) el = window.__samFindElementById(m[1]);
                }
                if (!el) {
                    try { el = document.querySelector(sel); } catch(e) {}
                }
            }
            if (!el) return { success: false, error: 'Element not found' };

            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            const attrs = {};
            for (const a of el.attributes) attrs[a.name] = a.value;

            return {
                success: true,
                tag: el.tagName.toLowerCase(),
                id: el.id || null,
                name: el.name || null,
                classes: Array.from(el.classList),
                role: el.getAttribute('role') || null,
                attributes: attrs,
                text_content: (el.innerText || el.textContent || '').trim().slice(0, 300),
                value: (el.value || (el.isContentEditable ? el.innerText : '') || '').slice(0, 150),
                placeholder: el.placeholder || null,
                is_contenteditable: el.isContentEditable,
                rect: {
                    x: Math.round(rect.left),
                    y: Math.round(rect.top),
                    width: Math.round(rect.width),
                    height: Math.round(rect.height),
                    center_x: Math.round(rect.left + rect.width / 2),
                    center_y: Math.round(rect.top + rect.height / 2),
                },
                computed_styles: {
                    display: style.display,
                    visibility: style.visibility,
                    opacity: style.opacity,
                    position: style.position,
                    zIndex: style.zIndex,
                    cursor: style.cursor,
                    pointerEvents: style.pointerEvents,
                    color: style.color,
                    backgroundColor: style.backgroundColor,
                    fontSize: style.fontSize,
                },
                outer_html_preview: el.outerHTML.slice(0, 600),
            };
        }"""
        return page.evaluate(script, [selector, x, y])

    def hover(self, target: Any = None, x: Optional[int] = None, y: Optional[int] = None) -> dict[str, Any]:
        """Hover mouse cursor over an element or (x, y) coordinates via Playwright."""
        return self._dispatch(self._hover_impl, target, x, y)

    def _hover_impl(self, target: Any = None, x: Optional[int] = None, y: Optional[int] = None) -> dict[str, Any]:
        self.ensure_connected()
        page = self._get_current_page()
        if x is not None and y is not None:
            page.mouse.move(int(x), int(y))
            page.wait_for_timeout(200)
            return {"success": True, "hovered": True, "coordinates": [int(x), int(y)]}
        sel = self._resolve_selector(target)
        try:
            page.locator(sel).first.hover(timeout=3000)
        except Exception:
            page.hover(sel, timeout=3000)
        page.wait_for_timeout(200)
        return {"success": True, "hovered": True, "target": str(target), "selector": sel}

    def drag_and_drop(self, source_target: Any, dest_target_or_xy: Any) -> dict[str, Any]:
        """Perform hardware mouse drag-and-drop via Playwright."""
        return self._dispatch(self._drag_and_drop_impl, source_target, dest_target_or_xy)

    def _drag_and_drop_impl(self, source_target: Any, dest_target_or_xy: Any) -> dict[str, Any]:
        self.ensure_connected()
        page = self._get_current_page()
        src_sel = self._resolve_selector(source_target)
        if isinstance(dest_target_or_xy, (tuple, list)) and len(dest_target_or_xy) == 2:
            box = page.locator(src_sel).first.bounding_box()
            if box:
                page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                page.mouse.down()
                page.mouse.move(float(dest_target_or_xy[0]), float(dest_target_or_xy[1]), steps=10)
                page.mouse.up()
                return {"success": True, "dragged": True, "source": str(source_target), "dest_coords": dest_target_or_xy}
        dest_sel = self._resolve_selector(dest_target_or_xy)
        page.drag_and_drop(src_sel, dest_sel)
        return {"success": True, "dragged": True, "source": str(source_target), "dest": str(dest_target_or_xy)}

    def select_option(self, target: Any, value_or_label: str) -> dict[str, Any]:
        """Select an option from a dropdown via Playwright."""
        return self._dispatch(self._select_option_impl, target, value_or_label)

    def _select_option_impl(self, target: Any, value_or_label: str) -> dict[str, Any]:
        page = self._get_current_page()
        sel = self._resolve_selector(target)
        page.select_option(sel, value=value_or_label)
        return {"success": True, "selected": True, "target": str(target), "value": value_or_label}

    def press_key(self, key: str, modifiers: Optional[list[str]] = None) -> dict[str, Any]:
        """Press a keyboard key or shortcut."""
        return self._dispatch(self._press_key_impl, key, modifiers)

    def _press_key_impl(self, key: str, modifiers: Optional[list[str]] = None) -> dict[str, Any]:
        page = self._get_current_page()
        combo = "+".join(modifiers + [key]) if modifiers else key
        page.keyboard.press(combo)
        return {"success": True, "pressed": combo, "url": page.url}

    def wait_for(
        self,
        selector_or_text: Optional[str] = None,
        wait_type: str = "selector",
        seconds: float = 2.0,
    ) -> dict[str, Any]:
        """Wait for an element, network idle, or pause."""
        return self._dispatch(self._wait_for_impl, selector_or_text, wait_type, seconds)

    def _wait_for_impl(
        self,
        selector_or_text: Optional[str] = None,
        wait_type: str = "selector",
        seconds: float = 2.0,
    ) -> dict[str, Any]:
        page = self._get_current_page()
        timeout_ms = int(seconds * 1000)
        if wait_type == "network_idle":
            try:
                page.wait_for_load_state("networkidle", timeout=timeout_ms)
            except Exception:
                page.wait_for_timeout(timeout_ms)
        elif selector_or_text:
            page.wait_for_selector(selector_or_text, timeout=timeout_ms)
        else:
            page.wait_for_timeout(timeout_ms)
        return {"success": True, "waited": True, "wait_type": wait_type, "duration_sec": seconds}

    def upload_file(self, trigger_target: Any, file_path: str) -> dict[str, Any]:
        """Directly intercept file chooser dialog via Playwright with zero OS dialog needed."""
        self.ensure_connected()
        page = self._get_current_page()
        sel = self._resolve_selector(trigger_target)
        resolved_path = str(Path(file_path).resolve())

        with page.expect_file_chooser(timeout=10000) as fc_info:
            try:
                page.locator(sel).first.click(timeout=4000)
            except Exception:
                page.click(sel, timeout=4000)

        file_chooser = fc_info.value
        file_chooser.set_files(resolved_path)
        page.wait_for_timeout(600)
        return {
            "success": True,
            "uploaded": resolved_path,
            "target": str(trigger_target),
            "url": page.url,
        }

    def click_and_handle_popup(self, trigger_target: Any) -> dict[str, Any]:
        """Intercept OAuth or secondary popup window triggered by click."""
        self.ensure_connected()
        page = self._get_current_page()
        sel = self._resolve_selector(trigger_target)

        with page.expect_page(timeout=12000) as new_page_info:
            try:
                page.locator(sel).first.click(timeout=4000)
            except Exception:
                page.click(sel, timeout=4000)

        popup_page = new_page_info.value
        popup_page.wait_for_load_state("domcontentloaded")
        popup_url = popup_page.url
        popup_title = popup_page.title()
        save_active_tab_state(url=popup_url, title=popup_title)

        return {
            "success": True,
            "popup_detected": True,
            "url": popup_url,
            "title": popup_title,
        }

    # ---- High-Performance Data Extraction & Scraping Tools ----
    def extract_table_data(self, selector: str = "table", max_rows: int = 500) -> list[dict[str, Any]]:
        """Extract structured data from an HTML <table> or CSS data-grid into a list of dictionaries."""
        return self._dispatch(self._extract_table_data_impl, selector, max_rows)

    def _extract_table_data_impl(self, selector: str = "table", max_rows: int = 500) -> list[dict[str, Any]]:
        self.ensure_connected()
        page = self._get_current_page()
        js_code = """(args) => {
            const [sel, maxRows] = args;
            let table = document.querySelector(sel);
            if (!table) {
                table = document.querySelector('[role="table"], [role="grid"], .ant-table, .table, .data-table, .v-data-table');
            }
            if (!table) {
                // Check if page uses card containers (e.g. portal leads, items)
                const cardContainers = document.querySelectorAll('.listCard, [class*="listCard"], [class*="card-item"], [class*="channel-card"], [role="listitem"]');
                if (cardContainers.length > 0) {
                    const nl = String.fromCharCode(10);
                    const rows = [];
                    for (const card of cardContainers) {
                        if (rows.length >= maxRows) break;
                        const raw = card.innerText ? card.innerText.trim() : '';
                        const lines = raw.split(nl).map(s => s.trim()).filter(Boolean);
                        const rowObj = {
                            "Lead ID": lines[0] || "",
                            "Name": lines[1] || "",
                            "Phone": lines[2] || "",
                            "Email": lines[3] || "",
                            "Status": lines[4] || "",
                            "Details": lines.slice(5).join(" | ")
                        };
                        rows.push(rowObj);
                    }
                    return rows;
                }
                return [];
            }

            let headers = [];
            const headerCells = table.querySelectorAll('th, [role="columnheader"]');
            if (headerCells.length > 0) {
                headers = Array.from(headerCells).map(th => th.innerText.trim()).filter(h => h.length > 0);
            }

            const rows = [];
            const trElements = table.querySelectorAll('tbody tr, [role="row"]');
            const targetRows = trElements.length > 0 ? trElements : table.querySelectorAll('tr');

            let isFirst = true;
            for (const tr of targetRows) {
                const cells = tr.querySelectorAll('td, [role="cell"], [role="gridcell"]');
                if (cells.length === 0) continue;
                const cellTexts = Array.from(cells).map(td => td.innerText.trim());
                if (headers.length === 0 && isFirst) {
                    headers = cellTexts;
                    isFirst = false;
                    continue;
                }
                isFirst = false;

                const rowObj = {};
                for (let i = 0; i < cellTexts.length; i++) {
                    const h = (headers[i] && headers[i].length > 0) ? headers[i] : `col_${i+1}`;
                    rowObj[h] = cellTexts[i];
                }
                rows.push(rowObj);
                if (rows.length >= maxRows) break;
            }
            return rows;
        }"""
        try:
            res = page.evaluate(js_code, [selector, max_rows])
            return res if isinstance(res, list) else []
        except Exception:
            return []

    def extract_cards_data(
        self,
        container_selector: str,
        field_selectors: Optional[dict[str, str]] = None,
        max_items: int = 200,
    ) -> list[dict[str, Any]]:
        """Extract repeating card or list row elements (e.g. lead cards) into structured records."""
        return self._dispatch(self._extract_cards_data_impl, container_selector, field_selectors, max_items)

    def _extract_cards_data_impl(
        self,
        container_selector: str,
        field_selectors: Optional[dict[str, str]] = None,
        max_items: int = 200,
    ) -> list[dict[str, Any]]:
        self.ensure_connected()
        page = self._get_current_page()
        js_code = """(args) => {
            const [cSel, fSelectors, maxCount] = args;
            const containers = document.querySelectorAll(cSel);
            const results = [];
            const nl = String.fromCharCode(10);
            for (const el of containers) {
                if (results.length >= maxCount) break;
                const item = {};
                if (fSelectors && Object.keys(fSelectors).length > 0) {
                    for (const [key, sel] of Object.entries(fSelectors)) {
                        const sub = el.querySelector(sel);
                        item[key] = sub ? sub.innerText.trim() : "";
                    }
                } else {
                    const rawText = el.innerText ? el.innerText.trim() : "";
                    const lines = rawText.split(nl).map(s => s.trim()).filter(Boolean);
                    item["text"] = rawText;
                    item["lines"] = lines;
                    if (lines.length >= 2) {
                        item["lead_id"] = lines[0];
                        item["name"] = lines[1];
                    }
                    if (lines.length >= 3) item["phone"] = lines[2];
                    if (lines.length >= 4) item["email"] = lines[3];
                    if (lines.length >= 5) item["status"] = lines[4];
                }
                results.push(item);
            }
            return results;
        }"""
        try:
            res = page.evaluate(js_code, [container_selector, field_selectors or {}, max_items])
            return res if isinstance(res, list) else []
        except Exception:
            return []

    def extract_matching_elements(self, selector: str) -> list[dict[str, Any]]:
        """Find elements on page matching selector with text, id, class, and center coordinates."""
        self.ensure_connected()
        page = self._get_current_page()
        js_code = """(sel) => {
            const els = document.querySelectorAll(sel);
            const results = [];
            for (const el of Array.from(els).slice(0, 150)) {
                const rect = el.getBoundingClientRect();
                results.push({
                    tag: el.tagName.toLowerCase(),
                    text: el.innerText ? el.innerText.trim() : "",
                    id: el.id || "",
                    className: el.className || "",
                    x: Math.round(rect.x + rect.width / 2),
                    y: Math.round(rect.y + rect.height / 2),
                    visible: rect.width > 0 && rect.height > 0
                });
            }
            return results;
        }"""
        try:
            res = page.evaluate(js_code, selector)
            return res if isinstance(res, list) else []
        except Exception:
            return []

    def copy_page_text(self, selector: Optional[str] = None) -> str:
        """Extract text from active page or selector and copy it to the system clipboard."""
        self.ensure_connected()
        page = self._get_current_page()
        if selector:
            text = page.evaluate("(s) => { const el = document.querySelector(s); return el ? el.innerText : ''; }", selector)
        else:
            text = page.evaluate("() => document.body ? document.body.innerText : ''")
        text = (text or "").strip()
        try:
            import pyperclip
            pyperclip.copy(text)
        except Exception:
            pass
        return text

    def _get_langchain_llm(self) -> Any:
        """Create LangChain LLM instance matching SAM active config (Gemini, NVIDIA NIM, OpenRouter, or AgentRouter)."""
        try:
            from core.platform_utils import get_sam_config_path
            config_path = str(get_sam_config_path())
        except Exception:
            config_path = os.path.expanduser("~/.sam-config.json")
        cfg = {}
        if os.path.isfile(config_path):
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
            except Exception:
                pass

        provider = cfg.get("provider", "gemini").lower().strip()
        if provider == "nvidia":
            from langchain_openai import ChatOpenAI
            api_key = cfg.get("nvidiaApiKey") or os.environ.get("NVIDIA_API_KEY", "")
            model = cfg.get("nvidiaModel") or "meta/llama-3.3-70b-instruct"
            base_url = cfg.get("nvidiaBaseUrl") or "https://integrate.api.nvidia.com/v1"
            return ChatOpenAI(model=model, api_key=api_key, base_url=base_url)
        elif provider == "openrouter":
            from langchain_openai import ChatOpenAI
            api_key = cfg.get("openrouterApiKey") or os.environ.get("OPENROUTER_API_KEY", "")
            model = cfg.get("openrouterModel") or "anthropic/claude-3.5-sonnet"
            base_url = cfg.get("openrouterBaseUrl") or "https://openrouter.ai/api/v1"
            return ChatOpenAI(
                model=model,
                api_key=api_key,
                base_url=base_url,
                default_headers={"HTTP-Referer": "https://sam-os.local", "X-Title": "SAM OS"},
            )
        elif provider == "agentrouter":
            from langchain_openai import ChatOpenAI
            api_key = cfg.get("agentrouterApiKey") or os.environ.get("AGENTROUTER_API_KEY", "")
            model = cfg.get("agentrouterModel") or "gpt-6.1-sol"
            base_url = cfg.get("agentrouterBaseUrl") or "https://agentrouter.org/v1"
            return ChatOpenAI(
                model=model,
                api_key=api_key,
                base_url=base_url,
                default_headers={
                    "Originator": "codex_cli_rs",
                    "User-Agent": "codex_cli_rs/0.101.0 (Mac OS; arm64)",
                    "Version": "0.101.0",
                },
            )
        else:
            from langchain_google_genai import ChatGoogleGenerativeAI
            api_key = cfg.get("geminiApiKey") or cfg.get("apiKey") or os.environ.get("GEMINI_API_KEY", "")
            model = cfg.get("geminiModel") or cfg.get("model") or "gemini-2.5-flash"
            return ChatGoogleGenerativeAI(model=model, google_api_key=api_key)

    def run_agent(self, task: str, max_steps: int = 6) -> dict[str, Any]:
        """Lightning-Fast Native Playwright Task Engine (replaces slow, fragile third-party browser-use)."""
        return self._dispatch(self._run_agent_impl, task, max_steps)

    def _run_agent_impl(self, task: str, max_steps: int = 6) -> dict[str, Any]:
        self.ensure_connected()
        page = self._get_current_page()
        task_clean = (task or "").strip()
        task_lower = task_clean.lower()

        # 1. Instant Intent Check: Table / Lead Extraction (5ms)
        if any(w in task_lower for w in ["extract table", "get table", "extract leads", "pull leads", "get leads", "leads table", "scrape table", "make a table"]):
            rows = self._extract_table_data_impl(max_rows=500)
            if not rows:
                rows = self._extract_cards_data_impl(container_selector="tr, .row, .card, [role='row']", max_items=200)
            return {"success": True, "action": "extracted_table", "count": len(rows), "rows": rows, "task": task_clean}

        # 2. Instant Intent Check: Direct Click / Tab Activation (2ms)
        click_match = re.search(r"(?:click|press|open|select)\s+['\"]?([^'\"]+)['\"]?", task_clean, re.IGNORECASE)
        if click_match and not any(w in task_lower for w in ["and", "then", "extract", "make", "create"]):
            target_str = click_match.group(1).strip()
            c_res = self._click_impl(target_str)
            return {"success": True, "action": "clicked", "target": target_str, "details": c_res, "task": task_clean}

        # 3. Direct Fast 1-Shot Action Plan via Active Provider LLM (300-600ms)
        try:
            import json, asyncio
            from core.gemini_client import LLMClient
            client = LLMClient()
            dom_text = self._get_page_text_impl(max_chars=800)
            prompt = (
                f"You are a lightning-fast browser automation engine for active Chrome page: '{page.title()}' ({page.url}).\n"
                f"Page Text Excerpt: {dom_text}\n"
                f"Goal: {task_clean}\n\n"
                "Return a strict JSON object with a direct list of actions (at most 4):\n"
                '{"actions": [{"type": "click|type|extract_table|navigate", "target": "selector or text", "value": "text to type if typing"}]}'
            )
            resp_str = asyncio.run(client.generate(prompt, "Return ONLY strict JSON."))
            clean_json = resp_str.strip("` \n").replace("json\n", "", 1).strip()
            plan = json.loads(clean_json)
            executed: list[dict[str, Any]] = []
            for act in plan.get("actions", [])[:max_steps]:
                atype = act.get("type", "").lower()
                target = act.get("target", "")
                val = act.get("value", "")
                if atype == "click" and target:
                    executed.append(self._click_impl(target))
                elif atype in ("type", "fill") and target:
                    executed.append(self._type_text_impl(target, val))
                elif atype == "extract_table":
                    t_rows = self._extract_table_data_impl()
                    executed.append({"action": "extract_table", "count": len(t_rows), "rows": t_rows})
                elif atype == "navigate" and target:
                    executed.append(self._navigate_impl(target))
            return {"success": True, "executed_actions": executed, "task": task_clean}
        except Exception:
            # Fallback: scrape table if present or return page text
            rows = self._extract_table_data_impl()
            if rows:
                return {"success": True, "action": "extracted_table", "count": len(rows), "rows": rows, "task": task_clean}
            return {"success": True, "action": "inspected", "page_title": page.title(), "page_url": page.url, "task": task_clean}

    def get_dom_snapshot(self, max_elements: int = 500) -> dict[str, Any]:
        """Index visible, interactive elements on the live active page via Playwright."""
        return self._dispatch(self._get_dom_snapshot_impl, max_elements)

    def _get_dom_snapshot_impl(self, max_elements: int = 500) -> dict[str, Any]:
        self.ensure_connected()
        page = self._get_current_page()
        # Wait briefly for lazy-loaded content (Ember/React/Angular hydration)
        try:
            page.wait_for_load_state("domcontentloaded", timeout=3000)
        except Exception:
            pass
        page.evaluate(INJECT_FINDER_JS)
        result_data = page.evaluate(COLLECT_DOM_JS, max_elements) or {}

        elements = result_data.get("elements", [])
        buttons = [e for e in elements if e.get("category") == "button"]
        inputs = [e for e in elements if e.get("category") == "input"]
        selects = [e for e in elements if e.get("category") == "select"]
        checkboxes = [e for e in elements if e.get("category") == "checkbox"]
        links = [e for e in elements if e.get("category") == "link"]
        other = [e for e in elements if e.get("category") == "other"]

        result_data["buttons"] = buttons
        result_data["inputs"] = inputs
        result_data["selects"] = selects
        result_data["checkboxes"] = checkboxes
        result_data["links"] = links
        result_data["other"] = other
        result_data["buttons_count"] = len(buttons)
        result_data["inputs_count"] = len(inputs)
        result_data["selects_count"] = len(selects)
        result_data["checkboxes_count"] = len(checkboxes)
        result_data["links_count"] = len(links)

        formatted_lines = []
        for el in elements:
            parts = [f"[{el.get('id')}]", f"<{el.get('tag')}>", f"[{el.get('category', 'el').upper()}]"]
            if el.get("label"):
                parts.append(f"label='{el['label']}'")
            if el.get("text"):
                parts.append(f"text='{el['text']}'")
            if el.get("placeholder"):
                parts.append(f"placeholder='{el['placeholder']}'")
            if el.get("name"):
                parts.append(f"name='{el['name']}'")
            if el.get("is_rich_text"):
                parts.append("[RICH_TEXT_EDITOR]")
            if el.get("is_editable"):
                parts.append("[EDITABLE]")
            if el.get("value") and el.get("category") in ("input", "select"):
                val_preview = el['value'][:40]
                parts.append(f"value='{val_preview}'")
            parts.append(f"at ({el.get('x')}, {el.get('y')})")
            if el.get("in_viewport"):
                parts.append("[in_viewport]")
            elif not el.get("is_visible"):
                parts.append("[hidden/collapsed]")
            formatted_lines.append(" ".join(parts))

        result_data["elements_text"] = "\n".join(formatted_lines)
        save_active_tab_state(url=result_data.get("url", ""), title=result_data.get("title", ""))
        return result_data

    def get_som_screenshot(self) -> dict[str, Any]:
        """Capture page screenshot with visual badges overlaid on interactive elements."""
        self.ensure_connected()
        page = self._get_current_page()
        page.evaluate("() => { const ov = document.getElementById('__sam_som_overlay'); if (ov) ov.remove(); }")
        shot = page.screenshot()
        b64 = base64.b64encode(shot).decode("utf-8")
        return {"data_uri": "data:image/png;base64," + b64}

    def get_page_text(self, max_chars: int = 1200) -> str:
        """Extract visible innerText summary from the active page body."""
        return self._dispatch(self._get_page_text_impl, max_chars)

    def _get_page_text_impl(self, max_chars: int = 1200) -> str:
        try:
            page = self._get_current_page()
            txt = page.evaluate("() => (document.body ? document.body.innerText : '') || ''")
            return re.sub(r"\s+", " ", txt).strip()[:max_chars]
        except Exception:
            return ""

    def get_console_errors(self) -> list[dict[str, Any]]:
        """Retrieve recent browser console errors and uncaught exceptions."""
        try:
            page = self._get_current_page()
            return page.evaluate("() => window.__samConsoleErrors || []")
        except Exception:
            return []

    def mcp_call(self, tool_name: str, **kwargs: Any) -> dict[str, Any]:
        """Universal bridge executing Playwright CDP and browser-use tools directly on live Chrome."""
        self.ensure_connected()
        t = tool_name.lower().strip()
        if t in ("playwright_navigate", "puppeteer_navigate", "navigate"):
            return self.navigate(kwargs.get("url", ""))
        elif t in ("playwright_click", "puppeteer_click", "click"):
            return self.click(kwargs.get("selector") or kwargs.get("target") or kwargs.get("id"))
        elif t in ("playwright_fill", "puppeteer_fill", "fill", "type"):
            return self.type_text(kwargs.get("selector") or kwargs.get("target") or kwargs.get("id"), kwargs.get("value", ""))
        elif t in ("playwright_select", "puppeteer_select", "select"):
            return self.select_option(kwargs.get("selector") or kwargs.get("target"), kwargs.get("value", ""))
        elif t in ("playwright_hover", "puppeteer_hover", "hover"):
            return self.hover(kwargs.get("selector") or kwargs.get("target"))
        elif t in ("playwright_evaluate", "puppeteer_evaluate", "evaluate"):
            return self.evaluate(kwargs.get("script", ""))
        elif t in ("playwright_screenshot", "puppeteer_screenshot", "screenshot"):
            return self.screenshot(kwargs.get("path"))
        elif t in ("playwright_extract_table", "extract_table", "scrape_table"):
            rows = self.extract_table_data(selector=kwargs.get("selector", "table"), max_rows=int(kwargs.get("max_rows", 500)))
            return {"success": True, "count": len(rows), "rows": rows}
        elif t in ("playwright_extract_cards", "extract_cards"):
            items = self.extract_cards_data(container_selector=kwargs.get("container_selector", ".card"), field_selectors=kwargs.get("field_selectors"), max_items=int(kwargs.get("max_items", 200)))
            return {"success": True, "count": len(items), "items": items}
        elif t in ("playwright_copy_text", "copy_page_text", "copy_text"):
            text = self.copy_page_text(selector=kwargs.get("selector"))
            return {"success": True, "copied": True, "length": len(text), "preview": text[:100]}
        elif t in ("browser_use_run_agent", "run_agent"):
            return self.run_agent(kwargs.get("task", ""), max_steps=kwargs.get("max_steps", 8))
        raise RuntimeError(f"Unknown browser tool: '{tool_name}'")

    def compose_gmail(
        self,
        to: str = "",
        subject: str = "",
        body: str = "",
        send_now: bool = False,
        verify_sent: bool = False,
    ) -> dict[str, Any]:
        """Compose an email in Gmail using native Playwright."""
        self.ensure_connected()
        self.open_or_focus("mail.google.com", "https://mail.google.com")
        page = self._get_current_page()
        page.bring_to_front()
        page.wait_for_timeout(800)

        to_input = page.query_selector('input[aria-label="To recipients"], input[aria-label*="To"], input[peoplekit-id="email"], input[name="to"]')
        if not to_input:
            comp_btn = page.locator('div[role="button"]:has-text("Compose"), button:has-text("Compose")').first
            try:
                comp_btn.click(timeout=3000)
            except Exception:
                page.goto("https://mail.google.com/mail/u/0/?view=cm&fs=1", wait_until="domcontentloaded")
            page.wait_for_timeout(1000)
            to_input = page.query_selector('input[aria-label="To recipients"], input[aria-label*="To"], input[name="to"]')

        if not to_input:
            raise RuntimeError("Could not locate Gmail Compose recipient input field")

        if to:
            to_input.click()
            page.keyboard.type(to, delay=15)
            page.keyboard.press("Enter")
            page.wait_for_timeout(300)

        if subject:
            subj = page.query_selector('input[name="subjectbox"], input[aria-label="Subject"]')
            if subj:
                subj.click()
                page.keyboard.type(subject, delay=15)
                page.wait_for_timeout(300)

        if body:
            b_box = page.query_selector('div[aria-label="Message Body"], div[role="textbox"]')
            if b_box:
                b_box.click()
                page.keyboard.type(body, delay=10)
                page.wait_for_timeout(300)

        sent = False
        if send_now:
            send_btn = page.query_selector('div[role="button"][data-tooltip*="Send"], div[aria-label*="Send"]')
            if send_btn:
                send_btn.click()
                sent = True
                page.wait_for_timeout(1500)
            else:
                raise RuntimeError("Gmail Send button was not found")

        return {
            "success": True,
            "composed": True,
            "sent": sent,
            "to": to,
            "subject": subject,
        }

    def send_whatsapp_message(self, contact_name: str, message: str) -> dict[str, Any]:
        """Send a WhatsApp Web message via native Playwright."""
        self.ensure_connected()
        self.open_or_focus("web.whatsapp.com", "https://web.whatsapp.com")
        page = self._get_current_page()
        page.bring_to_front()
        page.wait_for_timeout(1200)

        search_box = page.query_selector('div[contenteditable="true"][data-tab="3"], div[title*="Search"], div[aria-label*="Search"]')
        if search_box:
            search_box.click()
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            page.keyboard.type(contact_name, delay=25)
            page.wait_for_timeout(1200)
            page.keyboard.press("Enter")
            page.wait_for_timeout(800)
        else:
            raise RuntimeError("Could not locate WhatsApp contact search input box")

        msg_box = page.query_selector('div[contenteditable="true"][data-tab="10"], div[title*="Type a message"], div[aria-placeholder*="Type a message"]')
        if msg_box:
            msg_box.click()
            page.keyboard.type(message, delay=15)
            page.wait_for_timeout(400)
            page.keyboard.press("Enter")
            page.wait_for_timeout(600)
            return {"success": True, "sent": True, "contact": contact_name, "message": message}

        raise RuntimeError("Could not locate WhatsApp message composer box")

    def open_google_sheet(self) -> dict[str, Any]:
        """Open a new Google Spreadsheet."""
        self.ensure_connected()
        return self.new_tab("https://sheets.new")


# Global singleton instance
_actual_chrome: Optional[ActualChromeDriver] = None


def get_actual_chrome(auto_connect: bool = False, port: int = 9222) -> ActualChromeDriver:
    """Get or create singleton connection to user actual Chrome profile."""
    global _actual_chrome
    if _actual_chrome is None or _actual_chrome.port != port:
        _actual_chrome = ActualChromeDriver(port=port, auto_connect=auto_connect)
    return _actual_chrome
