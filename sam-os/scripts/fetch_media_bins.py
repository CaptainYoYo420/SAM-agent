"""Download static ffmpeg & ffprobe binaries into sam-os/resources/bin/ for bundled installs."""

from __future__ import annotations

import os
import platform
import shutil
import stat
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path


def _target_bin_dir() -> Path:
    d = Path(__file__).resolve().parent.parent / "resources" / "bin"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _download(url: str, dest: Path) -> None:
    print(f"[fetch_media_bins] Downloading {url} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "SAM-OS-Build/9.1"})
    with urllib.request.urlopen(req, timeout=180) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out)


def _ensure_exec(p: Path) -> None:
    if sys.platform != "win32" and p.exists():
        p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def main() -> int:
    bin_dir = _target_bin_dir()
    sys_name = platform.system().lower()
    is_win = sys_name == "windows"
    ext = ".exe" if is_win else ""
    ffmpeg_out = bin_dir / f"ffmpeg{ext}"
    ffprobe_out = bin_dir / f"ffprobe{ext}"

    if ffmpeg_out.exists() and ffprobe_out.exists() and ffmpeg_out.stat().st_size > 1_000_000 and ffprobe_out.stat().st_size > 1_000_000:
        print(f"[fetch_media_bins] Bundled binaries already present in {bin_dir}")
        return 0

    machine = platform.machine().lower()
    with tempfile.TemporaryDirectory(prefix="sam_ffmpeg_") as tmp_s:
        tmp = Path(tmp_s)
        if is_win:
            url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
            arc = tmp / "ffmpeg.zip"
            _download(url, arc)
            with zipfile.ZipFile(arc, "r") as zf:
                for name in zf.namelist():
                    low = name.replace("\\", "/").lower()
                    if low.endswith("/bin/ffmpeg.exe"):
                        with zf.open(name) as src, open(ffmpeg_out, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                    elif low.endswith("/bin/ffprobe.exe"):
                        with zf.open(name) as src, open(ffprobe_out, "wb") as dst:
                            shutil.copyfileobj(src, dst)
        elif sys_name == "linux" and machine in ("x86_64", "amd64"):
            arc = tmp / "ffmpeg.tar.xz"
            for url in (
                "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz",
                "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz",
            ):
                try:
                    _download(url, arc)
                    if arc.exists() and arc.stat().st_size > 10_000_000:
                        break
                except Exception as dl_err:
                    print(f"[fetch_media_bins] Mirror failed ({url}): {dl_err}")
            with tarfile.open(arc, "r:xz") as tf:
                for member in tf.getmembers():
                    base = Path(member.name).name
                    if base in ("ffmpeg", "ffprobe") and member.isfile():
                        src = tf.extractfile(member)
                        if src is None:
                            continue
                        target = ffmpeg_out if base == "ffmpeg" else ffprobe_out
                        with open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        _ensure_exec(target)
        elif sys_name == "linux" and machine in ("aarch64", "arm64"):
            arc = tmp / "ffmpeg.tar.xz"
            for url in (
                "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linuxarm64-gpl.tar.xz",
                "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-arm64-static.tar.xz",
            ):
                try:
                    _download(url, arc)
                    if arc.exists() and arc.stat().st_size > 10_000_000:
                        break
                except Exception as dl_err:
                    print(f"[fetch_media_bins] Mirror failed ({url}): {dl_err}")
            with tarfile.open(arc, "r:xz") as tf:
                for member in tf.getmembers():
                    base = Path(member.name).name
                    if base in ("ffmpeg", "ffprobe") and member.isfile():
                        src = tf.extractfile(member)
                        if src is None:
                            continue
                        target = ffmpeg_out if base == "ffmpeg" else ffprobe_out
                        with open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        _ensure_exec(target)
        elif sys_name == "darwin":
            for tool, out_p in (("ffmpeg", ffmpeg_out), ("ffprobe", ffprobe_out)):
                if not out_p.exists():
                    found = shutil.which(tool)
                    if found:
                        shutil.copy2(found, out_p)
                        _ensure_exec(out_p)
        else:
            print(f"[fetch_media_bins] Unsupported platform ({sys_name}/{machine}) for auto-download.", file=sys.stderr)
            return 1

    if not ffmpeg_out.exists() or not ffprobe_out.exists():
        print("[fetch_media_bins] ERROR: ffmpeg or ffprobe missing after fetch.", file=sys.stderr)
        return 1

    print(
        f"[fetch_media_bins] Ready: ffmpeg={ffmpeg_out.stat().st_size // 1024 // 1024}MB, "
        f"ffprobe={ffprobe_out.stat().st_size // 1024 // 1024}MB -> {bin_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
