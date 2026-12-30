from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("automation.media_inspector")

_INLINE_BYTES_LIMIT = 20 * 1024 * 1024  # 20 MB inline limit for Gemini File API switchover
_MEDIA_HTTP_TIMEOUT_MS = 240_000  # Dedicated 240s HTTP timeout for video/audio (never 45s text timeout!)
_FILE_URI_CACHE_TTL_SEC = 40 * 60.0  # Reuse uploaded Gemini Files API handle for 40 min across failovers
_FILE_URI_CACHE_LOCK = threading.Lock()
_FILE_URI_CACHE: Dict[str, Dict[str, Any]] = {}


def _media_cache_root() -> Path:
    root = Path.home() / ".sam" / "media_cache"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _file_uri_cache_path() -> Path:
    return _media_cache_root() / "gemini_file_cache.json"


def _load_file_uri_cache() -> Dict[str, Dict[str, Any]]:
    with _FILE_URI_CACHE_LOCK:
        if not _FILE_URI_CACHE:
            fp = _file_uri_cache_path()
            if fp.exists():
                try:
                    raw = json.loads(fp.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        _FILE_URI_CACHE.update(raw)
                except Exception:
                    pass
        return _FILE_URI_CACHE


def _save_file_uri_cache(cache: Dict[str, Dict[str, Any]]) -> None:
    now = time.time()
    pruned = {
        k: v for k, v in cache.items()
        if isinstance(v, dict) and (now - float(v.get("ts") or 0)) < _FILE_URI_CACHE_TTL_SEC
    }
    with _FILE_URI_CACHE_LOCK:
        _FILE_URI_CACHE.clear()
        _FILE_URI_CACHE.update(pruned)
        try:
            _file_uri_cache_path().write_text(json.dumps(pruned, indent=2), encoding="utf-8")
        except Exception:
            pass


def _file_cache_key(file_path: str, api_key: str) -> str:
    p = Path(file_path).resolve()
    st = p.stat()
    key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]
    raw = f"{p}|{st.st_mtime_ns}|{st.st_size}|{key_hash}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _make_media_genai_client(api_key: str) -> Any:
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=_MEDIA_HTTP_TIMEOUT_MS),
    )


def _prepare_image_proxy(file_path: str, detail_level: str = "balanced") -> tuple[str, str, int]:
    """Resize oversized images cleanly before multimodal inspection to cut latency & token waste."""
    p = Path(file_path).resolve()
    orig_size = p.stat().st_size
    max_edge = 1024 if detail_level == "skim" else (2048 if detail_level == "detailed" else 1568)
    size_trigger = 1.5 * 1024 * 1024 if detail_level != "detailed" else 3.5 * 1024 * 1024
    try:
        from PIL import Image

        with Image.open(p) as im:
            w, h = im.size
            if max(w, h) <= max_edge and orig_size <= size_trigger:
                return str(p), infer_mime_type(str(p), "image"), orig_size
            scale = min(1.0, max_edge / float(max(w, h)))
            nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
            proxy_dir = _media_cache_root() / "proxies"
            proxy_dir.mkdir(parents=True, exist_ok=True)
            st = p.stat()
            sig = hashlib.sha256(f"{p}|{st.st_mtime_ns}|{st.st_size}|{max_edge}".encode("utf-8")).hexdigest()[:16]
            out_p = proxy_dir / f"img_{sig}.jpg"
            if out_p.exists() and out_p.stat().st_size > 0:
                return str(out_p), "image/jpeg", out_p.stat().st_size
            rgb = im.convert("RGB")
            if (nw, nh) != (w, h):
                rgb = rgb.resize((nw, nh), Image.Resampling.LANCZOS)
            rgb.save(out_p, format="JPEG", quality=86, optimize=True)
            return str(out_p), "image/jpeg", out_p.stat().st_size
    except Exception:
        return str(p), infer_mime_type(str(p), "image"), orig_size


def _prepare_video_proxy(
    file_path: str,
    detail_level: str = "balanced",
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    duration_sec: Optional[float] = None,
) -> tuple[str, str, int, Dict[str, Any]]:
    """
    Build a cached, lightweight FFmpeg video proxy for fast, reliable multimodal analysis.
    Shrinks 20-30 MB / 60-90s videos down to ~2-4 MB while preserving speech + scene detail.
    """
    from core.platform_utils import resolve_tool_binary, subprocess_kwargs

    p = Path(file_path).resolve()
    orig_size = p.stat().st_size
    has_trim = (start_sec is not None and start_sec > 0) or (end_sec is not None and end_sec > 0)
    if orig_size <= 8 * 1024 * 1024 and not has_trim and detail_level == "detailed":
        return str(p), infer_mime_type(str(p), "video"), orig_size, {"proxied": False}

    ffmpeg_bin = resolve_tool_binary("ffmpeg")
    if not ffmpeg_bin:
        return str(p), infer_mime_type(str(p), "video"), orig_size, {"proxied": False, "note": "ffmpeg unavailable"}

    dur = float(duration_sec or 0.0)
    if has_trim and end_sec is not None and start_sec is not None and end_sec > start_sec:
        dur = end_sec - start_sec

    if detail_level == "skim":
        target_h, fps, crf, ab = 360, 0.5, 30, "40k"
    elif detail_level == "detailed":
        target_h, fps, crf, ab = 720, (2.0 if (0 < dur <= 30) else 1.0), 24, "64k"
    else:
        if dur > 180:
            fps = 0.25
        elif dur > 45:
            fps = 0.5
        else:
            fps = 1.0
        target_h, crf, ab = 480, 28, "48k"

    proxy_dir = _media_cache_root() / "proxies"
    proxy_dir.mkdir(parents=True, exist_ok=True)
    st = p.stat()
    sig_raw = f"{p}|{st.st_mtime_ns}|{st.st_size}|{detail_level}|{start_sec}|{end_sec}|{target_h}|{fps}"
    sig = hashlib.sha256(sig_raw.encode("utf-8")).hexdigest()[:16]
    out_p = proxy_dir / f"vid_{sig}.mp4"
    if out_p.exists() and out_p.stat().st_size > 1024:
        return str(out_p), "video/mp4", out_p.stat().st_size, {
            "proxied": True,
            "cached": True,
            "proxy_fps": fps,
            "proxy_height": target_h,
            "orig_size_bytes": orig_size,
        }

    cmd: List[str] = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
    if start_sec is not None and start_sec > 0:
        cmd.extend(["-ss", f"{max(0.0, float(start_sec)):.2f}"])
    cmd.extend(["-i", str(p)])
    if end_sec is not None and end_sec > 0:
        if start_sec is not None and start_sec > 0 and end_sec > start_sec:
            cmd.extend(["-t", f"{end_sec - start_sec:.2f}"])
        else:
            cmd.extend(["-to", f"{float(end_sec):.2f}"])

    cmd.extend([
        "-vf", f"scale='if(gt(iw,ih),-2,{target_h})':'if(gt(iw,ih),{target_h},-2)',fps={fps}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", str(crf),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-ac", "1",
        "-b:a", ab,
        "-movflags", "+faststart",
        str(out_p),
    ])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, **subprocess_kwargs())
        if proc.returncode == 0 and out_p.exists() and out_p.stat().st_size > 1024:
            if out_p.stat().st_size < orig_size or has_trim:
                return str(out_p), "video/mp4", out_p.stat().st_size, {
                    "proxied": True,
                    "cached": False,
                    "proxy_fps": fps,
                    "proxy_height": target_h,
                    "orig_size_bytes": orig_size,
                }
        out_p.unlink(missing_ok=True)
    except Exception as exc:
        logger.warning(f"[MediaInspector] FFmpeg proxy skipped ({exc}); using original file.")
        out_p.unlink(missing_ok=True)
    return str(p), infer_mime_type(str(p), "video"), orig_size, {"proxied": False}


async def _get_or_upload_gemini_file(
    client: Any,
    file_path: str,
    api_key: str,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Any:
    """Upload to Gemini Files API once per (file, mtime, size, key) and reuse for 40 minutes."""
    cache = _load_file_uri_cache()
    ck = _file_cache_key(file_path, api_key)
    entry = cache.get(ck)
    now = time.time()
    if isinstance(entry, dict) and entry.get("name") and (now - float(entry.get("ts") or 0)) < _FILE_URI_CACHE_TTL_SEC:
        try:
            existing = await asyncio.to_thread(client.files.get, name=str(entry["name"]))
            if getattr(getattr(existing, "state", None), "name", "") == "ACTIVE":
                return existing
        except Exception:
            pass

    uploaded = await asyncio.to_thread(client.files.upload, file=file_path)
    waited = 0.0
    while getattr(getattr(uploaded, "state", None), "name", "") == "PROCESSING" and waited < 180.0:
        if cancel_check and cancel_check():
            raise asyncio.CancelledError("Media upload interrupted by stop request.")
        await asyncio.sleep(1.5)
        waited += 1.5
        uploaded = await asyncio.to_thread(client.files.get, name=uploaded.name)
    state_name = getattr(getattr(uploaded, "state", None), "name", "")
    if state_name == "FAILED":
        raise RuntimeError(f"Gemini file processing failed: {getattr(uploaded, 'error', 'unknown error')}")

    cache[ck] = {"name": uploaded.name, "ts": time.time(), "path": str(Path(file_path).resolve())}
    _save_file_uri_cache(cache)
    return uploaded

_IMAGE_EXT_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}
_VIDEO_EXT_MIME = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".m4v": "video/mp4",
}
_AUDIO_EXT_MIME = {
    ".mp3": "audio/mp3",
    ".wav": "audio/wav",
    ".wave": "audio/wav",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
}

_TEXT_ONLY_MODEL_HINTS = (
    "deepseek-r1",
    "deepseek-v3",
    "deepseek-chat",
    "deepseek-coder",
    "qwen-2.5-coder",
    "qwen3-coder",
    "llama-3.3-70b-instruct",
    "llama-3.1-",
    "mixtral",
    "codestral",
)

_NVIDIA_VISION_HINTS = (
    "vision",
    "-vl",
    "vl-",
    "neva",
    "kosmos",
    "pixtral",
    "paligemma",
    "deplot",
    "gemma-3",
    "llama-4",
    "llava",
    "phi-3.5-vision",
    "phi-4-multimodal",
)


def supports_native_modality(provider: str, model: str, media_type: str) -> bool:
    """
    Strictly check whether `provider`/`model` natively accepts raw `image`, `video`, or `audio`.
    Never returns True for unsupported modalities so tools fail explicitly rather than faking support.
    """
    prov = str(provider or "").strip().lower()
    mdl = str(model or "").strip().lower()
    mt = str(media_type or "").strip().lower()

    if not prov or prov == "local_gguf":
        return False

    if mt in ("video", "audio"):
        return (
            prov == "gemini"
            and bool(mdl)
            and "gemma" not in mdl
            and "embedding" not in mdl
            and "imagen" not in mdl
        )

    if mt == "image":
        if prov == "gemini":
            return bool(mdl) and "embedding" not in mdl and "imagen" not in mdl
        if prov == "agentrouter":
            return bool(mdl)
        if prov == "nvidia":
            return any(tag in mdl for tag in _NVIDIA_VISION_HINTS)
        if prov == "openrouter":
            if not mdl:
                return False
            return not any(tag in mdl for tag in _TEXT_ONLY_MODEL_HINTS)
        return False

    return False


def infer_mime_type(file_path: str, media_type: str) -> str:
    ext = Path(file_path).suffix.lower()
    if media_type == "image":
        if ext in _IMAGE_EXT_MIME:
            return _IMAGE_EXT_MIME[ext]
        guessed, _ = mimetypes.guess_type(file_path)
        return guessed if (guessed and guessed.startswith("image/")) else "image/jpeg"
    if media_type == "video":
        if ext in _VIDEO_EXT_MIME:
            return _VIDEO_EXT_MIME[ext]
        guessed, _ = mimetypes.guess_type(file_path)
        return guessed if (guessed and guessed.startswith("video/")) else "video/mp4"
    if media_type == "audio":
        if ext in _AUDIO_EXT_MIME:
            return _AUDIO_EXT_MIME[ext]
        guessed, _ = mimetypes.guess_type(file_path)
        return guessed if (guessed and guessed.startswith("audio/")) else "audio/mp3"
    guessed, _ = mimetypes.guess_type(file_path)
    return guessed or "application/octet-stream"


def _probe_ffprobe_metadata(file_path: Path, media_type: str) -> Dict[str, Any]:
    """Extract duration/resolution/fps cleanly with ffprobe when installed."""
    if media_type not in ("video", "audio", "image"):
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
            timeout=8,
            **subprocess_kwargs(),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        data = json.loads(proc.stdout)
        meta: Dict[str, Any] = {}
        dur = (data.get("format") or {}).get("duration")
        if dur:
            try:
                meta["duration_sec"] = round(float(dur), 2)
            except (TypeError, ValueError):
                pass
        for st in data.get("streams") or []:
            if st.get("codec_type") == "video":
                if st.get("width") and st.get("height"):
                    meta["width"] = int(st["width"])
                    meta["height"] = int(st["height"])
                    meta["resolution"] = f"{st['width']}x{st['height']}"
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


def resolve_media_args(args: List[str]) -> tuple[str, str]:
    """Resolve 1-, 2-, or 3-argument invocations into `(absolute_path, query)`."""
    from automation.extended_tools import resolve_file_path

    if not args:
        return "", ""
    if len(args) == 1:
        return resolve_file_path(str(args[0])), ""
    if len(args) == 2:
        p0 = resolve_file_path(str(args[0]))
        a1 = str(args[1] or "").strip()
        if os.path.isfile(p0):
            return p0, a1
        # Legacy [folder, filename] fallback
        joined = resolve_file_path(str(args[0]), a1)
        if os.path.exists(joined):
            return joined, ""
        return p0, a1
    a2 = str(args[2] or "").strip()
    return resolve_file_path(str(args[0]), str(args[1] or "")), a2


def probe_local_media(file_path: str, media_type: str) -> Dict[str, Any]:
    """Validate local media file and return normalized metadata."""
    clean = str(file_path or "").strip()
    if not clean:
        raise ValueError(f"Missing {media_type} file path.")
    p = Path(clean).expanduser().resolve()
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"{media_type.capitalize()} file does not exist: '{clean}'")
    size_bytes = p.stat().st_size
    if size_bytes <= 0:
        raise ValueError(f"{media_type.capitalize()} file is empty (0 bytes): '{p}'")

    mime_type = infer_mime_type(str(p), media_type)
    ff_meta = _probe_ffprobe_metadata(p, media_type)
    info: Dict[str, Any] = {
        "path": str(p),
        "file_name": p.name,
        "media_type": media_type,
        "mime_type": mime_type,
        "size_bytes": size_bytes,
    }
    info.update(ff_meta)
    return info


def build_viewed_collapse_stub(meta: Dict[str, Any]) -> str:
    """Build compact single-line stub that replaces raw media payloads after one inspection turn."""
    fname = str(meta.get("file_name") or Path(str(meta.get("path") or "media")).name)
    mtype = str(meta.get("media_type") or "media")
    fpath = str(meta.get("path") or "")
    details: List[str] = [mtype]
    if meta.get("duration_sec") is not None:
        details.append(f"{meta['duration_sec']}s")
    if meta.get("resolution"):
        details.append(str(meta["resolution"]))
    elif meta.get("size_bytes"):
        details.append(f"{round(float(meta['size_bytes']) / 1024, 1)} KB")
    if fpath:
        details.append(fpath)
    return (
        f"[viewed: {fname} ({', '.join(details)}) — "
        f"raw media unloaded; rely on your prior turn observations / notepad]"
    )


def prepare_direct_media_result(
    path: str,
    query: str,
    media_type: str,
    active_provider: str,
    active_model: str,
) -> Dict[str, Any]:
    """
    Validate media and construct an ephemeral direct-injection tool response for `Turn T+1`.
    Fails explicitly if the active model lacks native support for `media_type`.
    """
    if not supports_native_modality(active_provider, active_model, media_type):
        return {
            "status": "failed",
            "remarks": (
                f"Active model '{active_provider}/{active_model}' does not support native {media_type} input. "
                f"Switch to a native {media_type} model (e.g. Gemini for video/audio/image, or a vision model for images)."
            ),
            "result": None,
        }

    try:
        meta = probe_local_media(path, media_type)
    except Exception as exc:
        return {"status": "failed", "remarks": str(exc), "result": None}

    q_clean = str(query or "").strip()
    meta_summary_bits = [meta["media_type"]]
    if meta.get("duration_sec") is not None:
        meta_summary_bits.append(f"{meta['duration_sec']}s")
    if meta.get("resolution"):
        meta_summary_bits.append(meta["resolution"])
    meta_summary_bits.append(f"{round(meta['size_bytes'] / 1024, 1)} KB")

    attachment = {
        **meta,
        "query": q_clean,
    }
    tool_payload = {
        "status": "attached",
        "path": meta["path"],
        "file_name": meta["file_name"],
        "media_type": meta["media_type"],
        "mime_type": meta["mime_type"],
        "size_bytes": meta["size_bytes"],
        **({"duration_sec": meta["duration_sec"]} if "duration_sec" in meta else {}),
        **({"resolution": meta["resolution"]} if "resolution" in meta else {}),
        **(
            {"query": q_clean}
            if q_clean
            else {}
        ),
        "note": (
            f"Raw {media_type} attached directly for your inspection on this turn. "
            "Record key findings, timestamps, or transcript in your reply or `notepad`—media unloads after this turn."
        ),
    }

    return {
        "status": "success",
        "remarks": f"Attached {meta['file_name']} ({', '.join(meta_summary_bits)}) directly to {active_provider}/{active_model}.",
        "result": tool_payload,
        "_media_attachment": attachment,
    }


def build_configured_media_client(media_type: str, base_client: Any = None) -> Any:
    """
    Create a failover-capable GeminiClient configured for `media_type`
    using `~/.sam-config.json` (`keyProfiles`, `modelFailoverSequence`, and media tool overrides).
    """
    from core.gemini_client import GeminiClient
    from automation.extended_tools import load_sam_config

    if base_client is not None:
        return base_client

    client = GeminiClient()
    cfg = load_sam_config()
    if media_type == "image":
        prov = str(cfg.get("viewImageProvider") or "").strip().lower()
        mdl = str(cfg.get("viewImageModel") or "").strip()
        if prov:
            client.set_provider(prov)
        if mdl:
            client.set_model(mdl, provider=prov or None)
    elif media_type == "video":
        mdl = str(cfg.get("viewVideoModel") or "").strip()
        if mdl:
            client.set_model(mdl, provider="gemini")
        elif client.provider != "gemini":
            # Only switch if user configured a video model or Gemini key exists
            client.set_provider("gemini")
    elif media_type == "audio":
        prov = str(cfg.get("listenFileProvider") or "").strip().lower()
        mdl = str(cfg.get("listenFileModel") or "").strip()
        if prov:
            client.set_provider(prov)
        elif client.provider != "gemini":
            client.set_provider("gemini")
        if mdl:
            client.set_model(mdl, provider=prov or client.provider)
    return client


async def _inspect_via_gemini_candidate(
    meta: Dict[str, Any],
    prompt: str,
    model: str,
    api_key: str,
    cancel_check: Optional[Callable[[], bool]] = None,
    detail_level: str = "balanced",
) -> str:
    from google.genai import types

    if not api_key:
        raise RuntimeError("Gemini API key is missing.")

    client = _make_media_genai_client(api_key)
    file_path = meta["effective_path"] if meta.get("effective_path") else meta["path"]
    mime = meta.get("effective_mime_type") or meta["mime_type"]
    size_bytes = int(meta.get("effective_size_bytes") or meta["size_bytes"])
    mtype = str(meta.get("media_type") or "")

    media_res_map = {"skim": "MEDIA_RESOLUTION_LOW", "balanced": "MEDIA_RESOLUTION_MEDIUM", "detailed": "MEDIA_RESOLUTION_HIGH"}
    gen_cfg_kwargs: Dict[str, Any] = {"max_output_tokens": 8192}
    if mtype in ("video", "image"):
        try:
            if hasattr(types, "MediaResolution") and detail_level in media_res_map:
                res_val = getattr(types.MediaResolution, media_res_map[detail_level], None)
                if res_val is not None:
                    gen_cfg_kwargs["media_resolution"] = res_val
        except Exception:
            pass
    try:
        gen_cfg = types.GenerateContentConfig(**gen_cfg_kwargs)
    except Exception:
        gen_cfg = None

    if size_bytes <= _INLINE_BYTES_LIMIT and mtype != "video":
        with open(file_path, "rb") as f:
            raw_bytes = f.read()
        part = types.Part.from_bytes(data=raw_bytes, mime_type=mime)
        content_item: Any = part
    elif size_bytes <= 10 * 1024 * 1024:
        with open(file_path, "rb") as f:
            raw_bytes = f.read()
        content_item = types.Part.from_bytes(data=raw_bytes, mime_type=mime)
    else:
        # Cached upload: reused across failover candidates and follow-up zoomed queries!
        content_item = await _get_or_upload_gemini_file(client, file_path, api_key, cancel_check=cancel_check)

    call_kwargs: Dict[str, Any] = {"model": model, "contents": [content_item, prompt]}
    if gen_cfg is not None:
        call_kwargs["config"] = gen_cfg
    res = await client.aio.models.generate_content(**call_kwargs)
    return (res.text or "").strip()


async def _inspect_image_via_candidate(
    meta: Dict[str, Any],
    prompt: str,
    provider: str,
    model: str,
    api_key: str,
    base_url: str,
) -> str:
    img_path = meta.get("effective_path") or meta["path"]
    img_mime = meta.get("effective_mime_type") or meta["mime_type"]
    with open(img_path, "rb") as f:
        raw_bytes = f.read()
    b64 = base64.b64encode(raw_bytes).decode("utf-8")
    data_uri = f"data:{img_mime};base64,{b64}"

    if provider == "agentrouter":
        import httpx

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Originator": "codex_cli_rs",
            "User-Agent": "codex_cli_rs/0.101.0 (Mac OS; arm64)",
            "Version": "0.101.0",
        }
        payload = {
            "model": model or "gpt-6.1-sol",
            "input": [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": prompt},
                        {"type": "input_image", "image_url": data_uri},
                    ],
                }
            ],
        }
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                base_url or "https://agentrouter.org/v1/responses",
                headers=headers,
                json=payload,
            )
            if resp.status_code != 200:
                raise RuntimeError(f"AgentRouter ({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
            texts = []
            for item in data.get("output", []):
                if item.get("type") == "message":
                    for c in item.get("content", []):
                        if c.get("type") == "output_text" and c.get("text"):
                            texts.append(c["text"])
            return "\n".join(texts).strip() or json.dumps(data)

    import openai

    kwargs: Dict[str, Any] = {"api_key": api_key}
    if base_url:
        kwargs["base_url"] = base_url.rstrip("/") + "/"
    if provider == "openrouter":
        kwargs["default_headers"] = {"HTTP-Referer": "https://sam-os.local", "X-Title": "SAM OS"}
    client = openai.AsyncOpenAI(**kwargs)
    completion = await client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            }
        ],
        max_tokens=4096,
        temperature=0.3,
    )
    return (completion.choices[0].message.content or "").strip()


async def analyze_media_native(
    path: str,
    query: str,
    media_type: str,
    gemini_client: Any = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    detail_level: str = "balanced",
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    max_candidates: int = 3,
) -> Dict[str, Any]:
    """
    Analyze image/video/audio using native multimodal candidates from `GeminiClient`
    with smart FFmpeg video proxying, image resizing, cached File API URIs, and a
    dedicated 240s media HTTP timeout. Returns permanent textual notes cleanly.
    """
    try:
        meta = probe_local_media(path, media_type)
    except Exception as exc:
        return {"status": "failed", "remarks": str(exc), "result": None}

    level = str(detail_level or "balanced").strip().lower()
    if level not in ("skim", "balanced", "detailed"):
        level = "balanced"

    proxy_info: Dict[str, Any] = {}
    if media_type == "video":
        eff_p, eff_m, eff_sz, proxy_info = await asyncio.to_thread(
            _prepare_video_proxy,
            meta["path"],
            level,
            start_sec,
            end_sec,
            meta.get("duration_sec"),
        )
        meta["effective_path"] = eff_p
        meta["effective_mime_type"] = eff_m
        meta["effective_size_bytes"] = eff_sz
    elif media_type == "image":
        eff_p, eff_m, eff_sz = await asyncio.to_thread(_prepare_image_proxy, meta["path"], level)
        meta["effective_path"] = eff_p
        meta["effective_mime_type"] = eff_m
        meta["effective_size_bytes"] = eff_sz
        proxy_info = {"resized": eff_p != meta["path"], "effective_size_bytes": eff_sz}

    client = build_configured_media_client(media_type, base_client=gemini_client)
    candidates = client._build_execution_candidates()
    if not candidates:
        return {
            "status": "failed",
            "remarks": f"No configured AI key/model available for {media_type} inspection.",
            "result": None,
        }

    primary = candidates[0]
    native_candidates = [
        c for c in candidates
        if supports_native_modality(c.get("provider", ""), c.get("model", ""), media_type)
    ]
    if not native_candidates or not supports_native_modality(
        primary.get("provider", ""), primary.get("model", ""), media_type
    ):
        return {
            "status": "failed",
            "remarks": (
                f"Configured model '{primary.get('provider')}/{primary.get('model')}' does not support "
                f"native {media_type} input. Configure a native {media_type} model (e.g. Gemini)."
            ),
            "result": None,
        }

    # Cap failover attempts so large videos never churn through 12 keys x 3 minutes!
    eff_candidates = native_candidates[: max(1, min(4, int(max_candidates or 3)))]

    prompt = str(query or "").strip()
    if not prompt:
        if media_type == "video":
            prompt = (
                "Analyze this video thoroughly in structured Markdown notes:\n"
                "1. Overview / Topic & Duration\n"
                "2. Exact spoken narration / transcript with [MM:SS] timestamps (preserve language/Hinglish verbatim if spoken)\n"
                "3. Scene-by-scene visual breakdown (graphics, colors, typography, layout, animations, transitions)\n"
                "4. On-screen text (exact OCR)\n"
                "5. Key takeaways / actionable specs."
            )
        elif media_type == "audio":
            prompt = "Transcribe this audio accurately with timestamps and summarize key spoken points."
        else:
            prompt = "Inspect this image in detail: transcribe visible text verbatim, describe layout, colors, UI elements, and key data."

    last_err = ""
    attempts: List[Dict[str, str]] = []
    for cand in eff_candidates:
        if cancel_check and cancel_check():
            return {"status": "failed", "remarks": "Media inspection cancelled by stop request.", "result": None}
        prov = cand["provider"]
        mdl = cand["model"]
        key_id = cand.get("key_id", "")
        key_label = cand.get("key_label", "")
        try:
            if prov == "gemini":
                summary = await asyncio.wait_for(
                    _inspect_via_gemini_candidate(
                        meta, prompt, mdl, cand["api_key"], cancel_check=cancel_check, detail_level=level
                    ),
                    timeout=240.0,
                )
            else:
                summary = await asyncio.wait_for(
                    _inspect_image_via_candidate(
                        meta, prompt, prov, mdl, cand["api_key"], cand.get("base_url", "")
                    ),
                    timeout=90.0,
                )
            if summary:
                eff_mb = round(float(meta.get("effective_size_bytes") or meta["size_bytes"]) / (1024 * 1024), 2)
                orig_mb = round(float(meta["size_bytes"]) / (1024 * 1024), 2)
                px_note = f" | proxy {eff_mb}MB from {orig_mb}MB" if proxy_info.get("proxied") or proxy_info.get("resized") else ""
                return {
                    "status": "success",
                    "remarks": (
                        f"{media_type.capitalize()} notes from {meta['file_name']} ({prov}/{mdl}, level={level}{px_note}):\n\n"
                        f"{summary}"
                    ),
                    "result": {
                        **{k: v for k, v in meta.items() if not k.startswith("effective_")},
                        "proxy_info": proxy_info,
                        "detail_level": level,
                        "provider": prov,
                        "model": mdl,
                        "key_id": key_id,
                        "key_label": key_label,
                        "prompt": prompt,
                        "summary": summary,
                    },
                }
            last_err = f"{prov}/{mdl} returned an empty response."
        except asyncio.CancelledError:
            return {"status": "failed", "remarks": "Media inspection cancelled.", "result": None}
        except Exception as exc:
            last_err = str(exc)
        attempts.append({"provider": prov, "model": mdl, "error": last_err[:200]})
        logger.warning(f"[MediaInspector] {prov}/{mdl} {media_type} failed: {last_err[:150]}")

    return {
        "status": "failed",
        "remarks": f"Failed to inspect {media_type} with native models: {last_err}",
        "result": {"attempts": attempts},
    }


def _slug_name(raw: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(raw or "media").strip()).strip("_")
    return (clean or "media")[:50]


async def inspect_media_notes(
    path: str,
    context_prompt: str = "",
    detail_level: str = "balanced",
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    save_notes_path: str = "",
    pin_to_notepad: bool = False,
) -> Dict[str, Any]:
    """
    Isolated multimodal inspector that watches an image/video/audio with your specific context,
    generates rich structured notes, saves them permanently to disk (and optionally Live Notepad),
    and returns compact notes directly into Main SAM's context.
    """
    p = Path(str(path or "").strip()).expanduser().resolve()
    if not p.exists() or not p.is_file():
        return {"status": "failed", "remarks": f"Media file does not exist: '{path}'", "result": None}

    ext = p.suffix.lower()
    if ext in _VIDEO_EXT_MIME:
        mtype = "video"
    elif ext in _AUDIO_EXT_MIME:
        mtype = "audio"
    else:
        mtype = "image"

    res = await analyze_media_native(
        path=str(p),
        query=context_prompt,
        media_type=mtype,
        detail_level=detail_level,
        start_sec=start_sec,
        end_sec=end_sec,
    )
    if res.get("status") != "success":
        return res

    r_obj = res.get("result") or {}
    notes_md = str(r_obj.get("summary") or "").strip()

    from core.workspace import get_sam_workspace_dir

    if save_notes_path and str(save_notes_path).strip():
        out_md = Path(str(save_notes_path).strip()).expanduser()
        if not out_md.is_absolute():
            out_md = get_sam_workspace_dir() / "media_notes" / out_md
    else:
        notes_dir = get_sam_workspace_dir() / "media_notes"
        notes_dir.mkdir(parents=True, exist_ok=True)
        out_md = notes_dir / f"{_slug_name(p.stem)}_{int(time.time())}.md"
    out_md.parent.mkdir(parents=True, exist_ok=True)

    header_lines = [
        f"# Media Notes: {p.name}",
        f"- **Source:** `{p}`",
        f"- **Type:** {mtype} | **Detail:** {r_obj.get('detail_level', detail_level)} | **Model:** {r_obj.get('provider')}/{r_obj.get('model')}",
    ]
    if r_obj.get("duration_sec") is not None:
        header_lines.append(f"- **Duration:** {r_obj['duration_sec']}s")
    if start_sec is not None or end_sec is not None:
        header_lines.append(f"- **Window:** {start_sec or 0}s → {end_sec if end_sec is not None else 'end'}s")
    if context_prompt:
        header_lines.append(f"- **Focus Context:** {context_prompt.strip()}")
    doc_text = "\n".join(header_lines) + "\n\n---\n\n" + notes_md + "\n"
    out_md.write_text(doc_text, encoding="utf-8")

    notepad_file = ""
    if pin_to_notepad:
        try:
            from core.live_notepad import get_live_notepad_manager

            nm = get_live_notepad_manager()
            snap = nm.append_text(f"\n## Media Notes: {p.name}\n{notes_md}\n(Saved: {out_md})\n")
            notepad_file = str(snap.get("active_file") or "")
        except Exception:
            pass

    r_obj["notes_path"] = str(out_md.resolve())
    if notepad_file:
        r_obj["notepad_file"] = notepad_file
    return {
        "status": "success",
        "remarks": (
            f"Saved permanent media notes to '{out_md}' ({len(notes_md)} chars).\n\n{notes_md}"
        ),
        "result": r_obj,
    }


def _fmt_mmss(sec: float) -> str:
    total = max(0, int(round(sec)))
    mm, ss = divmod(total, 60)
    return f"{mm:02d}:{ss:02d}"


def extract_video_frames(
    path: str,
    mode: str = "scene_change",
    interval_sec: float = 5.0,
    timestamps: Optional[List[float]] = None,
    scene_threshold: float = 0.3,
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    max_frames: int = 12,
    width: int = 960,
    contact_sheet: bool = True,
    output_dir: str = "",
) -> Dict[str, Any]:
    """
    Extract still PNG/JPEG slices from a video using bundled ffmpeg (`interval`, `timestamps`,
    or `scene_change` mode) and optionally stitch them into 1 labeled contact-sheet grid PNG.
    """
    from core.platform_utils import resolve_tool_binary, subprocess_kwargs
    from core.workspace import get_sam_workspace_dir

    ffmpeg_bin = resolve_tool_binary("ffmpeg")
    if not ffmpeg_bin:
        return {"status": "failed", "remarks": "ffmpeg binary not found (bundled or PATH).", "result": None}

    p = Path(str(path or "").strip()).expanduser().resolve()
    if not p.exists() or not p.is_file():
        return {"status": "failed", "remarks": f"Video file does not exist: '{path}'", "result": None}

    meta = _probe_ffprobe_metadata(p, "video")
    total_dur = float(meta.get("duration_sec") or 0.0)
    cap_frames = max(1, min(60, int(max_frames or 12)))
    eff_w = max(240, min(1920, int(width or 960)))
    eff_mode = str(mode or "scene_change").strip().lower()
    if timestamps:
        eff_mode = "timestamps"

    if output_dir and str(output_dir).strip():
        out_root = Path(str(output_dir).strip()).expanduser().resolve()
    else:
        out_root = get_sam_workspace_dir() / "media_frames" / f"{_slug_name(p.stem)}_{int(time.time())}"
    out_root.mkdir(parents=True, exist_ok=True)

    extracted: List[Dict[str, Any]] = []

    if eff_mode == "timestamps" and timestamps:
        for idx, raw_ts in enumerate(list(timestamps)[:cap_frames], 1):
            ts_val = max(0.0, float(raw_ts))
            fp = out_root / f"frame_{idx:02d}_{int(ts_val * 1000)}ms.jpg"
            cmd = [
                ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                "-ss", f"{ts_val:.3f}", "-i", str(p),
                "-frames:v", "1", "-vf", f"scale='min({eff_w},iw)':-2",
                "-q:v", "3", str(fp),
            ]
            subprocess.run(cmd, capture_output=True, text=True, timeout=30, **subprocess_kwargs())
            if fp.exists() and fp.stat().st_size > 0:
                extracted.append({"path": str(fp), "timestamp_sec": round(ts_val, 2), "label": _fmt_mmss(ts_val)})
    else:
        t0 = max(0.0, float(start_sec or 0.0))
        t1 = float(end_sec) if (end_sec is not None and end_sec > t0) else total_dur
        span = (t1 - t0) if t1 > t0 else max(total_dur, 60.0)
        pattern = str(out_root / "slice_%03d.jpg")

        def _run_ffmpeg_slice(vf_expr: str) -> List[Path]:
            for old in out_root.glob("slice_*.jpg"):
                old.unlink(missing_ok=True)
            cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
            if t0 > 0:
                cmd.extend(["-ss", f"{t0:.2f}"])
            cmd.extend(["-i", str(p)])
            if end_sec is not None and end_sec > t0:
                cmd.extend(["-t", f"{end_sec - t0:.2f}"])
            cmd.extend(["-vf", vf_expr, "-vsync", "vfr", "-frames:v", str(cap_frames), "-q:v", "3", pattern])
            subprocess.run(cmd, capture_output=True, text=True, timeout=90, **subprocess_kwargs())
            return sorted(out_root.glob("slice_*.jpg"))

        files: List[Path] = []
        used_mode = eff_mode
        if eff_mode == "scene_change":
            thr = max(0.05, min(0.95, float(scene_threshold or 0.3)))
            files = _run_ffmpeg_slice(f"select='gt(scene,{thr})',scale='min({eff_w},iw)':-2")
            if len(files) < 2:
                # Fallback to even interval sampling if video has subtle transitions / single shot
                used_mode = "interval_fallback"
                eff_step = max(0.5, span / max(1, min(cap_frames, 8)))
                files = _run_ffmpeg_slice(f"fps=1/{eff_step:.3f},scale='min({eff_w},iw)':-2")
        else:
            eff_step = max(0.25, float(interval_sec or 5.0))
            if span / eff_step > cap_frames:
                eff_step = span / cap_frames
            files = _run_ffmpeg_slice(f"fps=1/{eff_step:.3f},scale='min({eff_w},iw)':-2")

        for idx, fp in enumerate(files[:cap_frames]):
            est_ts = t0 + (idx * (span / max(1, len(files))))
            extracted.append({
                "path": str(fp),
                "timestamp_sec": round(est_ts, 2),
                "label": f"#{idx + 1} ~{_fmt_mmss(est_ts)}",
            })
        eff_mode = used_mode

    if not extracted:
        return {"status": "failed", "remarks": f"No frames could be extracted from '{p.name}'.", "result": None}

    contact_path = ""
    if contact_sheet and len(extracted) > 1:
        try:
            from PIL import Image, ImageDraw

            cols = 3 if len(extracted) <= 9 else 4
            rows = (len(extracted) + cols - 1) // cols
            tw = 360
            sample_im = Image.open(extracted[0]["path"])
            th = max(160, int(round(tw * (sample_im.height / max(1, sample_im.width)))))
            sample_im.close()
            pad = 8
            sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * th + (rows + 1) * pad), (15, 20, 32))
            draw = ImageDraw.Draw(sheet)
            for i, item in enumerate(extracted):
                r_i, c_i = divmod(i, cols)
                x = pad + c_i * (tw + pad)
                y = pad + r_i * (th + pad)
                with Image.open(item["path"]) as fim:
                    tile = fim.convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
                    sheet.paste(tile, (x, y))
                lbl = str(item.get("label") or f"#{i + 1}")
                draw.rectangle([x + 6, y + 6, x + 12 + len(lbl) * 7, y + 26], fill=(0, 0, 0))
                draw.text((x + 10, y + 10), lbl, fill=(56, 189, 248))
            cs_file = out_root / "contact_sheet.jpg"
            sheet.save(cs_file, format="JPEG", quality=88, optimize=True)
            contact_path = str(cs_file)
        except Exception as cs_err:
            logger.warning(f"[MediaInspector] Contact sheet creation failed: {cs_err}")

    frame_lines = [f"- {it['label']}: {it['path']}" for it in extracted]
    msg = f"Extracted {len(extracted)} frame(s) from '{p.name}' (mode={eff_mode}) into '{out_root}'."
    if contact_path:
        msg += f"\nContact sheet grid (inspect all frames in 1 call): {contact_path}"
    msg += "\n" + "\n".join(frame_lines[:20])
    return {
        "status": "success",
        "remarks": msg,
        "result": {
            "source_path": str(p),
            "mode": eff_mode,
            "output_dir": str(out_root),
            "frame_count": len(extracted),
            "contact_sheet_path": contact_path,
            "frames": extracted,
        },
    }


def run_sync_media_coro(coro: Any) -> Dict[str, Any]:
    """Run an async media coroutine cleanly from either sync threads or an active event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    holder: Dict[str, Any] = {}

    def _runner() -> None:
        try:
            holder["res"] = asyncio.run(coro)
        except Exception as exc:
            holder["err"] = exc

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join()
    if "err" in holder:
        raise holder["err"]
    return holder.get("res", {"status": "failed", "remarks": "Empty media result.", "result": None})


async def execute_media_inspection_node(ctx: Any, media_type: str) -> Dict[str, Any]:
    """Shared execution helper for builtin `view_image`, `view_video`, and `listen_file` nodes."""
    path = str(ctx.get("path", "") or "").strip()
    query = str(ctx.get("query", "") or "").strip()
    out_var = str(ctx.get_raw("output_var", "")).strip()
    if not path:
        return {"status": "failed", "error": f"Missing {media_type} file path."}

    explicit_model = str(ctx.get_raw("ai_model", "") or "").strip()
    client = ctx.gemini if explicit_model else None

    cancel_ev = getattr(ctx, "cancel_event", None)
    cancel_fn = (lambda: bool(cancel_ev.is_set())) if cancel_ev is not None else None

    res = await analyze_media_native(
        path=path,
        query=query,
        media_type=media_type,
        gemini_client=client,
        cancel_check=cancel_fn,
    )
    if res.get("status") != "success":
        return {"status": "failed", "error": res.get("remarks") or f"{media_type} inspection failed."}

    result_obj = res.get("result") or {}
    summary = str(result_obj.get("summary") or "").strip()
    outputs: Dict[str, str] = {}
    if out_var:
        k = ctx.set_var(out_var, summary)
        if k:
            outputs[k] = ctx.variables.get(k, "")

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": res.get("remarks") or f"Inspected {media_type}.",
        "outputs": outputs,
        "result": result_obj,
    }
