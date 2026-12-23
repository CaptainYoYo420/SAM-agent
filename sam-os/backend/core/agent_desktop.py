"""
Cross-platform helper for detecting, configuring, installing, and generating
system-prompt guidance for `vercel-labs/agent-desktop` (Windows / Linux / macOS).
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("agent_desktop")

_CACHE_TTL_SEC = 30.0
_cache_lock = threading.Lock()
_cached_status: Optional[Dict[str, Any]] = None
_cached_at: float = 0.0

REPO_URL = "https://github.com/vercel-labs/agent-desktop"
RELEASES_URL = "https://github.com/vercel-labs/agent-desktop/releases"

OS_PROFILES: Dict[str, Dict[str, Any]] = {
    "windows": {
        "id": "windows",
        "label": "Windows",
        "methods": [
            {"id": "npm", "label": "npm (Recommended)", "command": "npm install -g agent-desktop"},
            {"id": "npm_rebuild", "label": "npm + Rebuild Native Helper", "command": "npm install -g agent-desktop && npm rebuild -g agent-desktop"},
            {"id": "manual", "label": "GitHub Releases (.zip)", "command": RELEASES_URL},
        ],
        "prereqs": "Node.js (npm) on PATH. Uses Windows UI Automation (no extra Accessibility popup).",
        "verify_command": "agent-desktop status",
        "permissions_command": "agent-desktop permissions --guide",
        "notes": "After installing globally with npm, ensure `%APPDATA%\\npm` is in your Windows PATH.",
    },
    "linux": {
        "id": "linux",
        "label": "Linux",
        "methods": [
            {"id": "npm", "label": "npm (Recommended)", "command": "npm install -g agent-desktop"},
            {"id": "brew", "label": "Homebrew (Linuxbrew)", "command": "brew install agent-desktop"},
            {"id": "manual", "label": "GitHub Releases (.tar.gz)", "command": RELEASES_URL},
        ],
        "prereqs": "Node.js (npm) or Homebrew, plus AT-SPI2 (`libatspi2.0-0`) for desktop accessibility trees.",
        "verify_command": "agent-desktop status",
        "permissions_command": "agent-desktop permissions --guide",
        "notes": "On Ubuntu/Debian, install `libatspi2.0-0` if desktop snapshots return empty windows.",
    },
    "macos": {
        "id": "macos",
        "label": "macOS",
        "methods": [
            {"id": "brew", "label": "Homebrew (Recommended)", "command": "brew install agent-desktop"},
            {"id": "npm", "label": "npm Global", "command": "npm install -g agent-desktop"},
            {"id": "manual", "label": "GitHub Releases (.tar.gz)", "command": RELEASES_URL},
        ],
        "prereqs": "Homebrew or Node.js (npm). Grant Accessibility permission to your terminal / SAM OS.",
        "verify_command": "agent-desktop status",
        "permissions_command": "agent-desktop permissions --guide",
        "notes": "Run `agent-desktop permissions --guide` once to enable macOS Accessibility settings.",
    },
}


def detect_os_key() -> str:
    sys_name = platform.system().lower()
    if "win" in sys_name:
        return "windows"
    if "darwin" in sys_name or "mac" in sys_name:
        return "macos"
    return "linux"


def _candidate_bin_dirs() -> List[Path]:
    home = Path.home()
    dirs: List[Path] = [
        home / ".local" / "node" / "bin",
        home / ".npm-global" / "bin",
        home / ".local" / "bin",
        home / ".volta" / "bin",
        home / ".asdf" / "shims",
        home / ".mise" / "shims",
        home / ".local" / "share" / "mise" / "shims",
    ]
    # Include nvm / fnm versioned Node bins (newest first) for GUI launchers with stripped PATH
    for pattern in (
        ".nvm/versions/node/*/bin",
        ".fnm/node-versions/*/installation/bin",
        ".local/share/fnm/node-versions/*/installation/bin",
    ):
        try:
            matches = sorted(home.glob(pattern), reverse=True)
            dirs.extend(matches)
        except Exception:
            pass
    dirs.extend([
        Path("/home/linuxbrew/.linuxbrew/bin"),
        Path("/usr/local/bin"),
        Path("/opt/homebrew/bin"),
        Path("/snap/bin"),
    ])
    if os.name == "nt":
        for env_key, rel in (
            ("APPDATA", "npm"),
            ("LOCALAPPDATA", r"Programs\agent-desktop"),
            ("ProgramFiles", "nodejs"),
            ("ProgramFiles(x86)", "nodejs"),
            ("NVM_SYMLINK", ""),
        ):
            val = os.environ.get(env_key)
            if val:
                dirs.append(Path(val) / rel if rel else Path(val))
    return dirs


def _build_subprocess_env(extra_bins: Optional[List[Optional[str]]] = None) -> Dict[str, str]:
    """Ensures node/npm/agent-desktop dirs are on PATH even when launched from a GUI desktop icon."""
    env = os.environ.copy()
    existing_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    prepend: List[str] = []
    seen = set(existing_parts)
    for b in extra_bins or []:
        if b:
            parent = str(Path(b).resolve().parent)
            if parent not in seen and parent not in prepend:
                prepend.append(parent)
    for d in _candidate_bin_dirs():
        ds = str(d)
        if d.exists() and ds not in seen and ds not in prepend:
            prepend.append(ds)
    if prepend:
        env["PATH"] = os.pathsep.join(prepend + existing_parts)
    return env


def _find_binary(name: str) -> Optional[str]:
    found = shutil.which(name)
    if found:
        return found
    exts = (".cmd", ".exe", "") if os.name == "nt" else ("",)
    for d in _candidate_bin_dirs():
        for ext in exts:
            cand = d / f"{name}{ext}"
            if cand.exists() and (os.name == "nt" or os.access(cand, os.X_OK)):
                return str(cand)
    return None


def invalidate_agent_desktop_cache() -> None:
    global _cached_status, _cached_at
    with _cache_lock:
        _cached_status = None
        _cached_at = 0.0


def get_agent_desktop_status(force_refresh: bool = False) -> Dict[str, Any]:
    """Checks whether `vercel-labs/agent-desktop` CLI is installed and returns per-OS install profiles."""
    global _cached_status, _cached_at
    now = time.monotonic()
    with _cache_lock:
        if not force_refresh and _cached_status is not None and (now - _cached_at) < _CACHE_TTL_SEC:
            return dict(_cached_status)

    os_key = detect_os_key()
    binary = _find_binary("agent-desktop")
    npm_bin = _find_binary("npm")
    brew_bin = _find_binary("brew")
    node_bin = _find_binary("node")

    version = ""
    status_output = ""
    sub_env = _build_subprocess_env([binary, npm_bin, node_bin, brew_bin])
    if binary:
        try:
            proc = subprocess.run(
                [binary, "--version"],
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
                env=sub_env,
            )
            out = (proc.stdout or proc.stderr or "").strip()
            version = out.splitlines()[0].strip() if out else ""
        except Exception as e:
            logger.debug("agent-desktop --version check failed: %s", e)

        try:
            proc = subprocess.run(
                [binary, "status"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
                env=sub_env,
            )
            status_output = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()[:800]
        except Exception as e:
            status_output = f"status check error: {e}"

    if os_key == "macos" and brew_bin:
        default_cmd = "brew install agent-desktop"
    elif npm_bin:
        default_cmd = "npm install -g agent-desktop"
    elif brew_bin:
        default_cmd = "brew install agent-desktop"
    else:
        default_cmd = OS_PROFILES[os_key]["methods"][0]["command"]

    result: Dict[str, Any] = {
        "installed": bool(binary),
        "path": binary or "",
        "version": version,
        "status_output": status_output,
        "node_available": bool(node_bin),
        "npm_available": bool(npm_bin),
        "brew_available": bool(brew_bin),
        "os_platform": platform.system(),
        "os_key": os_key,
        "os_profiles": OS_PROFILES,
        "repo": REPO_URL,
        "releases_url": RELEASES_URL,
        "install_command": default_cmd,
    }

    with _cache_lock:
        _cached_status = dict(result)
        _cached_at = now

    return result


def install_agent_desktop(method: str = "auto", target_os: str = "auto") -> Dict[str, Any]:
    """
    Installs `vercel-labs/agent-desktop` according to the user's OS (windows / linux / macos)
    and chosen method (auto / npm / npm_rebuild / brew).
    Runs synchronously — invoke from a worker thread in FastAPI handlers.
    """
    detected_os = detect_os_key()
    req_os = (target_os or "auto").strip().lower()
    if req_os in ("auto", ""):
        req_os = detected_os
    if req_os not in OS_PROFILES:
        req_os = detected_os

    req_method = (method or "auto").strip().lower()
    npm_bin = _find_binary("npm")
    brew_bin = _find_binary("brew")

    # If the user selected a different OS than the host machine, return the exact command instead of running a wrong installer
    if req_os != detected_os:
        profile = OS_PROFILES[req_os]
        match = next((m for m in profile["methods"] if m["id"] == req_method), profile["methods"][0])
        return {
            "success": False,
            "method": match["id"],
            "target_os": req_os,
            "command_only": True,
            "command": match["command"],
            "error": (
                f"Current machine is {OS_PROFILES[detected_os]['label']}. "
                f"To install on {profile['label']}, run: {match['command']}"
            ),
            "output": "",
            "status": get_agent_desktop_status(force_refresh=False),
        }

    chosen_method = ""
    cmd: List[str] = []

    if req_method == "manual":
        return {
            "success": False,
            "method": "manual",
            "target_os": req_os,
            "command_only": True,
            "command": RELEASES_URL,
            "error": f"Download the {OS_PROFILES[req_os]['label']} binary from {RELEASES_URL} and place it on your PATH.",
            "output": "",
            "status": get_agent_desktop_status(force_refresh=False),
        }

    if req_method == "auto":
        if req_os == "macos" and brew_bin:
            chosen_method = "brew"
            cmd = [brew_bin, "install", "agent-desktop"]
        elif npm_bin:
            chosen_method = "npm"
            cmd = [npm_bin, "install", "-g", "agent-desktop"]
        elif brew_bin and req_os in ("linux", "macos"):
            chosen_method = "brew"
            cmd = [brew_bin, "install", "agent-desktop"]
    elif req_method in ("npm", "npm_rebuild") and npm_bin:
        chosen_method = req_method
        cmd = [npm_bin, "install", "-g", "agent-desktop"]
    elif req_method == "brew" and brew_bin and req_os in ("linux", "macos"):
        chosen_method = "brew"
        cmd = [brew_bin, "install", "agent-desktop"]

    if not cmd:
        profile = OS_PROFILES[req_os]
        return {
            "success": False,
            "method": req_method,
            "target_os": req_os,
            "error": (
                f"Required package manager not found on {profile['label']}. "
                f"{profile['prereqs']} Or download from {RELEASES_URL}."
            ),
            "output": "",
            "status": get_agent_desktop_status(force_refresh=True),
        }

    logger.info("Installing agent-desktop (os=%s, method=%s): %s", req_os, chosen_method, " ".join(cmd))
    sub_env = _build_subprocess_env([cmd[0], npm_bin, _find_binary("node"), brew_bin])
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
            env=sub_env,
            shell=(os.name == "nt" and str(cmd[0]).lower().endswith(".cmd")),
        )
        combined = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()
        invalidate_agent_desktop_cache()
        status = get_agent_desktop_status(force_refresh=True)
        success = proc.returncode == 0 and bool(status.get("installed"))

        # Run npm rebuild when explicitly requested or when postinstall didn't link the native binary
        if chosen_method in ("npm", "npm_rebuild") and npm_bin and proc.returncode == 0 and (
            chosen_method == "npm_rebuild" or not status.get("installed")
        ):
            rb = subprocess.run(
                [npm_bin, "rebuild", "-g", "agent-desktop"],
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
                env=sub_env,
                shell=(os.name == "nt" and str(npm_bin).lower().endswith(".cmd")),
            )
            combined += "\n" + ((rb.stdout or "") + ("\n" + rb.stderr if rb.stderr else "")).strip()
            invalidate_agent_desktop_cache()
            status = get_agent_desktop_status(force_refresh=True)
            success = bool(status.get("installed"))

        return {
            "success": success,
            "method": chosen_method,
            "target_os": req_os,
            "returncode": proc.returncode,
            "output": combined[-4000:],
            "error": "" if success else (combined[-600:] or f"Exit code {proc.returncode}"),
            "status": status,
        }
    except subprocess.TimeoutExpired:
        invalidate_agent_desktop_cache()
        return {
            "success": False,
            "method": chosen_method,
            "target_os": req_os,
            "error": "Installation timed out after 180 seconds.",
            "output": "",
            "status": get_agent_desktop_status(force_refresh=True),
        }
    except Exception as e:
        invalidate_agent_desktop_cache()
        return {
            "success": False,
            "method": chosen_method,
            "target_os": req_os,
            "error": str(e),
            "output": "",
            "status": get_agent_desktop_status(force_refresh=True),
        }


def get_agent_desktop_prompt_section(status: Optional[Dict[str, Any]] = None) -> str:
    """
    Returns system-prompt guidance telling SAM to operate desktop apps using
    `vercel-labs/agent-desktop`, or to ask Dev to install it if missing.
    """
    st = status if isinstance(status, dict) else get_agent_desktop_status()
    os_key = str(st.get("os_key") or detect_os_key())
    os_label = OS_PROFILES.get(os_key, OS_PROFILES["linux"])["label"]
    install_cmd = st.get("install_command") or "npm install -g agent-desktop"

    if st.get("installed"):
        ver = f" ({st.get('version')})" if st.get("version") else ""
        bin_path = st.get("path") or "agent-desktop"
        return (
            f"# COMPUTER USE (`vercel-labs/agent-desktop` — INSTALLED on {os_label})\n"
            f"- `agent-desktop`{ver} is installed at `{bin_path}`.\n"
            "- Whenever you need to inspect or operate native desktop applications (menus, dialogs, system windows, non-browser GUIs), **use `agent-desktop` via `terminal_command`** (preferring its OS accessibility-tree refs over fragile coordinate clicking):\n"
            "  1. `agent-desktop list-windows` — list active windows/apps.\n"
            "  2. `agent-desktop snapshot --app \"<App>\" -i` — capture interactive UI element refs (e.g. `@s123:e8`).\n"
            "  3. `agent-desktop click @<snapshot>:<ref>` / `agent-desktop type \"<text>\"` / `agent-desktop press <key-combo>` / `agent-desktop scroll @<ref> down 300`.\n"
            "  4. Re-run `snapshot` to verify state changes. If accessibility permissions are missing, run `agent-desktop permissions --guide`."
        )
    return (
        f"# COMPUTER USE (`vercel-labs/agent-desktop` — NOT INSTALLED on {os_label})\n"
        f"- To operate native desktop applications reliably on {os_label}, SAM uses `vercel-labs/agent-desktop` ({REPO_URL}), which is **NOT currently installed**.\n"
        f"- Whenever a task requires operating a native desktop app GUI (beyond SamTools browser tools or simple CLI commands), **ask Dev to install `vercel-labs/agent-desktop` in Developer Laboratory → Configuration → Computer Use (`agent-desktop`)** by choosing {os_label} (or running `{install_cmd}`). Do NOT silently guess fragile pixel clicks when `agent-desktop` is missing."
    )
