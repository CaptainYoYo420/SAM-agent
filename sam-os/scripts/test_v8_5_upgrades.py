import asyncio
import csv
import json
import os
import sys
import tempfile
from pathlib import Path

# Ensure backend is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)


def test_upgrade_1_send_api_request():
    print("==================================================")
    print("TEST 1: Upgrade 1 - send_api_request Integration")
    print("==================================================")
    from automation.samtools_bridge import get_samtools_bridge
    from automation.global_commands import GlobalCommandExecutor, normalize_command_name, parse_text_command
    from core.context_window_system import get_context_window_manager

    # 1. Check bridge method
    bridge = get_samtools_bridge()
    assert hasattr(bridge, "send_api_request"), "SamToolsBridge missing send_api_request method"
    print("✅ SamToolsBridge has send_api_request helper method.")

    # 2. Check normalization and handler in GlobalCommandExecutor
    assert normalize_command_name("send_api_request") == "send_api_request"
    assert normalize_command_name("send_api") == "send_api_request"
    executor = GlobalCommandExecutor()
    assert hasattr(executor, "handle_send_api_request")

    # Test argument parsing in handle_send_api_request
    cmd = 'send_api_request ["InsuranceDekho", "/api/v2/leads", "POST", "Bearer", "test_tok_123", "json", "{\\"name\\": \\"Alice\\", \\"phone\\": \\"9999999999\\"}"]'
    raw_name, args = parse_text_command(cmd)
    assert raw_name == "send_api_request"
    assert len(args) == 7
    print(f"✅ Parsed send_api_request arguments: tab={args[0]}, endpoint={args[1]}, method={args[2]}")

    # 3. Check context_window_system schema and instructions
    cm = get_context_window_manager()
    schema_dict = cm._get_tools_schema_dict()
    assert any("send_api_request" in s for cat in schema_dict.values() for s in cat)
    assert "send_api_request" in cm._get_system_instructions()
    print("✅ send_api_request present in context_window_system tools_schema and system_instructions.")


def test_upgrade_2_recording_compiler():
    print("\n==================================================")
    print("TEST 2: Upgrade 2 - Browser Recording Compiler")
    print("==================================================")
    from automation.recording_compiler import get_recording_compiler
    from automation.global_commands import GlobalCommandExecutor

    compiler = get_recording_compiler()

    # Raw Chrome DevTools Recorder JSON payload
    devtools_json = {
        "title": "Lead Submission Test",
        "steps": [
            {"type": "navigate", "url": "https://portal.example.com/login"},
            {"type": "click", "selectors": [["#user-email"], ["input[type='email']"]]},
            {"type": "change", "selectors": [["#user-email"]], "value": "testuser@example.com"},
            {"type": "click", "selectors": [["#submit-btn"]]},
            {"type": "scroll", "x": 0, "y": 300}
        ]
    }

    macro_name = "test_lead_flow"
    saved = compiler.compile_and_save(devtools_json, macro_name)
    print(f"✅ Compiled macro '{macro_name}':")
    print(f"   Template: {saved['toolscript_template']}")
    print(f"   Parameters: {saved['parameters']}")

    assert "param_user_email" in saved["parameters"]
    assert "navigate_tab" in saved["toolscript_template"]
    assert "execute_dom_action" in saved["toolscript_template"]
    assert "/" in saved["toolscript_template"]

    # Test loading and parameter substitution
    loaded = compiler.load_macro(macro_name)
    assert loaded is not None
    resolved_template, resolved_steps = compiler.substitute_params(loaded, {"param_user_email": "custom@domain.com"})
    assert "custom@domain.com" in resolved_template
    print(f"✅ Parameter substitution succeeded: {resolved_template}")

    # Test GlobalCommandExecutor integration
    executor = GlobalCommandExecutor()
    assert hasattr(executor, "handle_run_recorded_macro")
    print("✅ handle_run_recorded_macro registered in GlobalCommandExecutor.")


def test_upgrade_3_gemini_live_bridge():
    print("\n==================================================")
    print("TEST 3: Upgrade 3 - Unified Live Bridge Context & Tools")
    print("==================================================")
    from core.gemini_live_bridge import GeminiLiveBridge, build_live_tool_declarations

    bridge = GeminiLiveBridge()
    persona = bridge._build_context_aware_persona()

    # Verify context injection
    assert "ACTIVE SYSTEM CONTEXT" in persona
    assert "Active Windows:" in persona
    assert "CRITICAL MEMORY DIRECTIVE:" in persona
    print("✅ Gemini Live persona contains dynamic system context, window tabs, and memory directives.")

    # Verify live tool definitions
    tools = build_live_tool_declarations()
    func_decls = tools[0].function_declarations
    tool_names = [fn.name for fn in func_decls]
    print(f"✅ Live Bridge native function declarations ({len(tool_names)} tools):")
    print(f"   {', '.join(tool_names)}")

    required_live_tools = [
        "get_memories",
        "screen_capture",
        "desktop_click",
        "desktop_write",
        "desktop_key_press",
        "focus_window",
        "open_app",
        "get_opened_windows",
        "get_page_context",
        "execute_dom_action",
        "navigate_tab",
        "scan_dom_elements",
        "get_api_requests",
        "get_api_request_details",
        "send_api_request",
        "run_console_script",
        "start_browser_recording",
        "stop_browser_recording",
    ]
    for r_tool in required_live_tools:
        assert r_tool in tool_names, f"Missing required live tool: {r_tool}"
    print(f"✅ All {len(required_live_tools)} required Live Bridge tools verified.")


def test_upgrade_4_lean_synthesis_and_fast_path():
    print("\n==================================================")
    print("TEST 4: Upgrade 4 - Lean Synthesis Payload & Fast Path")
    print("==================================================")
    from core.context_window_system import get_context_window_manager

    cm = get_context_window_manager()
    cm.handle_user_chat("Analyze the repository and fix errors")
    lean_payload = cm.build_lean_synthesis_payload()

    # Verify lean dictionary structure
    assert "active_user_message" in lean_payload
    assert "tool_invocations" in lean_payload
    # Should NOT contain huge tool schema dumps or raw instructions
    assert "system_instructions" not in lean_payload
    assert "tools_schema" not in lean_payload
    assert "active_windows_and_tabs" not in lean_payload
    print("✅ build_lean_synthesis_payload builds compact synthesis payload dict without dumping heavy schemas or tabs.")
    print(f"   Payload keys: {list(lean_payload.keys())}")


def test_upgrade_5_batch_portal_worker():
    print("\n==================================================")
    print("TEST 5: Upgrade 5 - BatchPortalWorker & batch_run_excel")
    print("==================================================")
    from workers.excel_worker import BatchPortalWorker
    from automation.global_commands import GlobalCommandExecutor

    worker = BatchPortalWorker()
    executor = GlobalCommandExecutor()

    # 1. Create a temporary CSV with 10 rows
    temp_dir = tempfile.mkdtemp()
    csv_file = os.path.join(temp_dir, "batch_test_leads.csv")
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Name", "Mobile", "City", "Plan"])
        for i in range(1, 11):
            writer.writerow([f"Lead_{i}", f"98765432{i:02d}", "New Delhi", "Gold"])

    print(f"✅ Generated sample CSV: {csv_file} (10 rows)")

    # 2. Test batch_run_excel with GlobalCommandExecutor (in dom_macro mode with empty macro or mock)
    # We test row-level processing, status column injection, checkpointing, and skipping
    config = {
        "macro_name": "test_lead_flow",
        "rate_limit_ms": 0
    }

    # Pass config as JSON string through executor command
    cfg_json = json.dumps(config)
    cmd = f'batch_run_excel ["{csv_file}", "dom_macro", "{cfg_json}"]'
    res = executor.execute_raw_command(cmd)
    print(f"✅ First batch run status: {res.get('status')}")
    print(f"   Remarks:\n{res.get('remarks')}")

    # Verify the CSV now has sam_batch_status column
    with open(csv_file, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        headers = next(reader)
        assert "sam_batch_status" in headers, "sam_batch_status column missing from CSV"
        rows = list(reader)
        assert len(rows) == 10
        print(f"✅ Verified 'sam_batch_status' column exists in CSV ({len(rows)} rows).")

    # Manually mark 5 rows as DONE and 5 as PENDING to test resume/skip logic
    for i in range(5):
        rows[i][headers.index("sam_batch_status")] = "DONE"
    for i in range(5, 10):
        rows[i][headers.index("sam_batch_status")] = "PENDING"

    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)

    # 3. Second run: verify that exactly 5 rows are skipped
    res2 = executor.execute_raw_command(cmd)
    print(f"✅ Second batch run remarks:\n{res2.get('remarks')}")
    assert res2.get("result", {}).get("skipped") == 5, f"Expected 5 skipped rows, got {res2.get('result', {}).get('skipped')}"
    print("✅ Row checkpointing and resume logic verified: exactly 5 DONE rows were skipped!")

    # 4. XLSX Test
    import openpyxl
    xlsx_file = os.path.join(temp_dir, "batch_test_workbook.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Name", "Mobile", "City", "Plan"])
    for i in range(1, 11):
        ws.append([f"XLSX_Lead_{i}", f"98765432{i:02d}", "Mumbai", "Silver"])
    wb.save(xlsx_file)
    wb.close()

    cmd_xlsx = f'batch_run_excel ["{xlsx_file}", "dom_macro", "{cfg_json}"]'
    res_xlsx = executor.execute_raw_command(cmd_xlsx)
    print(f"✅ XLSX batch run status: {res_xlsx.get('status')}")

    # Check that sam_batch_status was added to Excel columns
    wb_read = openpyxl.load_workbook(xlsx_file)
    ws_read = wb_read.active
    header_vals = [cell.value for cell in ws_read[1]]
    assert "sam_batch_status" in header_vals
    assert ws_read.max_row == 11
    wb_read.close()
    print("✅ Verified Excel XLSX format processing and 'sam_batch_status' column addition.")


if __name__ == "__main__":
    test_upgrade_1_send_api_request()
    test_upgrade_2_recording_compiler()
    test_upgrade_3_gemini_live_bridge()
    test_upgrade_4_lean_synthesis_and_fast_path()
    test_upgrade_5_batch_portal_worker()
    print("\n🎉 ALL 5 ARCHITECTURAL UPGRADES (v8.5) SUCCESSFULLY VERIFIED!")
