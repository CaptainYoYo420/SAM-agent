from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from channels.adapters.base import BaseChannelAdapter
from channels.models import UnifiedInboundMessage


def _resolve_bridge_dir() -> Path:
    env_dir = os.environ.get("SAM_WA_BRIDGE_DIR", "").strip()
    if env_dir:
        p = Path(env_dir).expanduser()
        if (p / "bridge.mjs").exists():
            return p

    local_dir = Path(__file__).resolve().parent.parent / "wa_bridge"
    if (local_dir / "bridge.mjs").exists():
        return local_dir

    meipass = getattr(sys, "_MEIPASS", None)
    exe_dir = Path(sys.executable).resolve().parent
    frozen_candidates = [
        Path(meipass) / "channels" / "wa_bridge" if meipass else None,
        exe_dir / "channels" / "wa_bridge",
        exe_dir.parent / "channels" / "wa_bridge",
    ]
    for cand in frozen_candidates:
        if cand and (cand / "bridge.mjs").exists():
            return cand
    return local_dir


_BRIDGE_DIR = _resolve_bridge_dir()
_BRIDGE_SCRIPT = _BRIDGE_DIR / "bridge.mjs"


def _resolve_node_bin() -> Optional[str]:
    sam_node = os.environ.get("SAM_NODE_BIN", "").strip()
    if sam_node and Path(sam_node).exists():
        return sam_node

    for name in ("node.exe", "node") if sys.platform == "win32" else ("node",):
        direct = shutil.which(name)
        if direct:
            return direct

    if sys.platform == "win32":
        win_candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "nodejs" / "node.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "nodejs" / "node.exe",
        ]
        for cand in win_candidates:
            if cand.exists():
                return str(cand)
        return None

    nvm_base = Path.home() / ".nvm" / "versions" / "node"
    if nvm_base.exists():
        for d in sorted(nvm_base.iterdir(), reverse=True):
            cand = d / "bin" / "node"
            if cand.exists() and os.access(cand, os.X_OK):
                return str(cand)
    for cand in ("/usr/local/bin/node", "/usr/bin/node"):
        if Path(cand).exists():
            return cand
    return None


def _emit_qr_event(payload: Dict[str, Any]) -> None:
    try:
        from core.live_notepad import get_live_event_hub
        get_live_event_hub().emit("channel_qr_updated", payload)
    except Exception:
        pass


class WhatsAppQRAdapter(BaseChannelAdapter):
    """
    Personal/Small-Team WhatsApp Linked-Device adapter via supervised Baileys Node sidecar.
    Scan the QR code once in SAM UI; credentials persist across restarts under
    ~/.sam/triggers/wa_qr_auth/{trigger_id}/.
    """

    def __init__(self, binding, secrets, on_inbound) -> None:
        super().__init__(binding, secrets, on_inbound)
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._reader_task: Optional[asyncio.Task] = None
        self._stderr_task: Optional[asyncio.Task] = None
        self._pending_sends: Dict[str, asyncio.Future] = {}
        self._pending_groups: Dict[str, asyncio.Future] = {}
        self.qr_data_url: str = ""
        self.qr_raw: str = ""
        self.phone: str = ""
        self.account_name: str = ""

    @property
    def _auth_dir(self) -> Path:
        p = Path.home() / ".sam" / "triggers" / "wa_qr_auth" / self.binding.id
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def _media_root(self) -> Path:
        p = Path.home() / ".sam" / "trigger_sessions" / self.binding.id
        p.mkdir(parents=True, exist_ok=True)
        return p

    def is_bridge_installed(self) -> bool:
        return (_BRIDGE_DIR / "node_modules" / "@whiskeysockets" / "baileys").exists()

    async def start(self) -> None:
        if self._proc and self._proc.returncode is None:
            return
        self._running = True
        self._last_error = ""

        node_bin = _resolve_node_bin()
        if not node_bin:
            self._state = "missing_node"
            self._last_error = "Node.js binary not found on system."
            return
        if not self.is_bridge_installed():
            self._state = "needs_setup"
            self._last_error = f"Run `npm install` in {_BRIDGE_DIR} to enable WhatsApp QR bridge."
            return

        self._state = "starting"
        self.qr_data_url = ""
        self.qr_raw = ""
        try:
            proc_env = os.environ.copy()
            node_name = Path(node_bin).name.lower()
            if (
                os.environ.get("SAM_NODE_RUN_AS_NODE") == "1"
                or "electron" in node_name
                or "sam os" in node_name
                or "sam-os" in node_name
            ):
                proc_env["ELECTRON_RUN_AS_NODE"] = "1"
            import subprocess
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            self._proc = await asyncio.create_subprocess_exec(
                node_bin,
                str(_BRIDGE_SCRIPT),
                str(self._auth_dir),
                str(self._media_root),
                "1" if self.binding.allow_groups else "0",
                "1" if self.binding.allow_self_chat else "0",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=proc_env,
                creationflags=creation_flags,
            )
            self._reader_task = asyncio.create_task(self._read_stdout_loop())
            self._stderr_task = asyncio.create_task(self._read_stderr_loop())
        except Exception as exc:
            self._state = "error"
            self._last_error = str(exc)

    def update_config(self, binding, secrets) -> None:
        super().update_config(binding, secrets)
        if self._proc and self._proc.returncode is None:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self._write_cmd({
                    "cmd": "set_options",
                    "allow_groups": bool(self.binding.allow_groups),
                    "allow_self_chat": bool(self.binding.allow_self_chat),
                }))
            except Exception:
                pass

    async def list_groups(self) -> Dict[str, Any]:
        if not self._proc or self._proc.returncode is not None:
            return {"ok": False, "error": f"WhatsApp QR bridge is {self._state}.", "groups": []}
        req_id = uuid.uuid4().hex[:12]
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._pending_groups[req_id] = fut
        try:
            await self._write_cmd({"cmd": "list_groups", "req_id": req_id})
            return await asyncio.wait_for(fut, timeout=15.0)
        except asyncio.TimeoutError:
            self._pending_groups.pop(req_id, None)
            return {"ok": False, "error": "Timed out loading joined WhatsApp groups.", "groups": []}
        except Exception as exc:
            self._pending_groups.pop(req_id, None)
            return {"ok": False, "error": str(exc), "groups": []}

    async def stop(self) -> None:
        self._running = False
        for fut in list(self._pending_sends.values()):
            if not fut.done():
                fut.set_result({"ok": False, "error": "Adapter stopped"})
        self._pending_sends.clear()
        for fut in list(self._pending_groups.values()):
            if not fut.done():
                fut.set_result({"ok": False, "error": "Adapter stopped", "groups": []})
        self._pending_groups.clear()

        if self._proc and self._proc.returncode is None:
            try:
                await self._write_cmd({"cmd": "stop"})
                await asyncio.wait_for(self._proc.wait(), timeout=2.5)
            except Exception:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
        if self._reader_task and not self._reader_task.done():
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
        if self._stderr_task and not self._stderr_task.done():
            self._stderr_task.cancel()
            try:
                await self._stderr_task
            except asyncio.CancelledError:
                pass
        self._proc = None
        self._reader_task = None
        self._stderr_task = None
        self._state = "stopped"

    def status_info(self) -> Dict[str, Any]:
        info = super().status_info()
        info.update({
            "bridge_installed": self.is_bridge_installed(),
            "qr_data_url": self.qr_data_url,
            "phone": self.phone,
            "account_name": self.account_name,
        })
        return info

    async def _write_cmd(self, payload: Dict[str, Any]) -> None:
        if not self._proc or not self._proc.stdin or self._proc.returncode is not None:
            raise RuntimeError("WhatsApp QR bridge process is not running.")
        line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        self._proc.stdin.write(line)
        await self._proc.stdin.drain()

    async def _read_stdout_loop(self) -> None:
        assert self._proc is not None
        assert self._proc.stdout is not None
        try:
            while self._running:
                raw_line = await self._proc.stdout.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    evt = json.loads(line)
                except Exception:
                    continue
                await self._handle_bridge_event(evt)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._last_error = str(exc)
        finally:
            if self._running and self._state not in ("needs_setup", "missing_node"):
                self._state = "disconnected"

    async def _read_stderr_loop(self) -> None:
        if not self._proc or not self._proc.stderr:
            return
        try:
            while self._running:
                raw_line = await self._proc.stderr.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if line:
                    self._last_error = line[-400:]
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    async def _handle_bridge_event(self, evt: Dict[str, Any]) -> None:
        etype = str(evt.get("type") or "")
        if etype == "qr":
            self.qr_raw = str(evt.get("qr") or "")
            self.qr_data_url = str(evt.get("data_url") or "")
            self._state = "qr_ready"
            _emit_qr_event(self.status_info())
        elif etype == "status":
            st = str(evt.get("status") or "")
            self._state = st or self._state
            if st == "connected":
                self.qr_data_url = ""
                self.qr_raw = ""
                self.phone = str(evt.get("phone") or "")
                self.account_name = str(evt.get("name") or "")
            elif st == "logged_out":
                self.phone = ""
                self.account_name = ""
            _emit_qr_event(self.status_info())
        elif etype == "error":
            self._last_error = str(evt.get("error") or "Bridge error")
            _emit_qr_event(self.status_info())
            try:
                from core.system_logs import record_system_log
                record_system_log(
                    category="chat",
                    source=f"channel:whatsapp_qr:{self.binding.id}",
                    title=f"WhatsApp QR bridge error: {self._last_error[:140]}",
                    level="error",
                    status="bridge_error",
                    details=evt,
                )
            except Exception:
                pass
        elif etype == "send_result":
            req_id = str(evt.get("req_id") or "")
            fut = self._pending_sends.pop(req_id, None)
            if fut and not fut.done():
                fut.set_result(evt)
        elif etype == "groups_list":
            req_id = str(evt.get("req_id") or "")
            fut = self._pending_groups.pop(req_id, None)
            if fut and not fut.done():
                fut.set_result(evt)
        elif etype == "inbound":
            inbound = UnifiedInboundMessage(
                trigger_id=self.binding.id,
                channel="whatsapp_qr",
                message_id=str(evt.get("message_id") or f"waqr_{uuid.uuid4().hex[:10]}"),
                sender_id=str(evt.get("sender_id") or "").strip(),
                sender_name=str(evt.get("sender_name") or "").strip(),
                chat_id=str(evt.get("chat_id") or ""),
                reply_to_id=str(evt.get("reply_to_id") or evt.get("chat_id") or ""),
                text=str(evt.get("text") or "").strip(),
                media_paths=[str(p) for p in (evt.get("media_paths") or []) if p],
                is_group=bool(evt.get("is_group", False)),
                is_from_self=bool(evt.get("is_from_self", False)),
                mentioned_jids=[str(j) for j in (evt.get("mentioned_jids") or []) if j],
                is_mentioned_me=bool(evt.get("is_mentioned_me", False)),
                raw_payload=evt,
                timestamp=time.time(),
            )
            await self.on_inbound(inbound)

    async def send_reply(
        self,
        recipient_id: str,
        text: str,
        attachments: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if not self._proc or self._proc.returncode is not None:
            return {"ok": False, "error": f"WhatsApp QR bridge is {self._state}."}
        req_id = uuid.uuid4().hex[:12]
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._pending_sends[req_id] = fut
        try:
            await self._write_cmd({
                "cmd": "send",
                "req_id": req_id,
                "to": recipient_id,
                "text": text,
                "attachments": attachments or [],
            })
            return await asyncio.wait_for(fut, timeout=25.0)
        except asyncio.TimeoutError:
            self._pending_sends.pop(req_id, None)
            return {"ok": False, "error": "Timed out waiting for WhatsApp QR send acknowledgement."}
        except Exception as exc:
            self._pending_sends.pop(req_id, None)
            return {"ok": False, "error": str(exc)}

    async def logout(self) -> Dict[str, Any]:
        if self._proc and self._proc.returncode is None:
            try:
                await self._write_cmd({"cmd": "logout"})
                return {"ok": True}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        auth_dir = self._auth_dir
        if auth_dir.exists():
            shutil.rmtree(auth_dir, ignore_errors=True)
        self.qr_data_url = ""
        self.phone = ""
        self._state = "logged_out"
        return {"ok": True}
