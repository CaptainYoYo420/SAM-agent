import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_devtools_and_system_logs_tool_registry():
    print("\n--- TEST 1: DevTools & get_system_logs Directly in Main SAM ---")
    from core.tool_registry import detect_initial_toolsets, get_tool_schemas
    from core.context_window_system import ContextWindowManager

    default_names = {t["name"] for t in get_tool_schemas()}
    intent_names = {t["name"] for t in get_tool_schemas(detect_initial_toolsets("create a simple node"))}
    for tool_name in (
        "get_api_requests",
        "get_api_request_details",
        "send_api_request",
        "scan_dom_elements",
        "get_dom_element",
        "get_inspect_element",
        "run_console_script",
        "get_console_logs",
        "capture_auth_profile",
        "save_auth_profile",
        "list_auth_profiles",
        "start_browser_recording",
        "stop_browser_recording",
        "get_system_logs",
    ):
        assert tool_name in default_names, f"Missing {tool_name} in default Main SAM tool schemas"
        assert tool_name in intent_names, f"Missing {tool_name} in detect_initial_toolsets"

    with tempfile.TemporaryDirectory() as td:
        mgr = ContextWindowManager(base_dir=td)
        schema_map = mgr.get_tools_schema_for_intent("build a node")
        assert "Browser & API DevTools (Active Directly on Main SAM)" in schema_map
        devtools_text = "\n".join(schema_map["Browser & API DevTools (Active Directly on Main SAM)"])
        assert "get_api_requests" in devtools_text
        assert "send_api_request" in devtools_text
        offloaded_text = "\n".join(schema_map.get("Subagent Specialist Tools (Offloaded; activate via activate_toolset or run_subagent)", []))
        assert "@api_devtools" not in offloaded_text
    print("  [PASS] All DevTools + get_system_logs are exposed directly on Main SAM.")


def test_cross_loop_runtime_locks():
    print("\n--- TEST 2: Per-Loop _get_chrome_lock / _get_desktop_lock Cross-Loop Safety ---")
    from subagents.runtime import _get_chrome_lock, _get_desktop_lock

    async def _acquire():
        async with _get_chrome_lock():
            async with _get_desktop_lock():
                return True

    assert asyncio.run(_acquire()) is True
    assert asyncio.run(_acquire()) is True
    print("  [PASS] Hardware locks work cleanly across separate asyncio.run() event loops.")


def test_system_log_store_cap_redaction_and_tool():
    print("\n--- TEST 3: SystemLogStore 100-Entry Rolling Cap, Secret Masking & API/Tool ---")
    from fastapi.testclient import TestClient
    from core.system_logs import MAX_SYSTEM_LOGS, SystemLogStore, get_system_log_store
    from automation.global_commands import get_global_command_executor
    import server

    with tempfile.TemporaryDirectory() as tmp:
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = tmp
        try:
            store = get_system_log_store()
            store.clear()

            # Insert 115 logs and verify FIFO eviction keeps exactly 100 newest
            for idx in range(115):
                store.record(
                    category="api_request" if idx % 3 == 0 else ("subagent" if idx % 3 == 1 else "chat"),
                    source=f"test_src_{idx % 3}",
                    title=f"Event #{idx:03d}",
                    level="error" if idx == 114 else "info",
                    status="500" if idx == 114 else "200",
                    duration_ms=float(idx),
                    details={
                        "headers": {
                            "Authorization": "Bearer sk-secret-1234567890abcdef",
                            "X-Api-Key": "supersecretapikey999",
                            "Accept": "application/json",
                        },
                        "note": "Authorization header Bearer tok_abc123456789 should be masked",
                    },
                )

            data = store.list_logs(limit=100)
            assert data["max_entries"] == MAX_SYSTEM_LOGS == 100
            assert data["total_stored"] == 100, f"Expected 100 stored, got {data['total_stored']}"
            assert data["logs"][0]["title"] == "Event #114"
            assert data["logs"][-1]["title"] == "Event #015"
            assert "sk-secret-1234567890abcdef" not in json.dumps(data["logs"][0])
            assert "supersecretapikey999" not in json.dumps(data["logs"][0])
            assert data["logs"][0]["details"]["headers"]["Accept"] == "application/json"

            # Verify reload persistence from ~/.sam/system_logs.json
            reloaded = SystemLogStore(max_entries=100)
            r_data = reloaded.list_logs(limit=100)
            assert r_data["total_stored"] == 100
            assert r_data["logs"][0]["title"] == "Event #114"

            # Verify Main SAM get_system_logs tool
            exec_res = get_global_command_executor().handle_get_system_logs(["15", "error", "Event #114", "true"])
            assert exec_res["status"] == "success"
            assert len(exec_res["result"]["logs"]) == 1
            assert exec_res["result"]["logs"][0]["title"] == "Event #114"

            # Verify REST endpoints GET /api/system-logs and DELETE /api/system-logs
            client = TestClient(server.app)
            r_get = client.get("/api/system-logs?limit=25&category=api_request")
            assert r_get.status_code == 200
            body_get = r_get.json()
            assert body_get["total_stored"] == 100
            assert len(body_get["logs"]) <= 25
            assert all(x["category"] == "api_request" for x in body_get["logs"])

            r_del = client.delete("/api/system-logs")
            assert r_del.status_code == 200
            assert store.list_logs(limit=100)["total_stored"] == 0
        finally:
            if old_home is not None:
                os.environ["HOME"] = old_home
            else:
                os.environ.pop("HOME", None)
    print("  [PASS] Rolling 100-log persistence, secret masking, tool & API endpoints verified.")


async def test_orchestrator_streams_live_subagent_thoughts_and_never_drops_message():
    print("\n--- TEST 4: Async run_subagent Streams Thoughts/Steps & Prevents Empty Drop ---")
    from core.orchestrator import Orchestrator
    import core.context_window_system as cws
    from subagents.runtime import get_subagent_runtime
    from memory.episodic_graph import EpisodicMemory
    from memory.procedural_store import ProceduralStore
    from automation.terminal_runner import TerminalRunner

    with tempfile.TemporaryDirectory() as td:
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = td
        old_mgr = cws._context_manager
        cws._context_manager = cws.ContextWindowManager(base_dir=td)
        rt = get_subagent_runtime()
        orig_run = rt.run

        class FakeClient:
            provider = "gemini"
            model = "gemini-2.5-flash"
            _active_key_id = "k1"
            _active_key_label = "primary"

            def __init__(self):
                self.calls = 0

            async def generate_turn(self, **_kwargs):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "thoughts": "Delegating API capture check to @api_devtools first.",
                        "text": "",
                        "tool_calls": [
                            {
                                "id": "tc_1",
                                "name": "run_subagent",
                                "args": {"handle": "api_devtools", "task": "Inspect login endpoint"},
                            }
                        ],
                        "prompt_tokens": 120,
                    }
                # Even if follow-up turn returns empty text, orchestrator must emit non-empty completion!
                return {"thoughts": "", "text": "", "tool_calls": [], "prompt_tokens": 140}

        async def fake_subagent_run(
            handle,
            task,
            input_files=None,
            project_id=None,
            status_cb=None,
            **_kw,
        ):
            if status_cb:
                status_cb({
                    "handle": handle,
                    "name": "API & DevTools Inspector",
                    "stage": "thought",
                    "message": "Turn 1: reading network logs",
                    "thought": "Scanning captured XHR calls for Bearer headers",
                    "thoughts": ["Scanning captured XHR calls for Bearer headers"],
                    "steps": [],
                    "model": "deepseek-reasoner",
                    "provider": "nvidia",
                    "turn": 1,
                    "elapsed_sec": 0.25,
                })
                await asyncio.sleep(0.02)
                status_cb({
                    "handle": handle,
                    "name": "API & DevTools Inspector",
                    "stage": "tool_done",
                    "message": "get_api_requests completed (0.1s)",
                    "thought": "",
                    "thoughts": ["Scanning captured XHR calls for Bearer headers"],
                    "steps": [{"step_num": 1, "action": "get_api_requests", "command": "get_api_requests", "success": True, "duration": 0.1}],
                    "active_step": {"step_num": 1, "action": "get_api_requests", "command": "get_api_requests", "success": True, "duration": 0.1},
                    "model": "deepseek-reasoner",
                    "provider": "nvidia",
                    "turn": 1,
                    "elapsed_sec": 0.35,
                })
            return {
                "status": "success",
                "handle": handle,
                "name": "API & DevTools Inspector",
                "summary": "Captured POST /v1/nodes endpoint cleanly.",
                "output_files": [],
                "thoughts": ["Scanning captured XHR calls for Bearer headers"],
                "steps": [{"step_num": 1, "action": "get_api_requests", "command": "get_api_requests", "success": True, "duration": 0.1}],
                "model": "deepseek-reasoner",
                "provider": "nvidia",
                "duration_sec": 0.35,
            }

        try:
            rt.run = fake_subagent_run
            ep = EpisodicMemory(db_dir=str(Path(td) / "ep"))
            pr = ProceduralStore(db_dir=str(Path(td) / "pr"))
            term = TerminalRunner()
            orch = Orchestrator(ep, pr, FakeClient(), term)

            events = []
            async for ev in orch.process("Ask @api_devtools to inspect"):
                events.append(ev)

            sub_thoughts = [e for e in events if e.get("subagent_thought")]
            assert len(sub_thoughts) >= 1, "Expected live subagent_thought SSE event"
            assert sub_thoughts[0]["subagent_handle"] == "api_devtools"
            assert sub_thoughts[0]["subagent_model"] == "deepseek-reasoner"

            step_events = [e for e in events if e.get("type") == "step"]
            assert len(step_events) == 1
            assert step_events[0]["step"]["subagent_trace"]["thoughts"] == ["Scanning captured XHR calls for Bearer headers"]

            complete_events = [e for e in events if e.get("type") == "complete"]
            assert len(complete_events) == 1
            assert complete_events[0]["text"].strip(), "Complete event must never be empty after steps executed"
        finally:
            rt.run = orig_run
            cws._context_manager = old_mgr
            if old_home is not None:
                os.environ["HOME"] = old_home
            else:
                os.environ.pop("HOME", None)
    print("  [PASS] Live subagent thoughts/steps stream smoothly and completion never disappears.")


def test_ui_structural_invariants():
    print("\n--- TEST 5: UI Components Static Checks (Single Logo, No Pill Boxes, Lab Tabs, System Logs) ---")
    src = ROOT / "src" / "renderer" / "src"
    header = (src / "components" / "Header.tsx").read_text(encoding="utf-8")
    input_bar = (src / "components" / "InputBar.tsx").read_text(encoding="utf-8")
    thinking_block = (src / "components" / "ThinkingBlock.tsx").read_text(encoding="utf-8")
    chat_feed = (src / "components" / "ChatFeed.tsx").read_text(encoding="utf-8")
    lab = (src / "components" / "LabWorkbench.tsx").read_text(encoding="utf-8")
    auto_page = (src / "components" / "automations" / "SamAutomationsPage.tsx").read_text(encoding="utf-8")
    app_tsx = (src / "App.tsx").read_text(encoding="utf-8")

    # Only ChatFeed active card spins ThinkingLogo in Main Chat
    assert "ThinkingLogo isThinking={true}" not in header
    assert "ThinkingLogo isThinking={isActive}" not in header
    assert "ThinkingLogo isThinking={true}" not in input_bar
    assert "ThinkingLogo isThinking={true}" not in thinking_block
    assert "ThinkingLogo isThinking={isLive}" not in thinking_block
    assert "ThinkingLogo isThinking={true}" in chat_feed

    # Developer Lab removed Context Controls, Internal Terminal, Script Terminal, Brain 2 (procedural)
    for removed in ("'context_controls'", "'terminal'", "'script_terminal'", "'procedural'"):
        assert removed not in lab, f"{removed} should be removed from LabWorkbench GUI"

    # System Logs tab wired in Automations Studio
    assert "'system_logs'" in auto_page
    assert "<SystemLogsPanel />" in auto_page

    # Resend keeps original user message in place
    assert "messages.slice(0, cutIdx + 1)" in app_tsx
    assert "handleSendMessage(promptToRun, { hideUserMessage: true })" in app_tsx
    print("  [PASS] All UI panel invariants verified cleanly.")


if __name__ == "__main__":
    test_devtools_and_system_logs_tool_registry()
    test_cross_loop_runtime_locks()
    test_system_log_store_cap_redaction_and_tool()
    asyncio.run(test_orchestrator_streams_live_subagent_thoughts_and_never_drops_message())
    test_ui_structural_invariants()
    print("\nALL REGRESSION TESTS PASSED!")
