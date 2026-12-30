"""Cross-platform runtime, PyInstaller frozen-app, and subprocess helpers for SAM OS."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional

_IN_PROCESS_EXEC_LOCK = threading.Lock()


def is_windows() -> bool:
    """Return True when running on Windows."""
    return sys.platform == "win32"


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller frozen binary."""
    return bool(getattr(sys, "frozen", False))


def get_sam_app_home() -> Optional[Path]:
    """Return SAM_APP_HOME directory when configured, creating it if missing."""
    raw = os.environ.get("SAM_APP_HOME", "").strip()
    if raw:
        p = Path(raw).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p
    return None


def get_sam_home_dir() -> Path:
    """Return SAM user data directory (~/.sam or $SAM_APP_HOME/.sam)."""
    app_home = get_sam_app_home()
    root = (app_home / ".sam") if app_home is not None else (Path.home() / ".sam")
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_sam_config_path() -> Path:
    """Return unified SAM config JSON path across server, LLM client, and automation store."""
    app_home = get_sam_app_home()
    if app_home is not None:
        return app_home / "sam-config.json"
    return Path.home() / ".sam-config.json"


def subprocess_kwargs(detached: bool = False) -> Dict[str, Any]:
    """Return OS-safe subprocess keyword args preventing Windows console flashes."""
    if is_windows():
        create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        if detached:
            detached_flag = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            new_group_flag = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            return {"creationflags": detached_flag | new_group_flag | create_no_window}
        return {"creationflags": create_no_window}
    if detached:
        return {"start_new_session": True}
    return {}


def resolve_tool_binary(name: str, extra_dirs: Optional[List[Path]] = None) -> Optional[str]:
    """Locate an executable binary across extra dirs, ~/.sam/bin, and system PATH."""
    clean = str(name or "").strip()
    if not clean:
        return None
    names = [clean]
    if is_windows() and not clean.lower().endswith((".exe", ".cmd", ".bat")):
        names = [f"{clean}.exe", clean]

    search_dirs: List[Path] = []
    if extra_dirs:
        search_dirs.extend(Path(d) for d in extra_dirs if d)
    env_bin_dir = os.environ.get("SAM_BIN_DIR", "").strip()
    if env_bin_dir:
        search_dirs.append(Path(env_bin_dir).expanduser())
    # Bundled binaries inside SAM install folder (resources/bin) and dev tree
    try:
        exe_dir = Path(sys.executable).resolve().parent if sys.executable else Path.cwd()
        search_dirs.extend([
            Path(__file__).resolve().parents[2] / "resources" / "bin",
            exe_dir / "bin",
            exe_dir.parent / "bin",
            exe_dir.parent.parent / "bin",
        ])
    except Exception:
        pass
    search_dirs.append(Path.home() / ".sam" / "bin")
    if get_sam_app_home() is not None:
        search_dirs.append(get_sam_home_dir() / "bin")

    for d in search_dirs:
        if not d.exists():
            continue
        for cand_name in names:
            cand = d / cand_name
            if cand.is_file() and (is_windows() or os.access(cand, os.X_OK)):
                return str(cand)

    for cand_name in names:
        hit = shutil.which(cand_name)
        if hit:
            return hit
    return None


def _is_windows_store_stub(py_path: str) -> bool:
    """Detect zero-byte WindowsApps App Execution Alias python.exe stubs."""
    if not is_windows() or not py_path:
        return False
    low = py_path.replace("/", "\\").lower()
    if "\\microsoft\\windowsapps\\" not in low:
        return False
    try:
        return Path(py_path).stat().st_size == 0
    except OSError:
        return True


def find_python_interpreter() -> Optional[str]:
    """
    Find a real Python interpreter without ever returning a frozen PyInstaller executable.
    Returns None when running frozen without a system Python installed.
    """
    if not is_frozen() and sys.executable and os.path.isfile(sys.executable):
        return sys.executable

    env_py = os.environ.get("SAM_PYTHON_BIN", "").strip()
    if env_py and os.path.isfile(env_py) and not _is_windows_store_stub(env_py):
        return env_py

    # Check adjacent venvs in dev/portable layouts
    exe_dir = Path(sys.executable).resolve().parent if sys.executable else Path.cwd()
    rel_py = ("venv", "Scripts", "python.exe") if is_windows() else ("venv", "bin", "python3")
    for base in (Path(__file__).resolve().parents[1], exe_dir, exe_dir.parent):
        cand = base.joinpath(*rel_py)
        if cand.is_file():
            return str(cand)

    candidates = ("python3", "python") if not is_windows() else ("python.exe", "python", "python3.exe")
    for cmd in candidates:
        found = shutil.which(cmd)
        if found and not _is_windows_store_stub(found):
            return found

    if is_windows():
        py_launcher = shutil.which("py")
        if py_launcher:
            try:
                proc = subprocess.run(
                    [py_launcher, "-3", "-c", "import sys; print(sys.executable)"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    **subprocess_kwargs(),
                )
                out = (proc.stdout or "").strip()
                if proc.returncode == 0 and out and os.path.isfile(out) and not _is_windows_store_stub(out):
                    return out
            except Exception:
                pass
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        for root in (Path(local_app) / "Programs" / "Python", Path(prog_files) / "Python311", Path(prog_files) / "Python312"):
            if root.is_dir():
                for py_exe in sorted(root.glob("**/python.exe"), reverse=True):
                    if py_exe.is_file():
                        return str(py_exe)
    return None


def _run_python_in_process(
    code: str,
    cwd: Optional[str] = None,
    timeout: float = 60.0,
    inject_globals: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute bundled-library Python snippet in-process safely when frozen."""
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    result_box: Dict[str, Any] = {"returncode": 0}
    env_ns: Dict[str, Any] = {"__name__": "__main__", "__builtins__": __builtins__}
    if inject_globals:
        env_ns.update(inject_globals)

    def _runner() -> None:
        with _IN_PROCESS_EXEC_LOCK:
            prev_cwd = os.getcwd()
            try:
                if cwd and os.path.isdir(cwd):
                    os.chdir(cwd)
                with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                    exec(compile(code, "<sam_tool_script>", "exec"), env_ns, env_ns)
            except SystemExit as se:
                code_val = se.code if isinstance(se.code, int) else (0 if se.code is None else 1)
                result_box["returncode"] = code_val
            except Exception:
                result_box["returncode"] = 1
                stderr_buf.write(traceback.format_exc())
            finally:
                try:
                    os.chdir(prev_cwd)
                except OSError:
                    pass

    worker = threading.Thread(target=_runner, daemon=True)
    worker.start()
    worker.join(timeout=max(1.0, float(timeout or 60.0)))
    if worker.is_alive():
        return {
            "returncode": -1,
            "stdout": stdout_buf.getvalue(),
            "stderr": (stderr_buf.getvalue() + f"\nExecution timed out after {timeout}s.").strip(),
        }
    return {
        "returncode": int(result_box["returncode"]),
        "stdout": stdout_buf.getvalue(),
        "stderr": stderr_buf.getvalue(),
    }


def run_python_snippet(
    code: str,
    cwd: Optional[str] = None,
    timeout: float = 60.0,
    env: Optional[Dict[str, str]] = None,
    prefer_in_process_when_frozen: bool = True,
    inject_globals: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Run a Python script snippet cleanly across dev and PyInstaller frozen builds.
    In frozen builds (or when no external Python exists), runs inside the frozen
    interpreter's environment so bundled packages (openpyxl, python-pptx, PIL, pypdf)
    remain available instead of spawning sam-server.exe recursively.
    """
    if is_frozen() and prefer_in_process_when_frozen:
        return _run_python_in_process(
            code=code,
            cwd=cwd,
            timeout=timeout,
            inject_globals=inject_globals,
        )

    py_bin = find_python_interpreter()
    if not py_bin:
        return _run_python_in_process(
            code=code,
            cwd=cwd,
            timeout=timeout,
            inject_globals=inject_globals,
        )

    try:
        proc = subprocess.run(
            [py_bin, "-c", code],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd if cwd and os.path.isdir(cwd) else None,
            env=env,
            **subprocess_kwargs(),
        )
        return {
            "returncode": proc.returncode,
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
        }
    except subprocess.TimeoutExpired:
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": f"Python script execution timed out after {int(timeout)} seconds.",
        }
