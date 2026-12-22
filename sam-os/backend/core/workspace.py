from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


def get_sam_workspace_dir(subdir: Optional[str] = None) -> Path:
    """Return SAM's main build/project workspace directory (~/sam_workspace) and ensure it exists."""
    env_dir = os.environ.get("SAM_WORKSPACE_DIR", "").strip()
    base = Path(env_dir).expanduser() if env_dir else (Path.home() / "sam_workspace")
    base.mkdir(parents=True, exist_ok=True)
    if subdir:
        clean_sub = str(subdir).strip().lstrip("/\\")
        if clean_sub:
            target = base / clean_sub
            target.mkdir(parents=True, exist_ok=True)
            return target
    return base


def resolve_workspace_output_path(
    folder_or_path: Optional[str] = None,
    file_name: Optional[str] = None,
    default_name: Optional[str] = None,
) -> str:
    """Resolve output paths so generated files (PDF, Excel, PPTX, apps, web) land in ~/sam_workspace by default."""
    ws = get_sam_workspace_dir()
    p1 = (folder_or_path or "").strip().strip("'\"")
    p2 = (file_name or "").strip().strip("'\"")

    if p1 and p2:
        if p1 in (".", "sam_workspace", "SAM_workspace"):
            combined = ws / p2
        else:
            base = Path(p1).expanduser()
            combined = base / p2 if base.is_absolute() else (ws / base / p2)
        return str(combined.resolve())

    single = p1 or p2
    if not single:
        return str((ws / (default_name or "output")).resolve())

    expanded = Path(single).expanduser()
    if expanded.is_absolute():
        return str(expanded.resolve())

    # Strip leading "sam_workspace/" if caller passed relative workspace prefix
    parts = expanded.parts
    if parts and parts[0].lower() == "sam_workspace":
        rel = Path(*parts[1:]) if len(parts) > 1 else Path(default_name or "output")
        return str((ws / rel).resolve())

    return str((ws / expanded).resolve())
