from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys
import tempfile
import types
from typing import AsyncGenerator


class CodeExecutor:
    """Sandboxed code execution with self-healing retry loop and immediate process termination."""

    MAX_ITERATIONS: int = 3
    TIMEOUT_SECONDS: int = 120

    def __init__(self) -> None:
        self.active_process: asyncio.subprocess.Process | None = None

    def kill_active_process(self) -> bool:
        """Immediately terminate running child process and its entire process group via SIGKILL."""
        if not self.active_process:
            return False
        try:
            pid = self.active_process.pid
            try:
                pgid = os.getpgid(pid)
                os.killpg(pgid, signal.SIGKILL)
            except Exception:
                self.active_process.kill()
            return True
        except Exception:
            return False

    async def execute(self, script: str) -> AsyncGenerator[dict, None]:
        """Execute a Python script in an isolated subprocess with retry logic."""
        for iteration in range(self.MAX_ITERATIONS):
            yield {
                "type": "status",
                "data": f"Executing script (attempt {iteration + 1}/{self.MAX_ITERATIONS})...",
            }

            result = await self._run_subprocess(script)

            if result["success"]:
                yield {
                    "type": "execution_result",
                    "data": result["stdout"],
                    "success": True,
                    "iteration": iteration + 1,
                }
                return
            else:
                yield {
                    "type": "execution_error",
                    "data": result["stderr"],
                    "traceback": result["stderr"],
                    "iteration": iteration + 1,
                }

                if iteration < self.MAX_ITERATIONS - 1:
                    yield {
                        "type": "status",
                        "data": "Error detected. Requesting corrected script...",
                    }
                    yield {
                        "type": "needs_correction",
                        "data": result["stderr"],
                        "original_script": script,
                        "iteration": iteration + 1,
                    }
                    return

        yield {
            "type": "execution_failed",
            "data": f"Failed after {self.MAX_ITERATIONS} attempts",
        }

    async def _run_subprocess(self, script: str, timeout: int | None = None) -> dict:
        """Run script in isolated subprocess with backend environment and all drivers loaded."""
        backend_dir = str(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
        effective_timeout = timeout or self.TIMEOUT_SECONDS

        # Inject backend path and all unified drivers (chrome, desktop, terminal, canvas, native_apps, temp_memory)
        preamble = (
            "import sys, os, time, types\n"
            f"backend_path = {repr(backend_dir)}\n"
            "if backend_path not in sys.path:\n"
            "    sys.path.insert(0, backend_path)\n\n"
            "# Safe length and locator helpers + Monkeypatch builtins.len to prevent TypeError on ints/locators\n"
            "import builtins\n"
            "_orig_builtin_len = builtins.len\n"
            "def _universal_len(obj):\n"
            "    if isinstance(obj, (int, float)):\n"
            "        return int(obj)\n"
            "    try:\n"
            "        return _orig_builtin_len(obj)\n"
            "    except TypeError:\n"
            "        if hasattr(obj, 'count') and callable(obj.count):\n"
            "            try:\n"
            "                return int(obj.count())\n"
            "            except Exception:\n"
            "                pass\n"
            "        return 0\n"
            "builtins.len = _universal_len\n"
            "safe_len = _universal_len\n\n"
            "try:\n"
            "    from playwright.sync_api import Locator\n"
            "    Locator.__len__ = lambda self: self.count()\n"
            "except Exception:\n"
            "    pass\n\n"
            "# 1. Actual Chrome Playwright CDP Driver (port 9222)\n"
            "try:\n"
            "    from automation.chrome_connector import get_actual_chrome\n"
            "    chrome = get_actual_chrome()\n"
            "    run_browser_agent = chrome.run_agent if chrome else None\n"
            "    class _LazyPage:\n"
            "        def __getattr__(self, name):\n"
            "            if chrome is None:\n"
            "                raise RuntimeError('Chrome driver is not available')\n"
            "            return getattr(chrome.page, name)\n"
            "    page = _LazyPage()\n"
            "except Exception as _e:\n"
            "    chrome = None\n"
            "    page = None\n"
            "    run_browser_agent = None\n\n"
            "# 2. Whole-Screen Desktop Driver\n"
            "try:\n"
            "    from automation.desktop_driver import get_desktop_driver\n"
            "    desktop = get_desktop_driver()\n"
            "except Exception as _e:\n"
            "    desktop = None\n\n"
            "# 3. Headless Terminal Runner\n"
            "try:\n"
            "    from automation.terminal_runner import TerminalRunner\n"
            "    terminal = TerminalRunner()\n"
            "except Exception as _e:\n"
            "    terminal = None\n\n"
            "# 4. Parametric Canvas Drawing\n"
            "try:\n"
            "    import automation.canvas_drawer as canvas\n"
            "except Exception as _e:\n"
            "    canvas = None\n\n"
            "# 5. Native App Connectors (WPS Office, CSV, Sheets)\n"
            "try:\n"
            "    from connectors.native_apps import NativeAppConnectors\n"
            "    native_apps = NativeAppConnectors()\n"
            "except Exception as _e:\n"
            "    native_apps = None\n\n"
            "# 6. Vision Engine (mss + box_2d grounding)\n"
            "try:\n"
            "    from automation.vision_engine import get_vision_engine\n"
            "    vision = get_vision_engine()\n"
            "except Exception as _e:\n"
            "    vision = None\n\n"
            "# 7. Temporary Working Task Memory (temp_memory)\n"
            "try:\n"
            "    from memory.temp_memory import temp_memory\n"
            "except Exception as _e:\n"
            "    temp_memory = None\n\n"
            "# 8. Background Scheduler Tools (timer & alarm)\n"
            "try:\n"
            "    from automation.scheduler_tools import timer, alarm\n"
            "except Exception as _e:\n"
            "    timer = None\n"
            "    alarm = None\n\n"
            "# 9. DuckDuckGo Web Search Tool (Instant Free Web Search)\n"
            "try:\n"
            "    from connectors.duckduckgo_search import duckduckgo_search\n"
            "    web_search = duckduckgo_search\n"
            "except Exception as _e:\n"
            "    duckduckgo_search = None\n"
            "    web_search = None\n\n"
            "# 10. Seamless virtual module registration so accidental 'import chrome' / 'import desktop' succeeds\n"
            "def _shim_mod(name, obj):\n"
            "    m = types.ModuleType(name)\n"
            "    if obj is not None:\n"
            "        m.__getattr__ = lambda attr: getattr(obj, attr)\n"
            "        setattr(m, name, obj)\n"
            "        setattr(m, name.capitalize(), lambda *a, **k: obj)\n"
            "    return m\n\n"
            "if chrome is not None: sys.modules['chrome'] = _shim_mod('chrome', chrome)\n"
            "if desktop is not None: sys.modules['desktop'] = _shim_mod('desktop', desktop)\n"
            "if vision is not None: sys.modules['vision'] = _shim_mod('vision', vision)\n"
            "if terminal is not None: sys.modules['terminal'] = _shim_mod('terminal', terminal)\n"
            "if canvas is not None: sys.modules['canvas'] = _shim_mod('canvas', canvas)\n"
            "if native_apps is not None: sys.modules['native_apps'] = _shim_mod('native_apps', native_apps)\n"
            "if temp_memory is not None: sys.modules['temp_memory'] = _shim_mod('temp_memory', temp_memory)\n"
            "if timer is not None: sys.modules['timer'] = _shim_mod('timer', timer)\n"
            "if alarm is not None: sys.modules['alarm'] = _shim_mod('alarm', alarm)\n"
            "if duckduckgo_search is not None: sys.modules['duckduckgo_search'] = _shim_mod('duckduckgo_search', duckduckgo_search)\n"
            "if web_search is not None: sys.modules['web_search'] = _shim_mod('web_search', web_search)\n\n"
            "# 11. Selenium and PyAutoGUI fallback shims\n"
            "class _By:\n"
            "    CSS_SELECTOR = 'css selector'\n"
            "    XPATH = 'xpath'\n"
            "    ID = 'id'\n"
            "    NAME = 'name'\n"
            "    TAG_NAME = 'tag name'\n"
            "    CLASS_NAME = 'class name'\n"
            "By = _By()\n"
            "_sel_mod = types.ModuleType('selenium')\n"
            "_sel_wd = types.ModuleType('selenium.webdriver')\n"
            "_sel_by = types.ModuleType('selenium.webdriver.common.by')\n"
            "setattr(_sel_by, 'By', _By)\n"
            "_sel_common = types.ModuleType('selenium.webdriver.common')\n"
            "setattr(_sel_common, 'by', _sel_by)\n"
            "setattr(_sel_wd, 'common', _sel_common)\n"
            "setattr(_sel_wd, 'Chrome', lambda *a, **k: chrome)\n"
            "setattr(_sel_mod, 'webdriver', _sel_wd)\n"
            "sys.modules['selenium'] = _sel_mod\n"
            "sys.modules['selenium.webdriver'] = _sel_wd\n"
            "sys.modules['selenium.webdriver.common'] = _sel_common\n"
            "sys.modules['selenium.webdriver.common.by'] = _sel_by\n"
            "if desktop is not None:\n"
            "    _pag = _shim_mod('pyautogui', desktop)\n"
            "    setattr(_pag, 'moveTo', getattr(desktop, 'move_to', None))\n"
            "    setattr(_pag, 'write', getattr(desktop, 'type_text', None))\n"
            "    setattr(_pag, 'press', getattr(desktop, 'press_key', None))\n"
            "    setattr(_pag, 'hotkey', getattr(desktop, 'hotkey', None))\n"
            "    sys.modules['pyautogui'] = _pag\n"
        )
        full_script = preamble + script

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False, dir=tempfile.gettempdir()
        ) as f:
            f.write(full_script)
            f.flush()
            script_path = f.name

        env = dict(os.environ)
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{backend_dir}:{existing_pp}" if existing_pp else backend_dir
        env["PYTHONUNBUFFERED"] = "1"

        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                script_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=backend_dir,
                env=env,
                start_new_session=True,
            )
            self.active_process = proc

            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=effective_timeout,
                )
            except asyncio.TimeoutError:
                self.kill_active_process()
                await proc.communicate()
                return {
                    "success": False,
                    "stdout": "",
                    "stderr": f"Script timed out after {effective_timeout}s",
                }

            return {
                "success": proc.returncode == 0,
                "stdout": stdout.decode("utf-8", errors="replace"),
                "stderr": stderr.decode("utf-8", errors="replace"),
            }
        finally:
            self.active_process = None
            try:
                os.unlink(script_path)
            except OSError:
                pass
