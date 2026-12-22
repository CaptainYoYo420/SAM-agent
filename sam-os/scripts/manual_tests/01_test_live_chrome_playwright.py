#!/usr/bin/env python3
"""
Test 1: Live Chrome Playwright CDP Connection
Tests connection to persistent Google Chrome profile on port 9222,
finds/focuses the active POS tab, and extracts DOM elements.

Run via terminal:
    backend/venv/bin/python3 scripts/manual_tests/01_test_live_chrome_playwright.py
"""
import sys
import os

# Add backend directory to path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from automation.chrome_connector import get_actual_chrome

def main():
    print("=" * 60)
    print("TEST 1: LIVE CHROME PLAYWRIGHT CDP INSPECTION")
    print("=" * 60)

    # 1. Connect to actual Chrome
    chrome = get_actual_chrome()
    status = chrome.ensure_connected()
    print(f"[*] Connection status: {status.get('status')}")

    # 2. List all open tabs
    tabs = chrome.list_tabs()
    print(f"[*] Total open tabs in Chrome: {len(tabs)}")
    for i, t in enumerate(tabs):
        print(f"    Tab {i + 1}: {t.get('title')} -> {t.get('url')[:65]}")

    # 3. Focus POS tab (or current active tab)
    focus_res = chrome.open_or_focus("insurancedekho")
    print(f"[*] Focus POS result: {focus_res.get('url')}")

    # 4. Access Playwright Page object directly
    page = chrome.page
    print(f"[*] Playwright Page URL: {page.url}")
    print(f"[*] Page Title: {repr(page.title())}")

    # 5. Extract DOM snapshot (Shadow DOM safe)
    snapshot = chrome.get_dom_snapshot(max_elements=15)
    interactive = snapshot.get("interactive_elements", [])
    print(f"[*] Captured {len(interactive)} interactive elements:")
    for el in interactive[:8]:
        print(f"    - [{el.get('id')}] <{el.get('tag')}> {repr(el.get('text'))} at ({el.get('x')}, {el.get('y')})")

    # 6. Evaluate JavaScript expression in active page
    js_eval = chrome.evaluate("() => ({ url: window.location.href, total_links: document.querySelectorAll('a').length, total_buttons: document.querySelectorAll('button').length })")
    print(f"[*] JS Evaluation result: {js_eval}")
    print("\n[SUCCESS] Playwright CDP connection is operating normally!\n")

if __name__ == "__main__":
    main()
