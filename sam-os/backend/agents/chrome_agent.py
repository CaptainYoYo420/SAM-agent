from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Optional

from agents.base_agent import BaseAgent, AgentScratchpad
from automation.chrome_connector import get_actual_chrome
from core.code_executor import CodeExecutor
from core.gemini_client import GeminiClient
from connectors.mcp_manager import MCPManager


class ChromeAgent(BaseAgent):
    """Specialized Subagent for Web Browser Automation (Google Chrome).

    Controls actual Google Chrome profile via CDP port 9222 and Puppeteer.
    Operates on a DOM-First ReAct Loop:
    - Normal turns use lightweight Puppeteer DOM snapshots (zero system screenshots).
    - Captures page screenshot via Puppeteer ONLY when an error occurs for visual debugging.
    - Token-efficient Code-Mode Python scripts with clear multi-turn completion gates.
    """

    def __init__(
        self,
        gemini_client: Optional[GeminiClient] = None,
        code_executor: Optional[CodeExecutor] = None,
        mcp_manager: Optional[MCPManager] = None,
    ) -> None:
        super().__init__(
            name="ChromeAgent",
            role="Browser Automation Specialist",
            description="Automates Google Chrome, manages tabs, navigates sites, fills forms, handles WhatsApp Web, Gmail, and web apps with real user credentials.",
        )
        self.gemini = gemini_client or GeminiClient()
        self.executor = code_executor or CodeExecutor()
        self.chrome = get_actual_chrome()
        self.mcp_manager = mcp_manager or MCPManager()

    async def run_task(self, goal: str, context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Execute browser goal via DOM-first Code-Mode MCP with error-triggered visual capture."""
        scratchpad = AgentScratchpad(agent_name=self.name, goal=goal)
        scratchpad.add_step("Session Initialized", "Connecting to actual Chrome profile on port 9222...")

        # 1. Pre-State DOM Inspection (Pure CDP/Puppeteer, NO system screenshots)
        open_tabs: list[dict[str, Any]] = []
        dom_snapshot: dict[str, Any] = {}
        try:
            self.chrome.ensure_connected()
            open_tabs = self.chrome.list_tabs()
            tabs_preview = ", ".join([f"'{t.get('title')}' ({t.get('url', '')[:35]})" for t in open_tabs[:4]]) or "None"
            scratchpad.add_step("Browser Check", f"Chrome connected. Open tabs ({len(open_tabs)}): {tabs_preview}")

            # Capture initial DOM snapshot
            dom_snapshot = self.chrome.get_dom_snapshot()
            dom_count = len(dom_snapshot.get("elements", []))
            dom_title = dom_snapshot.get("title", "")
            scratchpad.add_step("Pre-State DOM Inspection", f"Active tab '{dom_title}': {dom_count} interactive elements detected.")
        except Exception as e:
            scratchpad.record_error(f"Chrome connection/DOM scan error: {e}", "Retrying connect_or_launch")

        # 2. Recall agent-specific memory from ChromaDB
        memories = self.recall_memory(goal, top_k=3)
        memory_str = "\n".join(memories) if memories else "No prior history for this specific URL/task."

        # 3. Autonomous Multi-Turn ReAct Session Loop (Max 6 turns)
        max_turns = 6
        current_turn = 0
        task_done = False
        last_step_summary = ""
        error_screenshot_uri = ""
        system_alert_banner = ""

        while current_turn < max_turns and not task_done:
            current_turn += 1

            # Format visible interactive elements for prompt injection
            dom_formatted = dom_snapshot.get("formatted", "")
            if not dom_formatted and dom_snapshot.get("elements"):
                formatted_lines = []
                for el in dom_snapshot.get("elements", [])[:40]:
                    eid = el.get("id", 0)
                    tag = el.get("tag", "")
                    label = el.get("text") or el.get("aria_label") or el.get("placeholder") or ""
                    cx, cy = el.get("x", 0), el.get("y", 0)
                    formatted_lines.append(f'[{eid}] <{tag}> "{label}" (selector=\'[data-sam-id="{eid}"]\', x={cx}, y={cy})')
                dom_formatted = "\n".join(formatted_lines)
            dom_elements_str = dom_formatted or "No interactive elements detected on current page."

            # Format previous steps from scratchpad
            steps_history = "\n".join([f"- Step {s.get('step_num', i+1)}: {s.get('action', '')} -> {s.get('result', '')}" for i, s in enumerate(scratchpad.steps[-4:])]) if scratchpad.steps else "(No prior actions executed)"

            system_prompt = (
                "You are ChromeAgent, the specialized high-efficiency web browser subagent in SAM 8.0.\n"
                "You control the user's REAL Google Chrome browser by generating concise Python scripts.\n\n"
                "OPERATIONAL MODES (CHOOSE ONE PER TURN):\n"
                "Mode 1: TASK_COMPLETED: If the goal has been fully met and verified in the live DOM, return:\n"
                "TASK_COMPLETED: <detailed description of all completed actions>\n\n"
                "Mode 2: NEEDS_USER_INPUT: If the session has expired, page redirected to /login or /signin, shows a CAPTCHA, or requires a password/OTP that only Dev can enter:\n"
                "NEEDS_USER_INPUT: <exact reason why human action is required (e.g. 'Session expired on pos.insurancedekho.com; sitting at login screen.')>\n"
                "DO NOT repeatedly refresh or try to loop when a session is expired!\n\n"
                "Mode 3: HANDOFF_TO_OS_AGENT: If an action opened a native OS File Dialog (e.g. Upload File / Choose File), spawned an OAuth popup window outside the main tab (e.g. Google Sign In), or downloaded a file that must now be handled on the desktop:\n"
                "HANDOFF_TO_OS_AGENT: <what OSAgent must do on the desktop (e.g. 'Native file chooser dialog is open; select example.csv and click Open.')>\n\n"
                "Mode 4: SCRATCHPAD_NOTE: If you need to make an observation or adjust plan:\n"
                "SCRATCHPAD_NOTE: <observation>\n\n"
                "Mode 5: PYTHON SCRIPT: Write a concise, efficient Python script inside ```python ... ```.\n\n"
                "DOM-FIRST NUMBERED INDEXING PROTOCOL:\n"
                "The current page viewport elements are indexed with [id]. Prefer targeting elements by integer ID:\n"
                "- chrome.type_text(id, 'text', press_enter=True)  # Focuses, clears text, types with keyboard events\n"
                "- chrome.click(id)  # Scrolls to element and clicks hardware center coordinates\n"
                "You may also pass CSS selectors or text, but integer IDs are guaranteed to match the live DOM!\n\n"
                "PAGE SCROLLING & VIEWPORT AWARENESS:\n"
                "- Check the 'Scroll: y=.../...' line at the top of the DOM Snapshot.\n"
                "- If the target button/video/link is not visible in the DOM list and 'at_bottom=False', scroll down:\n"
                "  chrome.scroll('down', 600)\n"
                "- In the next turn, fresh DOM elements below the fold will be indexed for clicking!\n\n"
                "HIGH-EFFICIENCY SCRIPTING RULES:\n"
                "1. Keep scripts short (<15 lines). Avoid unnecessary imports and never use long time.sleep().\n"
                "2. SCRIPT COMPLETION DIRECTIVES:\n"
                "   - For partial progress: print('---SUMMARY---: ...')\n"
                "   - If entire browser task is done: print('---TASK_DONE---')\n"
                "   - If blocked by login / session expired: print('---NEEDS_USER_INPUT---: <reason>')\n"
                "   - If native dialog / popup opened: print('---HANDOFF_TO_OS_AGENT---: <task>')\n\n"
                "FAST NATIVE DRIVER BINDINGS:\n"
                "from automation.chrome_connector import get_actual_chrome\n"
                "chrome = get_actual_chrome()  # Connected to port 9222 with user sessions\n\n"
                "# Navigation & Tab Management:\n"
                "chrome.open_or_focus('youtube', 'https://youtube.com')\n"
                "chrome.open_or_focus('gmail', 'https://mail.google.com')\n"
                "chrome.open_or_focus('whatsapp', 'https://web.whatsapp.com')\n"
                "chrome.open_google_sheet()\n\n"
                "# Direct ID-Based Interactions (PREFER USING INTEGER IDs FROM DOM SNAPSHOT):\n"
                "chrome.type_text(0, 'Search query', press_enter=True)  # Target by DOM ID\n"
                "chrome.click(4)  # Click element [4] by DOM ID\n"
                "chrome.click_text('Upload File')  # Fallback: Match text/ARIA\n\n"
                "# Universal Page Interactions (Scroll, Hover, Drag, Select, Keys):\n"
                "chrome.scroll(direction='down', amount=600)\n"
                "chrome.hover(target_id)\n"
                "chrome.drag_and_drop(source_id, dest_id_or_xy)\n"
                "chrome.select_option(target_id, 'Option Value')\n"
                "chrome.press_key('Enter')\n"
                "chrome.wait_for(seconds=2.0)\n"
            )

            error_context = f"\nPREVIOUS ERROR (Page screenshot captured via Puppeteer):\n{scratchpad.errors_faced[-1]['error']}\n" if scratchpad.errors_faced else ""

            user_prompt = (
                f"GOAL: {goal}\n\n"
                f"CURRENT TURN: {current_turn}/{max_turns}\n\n"
                f"STEPS COMPLETED SO FAR:\n{steps_history}\n\n"
                f"ACTIVE TAB TITLE: '{dom_snapshot.get('title', 'Unknown')}'\n\n"
                f"ACTIVE TAB VIEWPORT INTERACTIVE ELEMENTS (DOM Snapshot):\n{dom_elements_str}\n\n"
                f"OPEN TABS: {json.dumps([t.get('title') for t in open_tabs[:5]])}\n\n"
                f"{system_alert_banner}"
                f"{error_context}"
                f"RECALLED MEMORY:\n{memory_str}\n\n"
                f"Generate the next action (Python script, TASK_COMPLETED, NEEDS_USER_INPUT, or HANDOFF_TO_OS_AGENT)."
            )

            # Reset alert banner after consuming
            system_alert_banner = ""

            llm_response = await self.gemini.generate(user_prompt, system_prompt)

            # Option 1: TASK_COMPLETED
            if "TASK_COMPLETED:" in llm_response and "```python" not in llm_response:
                match = re.search(r"TASK_COMPLETED:\s*(.*)", llm_response, re.DOTALL)
                final_note = match.group(1).strip() if match else "Task completed successfully."
                scratchpad.add_step(f"Turn {current_turn}: Completed", final_note, success=True)
                task_done = True
                scratchpad.complete(final_note)
                self.store_memory(f"Goal: {goal} -> Solution: {final_note}")
                break

            # Option 2: NEEDS_USER_INPUT
            if "NEEDS_USER_INPUT:" in llm_response and "```python" not in llm_response:
                match = re.search(r"NEEDS_USER_INPUT:\s*(.*)", llm_response, re.DOTALL)
                reason = match.group(1).strip() if match else "Authentication or manual user action required."
                scratchpad.set_needs_user_input(reason)
                scratchpad.add_step(f"Turn {current_turn}: Blocked", reason, success=False)
                task_done = True
                break

            # Option 3: HANDOFF_TO_OS_AGENT
            if "HANDOFF_TO_OS_AGENT:" in llm_response and "```python" not in llm_response:
                match = re.search(r"HANDOFF_TO_OS_AGENT:\s*(.*)", llm_response, re.DOTALL)
                handoff_task = match.group(1).strip() if match else "Handle native OS file dialog or popup window."
                scratchpad.set_handoff_required("OSAgent", handoff_task)
                scratchpad.add_step(f"Turn {current_turn}: Handoff to OSAgent", handoff_task, success=True)
                task_done = True
                break

            # Option 4: SCRATCHPAD_NOTE
            if "SCRATCHPAD_NOTE:" in llm_response and "```python" not in llm_response:
                match = re.search(r"SCRATCHPAD_NOTE:\s*(.*)", llm_response, re.DOTALL)
                note = match.group(1).strip() if match else llm_response
                scratchpad.add_step(f"Turn {current_turn}: Scratchpad Note", note)
                continue

            # Option 5: Python Script
            script = self._clean_code_block(llm_response)
            if not script:
                scratchpad.record_error("No executable script found in response.", "Retrying with explicit prompt")
                continue

            scratchpad.add_step(f"Turn {current_turn}: Generated Script", f"Executing {len(script.splitlines())} lines of code...")

            # Pre-execution state snapshots for change & window diff verification
            before_url = dom_snapshot.get("url", "")
            before_title = dom_snapshot.get("title", "")
            before_count = len(dom_snapshot.get("elements", []))
            before_windows = self._get_wmctrl_windows()

            # Execute script in sandbox
            res = await self.executor._run_subprocess(script)
            stdout = res.get("stdout", "")
            stderr = res.get("stderr", "")
            success = res.get("success", False)

            # Check for explicit print directives in stdout first
            if "---NEEDS_USER_INPUT---:" in stdout:
                m = re.search(r"---NEEDS_USER_INPUT---:\s*(.*)", stdout)
                reason = m.group(1).strip() if m else "Login or user verification required."
                scratchpad.set_needs_user_input(reason)
                scratchpad.add_step(f"Turn {current_turn}: Needs User Input", reason, success=False)
                task_done = True
                break

            if "---HANDOFF_TO_OS_AGENT---:" in stdout:
                m = re.search(r"---HANDOFF_TO_OS_AGENT---:\s*(.*)", stdout)
                handoff_task = m.group(1).strip() if m else "Handle native OS dialog or desktop popup."
                scratchpad.set_handoff_required("OSAgent", handoff_task)
                scratchpad.add_step(f"Turn {current_turn}: Handoff to OSAgent", handoff_task, success=True)
                task_done = True
                break

            if success:
                # Capture fresh DOM snapshot via Puppeteer
                try:
                    dom_snapshot = self.chrome.get_dom_snapshot()
                    open_tabs = self.chrome.list_tabs()
                except Exception as e:
                    dom_snapshot = {"error": str(e), "elements": []}

                after_url = dom_snapshot.get("url", "")
                after_title = dom_snapshot.get("title", "")
                after_count = len(dom_snapshot.get("elements", []))
                after_windows = self._get_wmctrl_windows()

                # 1. Check window diff for newly spawned native dialogs or OAuth popups
                before_ids = {w["id"] for w in before_windows}
                new_windows = [w for w in after_windows if w["id"] not in before_ids]
                dialog_kws = ["open file", "choose file", "file upload", "upload", "select a file", "save as"]
                oauth_kws = ["sign in - google accounts", "google accounts", "authorize", "oauth", "authentication", "login"]
                matched_dialog = next((w for w in new_windows if any(k in w["title"].lower() for k in dialog_kws + oauth_kws)), None)

                if matched_dialog:
                    system_alert_banner = (
                        f"\n[SYSTEM ALERT: A native OS dialog or popup window ('{matched_dialog['title']}') just appeared outside the main tab! "
                        f"Do NOT run more DOM scripts—immediately output HANDOFF_TO_OS_AGENT so OSAgent can handle the popup/dialog!]\n"
                    )
                    scratchpad.add_step(f"Turn {current_turn}: OS Dialog Detected", f"Modal window '{matched_dialog['title']}' appeared on desktop.")

                # 2. Check for unexpected login walls or expired session screens
                dom_text_lower = (dom_snapshot.get("page_text_summary", "") + " " + dom_snapshot.get("title", "")).lower()
                after_url_lower = after_url.lower()
                login_indicators = ["session expired", "please log in", "sign in to continue", "log in to your account", "your session has timed out"]
                is_login_wall = any(k in dom_text_lower for k in login_indicators) or (
                    any(k in after_url_lower for k in ["/login", "/signin", "/auth"]) and not any(k in goal.lower() for k in ["login", "sign in", "auth"])
                )
                if is_login_wall:
                    system_alert_banner += (
                        "\n[SYSTEM ALERT: Session appears expired or requires login. "
                        "Do NOT refresh the page! Immediately output NEEDS_USER_INPUT to tell Dev to log in.]\n"
                    )
                    scratchpad.add_step(f"Turn {current_turn}: Login Wall Detected", "Page requires authentication or session expired.")

                # State-change verification: check if interaction commands altered the DOM/URL
                if any(kw in script for kw in ["chrome.click", "chrome.type_text", "chrome.click_text", "chrome.click_at"]):
                    if before_url == after_url and before_title == after_title and before_count == after_count and not matched_dialog:
                        state_warning = f"Warning: DOM state unchanged after interaction (url='{after_url}', title='{after_title}', {after_count} elements). Target may require a different element ID or waiting for async render."
                        scratchpad.add_step(f"Turn {current_turn}: State Check", state_warning)

                summary_match = re.search(r"---SUMMARY---:\s*(.*)", stdout)
                step_summary = summary_match.group(1).strip() if summary_match else stdout.strip() or "Browser action executed successfully."
                last_step_summary = step_summary

                # Check if script explicitly indicated entire task completed
                is_task_done_printed = ("---TASK_DONE---" in stdout) or ("---COMPLETE---" in stdout)

                # Auto-verification for single-turn complete helpers
                goal_lower = goal.lower()
                auto_verified = False
                if ("draft" in goal_lower or "send" in goal_lower) and "mail" in goal_lower and "compose" in stdout.lower():
                    auto_verified = True
                elif "whatsapp" in goal_lower and "whatsapp" in stdout.lower():
                    auto_verified = True

                full_summary = f"{step_summary} (Active Tab: '{after_title}', {after_count} elements, URL: '{after_url}')"
                scratchpad.add_step(f"Turn {current_turn}: Step Executed", full_summary, success=True)

                if is_task_done_printed or auto_verified:
                    task_done = True
                    scratchpad.complete(full_summary)
                    self.store_memory(f"Goal: {goal} -> Solution: {full_summary}")
                    break
                else:
                    scratchpad.current_state = f"Executed: {step_summary}. Next: Inspect updated DOM and continue."

            else:
                # Error recovery: Capture page screenshot via PUPPETEER (NOT system screenshot!)
                err_msg = stderr.strip() or stdout.strip() or "Unknown browser execution failure"
                try:
                    page_shot = self.chrome.screenshot()
                    error_screenshot_uri = page_shot.get("data_uri", "")
                except Exception:
                    error_screenshot_uri = ""

                scratchpad.record_error(err_msg, "Captured Puppeteer page screenshot for visual error recovery")
                scratchpad.add_step(f"Turn {current_turn}: Failed", f"Error: {err_msg[:120]} (Puppeteer screenshot captured)", success=False)
                memory_str += f"\nPrevious attempt failed with: {err_msg[:100]}"

        if not task_done:
            if scratchpad.status == "in_progress":
                if last_step_summary:
                    scratchpad.complete(f"Multi-turn browser sequence finished after {current_turn} turns. Last outcome: {last_step_summary}")
                else:
                    scratchpad.fail(f"Browser task could not be completed after {max_turns} attempts. Last error: {scratchpad.current_state}")

        return {
            "agent": self.name,
            "status": scratchpad.status,
            "summary": scratchpad.final_summary,
            "blocker_reason": scratchpad.blocker_reason,
            "recommended_next_agent": scratchpad.recommended_next_agent,
            "scratchpad": scratchpad.format_markdown(),
            "raw_scratchpad": scratchpad,
            "error_screenshot_uri": error_screenshot_uri,
            "dom_snapshot": dom_snapshot,
        }

    def _get_wmctrl_windows(self) -> list[dict[str, str]]:
        """Query active desktop windows with IDs and titles for modal popup tracking."""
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

    def _clean_code_block(self, text: str) -> str:
        """Extract code from markdown fences."""
        if "```python" in text:
            return text.split("```python")[1].split("```")[0].strip()
        elif "```" in text:
            return text.split("```")[1].split("```")[0].strip()
        return text.strip()
