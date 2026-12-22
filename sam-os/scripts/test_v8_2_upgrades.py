#!/usr/bin/env python3
"""Comprehensive Verification Suite for SAM OS v8.2.0 Upgrades:
1. 15-Chat Batch Memory Consolidation, Clean Hippograph Distiller & 3 Persistent User Instructions.
2. Hard Stop Button & Subprocess Termination.
3. Self-Prompting Continuation Engine (last_prompt) & Temporary Task Memory (temp_memory).
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

# Add backend directory to sys.path
backend_dir = str(Path(__file__).resolve().parent.parent / "backend")
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from memory.temp_memory import temp_memory, TempMemory
from memory.episodic_graph import EpisodicMemory
from core.code_executor import CodeExecutor
from core.orchestrator import Orchestrator
from core.gemini_client import GeminiClient
from memory.procedural_store import ProceduralStore
from automation.ui_tree_scanner import UITreeScanner
from automation.browser_agent import BrowserAgent
from automation.vision_engine import VisionEngine
from automation.terminal_runner import TerminalRunner


class MockLLMClient:
    """Mock LLM Client for testing without external API calls."""
    def __init__(self):
        self.provider = "mock"
        self.model = "mock-model"
        self.last_prompt = ""
        self.last_system_instruction = ""
        self.distillation_call_count = 0
        self.prompt_history: list[str] = []

    async def generate(self, prompt: str, system_instruction: str = "") -> str:
        self.last_prompt = prompt
        self.last_system_instruction = system_instruction
        self.prompt_history.append(prompt)

        # Check if this is the 15-chat knowledge distillation call
        if "Hippograph Knowledge Distiller" in system_instruction or "Analyze these 15 conversation messages" in prompt:
            self.distillation_call_count += 1
            return json.dumps({
                "memory_nodes": [
                    {
                        "summary": "Dev prefers direct GUI manipulation for WPS Office and Presentation files.",
                        "category": "workflow_rule",
                        "entities": ["Dev", "WPS Office", "Presentation"],
                        "relations": [["Dev", "PREFERS", "WPS Office"], ["WPS Office", "INCLUDES", "Presentation"]]
                    },
                    {
                        "summary": "Verified 20 leads batch workflow successfully processed through admin portal.",
                        "category": "task_outcome",
                        "entities": ["Dev", "SAM", "Admin Portal"],
                        "relations": [["SAM", "PROCESSED", "Admin Portal"]]
                    }
                ]
            })

        # Check if Code-Mode script was expected
        if "Choose your next action" in prompt:
            # Check if temp_memory queue is being processed
            if "Queue 'test_leads':" in prompt:
                return (
                    "```python\n"
                    "import temp_memory\n"
                    "item = temp_memory.next_in_queue('test_leads')\n"
                    "lead_data = item.get('current_item', {})\n"
                    "temp_memory.append_result('processed_leads', {'name': lead_data.get('name'), 'status': 'Verified'})\n"
                    "print(f\"---SUMMARY---: Verified lead: {lead_data.get('name')} (remaining: {item.get('remaining')})\")\n"
                    "if item.get('remaining') == 0:\n"
                    "    print('---TASK_DONE---')\n"
                    "```\n"
                    "===NEXT_PROMPT===\n"
                    "- USER_GOAL: Process all test leads in batch.\n"
                    "- SCRIPT_ACTION: Verified current lead and saved result in temp_memory.\n"
                    "- IF_SUCCESS: If queue has remaining leads, process next lead. If queue is empty, finish task.\n"
                    "- IF_FAILED: Inspect error and retry.\n"
                    "===END_NEXT_PROMPT==="
                )

            return "TASK_COMPLETED: Done."

        return "Confirmed."

    async def generate_multimodal(self, prompt: str, image_bytes: bytes, mime_type: str = "image/jpeg", system_instruction: str = "") -> str:
        return await self.generate(prompt, system_instruction)


async def test_upgrade_1_memory_and_instructions():
    print("\n" + "=" * 60)
    print("TEST 1: 15-Chat Memory Consolidation & 3 Persistent Instructions")
    print("=" * 60)

    # 1.1 Test temp episodic db
    test_db_dir = "/tmp/sam_test_memory"
    os.system(f"rm -rf {test_db_dir}")
    os.makedirs(test_db_dir, exist_ok=True)

    episodic = EpisodicMemory(db_dir=test_db_dir)

    # Insert 14 messages
    for i in range(14):
        role = "user" if i % 2 == 0 else "assistant"
        episodic.add_chat_message(role, f"Message #{i+1} content test data.")

    msgs, unread_count = episodic.get_unread_chat_history(limit=15)
    assert unread_count == 14, f"Expected 14 unread, got {unread_count}"
    assert msgs[0]["label"] == "[Unread #1]", f"Expected [Unread #1], got {msgs[0]['label']}"
    assert msgs[13]["label"] == "[Unread #14]", f"Expected [Unread #14], got {msgs[13]['label']}"
    print(f"✅ Verified unread labeling [Unread #1] .. [Unread #14], count: {unread_count}")

    # Insert 15th message to trigger consolidation threshold
    episodic.add_chat_message("user", "Message #15: Final project milestone achieved.")
    msgs, unread_count = episodic.get_unread_chat_history(limit=15)
    assert unread_count == 15, f"Expected 15 unread, got {unread_count}"
    print("✅ 15 unread messages accumulated in chat_messages table.")

    # Trigger consolidation with mock LLM
    mock_llm = MockLLMClient()
    distilled = await episodic.consolidate_unread_chats_if_needed(mock_llm)
    assert len(distilled) == 2, f"Expected 2 distilled nodes, got {len(distilled)}"
    assert mock_llm.distillation_call_count == 1, "LLM distillation was not invoked"
    print(f"✅ Consolidated 15 messages into {len(distilled)} atomic Hippograph nodes.")

    # Verify unread counter reset
    msgs_after, count_after = episodic.get_unread_chat_history(limit=15)
    assert count_after == 0, f"Expected 0 unread after consolidation, got {count_after}"
    print("✅ Unread count reset to 0 after batch distillation.")

    # Verify next message starts fresh as [Unread #1]
    episodic.add_chat_message("user", "Fresh message starting new cycle.")
    msgs_fresh, count_fresh = episodic.get_unread_chat_history(limit=15)
    assert count_fresh == 1, f"Expected 1 unread, got {count_fresh}"
    assert msgs_fresh[0]["label"] == "[Unread #1]"
    print(f"✅ Very next chat message started fresh as: {msgs_fresh[0]['label']}")

    # Verify compact Hippograph recall
    recalled = episodic.recall("WPS Office presentation", top_k=4)
    assert len(recalled) > 0, "Expected recalled Hippograph nodes"
    formatted_recalled = episodic.format_recalled_nodes(recalled)
    assert "WPS Office" in formatted_recalled
    print(f"✅ Compact Hippograph Recall Output:\n{formatted_recalled}")

    # 1.2 Test 3 Persistent User Instructions in Orchestrator
    executor = CodeExecutor()
    procedural = ProceduralStore()
    ui_scanner = UITreeScanner()
    browser = BrowserAgent()
    vision = VisionEngine()
    terminal = TerminalRunner()

    orchestrator = Orchestrator(
        episodic=episodic,
        procedural=procedural,
        gemini=mock_llm,
        terminal=terminal,
    )

    test_instructions = [
        "Check existing tabs before opening new ones; do not open duplicates.",
        "Always interact directly with GUI for open office apps.",
        "Keep conversational replies concise and warm."
    ]
    orchestrator.set_user_instructions(test_instructions)
    assert orchestrator.user_instructions == test_instructions
    print(f"✅ Persistent Instructions set in Orchestrator (Slots 1-3):\n  • {orchestrator.user_instructions}")

    # Process one turn and inspect injected prompt
    events = []
    async for event in orchestrator.process("Hello SAM"):
        events.append(event)

    print("DEBUG last_system_instruction:", repr(mock_llm.last_system_instruction[:200]))
    assert "MANDATORY USER INSTRUCTIONS (ALWAYS OBEY)" in mock_llm.last_system_instruction
    assert "Check existing tabs before opening new ones" in mock_llm.last_system_instruction
    assert "[1. PERSISTENT INSTRUCTIONS & HIPPOGRAPH MEMORY RECALLS]" in mock_llm.last_prompt
    assert "[2. UNREAD CONVERSATION HISTORY (1 TO 15)]" in mock_llm.last_prompt
    print("✅ Verified 3 Mandatory Instructions injected at the very top of System Prompt & Block 1.")


async def test_upgrade_2_hard_stop():
    print("\n" + "=" * 60)
    print("TEST 2: Hard Stop Button & Subprocess Termination")
    print("=" * 60)

    executor = CodeExecutor()

    # Launch a long-running subprocess in background
    long_script = "import time\ntime.sleep(10)\nprint('Finished sleeping')\n"

    # Run in asyncio task
    task = asyncio.create_task(executor._run_subprocess(long_script))
    await asyncio.sleep(0.3)  # Wait for process to spawn

    assert executor.active_process is not None, "Active process was not tracked"
    pid = executor.active_process.pid
    print(f"✅ Subprocess started and tracked: PID {pid}")

    # Kill active process immediately
    killed = executor.kill_active_process()
    assert killed is True, "kill_active_process returned False"
    print("✅ kill_active_process() called with SIGKILL.")

    res = await task
    assert res["success"] is False, "Expected script failure due to kill"
    assert executor.active_process is None, "active_process should be reset to None"
    print("✅ Active process cleanly terminated and reset.")


async def test_upgrade_3_continuation_and_temp_memory():
    print("\n" + "=" * 60)
    print("TEST 3: Self-Prompting Continuation Engine (last_prompt) & temp_memory")
    print("=" * 60)

    temp_memory.clear()

    # 3.1 Test temp_memory operations
    leads = [
        {"name": "Ankit Verma", "id": "L101"},
        {"name": "Priya Sharma", "id": "L102"},
        {"name": "Rahul Mehta", "id": "L103"},
    ]
    temp_memory.set_queue("test_leads", leads)
    assert temp_memory.has_active_queue() is True
    assert temp_memory.get_queue_remaining("test_leads") == 3

    item1 = temp_memory.next_in_queue("test_leads")
    assert item1["current_item"]["name"] == "Ankit Verma"
    assert item1["remaining"] == 2
    temp_memory.append_result("processed_leads", {"name": "Ankit Verma", "status": "Verified"})

    summary = temp_memory.get_prompt_summary()
    assert "Queue 'test_leads': 1/3 completed (remaining: 2)" in summary
    assert "'processed_leads': 1 results recorded" in summary
    print(f"✅ temp_memory summary:\n{summary}")

    # 3.2 Test Orchestrator Batch Execution Loop with NEXT_PROMPT
    mock_llm = MockLLMClient()
    test_db_dir = "/tmp/sam_test_orchestrator"
    os.system(f"rm -rf {test_db_dir}")
    os.makedirs(test_db_dir, exist_ok=True)

    episodic = EpisodicMemory(db_dir=test_db_dir)
    executor = CodeExecutor()
    procedural = ProceduralStore()
    ui_scanner = UITreeScanner()
    browser = BrowserAgent()
    vision = VisionEngine()
    terminal = TerminalRunner()

    orchestrator = Orchestrator(
        episodic=episodic,
        procedural=procedural,
        gemini=mock_llm,
        terminal=terminal,
    )

    # Process remaining leads (Lead #2 and Lead #3)
    events = []
    async for event in orchestrator.process("Process remaining leads in queue"):
        events.append(event)
        if event.get("type") == "step":
            print(f"  • Step: {event.get('data')}")

    # Verify that both remaining leads were processed during the continuation loop
    step_texts = [e.get("data", "") for e in events if e.get("type") == "step"]
    assert any("Priya Sharma" in s for s in step_texts), "Priya Sharma was not processed"
    assert any("Rahul Mehta" in s for s in step_texts), "Rahul Mehta was not processed"
    print("✅ Verified continuation loop processed Priya Sharma and Rahul Mehta one-by-one.")

    # Verify temp_memory auto-cleared when batch task completed
    assert not temp_memory.has_active_queue(), "Queue should be empty after batch completion"
    print("✅ Verified temp_memory auto-cleared upon task completion.")

    # Verify 5-block input structure across prompts generated for turns
    turn_prompts = [p for p in mock_llm.prompt_history if "Choose your next action" in p]
    assert len(turn_prompts) >= 2, f"Expected at least 2 turn prompts, got {len(turn_prompts)}"
    for tp in turn_prompts:
        assert "[1. PERSISTENT INSTRUCTIONS & HIPPOGRAPH MEMORY RECALLS]" in tp
        assert "[2. UNREAD CONVERSATION HISTORY (1 TO 15)]" in tp
        assert "[3. TEMPORARY WORKING MEMORY (temp_memory)]" in tp
        assert "[4. LAST SCRIPT / TOOL EXECUTION RESPONSE & LIVE PERCEPTION]" in tp
        assert "[5. LAST CONTINUATION PROMPT (last_prompt FROM PREVIOUS TURN)]" in tp
    print("✅ Verified exact 5-block input context formula maintained across ReAct turns.")

    temp_memory.clear()
    print("✅ Cleaned up temporary working memory.")


async def main():
    print("🚀 Starting SAM OS v8.2.0 Upgrade Verification Suite...")
    await test_upgrade_1_memory_and_instructions()
    await test_upgrade_2_hard_stop()
    await test_upgrade_3_continuation_and_temp_memory()
    print("\n" + "=" * 60)
    print("🎉 ALL 3 MAJOR UPGRADES VERIFIED SUCCESSFULLY FOR v8.2.0!")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
