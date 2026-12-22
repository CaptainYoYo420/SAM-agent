"""Unit tests for cross-platform portability and packaging configuration in SAM OS."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from automation import chrome_connector, os_desktop_compat
from automation.global_commands import GlobalCommandExecutor
from automations.store import get_samtools_extension_dir
from channels.adapters import whatsapp_qr


class CrossPlatformPackagingTests(unittest.TestCase):
    def test_default_shell_executable_windows_vs_linux(self) -> None:
        with mock.patch.object(os_desktop_compat.sys, "platform", "win32"):
            self.assertTrue(os_desktop_compat.is_windows())
            self.assertIsNone(os_desktop_compat.default_shell_executable())

        with mock.patch.object(os_desktop_compat.sys, "platform", "linux"):
            self.assertTrue(os_desktop_compat.is_linux())
            shell = os_desktop_compat.default_shell_executable()
            if Path("/bin/bash").exists():
                self.assertEqual(shell, "/bin/bash")

    def test_chrome_connector_windows_profile_and_display_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                mock.patch.object(chrome_connector.sys, "platform", "win32"),
                mock.patch.dict(os.environ, {"LOCALAPPDATA": tmpdir}, clear=False),
            ):
                profile_dir = chrome_connector.get_actual_profile_dir()
                self.assertEqual(profile_dir, Path(tmpdir) / "Google" / "Chrome" / "User Data")
                debug_dir = chrome_connector.get_debug_profile_dir()
                self.assertEqual(debug_dir, Path(tmpdir) / "sam-chrome-profile")
                # Must not invoke os.getuid or check /tmp/.X11-unix on Windows
                env = chrome_connector.get_display_env()
                self.assertIn("LOCALAPPDATA", env)

    def test_chrome_connector_windows_executable_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            chrome_exe = Path(tmpdir) / "Google" / "Chrome" / "Application" / "chrome.exe"
            chrome_exe.parent.mkdir(parents=True, exist_ok=True)
            chrome_exe.write_bytes(b"MZ")
            with (
                mock.patch.object(chrome_connector.sys, "platform", "win32"),
                mock.patch.object(chrome_connector.shutil, "which", return_value=None),
                mock.patch.dict(os.environ, {"PROGRAMFILES": tmpdir, "PROGRAMFILES(X86)": tmpdir, "LOCALAPPDATA": ""}, clear=False),
            ):
                found = chrome_connector.find_chrome_executable()
                self.assertEqual(Path(found), chrome_exe)

    def test_whatsapp_qr_resolves_electron_as_node_and_bridge_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_electron = Path(tmpdir) / "SAM OS.exe"
            fake_electron.write_bytes(b"MZ")
            fake_bridge = Path(tmpdir) / "wa_bridge"
            fake_bridge.mkdir()
            (fake_bridge / "bridge.mjs").write_text("console.log('ok');", encoding="utf-8")

            with mock.patch.dict(
                os.environ,
                {"SAM_NODE_BIN": str(fake_electron), "SAM_WA_BRIDGE_DIR": str(fake_bridge)},
                clear=False,
            ):
                self.assertEqual(Path(whatsapp_qr._resolve_node_bin()), fake_electron)
                self.assertEqual(whatsapp_qr._resolve_bridge_dir(), fake_bridge)

    def test_samtools_extension_env_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ext_dir = Path(tmpdir) / "samtools-extension"
            ext_dir.mkdir()
            (ext_dir / "manifest.json").write_text("{}", encoding="utf-8")
            with mock.patch.dict(os.environ, {"SAM_EXTENSION_DIR": str(ext_dir)}, clear=False):
                self.assertEqual(get_samtools_extension_dir(), ext_dir)

    def test_terminal_command_passes_os_shell_executable(self) -> None:
        handler = GlobalCommandExecutor()
        fake_proc = mock.Mock(returncode=0, stdout="ok", stderr="")
        with (
            mock.patch.object(os_desktop_compat.sys, "platform", "win32"),
            mock.patch("subprocess.run", return_value=fake_proc) as run_mock,
        ):
            res = handler.handle_terminal_command(["echo hi"])
            self.assertEqual(res["status"], "success")
            self.assertIsNone(run_mock.call_args.kwargs["executable"])

    def test_package_json_and_icon_assets_ready(self) -> None:
        sam_os_dir = Path(__file__).resolve().parent.parent
        pkg = json.loads((sam_os_dir / "package.json").read_text(encoding="utf-8"))
        self.assertIn("build", pkg)
        self.assertIn("electron-builder", pkg["devDependencies"])
        self.assertTrue((sam_os_dir / "resources" / "icon.ico").exists())
        self.assertTrue((sam_os_dir / "resources" / "icon.png").exists())
        self.assertTrue((sam_os_dir / "backend" / "sam-server.spec").exists())
        self.assertTrue((sam_os_dir / "firebase-admin" / "firestore.rules").exists())
        self.assertTrue((sam_os_dir / "firebase-admin" / "dist" / "index.html").exists())
        self.assertTrue((sam_os_dir / ".gitignore").exists())

    def test_backend_access_gate_enforcement(self) -> None:
        from fastapi.testclient import TestClient
        with mock.patch.dict(
            os.environ,
            {"SAM_ACCESS_LOCK_ENABLED": "1", "SAM_ACCESS_TOKEN": "test-gate-secret-123"},
            clear=False,
        ):
            import importlib
            import server as server_mod
            importlib.reload(server_mod)
            client = TestClient(server_mod.app)

            # While locked: /health allowed, functional endpoint blocked with 403
            r_health = client.get("/health")
            self.assertEqual(r_health.status_code, 200)
            self.assertEqual(r_health.json()["status"], "ok")
            r_locked = client.get("/api/system-logs")
            self.assertEqual(r_locked.status_code, 403)

            # Wrong secret rejected
            r_bad_secret = client.post(
                "/auth/access-gate",
                json={"unlocked": True, "email": "attacker@gmail.com"},
                headers={"X-SAM-Gate-Secret": "wrong"},
            )
            self.assertEqual(r_bad_secret.status_code, 403)

            # Correct secret unlocks, then revoking re-locks immediately
            r_unlock = client.post(
                "/auth/access-gate",
                json={"unlocked": True, "email": "admin@example.com", "role": "admin"},
                headers={"X-SAM-Gate-Secret": "test-gate-secret-123"},
            )
            self.assertEqual(r_unlock.status_code, 200)
            self.assertEqual(client.get("/api/system-logs").status_code, 200)

            r_relock = client.post(
                "/auth/access-gate",
                json={"unlocked": False},
                headers={"X-SAM-Gate-Secret": "test-gate-secret-123"},
            )
            self.assertEqual(r_relock.status_code, 200)
            self.assertEqual(client.get("/api/system-logs").status_code, 403)

            # Reset env state cleanly
            os.environ.pop("SAM_ACCESS_LOCK_ENABLED", None)
            os.environ.pop("SAM_ACCESS_TOKEN", None)
            importlib.reload(server_mod)


if __name__ == "__main__":
    unittest.main()
