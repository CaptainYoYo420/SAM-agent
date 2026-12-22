from __future__ import annotations

import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx


def get_media_cache_dir(output_dir: Optional[str] = None) -> Path:
    if output_dir and str(output_dir).strip():
        out = Path(str(output_dir).strip()).expanduser()
        out.mkdir(parents=True, exist_ok=True)
        return out
    base = os.environ.get("SAM_APP_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".sam"
    out = root / "media_cache"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _safe_filename(raw: str, default_ext: str = ".bin") -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", str(raw or "").strip()).strip("._")
    if not clean:
        clean = f"media_{uuid.uuid4().hex[:8]}"
    if "." not in Path(clean).name:
        clean = f"{clean}{default_ext}"
    return clean[:120]


def _find_ytdlp() -> Optional[str]:
    try:
        from core.platform_utils import resolve_tool_binary
        found = resolve_tool_binary("yt-dlp")
        if found:
            return found
    except Exception:
        pass
    exe_suffix = ".exe" if os.name == "nt" else ""
    candidates = [
        shutil.which("yt-dlp"),
        str(Path.home() / ".sam" / "bin" / f"yt-dlp{exe_suffix}"),
        str(Path.home() / ".local" / "bin" / f"yt-dlp{exe_suffix}"),
        "/usr/local/bin/yt-dlp",
        "/usr/bin/yt-dlp",
    ]
    for c in candidates:
        if c and os.path.isfile(c) and (os.name == "nt" or os.access(c, os.X_OK)):
            return c
    return None


def _looks_like_direct_asset(url: str) -> bool:
    path = (urlparse(url).path or "").lower()
    return any(
        path.endswith(ext)
        for ext in (
            ".mp4", ".webm", ".mov", ".m4v", ".mp3", ".m4a", ".wav", ".ogg",
            ".jpg", ".jpeg", ".png", ".webp", ".gif", ".pdf", ".xlsx", ".xls", ".csv", ".zip",
        )
    )


def _guess_ext_from_ct(content_type: str, fallback: str = ".bin") -> str:
    ct = str(content_type or "").split(";")[0].strip().lower()
    if not ct:
        return fallback
    ext = mimetypes.guess_extension(ct) or ""
    if ext == ".jpe":
        ext = ".jpg"
    return ext or fallback


def _write_netscape_cookies(cookie_header: str, domain: str) -> Optional[Path]:
    pairs = [p.strip() for p in str(cookie_header or "").split(";") if "=" in p]
    if not pairs or not domain:
        return None
    dom = domain.lstrip(".")
    lines = ["# Netscape HTTP Cookie File"]
    for p in pairs:
        name, val = p.split("=", 1)
        lines.append(f".{dom}\tTRUE\t/\tTRUE\t0\t{name.strip()}\t{val.strip()}")
    tf = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
    tf.write("\n".join(lines) + "\n")
    tf.close()
    return Path(tf.name)


def _harvest_tab_cookies_for_url(url: str, tab_name: Optional[str] = None) -> Dict[str, str]:
    try:
        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge()
        if not bridge.is_connected:
            return {}
        domain = urlparse(url).hostname or ""
        snap = bridge.get_auth_snapshot(domain=domain, url=url, tab_id=tab_name)
        if snap.get("status") == "SUCCESS":
            ck = ((snap.get("cookies") or {}).get("cookie_header") or "").strip()
            hdrs = snap.get("captured_headers") or {}
            out: Dict[str, str] = {}
            if ck:
                out["Cookie"] = ck
            if isinstance(hdrs, dict):
                for k, v in hdrs.items():
                    if k and v:
                        out[str(k)] = str(v)
            return out
    except Exception:
        pass
    return {}


def download_via_browser_tab(
    url: str,
    filename: str = "",
    tab_name: Optional[str] = None,
    output_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Download blob:/authenticated/protected media via the live SamTools Chrome session."""
    import base64

    clean_url = str(url or "").strip()
    if not clean_url:
        return {"status": "failed", "error": "Missing URL for browser media fetch."}
    try:
        from automation.samtools_bridge import get_samtools_bridge
    except ImportError:
        from backend.automation.samtools_bridge import get_samtools_bridge

    bridge = get_samtools_bridge()
    if not bridge.is_connected:
        return {"status": "failed", "error": "SamTools Chrome extension is not connected."}

    res = bridge.fetch_media_data(url=clean_url, tab_name=tab_name)
    if res.get("status") != "SUCCESS":
        return {"status": "failed", "error": res.get("error", "Browser media fetch failed.")}

    b64 = str(res.get("base64Data") or "").strip()
    ct = str(res.get("contentType") or "application/octet-stream").split(";")[0].strip().lower()
    if not b64 or ct.startswith("text/html"):
        return {"status": "failed", "error": f"Browser returned invalid media payload ({ct or 'empty'})."}

    raw_bytes = base64.b64decode(b64)
    ext = _guess_ext_from_ct(ct, ".bin")
    url_path_name = ""
    if not clean_url.startswith(("blob:", "data:")):
        url_path_name = Path(urlparse(clean_url).path).name
        if Path(url_path_name).suffix:
            ext = Path(url_path_name).suffix
    fname = _safe_filename(filename or url_path_name or f"media_{uuid.uuid4().hex[:8]}{ext}", default_ext=ext)
    dst = get_media_cache_dir(output_dir) / f"{uuid.uuid4().hex[:6]}_{fname}"
    dst.write_bytes(raw_bytes)

    mtype = "image" if ct.startswith("image/") else ("video" if ct.startswith("video/") else ("audio" if ct.startswith("audio/") else "file"))
    return {
        "status": "success",
        "file_path": str(dst),
        "file_name": dst.name,
        "size_bytes": dst.stat().st_size,
        "content_type": ct,
        "media_type": mtype,
        "source_url": clean_url,
    }


def download_direct_media_url(
    url: str,
    filename: str = "",
    tab_name: Optional[str] = None,
    extra_headers: Optional[Dict[str, str]] = None,
    output_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Download a direct image/video/file URL to target directory (or ~/.sam/media_cache/) using optional Chrome cookies."""
    clean_url = str(url or "").strip()
    if not clean_url or clean_url.startswith("blob:"):
        return {"status": "failed", "error": f"Cannot directly download URL: {clean_url}"}

    parsed = urlparse(clean_url)
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    headers: Dict[str, str] = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        ),
        **(_harvest_tab_cookies_for_url(clean_url, tab_name=tab_name)),
        **(extra_headers or {}),
    }
    if origin and "Referer" not in headers:
        headers["Referer"] = origin + "/"

    with httpx.Client(timeout=45.0, follow_redirects=True) as client:
        resp = client.get(clean_url, headers=headers)
        if resp.status_code >= 400:
            return {"status": "failed", "error": f"HTTP {resp.status_code} downloading {clean_url}"}
        ct = resp.headers.get("content-type", "")
        if ct.lower().startswith("text/html"):
            return {"status": "not_direct_media", "content_type": ct}

        url_name = Path(parsed.path).name
        ext = Path(url_name).suffix or _guess_ext_from_ct(ct, ".bin")
        fname = _safe_filename(filename or url_name or f"media_{uuid.uuid4().hex[:8]}{ext}", default_ext=ext)
        dst = get_media_cache_dir(output_dir) / f"{uuid.uuid4().hex[:6]}_{fname}"
        dst.write_bytes(resp.content)

    mtype = "image" if ct.startswith("image/") else ("video" if ct.startswith("video/") else ("audio" if ct.startswith("audio/") else "file"))
    return {
        "status": "success",
        "file_path": str(dst),
        "file_name": dst.name,
        "size_bytes": dst.stat().st_size,
        "content_type": ct,
        "media_type": mtype,
        "source_url": clean_url,
    }


def download_with_ytdlp(
    url: str,
    media_type: str = "auto",
    max_height: str = "720",
    tab_name: Optional[str] = None,
    filename: str = "",
    output_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Download video/audio/reel from YouTube, Instagram, Facebook, TikTok, X, etc. via yt-dlp."""
    ytdlp_bin = _find_ytdlp()
    if not ytdlp_bin:
        return {"status": "failed", "error": "yt-dlp binary not found on system."}

    out_dir = get_media_cache_dir(output_dir)
    uid = uuid.uuid4().hex[:8]
    stem = _safe_filename(filename, "").rsplit(".", 1)[0] if filename else f"dl_{uid}"
    out_tpl = str(out_dir / f"{stem}_{uid}.%(ext)s")

    cmd: List[str] = [ytdlp_bin, "--no-playlist", "--no-warnings", "--restrict-filenames", "-o", out_tpl]
    mt = str(media_type or "auto").lower().strip()
    if mt == "audio":
        cmd += ["-x", "--audio-format", "mp3"]
    else:
        h = re.sub(r"\D+", "", str(max_height or "720"))
        if h and mt != "best":
            cmd += ["-f", f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b"]
        cmd += ["--merge-output-format", "mp4"]

    cookie_file: Optional[Path] = None
    try:
        hdrs = _harvest_tab_cookies_for_url(url, tab_name=tab_name)
        if hdrs.get("Cookie"):
            cookie_file = _write_netscape_cookies(hdrs["Cookie"], urlparse(url).hostname or "")
            if cookie_file:
                cmd += ["--cookies", str(cookie_file)]
        else:
            cmd += ["--cookies-from-browser", "chrome"]
    except Exception:
        pass

    cmd.append(url)
    try:
        from core.platform_utils import subprocess_kwargs
        sp_kw = subprocess_kwargs()
    except Exception:
        sp_kw = {}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, **sp_kw)
        # Retry once without --cookies-from-browser if Chrome profile DB is locked
        if proc.returncode != 0 and "--cookies-from-browser" in cmd:
            cmd_nocookie = [c for idx, c in enumerate(cmd) if c != "--cookies-from-browser" and (idx == 0 or cmd[idx - 1] != "--cookies-from-browser")]
            proc = subprocess.run(cmd_nocookie, capture_output=True, text=True, timeout=180, **sp_kw)
    except Exception as exc:
        if cookie_file and cookie_file.exists():
            cookie_file.unlink(missing_ok=True)
        return {"status": "failed", "error": f"yt-dlp execution failed: {exc}"}
    finally:
        if cookie_file and cookie_file.exists():
            cookie_file.unlink(missing_ok=True)

    matches = sorted(out_dir.glob(f"*_{uid}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if proc.returncode != 0 or not matches:
        err_msg = (proc.stderr or proc.stdout or "yt-dlp failed").strip()[-400:]
        return {"status": "failed", "error": err_msg}

    saved = matches[0]
    ext = saved.suffix.lower()
    res_type = "audio" if ext in (".mp3", ".m4a", ".wav", ".ogg") else ("image" if ext in (".jpg", ".jpeg", ".png", ".webp") else "video")
    return {
        "status": "success",
        "file_path": str(saved),
        "file_name": saved.name,
        "size_bytes": saved.stat().st_size,
        "media_type": res_type,
        "source_url": url,
    }


def download_page_media(
    url: str = "",
    media_type: str = "auto",
    tab_name: Optional[str] = None,
    max_height: str = "720",
    filename: str = "",
    output_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Universal media & file downloader across YouTube, Instagram, Facebook, X, and direct web URLs.
    If `url` is omitted, grabs the primary non-blob media from the active/target Chrome tab.
    """
    clean_url = str(url or "").strip()

    if not clean_url:
        # Grab from open Chrome tab directly
        try:
            from automation.samtools_bridge import get_samtools_bridge
            bridge = get_samtools_bridge()
            if not bridge.is_connected:
                return {"status": "failed", "error": "Provide a URL or connect SamTools Chrome extension."}
            res = bridge.get_page_media(
                tab_name=tab_name,
                media_type=media_type if media_type != "auto" else "all",
                limit=15,
                mode="urls_only",
            )
            items = [m for m in (res.get("media") or []) if m.get("url") and not str(m["url"]).startswith("blob:")]
            if not items:
                clean_url = str(res.get("pageUrl") or "").strip()
            else:
                # Prefer video first when media_type is auto/video
                preferred = next((m for m in items if m.get("type") == "video"), items[0])
                clean_url = str(preferred["url"])
        except Exception as exc:
            return {"status": "failed", "error": f"Failed reading tab media: {exc}"}

    if not clean_url:
        return {"status": "failed", "error": "Missing target URL or active tab media."}

    # 0. blob:/data: URLs must be fetched inside the live Chrome tab context
    if clean_url.startswith(("blob:", "data:")):
        return download_via_browser_tab(clean_url, filename=filename, tab_name=tab_name, output_dir=output_dir)

    # 1. Try direct asset download when URL looks like an asset file
    if _looks_like_direct_asset(clean_url):
        direct = download_direct_media_url(clean_url, filename=filename, tab_name=tab_name, output_dir=output_dir)
        if direct.get("status") == "success":
            return direct

    # 2. Try direct non-HTML HTTP check for image/audio CDN endpoints (skip yt-dlp for pure images)
    if str(media_type or "").lower() == "image":
        direct_img = download_direct_media_url(clean_url, filename=filename, tab_name=tab_name, output_dir=output_dir)
        if direct_img.get("status") == "success":
            return direct_img
        browser_img = download_via_browser_tab(clean_url, filename=filename, tab_name=tab_name, output_dir=output_dir)
        if browser_img.get("status") == "success":
            return browser_img

    # 3. Social / Video / Webpage URLs -> yt-dlp
    yt_res = download_with_ytdlp(clean_url, media_type=media_type, max_height=max_height, tab_name=tab_name, filename=filename, output_dir=output_dir)
    if yt_res.get("status") == "success":
        return yt_res

    # 4. Direct non-HTML HTTP check fallback (e.g. CDN URLs without extensions like fbcdn/cdninstagram)
    direct2 = download_direct_media_url(clean_url, filename=filename, tab_name=tab_name, output_dir=output_dir)
    if direct2.get("status") == "success":
        return direct2

    # 5. Authenticated Chrome session fallback (Flow Studio / Gemini / private CDN assets)
    browser_fb = download_via_browser_tab(clean_url, filename=filename, tab_name=tab_name, output_dir=output_dir)
    if browser_fb.get("status") == "success":
        return browser_fb

    # 6. Last fallback: check open SamTools tab matching URL for sniffed CDN video/image URLs
    try:
        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge()
        if bridge.is_connected:
            res = bridge.get_page_media(
                tab_name=tab_name or urlparse(clean_url).hostname,
                media_type="all",
                limit=20,
                mode="urls_only",
            )
            for m in (res.get("media") or []):
                mu = str(m.get("url") or "")
                if mu and not mu.startswith("blob:") and mu != clean_url:
                    d_try = download_direct_media_url(mu, filename=filename, tab_name=tab_name, output_dir=output_dir)
                    if d_try.get("status") == "success":
                        return d_try
    except Exception:
        pass

    return {"status": "failed", "error": yt_res.get("error") or direct2.get("error") or f"Unable to download media from {clean_url}"}
