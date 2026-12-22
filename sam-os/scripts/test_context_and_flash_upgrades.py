#!/usr/bin/env python3
"""
Verification Suite for SAM-OS Continuous Context, KV-Cache Multi-Turn Loop,
Parallel Native Tools, Working Artifacts, Notepad, and Flash Optimizations.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)


def test_phase1_read_file_spill_selectors_and_notepad():
    print("\n--- TEST 1: Phase 1 (Line-ranged read_file, Disk Spill, Selectors, Notepad) ---")
    from automation.extended_tools import ExtendedToolsExecutor
    from automation.global_commands import GlobalCommandExecutor
    import core.context_window_system as cws

    ext = ExtendedToolsExecutor()
    gce = GlobalCommandExecutor()

    with tempfile.TemporaryDirectory() as td:
        # 1. Line-ranged read_file & outline mode
        big_file = Path(td) / "big_module.py"
        lines = [f"def fn_{i}(x):\n    return x + {i}" for i in range(1, 301)]
        big_file.write_text("\n".join(lines), encoding="utf-8")

        res_slice = ext.handle_read_file([str(big_file), "20", "45"])
        assert res_slice["status"] == "success"
        r = res_slice["result"]
        assert r["start_line"] == 20 and r["end_line"] == 45
        assert "L20:" in r["content"] and "L45:" in r["content"]
        assert r["total_lines"] == 600

        res_outline = ext.handle_read_file([str(big_file), "outline"])
        assert res_outline["status"] == "success"
        assert "def fn_1(" in res_outline["result"]["content"]
        assert len(res_outline["result"]["content"]) < 7000
        print("  [PASS] read_file line slicing and outline mode verified.")

        # 2. Terminal command output cap + disk spill
        res_term = gce.handle_terminal_command(["python3 -c \"print('A' * 12000)\""])
        assert res_term["status"] == "success"
        assert len(res_term["output"]) < 6000
        assert res_term.get("spill_path") and os.path.exists(res_term["spill_path"])
        try:
            os.remove(res_term["spill_path"])
        except Exception:
            pass
        print("  [PASS] terminal_command head+tail pruning & ~/.sam/spill verified.")

        # 3. scan_dom_elements preserves CSS selectors
        fake_bridge = MagicMock()
        fake_bridge.scan_dom_elements.return_value = {
            "status": "SUCCESS",
            "elements": [
                {"id": 1, "type": "button", "label": "Submit Lead", "selector": "button[data-testid='submit-lead']", "value": ""},
                {"id": 2, "type": "textField", "label": "Phone", "selector": "input#lead_phone", "value": ""},
            ],
        }
        with patch.object(gce, "_get_samtools", return_value=fake_bridge):
            dom_res = gce.handle_scan_dom_elements([])
            assert dom_res["status"] == "success"
            assert "button[data-testid='submit-lead']" in dom_res["remarks"]
            assert "input#lead_phone" in dom_res["remarks"]
        print("  [PASS] scan_dom_elements preserves CSS selectors in remarks.")

        # 4. Notepad tool with isolated context manager
        isolated_mgr = cws.ContextWindowManager(base_dir=td)
        old_mgr = cws._context_manager
        cws._context_manager = isolated_mgr
        try:
            n1 = gce.execute_parsed_command("notepad", ["write", "selectors", "input#email, button.send"])
            assert n1["status"] == "success"
            n2 = gce.execute_parsed_command("notepad", ["append", "selectors", "div.confirm"])
            assert n2["status"] == "success"
            n3 = gce.execute_parsed_command("notepad", ["read", "selectors"])
            assert "input#email, button.send" in n3["output"]
            assert "div.confirm" in n3["output"]
            print("  [PASS] notepad write/append/read verified.")
        finally:
            cws._context_manager = old_mgr


async def test_phase2_continuous_context_artifacts_and_compaction():
    print("\n--- TEST 2: Phase 2 (Continuous Context, Working Artifacts, Compaction) ---")
    from core.context_window_system import ContextWindowManager
    import automation.global_commands as gc_mod

    with tempfile.TemporaryDirectory() as td:
        mgr = ContextWindowManager(base_dir=td)

        # Idle context.md must be lean (no duplicate 8.7KB SYSTEM_INSTRUCTION_PROMPT inside # Role)
        idle_text = mgr.active_file.read_text(encoding="utf-8")
        assert len(idle_text) < 7000, f"Idle context.md too bloated: {len(idle_text)} chars"
        assert "How to work in real word" not in idle_text
        print(f"  [PASS] Idle context.md compact ({len(idle_text)} chars) with zero prompt duplication.")

        # Mock GlobalCommandExecutor so Message 1 captures API details & token
        fake_exec = MagicMock()
        fake_exec.execute_raw_command.side_effect = [
            {
                "status": "success",
                "remarks": "Retrieved API request details",
                "result": {
                    "details": {
                        "url": "https://api.example.com/v2/leads",
                        "method": "POST",
                        "authorization": "Bearer eyJ_SUPER_SECRET_TOKEN_999",
                        "headers": {"Authorization": "Bearer eyJ_SUPER_SECRET_TOKEN_999", "Content-Type": "application/json"},
                        "payload": {"name": "Alice", "phone": "9999999999"},
                    }
                },
            },
            {
                "status": "success",
                "remarks": "Navigated to dashboard",
                "result": {"url": "https://example.com/dashboard"},
            },
            {
                "status": "success",
                "remarks": "Read 'app.py' (1000 bytes). Showing lines 1-40 of 200.",
                "result": {
                    "path": "/tmp/app.py",
                    "start_line": 1,
                    "end_line": 40,
                    "total_lines": 200,
                    "content": "L1: import requests\n" + ("L2: x = 1\n" * 60),
                },
            },
            {
                "status": "success",
                "remarks": "Saved notepad",
                "result": {"section": "api_plan", "content": "Use POST /v2/leads"},
            },
        ]

        with patch.object(gc_mod, "get_global_command_executor", return_value=fake_exec):
            # Message 1: inspect API & token
            mgr.handle_user_chat("Get the endpoints and auth token from the tab")
            mgr.handle_ai_response('user_message {"Fetching API details..."} get_api_request_details ["/v2/leads"]', is_manual=False)
            mgr.handle_ai_response('user_message {"Found endpoint and Bearer token."}', is_manual=False)

            # Messages 2, 3, 4: unrelated intermediate chats
            mgr.handle_user_chat("Navigate to dashboard")
            mgr.handle_ai_response('user_message {"Opening dashboard..."} navigate_tab ["dashboard"]', is_manual=False)
            mgr.handle_ai_response('user_message {"Opened dashboard."}', is_manual=False)

            mgr.handle_user_chat("Inspect /tmp/app.py lines 1 to 40")
            mgr.handle_ai_response('user_message {"Reading app.py..."} read_file ["/tmp/app.py", 1, 40]', is_manual=False)
            mgr.handle_ai_response('user_message {"Read app.py."}', is_manual=False)

            mgr.handle_user_chat("Do one quick check")
            mgr.handle_ai_response('user_message {"Checked."}', is_manual=False)

            # Message 5: ask to implement using same token and endpoint from 4 messages ago
            res5 = mgr.handle_user_chat("Implement the API call using the same token and api endpoints")
            ctx5 = res5["active_context"]

            assert "https://api.example.com/v2/leads" in ctx5
            assert "Bearer eyJ_SUPER_SECRET_TOKEN_999" in ctx5
            assert "/tmp/app.py" in ctx5
            assert len(ctx5) < 25000, f"Continuous context exceeded budget: {len(ctx5)} chars"
            print("  [PASS] API URL, Bearer token, and file index survived across 5 continuous messages.")

        # Test async auto_ai_compact directly inside running event loop
        for i in range(12):
            mgr.record_native_tool_step(
                "terminal_command",
                f"terminal_command ['echo step {i}']",
                {"status": "success", "remarks": f"ok {i}", "result": "X" * 800},
                duration=0.01,
            )

        fake_ai = MagicMock()
        async def _mock_generate(prompt, system_instruction=""):
            return "### Compact Summary\nExecuted steps 1-10; API endpoint https://api.example.com/v2/leads verified."
        fake_ai.generate = _mock_generate

        compacted_ok = await mgr.auto_ai_compact(ai_client=fake_ai, preserve_count=4)
        assert compacted_ok is True
        after_ctx = mgr.active_file.read_text(encoding="utf-8")
        assert "Bearer eyJ_SUPER_SECRET_TOKEN_999" in after_ctx
        assert "Executed steps 1-10" in after_ctx
        print("  [PASS] Async auto_ai_compact ran cleanly without blocking and preserved working_artifacts.")


async def test_phase3_and_4_parallel_native_orchestrator():
    print("\n--- TEST 3: Phase 3 & 4 (Progressive Tools, KV-Cache Messages, Parallel Native Execution) ---")
    from core.tool_registry import detect_initial_toolsets, get_tool_schemas, native_call_to_args_and_display
    from core.orchestrator import Orchestrator
    from memory.episodic_graph import EpisodicMemory
    from memory.procedural_store import ProceduralStore
    from automation.terminal_runner import TerminalRunner
    import core.context_window_system as cws
    import automation.global_commands as gc_mod

    # 1. Progressive tool disclosure
    core_only = detect_initial_toolsets("Fix bug in server.py line 20")
    assert "browser" not in core_only
    with_browser = detect_initial_toolsets("Open Chrome tab and inspect API endpoint")
    assert "browser" in with_browser
    assert len(get_tool_schemas(core_only)) < len(get_tool_schemas(with_browser))
    print("  [PASS] Progressive tool loading excludes browser tools on coding tasks.")

    # 2. Lossless arg mapping
    args_l, disp = native_call_to_args_and_display("read_file", {"path": "/tmp/a.py", "start_line": 10, "end_line": 50})
    assert args_l == ["/tmp/a.py", "10", "50"]
    assert "read_file" in disp
    print("  [PASS] native_call_to_args_and_display converts line ranges cleanly.")

    # 3. Orchestrator parallel native tool execution + KV-cache prefix check
    with tempfile.TemporaryDirectory() as td:
        isolated_mgr = cws.ContextWindowManager(base_dir=td)
        old_mgr = cws._context_manager
        cws._context_manager = isolated_mgr

        try:
            files_created = []
            for idx in range(3):
                fp = Path(td) / f"f{idx}.txt"
                fp.write_text(f"L1: data_{idx}\nL2: value_{idx}\n", encoding="utf-8")
                files_created.append(str(fp))

            captured_calls = []

            class MockGemini:
                provider = "gemini"
                model = "gemini-2.5-flash"
                is_configured = True

                async def generate_turn(self, messages, system_instruction="", tool_schemas=None, thinking_budget=None, temperature=0.5):
                    # Snapshot messages & system_instruction to check KV-cache prefix stability
                    captured_calls.append({
                        "msg_count": len(messages),
                        "first_msg": messages[0]["text"],
                        "sys_inst": system_instruction,
                        "thinking_budget": thinking_budget,
                    })
                    if len(captured_calls) == 1:
                        return {
                            "text": "Reading all 3 files in parallel...",
                            "tool_calls": [
                                {"id": f"c_{i}", "name": "read_file", "args": {"path": files_created[i], "start_line": 1, "end_line": 10}}
                                for i in range(3)
                            ],
                            "raw_content": None,
                            "provider": "gemini",
                            "error": None,
                        }
                    return {
                        "text": "All 3 files were read cleanly: data_0, data_1, data_2. Everything is verified and ready for use across the project.",
                        "tool_calls": [],
                        "raw_content": None,
                        "provider": "gemini",
                        "error": None,
                    }

                async def generate(self, prompt, system_instruction="", thinking_budget=None):
                    return "Summary answer."

            ep = EpisodicMemory(db_dir=td)
            proc = ProceduralStore(db_dir=td)
            orch = Orchestrator(ep, proc, MockGemini(), TerminalRunner(default_cwd=td))

            events = []
            async for ev in orch.process("Read f0, f1, and f2 and summarize them"):
                events.append(ev)

            steps = [e for e in events if e.get("type") == "step"]
            completes = [e for e in events if e.get("type") == "complete"]
            assert len(steps) == 3, f"Expected 3 executed steps, got {len(steps)}"
            assert len(completes) == 1
            assert "data_0" in completes[0]["text"]

            # Verify KV-cache prefix stability: Turn 1 and Turn 2 share identical system_instruction & message[0]
            assert len(captured_calls) == 2
            assert captured_calls[0]["sys_inst"] == captured_calls[1]["sys_inst"]
            assert captured_calls[0]["first_msg"] == captured_calls[1]["first_msg"]
            assert captured_calls[0]["thinking_budget"] == 1024
            assert captured_calls[1]["thinking_budget"] == 512
            print("  [PASS] Parallel native tool execution + identical KV-cache prefix verified.")
        finally:
            cws._context_manager = old_mgr


async def test_phase5_memory_and_subagent():
    print("\n--- TEST 4: Phase 5 (HippoGraph Dedup & Batching, Codebase Subagent) ---")
    from memory.episodic_graph import EpisodicMemory
    from core.context_window_system import ContextWindowManager
    from workers.codebase_worker import CodebaseWorker

    with tempfile.TemporaryDirectory() as td:
        # 1. HippoGraph deduplication
        ep = EpisodicMemory(db_dir=td)
        id1 = ep.store("User prefers dark mode and concise answers", ["User", "preference"])
        id2 = ep.store("User prefers dark mode and concise answers", ["User", "preference"])
        assert id1 == id2, "Duplicate memory created new node instead of deduplicating!"
        cnt = ep._conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
        assert cnt == 1
        print("  [PASS] EpisodicMemory.store deduplicates identical memories.")

        # 2. Batch threshold raised to 14
        mgr = ContextWindowManager(base_dir=td)
        for i in range(6):
            mgr.add_chat_message("user" if i % 2 == 0 else "assistant", f"Regular chat line {i}")
        mem_res = await mgr.check_and_memorize_chats_if_needed(None, ep)
        assert mem_res["status"] == "buffered" and mem_res["threshold"] == 14
        print("  [PASS] HippoGraph distillation buffers up to 14 messages instead of firing at 4.")

        # 3. Isolated CodebaseWorker subagent
        sample_src = Path(td) / "auth.py"
        sample_src.write_text("def verify_token(tok):\n    return tok.startswith('Bearer ')\n", encoding="utf-8")
        cw = CodebaseWorker()

        class FakeSubAI:
            is_configured = True
            async def generate_turn(self, messages, system_instruction="", tool_schemas=None, thinking_budget=None, temperature=0.3):
                if len(messages) == 1:
                    return {
                        "text": "",
                        "tool_calls": [{"id": "s1", "name": "grap_text", "args": {"path": td, "query": "verify_token"}}],
                        "raw_content": None,
                        "provider": "gemini",
                        "error": None,
                    }
                return {
                    "text": "Found `verify_token` at auth.py:1 checking Bearer prefix.",
                    "tool_calls": [],
                    "raw_content": None,
                    "provider": "gemini",
                    "error": None,
                }

        sub_res = await cw.analyze_with_subagent(td, "Where is token verified?", ai_client=FakeSubAI())
        assert sub_res["success"] is True
        assert "verify_token" in sub_res["summary"]
        assert len(sub_res["summary"]) <= 2450
        print("  [PASS] Isolated CodebaseWorker subagent returns compact file:line answer.")


async def test_phase6_fixes_verification():
    print("\n--- TEST 5: Phase 6 Fixes (write_code, Subagent Context, Plan Gate, Wake Word, Live Delegation) ---")
    import threading
    from automation.extended_tools import ExtendedToolsExecutor
    import core.context_window_system as cws
    from core.context_window_system import ContextWindowManager
    from core.live_notepad import ImplementationPlanManager
    from core.gemini_live_bridge import (
        build_live_tool_declarations,
        is_complex_terminal_command,
    )
    from server import match_wake_phrase_transcript

    with tempfile.TemporaryDirectory() as td:
        # 1. write_code append / create on empty old_text (no char-splitting corruption!)
        ext = ExtendedToolsExecutor()
        new_file = Path(td) / "sub" / "hello.py"
        r1 = ext.handle_write_code([str(new_file), 'def greet():\n    return "hi"'])
        assert r1["status"] == "success"
        r2 = ext.handle_write_code([str(new_file), "", 'def bye():\n    return "bye"'])
        assert r2["status"] == "success"
        txt = new_file.read_text(encoding="utf-8")
        assert txt.strip() == 'def greet():\n    return "hi"\ndef bye():\n    return "bye"', f"Unexpected file text: {txt!r}"
        r3 = ext.handle_write_code([str(new_file), 'return "hi"', 'return "hello"'])
        assert r3["status"] == "success"
        assert 'return "hello"' in new_file.read_text(encoding="utf-8")
        print("  [PASS] write_code creates new files, appends on empty old_text, and replaces normally.")

        # 2. Subagents in context memory (inside stable_prefix; idle context.md remains < 7000 chars)
        mgr = ContextWindowManager(base_dir=td)
        assert mgr.active_file.exists()
        assert len(mgr.active_file.read_text(encoding="utf-8")) < 7000
        fake_sub_summary = [
            {
                "handle": "video_editor",
                "name": "Video Editor",
                "role": "Video editing specialist",
                "nodes": "none",
                "tools": "built-in",
            }
        ]
        with patch.object(mgr, "_get_available_subagents_summary", return_value=fake_sub_summary):
            mgr.handle_user_chat("edit my video")
            comps = mgr.build_prompt_components("edit my video")
            assert "@video_editor" in comps["stable_prefix"]
            assert "# AVAILABLE SPECIALIST SUBAGENTS" in comps["stable_prefix"]
        print("  [PASS] Active subagents appear in stable_prefix without inflating idle context.md.")

        # 3. ImplementationPlanManager chat_id scoping, set_step_status, and approval gate
        fake_home = Path(td)
        with patch("core.live_notepad.Path.home", return_value=fake_home), patch(
            "core.live_notepad.get_sam_workspace_dir",
            side_effect=lambda sub=None: (fake_home / "sam_workspace" / sub) if sub else (fake_home / "sam_workspace"),
        ):
            plan_mgr = ImplementationPlanManager()
            saved = plan_mgr.save_plan(
                title="Complex Refactor",
                steps_json=["Inspect modules", "Apply edits", "Run tests"],
                target_files=["a.py"],
                status="pending_approval",
                chat_id="chat_alpha",
            )
            pid = saved["plan_id"]
            assert plan_mgr.get_plan(chat_id="chat_alpha") is not None
            assert plan_mgr.get_plan(chat_id="chat_beta") is None, "Plan leaked across chat threads!"
            assert Path(saved["markdown_path"]).exists()

            upd = plan_mgr.update_plan(pid, operation="set_step_status", step_index=1, step_status="in_progress")
            assert upd["steps"][0]["status"] == "in_progress"
            upd2 = plan_mgr.update_plan(pid, operation="set_step_status", step_index=1, step_status="done")
            assert upd2["steps"][0]["status"] == "done" and upd2["steps"][0]["done"] is True

            wait_result: dict = {}

            def _waiter():
                wait_result.update(plan_mgr.request_approval(pid, timeout=5.0))

            t = threading.Thread(target=_waiter, daemon=True)
            t.start()
            time.sleep(0.05)
            res_ok = plan_mgr.resolve_approval(pid, approved=True, feedback="Looks good")
            t.join(timeout=2.0)
            assert res_ok is True
            assert wait_result.get("approved") is True

            plan_mgr.update_plan(pid, operation="complete")
            assert plan_mgr.get_plan(chat_id="chat_alpha") is None, "Completed plan should not reload as active!"
        print("  [PASS] Plan chat_id scoping, Antigravity step statuses, and approval wait gate verified.")

    # 4. Wake-word punctuation normalization
    m1, norm1 = match_wake_phrase_transcript("Wake up, SAM!")
    assert m1 == "wake up sam" and norm1 == "wake up sam"
    m2, _ = match_wake_phrase_transcript("Hey, Sam...")
    assert m2 == "hey sam"
    print("  [PASS] Wake-word transcript matching handles punctuation cleanly.")

    # 5. Live Mode tool split + terminal install guard
    decls = build_live_tool_declarations()
    names = {fd.name for fd in decls[0].function_declarations}
    assert "delegate_to_main_sam" in names
    assert "navigate_tab" in names
    assert "terminal_command" in names
    for excluded in ("write_code", "write_xlsx", "research_codebase", "run_subagent", "create_subagent", "install_node_dependency"):
        assert excluded not in names, f"Heavy tool {excluded} should not be exposed directly on Live!"
    assert is_complex_terminal_command("pip install openpyxl") is True
    assert is_complex_terminal_command("npm install lucide-react") is True
    assert is_complex_terminal_command("ls -la && git status") is False
    assert is_complex_terminal_command("nvidia-smi") is False
    print("  [PASS] Live Mode exposes delegate_to_main_sam, excludes heavy builders, and guards installs.")


async def test_phase7_all_approved_upgrades():
    print("\n--- TEST 7: Phase 7 Upgrades (Macros, Inspect Recovery, Subagents 200, Preview, Media Gen, Favorites, Live Stream) ---")
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import openpyxl
    from docx import Document
    from pptx import Presentation
    import server
    from automation.recording_compiler import RecordingCompiler
    from automation.global_commands import GlobalCommandExecutor
    from core.context_window_system import ContextWindowManager
    from core.gemini_client import GeminiClient
    from core.gemini_live_bridge import LIVE_MODEL_MAP
    from subagents.models import SubagentTemplate, SubagentExecutionPolicy
    from subagents.runtime import SubagentRuntime

    # 1. RecordingCompiler: selectors + generate_macro_node_addon + builtin recorded_macro node
    with tempfile.TemporaryDirectory() as td:
        tmp_path = Path(td)
        from automations.addon_registry import get_addon_registry
        sam_home_tmp = tmp_path / "sam_home"
        sam_home_tmp.mkdir(parents=True, exist_ok=True)
        with patch.dict(os.environ, {"SAM_APP_HOME": str(sam_home_tmp)}):
            get_addon_registry().reload_all()
            rc = RecordingCompiler(storage_dir=tmp_path / "macros")
            sample_rec = {
                "url": "https://example.com/login",
                "title": "Example Login",
                "steps": [
                    {
                        "type": "input",
                        "selector": "input#email",
                        "xpath": "//*[@id='email']",
                        "selectors": ["input#email", "input[name='email']"],
                        "label": "Email Address",
                        "value": "dev@example.com",
                    },
                    {
                        "type": "click",
                        "selector": "button[type='submit']",
                        "xpath": "//button[@type='submit']",
                        "selectors": ["button[type='submit']"],
                        "label": "Sign In",
                    },
                ],
            }
            compiled = rc.compile_and_save(sample_rec, macro_name="CRM Demo Login")
            assert compiled["name"] == "crm_demo_login"
            assert len(compiled.get("parameters", [])) == 1
            assert "input#email" in (compiled["steps_list"][0].get("selectors") or [compiled["steps_list"][0].get("selector")])
            macro_node = rc.generate_macro_node_addon("CRM Demo Login", compiled)
            assert macro_node.get("kind") == "macro_crm_demo_login"
            node_py = Path(macro_node["file_path"])
            assert node_py.exists()
            assert "handle_run_recorded_macro" in node_py.read_text(encoding="utf-8")

            from automations.builtin_nodes.recorded_macro import NODE_MANIFEST as REC_MANIFEST
            assert REC_MANIFEST["kind"] == "recorded_macro"
            print("  [PASS] Browser recording compiler generates macro addon + builtin recorded_macro node.")

            # 2. get_inspect_element action recovery + DOM fallback remarks
            gce = GlobalCommandExecutor()
            fake_bridge = MagicMock()
            fake_bridge.get_inspect_element.return_value = {
                "status": "SUCCESS",
                "action_result": {"status": "SUCCESS", "action": "click"},
                "elements": [
                    {
                        "tag": "button",
                        "id": "submit-btn",
                        "selector": "#submit-btn",
                        "selectors": {
                            "css": "#submit-btn",
                            "match_count": 1,
                            "pierce": "#submit-btn",
                            "xpath": "//*[@id='submit-btn']",
                            "playwright": "#submit-btn",
                            "puppeteer": "#submit-btn",
                        },
                        "rect": {"x": 10, "y": 20, "width": 80, "height": 32},
                        "isVisible": True,
                        "accessibility": {"role": "button", "name": "Submit"},
                    }
                ],
            }
            fake_bridge.execute_dom_action.return_value = {
                "status": "FAILED",
                "error": "Target element obscured",
            }
            with patch.object(gce, "_get_samtools", return_value=fake_bridge):
                res_insp = gce.handle_get_inspect_element(["#submit-btn", "example.com", "click", "", "0", "0", "false"])
                assert res_insp["status"] == "success"
                assert "UniqueCSS (matches=1): `#submit-btn`" in res_insp["remarks"]
                assert "Action Executed (click):" in res_insp["remarks"]

                res_dom_fail = gce.handle_execute_dom_action(["42", "click"])
                assert res_dom_fail["status"] == "failed"
                assert "get_inspect_element" in res_dom_fail["remarks"]
            print("  [PASS] get_inspect_element unified selectors + action recovery & fallback instructions verified.")

            # 3. Subagent runtime max_turns up to 200 + empty-turn spinout circuit breaker + unfinished status
            rt = SubagentRuntime()
            agent_tpl = SubagentTemplate(
                handle="test_spin_worker",
                name="Test Worker",
                role="Verify max steps and spinout guard",
                allowed_tools=["read_file"],
                execution_policy=SubagentExecutionPolicy(max_steps=120),
            )
            rt._registry.save_subagent(agent_tpl)
            proj = rt._projects.create_or_update_project(title="Test Spinout Project")
            fake_client = MagicMock()
            fake_client.provider = "gemini"
            fake_client.model = "gemini-2.5-flash"

            call_count = 0

            async def _always_empty(**kwargs):
                nonlocal call_count
                call_count += 1
                return {"text": "", "thought": "thinking only", "tool_calls": [], "error": None}

            fake_client.generate_turn = _always_empty
            with patch("subagents.runtime.build_subagent_gemini_client", return_value=fake_client):
                spin_res = await rt.run(handle="test_spin_worker", project_id=proj.project_id, task="Do something")
                assert spin_res["status"] == "failed"
                assert call_count <= 4, f"Expected early spinout stop, called {call_count} times"
            print("  [PASS] Subagent max_steps=120 preserved & thought-only spinout stops cleanly as failed.")

            # 4. /workspace/preview for xlsx, docx, pptx, html + /lab/favorites/catalog
            ws_dir = tmp_path / "workspace"
            ws_dir.mkdir(parents=True, exist_ok=True)
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Leads"
            ws.append(["Name", "Status"])
            ws.append(["Alice", "Active"])
            xlsx_p = ws_dir / "leads.xlsx"
            wb.save(str(xlsx_p))

            doc = Document()
            doc.add_paragraph("Contract summary heading")
            docx_p = ws_dir / "summary.docx"
            doc.save(str(docx_p))

            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[0])
            slide.shapes.title.text = "Q4 Deck"
            pptx_p = ws_dir / "deck.pptx"
            prs.save(str(pptx_p))

            html_p = ws_dir / "card.html"
            html_p.write_text("<h1>Hello Card</h1>", encoding="utf-8")

            client = TestClient(server.app)
            with patch("pathlib.Path.home", return_value=tmp_path):
                r_x = client.get("/workspace/preview", params={"path": str(xlsx_p)})
                assert r_x.status_code == 200 and r_x.json()["kind"] == "spreadsheet"
                assert r_x.json()["sheets"][0]["headers"] == ["Name", "Status"]
                assert r_x.json()["sheets"][0]["rows"][0][0] == "Alice"

                r_d = client.get("/workspace/preview", params={"path": str(docx_p)})
                assert r_d.status_code == 200 and r_d.json()["kind"] == "docx"
                assert "Contract summary heading" in r_d.json()["blocks"][0]["text"]

                r_p = client.get("/workspace/preview", params={"path": str(pptx_p)})
                assert r_p.status_code == 200 and r_p.json()["kind"] == "pptx"
                assert "Q4 Deck" in r_p.json()["slides"][0]["texts"]

                r_h = client.get("/workspace/preview", params={"path": str(html_p)})
                assert r_h.status_code == 200 and r_h.json()["kind"] == "html"

                r_cat = client.get("/lab/favorites/catalog")
                assert r_cat.status_code == 200
                cat_json = r_cat.json()
                assert any(t["name"] == "generate_music" for t in cat_json["tools"])
                assert any(n["name"] == "recorded_macro" for n in cat_json["nodes"])
            print("  [PASS] Workspace artifact preview & Favorites catalog API verified.")

            # 5. Media Generation (Image, Video, Lyria Music, Audio TTS) with mocked GenAI SDK
            gc_inst = GeminiClient()
            gc_inst._gemini_api_key = "AIzaMockMediaKey"

            class _MockModels:
                async def generate_images(self, **kwargs):
                    return SimpleNamespace(generated_images=[SimpleNamespace(image=SimpleNamespace(image_bytes=b"\x89PNGmockimg"))])

                async def generate_videos(self, **kwargs):
                    return SimpleNamespace(done=True, error=None, response=SimpleNamespace(generated_videos=[SimpleNamespace(video=SimpleNamespace(video_bytes=b"\x00\x00\x00\x18ftypmp42"))]))

                async def generate_content(self, **kwargs):
                    return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b"\x00\x01" * 16, mime_type="audio/L16;rate=24000"))]))])

            class _MockInteractions:
                async def create(self, **kwargs):
                    return SimpleNamespace(outputs=[SimpleNamespace(data=b"ID3lyriamockmp3", mime_type="audio/mpeg")])

            mock_sdk = SimpleNamespace(aio=SimpleNamespace(models=_MockModels(), interactions=_MockInteractions()))
            with patch.object(gc_inst, "_build_media_gemini_client", return_value=mock_sdk), patch.object(
                gc_inst, "_read_sam_config_dict", return_value={"geminiApiKey": "AIzaMockMediaKey"}
            ):
                r_img = await gc_inst.generate_image("A cybernetic owl", output_dir=str(ws_dir))
                assert r_img["status"] == "success" and Path(r_img["file_path"]).exists()

                r_vid = await gc_inst.generate_video("Drone flyover", output_dir=str(ws_dir))
                assert r_vid["status"] == "success" and Path(r_vid["file_path"]).exists()

                r_mus = await gc_inst.generate_music("Ambient synthwave", model="lyria-3.5", output_dir=str(ws_dir))
                assert r_mus["status"] == "success" and Path(r_mus["file_path"]).exists()

                r_aud = await gc_inst.generate_audio("Welcome to SAM", voice_name="Aoede", output_dir=str(ws_dir))
                assert r_aud["status"] == "success" and Path(r_aud["file_path"]).suffix == ".wav"
            print("  [PASS] Per-modality Image, Video, Lyria 3.5 Music, and Audio TTS generation verified.")

            # 6. Daily Favorites (max 15 nodes/tools + max 5 groups, names only) + idle context size < 7000
            cfg_file = tmp_path / ".sam-config.json"
            cfg_file.write_text(
                json.dumps({
                    "favoriteNodesTools": [f"tool_{i}" for i in range(20)],
                    "favoriteToolGroups": ["browser", "media", "desktop", "devtools", "automations", "extra_ignored"],
                }),
                encoding="utf-8",
            )
            ctx_mgr = ContextWindowManager(base_dir=str(tmp_path / "ctx_fav"))
            idle_ctx = (Path(td) / "ctx_fav" / "context.md").read_text(encoding="utf-8")
            assert len(idle_ctx) < 7000, f"Idle context.md bloated ({len(idle_ctx)} chars)"
            with patch.object(ctx_mgr, "_read_config_json", return_value=json.loads(cfg_file.read_text())):
                ctx_mgr.handle_user_chat("run my daily macro")
                comps = ctx_mgr.build_prompt_components("run my daily macro")
                sp = comps["stable_prefix"]
                assert "# PINNED DAILY FAVORITES" in sp
                assert "tool_14" in sp and "tool_15" not in sp, "Expected 15-item cap on favoriteNodesTools!"
                assert "extra_ignored" not in sp, "Expected 5-group cap on favoriteToolGroups!"
                fav_idx = sp.index("# PINNED DAILY FAVORITES")
                fav_block = sp[fav_idx:fav_idx + 400]
                assert "{" not in fav_block and "parameters" not in fav_block, "Favorites must store names only, not schemas!"

            # 7. Gemini 4 Live mapping
            assert LIVE_MODEL_MAP.get("gemini-4-live") == "gemini-4-live"
            print("  [PASS] Daily Favorites 15/5 cap + KV stable_prefix + idle context < 7000 + gemini-4-live verified.")
        get_addon_registry().reload_all()


async def main():
    test_phase1_read_file_spill_selectors_and_notepad()
    await test_phase2_continuous_context_artifacts_and_compaction()
    await test_phase3_and_4_parallel_native_orchestrator()
    await test_phase5_memory_and_subagent()
    await test_phase6_fixes_verification()
    await test_phase7_all_approved_upgrades()
    print("\n🎉 ALL CONTEXT, CACHE, ARTIFACT, AND FLASH OPTIMIZATION TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(main())
