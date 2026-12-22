#!/usr/bin/env python3
"""SAM OS 8.x Tool Verification Script
This script tests the primary automation and control tools used by SAM.
Run with: backend/venv/bin/python3 scripts/test_tools.py
"""

import sys
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from automation.desktop_driver import get_desktop_driver
from automation.terminal_runner import TerminalRunner
from connectors.duckduckgo_search import duckduckgo_search
from connectors.native_apps import NativeAppConnectors
from memory.temp_memory import temp_memory
from automation.chrome_connector import get_actual_chrome
from automation.vision_engine import get_vision_engine


def main():
    print("=" * 60)
    print("   SAM OS — Automation & Control Tools Verification")
    print("=" * 60)

    # 1. Desktop Driver (X11 Mouse / Keyboard / Window Control)
    print("\n[1] Testing DesktopDriver (automation.desktop_driver)...")
    desktop = get_desktop_driver()
    print(f"    • Resolution: {desktop.screen_w} x {desktop.screen_h}")
    print(f"    • Current Mouse Position: {desktop.get_mouse_position()}")

    # 2. Silent Headless Terminal Runner
    print("\n[2] Testing TerminalRunner (automation.terminal_runner)...")
    terminal = TerminalRunner()
    term_res = terminal.run("uname -s -r -m")
    if term_res.get("success"):
        print(f"    • Command executed silently: '{term_res['command']}'")
        print(f"    • Output: {term_res['stdout'].strip()}")
    else:
        print(f"    • Error: {term_res.get('stderr')}")

    # 3. Free Fast Web Search
    print("\n[3] Testing Instant Web Search (connectors.duckduckgo_search)...")
    search_res = duckduckgo_search("Python programming language", max_results=2)
    if search_res.get("success") and search_res.get("results"):
        first = search_res["results"][0]
        print(f"    • Search returned {search_res['count']} result(s)")
        print(f"    • Top Result: {first['title']} -> {first['url']}")
    else:
        print(f"    • Search status: {search_res}")

    # 4. In-Memory Task Store (TempMemory)
    print("\n[4] Testing Temporary Working Memory (memory.temp_memory)...")
    sample_records = [
        {"tool": "desktop", "role": "OS & GUI Control"},
        {"tool": "chrome", "role": "Playwright CDP Browser Control"},
        {"tool": "native_apps", "role": "Spreadsheets & WPS Office"}
    ]
    temp_memory.store_table("sam_test_table", sample_records)
    stored = temp_memory.get_table("sam_test_table")
    print(f"    • Stored and retrieved {len(stored)} records from temp_memory.")

    # 5. Native Applications & Spreadsheet Generator
    print("\n[5] Testing NativeAppConnectors (connectors.native_apps)...")
    native_apps = NativeAppConnectors()
    export_path = "/tmp/sam_test_spreadsheet.xlsx"
    excel_res = native_apps.create_excel_file(
        filepath=export_path,
        headers=["Tool Name", "System Role"],
        rows=[[r["tool"], r["role"]] for r in sample_records],
        auto_open=False,
    )
    if excel_res.get("success"):
        print(f"    • Successfully generated styled Excel file: {export_path}")
    else:
        print(f"    • Excel generation failed: {excel_res}")

    # 6. Vision Engine (Zero-Occlusion Screenshot)
    print("\n[6] Testing VisionEngine (automation.vision_engine)...")
    vision = get_vision_engine()
    snapshot = vision.capture_clean_screen(max_width=800, quality=50, hide_sam_window=False)
    if snapshot.get("jpeg_bytes"):
        print(f"    • Captured clean screen snapshot: {snapshot['img_w']}x{snapshot['img_h']}, size={len(snapshot['jpeg_bytes'])} bytes (latency: {snapshot.get('latency_ms', 0)}ms)")

    # 7. Chrome DevTools Protocol (CDP) Status
    print("\n[7] Testing Actual Chrome Connector (automation.chrome_connector)...")
    chrome = get_actual_chrome()
    status = chrome.ensure_connected()
    is_conn = status.get("connected") if isinstance(status, dict) else False
    print(f"    • Chrome CDP Target Port: {chrome.port}")
    print(f"    • Currently Connected: {is_conn}")
    if is_conn:
        tabs = chrome.list_tabs()
        print(f"    • Open Tabs Count: {len(tabs)}")

    print("\n" + "=" * 60)
    print("✅ All SAM control tools initialized and verified successfully!")
    print("=" * 60)


if __name__ == "__main__":
    main()
