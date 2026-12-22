from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)


class TaskContextManager:
    """Manages multi-turn task context modeled on browser-use's MessageManager/AgentBrain

    and Antigravity's Live Task Plan.

    3-Layer Rolling Context Architecture:
    - Layer 1: Immutable User Goal + Dynamic Phase Checklist (`self.plan_steps`)
    - Layer 2: Append-Only Episodic Turn Ledger (`self.turn_ledger`) with Ephemeral Observation Pruning
    - Layer 3: Failure Fingerprint & Strategy Escalation Tracker (`self.failed_strategies`)
    """

    def __init__(self, original_user_goal: str) -> None:
        # Layer 1: Pinned verbatim goal that can NEVER be overwritten or forgotten
        self.original_user_goal: str = original_user_goal.strip()
        self.plan_steps: list[str] = []
        self._init_default_plan(self.original_user_goal)

        # Layer 2: Append-only turn ledger (past turns rendered as 1-line ledger entries)
        self.turn_ledger: list[dict[str, Any]] = []

        # Layer 3: Failure fingerprints to forbid repeating unsuccessful methods
        self.failed_strategies: list[dict[str, Any]] = []

        # State tracking for delta computation
        self.last_state_snapshot: dict[str, Any] = {
            "url": "",
            "title": "",
            "window": "",
            "temp_memory_hash": "",
        }

    # ------------------------------------------------------------------
    # Layer 1: Goal & Dynamic Phase Checklist
    # ------------------------------------------------------------------
    def _init_default_plan(self, goal: str) -> None:
        """Initialize sensible initial phase steps based on user goal."""
        lower_g = goal.lower()
        if any(w in lower_g for w in ["excel", "sheet", "csv", "leads", "scrape", "extract", "table"]):
            self.plan_steps = [
                "[>] Phase 1: Navigate to portal/search & inspect target content",
                "[ ] Phase 2: Extract structured data records & store into temp_memory",
                "[ ] Phase 3: Verify extracted records & export/fill Excel spreadsheet",
                "[ ] Phase 4: Confirm file output exists and report completion",
            ]
        elif any(w in lower_g for w in ["search", "google", "find", "duckduckgo"]):
            self.plan_steps = [
                "[>] Phase 1: Execute web search & retrieve structured results",
                "[ ] Phase 2: Parse and format results into required structure",
                "[ ] Phase 3: Deliver final confirmed answer/output to Dev",
            ]
        else:
            self.plan_steps = [
                "[>] Phase 1: Inspect environment and execute initial action",
                "[ ] Phase 2: Verify outcome and complete task",
            ]

    def update_plan_from_brain(self, checklist_lines: list[str]) -> None:
        """Update plan steps from parsed ===AGENT_BRAIN=== checklist."""
        if checklist_lines:
            valid_lines = [line.strip() for line in checklist_lines if line.strip() and ("[" in line and "]" in line)]
            if valid_lines:
                self.plan_steps = valid_lines

    def format_plan_checklist(self) -> str:
        """Format the active phase checklist for prompt injection."""
        if not self.plan_steps:
            return "  (No phase steps defined)"
        return "\n".join(f"  {step}" for step in self.plan_steps)

    def has_unfinished_steps(self) -> bool:
        """Return True if any step in the checklist is pending or currently active."""
        if not self.plan_steps:
            return False
        # If any step is not completed ([x]), it is unfinished
        return any(("[ ]" in step or "[>]" in step) for step in self.plan_steps)

    def mark_step_completed(self, step_index: int) -> None:
        """Mark a specific step as completed and activate the next."""
        if 0 <= step_index < len(self.plan_steps):
            self.plan_steps[step_index] = self.plan_steps[step_index].replace("[>]", "[x]").replace("[ ]", "[x]")
            # Activate next pending step if available
            for i in range(step_index + 1, len(self.plan_steps)):
                if "[ ]" in self.plan_steps[i]:
                    self.plan_steps[i] = self.plan_steps[i].replace("[ ]", "[>]")
                    break

    def mark_all_completed(self) -> None:
        """Mark all phase checklist steps as completed ([x])."""
        self.plan_steps = [re.sub(r"\[[ >]\]", "[x]", s) for s in self.plan_steps]

    # ------------------------------------------------------------------
    # Layer 2: State Tracking & Delta Computation
    # ------------------------------------------------------------------
    def compute_state_change(
        self,
        current_url: str = "",
        current_title: str = "",
        current_window: str = "",
        temp_memory_summary: str = "",
    ) -> bool:
        """Compare current observation with previous to detect genuine state changes."""
        mem_hash = hashlib.md5(temp_memory_summary.encode("utf-8")).hexdigest()
        prev = self.last_state_snapshot

        url_changed = bool(current_url and current_url != prev.get("url"))
        title_changed = bool(current_title and current_title != prev.get("title"))
        window_changed = bool(current_window and current_window != prev.get("window"))
        mem_changed = bool(temp_memory_summary and mem_hash != prev.get("temp_memory_hash"))

        state_changed = url_changed or title_changed or window_changed or mem_changed

        # Update snapshot
        self.last_state_snapshot = {
            "url": current_url or prev.get("url", ""),
            "title": current_title or prev.get("title", ""),
            "window": current_window or prev.get("window", ""),
            "temp_memory_hash": mem_hash if temp_memory_summary else prev.get("temp_memory_hash", ""),
        }
        return state_changed

    # ------------------------------------------------------------------
    # Layer 2 & 3: Turn Ledger & Failure Escalation
    # ------------------------------------------------------------------
    def record_turn(
        self,
        turn: int,
        goal_attempted: str,
        script_summary: str,
        exit_status: str,
        state_changed: bool = False,
        is_failure: bool = False,
        failure_reason: str = "",
        action_type: str = "python",
    ) -> None:
        """Append an immutable 1-line turn summary to the ledger and track failure fingerprints."""
        clean_summary = script_summary.replace("\n", " ").strip()
        if len(clean_summary) > 160:
            clean_summary = clean_summary[:160] + "..."

        ledger_entry = {
            "turn": turn,
            "goal_attempted": goal_attempted.strip() or f"Turn {turn} execution",
            "script_summary": clean_summary,
            "state_changed": state_changed,
            "exit_status": exit_status,  # "SUCCESS" | "ERROR" | "NO_CHANGE"
            "action_type": action_type,
        }
        self.turn_ledger.append(ledger_entry)

        # Detect failures or 0-row extractions
        lower_summary = clean_summary.lower()
        auto_failure = (
            exit_status == "ERROR"
            or is_failure
            or "0 rows" in lower_summary
            or "empty table" in lower_summary
            or "returned 0" in lower_summary
            or "failed after" in lower_summary
            or "syntaxerror" in lower_summary
            or "typeerror" in lower_summary
            or (not state_changed and "extract" in goal_attempted.lower())
        )

        if auto_failure:
            reason = failure_reason or clean_summary
            self.failed_strategies.append({
                "turn": turn,
                "action": goal_attempted.strip() or f"Turn {turn} strategy",
                "reason": reason[:140],
            })

    def format_turn_ledger(self) -> str:
        """Format the complete turn-by-turn action ledger (~35 tokens per past turn)."""
        if not self.turn_ledger:
            return "• (No prior actions executed in this session)"

        lines = []
        for entry in self.turn_ledger:
            sc_text = "True" if entry["state_changed"] else "False"
            lines.append(
                f"• Turn {entry['turn']} [{entry['exit_status']} | State Changed: {sc_text}] "
                f"Goal: {entry['goal_attempted']} -> Result: {entry['script_summary']}"
            )

        # Append failure warnings if any failed strategies occurred
        if self.failed_strategies:
            lines.append("\n• ⚠️ BLOCKED / FAILED APPROACHES (DO NOT REPEAT):")
            for fail in self.failed_strategies:
                lines.append(
                    f"  - In Turn {fail['turn']}, '{fail['action']}' failed or produced no state change "
                    f"(Reason: {fail['reason']}). You MUST switch to a different strategy on this turn!"
                )

        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Deterministic 5-Block Prompt Context Formula
    # ------------------------------------------------------------------
    def build_turn_prompt(
        self,
        current_turn: int,
        max_turns: int,
        instructions_block: str,
        hippograph_context: str,
        procedural_context: str,
        recent_history_str: str,
        temp_memory_str: str,
        windows_str: str,
        chrome_tabs_str: str,
        dom_snapshot_str: str = "",
        observation_details: str = "",
        skill_context: str = "",
        completion_rejection_warning: str = "",
    ) -> str:
        """Assemble the deterministic 5-Block input context formula for turn N."""
        ledger_formatted = self.format_turn_ledger()
        plan_formatted = self.format_plan_checklist()

        # Build live observation section for TURN N ONLY (ephemeral observation pruning)
        obs_lines = [
            f"• Current Turn: {current_turn}/{max_turns}",
            f"• Active Desktop Windows:\n{windows_str}",
            f"• Active Chrome Tabs:\n{chrome_tabs_str}",
        ]
        if dom_snapshot_str:
            obs_lines.append(f"• Active Page Indexed DOM Snapshot (Interactive Elements):\n{dom_snapshot_str}")
        if observation_details:
            obs_lines.append(f"• Additional Live Observation Details:\n{observation_details}")

        live_obs_str = "\n".join(obs_lines)

        rejection_header = ""
        if completion_rejection_warning:
            rejection_header = (
                f"\n🚨 [CRITICAL VERIFICATION NOTICE]\n"
                f"{completion_rejection_warning}\n"
                f"==================================================================\n\n"
            )

        prompt = (
            f"{rejection_header}"
            "==================================================================\n"
            "[1. PERSISTENT USER RULES & HIPPOGRAPH MEMORY RECALLS]\n"
            f"• Mandatory User Instructions (1-3):\n{instructions_block}\n"
            f"• Distilled Hippograph Facts & Procedural Memory:\n{hippograph_context}\n"
            f"{procedural_context}\n\n"
            "[2. RECENT CONVERSATION HISTORY (LAST 15 MESSAGES)]\n"
            f"{recent_history_str}\n\n"
            "[3. IMMUTABLE TASK CONTRACT & LIVE PHASE PLAN]\n"
            f"• Original User Request (IMMUTABLE): \"{self.original_user_goal}\"\n"
            f"• Live Phase Checklist:\n{plan_formatted}\n"
            f"• Active Temporary Memory (temp_memory tables, queues, & variables):\n{temp_memory_str}\n\n"
            "[4. COMPLETE TURN-BY-TURN ACTION LEDGER (TURNS 1 TO CURRENT)]\n"
            f"{ledger_formatted}\n\n"
            f"[5. LIVE CURRENT OBSERVATION (TURN {current_turn} ONLY)]\n"
            f"{live_obs_str}\n"
        )

        if skill_context:
            prompt += f"\n{skill_context}\n"

        prompt += (
            "==================================================================\n\n"
            "MANDATORY TURN REQUIREMENT:\n"
            "You MUST output an ===AGENT_BRAIN=== reflection block evaluating what just happened "
            "BEFORE outputting your Python script or action directive:\n\n"
            "===AGENT_BRAIN===\n"
            "- EVAL_PREVIOUS_TURN: [Success | Failed | Partial | First Turn] — Explain honestly whether the previous turn's script actually achieved its goal based on Live Observation & temp_memory.\n"
            "- MEMORY_STATE: Note key extracted facts, current queue index, or which method just failed so it is never repeated.\n"
            "- PLAN_CHECKLIST:\n"
            "  [x] Step 1: <completed step>\n"
            "  [>] Step 2: <current active step>\n"
            "  [ ] Step 3: <remaining step>\n"
            "- NEXT_GOAL & STRATEGY: State the exact action for THIS turn. If previous strategy failed or returned 0 items, explicitly name the NEW fallback strategy you are switching to!\n"
            "===END_AGENT_BRAIN===\n\n"
            "```python\n"
            "# Your Code-Mode script here\n"
            "...\n"
            "print('---SUMMARY---: ...')\n"
            "```"
        )
        return prompt


# ----------------------------------------------------------------------
# Standalone AgentBrain Parsing Utility
# ----------------------------------------------------------------------
def parse_agent_brain(text: str) -> dict[str, Any]:
    """Parse structured fields from an ===AGENT_BRAIN=== ... ===END_AGENT_BRAIN=== block."""
    result: dict[str, Any] = {
        "found": False,
        "eval_previous_turn": "",
        "memory_state": "",
        "plan_checklist": [],
        "next_goal": "",
        "full_brain_text": "",
    }

    match = re.search(r"===AGENT_BRAIN===\s*(.*?)\s*===END_AGENT_BRAIN===", text, re.DOTALL)
    if not match:
        # Fallback if closing delimiter was omitted
        match = re.search(r"===AGENT_BRAIN===\s*(.*?)(?=```python|```|TASK_COMPLETED:|$)", text, re.DOTALL)

    if not match:
        return result

    raw_brain = match.group(1).strip()
    result["found"] = True
    result["full_brain_text"] = raw_brain

    # Extract EVAL_PREVIOUS_TURN
    eval_m = re.search(r"-\s*EVAL_PREVIOUS_TURN:\s*(.*?)(?=\n-\s*[A-Z_]+:|$)", raw_brain, re.DOTALL)
    if eval_m:
        result["eval_previous_turn"] = eval_m.group(1).strip()

    # Extract MEMORY_STATE
    mem_m = re.search(r"-\s*MEMORY_STATE:\s*(.*?)(?=\n-\s*[A-Z_]+:|$)", raw_brain, re.DOTALL)
    if mem_m:
        result["memory_state"] = mem_m.group(1).strip()

    # Extract PLAN_CHECKLIST lines
    plan_m = re.search(r"-\s*PLAN_CHECKLIST:\s*(.*?)(?=\n-\s*[A-Z_]+:|$)", raw_brain, re.DOTALL)
    if plan_m:
        lines = [line.strip() for line in plan_m.group(1).splitlines() if line.strip() and ("[" in line and "]" in line)]
        result["plan_checklist"] = lines

    # Extract NEXT_GOAL
    goal_m = re.search(r"-\s*NEXT_GOAL(?:\s*&\s*STRATEGY)?:\s*(.*?)(?=\n-\s*[A-Z_]+:|$)", raw_brain, re.DOTALL)
    if goal_m:
        result["next_goal"] = goal_m.group(1).strip()

    return result
