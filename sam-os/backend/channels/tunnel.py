from __future__ import annotations

import asyncio
import re
import shutil
from typing import Any, Dict, Optional


_TRYCLOUDFLARE_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)


class QuickTunnelManager:
    """Optional `cloudflared` quick-tunnel subprocess exposing local port 8765 over HTTPS for webhooks."""

    def __init__(self) -> None:
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._reader_task: Optional[asyncio.Task] = None
        self.public_url: str = ""
        self.status: str = "stopped"
        self.last_error: str = ""

    def available_binary(self) -> Optional[str]:
        return shutil.which("cloudflared")

    def get_status(self) -> Dict[str, Any]:
        return {
            "installed": bool(self.available_binary()),
            "binary": self.available_binary() or "",
            "status": self.status,
            "public_url": self.public_url,
            "last_error": self.last_error,
        }

    async def start(self, local_port: int = 8765) -> Dict[str, Any]:
        if self._proc and self._proc.returncode is None and self.public_url:
            return self.get_status()
        bin_path = self.available_binary()
        if not bin_path:
            self.status = "not_installed"
            self.last_error = "`cloudflared` is not installed on PATH. Install cloudflared or enter your custom HTTPS reverse-proxy URL."
            return self.get_status()

        await self.stop()
        self.status = "starting"
        self.last_error = ""
        self.public_url = ""

        self._proc = await asyncio.create_subprocess_exec(
            bin_path,
            "tunnel",
            "--no-autoupdate",
            "--url",
            f"http://127.0.0.1:{int(local_port)}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        ready_ev = asyncio.Event()

        async def _scan_stream(stream: Optional[asyncio.StreamReader]) -> None:
            if not stream:
                return
            while True:
                raw = await stream.readline()
                if not raw:
                    break
                txt = raw.decode("utf-8", errors="replace")
                m = _TRYCLOUDFLARE_RE.search(txt)
                if m and not self.public_url:
                    self.public_url = m.group(0).rstrip("/")
                    self.status = "running"
                    ready_ev.set()

        async def _pump() -> None:
            await asyncio.gather(_scan_stream(self._proc.stdout), _scan_stream(self._proc.stderr))

        self._reader_task = asyncio.create_task(_pump())
        try:
            await asyncio.wait_for(ready_ev.wait(), timeout=15.0)
        except asyncio.TimeoutError:
            if not self.public_url:
                self.status = "error"
                self.last_error = "Timed out waiting for trycloudflare URL."
        return self.get_status()

    async def stop(self) -> Dict[str, Any]:
        if self._proc and self._proc.returncode is None:
            try:
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=3.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
        if self._reader_task and not self._reader_task.done():
            self._reader_task.cancel()
        self._proc = None
        self._reader_task = None
        self.public_url = ""
        self.status = "stopped"
        return self.get_status()


_TUNNEL = QuickTunnelManager()


def get_tunnel_manager() -> QuickTunnelManager:
    return _TUNNEL
