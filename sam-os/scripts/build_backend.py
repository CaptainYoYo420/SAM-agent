"""Cross-platform PyInstaller build helper for SAM 9.1 Python Sidecar."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


def resolve_python_executable(backend_dir: Path) -> Path:
    venv_python = (
        backend_dir / "venv" / "Scripts" / "python.exe"
        if sys.platform == "win32"
        else backend_dir / "venv" / "bin" / "python3"
    )
    if venv_python.exists():
        return venv_python
    return Path(sys.executable)


def main() -> int:
    sam_os_dir = Path(__file__).resolve().parent.parent
    backend_dir = sam_os_dir / "backend"
    spec_file = backend_dir / "sam-server.spec"
    dist_dir = backend_dir / "dist"
    work_dir = backend_dir / "build"

    if not spec_file.exists():
        print(f"[build_backend] ERROR: Spec file not found: {spec_file}", file=sys.stderr)
        return 1

    py_exe = resolve_python_executable(backend_dir)
    print(f"[build_backend] Using Python: {py_exe}")

    if dist_dir.exists():
        shutil.rmtree(dist_dir, ignore_errors=True)
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)

    cmd = [
        str(py_exe),
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        str(spec_file),
    ]
    print(f"[build_backend] Running: {' '.join(cmd)}")
    res = subprocess.run(cmd, cwd=str(backend_dir))
    if res.returncode != 0:
        return res.returncode

    exe_name = "sam-server.exe" if sys.platform == "win32" else "sam-server"
    out_exe = dist_dir / "sam-server" / exe_name
    if not out_exe.exists():
        print(f"[build_backend] ERROR: Expected frozen binary missing: {out_exe}", file=sys.stderr)
        return 1

    print(f"[build_backend] Built frozen sidecar: {out_exe} ({out_exe.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
