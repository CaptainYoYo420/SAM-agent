"""Native llama.cpp (llama-server) binary manager & OpenAI-compatible subprocess runner.

Supports cross-platform CPU and NVIDIA CUDA prebuilt releases from `ggml-org/llama.cpp`
stored in user-writable `~/.sam/engines/llama_cpp/{cuda|cpu}/` so frozen Windows (.exe)
and Linux (.deb/.AppImage) builds never rely on `sys.executable -m pip` or C++ compilers.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

try:
    from core.platform_utils import get_sam_home_dir, is_windows, resolve_tool_binary, subprocess_kwargs
except ImportError:
    from backend.core.platform_utils import get_sam_home_dir, is_windows, resolve_tool_binary, subprocess_kwargs

logger = logging.getLogger(__name__)

_GITHUB_RELEASES_URL = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15"
_ACTIVE_SERVERS: set["NativeLlamaServer"] = set()
_ACTIVE_SERVERS_LOCK = threading.Lock()


def _cleanup_all_native_servers() -> None:
    with _ACTIVE_SERVERS_LOCK:
        servers = list(_ACTIVE_SERVERS)
    for srv in servers:
        try:
            srv.close()
        except Exception:
            pass


atexit.register(_cleanup_all_native_servers)


def _ssl_verify_param() -> Any:
    try:
        import certifi
        ca = certifi.where()
        if ca and os.path.isfile(ca):
            return ca
    except Exception:
        pass
    return True


def get_llama_engines_root() -> Path:
    root = get_sam_home_dir() / "engines" / "llama_cpp"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _server_exe_name() -> str:
    return "llama-server.exe" if is_windows() else "llama-server"


def _find_nvidia_smi() -> Optional[str]:
    direct = resolve_tool_binary("nvidia-smi")
    if direct:
        return direct
    if is_windows():
        win_root = os.environ.get("SystemRoot", r"C:\Windows")
        prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        for cand in (
            Path(win_root) / "System32" / "nvidia-smi.exe",
            Path(prog_files) / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe",
        ):
            if cand.is_file():
                return str(cand)
    else:
        for cand in (
            Path("/usr/bin/nvidia-smi"),
            Path("/usr/local/nvidia/bin/nvidia-smi"),
        ):
            if cand.is_file():
                return str(cand)
    return None


def _parse_cuda_version_tuple(raw: str) -> Optional[Tuple[int, int]]:
    m = re.search(r"(\d+)\.(\d+)", str(raw or ""))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def detect_nvidia_gpus() -> Dict[str, Any]:
    """Detect NVIDIA GPUs, VRAM, driver version, and max supported CUDA runtime via nvidia-smi."""
    gpus: List[Dict[str, Any]] = []
    cuda_version = ""
    smi_bin = _find_nvidia_smi()
    if smi_bin:
        try:
            proc = subprocess.run(
                [smi_bin, "--query-gpu=name,memory.total,memory.free,driver_version", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=4.0,
                **subprocess_kwargs(),
            )
            if proc.returncode == 0 and (proc.stdout or "").strip():
                for line in proc.stdout.strip().splitlines():
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) >= 3:
                        gpus.append({
                            "name": parts[0],
                            "vram_total_mb": int(float(parts[1])) if parts[1].replace(".", "", 1).isdigit() else 0,
                            "vram_free_mb": int(float(parts[2])) if parts[2].replace(".", "", 1).isdigit() else 0,
                            "driver_version": parts[3] if len(parts) > 3 else "",
                        })
        except Exception as e:
            logger.debug(f"nvidia-smi GPU query warning: {e}")

        if gpus:
            try:
                hdr = subprocess.run(
                    [smi_bin],
                    capture_output=True,
                    text=True,
                    timeout=4.0,
                    **subprocess_kwargs(),
                )
                m = re.search(r"CUDA Version:\s*([0-9]+\.[0-9]+)", (hdr.stdout or "") + "\n" + (hdr.stderr or ""))
                if m:
                    cuda_version = m.group(1)
            except Exception:
                pass

    return {
        "has_nvidia_gpu": len(gpus) > 0,
        "gpus": gpus,
        "cuda_version": cuda_version,
        "nvidia_smi_path": smi_bin or "",
    }


def _arch_tag() -> str:
    mach = (platform.machine() or "").lower()
    if mach in ("arm64", "aarch64"):
        return "arm64"
    return "x64"


def _bundled_engine_dir(variant: str) -> Optional[Path]:
    env_dir = os.environ.get("SAM_LLAMA_DIR", "").strip()
    cands: List[Optional[Path]] = [
        Path(env_dir).expanduser() if env_dir else None,
        Path(sys._MEIPASS) / "llama_cpp" / variant if getattr(sys, "_MEIPASS", None) else None,
        Path(sys.executable).resolve().parent / "llama_cpp" / variant if sys.executable else None,
        Path(sys.executable).resolve().parent.parent / "llama_cpp" / variant if sys.executable else None,
    ]
    for d in cands:
        if d and (d / _server_exe_name()).is_file():
            return d
    return None


def get_installed_native_runtime(variant: str) -> Optional[Dict[str, Any]]:
    """Return metadata if a native `llama-server` runtime for `variant` ('cuda' | 'cpu') is ready."""
    v_dir = get_llama_engines_root() / variant
    exe = v_dir / _server_exe_name()
    if not exe.is_file():
        bundled = _bundled_engine_dir(variant)
        if bundled is not None:
            b_exe = bundled / _server_exe_name()
            return {
                "variant": variant,
                "dir": str(bundled),
                "server_path": str(b_exe),
                "tag": "bundled",
                "cuda_version": "",
            }
        return None

    meta_file = v_dir / "runtime.json"
    meta: Dict[str, Any] = {}
    if meta_file.is_file():
        try:
            parsed = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                meta = parsed
        except Exception:
            meta = {}
    return {
        "variant": variant,
        "dir": str(v_dir),
        "server_path": str(exe),
        "tag": str(meta.get("tag") or "installed"),
        "cuda_version": str(meta.get("cuda_version") or ""),
    }


def _select_assets_for_platform(variant: str, driver_cuda_str: str = "") -> Tuple[str, List[Dict[str, Any]], str]:
    """Query recent ggml-org/llama.cpp releases and pick the best matching binary + cudart assets."""
    resp = requests.get(
        _GITHUB_RELEASES_URL,
        headers={"User-Agent": "SAM-OS/9.1", "Accept": "application/vnd.github+json"},
        timeout=20.0,
        verify=_ssl_verify_param(),
    )
    resp.raise_for_status()
    releases = resp.json()
    if not isinstance(releases, list):
        raise RuntimeError("Unexpected response from GitHub releases API for llama.cpp.")

    arch = _arch_tag()
    os_key = "win" if is_windows() else ("macos" if sys.platform == "darwin" else "ubuntu")
    driver_ver = _parse_cuda_version_tuple(driver_cuda_str) or (12, 4)

    for rel in releases:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or "").strip()
        assets = rel.get("assets") or []
        if not tag or not assets:
            continue

        if variant == "cpu":
            if os_key == "win":
                pat = re.compile(rf"^llama-{re.escape(tag)}-bin-win-cpu-{arch}\.zip$", re.IGNORECASE)
            elif os_key == "macos":
                pat = re.compile(rf"^llama-{re.escape(tag)}-bin-macos-{arch}\.tar\.gz$", re.IGNORECASE)
            else:
                pat = re.compile(rf"^llama-{re.escape(tag)}-bin-ubuntu-{arch}\.tar\.gz$", re.IGNORECASE)
            hit = next((a for a in assets if pat.match(str(a.get("name") or ""))), None)
            if hit:
                return tag, [hit], ""
            continue

        if os_key not in ("win", "ubuntu"):
            continue

        ext = "zip" if os_key == "win" else "tar.gz"
        cuda_pat = re.compile(
            rf"^llama-{re.escape(tag)}-bin-{os_key}-cuda-(\d+\.\d+)-{arch}\.{re.escape(ext)}$",
            re.IGNORECASE,
        )
        cuda_candidates: List[Tuple[Tuple[int, int], str, Dict[str, Any]]] = []
        for a in assets:
            m = cuda_pat.match(str(a.get("name") or ""))
            if m:
                ver_str = m.group(1)
                vt = _parse_cuda_version_tuple(ver_str) or (0, 0)
                cuda_candidates.append((vt, ver_str, a))
        if not cuda_candidates:
            continue

        # Match highest CUDA build compatible with installed driver (prefer 12.x if driver < 13.5)
        compatible = [c for c in cuda_candidates if c[0] <= driver_ver]
        if compatible:
            compatible.sort(key=lambda c: c[0], reverse=True)
            _, chosen_ver, main_asset = compatible[0]
        else:
            cuda_candidates.sort(key=lambda c: c[0])
            _, chosen_ver, main_asset = cuda_candidates[0]

        chosen_assets = [main_asset]
        cudart_pat = re.compile(
            rf"^cudart-llama(?:-[^-]+)?-bin-{os_key}-cuda-{re.escape(chosen_ver)}-{arch}\.{re.escape(ext)}$",
            re.IGNORECASE,
        )
        cudart_asset = next((a for a in assets if cudart_pat.match(str(a.get("name") or ""))), None)
        if cudart_asset:
            chosen_assets.append(cudart_asset)
        return tag, chosen_assets, chosen_ver

    raise RuntimeError(f"No compatible llama.cpp '{variant}' release asset found for {os_key}-{arch}.")


def _extract_archive_flat(archive_path: Path, dest_dir: Path) -> None:
    """Extract zip or tar.gz archive and place binaries/libraries in dest_dir for clean DLL lookup."""
    with tempfile.TemporaryDirectory(prefix="sam_llama_extract_") as tmp_str:
        tmp_dir = Path(tmp_str)
        name_low = archive_path.name.lower()
        if name_low.endswith(".zip"):
            with zipfile.ZipFile(archive_path, "r") as zf:
                zf.extractall(tmp_dir)
        else:
            with tarfile.open(archive_path, "r:*") as tf:
                tf.extractall(tmp_dir)

        exe_name = _server_exe_name()
        exe_matches = list(tmp_dir.rglob(exe_name))
        if exe_matches:
            src_root = exe_matches[0].parent
            for item in src_root.iterdir():
                target = dest_dir / item.name
                if item.is_file() or item.is_symlink():
                    if target.exists() or target.is_symlink():
                        target.unlink()
                    shutil.copy2(item, target, follow_symlinks=False)
                elif item.is_dir():
                    if target.exists():
                        shutil.rmtree(target, ignore_errors=True)
                    shutil.copytree(item, target, symlinks=True)
        else:
            # Supporting archive such as cudart-llama-*.zip/tar.gz
            for f in tmp_dir.rglob("*"):
                if f.is_file() or f.is_symlink():
                    target = dest_dir / f.name
                    if target.exists() or target.is_symlink():
                        target.unlink()
                    shutil.copy2(f, target, follow_symlinks=False)

    if not is_windows():
        for bin_name in ("llama-server", "llama-cli"):
            p = dest_dir / bin_name
            if p.is_file():
                p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _smoke_test_server_binary(server_bin: Path) -> None:
    env = dict(os.environ)
    if not is_windows():
        prev_ld = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{server_bin.parent}:{prev_ld}" if prev_ld else str(server_bin.parent)
    proc = subprocess.run(
        [str(server_bin), "--version"],
        capture_output=True,
        text=True,
        timeout=15.0,
        cwd=str(server_bin.parent),
        env=env,
        **subprocess_kwargs(),
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        raise RuntimeError(f"llama-server binary smoke check failed: {err[:400]}")


class LlamaRuntimeInstaller:
    """Downloads and installs official prebuilt CPU / CUDA llama.cpp runtimes cleanly into ~/.sam."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._active_variant_job: Dict[str, str] = {}

    def get_status(self, job_id: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if job_id and job_id in self._jobs:
                return dict(self._jobs[job_id])
            active = [dict(j) for j in self._jobs.values() if j.get("status") in ("starting", "downloading", "extracting")]
            latest = list(self._jobs.values())[-1] if self._jobs else None
            return {
                "active_jobs": active,
                "latest_job": dict(latest) if latest else None,
            }

    def install_sync(self, variant: str = "cuda", driver_cuda_str: str = "", job: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Download, extract, and verify `variant` ('cuda' | 'cpu') into ~/.sam/engines/llama_cpp/<variant>."""
        clean_var = "cuda" if str(variant).lower().strip() == "cuda" else "cpu"
        if not driver_cuda_str and clean_var == "cuda":
            driver_cuda_str = detect_nvidia_gpus().get("cuda_version", "")

        if job is not None:
            job["status"] = "starting"
            job["stage"] = "Resolving latest llama.cpp release..."

        tag, assets, chosen_cuda = _select_assets_for_platform(clean_var, driver_cuda_str=driver_cuda_str)
        target_dir = get_llama_engines_root() / clean_var
        staging_dir = get_llama_engines_root() / f".staging_{clean_var}_{int(time.time())}"
        staging_dir.mkdir(parents=True, exist_ok=True)

        total_bytes = sum(int(a.get("size") or 0) for a in assets)
        downloaded_so_far = 0
        if job is not None:
            job["tag"] = tag
            job["cuda_version"] = chosen_cuda
            job["total_bytes"] = total_bytes
            job["status"] = "downloading"

        verify = _ssl_verify_param()
        try:
            with tempfile.TemporaryDirectory(prefix="sam_llama_dl_") as dl_tmp:
                for asset in assets:
                    aname = str(asset.get("name") or "llama_asset.bin")
                    aurl = str(asset.get("browser_download_url") or "")
                    if job is not None:
                        job["stage"] = f"Downloading {aname}..."
                        job["current_asset"] = aname

                    arch_file = Path(dl_tmp) / aname
                    with requests.get(
                        aurl,
                        stream=True,
                        timeout=(15.0, 120.0),
                        headers={"User-Agent": "SAM-OS/9.1"},
                        verify=verify,
                    ) as r:
                        r.raise_for_status()
                        with open(arch_file, "wb") as f:
                            for chunk in r.iter_content(chunk_size=1024 * 512):
                                if chunk:
                                    f.write(chunk)
                                    downloaded_so_far += len(chunk)
                                    if job is not None:
                                        job["downloaded_bytes"] = downloaded_so_far
                                        if total_bytes > 0:
                                            job["progress_pct"] = round(min(98.0, (downloaded_so_far / total_bytes) * 100.0), 1)

                    if job is not None:
                        job["status"] = "extracting"
                        job["stage"] = f"Extracting {aname}..."
                    _extract_archive_flat(arch_file, staging_dir)

            server_bin = staging_dir / _server_exe_name()
            if not server_bin.is_file():
                raise RuntimeError(f"Expected '{_server_exe_name()}' was not found inside release archive.")

            if job is not None:
                job["stage"] = "Verifying llama-server binary..."
            _smoke_test_server_binary(server_bin)

            meta = {
                "variant": clean_var,
                "tag": tag,
                "cuda_version": chosen_cuda,
                "server_path": str(target_dir / _server_exe_name()),
                "assets": [str(a.get("name") or "") for a in assets],
                "installed_at": int(time.time()),
            }
            (staging_dir / "runtime.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

            # Preserve old runtime until replacement succeeds cleanly
            backup_dir = get_llama_engines_root() / f".backup_{clean_var}_{int(time.time())}"
            if target_dir.exists():
                target_dir.rename(backup_dir)
            try:
                staging_dir.rename(target_dir)
            except Exception:
                if backup_dir.exists() and not target_dir.exists():
                    backup_dir.rename(target_dir)
                raise
            finally:
                if backup_dir.exists():
                    shutil.rmtree(backup_dir, ignore_errors=True)

            if job is not None:
                job["status"] = "completed"
                job["progress_pct"] = 100.0
                job["stage"] = f"Installed llama.cpp {tag} ({clean_var.upper()})"
            return get_installed_native_runtime(clean_var) or meta
        except Exception as exc:
            shutil.rmtree(staging_dir, ignore_errors=True)
            if job is not None:
                job["status"] = "failed"
                job["error"] = str(exc)
                job["stage"] = f"Failed: {exc}"
            raise

    def start_background_install(self, variant: str = "cuda", driver_cuda_str: str = "") -> Dict[str, Any]:
        clean_var = "cuda" if str(variant).lower().strip() == "cuda" else "cpu"
        with self._lock:
            existing_id = self._active_variant_job.get(clean_var)
            if existing_id and existing_id in self._jobs:
                existing = self._jobs[existing_id]
                if existing.get("status") in ("starting", "downloading", "extracting"):
                    return dict(existing)

            job_id = f"llama_{clean_var}_{int(time.time() * 1000)}"
            job: Dict[str, Any] = {
                "job_id": job_id,
                "variant": clean_var,
                "status": "starting",
                "stage": "Queued...",
                "progress_pct": 0.0,
                "downloaded_bytes": 0,
                "total_bytes": 0,
                "tag": "",
                "cuda_version": driver_cuda_str,
                "error": None,
            }
            self._jobs[job_id] = job
            self._active_variant_job[clean_var] = job_id

        def _worker() -> None:
            try:
                self.install_sync(variant=clean_var, driver_cuda_str=driver_cuda_str, job=job)
            except Exception as exc:
                logger.error(f"Native llama.cpp ({clean_var}) install failed: {exc}")

        threading.Thread(target=_worker, daemon=True).start()
        return dict(job)


_RUNTIME_INSTALLER = LlamaRuntimeInstaller()


def get_runtime_installer() -> LlamaRuntimeInstaller:
    return _RUNTIME_INSTALLER


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class NativeLlamaServer:
    """Manages a local `llama-server` subprocess exposing OpenAI-compatible `.create_chat_completion()`."""

    def __init__(
        self,
        server_bin: Path,
        model_path: Path,
        n_ctx: int = 4096,
        n_threads: int = 4,
        n_gpu_layers: int = 0,
        flash_attn: bool = True,
        kv_cache_type: str = "q8_0",
    ) -> None:
        self.server_bin = Path(server_bin)
        self.model_path = Path(model_path)
        self.port = _pick_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._proc: Optional[subprocess.Popen[str]] = None
        self._log_tail: List[str] = []

        self._launch_with_fallback(
            n_ctx=n_ctx,
            n_threads=n_threads,
            n_gpu_layers=n_gpu_layers,
            flash_attn=flash_attn,
            kv_cache_type=kv_cache_type,
        )
        with _ACTIVE_SERVERS_LOCK:
            _ACTIVE_SERVERS.add(self)

    def _build_cmd(
        self,
        n_ctx: int,
        n_threads: int,
        n_gpu_layers: int,
        flash_attn: bool,
        kv_cache_type: str,
        include_optional_kv: bool = True,
        include_fa: bool = True,
    ) -> List[str]:
        cmd = [
            str(self.server_bin),
            "-m",
            str(self.model_path),
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "-c",
            str(n_ctx),
            "-ngl",
            str(n_gpu_layers),
            "--jinja",
        ]
        if n_threads > 0:
            cmd.extend(["-t", str(n_threads)])
        if include_fa and flash_attn:
            cmd.extend(["-fa", "on"])
        if include_optional_kv and kv_cache_type in ("q8_0", "q4_0", "f16"):
            cmd.extend(["--cache-type-k", kv_cache_type, "--cache-type-v", kv_cache_type])
        return cmd

    def _pump_logs(self, proc: subprocess.Popen[str]) -> None:
        if not proc.stdout:
            return
        try:
            for line in proc.stdout:
                s = line.rstrip()
                if s:
                    self._log_tail.append(s)
                    if len(self._log_tail) > 80:
                        self._log_tail.pop(0)
        except Exception:
            pass

    def _start_and_wait(self, cmd: List[str], timeout_sec: float = 120.0) -> None:
        env = dict(os.environ)
        if not is_windows():
            prev_ld = env.get("LD_LIBRARY_PATH", "")
            env["LD_LIBRARY_PATH"] = f"{self.server_bin.parent}:{prev_ld}" if prev_ld else str(self.server_bin.parent)

        self._log_tail = []
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(self.server_bin.parent),
            env=env,
            **subprocess_kwargs(),
        )
        threading.Thread(target=self._pump_logs, args=(self._proc,), daemon=True).start()

        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            if self._proc.poll() is not None:
                tail = "\n".join(self._log_tail[-12:])
                raise RuntimeError(
                    f"llama-server exited early (code {self._proc.returncode}): {tail or 'no output'}"
                )
            try:
                r = requests.get(f"{self.base_url}/health", timeout=1.5)
                if r.status_code == 200:
                    return
            except requests.RequestException:
                pass
            time.sleep(0.35)

        self.close()
        raise TimeoutError(f"llama-server timed out loading '{self.model_path.name}' on port {self.port}.")

    def _launch_with_fallback(
        self,
        n_ctx: int,
        n_threads: int,
        n_gpu_layers: int,
        flash_attn: bool,
        kv_cache_type: str,
    ) -> None:
        attempts = [
            (True, True),
            (True, False),
            (False, False),
        ]
        last_exc: Optional[Exception] = None
        for inc_kv, inc_fa in attempts:
            self.port = _pick_free_port()
            self.base_url = f"http://127.0.0.1:{self.port}"
            cmd = self._build_cmd(
                n_ctx=n_ctx,
                n_threads=n_threads,
                n_gpu_layers=n_gpu_layers,
                flash_attn=flash_attn,
                kv_cache_type=kv_cache_type,
                include_optional_kv=inc_kv,
                include_fa=inc_fa,
            )
            try:
                self._start_and_wait(cmd)
                return
            except Exception as exc:
                last_exc = exc
                self.close()
        if last_exc:
            raise last_exc

    def create_chat_completion(
        self,
        messages: List[Dict[str, Any]],
        temperature: float = 0.5,
        max_tokens: int = 2048,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"

        resp = requests.post(
            f"{self.base_url}/v1/chat/completions",
            json=payload,
            timeout=180.0,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"llama-server HTTP {resp.status_code}: {resp.text[:350]}")
        return resp.json()

    def close(self) -> None:
        with _ACTIVE_SERVERS_LOCK:
            _ACTIVE_SERVERS.discard(self)
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=4.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
