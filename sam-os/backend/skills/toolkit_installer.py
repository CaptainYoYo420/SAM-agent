from __future__ import annotations

import asyncio
import shutil
from typing import Any
from automation.terminal_runner import TerminalRunner


class ToolkitInstaller:
    """Installs CLI toolkits requested by the user (Google Cloud CLI, Firebase CLI, GitHub CLI, agent-desktop, etc.)."""

    TOOLKIT_SCRIPTS = {
        "agent-desktop": "npm install -g agent-desktop",
        "firebase": "npm install -g firebase-tools",
        "firebase-cli": "npm install -g firebase-tools",
        "gh": "sudo apt-get install -y gh || true",
        "github-cli": "sudo apt-get install -y gh || true",
        "gcloud": "curl https://sdk.cloud.google.com | bash",
        "google-cli": "curl https://sdk.cloud.google.com | bash",
        "google-cloud-cli": "curl https://sdk.cloud.google.com | bash",
        "playwright": "pip install playwright && playwright install chromium",
        "browser-use": "pip install browser-use playwright",
        "ddgs": "pip install ddgs",
        "duckduckgo": "pip install ddgs",
        "jq": "sudo apt-get install -y jq || true",
        "ffmpeg": "sudo apt-get install -y ffmpeg || true",
    }

    def __init__(self) -> None:
        self.runner = TerminalRunner()
        self.agent_desktop_installed = bool(shutil.which("agent-desktop"))

    def check_toolkit(self, name: str) -> bool:
        """Check if toolkit binary is available on PATH."""
        return bool(shutil.which(name))

    async def install_toolkit(self, name: str) -> dict[str, Any]:
        """Install specified toolkit via headless terminal."""
        key = name.lower().strip()
        command = self.TOOLKIT_SCRIPTS.get(key)
        if not command:
            # Try pip or npm install as fallback
            if "npm" in key or "@" in key:
                command = f"npm install -g {name}"
            else:
                command = f"pip install {name} || sudo apt-get install -y {name} || true"

        res = await self.runner.run_command(command, timeout=120.0)
        return {
            "success": res.get("exit_code") == 0,
            "toolkit": name,
            "command": command,
            "stdout": res.get("stdout", ""),
            "stderr": res.get("stderr", ""),
            "exit_code": res.get("exit_code"),
        }
