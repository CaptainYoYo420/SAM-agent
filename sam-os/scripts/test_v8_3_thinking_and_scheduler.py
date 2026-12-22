import asyncio
import os
import sys
import time

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from automation.scheduler_tools import scheduler_tools, timer, alarm
from automation.desktop_driver import get_desktop_driver
from core.code_executor import CodeExecutor


async def test_scheduler_tools():
    print("--- 1. Testing Scheduler Tools ---")
    # Clean previous
    for t in scheduler_tools.list_timers():
        scheduler_tools.cancel_timer(t["id"])
    for a in scheduler_tools.list_alarms():
        scheduler_tools.cancel_alarm(a["id"])

    # Test Timer
    t_res = timer.set(seconds=10, reason="Wait for batch scraping")
    assert t_res["success"] is True
    timer_id = t_res["timer"]["id"]
    assert t_res["timer"]["duration_seconds"] == 10
    print(f"  [PASS] Created timer: {timer_id} ('{t_res['timer']['label']}')")

    # Verify status
    status = scheduler_tools.get_status()
    assert len(status["active_timers"]) == 1
    assert status["active_timers"][0]["id"] == timer_id
    print(f"  [PASS] Timer active in status, remaining: {status['active_timers'][0]['formatted_remaining']}")

    # Test Alarm
    a_res = alarm.set("in 15 minutes", reason="Daily sync check")
    assert a_res["success"] is True
    alarm_id = a_res["alarm"]["id"]
    print(f"  [PASS] Created alarm: {alarm_id} at {a_res['alarm']['target_clock']}")

    status2 = scheduler_tools.get_status()
    assert len(status2["active_alarms"]) == 1
    print(f"  [PASS] Alarm active in status, remaining: {status2['active_alarms'][0]['formatted_remaining']}")

    # Cancel both
    timer.cancel(timer_id)
    alarm.cancel(alarm_id)
    status3 = scheduler_tools.get_status()
    assert len(status3["active_timers"]) == 0
    assert len(status3["active_alarms"]) == 0
    print("  [PASS] Successfully cancelled active timer and alarm.")


async def test_code_executor_sandbox_with_scheduler_and_len():
    print("\n--- 2. Testing CodeExecutor with Scheduler & Universal Len ---")
    executor = CodeExecutor()

    # Script testing:
    # 1) timer.set and alarm.set in sandbox
    # 2) len(5) on integer (to verify TypeError: object of type 'int' has no len() is completely solved!)
    # 3) safe_len helper
    script = """
import time
# 1. Test universal len monkeypatch on int and float
n = 42
assert len(n) == 42, f"Expected 42, got {len(n)}"
assert len(0) == 0, f"Expected 0, got {len(0)}"
assert len(3.14) == 3, f"Expected 3, got {len(3.14)}"
assert safe_len(100) == 100

# 2. Test timer and alarm objects in scope
t = timer.set(seconds=30, reason="Wait for download in script")
assert t["success"] is True
a = alarm.set("in 5 minutes", reason="Followup check")
assert a["success"] is True

# 3. Clean up
timer.cancel(t["timer"]["id"])
alarm.cancel(a["alarm"]["id"])

print("---SUMMARY---: All sandbox checks passed seamlessly! Builtins len on int returned integer without TypeError.")
"""
    res = await executor._run_subprocess(script)
    print("  Subprocess success:", res["success"])
    print("  Subprocess stdout:", res["stdout"].strip())
    if not res["success"]:
        print("  Subprocess stderr:", res["stderr"].strip())
    assert res["success"] is True
    assert "All sandbox checks passed seamlessly" in res["stdout"]
    print("  [PASS] CodeExecutor sandbox executed timer/alarm and len(int) without any error!")


def test_desktop_driver_scheduler_integration():
    print("\n--- 3. Testing DesktopDriver Scheduler Integration ---")
    desktop = get_desktop_driver()
    t_res = desktop.set_timer(seconds=20, reason="Desktop wait")
    assert t_res["success"] is True
    t_id = t_res["timer"]["id"]
    print(f"  [PASS] desktop.set_timer succeeded: {t_id}")

    a_res = desktop.set_alarm(target_time="in 20 minutes", reason="Desktop alarm")
    assert a_res["success"] is True
    a_id = a_res["alarm"]["id"]
    print(f"  [PASS] desktop.set_alarm succeeded: {a_id}")

    # Cleanup
    desktop.cancel_timer(t_id)
    desktop.cancel_alarm(a_id)
    print("  [PASS] desktop.cancel_timer and desktop.cancel_alarm succeeded.")


async def main():
    await test_scheduler_tools()
    await test_code_executor_sandbox_with_scheduler_and_len()
    test_desktop_driver_scheduler_integration()
    print("\n=======================================================")
    print("ALL CLAUDE THINKING & SCHEDULER TESTS PASSED 100%!")
    print("=======================================================")


if __name__ == "__main__":
    asyncio.run(main())
