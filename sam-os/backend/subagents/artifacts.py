from __future__ import annotations

import json
import mimetypes
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.workspace import get_sam_workspace_dir
from subagents.models import ArtifactRecord, normalize_handle


def _infer_artifact_kind(mime: str, suffix: str) -> str:
    m = (mime or "").lower()
    s = (suffix or "").lower()
    if m.startswith("video/") or s in (".mp4", ".mov", ".mkv", ".webm", ".avi"):
        return "video"
    if m.startswith("image/") or s in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        return "image"
    if m.startswith("audio/") or s in (".mp3", ".wav", ".aac", ".m4a", ".ogg", ".flac"):
        return "audio"
    if s in (".csv", ".xlsx", ".xlsm", ".json", ".parquet", ".tsv", ".sql"):
        return "data"
    if s in (".pdf", ".docx", ".pptx", ".md", ".txt", ".srt", ".vtt"):
        return "document"
    return "text"


def _probe_media_meta(file_path: Path, kind: str) -> Dict[str, Any]:
    """Extract duration/resolution/fps metadata with ffprobe when available."""
    if kind not in ("video", "audio", "image"):
        return {}
    from core.platform_utils import resolve_tool_binary, subprocess_kwargs

    ffprobe_bin = resolve_tool_binary("ffprobe")
    if not ffprobe_bin:
        return {}
    try:
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(file_path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            **subprocess_kwargs(),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        data = json.loads(proc.stdout)
        fmt = data.get("format") or {}
        streams = data.get("streams") or []
        meta: Dict[str, Any] = {}
        if fmt.get("duration"):
            try:
                meta["duration_sec"] = round(float(fmt["duration"]), 2)
            except (TypeError, ValueError):
                pass
        for st in streams:
            if st.get("codec_type") == "video":
                if st.get("width") and st.get("height"):
                    meta["resolution"] = f"{st['width']}x{st['height']}"
                    meta["width"] = int(st["width"])
                    meta["height"] = int(st["height"])
                r_fps = str(st.get("r_frame_rate") or "")
                if "/" in r_fps:
                    num, den = r_fps.split("/", 1)
                    try:
                        if float(den) > 0:
                            meta["fps"] = round(float(num) / float(den), 2)
                    except (TypeError, ValueError):
                        pass
                break
        return meta
    except Exception:
        return {}


def resolve_project_workspace_root(project_id: Optional[str] = None, chat_id: Optional[str] = None) -> Path:
    """
    Resolve shared collaboration folder:
    - Team Room: ~/sam_workspace/teams/<project_id>/
    - Main Chat auto-session: ~/sam_workspace/sessions/<chat_id>/
    """
    if project_id and str(project_id).strip():
        clean_pid = normalize_handle(project_id)
        root = get_sam_workspace_dir("teams") / clean_pid
    else:
        cid = str(chat_id or "").strip()
        if not cid:
            try:
                from core.chat_sessions import get_active_chat_id
                cid = get_active_chat_id()
            except Exception:
                cid = "chat_default"
        clean_cid = normalize_handle(cid)
        root = get_sam_workspace_dir("sessions") / clean_cid

    for sub in ("brief", "agents", "shared"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root


def ensure_agent_project_folders(
    handle: str,
    project_id: Optional[str] = None,
    chat_id: Optional[str] = None,
) -> Dict[str, Path]:
    """Ensure private scratch (`agents/<handle>`) and publishable deliverable (`shared/<handle>`) exist."""
    clean_h = normalize_handle(handle)
    ws_root = resolve_project_workspace_root(project_id=project_id, chat_id=chat_id)
    agent_personal = get_sam_workspace_dir("subagents") / clean_h
    agent_scratch = ws_root / "agents" / clean_h
    agent_shared = ws_root / "shared" / clean_h
    for d in (agent_personal, agent_scratch, agent_shared):
        d.mkdir(parents=True, exist_ok=True)
    return {
        "project_root": ws_root,
        "brief_dir": ws_root / "brief",
        "shared_root": ws_root / "shared",
        "shared_dir": agent_shared,
        "scratch_dir": agent_scratch,
        "personal_dir": agent_personal,
    }


def resolve_allowed_roots(
    handle: str,
    workspace_dir: str = "",
    project_id: Optional[str] = None,
    chat_id: Optional[str] = None,
    extra_input_files: Optional[List[str]] = None,
) -> Dict[str, List[Path]]:
    """Compute enforceable read roots and write roots for a scoped subagent."""
    dirs = ensure_agent_project_folders(handle, project_id=project_id, chat_id=chat_id)
    personal = Path(workspace_dir).expanduser().resolve() if workspace_dir else dirs["personal_dir"].resolve()
    personal.mkdir(parents=True, exist_ok=True)

    write_roots = [
        personal,
        dirs["scratch_dir"].resolve(),
        dirs["shared_dir"].resolve(),
        Path("/tmp").resolve(),
    ]
    read_roots = [
        *write_roots,
        dirs["shared_root"].resolve(),
        dirs["brief_dir"].resolve(),
        (Path.home() / ".sam" / "media_cache").resolve(),
    ]
    for raw_p in extra_input_files or []:
        p = Path(str(raw_p or "").strip()).expanduser()
        try:
            parent = p.resolve() if p.is_dir() else p.resolve().parent
            if parent not in read_roots:
                read_roots.append(parent)
        except Exception:
            pass

    return {"read": read_roots, "write": write_roots}


def publish_artifact(
    producer: str,
    file_path: str,
    summary: str = "",
    project_id: Optional[str] = None,
    chat_id: Optional[str] = None,
    copy_if_outside_shared: bool = True,
    extra_meta: Optional[Dict[str, Any]] = None,
) -> ArtifactRecord:
    """
    Publish a file as a typed Artifact inside shared/<producer>/ so downstream agents and UI
    have verified paths, MIME types, sizes, and media dimensions.
    """
    src = Path(str(file_path or "").strip()).expanduser().resolve()
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f"Artifact file does not exist: {src}")

    dirs = ensure_agent_project_folders(producer, project_id=project_id, chat_id=chat_id)
    shared_dir = dirs["shared_dir"].resolve()
    target = src
    if copy_if_outside_shared and not str(src).startswith(str(shared_dir)):
        dst = shared_dir / src.name
        if dst.exists() and dst.resolve() != src:
            dst = shared_dir / f"{src.stem}_{uuid.uuid4().hex[:6]}{src.suffix}"
        shutil.copy2(src, dst)
        target = dst.resolve()

    mime, _ = mimetypes.guess_type(str(target))
    mime_str = mime or "application/octet-stream"
    kind = _infer_artifact_kind(mime_str, target.suffix)
    meta = _probe_media_meta(target, kind)
    if extra_meta:
        meta.update(extra_meta)

    return ArtifactRecord(
        artifact_id=f"art_{uuid.uuid4().hex[:8]}",
        kind=kind,  # type: ignore[arg-type]
        path=str(target),
        filename=target.name,
        mime=mime_str,
        size_bytes=target.stat().st_size,
        meta=meta,
        producer=normalize_handle(producer),
        summary=str(summary or target.name).strip(),
        project_id=str(project_id or "").strip(),
    )
