from __future__ import annotations

import asyncio
import datetime
import json
import os
import re
import subprocess
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional


STATE_FILE = os.path.expanduser("~/.config/sam-os/active_scheduler.json")


def _play_sound(sound_name: str = "alarm-clock-elapsed.oga") -> None:
    """Non-blocking playback of standard freedesktop system sound."""
    sound_path = f"/usr/share/sounds/freedesktop/stereo/{sound_name}"
    if os.path.exists(sound_path):
        try:
            subprocess.Popen(
                ["paplay", sound_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return
        except Exception:
            pass
    try:
        # Fallback terminal bell
        print("\a", flush=True)
    except Exception:
        pass


def _send_desktop_notification(title: str, message: str, urgency: str = "normal") -> None:
    """Send desktop notification via notify-send with proper display environment."""
    env = os.environ.copy()
    if "DISPLAY" not in env:
        env["DISPLAY"] = ":1"
    if "XAUTHORITY" not in env:
        env["XAUTHORITY"] = "/run/user/1000/gdm/Xauthority"
    if "DBUS_SESSION_BUS_ADDRESS" not in env:
        env["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/1000/bus"

    try:
        subprocess.Popen(
            ["notify-send", "-u", urgency, "-a", "SAM OS", title, message],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        pass


@dataclass
class TimerEntry:
    id: str
    label: str
    duration_seconds: float
    started_at: float
    target_epoch: float
    goal: str = ""
    chat_id: str = ""
    auto_wakeup: bool = True
    wakeup_prompt: str = ""
    is_expired: bool = False
    is_cancelled: bool = False

    def remaining_seconds(self) -> float:
        if self.is_expired or self.is_cancelled:
            return 0.0
        return max(0.0, self.target_epoch - time.time())

    def to_dict(self) -> dict:
        d = asdict(self)
        d["goal"] = self.goal or self.label
        d["remaining_seconds"] = round(self.remaining_seconds(), 1)
        d["formatted_remaining"] = self.formatted_remaining()
        return d

    def formatted_remaining(self) -> str:
        rem = int(self.remaining_seconds())
        mins, secs = divmod(rem, 60)
        hrs, mins = divmod(mins, 60)
        if hrs > 0:
            return f"{hrs:02d}:{mins:02d}:{secs:02d}"
        return f"{mins:02d}:{secs:02d}"


@dataclass
class AlarmEntry:
    id: str
    label: str
    target_time_str: str
    target_epoch: float
    created_at: float
    goal: str = ""
    chat_id: str = ""
    auto_wakeup: bool = True
    wakeup_prompt: str = ""
    is_triggered: bool = False
    is_cancelled: bool = False

    def remaining_seconds(self) -> float:
        if self.is_triggered or self.is_cancelled:
            return 0.0
        return max(0.0, self.target_epoch - time.time())

    def to_dict(self) -> dict:
        d = asdict(self)
        d["goal"] = self.goal or self.label
        d["remaining_seconds"] = round(self.remaining_seconds(), 1)
        d["formatted_remaining"] = self.formatted_remaining()
        target_dt = datetime.datetime.fromtimestamp(self.target_epoch)
        d["target_clock"] = target_dt.strftime("%I:%M %p").lstrip("0")
        return d

    def formatted_remaining(self) -> str:
        rem = int(self.remaining_seconds())
        mins, secs = divmod(rem, 60)
        hrs, mins = divmod(mins, 60)
        if hrs > 0:
            return f"{hrs:02d}:{mins:02d}:{secs:02d}"
        return f"{mins:02d}:{secs:02d}"


class SchedulerTools:
    """Unified Background Scheduler for Timers and Alarms with Auto-Wakeup and GUI synchronization."""

    def __init__(self) -> None:
        self._timers: Dict[str, TimerEntry] = {}
        self._alarms: Dict[str, AlarmEntry] = {}
        self._pending_wakeups: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self._callbacks: List[Callable[[str, dict], None]] = []
        self._running = False
        self._thread: Optional[threading.Thread] = None

        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        self._load_state()
        self._start_watchdog()

    def register_wakeup_callback(self, cb: Callable[[str, dict], None]) -> None:
        """Register callback invoked when a timer or alarm fires (type: 'timer'|'alarm', entry: dict)."""
        with self._lock:
            if cb not in self._callbacks:
                self._callbacks.append(cb)

    def _start_watchdog(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._watchdog_loop, daemon=True, name="SchedulerWatchdog")
        self._thread.start()

    def _watchdog_loop(self) -> None:
        while self._running:
            try:
                now = time.time()
                triggered_timers: List[TimerEntry] = []
                triggered_alarms: List[AlarmEntry] = []

                with self._lock:
                    for t in list(self._timers.values()):
                        if not t.is_expired and not t.is_cancelled and now >= t.target_epoch:
                            t.is_expired = True
                            triggered_timers.append(t)

                    for a in list(self._alarms.values()):
                        if not a.is_triggered and not a.is_cancelled and now >= a.target_epoch:
                            a.is_triggered = True
                            triggered_alarms.append(a)

                for t in triggered_timers:
                    self._fire_timer(t)

                for a in triggered_alarms:
                    self._fire_alarm(a)

                if triggered_timers or triggered_alarms:
                    self._save_state()

            except Exception:
                pass
            time.sleep(0.5)

    def _fire_timer(self, timer: TimerEntry) -> None:
        title = f"Timer Expired: {timer.goal or timer.label or 'Countdown Complete'}"
        msg = f"Timer for {int(timer.duration_seconds)}s has finished."
        _play_sound("alarm-clock-elapsed.oga")
        _send_desktop_notification(title, msg, urgency="critical")

        entry_dict = timer.to_dict()
        goal_text = timer.goal or timer.label or "Countdown Complete"
        notification_msg = f"⏳ **Timer Complete ({int(timer.duration_seconds)}s):** {goal_text}"
        requires_ai = bool(timer.wakeup_prompt and timer.wakeup_prompt.strip())
        if timer.auto_wakeup:
            with self._lock:
                self._pending_wakeups.append({
                    "event_id": f"wk_{uuid.uuid4().hex[:8]}",
                    "type": "timer",
                    "id": timer.id,
                    "label": timer.label,
                    "goal": goal_text,
                    "chat_id": timer.chat_id,
                    "wakeup_prompt": timer.wakeup_prompt.strip(),
                    "requires_ai_action": requires_ai,
                    "notification_message": notification_msg,
                    "triggered_at": time.time(),
                })

        try:
            from core.live_notepad import get_live_event_hub
            get_live_event_hub().emit("scheduler_triggered", {
                "kind": "timer",
                "timer": entry_dict,
                "notification_message": notification_msg,
            })
        except Exception:
            pass

        # Invoke callbacks
        for cb in list(self._callbacks):
            try:
                cb("timer", entry_dict)
            except Exception:
                pass

    def _fire_alarm(self, alarm: AlarmEntry) -> None:
        title = f"Alarm Triggered: {alarm.goal or alarm.label or 'Scheduled Alarm'}"
        msg = f"Alarm set for {alarm.target_time_str} is ringing."
        _play_sound("alarm-clock-elapsed.oga")
        _send_desktop_notification(title, msg, urgency="critical")

        entry_dict = alarm.to_dict()
        goal_text = alarm.goal or alarm.label or "Scheduled Alarm"
        clock_str = entry_dict.get("target_clock", alarm.target_time_str)
        notification_msg = f"🔔 **Alarm ({clock_str}):** {goal_text}"
        requires_ai = bool(alarm.wakeup_prompt and alarm.wakeup_prompt.strip())
        if alarm.auto_wakeup:
            with self._lock:
                self._pending_wakeups.append({
                    "event_id": f"wk_{uuid.uuid4().hex[:8]}",
                    "type": "alarm",
                    "id": alarm.id,
                    "label": alarm.label,
                    "goal": goal_text,
                    "chat_id": alarm.chat_id,
                    "target_clock": clock_str,
                    "wakeup_prompt": alarm.wakeup_prompt.strip(),
                    "requires_ai_action": requires_ai,
                    "notification_message": notification_msg,
                    "triggered_at": time.time(),
                })

        try:
            from core.live_notepad import get_live_event_hub
            get_live_event_hub().emit("scheduler_triggered", {
                "kind": "alarm",
                "alarm": entry_dict,
                "notification_message": notification_msg,
            })
        except Exception:
            pass

        # Invoke callbacks
        for cb in list(self._callbacks):
            try:
                cb("alarm", entry_dict)
            except Exception:
                pass

    def _save_state(self) -> None:
        try:
            with self._lock:
                data = {
                    "timers": [t.to_dict() for t in self._timers.values() if not t.is_cancelled and not t.is_expired],
                    "alarms": [a.to_dict() for a in self._alarms.values() if not a.is_cancelled and not a.is_triggered],
                    "pending_wakeups": list(self._pending_wakeups),
                    "updated_at": time.time(),
                }
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def _load_state(self) -> None:
        if not os.path.exists(STATE_FILE):
            return
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            now = time.time()
            with self._lock:
                for td in data.get("timers", []):
                    if td.get("target_epoch", 0) > now:
                        t = TimerEntry(
                            id=td["id"],
                            label=td.get("label", ""),
                            duration_seconds=td.get("duration_seconds", 0),
                            started_at=td.get("started_at", now),
                            target_epoch=td["target_epoch"],
                            goal=td.get("goal", td.get("label", "")),
                            chat_id=td.get("chat_id", ""),
                            auto_wakeup=td.get("auto_wakeup", True),
                            wakeup_prompt=td.get("wakeup_prompt", ""),
                        )
                        self._timers[t.id] = t
                for ad in data.get("alarms", []):
                    if ad.get("target_epoch", 0) > now:
                        a = AlarmEntry(
                            id=ad["id"],
                            label=ad.get("label", ""),
                            target_time_str=ad.get("target_time_str", ""),
                            target_epoch=ad["target_epoch"],
                            created_at=ad.get("created_at", now),
                            goal=ad.get("goal", ad.get("label", "")),
                            chat_id=ad.get("chat_id", ""),
                            auto_wakeup=ad.get("auto_wakeup", True),
                            wakeup_prompt=ad.get("wakeup_prompt", ""),
                        )
                        self._alarms[a.id] = a
                pw = data.get("pending_wakeups", [])
                if isinstance(pw, list):
                    self._pending_wakeups = [x for x in pw if isinstance(x, dict)]
        except Exception:
            pass

    @staticmethod
    def _current_chat_id() -> str:
        try:
            try:
                from core.chat_sessions import get_active_chat_id
            except ImportError:
                from backend.core.chat_sessions import get_active_chat_id
            return str(get_active_chat_id() or "")
        except Exception:
            return ""

    # -------------------------------------------------------------------------
    # Public Timer API
    # -------------------------------------------------------------------------
    def set_timer(
        self,
        seconds: float | int,
        reason: str = "",
        auto_wakeup: bool = True,
        wakeup_prompt: str = "",
        goal: str = "",
        chat_id: str = "",
    ) -> dict:
        """Create an active countdown timer.

        Args:
            seconds: Duration in seconds (e.g. 5, 30, 120).
            reason: Description/goal of what SAM or the user is waiting for.
            auto_wakeup: Whether SAM should automatically resume execution on expiration.
            wakeup_prompt: Specific prompt SAM should continue with when waking up.
            goal: Explicit goal alias (takes precedence if provided).
            chat_id: Optional chat session ID associated with the timer.
        """
        sec = max(1.0, float(seconds))
        now = time.time()
        timer_id = f"timer_{uuid.uuid4().hex[:8]}"
        resolved_goal = (goal or reason or f"Timer ({int(sec)}s)").strip()
        resolved_chat = (chat_id or self._current_chat_id()).strip()
        resolved_prompt = wakeup_prompt.strip() if wakeup_prompt and wakeup_prompt.strip() else ""
        entry = TimerEntry(
            id=timer_id,
            label=resolved_goal,
            duration_seconds=sec,
            started_at=now,
            target_epoch=now + sec,
            goal=resolved_goal,
            chat_id=resolved_chat,
            auto_wakeup=auto_wakeup,
            wakeup_prompt=resolved_prompt,
        )
        with self._lock:
            self._timers[timer_id] = entry
        self._save_state()
        return {
            "success": True,
            "timer": entry.to_dict(),
            "message": f"Timer set for {int(sec)}s: '{entry.label}'. Auto-wakeup is {'enabled' if auto_wakeup else 'disabled'}.",
        }

    def cancel_timer(self, timer_id: Optional[str] = None) -> dict:
        """Cancel an active timer. If timer_id is None, cancels the latest active timer."""
        with self._lock:
            if not timer_id:
                active = [t for t in self._timers.values() if not t.is_expired and not t.is_cancelled]
                if not active:
                    return {"success": False, "message": "No active timers to cancel."}
                target = active[-1]
            else:
                target = self._timers.get(timer_id)
                if not target:
                    return {"success": False, "message": f"Timer '{timer_id}' not found."}
            target.is_cancelled = True
        self._save_state()
        return {"success": True, "message": f"Timer '{target.label}' cancelled."}

    def list_timers(self) -> list[dict]:
        """Return all active countdown timers."""
        with self._lock:
            return [
                t.to_dict()
                for t in self._timers.values()
                if not t.is_expired and not t.is_cancelled
            ]

    # -------------------------------------------------------------------------
    # Public Alarm API
    # -------------------------------------------------------------------------
    def parse_time_to_epoch(self, time_str: str) -> float:
        """Parse natural time string into target epoch timestamp."""
        time_clean = time_str.strip().lower()
        now = datetime.datetime.now()

        # Check full ISO format first if date delimiters are present
        if re.match(r"^\d{4}-\d{2}-\d{2}", time_clean):
            try:
                dt = datetime.datetime.fromisoformat(time_str.strip())
                return dt.timestamp()
            except Exception:
                pass

        # Check relative formats: "in X minutes", "5 seconds", "10m", "1 hr"
        if ":" not in time_clean and not any(x in time_clean for x in ("am", "pm")):
            rel_match = re.search(
                r"(?:in\s+)?(\d+(?:\.\d+)?)\s*(s|sec|seconds?|m|min|minutes?|h|hr|hours?)\b",
                time_clean,
            )
            if rel_match:
                val = float(rel_match.group(1))
                unit = rel_match.group(2)
                if unit.startswith("s"):
                    delta = datetime.timedelta(seconds=val)
                elif unit.startswith("m"):
                    delta = datetime.timedelta(minutes=val)
                else:
                    delta = datetime.timedelta(hours=val)
                return (now + delta).timestamp()

        # Check clock formats: "14:30", "14:30:00", "2:30 pm", "9:00 am", "2pm"
        clock_match = re.search(r"(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*(am|pm)?", time_clean)
        if clock_match:
            hrs = int(clock_match.group(1))
            mins = int(clock_match.group(2) or 0)
            secs = int(clock_match.group(3) or 0)
            ampm = clock_match.group(4)

            if ampm == "pm" and hrs < 12:
                hrs += 12
            elif ampm == "am" and hrs == 12:
                hrs = 0

            if 0 <= hrs <= 23 and 0 <= mins <= 59 and 0 <= secs <= 59:
                target = now.replace(hour=hrs, minute=mins, second=secs, microsecond=0)
                if target <= now:
                    # If time has passed today, schedule for tomorrow
                    target += datetime.timedelta(days=1)
                return target.timestamp()

        # Default fallback: 10 minutes from now
        return (now + datetime.timedelta(minutes=10)).timestamp()

    def set_alarm(
        self,
        time_str: str,
        reason: str = "",
        auto_wakeup: bool = True,
        wakeup_prompt: str = "",
        goal: str = "",
        chat_id: str = "",
    ) -> dict:
        """Create an active clock alarm with a goal.

        Args:
            time_str: Target time string, e.g. '14:30', '2:30 PM', 'in 45 minutes', or '2026-11-28T17:00:00'.
            reason: Purpose/goal of the alarm (e.g. 'check inbox').
            auto_wakeup: Whether SAM should wake up and run when alarm triggers.
            wakeup_prompt: What SAM should execute upon waking up.
            goal: Explicit goal alias (takes precedence if provided).
            chat_id: Optional chat session ID associated with the alarm.
        """
        now = time.time()
        target_epoch = self.parse_time_to_epoch(time_str)
        if target_epoch <= now:
            target_epoch = now + 5.0

        target_dt = datetime.datetime.fromtimestamp(target_epoch)
        clock_display = target_dt.strftime("%I:%M %p").lstrip("0")
        diff_sec = max(1, int(target_epoch - now))
        diff_mins = max(1, diff_sec // 60)

        resolved_goal = (goal or reason or f"Scheduled task at {clock_display}").strip()
        resolved_chat = (chat_id or self._current_chat_id()).strip()
        resolved_prompt = wakeup_prompt.strip() if wakeup_prompt and wakeup_prompt.strip() else ""

        alarm_id = f"alarm_{uuid.uuid4().hex[:8]}"
        entry = AlarmEntry(
            id=alarm_id,
            label=resolved_goal,
            target_time_str=time_str,
            target_epoch=target_epoch,
            created_at=now,
            goal=resolved_goal,
            chat_id=resolved_chat,
            auto_wakeup=auto_wakeup,
            wakeup_prompt=resolved_prompt,
        )
        with self._lock:
            self._alarms[alarm_id] = entry
        self._save_state()

        eta_label = f"{diff_sec}s" if diff_sec < 60 else f"~{diff_mins}m"
        return {
            "success": True,
            "alarm": entry.to_dict(),
            "message": f"Alarm set for {clock_display} (in {eta_label}): '{entry.label}'. Auto-wakeup is {'enabled' if auto_wakeup else 'disabled'}.",
        }

    def cancel_alarm(self, alarm_id: Optional[str] = None) -> dict:
        """Cancel an active alarm. If alarm_id is None, cancels the latest active alarm."""
        with self._lock:
            if not alarm_id:
                active = [a for a in self._alarms.values() if not a.is_triggered and not a.is_cancelled]
                if not active:
                    return {"success": False, "message": "No active alarms to cancel."}
                target = active[-1]
            else:
                target = self._alarms.get(alarm_id)
                if not target:
                    return {"success": False, "message": f"Alarm '{alarm_id}' not found."}
            target.is_cancelled = True
        self._save_state()
        return {"success": True, "message": f"Alarm '{target.label}' cancelled."}

    def list_alarms(self) -> list[dict]:
        """Return all active alarms."""
        with self._lock:
            return [
                a.to_dict()
                for a in self._alarms.values()
                if not a.is_triggered and not a.is_cancelled
            ]

    def claim_pending_wakeups(self) -> List[Dict[str, Any]]:
        """Atomically claim and clear all pending auto-wakeup events."""
        with self._lock:
            if not self._pending_wakeups:
                return []
            claimed = list(self._pending_wakeups)
            self._pending_wakeups.clear()
        self._save_state()
        return claimed

    def get_status(self) -> dict:
        """Get snapshot of all active timers and alarms for GUI synchronization."""
        timers = self.list_timers()
        alarms = self.list_alarms()
        with self._lock:
            pending_cnt = len(self._pending_wakeups)
        return {
            "active_timers": timers,
            "active_alarms": alarms,
            "pending_wakeup_count": pending_cnt,
            "has_active_schedule": bool(timers or alarms),
            "timestamp": time.time(),
        }


# Singleton instance
scheduler_tools = SchedulerTools()


# Helper classes for clean Python script imports
class _TimerProxy:
    def set(self, seconds: float | int, reason: str = "", auto_wakeup: bool = True, wakeup_prompt: str = "") -> dict:
        return scheduler_tools.set_timer(seconds=seconds, reason=reason, auto_wakeup=auto_wakeup, wakeup_prompt=wakeup_prompt)

    def cancel(self, timer_id: Optional[str] = None) -> dict:
        return scheduler_tools.cancel_timer(timer_id=timer_id)

    def list(self) -> list[dict]:
        return scheduler_tools.list_timers()

    def remaining(self, timer_id: Optional[str] = None) -> float:
        timers = scheduler_tools.list_timers()
        if not timers:
            return 0.0
        if timer_id:
            for t in timers:
                if t["id"] == timer_id:
                    return t["remaining_seconds"]
            return 0.0
        return timers[-1]["remaining_seconds"]


class _AlarmProxy:
    def set(self, target_time: str, reason: str = "", auto_wakeup: bool = True, wakeup_prompt: str = "") -> dict:
        return scheduler_tools.set_alarm(time_str=target_time, reason=reason, auto_wakeup=auto_wakeup, wakeup_prompt=wakeup_prompt)

    def cancel(self, alarm_id: Optional[str] = None) -> dict:
        return scheduler_tools.cancel_alarm(alarm_id=alarm_id)

    def list(self) -> list[dict]:
        return scheduler_tools.list_alarms()


timer = _TimerProxy()
alarm = _AlarmProxy()
