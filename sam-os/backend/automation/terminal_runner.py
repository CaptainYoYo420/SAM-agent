from __future__ import annotations

import asyncio
import os
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any


class TerminalRunner:
    """Internal Embedded Terminal Runner for SAM.

    Executes shell commands, scripts, and processes silently in the background
    without spawning popup GUI terminal windows on the user's desktop.
    Maintains output buffers and supports interactive command dispatch.
    """

    def __init__(self, default_cwd: str | None = None) -> None:
        self._cwd = str(Path(default_cwd or os.getcwd()).resolve())
        self._history: list[dict[str, Any]] = []
        self._max_history = 100

    @property
    def current_directory(self) -> str:
        return self._cwd

    def set_directory(self, path: str) -> bool:
        resolved = Path(path).resolve()
        if resolved.is_dir():
            self._cwd = str(resolved)
            return True
        return False

    def run(self, command: str, timeout: float = 60.0, cwd: str | None = None) -> dict[str, Any]:
        """Synchronously execute a shell command (safe for Code-Mode automation scripts)."""
        exec_cwd = cwd or self._cwd
        start = time.time()
        try:
            res = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=timeout, cwd=exec_cwd)
            ret = {
                "command": command,
                "stdout": res.stdout,
                "stderr": res.stderr,
                "exit_code": res.returncode,
                "cwd": exec_cwd,
                "duration_sec": round(time.time() - start, 3),
                "success": res.returncode == 0,
            }
            self._record_history(ret)
            return ret
        except subprocess.TimeoutExpired:
            return {"command": command, "stdout": "", "stderr": f"Timeout after {timeout}s", "exit_code": -1, "success": False}
        except Exception as e:
            return {"command": command, "stdout": "", "stderr": str(e), "exit_code": -1, "success": False}

    def run_sync(self, command: str, timeout: float = 60.0, cwd: str | None = None) -> dict[str, Any]:
        """Alias for synchronous run."""
        return self.run(command, timeout=timeout, cwd=cwd)

    async def run_command(
        self,
        command: str,
        timeout: float = 60.0,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Execute a command in the internal headless shell."""
        exec_cwd = cwd or self._cwd
        start_time = time.time()

        # Handle directory change commands internally
        stripped = command.strip()
        if stripped.startswith("cd "):
            target = stripped[3:].strip().strip('"').strip("'")
            new_path = Path(exec_cwd) / target if not os.path.isabs(target) else Path(target)
            if new_path.is_dir():
                self._cwd = str(new_path.resolve())
                result = {
                    "command": command,
                    "stdout": f"Directory changed to: {self._cwd}",
                    "stderr": "",
                    "exit_code": 0,
                    "cwd": self._cwd,
                    "duration_sec": round(time.time() - start_time, 3),
                    "success": True,
                }
                self._record_history(result)
                return result
            else:
                result = {
                    "command": command,
                    "stdout": "",
                    "stderr": f"cd: directory not found: {target}",
                    "exit_code": 1,
                    "cwd": self._cwd,
                    "duration_sec": round(time.time() - start_time, 3),
                    "success": False,
                }
                self._record_history(result)
                return result

        # Merge environment
        merged_env = dict(os.environ)
        if env:
            merged_env.update(env)
        merged_env["PYTHONUNBUFFERED"] = "1"

        try:
            # Run using the system shell (/bin/bash or /bin/sh)
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=exec_cwd,
                env=merged_env,
            )

            try:
                stdout_data, stderr_data = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=timeout,
                )
                stdout_str = stdout_data.decode("utf-8", errors="replace")
                stderr_str = stderr_data.decode("utf-8", errors="replace")
                exit_code = proc.returncode or 0
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                    await proc.communicate()
                except Exception:
                    pass
                stdout_str = ""
                stderr_str = f"Command timed out after {timeout} seconds."
                exit_code = -1

            duration = round(time.time() - start_time, 3)
            result = {
                "command": command,
                "stdout": stdout_str,
                "stderr": stderr_str,
                "exit_code": exit_code,
                "cwd": self._cwd,
                "duration_sec": duration,
                "success": exit_code == 0,
            }
            self._record_history(result)
            return result

        except Exception as e:
            duration = round(time.time() - start_time, 3)
            result = {
                "command": command,
                "stdout": "",
                "stderr": str(e),
                "exit_code": 1,
                "cwd": self._cwd,
                "duration_sec": duration,
                "success": False,
            }
            self._record_history(result)
            return result

    def get_history(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._history[-limit:]

    def clear_history(self) -> None:
        self._history.clear()

    def _record_history(self, entry: dict[str, Any]) -> None:
        self._history.append(entry)
        if len(self._history) > self._max_history:
            self._history.pop(0)
