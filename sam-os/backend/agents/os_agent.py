from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Optional

from agents.base_agent import BaseAgent, AgentScratchpad
from automation.terminal_runner import TerminalRunner
from automation.vision_engine import VisionEngine
from automation.ui_tree_scanner import UITreeScanner
from core.code_executor import CodeExecutor
from core.gemini_client import GeminiClient


class OSAgent(BaseAgent):
    """Specialized Subagent for Desktop OS, Window Management, Terminal & GUI Automation.

    Controls the operating system through an efficient multi-turn ReAct state machine with 5 core functions:
    1. TASK_COMPLETED: Finish task and return full scratchpad.
    2. SCRATCHPAD_NOTE: Log memories, state, and errors.
    3. TERMINAL_COMMAND: Run fast headless shell commands for file operations or app inspection.
    4. CAPTURE_VISION: Request fresh screen capture and AT-SPI accessibility tree.
    5. EXECUTE_SCRIPT: Run concise Python scripts (PyAutoGUI, wmctrl, xdotool, canvas_drawer).

    Maintains its own ChromaDB memory and true iterative session loop.
    """

    def __init__(
        self,
        gemini_client: Optional[GeminiClient] = None,
        code_executor: Optional[CodeExecutor] = None,
        vision_engine: Optional[VisionEngine] = None,
        terminal_runner: Optional[TerminalRunner] = None,
        ui_scanner: Optional[UITreeScanner] = None,
    ) -> None:
        super().__init__(
            name="OSAgent",
            role="Operating System & Desktop Specialist",
            description="Controls desktop applications (VS Code, Spotify, WPS Office, PowerPoint, File Manager), GUI clicks, canvas drawing, keyboard shortcuts, window focusing, and headless terminal commands.",
        )
        self.gemini = gemini_client or GeminiClient()
        self.executor = code_executor or CodeExecutor()
        self.vision = vision_engine or VisionEngine()
        self.terminal = terminal_runner or TerminalRunner()
        self.ui_scanner = ui_scanner or UITreeScanner()

    async def run_task(self, goal: str, context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Execute desktop/OS goal via multi-turn ReAct loop with Set-of-Mark visual grounding."""
        from automation.desktop_driver import get_desktop_driver
        desktop_driver = get_desktop_driver()

        scratchpad = AgentScratchpad(agent_name=self.name, goal=goal)
        scratchpad.add_step("Session Boot", "Initializing desktop state, window list, and Set-of-Mark visual scan...")

        # 1. Pre-Action Set-of-Mark Desktop Scan (focus-safe SAM auto-hide)
        windows_list = "No desktop windows detected."
        elements_text = "No interactive controls detected."
        try:
            som_res = self.vision.capture_annotated_desktop(max_width=1024, quality=45, hide_sam_window=False)
            desktop_driver.update_som_elements(som_res.get("elements", {}))
            elements_text = som_res.get("elements_text", "")

            term_windows = await self.terminal.run_command("wmctrl -l 2>/dev/null || true")
            windows_list = term_windows.get("stdout", "").strip() or windows_list

            scratchpad.add_step(
                "Pre-Action Scan",
                f"Set-of-Mark desktop captured ({som_res.get('size_kb', 0)} KB, {som_res.get('count', 0)} controls indexed). Windows ({len(windows_list.splitlines())}).",
            )
            screen_res = som_res
        except Exception as e:
            scratchpad.record_error(f"Initial Set-of-Mark scan error: {e}")
            screen_res = {}

        # 2. Recall agent-specific memory from ChromaDB
        memories = self.recall_memory(goal, top_k=3)
        memory_str = "\n".join(memories) if memories else "No prior history for this desktop goal."

        # 3. Autonomous Multi-Turn ReAct Execution Loop (Max 6 turns)
        max_turns = 6
        current_turn = 0
        task_done = False
        latest_screenshot_uri = screen_res.get("data_uri", "")
        last_step_summary = ""

        while current_turn < max_turns and not task_done:
            current_turn += 1

            # Format previous steps
            steps_history = "\n".join([f"- Step {s.get('step_num', i+1)}: {s.get('action', '')} -> {s.get('result', '')}" for i, s in enumerate(scratchpad.steps[-4:])]) if scratchpad.steps else "(No prior actions executed)"

            system_prompt = (
                "You are OSAgent, the specialized high-efficiency desktop and operating system subagent in SAM 8.0.\n"
                "You control desktop applications, windows, mouse/keyboard, terminal, and vector canvas drawing.\n\n"
                "AVAILABLE FUNCTIONS (CHOOSE ONE PER TURN):\n"
                "1. TASK_COMPLETED: If the full desktop goal has been achieved and verified, return:\n"
                "   TASK_COMPLETED: <detailed description of all completed actions>\n\n"
                "2. HANDOFF_TO_CHROME_AGENT: If your desktop actions (e.g. selecting a file in a file dialog, or completing an OAuth popup) are done and ChromeAgent must now continue in the web browser, return:\n"
                "   HANDOFF_TO_CHROME_AGENT: <exact instructions for ChromeAgent>\n\n"
                "3. NEEDS_USER_INPUT: If blocked by a system password/sudo prompt, 2FA/security key, or manual human confirmation, return:\n"
                "   NEEDS_USER_INPUT: <exact reason why user interaction is required>\n\n"
                "4. SCRATCHPAD_NOTE: Record an observation or plan update:\n"
                "   SCRATCHPAD_NOTE: <observation>\n\n"
                "5. TERMINAL_COMMAND: Run a fast headless shell command directly (zero script overhead):\n"
                "   TERMINAL_COMMAND: <bash command here>\n\n"
                "6. CAPTURE_VISION: Request an immediate updated screen capture:\n"
                "   CAPTURE_VISION: request screen capture\n\n"
                "7. EXECUTE_SCRIPT: Generate a concise, efficient Python script inside ```python ... ```:\n\n"
                "SET-OF-MARK DESKTOP GROUNDING PROTOCOL:\n"
                "Interactive desktop controls are tagged with high-contrast numbered badges [1], [2], [3]... centered at exact native coordinates.\n"
                "A first-class 'desktop' driver is pre-imported into your scripts! Target elements using integer IDs:\n"
                "- desktop.click(1)  # Clicks [1] by Set-of-Mark ID with human-like smooth motion\n"
                "- desktop.double_click(2)  # Double clicks element [2]\n"
                "- desktop.right_click(3)  # Opens context menu on element [3]\n"
                "- desktop.scroll('down', clicks=5)  # Scrolls active window or panel down\n"
                "- desktop.drag(1, (1200, 700))  # Hardware drag-and-drop from [1] to coordinates\n"
                "- desktop.type_text('report title', interval=0.02, press_enter=True)\n"
                "- desktop.hotkey('ctrl', 's')\n"
                "- desktop.focus_window('WPS')  # Brings window to foreground\n"
                "- desktop.select_file_in_dialog('/path/to/file')  # Deterministically handles GTK/X11 file pickers via Ctrl+L\n"
                "- desktop.focus_popup_window('Sign in')  # Focuses OAuth popups or dialog windows\n"
                "You may also pass native pixel coordinates (x, y) directly to desktop.click(x=960, y=540)!\n\n"
                "HIGH-EFFICIENCY SCRIPTING RULES:\n"
                "1. Keep scripts short (<15 lines). Avoid unnecessary boilerplate.\n"
                "2. SCRIPT COMPLETION & HANDOFF PROTOCOL:\n"
                "   - If your script completes a partial step, print ONLY:\n"
                "     print('---SUMMARY---: Focused window and clicked element [2].')\n"
                "     Do NOT print '---TASK_DONE---'. In the next turn, fresh Set-of-Mark elements will be provided!\n"
                "   - If your script completes the ENTIRE user goal, you MUST print:\n"
                "     print('---SUMMARY---: Saved file and closed editor.')\n"
                "     print('---TASK_DONE---')\n"
                "   - If your script finished an OS-level step (like file upload dialog or OAuth popup) and ChromeAgent must resume, print:\n"
                "     print('---SUMMARY---: Selected file in dialog.')\n"
                "     print('---HANDOFF_TO_CHROME_AGENT---: File selected in OS dialog, ChromeAgent should verify upload.')\n"
                "   - If blocked by user credentials or manual intervention, print:\n"
                "     print('---NEEDS_USER_INPUT---: User sudo password or 2FA required.')\n\n"
                "DESKTOP TOOLKIT (Pre-imported 'desktop'):\n"
                "# Window & Mouse Interactions:\n"
                "desktop.focus_window('PowerPoint')\n"
                "desktop.click(4)  # Target by Set-of-Mark ID\n"
                "desktop.type_text('Quarterly Review', press_enter=True)\n"
                "desktop.hotkey('ctrl', 's')\n\n"
                "# File Chooser Dialogs & Popups:\n"
                "desktop.select_file_in_dialog('~/Downloads/report.pdf')\n"
                "desktop.focus_popup_window('Google Accounts')\n\n"
                "# Canvas Vector Drawing:\n"
                "from automation.canvas_drawer import draw_shape_or_character\n"
                "res = draw_shape_or_character(subject='doraemon', canvas_center=(960, 540), size=120)\n"
            )

            user_prompt = (
                f"OVERALL GOAL: {goal}\n\n"
                f"CURRENT TURN: {current_turn}/{max_turns}\n\n"
                f"STEPS COMPLETED SO FAR:\n{steps_history}\n\n"
                f"ACTIVE DESKTOP WINDOWS:\n{windows_list}\n\n"
                f"SET-OF-MARK DESKTOP CONTROLS:\n{elements_text}\n\n"
                f"RECALLED MEMORY:\n{memory_str}\n\n"
                f"Choose your next function (TASK_COMPLETED, HANDOFF_TO_CHROME_AGENT, NEEDS_USER_INPUT, SCRATCHPAD_NOTE, TERMINAL_COMMAND, or Python script)."
            )

            llm_response = await self.gemini.generate(user_prompt, system_prompt)

            # Function 1: TASK_COMPLETED
            if "TASK_COMPLETED:" in llm_response and "```python" not in llm_response:
                match = re.search(r"TASK_COMPLETED:\s*(.*)", llm_response, re.DOTALL)
                final_note = match.group(1).strip() if match else "Desktop task completed successfully."
                scratchpad.add_step(f"Turn {current_turn}: Completed", final_note, success=True)
                task_done = True
                scratchpad.complete(final_note)
                self.store_memory(f"Goal: {goal} -> Solution: {final_note}")
                break

            # Function 2: HANDOFF_TO_CHROME_AGENT
            if "HANDOFF_TO_CHROME_AGENT:" in llm_response and "```python" not in llm_response:
                match = re.search(r"HANDOFF_TO_CHROME_AGENT:\s*(.*)", llm_response, re.DOTALL)
                handoff_instruction = match.group(1).strip() if match else "Desktop actions done. Handing back to ChromeAgent."
                scratchpad.set_handoff_required(handoff_instruction, next_agent="ChromeAgent")
                scratchpad.add_step(f"Turn {current_turn}: Handoff to ChromeAgent", handoff_instruction, success=True)
                task_done = True
                break

            # Function 3: NEEDS_USER_INPUT
            if "NEEDS_USER_INPUT:" in llm_response and "```python" not in llm_response:
                match = re.search(r"NEEDS_USER_INPUT:\s*(.*)", llm_response, re.DOTALL)
                user_need = match.group(1).strip() if match else "Desktop task requires user interaction."
                scratchpad.set_needs_user_input(user_need)
                scratchpad.add_step(f"Turn {current_turn}: Needs User Input", user_need, success=False)
                task_done = True
                break

            # Function 4: SCRATCHPAD_NOTE
            if "SCRATCHPAD_NOTE:" in llm_response and "```python" not in llm_response:
                match = re.search(r"SCRATCHPAD_NOTE:\s*(.*)", llm_response, re.DOTALL)
                note = match.group(1).strip() if match else llm_response
                scratchpad.add_step(f"Turn {current_turn}: Scratchpad Note", note)
                continue

            # Function 5: TERMINAL_COMMAND (Direct headless execution)
            if "TERMINAL_COMMAND:" in llm_response and "```python" not in llm_response:
                match = re.search(r"TERMINAL_COMMAND:\s*(.*)", llm_response)
                cmd = match.group(1).strip() if match else ""
                if cmd:
                    term_res = await self.terminal.run_command(cmd)
                    stdout = term_res.get("stdout", "").strip()
                    stderr = term_res.get("stderr", "").strip()
                    out_preview = stdout[:200] if stdout else (f"stderr: {stderr[:100]}" if stderr else "Command finished with code 0")
                    last_step_summary = f"Ran '{cmd[:40]}': {out_preview}"
                    scratchpad.add_step(f"Turn {current_turn}: Terminal Run", last_step_summary, success=term_res.get("success", False))

                    # Update windows after command
                    w_res = await self.terminal.run_command("wmctrl -l 2>/dev/null || true")
                    windows_list = w_res.get("stdout", "").strip() or windows_list
                    continue

            # Function 6: CAPTURE_VISION
            if "CAPTURE_VISION" in llm_response and "```python" not in llm_response:
                som_res = self.vision.capture_annotated_desktop(max_width=1024, quality=45, hide_sam_window=False)
                desktop_driver.update_som_elements(som_res.get("elements", {}))
                elements_text = som_res.get("elements_text", "")
                latest_screenshot_uri = som_res.get("data_uri", "")
                scratchpad.add_step(f"Turn {current_turn}: Vision Captured", f"Set-of-Mark screen ({som_res.get('size_kb', 0)} KB), {som_res.get('count', 0)} controls indexed.")
                continue

            # Function 7: EXECUTE_SCRIPT (Python sandbox)
            script = self._clean_code_block(llm_response)
            if not script:
                scratchpad.record_error("No executable script found in response.", "Retrying with explicit prompt")
                continue

            scratchpad.add_step(f"Turn {current_turn}: Generated Desktop Script", f"Executing {len(script.splitlines())} lines...")

            res = await self.executor._run_subprocess(script)
            stdout = res.get("stdout", "")
            stderr = res.get("stderr", "")
            success = res.get("success", False)

            # Post-Action Set-of-Mark Scan & Window Refresh
            try:
                som_res = self.vision.capture_annotated_desktop(max_width=1024, quality=45, hide_sam_window=False)
                desktop_driver.update_som_elements(som_res.get("elements", {}))
                elements_text = som_res.get("elements_text", "")
                latest_screenshot_uri = som_res.get("data_uri", "")
            except Exception:
                pass
            term_windows = await self.terminal.run_command("wmctrl -l 2>/dev/null || true")
            windows_list = term_windows.get("stdout", "").strip() or windows_list

            if success:
                # Check for in-script handoff or user input requests
                handoff_script_match = re.search(r"---HANDOFF_TO_CHROME_AGENT---:\s*(.*)", stdout)
                needs_input_script_match = re.search(r"---NEEDS_USER_INPUT---:\s*(.*)", stdout)

                if handoff_script_match:
                    handoff_msg = handoff_script_match.group(1).strip()
                    scratchpad.set_handoff_required(handoff_msg, next_agent="ChromeAgent")
                    scratchpad.add_step(f"Turn {current_turn}: Script Triggered Handoff", handoff_msg, success=True)
                    task_done = True
                    break

                if needs_input_script_match:
                    blocker_msg = needs_input_script_match.group(1).strip()
                    scratchpad.set_needs_user_input(blocker_msg)
                    scratchpad.add_step(f"Turn {current_turn}: Script Blocked on User Input", blocker_msg, success=False)
                    task_done = True
                    break

                summary_match = re.search(r"---SUMMARY---:\s*(.*)", stdout)
                step_summary = summary_match.group(1).strip() if summary_match else stdout.strip() or "Desktop action executed successfully."
                last_step_summary = step_summary

                # Check if script explicitly indicated entire task completed
                is_task_done_printed = ("---TASK_DONE---" in stdout) or ("---COMPLETE---" in stdout)

                full_summary = f"{step_summary} (Windows: {len(windows_list.splitlines())})"
                scratchpad.add_step(f"Turn {current_turn}: Action Completed", full_summary, success=True)

                if is_task_done_printed:
                    task_done = True
                    scratchpad.complete(full_summary)
                    self.store_memory(f"Goal: {goal} -> Solution: {full_summary}")
                    break
                else:
                    scratchpad.current_state = f"Executed: {step_summary}. Next: Inspect state and proceed."

            else:
                err_msg = stderr.strip() or stdout.strip() or "Unknown desktop action failure"
                scratchpad.record_error(err_msg, "Re-evaluating desktop state")
                scratchpad.add_step(f"Turn {current_turn}: Failed", f"Error: {err_msg[:120]}", success=False)
                memory_str += f"\nPrevious attempt failed with: {err_msg[:100]}"

        if not task_done:
            if scratchpad.status == "in_progress":
                if last_step_summary:
                    scratchpad.complete(f"Multi-turn desktop sequence finished after {current_turn} turns. Last outcome: {last_step_summary}")
                else:
                    scratchpad.fail(f"Desktop task could not be completed after {max_turns} attempts. Last error: {scratchpad.current_state}")

        return {
            "agent": self.name,
            "status": scratchpad.status,
            "summary": scratchpad.final_summary,
            "blocker_reason": scratchpad.blocker_reason,
            "recommended_next_agent": scratchpad.recommended_next_agent,
            "scratchpad": scratchpad.format_markdown(),
            "raw_scratchpad": scratchpad,
            "latest_screenshot_uri": latest_screenshot_uri,
        }

    def _clean_code_block(self, text: str) -> str:
        """Extract code from markdown fences."""
        if "```python" in text:
            return text.split("```python")[1].split("```")[0].strip()
        elif "```" in text:
            return text.split("```")[1].split("```")[0].strip()
        return text.strip()
