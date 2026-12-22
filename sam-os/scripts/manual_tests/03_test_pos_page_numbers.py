#!/usr/bin/env python3
"""
Test 3: POS Lead Management Tab - Page Numbers & Pagination Extraction
Connects to the live InsuranceDekho POS tab, extracts pagination numbers,
total leads count, and prints the findings.

Run via terminal:
    backend/venv/bin/python3 scripts/manual_tests/03_test_pos_page_numbers.py
"""
import sys
import os
import re

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from automation.chrome_connector import get_actual_chrome

def main():
    print("=" * 60)
    print("TEST 3: POS TAB PAGINATION & PAGE NUMBERS EXTRACTION")
    print("=" * 60)

    chrome = get_actual_chrome()
    chrome.ensure_connected()

    # 1. Bring POS tab to focus
    focus = chrome.open_or_focus("insurancedekho")
    print(f"[*] Focused POS tab: {focus.get('url')}")
    page = chrome.page

    # Wait for page readiness
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(500)

    # 2. Extract page title and URL
    print(f"[*] Current URL: {page.url}")

    # 3. Search for pagination elements and text
    js_extract = """
    (() => {
        const textNodes = [];
        const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null, false);
        let node;
        while (node = walk.nextNode()) {
            const parent = node.parentElement;
            if (parent && (parent.tagName === 'SCRIPT' || parent.tagName === 'STYLE' || parent.tagName === 'NOSCRIPT')) {
                continue;
            }
            const val = node.nodeValue.trim();
            if (val && (val.toLowerCase().includes("page") || val.toLowerCase().includes("lead") || val.toLowerCase().includes("total") || /^\\d+$/.test(val))) {
                textNodes.push({ text: val, tag: parent ? parent.tagName : "" });
            }
        }

        const paginationEls = Array.from(document.querySelectorAll('.pagination, [class*="pagination"], [class*="paging"], nav ul li, [aria-label*="pagination"]'))
            .map(el => el.innerText.trim());

        const rows = document.querySelectorAll('table tbody tr, [role="row"], .table-row, [class*="lead-card"]').length;

        return {
            title: document.title,
            matched_texts: textNodes.slice(0, 25),
            pagination_elements: paginationEls,
            visible_rows_count: rows
        };
    })()
    """

    data = chrome.evaluate(js_extract)
    print(f"[*] Visible Lead Rows / Cards on Screen: {data.get('visible_rows_count')}")

    print("\n[*] Extracted Numbers & Pagination Indicators:")
    for item in data.get("matched_texts", [])[:15]:
        print(f"    - <{item['tag']}> {item['text']}")

    if data.get("pagination_elements"):
        print("\n[*] Pagination Containers Detected:")
        for p in data.get("pagination_elements"):
            print(f"    - {p.replace(chr(10), ' | ')}")
    else:
        print("\n[*] Examining page text for pagination keywords:")
        all_text = chrome.get_page_text()
        matches = re.findall(r"\b(?:Page\s+\d+|\d+\s+of\s+\d+|Showing\s+\d+.*?\d+|Total\s*:\s*\d+|\d+\s+Leads)\b", all_text, re.IGNORECASE)
        for m in set(matches):
            print(f"    - {m}")

    print("\n---SUMMARY---: POS Tab pagination & page numbers extracted successfully.")
    print("---TASK_DONE---")
    print("\n[SUCCESS] POS extraction complete!\n")

if __name__ == "__main__":
    main()
