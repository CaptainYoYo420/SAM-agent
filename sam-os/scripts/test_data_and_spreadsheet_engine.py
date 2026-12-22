#!/usr/bin/env python3
"""
Test Suite: Data Extraction, Universal Data Store, Sequential Excel & Script Diagnostics (v8.2.1)
Verifies:
1. Safe execution preamble, safe_len, and 120s timeout in code_executor.py
2. Rich traceback reporting in supervisor_tools.py
3. Tabular data store, region filtering, and Excel export in temp_memory.py
4. Programmatic Excel creation and reading in native_apps.py
5. Sequential spreadsheet filling in desktop_driver.py
6. Web table/card scraping methods and MCP tool registry in chrome_connector.py and mcp_manager.py
"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

# Add backend directory to path
backend_dir = str(Path(__file__).resolve().parent.parent / "backend")
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)


async def test_1_temp_memory_tables_and_filtering():
    print("\n--- TEST 1: temp_memory Tables, Substring Filtering & Excel Export ---")
    from memory.temp_memory import TempMemory

    with tempfile.NamedTemporaryFile(suffix=".json") as tf:
        tm = TempMemory(file_path=tf.name)
        leads = [
            {"lead_id": "LD-101", "name": "Rahul Verma", "region": "India", "status": "Pending"},
            {"lead_id": "LD-102", "name": "David Smith", "region": "United Kingdom", "status": "Approved"},
            {"lead_id": "LD-103", "name": "Ananya Roy", "region": "India - South", "status": "Pending"},
            {"lead_id": "LD-104", "name": "Vikram Malhotra", "region": "India - West", "status": "Verified"},
            {"lead_id": "LD-105", "name": "Chen Wei", "region": "Singapore", "status": "Pending"},
        ]
        count = tm.store_table("portal_leads", leads)
        assert count == 5, f"Expected 5 leads, got {count}"

        # Substring filter for region="india"
        india_leads = tm.filter_table("portal_leads", region="india")
        assert len(india_leads) == 3, f"Expected 3 India leads, got {len(india_leads)}"
        assert [l["name"] for l in india_leads] == ["Rahul Verma", "Ananya Roy", "Vikram Malhotra"]

        # Store filtered table
        tm.store_table("india_leads", india_leads)
        assert len(tm.get_table("india_leads")) == 3

        # Test TSV clipboard generation
        tsv = tm.copy_table_to_clipboard("india_leads")
        assert "Rahul Verma" in tsv and "\t" in tsv
        lines = tsv.strip().split("\n")
        assert len(lines) == 4  # 1 header + 3 rows

        # Test export to Excel (.xlsx)
        xlsx_file = tf.name.replace(".json", ".xlsx")
        out_path = tm.export_table_to_excel("india_leads", xlsx_file)
        assert os.path.exists(out_path) and os.path.getsize(out_path) > 1000

        # Verify summary reflects tables
        summary = tm.get_prompt_summary()
        assert "STRUCTURED TABLES & DATASETS" in summary
        assert "portal_leads" in summary and "india_leads" in summary

    print("✅ TEST 1 PASSED: temp_memory table storage, filtering, and Excel export verified.")


def test_2_native_apps_excel_creation_and_reading():
    print("\n--- TEST 2: native_apps Excel (.xlsx) Creation & Reading ---")
    from connectors.native_apps import NativeAppConnectors

    native = NativeAppConnectors()
    with tempfile.TemporaryDirectory() as td:
        out_excel = os.path.join(td, "test_leads_export.xlsx")
        headers = ["ID", "Lead Name", "Region", "Policy Type", "Premium"]
        data = [
            {"ID": "ID_01", "Lead Name": "Dev Sharma", "Region": "India", "Policy Type": "Health", "Premium": "15,000"},
            {"ID": "ID_02", "Lead Name": "Sneha Sen", "Region": "India", "Policy Type": "Motor", "Premium": "8,500"},
            {"ID": "ID_03", "Lead Name": "Amit Rao", "Region": "India", "Policy Type": "Life", "Premium": "45,000"},
        ]

        # Create Excel without auto_open for test
        res = native.create_excel_file(
            filepath=out_excel,
            headers=headers,
            rows=data,
            auto_open=False,
        )
        assert res["success"] is True
        assert res["row_count"] == 3
        assert os.path.exists(out_excel)

        # Read back using native_apps.read_excel_or_csv
        read_res = native.read_excel_or_csv(out_excel)
        assert read_res["success"] is True
        assert read_res["count"] == 3
        assert read_res["headers"] == headers
        assert read_res["rows"][0]["Lead Name"] == "Dev Sharma"
        assert read_res["rows"][1]["Policy Type"] == "Motor"

    print("✅ TEST 2 PASSED: native_apps Excel generation and reading verified.")


async def test_3_code_executor_preamble_and_diagnostics():
    print("\n--- TEST 3: code_executor Preamble, Safe Len & Diagnostics ---")
    from core.code_executor import CodeExecutor
    from core.supervisor_tools import SupervisorTools

    executor = CodeExecutor()
    assert executor.TIMEOUT_SECONDS == 120, f"Expected 120s timeout, got {executor.TIMEOUT_SECONDS}"

    tools = SupervisorTools()

    # 1. Test script with safe_len and openpyxl
    test_code = """
import openpyxl
wb = openpyxl.Workbook()
items = [10, 20, 30]
print(f"Count via safe_len: {safe_len(items)}")
print(f"Int safe_len: {safe_len(42)}")
print('---SUMMARY---: Workbook created and safe_len verified.')
"""
    res = await tools.run_code_mode(test_code)
    assert res["success"] is True, f"Execution failed: {res.get('stderr')}"
    assert "Workbook created and safe_len verified." in res["summary"]

    # 2. Test universal len (int has len returns int without TypeError)
    len_code = """
val = 42
assert len(val) == 42
print('---SUMMARY---: Universal len verified without TypeError.')
"""
    len_res = await tools.run_code_mode(len_code)
    assert len_res["success"] is True

    # 3. Test execution error with rich line diagnostics
    err_code = """
val = 42
# Intentional bug: division by zero
result = val / 0
"""
    err_res = await tools.run_code_mode(err_code)
    assert err_res["success"] is False
    assert "ZeroDivisionError: division by zero" in err_res["summary"]
    # Check that code context was captured
    assert "at: result = val / 0" in err_res["summary"]
    print(f"Rich Error Summary verified: '{err_res['summary']}'")

    print("✅ TEST 3 PASSED: code_executor preamble and rich diagnostics verified.")


def test_4_desktop_driver_sequential_filling():
    print("\n--- TEST 4: desktop_driver Sequential Spreadsheet Filling Method ---")
    from automation.desktop_driver import get_desktop_driver

    d = get_desktop_driver()
    assert hasattr(d, "fill_spreadsheet_sequentially"), "desktop_driver missing fill_spreadsheet_sequentially"

    rows = [
        ["ID001", "Pooja Gupta", "India", "Active"],
        ["ID002", "Rajesh Kumar", "India", "Pending"],
    ]
    # Test method without sending actual xdotool click (test TSV clipboard generation path)
    res = d.fill_spreadsheet_sequentially(
        rows=rows,
        headers=["ID", "Name", "Region", "Status"],
        start_pos=None,
        use_clipboard_paste=True,
    )
    assert res["action"] == "fill_spreadsheet_sequentially"
    assert res["rows_entered"] == 2
    assert res["columns"] == 4
    assert res["method"] == "tsv_paste"

    print("✅ TEST 4 PASSED: desktop_driver fill_spreadsheet_sequentially verified.")


def test_5_chrome_connector_scraping_and_mcp_registry():
    print("\n--- TEST 5: chrome_connector Scraping Methods & MCP Registry ---")
    from automation.chrome_connector import get_actual_chrome
    from connectors.mcp_manager import MCPManager

    chrome = get_actual_chrome()
    assert hasattr(chrome, "extract_table_data"), "chrome missing extract_table_data"
    assert hasattr(chrome, "extract_cards_data"), "chrome missing extract_cards_data"
    assert hasattr(chrome, "extract_matching_elements"), "chrome missing extract_matching_elements"
    assert hasattr(chrome, "copy_page_text"), "chrome missing copy_page_text"

    mcp = MCPManager()
    tools = mcp.list_tools()
    tool_names = [t["name"] for t in tools]
    assert "playwright_extract_table" in tool_names, "Missing playwright_extract_table in MCP tools"
    assert "playwright_extract_cards" in tool_names, "Missing playwright_extract_cards in MCP tools"
    assert "playwright_copy_text" in tool_names, "Missing playwright_copy_text in MCP tools"

    print(f"Registered MCP Tools ({len(tool_names)}): {tool_names}")
    print("✅ TEST 5 PASSED: chrome_connector scraping methods and MCP tool registry verified.")


async def main():
    print("==================================================================")
    print("🚀 RUNNING SAM OS DATA EXTRACTION & SPREADSHEET ENGINE TEST SUITE")
    print("==================================================================")

    await test_1_temp_memory_tables_and_filtering()
    test_2_native_apps_excel_creation_and_reading()
    await test_3_code_executor_preamble_and_diagnostics()
    test_4_desktop_driver_sequential_filling()
    test_5_chrome_connector_scraping_and_mcp_registry()

    print("\n==================================================================")
    print("🎉 ALL 5 TEST MODULES PASSED WITH ZERO ERRORS!")
    print("==================================================================")


if __name__ == "__main__":
    asyncio.run(main())
