"""Cross-platform OS desktop and shell compatibility helpers for Linux X11 and Windows.

Preserves direct X11 (wmctrl / xdotool / xclip / gtk-launch / /bin/bash) paths on Linux
and provides Win32 ctypes + pyperclip + os.startfile implementations on Windows.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional, Union


def is_windows() -> bool:
    return sys.platform == "win32"


def is_macos() -> bool:
    return sys.platform == "darwin"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def default_shell_executable() -> Optional[str]:
    """Return /bin/bash on POSIX when available, or None on Windows so COMSPEC is used."""
    if is_windows():
        return None
    if os.path.exists("/bin/bash"):
        return "/bin/bash"
    return shutil.which("bash") or None


def _win32_user32():
    return ctypes.windll.user32


_WIN_VK_MAP: dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "control_l": 0x11,
    "ctrl_l": 0x11,
    "ctrl_r": 0x11,
    "alt": 0x12,
    "alt_l": 0x12,
    "alt_r": 0x12,
    "menu": 0x12,
    "shift": 0x10,
    "shift_l": 0x10,
    "shift_r": 0x10,
    "super": 0x5B,
    "super_l": 0x5B,
    "win": 0x5B,
    "return": 0x0D,
    "enter": 0x0D,
    "tab": 0x09,
    "backspace": 0x08,
    "escape": 0x1B,
    "esc": 0x1B,
    "space": 0x20,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "page_up": 0x21,
    "page_down": 0x22,
    "prior": 0x21,
    "next": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}


def _resolve_win_vk(key_name: str) -> Optional[int]:
    low = key_name.strip().lower()
    if low in _WIN_VK_MAP:
        return _WIN_VK_MAP[low]
    if len(low) == 1:
        ch = low.upper()
        if "A" <= ch <= "Z" or "0" <= ch <= "9":
            return ord(ch)
        try:
            res = _win32_user32().VkKeyScanW(ord(key_name.strip()))
            if res != -1:
                return res & 0xFF
        except Exception:
            pass
    return None


def list_open_windows(timeout: float = 1.5) -> list[dict[str, Any]]:
    """Enumerate top-level visible OS windows cleanly across Linux X11 and Windows."""
    if is_windows():
        windows: list[dict[str, Any]] = []
        try:
            user32 = _win32_user32()

            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

            def _callback(hwnd: int, _lparam: Any) -> bool:
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip()
                if not title:
                    return True
                cls_buf = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(hwnd, cls_buf, 256)
                pid = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                rect = RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                windows.append(
                    {
                        "id": f"0x{int(hwnd):x}",
                        "desktop": "0",
                        "pid": int(pid.value) if pid.value else None,
                        "x": int(rect.left),
                        "y": int(rect.top),
                        "w": max(0, int(rect.right - rect.left)),
                        "h": max(0, int(rect.bottom - rect.top)),
                        "wm_class": cls_buf.value.strip() or "window",
                        "title": title,
                    }
                )
                return True

            user32.EnumWindows(WNDENUMPROC(_callback), 0)
        except Exception:
            pass
        return windows

    # Linux X11: wmctrl -l -G -p -x with fallback to wmctrl -l
    windows = []
    try:
        out = subprocess.check_output(["wmctrl", "-l", "-G", "-p", "-x"], text=True, timeout=timeout)
        for line in out.strip().splitlines():
            parts = line.split(None, 9)
            if len(parts) >= 10:
                windows.append(
                    {
                        "id": parts[0],
                        "desktop": parts[1],
                        "pid": int(parts[2]) if parts[2].isdigit() else None,
                        "x": int(parts[3]),
                        "y": int(parts[4]),
                        "w": int(parts[5]),
                        "h": int(parts[6]),
                        "wm_class": parts[7],
                        "title": parts[9],
                    }
                )
        return windows
    except Exception:
        pass

    try:
        out = subprocess.check_output(["wmctrl", "-l"], text=True, timeout=timeout)
        for line in out.strip().splitlines():
            parts = line.split(None, 3)
            if len(parts) >= 4:
                windows.append(
                    {
                        "id": parts[0],
                        "desktop": parts[1],
                        "pid": None,
                        "x": 0,
                        "y": 0,
                        "w": 0,
                        "h": 0,
                        "wm_class": "",
                        "title": parts[3],
                    }
                )
    except Exception:
        pass
    return windows


def focus_window(target: str = "", window_id: str = "") -> tuple[bool, Optional[str], Optional[str]]:
    """Activate / raise a window by hex/int ID or title substring. Returns (ok, id, title)."""
    if is_windows():
        try:
            user32 = _win32_user32()
            hwnd: Optional[int] = None
            matched_title: Optional[str] = None
            if window_id:
                try:
                    hwnd = int(str(window_id), 0)
                except ValueError:
                    hwnd = None
            if hwnd is None and target:
                low = target.strip().lower()
                wins = list_open_windows()
                for w in reversed(wins):
                    title_low = str(w.get("title", "")).lower()
                    cls_low = str(w.get("wm_class", "")).lower()
                    if low in title_low or low in cls_low:
                        hwnd = int(str(w["id"]), 0)
                        matched_title = str(w.get("title", ""))
                        break
            if hwnd:
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                fg = user32.GetForegroundWindow()
                cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
                fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
                if fg_tid and fg_tid != cur_tid:
                    user32.AttachThreadInput(fg_tid, cur_tid, True)
                    user32.SetForegroundWindow(hwnd)
                    user32.AttachThreadInput(fg_tid, cur_tid, False)
                else:
                    user32.SetForegroundWindow(hwnd)
                user32.BringWindowToTop(hwnd)
                return True, f"0x{hwnd:x}", matched_title
        except Exception:
            pass
        return False, None, None

    # Linux X11
    try:
        if window_id:
            try:
                subprocess.run(["wmctrl", "-i", "-a", str(window_id)], check=True, timeout=1.5)
                return True, str(window_id), target or None
            except Exception:
                subprocess.run(["xdotool", "windowactivate", "--sync", str(window_id)], check=True, timeout=1.5)
                return True, str(window_id), target or None
        if target:
            low = target.strip().lower()
            for w in reversed(list_open_windows()):
                title = str(w.get("title", ""))
                wm_cls = str(w.get("wm_class", ""))
                if low in title.lower() or low in wm_cls.lower():
                    wid = str(w["id"])
                    subprocess.run(["wmctrl", "-i", "-a", wid], check=True, timeout=1.5)
                    return True, wid, title
            res = subprocess.run(["wmctrl", "-a", target.strip()], check=False, timeout=1.5)
            return res.returncode == 0, None, target.strip()
    except Exception:
        pass
    return False, None, None


def get_active_window() -> tuple[str, str]:
    """Return (window_id, window_title) of the active foreground window."""
    if is_windows():
        try:
            user32 = _win32_user32()
            hwnd = user32.GetForegroundWindow()
            if hwnd:
                length = user32.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                return f"0x{int(hwnd):x}", buf.value.strip()
        except Exception:
            pass
        return "", ""

    try:
        raw_id = subprocess.check_output(["xdotool", "getactivewindow"], text=True, timeout=0.6).strip()
        if raw_id:
            active_id = f"0x{int(raw_id):08x}" if raw_id.isdigit() else raw_id
            title = subprocess.check_output(["xdotool", "getwindowname", raw_id], text=True, timeout=0.6).strip()
            return active_id, title
    except Exception:
        pass
    return "", ""


def get_active_window_class() -> str:
    """Return lowercase active window class or title."""
    if is_windows():
        try:
            user32 = _win32_user32()
            hwnd = user32.GetForegroundWindow()
            if hwnd:
                buf = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(hwnd, buf, 256)
                cls = buf.value.strip().lower()
                if cls:
                    return cls
                _, title = get_active_window()
                return title.lower()
        except Exception:
            pass
        return ""

    try:
        win_id = subprocess.check_output(["xdotool", "getactivewindow"], text=True, timeout=0.5).strip()
        if win_id:
            try:
                return subprocess.check_output(["xprop", "-id", win_id, "WM_CLASS"], text=True, timeout=0.5).strip().lower()
            except Exception:
                return subprocess.check_output(["xdotool", "getwindowname", win_id], text=True, timeout=0.5).strip().lower()
    except Exception:
        pass
    return ""


def get_display_geometry() -> tuple[int, int]:
    """Return primary display (width, height)."""
    if is_windows():
        try:
            user32 = _win32_user32()
            w = int(user32.GetSystemMetrics(0))
            h = int(user32.GetSystemMetrics(1))
            if w > 0 and h > 0:
                return w, h
        except Exception:
            pass
        return 1920, 1080

    try:
        scr_out = subprocess.check_output(["xdotool", "getdisplaygeometry"], text=True, timeout=0.6).split()
        if len(scr_out) >= 2:
            return int(scr_out[0]), int(scr_out[1])
    except Exception:
        pass
    return 1920, 1080


def get_mouse_location() -> tuple[int, int]:
    """Return current cursor coordinates (x, y)."""
    if is_windows():
        try:
            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

            pt = POINT()
            _win32_user32().GetCursorPos(ctypes.byref(pt))
            return int(pt.x), int(pt.y)
        except Exception:
            return 960, 540

    try:
        out = subprocess.check_output(["xdotool", "getmouselocation"], text=True, timeout=0.5)
        parts = dict(kv.split(":") for kv in out.strip().split() if ":" in kv)
        return int(parts.get("x", 960)), int(parts.get("y", 540))
    except Exception:
        return 960, 540


def mouse_move(x: int, y: int, sync: bool = True) -> None:
    if is_windows():
        try:
            _win32_user32().SetCursorPos(int(x), int(y))
        except Exception:
            pass
        return
    cmd = ["xdotool", "mousemove"]
    if sync:
        cmd.append("--sync")
    cmd.extend([str(int(x)), str(int(y))])
    subprocess.run(cmd, check=False)


def _win32_mouse_flags(button: int) -> tuple[int, int]:
    if button == 3:
        return 0x0008, 0x0010  # RIGHTDOWN, RIGHTUP
    if button == 2:
        return 0x0020, 0x0040  # MIDDLEDOWN, MIDDLEUP
    return 0x0002, 0x0004  # LEFTDOWN, LEFTUP


def mouse_down(button: int = 1) -> None:
    if is_windows():
        down_flag, _ = _win32_mouse_flags(button)
        _win32_user32().mouse_event(down_flag, 0, 0, 0, 0)
        return
    subprocess.run(["xdotool", "mousedown", str(button)], check=False)


def mouse_up(button: int = 1) -> None:
    if is_windows():
        _, up_flag = _win32_mouse_flags(button)
        _win32_user32().mouse_event(up_flag, 0, 0, 0, 0)
        return
    subprocess.run(["xdotool", "mouseup", str(button)], check=False)


def mouse_click(
    x: Optional[int] = None,
    y: Optional[int] = None,
    button: int = 1,
    count: int = 1,
    delay_ms: Optional[int] = None,
    restore_mouse: bool = False,
) -> bool:
    if is_windows():
        try:
            user32 = _win32_user32()
            orig_x, orig_y = get_mouse_location() if restore_mouse else (0, 0)
            if x is not None and y is not None:
                user32.SetCursorPos(int(x), int(y))
            if button in (4, 5):  # vertical wheel up/down
                delta = 120 if button == 4 else -120
                for _ in range(max(1, count)):
                    user32.mouse_event(0x0800, 0, 0, delta, 0)
            elif button in (6, 7):  # horizontal wheel left/right
                delta = -120 if button == 6 else 120
                for _ in range(max(1, count)):
                    user32.mouse_event(0x01000, 0, 0, delta, 0)
            else:
                down_flag, up_flag = _win32_mouse_flags(button)
                for idx in range(max(1, count)):
                    user32.mouse_event(down_flag, 0, 0, 0, 0)
                    user32.mouse_event(up_flag, 0, 0, 0, 0)
                    if delay_ms and idx + 1 < count:
                        time.sleep(delay_ms / 1000.0)
            if restore_mouse:
                user32.SetCursorPos(orig_x, orig_y)
            return True
        except Exception:
            return False

    orig_x, orig_y = get_mouse_location() if restore_mouse else (0, 0)
    cmd = ["xdotool"]
    if x is not None and y is not None:
        cmd.extend(["mousemove", "--sync", str(int(x)), str(int(y))])
    cmd.append("click")
    if delay_ms is not None and count > 1:
        cmd.extend(["--repeat", str(count), "--delay", str(delay_ms), str(button)])
    elif count > 1:
        cmd.extend(["--repeat", str(count), str(button)])
    else:
        cmd.append(str(button))
    if restore_mouse:
        cmd.extend(["mousemove", str(orig_x), str(orig_y)])
    res = subprocess.run(cmd, check=False, timeout=1.5)
    return res.returncode == 0


def key_press(keys: Union[str, list[str]], repeat: int = 1, delay_ms: Optional[int] = None) -> bool:
    """Press key(s) or chord like 'ctrl+v' or ['ctrl+a', 'BackSpace']."""
    seq = [keys] if isinstance(keys, str) else list(keys)
    if is_windows():
        try:
            user32 = _win32_user32()
            KEYEVENTF_KEYUP = 0x0002
            for _ in range(max(1, repeat)):
                for item in seq:
                    parts = [p.strip() for p in str(item).split("+") if p.strip()]
                    vks = [vk for vk in (_resolve_win_vk(p) for p in parts) if vk is not None]
                    for vk in vks:
                        user32.keybd_event(vk, 0, 0, 0)
                    for vk in reversed(vks):
                        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
                    time.sleep(0.01)
                if delay_ms and repeat > 1:
                    time.sleep(delay_ms / 1000.0)
            return True
        except Exception:
            return False

    cmd = ["xdotool", "key", "--clearmodifiers"]
    if repeat > 1:
        cmd.extend(["--repeat", str(repeat)])
    if delay_ms is not None:
        cmd.extend(["--delay", str(delay_ms)])
    cmd.extend(str(k) for k in seq)
    res = subprocess.run(cmd, check=False)
    return res.returncode == 0


def type_text(text: str, delay_ms: int = 10, window_id: Optional[str] = None) -> bool:
    """Type unicode text cleanly without shell escaping bugs."""
    if is_windows():
        if window_id:
            focus_window(window_id=window_id)
            time.sleep(0.03)
        try:
            user32 = _win32_user32()

            class KEYBDINPUT(ctypes.Structure):
                _fields_ = [
                    ("wVk", ctypes.c_ushort),
                    ("wScan", ctypes.c_ushort),
                    ("dwFlags", ctypes.c_ulong),
                    ("time", ctypes.c_ulong),
                    ("dwExtraInfo", ctypes.c_void_p),
                ]

            class _INPUT_UNION(ctypes.Union):
                _fields_ = [("ki", KEYBDINPUT)]

            class INPUT(ctypes.Structure):
                _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]

            INPUT_KEYBOARD = 1
            KEYEVENTF_UNICODE = 0x0004
            KEYEVENTF_KEYUP = 0x0002
            for ch in text:
                if ch == "\n":
                    key_press("Return")
                    continue
                down = INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(0, ord(ch), KEYEVENTF_UNICODE, 0, None)))
                up = INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(0, ord(ch), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, None)))
                user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(INPUT))
                user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))
                if delay_ms > 0:
                    time.sleep(delay_ms / 1000.0)
            return True
        except Exception:
            return False

    cmd = ["xdotool", "type"]
    if window_id:
        cmd.extend(["--window", str(window_id)])
    cmd.extend(["--clearmodifiers", "--delay", str(delay_ms), "--", text])
    res = subprocess.run(cmd, check=False)
    return res.returncode == 0


def copy_to_clipboard(text: str) -> bool:
    """Cross-platform clipboard write preserving fast X11 xclip tier on Linux."""
    if is_windows():
        try:
            import pyperclip

            pyperclip.copy(text)
            return True
        except Exception:
            pass
        try:
            subprocess.run(["clip"], input=text.encode("utf-16-le"), check=True, timeout=1.0)
            return True
        except Exception:
            pass

    if not is_windows():
        try:
            proc = subprocess.run(
                ["xclip", "-selection", "clipboard"],
                input=text.encode("utf-8"),
                check=True,
                timeout=0.6,
            )
            if proc.returncode == 0:
                return True
        except Exception:
            pass

    try:
        import pyperclip

        pyperclip.copy(text)
        return True
    except Exception:
        pass

    if not is_windows():
        try:
            proc = subprocess.run(
                ["xsel", "--clipboard", "--input"],
                input=text.encode("utf-8"),
                check=True,
                timeout=0.6,
            )
            if proc.returncode == 0:
                return True
        except Exception:
            pass

    try:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        root.clipboard_clear()
        root.clipboard_append(text)
        root.update()
        root.destroy()
        return True
    except Exception:
        return False


def open_file_or_app(target: str) -> bool:
    """Open a document, URL, or desktop application using the OS default handler."""
    if is_windows():
        try:
            os.startfile(target)  # type: ignore[attr-defined]
            return True
        except Exception:
            try:
                subprocess.Popen(["cmd", "/c", "start", "", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except Exception:
                return False

    if is_macos():
        try:
            subprocess.Popen(["open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False

    # Linux: try gtk-launch for .desktop names, xdg-open for files/URLs
    if target.endswith(".desktop") or "/" not in target:
        try:
            if shutil.which("gtk-launch") and not os.path.exists(target):
                subprocess.run(["gtk-launch", target], check=True, timeout=1.5)
                return True
        except Exception:
            pass
    try:
        subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def hide_sam_windows_for_screenshot() -> dict[str, Any]:
    """Hide SAM OS overlay/desktop windows temporarily during screen capture."""
    state: dict[str, Any] = {"hidden_ids": [], "active_win": ""}
    if is_windows():
        try:
            user32 = _win32_user32()
            fg = user32.GetForegroundWindow()
            state["active_win"] = f"0x{int(fg):x}" if fg else ""
            for w in list_open_windows():
                title_low = str(w.get("title", "")).lower()
                if "sam 9.1" in title_low or "sam 8.5" in title_low or "sam os" in title_low or "sam-os" in title_low:
                    hwnd = int(str(w["id"]), 0)
                    user32.ShowWindow(hwnd, 0)  # SW_HIDE
                    state["hidden_ids"].append(hwnd)
        except Exception:
            pass
        return state

    try:
        try:
            state["active_win"] = subprocess.check_output(["xdotool", "getactivewindow"], text=True, timeout=0.5).strip()
        except Exception:
            state["active_win"] = ""
        hidden_ids: set[str] = set()
        for cmd in (
            ["xdotool", "search", "--onlyvisible", "--name", "SAM"],
            ["xdotool", "search", "--onlyvisible", "--class", "sam-os"],
        ):
            try:
                out = subprocess.check_output(cmd, text=True, timeout=0.5)
                for wid in out.strip().splitlines():
                    if wid.strip():
                        hidden_ids.add(wid.strip())
            except Exception:
                pass
        for wid in hidden_ids:
            try:
                subprocess.run(
                    ["xdotool", "windowunmap", wid],
                    check=False,
                    timeout=0.3,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass
        state["hidden_ids"] = list(hidden_ids)
    except Exception:
        pass
    return state


def restore_sam_windows(state: dict[str, Any]) -> None:
    """Restore previously hidden SAM windows after screen capture."""
    hidden_ids = state.get("hidden_ids") or []
    active_win = str(state.get("active_win") or "")
    if is_windows():
        try:
            user32 = _win32_user32()
            for hwnd in hidden_ids:
                user32.ShowWindow(int(hwnd), 8)  # SW_SHOWNA
            if active_win and active_win not in {f"0x{int(h):x}" for h in hidden_ids}:
                try:
                    user32.SetForegroundWindow(int(active_win, 0))
                except Exception:
                    pass
        except Exception:
            pass
        return

    try:
        for wid in hidden_ids:
            try:
                subprocess.run(
                    ["xdotool", "windowmap", str(wid)],
                    check=False,
                    timeout=0.3,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass
        if active_win and active_win not in {str(w) for w in hidden_ids}:
            try:
                subprocess.run(
                    ["xdotool", "windowactivate", "--sync", active_win],
                    check=False,
                    timeout=0.5,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass
    except Exception:
        pass
