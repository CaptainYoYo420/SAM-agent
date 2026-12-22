from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Optional

from agents.chrome_agent import ChromeAgent
from agents.os_agent import OSAgent
from connectors.duckduckgo_search import duckduckgo_search
from connectors.native_apps import NativeAppConnectors
from automation.vision_engine import VisionEngine
from automation.terminal_runner import TerminalRunner
from automation.ui_tree_scanner import UITreeScanner
from automation.chrome_connector import get_actual_chrome
from core.code_executor import CodeExecutor
from workers.worker_registry import get_worker_registry
from memory.temp_memory import temp_memory


class SupervisorTools:
    """Unified Tool and Execution Engine for SAM OS 8.0.

    Operates as the direct execution interface for the single-loop Antigravity/Claude Code
    Main Agent architecture:
    1. run_code_mode: Unified Python sandbox with pre-injected chrome + desktop + terminal + canvas.
    2. inspect_environment: On-demand Just-In-Time perception (Chrome DOM, Desktop SoM, or Shell).
    3. dispatch_data_worker: Offloads heavy files to Headless Data Workers (Excel, Codebase).
    4. invoke_mcp_or_skill: Native connectors (DDG Search, WPS, Spreadsheets, Toolkits).
    5. set_timer_or_watcher: Async non-blocking timer/alarm/watcher scripts.
    6. finish_and_reply_to_user: Terminal response synthesizer.
    """

    def __init__(
        self,
        chrome_agent: Optional[ChromeAgent] = None,
        os_agent: Optional[OSAgent] = None,
        vision_engine: Optional[VisionEngine] = None,
        terminal_runner: Optional[TerminalRunner] = None,
        ui_scanner: Optional[UITreeScanner] = None,
        code_executor: Optional[CodeExecutor] = None,
    ) -> None:
        self.chrome = get_actual_chrome()
        self.vision = vision_engine or VisionEngine()
        self.terminal = terminal_runner or TerminalRunner()
        self.ui_scanner = ui_scanner or UITreeScanner()
        self.executor = code_executor or CodeExecutor()
        self.native_apps = NativeAppConnectors()
        self.workers = get_worker_registry()
        self.temp_memory = temp_memory

        # Backward compatibility for LabWorkbench.tsx subagent tabs
        self.chrome_agent = chrome_agent or ChromeAgent(code_executor=self.executor)
        self.os_agent = os_agent or OSAgent(
            code_executor=self.executor,
            vision_engine=self.vision,
            terminal_runner=self.terminal,
            ui_scanner=self.ui_scanner,
        )

        # State tracking
        self.scratchpad_history: list[dict[str, Any]] = []
        self.current_thought: str = ""
        self.todo_list: list[dict[str, Any]] = []
        self.active_timers: list[dict[str, Any]] = []
        self.active_watchers: list[dict[str, Any]] = []

    # ---- 1. Unified Code-Mode Execution ----
    async def run_code_mode(
        self,
        python_code: str,
        thought: str = "",
        scratchpad_update: str = "",
    ) -> dict[str, Any]:
        """Execute unified Python automation script combining chrome, desktop, and terminal."""
        clean_script = self._clean_code_block(python_code)
        if not clean_script:
            return {
                "success": False,
                "summary": "No executable Python code found.",
                "stdout": "",
                "stderr": "Empty script block",
            }

        before_windows = self._get_wmctrl_windows()
        res = await self.executor._run_subprocess(clean_script)
        stdout = res.get("stdout", "")
        stderr = res.get("stderr", "")
        success = res.get("success", False)

        # Parse script output directives
        summary_match = re.search(r"---(?:SUMMARY|ACTION|RESULT|STEP|STATUS)---:\s*(.*)", stdout)
        if not success:
            err_lines = [l.strip() for l in stderr.strip().splitlines() if l.strip()]
            if err_lines:
                last_err = err_lines[-1]
                code_ctx = ""
                for idx in range(len(err_lines) - 2, -1, -1):
                    if err_lines[idx].startswith("File "):
                        if idx + 1 < len(err_lines) - 1:
                            code_ctx = f" (at: {err_lines[idx+1]})"
                        break
                step_summary = f"Execution error: {last_err}{code_ctx}"
            else:
                step_summary = "Execution encountered an error."
        elif summary_match:
            step_summary = summary_match.group(1).strip()
        else:
            meaningful_lines = [l.strip() for l in stdout.splitlines() if l.strip() and not l.strip().startswith("---")]
            if meaningful_lines:
                step_summary = meaningful_lines[-1]
            else:
                step_summary = "Script executed successfully."
        is_task_done = ("---TASK_DONE---" in stdout) or ("---COMPLETE---" in stdout)

        needs_input_match = re.search(r"---NEEDS_USER_INPUT---:\s*(.*)", stdout)
        is_needs_input = bool(needs_input_match)
        blocker_reason = needs_input_match.group(1).strip() if needs_input_match else ""

        # Auto-attached post-script perception (Lightning-Fast: lightweight status checks)
        dom_snapshot: Optional[dict[str, Any]] = None
        som_data: Optional[dict[str, Any]] = None
        matched_dialog: Optional[dict[str, str]] = None
        is_login_wall = False

        script_lower = clean_script.lower()

        # A. If script interacted with chrome, grab lightweight tab info (or full DOM only on error)
        if "chrome." in script_lower:
            try:
                if not success:
                    # On error, fetch DOM to assist self-healing
                    dom_snapshot = self.chrome.get_dom_snapshot(max_elements=500)
                else:
                    tab = self.chrome.get_active_tab() or {}
                    dom_snapshot = {
                        "title": tab.get("title", ""),
                        "url": tab.get("url", ""),
                        "elements_text": f"Active Tab: {tab.get('title')} ({tab.get('url')})",
                    }
                url_lower = dom_snapshot.get("url", "").lower()
                title_lower = dom_snapshot.get("title", "").lower()
                is_login_wall = any(k in title_lower for k in ["session expired", "please log in", "sign in"]) or any(k in url_lower for k in ["/login", "/signin", "/auth"])
                if is_login_wall and not is_needs_input:
                    is_needs_input = True
                    blocker_reason = f"Login wall or session expiration on '{dom_snapshot.get('title')}' ({dom_snapshot.get('url')})"
            except Exception:
                pass

            # Quick dialog check
            after_windows = self._get_wmctrl_windows()
            before_ids = {w["id"] for w in before_windows}
            new_windows = [w for w in after_windows if w["id"] not in before_ids]
            dialog_kws = ["open file", "choose file", "upload", "select a file", "save as"]
            matched_dialog = next((w for w in new_windows if any(k in w["title"].lower() for k in dialog_kws)), None)

        # B. Desktop scripts: Zero post-script OCR latency (desktop driver caches are kept lean)

        return {
            "success": success,
            "summary": step_summary,
            "task_done": is_task_done,
            "needs_user_input": is_needs_input,
            "blocker_reason": blocker_reason,
            "stdout": stdout,
            "stderr": stderr,
            "dom_snapshot": dom_snapshot,
            "som_data": som_data,
            "new_dialog": matched_dialog,
            "is_login_wall": is_login_wall,
        }

    # ---- 2. On-Demand Just-In-Time Perception ----
    async def inspect_environment(
        self,
        mode: str = "chrome_dom",
        query_or_cmd: str = "",
    ) -> dict[str, Any]:
        """Pull live perception only when explicitly needed by SAM's ReAct turn."""
        clean_mode = mode.lower().strip()
        result: dict[str, Any] = {"mode": clean_mode}

        # Chrome DOM Snapshot
        if clean_mode in ("chrome", "chrome_dom", "dom", "both"):
            try:
                dom = self.chrome.get_dom_snapshot(max_elements=500)
                tabs = self.chrome.list_tabs()
                result["chrome"] = {
                    "title": dom.get("title", ""),
                    "url": dom.get("url", ""),
                    "element_count": len(dom.get("elements", [])),
                    "elements_text": dom.get("elements_text", ""),
                    "tabs": tabs[:8],
                    "scroll": dom.get("scroll", {}),
                }
            except Exception as e:
                result["chrome_error"] = str(e)

        # Desktop Set-of-Mark Annotated Screen
        if clean_mode in ("desktop", "desktop_som", "som", "both"):
            try:
                from automation.desktop_driver import get_desktop_driver
                desktop_driver = get_desktop_driver()
                som_res = self.vision.capture_annotated_desktop(max_width=1024, quality=45, hide_sam_window=False)
                desktop_driver.update_som_elements(som_res.get("elements", {}))
                result["desktop"] = {
                    "count": som_res.get("count", 0),
                    "elements_text": som_res.get("elements_text", ""),
                    "data_uri": som_res.get("data_uri", ""),
                    "size_kb": som_res.get("size_kb", 0),
                }
            except Exception as e:
                result["desktop_error"] = str(e)

        # Terminal Quick Query
        if clean_mode in ("terminal", "shell", "cmd"):
            cmd = query_or_cmd.strip() or "wmctrl -l"
            term_res = await self.terminal.run_command(cmd)
            result["terminal"] = {
                "command": cmd,
                "stdout": term_res.get("stdout", "").strip(),
                "stderr": term_res.get("stderr", "").strip(),
                "exit_code": term_res.get("exit_code", 0),
            }

        return result

    # ---- 3. Headless Data Workers ----
    async def dispatch_data_worker(
        self,
        worker_name: str,
        target: str,
        instructions: str = "",
    ) -> dict[str, Any]:
        """Dispatch a heavy data/codebase task to a headless background worker."""
        return await self.workers.dispatch_data_worker(
            worker_name=worker_name, target=target, instructions=instructions
        )

    # ---- 4. External MCP Tools & Connectors ----
    async def invoke_mcp_or_skill(
        self,
        name: str,
        action: str,
        params: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Directly invoke native tools (DuckDuckGo search, WPS Office, CSV/Spreadsheet filters)."""
        p = params or {}
        conn_lower = name.lower().strip()

        if conn_lower in ("search", "duckduckgo", "web"):
            query = p.get("query") or p.get("q") or action
            results = duckduckgo_search(query, max_results=p.get("max_results", 5))
            return {"connector": "duckduckgo", "results": results}

        elif conn_lower in ("csv", "spreadsheet", "excel", "sheet"):
            file_path = p.get("file_path", "")
            filter_col = p.get("filter_column", p.get("col", "status"))
            filter_val = p.get("filter_value", p.get("val", "registered"))
            out_path = p.get("output_path")
            res = self.native_apps.filter_and_extract_sheet(
                file_path=file_path,
                filter_column=filter_col,
                filter_value=filter_val,
                output_path=out_path,
            )
            return {"connector": "native_spreadsheet", "result": res}

        elif conn_lower in ("wps", "wps_office", "docs"):
            file_path = p.get("file_path", action)
            res = await self.native_apps.open_wps_file(file_path)
            return {"connector": "wps_office", "result": res}

        elif conn_lower in ("google_sheets", "sheets"):
            title = p.get("title", "New Sheet")
            res = await self.native_apps.create_google_spreadsheet(title=title)
            return {"connector": "google_sheets", "result": res}

        return {"connector": name, "error": f"Unknown connector or action: {name}:{action}"}

    def web_search(self, query: str, max_results: int = 5) -> dict[str, Any]:
        """Search the web using DuckDuckGo without browser overhead."""
        return duckduckgo_search(query, max_results=max_results)

    # Backward compatibility alias
    async def invoke_mcp_or_connector(self, connector_name: str, action: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return await self.invoke_mcp_or_skill(name=connector_name, action=action, params=params)

    # ---- 5. Headless Terminal Tool ----
    async def execute_terminal_tool(self, command: str) -> dict[str, Any]:
        """Execute a fast headless shell command."""
        res = await self.terminal.run_command(command)
        return {
            "command": command,
            "stdout": res.get("stdout", "").strip(),
            "stderr": res.get("stderr", "").strip(),
            "exit_code": res.get("exit_code", 0),
            "success": res.get("success", False),
        }

    # ---- 6. Non-blocking Timer & Alarm ----
    def set_timer_or_alarm(
        self,
        kind: str,
        duration_seconds: int,
        label: str,
        sse_callback: Optional[Callable[[str], Any]] = None,
    ) -> dict[str, Any]:
        """Set a non-blocking background asyncio timer/alarm."""
        timer_id = f"timer_{int(time.time())}_{len(self.active_timers)+1}"

        async def _timer_task():
            await asyncio.sleep(duration_seconds)
            msg = f"⏰ [{kind.upper()}] '{label}' completed after {duration_seconds}s!"
            if sse_callback:
                if asyncio.iscoroutinefunction(sse_callback):
                    await sse_callback(msg)
                else:
                    sse_callback(msg)

        asyncio.create_task(_timer_task())
        record = {
            "id": timer_id,
            "kind": kind,
            "duration_seconds": duration_seconds,
            "label": label,
            "started_at": time.time(),
        }
        self.active_timers.append(record)
        return {"success": True, "timer": record}

    # ---- 7. Spawn Watcher Script ----
    def spawn_watcher_script(
        self,
        script_name: str,
        python_code: str,
        wake_sam_prompt: str,
        on_triggered: Optional[Callable[[str], Any]] = None,
        check_interval: float = 2.0,
        max_duration: float = 120.0,
    ) -> dict[str, Any]:
        """Spawn a background monitoring script that triggers when a condition is met."""
        watcher_id = f"watcher_{int(time.time())}"

        async def _watcher_task():
            t0 = time.time()
            while time.time() - t0 < max_duration:
                await asyncio.sleep(check_interval)
                loc: dict[str, Any] = {}
                try:
                    exec(python_code, {}, loc)
                    if loc.get("condition_met", False):
                        if on_triggered:
                            msg = f"Watcher '{script_name}' triggered: {wake_sam_prompt}"
                            if asyncio.iscoroutinefunction(on_triggered):
                                await on_triggered(msg)
                            else:
                                on_triggered(msg)
                        break
                except Exception:
                    pass

        asyncio.create_task(_watcher_task())
        record = {
            "id": watcher_id,
            "name": script_name,
            "wake_prompt": wake_sam_prompt,
            "started_at": time.time(),
        }
        self.active_watchers.append(record)
        return {"success": True, "watcher": record}

    # ---- 8. Finish & Reply ----
    def finish_and_reply_to_user(self, final_response: str) -> dict[str, Any]:
        """Complete the supervisor ReAct loop and return the final user-facing response."""
        return {
            "success": True,
            "task_completed": True,
            "final_response": final_response,
        }

    # ---- 9. Quick GUI Action ----
    def quick_gui_action(
        self,
        action_type: str,
        target_or_keys: str = "",
        x: Optional[int] = None,
        y: Optional[int] = None,
    ) -> dict[str, Any]:
        """Perform an immediate single click, type, or hotkey."""
        try:
            from automation.desktop_driver import get_desktop_driver
            desktop = get_desktop_driver()
            act = action_type.lower().strip()
            if act == "click":
                return desktop.click(target_id_or_text=target_or_keys if target_or_keys else None, x=x, y=y)
            elif act == "type" and target_or_keys:
                return desktop.type_text(target_or_keys, interval=0.02)
            elif act == "hotkey" and target_or_keys:
                keys = [k.strip() for k in target_or_keys.split("+")]
                return desktop.hotkey(*keys)
            return {"success": False, "error": f"Invalid quick GUI action: {action_type}"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ---- 10. Backward Compatibility Subagent Aliases for LabWorkbench.tsx ----
    async def delegate_to_chrome_agent(self, detailed_goal: str, context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return await self.chrome_agent.run_task(detailed_goal, context)

    async def delegate_to_os_agent(self, detailed_goal: str, context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return await self.os_agent.run_task(detailed_goal, context)

    # ---- Helpers ----
    def _clean_code_block(self, text: str) -> str:
        """Extract code from markdown fences."""
        if "```python" in text:
            return text.split("```python")[1].split("```")[0].strip()
        elif "```" in text:
            return text.split("```")[1].split("```")[0].strip()
        return text.strip()

    def _get_wmctrl_windows(self) -> list[dict[str, str]]:
        """Query active desktop windows for modal/dialog detection."""
        try:
            try:
                from automation.os_desktop_compat import list_open_windows
            except ImportError:
                from backend.automation.os_desktop_compat import list_open_windows
            return [
                {"id": str(w.get("id", "")), "title": str(w.get("title", ""))}
                for w in list_open_windows()
            ]
        except Exception:
            return []
