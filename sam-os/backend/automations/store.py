from __future__ import annotations

import csv
import io
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from automations.models import SamscriptWorkflow, normalize_var_name

_SEEDED_AUTOMATION_DIRS: set[str] = set()


def get_sam_app_home() -> Optional[Path]:
    from core.platform_utils import get_sam_app_home as _get_app_home
    return _get_app_home()


def get_sam_config_path() -> Path:
    from core.platform_utils import get_sam_config_path as _get_cfg_path
    return _get_cfg_path()


def get_samtools_extension_dir() -> Path:
    for env_name in ("SAM_EXTENSION_DIR", "SAM_SAMTOOLS_EXT_DIR"):
        env_dir = os.environ.get(env_name, "").strip()
        if env_dir:
            p = Path(env_dir).expanduser()
            if p.exists():
                return p

    # Bundled resource locations (electron extraResources, exported app bundle, dev repo)
    import sys
    here = Path(__file__).resolve()
    exe_dir = Path(sys.executable).resolve().parent
    meipass = getattr(sys, "_MEIPASS", None)
    candidates = [
        here.parents[2] / "resources" / "samtools-extension",
        here.parents[1] / "samtools-extension",
        exe_dir.parent.parent / "samtools-extension",
        exe_dir.parent / "samtools-extension",
        Path(meipass) / "samtools-extension" if meipass else None,
        Path.cwd() / "samtools-extension",
        Path.cwd() / "resources" / "samtools-extension",
    ]
    for cand in candidates:
        if cand and cand.exists() and (cand / "manifest.json").exists():
            return cand
    return candidates[0]


def get_exports_dir() -> Path:
    env_dir = os.environ.get("SAM_EXPORTS_DIR", "").strip()
    if env_dir:
        base = Path(env_dir).expanduser()
        base.mkdir(parents=True, exist_ok=True)
        return base
    try:
        from core.workspace import get_sam_workspace_dir
        return get_sam_workspace_dir("apps")
    except ImportError:
        base = Path.home() / "sam_workspace" / "apps"
        base.mkdir(parents=True, exist_ok=True)
        return base


def _seed_bundle_into_dir(root: Path) -> None:
    bundle_raw = os.environ.get("SAM_BUNDLE_DIR", "").strip()
    if not bundle_raw:
        return
    bundle_dir = Path(bundle_raw).expanduser()
    if not bundle_dir.exists():
        return

    for sub in ("workflows", "child_workflows", "nodes", "tools", "memorybases"):
        src_sub = bundle_dir / sub
        if not src_sub.is_dir():
            continue
        dst_sub = root / ("workflows" if sub == "child_workflows" else sub)
        dst_sub.mkdir(parents=True, exist_ok=True)
        for src_item in src_sub.iterdir():
            dst_item = dst_sub / src_item.name
            if dst_item.exists():
                continue
            try:
                if src_item.is_dir():
                    shutil.copytree(src_item, dst_item)
                else:
                    shutil.copy2(src_item, dst_item)
            except Exception:
                pass

    # Seed empty-secret auth vault profile templates only if vault doesn't exist yet
    vault_dst = root / "auth_vault.json"
    vault_tpl = bundle_dir / "auth_vault_template.json"
    if not vault_dst.exists() and vault_tpl.exists():
        try:
            shutil.copy2(vault_tpl, vault_dst)
        except Exception:
            pass


def get_automations_dir() -> Path:
    app_home = get_sam_app_home()
    root = (app_home / "automations") if app_home is not None else (Path.home() / ".sam" / "automations")
    for sub in ("workflows", "nodes", "tools", "memorybases", "runs"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    root_key = str(root.resolve())
    if root_key not in _SEEDED_AUTOMATION_DIRS:
        _SEEDED_AUTOMATION_DIRS.add(root_key)
        _seed_bundle_into_dir(root)
    return root


def _workflow_path(workflow_id: str) -> Path:
    safe_id = "".join(c for c in workflow_id if c.isalnum() or c in ("_", "-"))
    return get_automations_dir() / "workflows" / f"{safe_id}.json"


def list_workflows(wf_type: Optional[str] = None) -> List[Dict[str, Any]]:
    wf_dir = get_automations_dir() / "workflows"
    items: List[Dict[str, Any]] = []
    for p in sorted(wf_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if wf_type and data.get("type") != wf_type:
                continue
            items.append(data)
        except Exception:
            continue
    return items


def get_workflow(workflow_id: str) -> Optional[SamscriptWorkflow]:
    p = _workflow_path(workflow_id)
    if not p.exists():
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    return SamscriptWorkflow(**data)


def save_workflow(workflow: SamscriptWorkflow | Dict[str, Any]) -> SamscriptWorkflow:
    wf = workflow if isinstance(workflow, SamscriptWorkflow) else SamscriptWorkflow(**workflow)
    seen_vars: set[str] = set()
    cleaned_vars = []
    for v in wf.variables:
        clean_name = normalize_var_name(v.name)
        if clean_name and clean_name not in seen_vars:
            seen_vars.add(clean_name)
            v.name = clean_name
            cleaned_vars.append(v)
    wf.variables = cleaned_vars
    now = time.time()
    if not wf.created_at:
        wf.created_at = now
    wf.updated_at = now

    p = _workflow_path(wf.id)
    p.write_text(json.dumps(wf.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8")
    return wf


def delete_workflow(workflow_id: str) -> bool:
    p = _workflow_path(workflow_id)
    if p.exists():
        p.unlink()
        return True
    return False


def generate_sample_csv(wf: SamscriptWorkflow) -> str:
    """
    Generate an example CSV containing one column per declared variable.
    Locked/initialized variables show their declared constant value as sample note.
    """
    buf = io.StringIO()
    headers = [v.name for v in wf.variables]
    if not headers:
        headers = ["input_1"]
    writer = csv.writer(buf)
    writer.writerow(headers)
    sample_row = [
        v.defaultValue if v.is_locked else f"example_{v.name}"
        for v in wf.variables
    ] or ["sample_value"]
    writer.writerow(sample_row)
    return buf.getvalue()
