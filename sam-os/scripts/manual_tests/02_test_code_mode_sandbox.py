#!/usr/bin/env python3
"""
Test 2: Code-Mode Subprocess Execution & Multi-Driver Sandbox
Tests executing an automation script inside the isolated Code-Mode subprocess
(the exact environment SAM uses when executing code turns).

Run via terminal:
    backend/venv/bin/python3 scripts/manual_tests/02_test_code_mode_sandbox.py
"""
import asyncio
import os
import sys

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from core.code_executor import CodeExecutor

# This is the exact Python script SAM writes during an automation turn:
AUTOMATION_SCRIPT = """
import time
import chrome
import desktop
from selenium.webdriver.common.by import By
import pyautogui

print("---ACTION---: Starting Code-Mode Sandbox verification...")

# 1. Verify Chrome driver & Playwright Page
browser = chrome.Chrome()
print(f"[*] Chrome active URL: {browser.url}")

# 2. Verify Selenium / Locator shims
body = browser.find_element(By.CSS_SELECTOR, "body")
snippet = body.text[:80].replace("\\n", " ") if body.text else "(empty body)"
print(f"[*] Page body snippet: {snippet}")

# 3. Verify Desktop & PyAutoGUI shims
pos = desktop.get_mouse_position()
print(f"[*] Desktop mouse cursor: {pos}")

# 4. Verify Terminal Runner pre-injection
if terminal:
    host_uname = terminal.run("uname -r").get("stdout", "").strip()
    print(f"[*] Linux Kernel: {host_uname}")

# 5. Output standard SAM ReAct directives
print("---SUMMARY---: Code-Mode sandbox executed with 0 errors across Chrome, Desktop, and Terminal drivers.")
print("---TASK_DONE---")
"""

async def main():
    print("=" * 60)
    print("TEST 2: CODE-MODE SUBPROCESS EXECUTION")
    print("=" * 60)

    executor = CodeExecutor()
    print("[*] Submitting script to isolated subprocess...")
    res = await executor._run_subprocess(AUTOMATION_SCRIPT)

    print(f"[*] Result Success: {res['success']}")
    print(f"[*] Duration: {res.get('duration_sec', 'N/A')}s")
    print("\n--- STDOUT ---")
    print(res["stdout"])

    if res.get("stderr"):
        print("--- STDERR ---")
        print(res["stderr"])

    if res["success"]:
        print("\n[SUCCESS] Code-Mode sandbox is fully operational!\n")
    else:
        print("\n[FAILED] Script returned non-zero exit code.\n")

if __name__ == "__main__":
    asyncio.run(main())
