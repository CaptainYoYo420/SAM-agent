import asyncio
import os
import sys

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from server import orchestrator
from automation.scheduler_tools import scheduler_tools, timer, alarm


async def test_greeting_fast_path():
    print("--- 1. Testing Greeting Fast-Path ('Hii there') ---")
    events = []
    async for event in orchestrator.process("Hii there"):
        events.append(event)
        print(f"  Event: {event.get('type')}: {str(event.get('data', ''))[:80]}")

    # Verify that NO script was executed and NO ReAct loop error steps occurred
    step_events = [e for e in events if e.get("type") == "step"]
    assert len(step_events) == 0, f"Expected 0 steps for greeting, got {len(step_events)}"

    chunk_events = [e for e in events if e.get("type") == "chunk"]
    assert len(chunk_events) > 0, "Expected at least 1 response chunk"
    reply = chunk_events[-1].get("data", "")
    print(f"  [PASS] Instant Greeting Reply: '{reply}' (Zero scripts, Zero steps)")


async def test_scheduler_api_and_tools():
    print("\n--- 2. Testing Scheduler Tools & API Directly ---")
    for t in scheduler_tools.list_timers():
        scheduler_tools.cancel_timer(t["id"])
    for a in scheduler_tools.list_alarms():
        scheduler_tools.cancel_alarm(a["id"])

    # 1. Timer
    t_res = timer.set(seconds=5, reason="Testing 5s countdown")
    assert t_res["success"] is True
    t_id = t_res["timer"]["id"]
    print(f"  [PASS] Set timer {t_id}: '{t_res['timer']['label']}', remaining: {t_res['timer']['formatted_remaining']}")

    # 2. Alarm
    a_res = alarm.set("in 10 minutes", reason="Testing 10m alarm")
    assert a_res["success"] is True
    a_id = a_res["alarm"]["id"]
    print(f"  [PASS] Set alarm {a_id}: '{a_res['alarm']['label']}', target clock: {a_res['alarm']['target_clock']}")

    # Verify status
    status = scheduler_tools.get_status()
    assert len(status["active_timers"]) == 1
    assert len(status["active_alarms"]) == 1
    print(f"  [PASS] Scheduler status shows {len(status['active_timers'])} timer and {len(status['active_alarms'])} alarm.")

    # Clean up
    timer.cancel(t_id)
    alarm.cancel(a_id)
    print("  [PASS] Cleaned up active timer and alarm.")


async def main():
    await test_greeting_fast_path()
    await test_scheduler_api_and_tools()
    print("\n=======================================================")
    print("ALL FAST-PATH & SCHEDULER CHECKS PASSED 100%!")
    print("=======================================================")


if __name__ == "__main__":
    asyncio.run(main())
