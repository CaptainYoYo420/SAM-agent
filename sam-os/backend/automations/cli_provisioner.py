from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


def sam_bin_dir() -> Path:
    d = Path.home() / ".sam" / "bin"
    d.mkdir(parents=True, exist_ok=True)
    return d


def tool_envs_root() -> Path:
    d = Path.home() / ".sam" / "tool_envs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def clean_env_group(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", str(raw or "default").strip().lower()).strip("_-")
    return cleaned or "default"


def resolve_tool_env_dir(group: str = "default", env_dir: str = "") -> Path:
    if env_dir and str(env_dir).strip():
        d = Path(str(env_dir).strip()).expanduser().resolve()
    else:
        d = tool_envs_root() / clean_env_group(group)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _venv_bin_subdir() -> str:
    return "Scripts" if sys.platform == "win32" else "bin"


def _venv_python_name() -> str:
    return "python.exe" if sys.platform == "win32" else "python"


def build_isolated_env(env_dir: str = "", group: str = "") -> Dict[str, str]:
    """Construct environment mapping prepending ~/.sam/bin and isolated tool_env bin directories."""
    env = dict(os.environ)
    path_parts: List[str] = [str(sam_bin_dir())]
    if env_dir or group:
        ed = resolve_tool_env_dir(group=group, env_dir=env_dir)
        for sub in (f".venv/{_venv_bin_subdir()}", "bin", "Scripts", "npm/node_modules/.bin"):
            cand = ed / sub
            if cand.exists():
                path_parts.append(str(cand))
    existing_path = env.get("PATH", "")
    if existing_path:
        path_parts.append(existing_path)
    env["PATH"] = os.pathsep.join(path_parts)
    if env_dir or group:
        env["SAM_TOOL_ENV_DIR"] = str(resolve_tool_env_dir(group=group, env_dir=env_dir))
    return env


def get_python_for_env(env_dir: str = "", group: str = "") -> str:
    """Return isolated venv python executable if present, otherwise a real host python interpreter."""
    if env_dir or group:
        ed = resolve_tool_env_dir(group=group, env_dir=env_dir)
        venv_py = ed / ".venv" / _venv_bin_subdir() / _venv_python_name()
        if venv_py.exists():
            return str(venv_py)
    from core.platform_utils import find_python_interpreter
    return find_python_interpreter() or ("python" if sys.platform == "win32" else "python3")


def resolve_binary_in_env(binary: str, env_dir: str = "", group: str = "") -> Optional[str]:
    env = build_isolated_env(env_dir=env_dir, group=group)
    clean = str(binary or "").strip()
    if sys.platform == "win32" and clean and not clean.lower().endswith((".exe", ".cmd", ".bat")):
        found = shutil.which(f"{clean}.exe", path=env.get("PATH")) or shutil.which(clean, path=env.get("PATH"))
    else:
        found = shutil.which(clean, path=env.get("PATH"))
    return found


def ensure_python_venv(env_dir: Path, timeout_sec: int = 180) -> Path:
    from core.platform_utils import find_python_interpreter, subprocess_kwargs

    venv_dir = env_dir / ".venv"
    venv_py = venv_dir / _venv_bin_subdir() / _venv_python_name()
    if venv_py.exists():
        return venv_py
    base_py = find_python_interpreter()
    if not base_py:
        raise RuntimeError(
            "Cannot create an isolated Python tool environment because no host Python interpreter was found on PATH. "
            "Install Python 3.11+ or install the CLI binary directly."
        )
    proc = subprocess.run(
        [base_py, "-m", "venv", str(venv_dir)],
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        **subprocess_kwargs(),
    )
    if proc.returncode != 0 or not venv_py.exists():
        raise RuntimeError(f"Failed creating isolated venv at {venv_dir}: {proc.stderr.strip() or proc.stdout.strip()}")
    return venv_py


def inspect_cli_help(binary: str, env_dir: str = "", group: str = "", subcommand: str = "") -> Dict[str, Any]:
    """Safely capture `<binary> [subcommand] --help` using shell=False in isolated PATH."""
    resolved = resolve_binary_in_env(binary, env_dir=env_dir, group=group)
    if not resolved:
        return {"found": False, "binary": binary, "resolved_path": "", "help_text": ""}
    argv = [resolved]
    if subcommand:
        argv.extend(str(subcommand).split())
    argv.append("--help")
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=15,
            env=build_isolated_env(env_dir=env_dir, group=group),
        )
        out = (proc.stdout or proc.stderr or "").strip()
        return {
            "found": True,
            "binary": binary,
            "resolved_path": resolved,
            "help_text": out[:6000],
        }
    except Exception as e:
        return {"found": True, "binary": binary, "resolved_path": resolved, "help_text": f"(help error: {e})"}


def install_node_dependency(
    package_or_binary: str,
    kind: str = "python",
    group: str = "custom",
    timeout_sec: int = 240,
    install_cmd: str = "",
) -> Dict[str, Any]:
    """
    Install a domain dependency into isolated user-space (~/.sam/tool_envs/<group> or ~/.sam/bin)
    without needing sudo or breaking system/backend Python.
    kind: 'python' | 'npm' | 'binary_url' | 'check'
    """
    pkg = str(package_or_binary or "").strip()
    if not pkg:
        raise ValueError("Missing package_or_binary name.")
    clean_grp = clean_env_group(group)
    env_dir = resolve_tool_env_dir(group=clean_grp)
    t_out = max(30, min(600, int(timeout_sec or 240)))
    k_low = str(kind or "python").strip().lower()

    if k_low == "check":
        found = resolve_binary_in_env(pkg, env_dir=str(env_dir), group=clean_grp)
        return {
            "status": "success" if found else "missing",
            "kind": "check",
            "group": clean_grp,
            "env_dir": str(env_dir),
            "binary_path": found or "",
            "remarks": f"Binary '{pkg}' resolved at {found}." if found else f"Binary '{pkg}' is not installed in PATH or {sam_bin_dir()}.",
        }

    if k_low in ("python", "pip"):
        from core.platform_utils import subprocess_kwargs
        venv_py = ensure_python_venv(env_dir, timeout_sec=120)
        pkgs = [p.strip() for p in re.split(r"[\s,]+", pkg) if p.strip()]
        cmd = [str(venv_py), "-m", "pip", "install", "--disable-pip-version-check", *pkgs]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=t_out,
            env=build_isolated_env(env_dir=str(env_dir), group=clean_grp),
            **subprocess_kwargs(),
        )
        ok = proc.returncode == 0
        tail = "\n".join((proc.stdout or proc.stderr or "").strip().splitlines()[-15:])
        return {
            "status": "success" if ok else "failed",
            "kind": "python",
            "group": clean_grp,
            "env_dir": str(env_dir),
            "python_bin": str(venv_py),
            "packages": pkgs,
            "remarks": f"Installed {', '.join(pkgs)} into isolated venv ({env_dir / '.venv'})." if ok else f"pip install failed: {tail}",
            "output": tail,
        }

    if k_low in ("npm", "node"):
        from core.platform_utils import subprocess_kwargs
        npm_bin = shutil.which("npm.cmd" if sys.platform == "win32" else "npm") or shutil.which("npm")
        if not npm_bin:
            return {"status": "failed", "kind": "npm", "group": clean_grp, "env_dir": str(env_dir), "remarks": "npm is not installed on this system."}
        npm_dir = env_dir / "npm"
        npm_dir.mkdir(parents=True, exist_ok=True)
        pkgs = [p.strip() for p in re.split(r"[\s,]+", pkg) if p.strip()]
        cmd = [npm_bin, "install", "--prefix", str(npm_dir), *pkgs]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=t_out, **subprocess_kwargs())
        ok = proc.returncode == 0
        linked: List[str] = []
        bin_folder = npm_dir / "node_modules" / ".bin"
        if ok and bin_folder.is_dir():
            for entry in bin_folder.iterdir():
                dst = sam_bin_dir() / entry.name
                if not dst.exists():
                    try:
                        if sys.platform == "win32":
                            shutil.copy2(entry, dst)
                        else:
                            dst.symlink_to(entry)
                        linked.append(entry.name)
                    except Exception:
                        pass
        tail = "\n".join((proc.stdout or proc.stderr or "").strip().splitlines()[-15:])
        return {
            "status": "success" if ok else "failed",
            "kind": "npm",
            "group": clean_grp,
            "env_dir": str(env_dir),
            "linked_bins": linked,
            "remarks": f"Installed npm packages {', '.join(pkgs)} in {npm_dir}." if ok else f"npm install failed: {tail}",
            "output": tail,
        }

    if k_low in ("user_command", "binary") and install_cmd.strip():
        lowered = install_cmd.lower()
        if "sudo " in f" {lowered}":
            return {
                "status": "failed",
                "kind": k_low,
                "group": clean_grp,
                "env_dir": str(env_dir),
                "remarks": "Blocked 'sudo' in non-interactive installer. Install into ~/.sam/bin or ~/.sam/tool_envs instead.",
            }
        env = build_isolated_env(env_dir=str(env_dir), group=clean_grp)
        env["SAM_BIN_DIR"] = str(sam_bin_dir())
        env["SAM_TOOL_ENV_DIR"] = str(env_dir)
        try:
            from automation.os_desktop_compat import default_shell_executable
        except ImportError:
            from backend.automation.os_desktop_compat import default_shell_executable
        from core.platform_utils import subprocess_kwargs
        proc = subprocess.run(
            install_cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=t_out,
            cwd=str(env_dir),
            env=env,
            executable=default_shell_executable(),
            **subprocess_kwargs(),
        )
        ok = proc.returncode == 0
        tail = "\n".join((proc.stdout or proc.stderr or "").strip().splitlines()[-15:])
        return {
            "status": "success" if ok else "failed",
            "kind": k_low,
            "group": clean_grp,
            "env_dir": str(env_dir),
            "remarks": f"User-space CLI install completed for '{pkg}'." if ok else f"Install failed: {tail}",
            "output": tail,
        }

    return {
        "status": "failed",
        "kind": k_low,
        "group": clean_grp,
        "env_dir": str(env_dir),
        "remarks": f"Unsupported dependency kind '{kind}' or missing install_cmd. Use kind='python', 'npm', 'check', or 'binary' with install_cmd.",
    }
