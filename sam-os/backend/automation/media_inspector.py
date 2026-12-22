from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("automation.media_inspector")

_INLINE_BYTES_LIMIT = 20 * 1024 * 1024  # 20 MB inline limit for Gemini File API switchover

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
) -> str:
    from google import genai
    from google.genai import types

    if not api_key:
        raise RuntimeError("Gemini API key is missing.")

    client = genai.Client(api_key=api_key)
    file_path = meta["path"]
    mime = meta["mime_type"]
    size_bytes = int(meta["size_bytes"])

    if size_bytes <= _INLINE_BYTES_LIMIT:
        with open(file_path, "rb") as f:
            raw_bytes = f.read()
        part = types.Part.from_bytes(data=raw_bytes, mime_type=mime)
        res = await client.aio.models.generate_content(model=model, contents=[part, prompt])
        return (res.text or "").strip()

    uploaded = await asyncio.to_thread(client.files.upload, file=file_path)
    try:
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
        res = await client.aio.models.generate_content(model=model, contents=[uploaded, prompt])
        return (res.text or "").strip()
    finally:
        try:
            await asyncio.to_thread(client.files.delete, name=uploaded.name)
        except Exception:
            pass


async def _inspect_image_via_candidate(
    meta: Dict[str, Any],
    prompt: str,
    provider: str,
    model: str,
    api_key: str,
    base_url: str,
) -> str:
    with open(meta["path"], "rb") as f:
        raw_bytes = f.read()
    b64 = base64.b64encode(raw_bytes).decode("utf-8")
    data_uri = f"data:{meta['mime_type']};base64,{b64}"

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
) -> Dict[str, Any]:
    """
    Analyze image/video/audio using native multimodal candidates from `GeminiClient`
    (`keyProfiles` + `modelFailoverSequence`). Raises/returns an explicit error if
    the configured model/candidates do not natively support `media_type`.
    """
    try:
        meta = probe_local_media(path, media_type)
    except Exception as exc:
        return {"status": "failed", "remarks": str(exc), "result": None}

    client = build_configured_media_client(media_type, base_client=gemini_client)
    candidates = client._build_execution_candidates()
    if not candidates:
        return {
            "status": "failed",
            "remarks": f"No configured AI key/model available for {media_type} inspection.",
            "result": None,
        }

    # Strict native modality check: check primary target first and filter failover candidates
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

    prompt = str(query or "").strip()
    if not prompt:
        if media_type == "video":
            prompt = "Analyze this video with exact timestamps, visual events, and spoken audio observations."
        elif media_type == "audio":
            prompt = "Transcribe this audio accurately and summarize key spoken points."
        else:
            prompt = "Inspect this image in detail."

    last_err = ""
    attempts: List[Dict[str, str]] = []
    for cand in native_candidates:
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
                        meta, prompt, mdl, cand["api_key"], cancel_check=cancel_check
                    ),
                    timeout=180.0,
                )
            else:
                summary = await asyncio.wait_for(
                    _inspect_image_via_candidate(
                        meta, prompt, prov, mdl, cand["api_key"], cand.get("base_url", "")
                    ),
                    timeout=90.0,
                )
            if summary:
                return {
                    "status": "success",
                    "remarks": f"{media_type.capitalize()} analyzed ({prov}/{mdl}): {summary[:150]}",
                    "result": {
                        **meta,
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
