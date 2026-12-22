import asyncio
import os
import sys
import tempfile
from pathlib import Path

# Ensure backend in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from core.context_manager import TaskContextManager, parse_agent_brain
from memory.temp_memory import temp_memory
from server import health, orchestrator


async def test_layer1_immutable_goal_and_plan():
    print("==================================================")
    print("TEST 1: Layer 1 - Immutable Goal & Plan Checklist")
    print("==================================================")
    goal = "Go to the website, grab the leads, and make a perfect Excel file."
    cm = TaskContextManager(goal)
    assert cm.original_user_goal == goal
    assert len(cm.plan_steps) >= 3
    print(f"✅ Initialized Phase Checklist ({len(cm.plan_steps)} steps):")
    for step in cm.plan_steps:
        print(f"  {step}")
    assert cm.has_unfinished_steps() is True
    print("✅ Pinned immutable user goal and detected active unfinished steps.")


async def test_layer2_ledger_and_ephemeral_pruning():
    print("\n==================================================")
    print("TEST 2: Layer 2 - Turn Ledger & Ephemeral Pruning")
    print("==================================================")
    cm = TaskContextManager("Scrape portal data and generate report")

    # Turn 1: Open dashboard (State Changed: True)
    state_ch1 = cm.compute_state_change(
        current_url="https://portal.example.com",
        current_title="Dashboard",
        current_window="Portal - Chrome",
    )
    assert state_ch1 is True
    cm.record_turn(
        turn=1,
        goal_attempted="Open portal dashboard",
        script_summary="Navigated to https://portal.example.com and verified page loaded.",
        exit_status="SUCCESS",
        state_changed=state_ch1,
    )

    # Turn 2: Strategy A returns 0 rows (State Changed: False)
    state_ch2 = cm.compute_state_change(
        current_url="https://portal.example.com",
        current_title="Dashboard",
        current_window="Portal - Chrome",
    )
    assert state_ch2 is False
    cm.record_turn(
        turn=2,
        goal_attempted="Extract records via chrome.extract_table_data('table')",
        script_summary="Execution completed but extracted 0 rows from table.",
        exit_status="NO_CHANGE",
        state_changed=state_ch2,
    )

    ledger_text = cm.format_turn_ledger()
    print("Formatted Turn Ledger:")
    print(ledger_text)

    # Verify turns 1 and 2 are compact single-line entries (~35 tokens)
    assert "Turn 1 [SUCCESS | State Changed: True]" in ledger_text
    assert "Turn 2 [NO_CHANGE | State Changed: False]" in ledger_text
    print("✅ Past turns cleanly rendered as 1-line ledger entries without old DOM snapshots.")


async def test_layer3_failure_escalation_tracker():
    print("\n==================================================")
    print("TEST 3: Layer 3 - Failure Fingerprint & Strategy Escalation")
    print("==================================================")
    cm = TaskContextManager("Extract all leads from portal")
    cm.record_turn(
        turn=1,
        goal_attempted="Strategy A: chrome.extract_table_data()",
        script_summary="Table selector returned 0 rows (empty table).",
        exit_status="NO_CHANGE",
        state_changed=False,
    )
    assert len(cm.failed_strategies) == 1
    assert cm.failed_strategies[0]["turn"] == 1
    assert "extract_table_data" in cm.failed_strategies[0]["action"]

    ledger_output = cm.format_turn_ledger()
    assert "⚠️ BLOCKED / FAILED APPROACHES (DO NOT REPEAT)" in ledger_output
    assert "Strategy A" in ledger_output
    print("✅ Failure fingerprint captured! Prompt ledger strictly forbids repeating Strategy A:")
    print(ledger_output)


async def test_agent_brain_parsing():
    print("\n==================================================")
    print("TEST 4: ===AGENT_BRAIN=== Reflection Parser")
    print("==================================================")
    model_output = """
===AGENT_BRAIN===
- EVAL_PREVIOUS_TURN: Failed — Strategy A table extraction returned 0 rows because items are rendered as cards.
- MEMORY_STATE: Target portal uses div.lead-card containers. temp_memory is currently empty.
- PLAN_CHECKLIST:
  [x] Step 1: Open dashboard URL
  [>] Step 2: Extract cards via custom DOM query & store in temp_memory
  [ ] Step 3: Build Excel file from temp_memory
- NEXT_GOAL & STRATEGY: Switch to Strategy B: querySelectorAll('.lead-card') via chrome.evaluate() and store in temp_memory.
===END_AGENT_BRAIN===
```python
records = chrome.evaluate('''() => {
    return Array.from(document.querySelectorAll('.lead-card')).map(c => ({
        name: c.querySelector('.title')?.innerText || '',
        phone: c.querySelector('.phone')?.innerText || ''
    }));
}''')
temp_memory.store_table('leads', records)
print(f"---SUMMARY---: Extracted {len(records)} leads via Strategy B.")
```
"""
    brain = parse_agent_brain(model_output)
    assert brain["found"] is True
    assert "Strategy A" in brain["eval_previous_turn"]
    assert len(brain["plan_checklist"]) == 3
    assert "[x] Step 1" in brain["plan_checklist"][0]
    assert "[>] Step 2" in brain["plan_checklist"][1]
    assert "Strategy B" in brain["next_goal"]
    print("✅ Parsed AGENT_BRAIN successfully:")
    print(f"  Eval: {brain['eval_previous_turn']}")
    print(f"  Checklist: {brain['plan_checklist']}")
    print(f"  Next Goal: {brain['next_goal']}")


async def test_hard_completion_gate():
    print("\n==================================================")
    print("TEST 5: Hard Completion Gate (Rejects Premature Finish)")
    print("==================================================")
    cm = TaskContextManager("Extract all leads and create leads.xlsx on Desktop")
    temp_memory.clear()

    # Step 1: Attempt premature completion when plan has [ ] steps
    assert cm.has_unfinished_steps() is True

    # Check simulated completion gate
    wants_excel = True
    has_table = any(len(records) > 0 for records in temp_memory.tables.values())
    assert has_table is False

    rejection_reasons = []
    if cm.has_unfinished_steps():
        rejection_reasons.append("Your Phase Checklist still has unfinished steps ([ ] or [>]).")
    if wants_excel and not has_table:
        rejection_reasons.append("Dev requested an Excel file, but no data records were stored.")

    assert len(rejection_reasons) == 2
    warning = "⚠️ COMPLETION REJECTED: " + " ".join(rejection_reasons)
    print("✅ Gate successfully rejected premature completion:")
    print(f"  {warning}")

    # Step 2: Now simulate successful completion after data stored and plan updated
    temp_memory.store_table("leads", [{"name": "Lead 1", "phone": "99999"}])
    cm.plan_steps = [
        "[x] Step 1: Open dashboard URL",
        "[x] Step 2: Extract cards and store in temp_memory",
        "[x] Step 3: Export leads.xlsx to Desktop",
    ]
    assert cm.has_unfinished_steps() is False
    assert any(len(records) > 0 for records in temp_memory.tables.values()) is True
    print("✅ Gate accepts completion once all phases are [x] and records exist in temp_memory.")


async def test_greeting_and_inquiry_routing():
    print("\n==================================================")
    print("TEST 7: Greeting & Status Inquiry Routing")
    print("==================================================")
    import re
    status_query_patterns = [
        r"^(where\s+(is|are|did|was|can\s+i\s+find)|what('s|\s+is|\s+are|\s+did)|how\s+did|did\s+you|have\s+you|can\s+you\s+tell|who\s+is)\b",
        r"^sam\s+whats\s+going\s+on\b",
        r"^what('s|\s+is)\s+going\s+on\b",
        r"^where\s+is\s+the\s+(list|file|sheet|excel|data|result)\b",
    ]
    greeting_patterns = [
        r"^(hi|hii+|hello|hey|hey\s+sam|greetings|hola|sup|yo)\b",
        r"^good\s+(morning|afternoon|evening|day)\b",
        r"^how\s+are\s+you\b",
        r"^who\s+are\s+you\b",
        r"^what\s+can\s+you\s+do\b",
        r"^(thanks|thank\s+you|thx)\b",
        r"^sam\s+whats\s+going\s+on\b",
    ]
    imperative_automation_verbs = [
        "create", "make", "scrape", "extract", "generate", "build", "export",
        "download", "run", "launch", "open", "click", "fill", "type", "draw",
        "set", "timer", "alarm", "schedule", "remind", "wake"
    ]

    test_queries = [
        ("Hii there", True, False, False),
        ("sam whats going on", True, True, False),
        ("where is the list ?", False, True, False),
        ("where did you save the file ?", False, True, False),
        ("do a google search find top ten most viewd song and create a list in excel", False, False, True),
        ("scrape 20 leads and make an excel file", False, False, True),
    ]

    for q, exp_greeting, exp_status, exp_imperative in test_queries:
        low = q.lower()
        is_g = any(re.search(p, low.strip()) for p in greeting_patterns)
        is_sq = any(re.search(p, low.strip()) for p in status_query_patterns)
        has_imp = any(re.search(rf"\b{re.escape(v)}\b", low) for v in imperative_automation_verbs)
        assert is_g == exp_greeting, f"Failed greeting check for '{q}'"
        assert is_sq == exp_status, f"Failed status check for '{q}'"
        assert has_imp == exp_imperative, f"Failed imperative check for '{q}'"
        route = "CONVERSATIONAL_FAST_PATH" if (is_g or (is_sq and not has_imp)) else "REACT_AUTOMATION_LOOP"
        print(f"  • '{q}' -> Routed to: {route}")

    print("✅ Greetings and status queries cleanly route to conversational fast path without triggering React loop.")


async def test_health_version():
    print("\n==================================================")
    print("TEST 6: API Version Endpoint (/health)")
    print("==================================================")
    h_res = await health()
    assert h_res.get("version") == "8.4.0", f"Unexpected version: {h_res}"
    print(f"✅ /health confirms SAM OS Version {h_res['version']}")


async def main():
    await test_layer1_immutable_goal_and_plan()
    await test_layer2_ledger_and_ephemeral_pruning()
    await test_layer3_failure_escalation_tracker()
    await test_agent_brain_parsing()
    await test_hard_completion_gate()
    await test_greeting_and_inquiry_routing()
    await test_health_version()
    print("\n🎉 ALL v8.4.0 TESTS PASSED! Context Manager & AGENT_BRAIN Verified!")


if __name__ == "__main__":
    asyncio.run(main())
