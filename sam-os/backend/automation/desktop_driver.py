from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Optional, Union

from automation.vision_engine import (
    get_vision_engine,
    norm_to_native,
    box2d_to_native,
)

SOM_CACHE_FILE = Path.home() / ".config" / "sam-os" / "active_desktop_som.json"

TERMINAL_EMULATORS = {
    "gnome-terminal",
    "gnome-terminal-server",
    "kitty",
    "alacritty",
    "konsole",
    "xfce4-terminal",
    "xterm",
    "terminator",
    "rxvt",
    "urxvt",
    "cascadia_hosting_window_class",
    "windowsterminal",
    "consolewindowclass",
    "mintty",
}


def set_clipboard_text(text: str) -> bool:
    """Multi-tier resilient clipboard copy mechanism (Linux X11 + Windows)."""
    try:
        from automation.os_desktop_compat import copy_to_clipboard
    except ImportError:
        from backend.automation.os_desktop_compat import copy_to_clipboard
    return copy_to_clipboard(text)


def get_active_window_class() -> str:
    """Retrieve active window class name cleanly across Linux X11 and Windows."""
    try:
        from automation.os_desktop_compat import get_active_window_class as _compat_cls
    except ImportError:
        from backend.automation.os_desktop_compat import get_active_window_class as _compat_cls
    return _compat_cls()


def load_som_cache() -> dict[int, dict[str, Any]]:
    """Load cached Set-of-Mark desktop elements if available."""
    try:
        if SOM_CACHE_FILE.exists():
            data = json.loads(SOM_CACHE_FILE.read_text(encoding="utf-8"))
            raw = data.get("elements", data)
            return {int(k): v for k, v in raw.items() if str(k).isdigit()}
    except Exception:
        pass
    return {}


class DesktopDriver:
    """Pure X11 Desktop Computer Use Driver for SAM OS 8.1.

    Zero PyAutoGUI dependencies. Pure xdotool + wmctrl + clipboard paste.
    Supports normalized 0..1000 coordinates, Gemini Native 2D bounding boxes,
    smooth mouse drags, and smart terminal/GUI clipboard pasting.
    """

    def __init__(self) -> None:
        self.som_elements: dict[int, dict[str, Any]] = load_som_cache()

    @property
    def screen_w(self) -> int:
        from automation.vision_engine import get_vision_engine
        return get_vision_engine().screen_w

    @property
    def screen_h(self) -> int:
        from automation.vision_engine import get_vision_engine
        return get_vision_engine().screen_h

    def update_som_elements(self, elements: dict[int, dict[str, Any]]) -> None:
        self.som_elements = elements

    def get_mouse_position(self) -> tuple[int, int]:
        """Query current mouse coordinates."""
        try:
            from automation.os_desktop_compat import get_mouse_location
        except ImportError:
            from backend.automation.os_desktop_compat import get_mouse_location
        return get_mouse_location()

    def _resolve_target(
        self,
        target_or_x: Optional[Union[int, str, list, tuple]] = None,
        y: Optional[Union[int, float]] = None,
    ) -> tuple[int, int]:
        """Resolve native (x, y) coordinates from 2D box, normalized point, description, or coords."""
        # 1. Explicit x and y arguments
        if target_or_x is not None and y is not None and isinstance(target_or_x, (int, float)):
            x_val, y_val = float(target_or_x), float(y)
            if x_val <= 1000.0 and y_val <= 1000.0:
                return norm_to_native(x_val, y_val)
            return int(round(x_val)), int(round(y_val))

        # 2. 4-element box_2d list [ymin, xmin, ymax, xmax]
        if isinstance(target_or_x, (list, tuple)) and len(target_or_x) == 4:
            return box2d_to_native(list(target_or_x))

        # 3. 2-element coordinate pair [x, y] or (x, y)
        if isinstance(target_or_x, (list, tuple)) and len(target_or_x) == 2:
            x_val, y_val = float(target_or_x[0]), float(target_or_x[1])
            if x_val <= 1000.0 and y_val <= 1000.0:
                return norm_to_native(x_val, y_val)
            return int(round(x_val)), int(round(y_val))

        # 4. Integer or numeric string ID lookup (legacy SoM compatibility)
        if isinstance(target_or_x, int) or (isinstance(target_or_x, str) and target_or_x.strip().isdigit()):
            elem_id = int(target_or_x)
            fresh_cache = load_som_cache()
            if fresh_cache:
                self.som_elements = fresh_cache
            if elem_id in self.som_elements:
                item = self.som_elements[elem_id]
                return int(item["native_x"]), int(item["native_y"])

        # 5. Text description search (on-the-fly Gemini box_2d grounding)
        if isinstance(target_or_x, str) and target_or_x.strip():
            desc = target_or_x.strip()
            # Check cached elements first
            for item in self.som_elements.values():
                if desc.lower() in item.get("label", "").lower():
                    return int(item["native_x"]), int(item["native_y"])

            # Fallback to dynamic Gemini 2D grounding
            try:
                engine = get_vision_engine()
                # Run async locate in event loop if present or new loop
                try:
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        import concurrent.futures
                        with concurrent.futures.ThreadPoolExecutor() as pool:
                            res = pool.submit(asyncio.run, engine.locate_element_box2d(desc)).result(timeout=6.0)
                    else:
                        res = loop.run_until_complete(engine.locate_element_box2d(desc))
                except Exception:
                    res = asyncio.run(engine.locate_element_box2d(desc))

                return res["native_x"], res["native_y"]
            except Exception as e:
                raise RuntimeError(f"DesktopActionError: Failed to visually locate element '{desc}': {e}")

        # Fallback to current mouse position
        return self.get_mouse_position()

    KEY_MAP = {
        "enter": "Return",
        "return": "Return",
        "esc": "Escape",
        "escape": "Escape",
        "backspace": "BackSpace",
        "bksp": "BackSpace",
        "tab": "Tab",
        "space": "space",
        "spacebar": "space",
        "del": "Delete",
        "delete": "Delete",
        "up": "Up",
        "down": "Down",
        "left": "Left",
        "right": "Right",
        "pageup": "Prior",
        "pagedown": "Next",
        "pgup": "Prior",
        "pgdn": "Next",
        "home": "Home",
        "end": "End",
        "ctrl": "ctrl",
        "control": "ctrl",
        "alt": "alt",
        "shift": "shift",
        "super": "super",
        "win": "super",
        "meta": "super",
        "capslock": "Caps_Lock",
    }
    for _i in range(1, 13):
        KEY_MAP[f"f{_i}"] = f"F{_i}"

    def move_to(
        self,
        target_or_x: Optional[Union[int, str, list, tuple]] = None,
        y: Optional[Union[int, float]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Move hardware mouse cursor to target or coordinates."""
        try:
            from automation.os_desktop_compat import mouse_move
        except ImportError:
            from backend.automation.os_desktop_compat import mouse_move
        nx, ny = self._resolve_target(target_or_x, y)
        mouse_move(nx, ny, sync=True)
        time.sleep(0.01)
        return {"action": "move_to", "x": nx, "y": ny}

    def press_key(
        self,
        key: str,
        repeats: int = 1,
        delay_ms: int = 12,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Press a keyboard key."""
        try:
            from automation.os_desktop_compat import key_press
        except ImportError:
            from backend.automation.os_desktop_compat import key_press
        clean_key = str(key).strip()
        if "+" in clean_key:
            return self.hotkey(*clean_key.split("+"), **kwargs)
        xdo_key = self.KEY_MAP.get(clean_key.lower(), clean_key)
        key_press(xdo_key, repeat=repeats, delay_ms=delay_ms)
        time.sleep(0.02)
        return {"action": "press_key", "key": xdo_key, "repeats": repeats}

    def press(self, key: str, repeats: int = 1, **kwargs: Any) -> dict[str, Any]:
        """PyAutoGUI / generic alias for press_key."""
        return self.press_key(key, repeats=repeats, **kwargs)

    def hotkey(self, *keys: str, **kwargs: Any) -> dict[str, Any]:
        """Execute key combination (e.g. desktop.hotkey('ctrl', 's') or desktop.hotkey('ctrl+m'))."""
        try:
            from automation.os_desktop_compat import key_press
        except ImportError:
            from backend.automation.os_desktop_compat import key_press
        parts = []
        for k in keys:
            k_clean = str(k).strip()
            if "+" in k_clean:
                subparts = [self.KEY_MAP.get(p.strip().lower(), p.strip()) for p in k_clean.split("+") if p.strip()]
                parts.extend(subparts)
            else:
                parts.append(self.KEY_MAP.get(k_clean.lower(), k_clean))
        clean_combo = "+".join(parts)
        key_press(clean_combo)
        time.sleep(0.02)
        return {"action": "hotkey", "keys": clean_combo}

    def click_native(
        self,
        nx: int,
        ny: int,
        button: str = "left",
        clicks: int = 1,
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Execute hardware click at exact native coordinates."""
        try:
            from automation.os_desktop_compat import mouse_click
        except ImportError:
            from backend.automation.os_desktop_compat import mouse_click
        btn_map = {"left": 1, "middle": 2, "right": 3}
        btn_num = btn_map.get(str(button).lower().strip(), 1)
        mouse_click(x=nx, y=ny, button=btn_num, count=clicks)
        time.sleep(0.02)
        ret = {"action": "click", "x": nx, "y": ny, "button": button, "clicks": clicks}
        if label:
            ret["label"] = label
        return ret

    def click_box(
        self,
        box_2d: list[float],
        button: str = "left",
        clicks: int = 1,
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Click at the center of a normalized 0..1000 box_2d [ymin, xmin, ymax, xmax]."""
        nx, ny = box2d_to_native(box_2d)
        res = self.click_native(nx, ny, button=button, clicks=clicks, label=label, **kwargs)
        res["box_2d"] = box_2d
        res["label"] = label
        return res

    def click_norm(
        self,
        x_norm: float,
        y_norm: float,
        button: str = "left",
        clicks: int = 1,
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Click at normalized 0..1000 coordinates."""
        nx, ny = norm_to_native(x_norm, y_norm)
        res = self.click_native(nx, ny, button=button, clicks=clicks, label=label, **kwargs)
        res["norm_x"] = x_norm
        res["norm_y"] = y_norm
        if label:
            res["label"] = label
        return res

    def click_target(
        self,
        description: str,
        button: str = "left",
        clicks: int = 1,
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Locate element on screen by visual description and click its center."""
        nx, ny = self._resolve_target(description)
        res = self.click_native(nx, ny, button=button, clicks=clicks, label=label or description, **kwargs)
        res["target"] = description
        return res

    def click(
        self,
        target_or_x: Optional[Union[int, str, list, tuple]] = None,
        y: Optional[Union[int, float]] = None,
        button: str = "left",
        clicks: int = 1,
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Universal click: accepts 2D bounding box [ymin, xmin, ymax, xmax], normalized coords, or description."""
        nx, ny = self._resolve_target(target_or_x, y)
        return self.click_native(nx, ny, button=button, clicks=clicks, label=label, **kwargs)

    def double_click(
        self,
        target_or_x: Optional[Union[int, str, list, tuple]] = None,
        y: Optional[Union[int, float]] = None,
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Double click target or coordinates."""
        return self.click(target_or_x, y, button="left", clicks=2, label=label, **kwargs)

    def right_click(
        self,
        target_or_x: Optional[Union[int, str, list, tuple]] = None,
        y: Optional[Union[int, float]] = None,
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Right click target or coordinates to open context menu."""
        return self.click(target_or_x, y, button="right", clicks=1, label=label, **kwargs)

    def scroll(
        self,
        direction: Union[str, int] = "down",
        clicks: int = 5,
        x_norm: Optional[float] = None,
        y_norm: Optional[float] = None,
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Scroll window or cursor area via mouse wheel events."""
        try:
            from automation.os_desktop_compat import mouse_click, mouse_move
        except ImportError:
            from backend.automation.os_desktop_compat import mouse_click, mouse_move
        if isinstance(direction, (int, float)):
            val = int(direction)
            dir_clean = "up" if val > 0 else "down"
            clicks = abs(val) if abs(val) < 50 else max(1, abs(val) // 100)
        else:
            dir_clean = str(direction).lower().strip()

        if x_norm is not None and y_norm is not None:
            nx, ny = norm_to_native(x_norm, y_norm)
            mouse_move(nx, ny, sync=True)
            time.sleep(0.04)

        btn_map = {"up": 4, "down": 5, "left": 6, "right": 7}
        btn = btn_map.get(dir_clean, 5)

        mouse_click(button=btn, count=abs(clicks))
        time.sleep(0.08)
        return {"action": "scroll", "direction": dir_clean, "clicks": clicks}

    def drag(
        self,
        start_target_or_xy: Union[int, str, list, tuple],
        end_target_or_xy: Union[int, str, list, tuple],
        duration: float = 0.35,
        button: str = "left",
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Hardware drag-and-drop with 12 smooth interpolated steps."""
        try:
            from automation.os_desktop_compat import mouse_down, mouse_move, mouse_up
        except ImportError:
            from backend.automation.os_desktop_compat import mouse_down, mouse_move, mouse_up
        sx, sy = self._resolve_target(start_target_or_xy)
        ex, ey = self._resolve_target(end_target_or_xy)

        mouse_move(sx, sy, sync=True)
        time.sleep(0.04)

        btn_num = 1 if str(button).lower() == "left" else 3
        mouse_down(btn_num)
        time.sleep(0.04)

        steps = 12
        step_delay = max(duration / float(steps), 0.015)
        for i in range(1, steps + 1):
            t = i / float(steps)
            cur_x = int(round(sx + (ex - sx) * t))
            cur_y = int(round(sy + (ey - sy) * t))
            mouse_move(cur_x, cur_y, sync=True)
            time.sleep(step_delay)

        mouse_up(btn_num)
        time.sleep(0.08)
        ret = {"action": "drag", "from": (sx, sy), "to": (ex, ey), "button": button}
        if label:
            ret["label"] = label
        return ret

    def drag_box(
        self,
        start_box: list[float],
        end_box: list[float],
        duration: float = 0.35,
        button: str = "left",
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Drag from center of start_box to center of end_box."""
        return self.drag(start_box, end_box, duration=duration, button=button, label=label, **kwargs)

    def type_text(
        self,
        text: str,
        press_enter: bool = False,
        clear_first: bool = False,
        box_2d: Optional[list[float]] = None,
        target: Optional[Union[int, str, list, tuple]] = None,
        x: Optional[Union[int, float]] = None,
        y: Optional[Union[int, float]] = None,
        label: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Instant smart clipboard text injection into GUI or terminal."""
        if target is not None:
            self.click(target, **kwargs)
            time.sleep(0.04)
        elif box_2d is not None:
            self.click_box(box_2d, **kwargs)
            time.sleep(0.04)
        elif x is not None and y is not None:
            self.click(x, y, **kwargs)
            time.sleep(0.04)

        try:
            from automation.os_desktop_compat import key_press, type_text as _compat_type
        except ImportError:
            from backend.automation.os_desktop_compat import key_press, type_text as _compat_type

        if clear_first:
            key_press(["ctrl+a", "BackSpace"])
            time.sleep(0.02)

        copied = set_clipboard_text(text)
        if copied:
            time.sleep(0.02)
            win_class = get_active_window_class()
            if any(term in win_class for term in TERMINAL_EMULATORS) and "windowsterminal" not in win_class and "consolewindowclass" not in win_class:
                key_press("ctrl+shift+v")
            else:
                key_press("ctrl+v")
        else:
            _compat_type(text, delay_ms=5)

        if press_enter:
            time.sleep(0.02)
            key_press("Return")

        time.sleep(0.02)
        ret = {"action": "type_text", "text": text, "press_enter": press_enter}
        if label:
            ret["label"] = label
        return ret

    def write(self, text: str, **kwargs: Any) -> dict[str, Any]:
        """PyAutoGUI alias for type_text."""
        return self.type_text(text, **kwargs)

    def type(self, text: str, **kwargs: Any) -> dict[str, Any]:
        """Generic alias for type_text."""
        return self.type_text(text, **kwargs)

    def fill_spreadsheet_sequentially(
        self,
        rows: list[Any],
        headers: Optional[list[str]] = None,
        start_pos: Optional[Union[int, str, list, tuple]] = None,
        use_clipboard_paste: bool = True,
    ) -> dict[str, Any]:
        """Fill spreadsheet cells sequentially row-by-row without random coordinate guessing.

        Uses high-speed TSV clipboard paste (native in Excel/WPS/Sheets) or sequential Tab/Return navigation.
        """
        rows_data = rows or []
        computed_headers = list(headers) if headers else []

        # Focus / navigate to start position
        if start_pos is not None:
            self.click(start_pos)
            time.sleep(0.12)
        else:
            # Jump to top-left cell (A1)
            self.hotkey("ctrl", "Home")
            time.sleep(0.1)

        matrix: list[list[str]] = []
        if rows_data and isinstance(rows_data[0], dict):
            if not computed_headers:
                computed_headers = list(rows_data[0].keys())
            for r in rows_data:
                matrix.append([str(r.get(h, "")) for h in computed_headers])
        elif rows_data and isinstance(rows_data[0], (list, tuple)):
            if not computed_headers:
                computed_headers = [f"Col {i+1}" for i in range(len(rows_data[0]))]
            matrix = [[str(val) for val in r] for r in rows_data]
        else:
            matrix = [[str(r)] for r in rows_data]

        if use_clipboard_paste:
            tsv_lines = []
            if computed_headers:
                tsv_lines.append("\t".join(str(h) for h in computed_headers))
            for row in matrix:
                tsv_lines.append("\t".join(row))
            tsv_text = "\n".join(tsv_lines)
            set_clipboard_text(tsv_text)
            time.sleep(0.06)
            self.hotkey("ctrl", "v")
            time.sleep(0.1)
            return {
                "action": "fill_spreadsheet_sequentially",
                "method": "tsv_paste",
                "rows_entered": len(matrix),
                "columns": len(computed_headers),
            }
        else:
            # Cell-by-cell navigation via Tab and Return
            if computed_headers:
                for c_idx, h in enumerate(computed_headers):
                    self.type_text(str(h))
                    if c_idx < len(computed_headers) - 1:
                        self.press_key("Tab")
                        time.sleep(0.04)
                self.press_key("Return")
                time.sleep(0.04)

            for r_idx, row in enumerate(matrix):
                for c_idx, val in enumerate(row):
                    self.type_text(str(val))
                    if c_idx < len(row) - 1:
                        self.press_key("Tab")
                        time.sleep(0.04)
                self.press_key("Return")
                time.sleep(0.04)

            return {
                "action": "fill_spreadsheet_sequentially",
                "method": "keyboard_navigation",
                "rows_entered": len(matrix),
                "columns": len(computed_headers),
            }

    def focus_window(self, app_or_title: str) -> dict[str, Any]:
        """Bring window matching title or app name to foreground cleanly across OS."""
        target = str(app_or_title).strip().lower()
        try:
            try:
                from automation.os_desktop_compat import focus_window as _compat_focus, list_open_windows
            except ImportError:
                from backend.automation.os_desktop_compat import focus_window as _compat_focus, list_open_windows

            windows = list_open_windows(timeout=1.0)
            best_id = None
            best_title = ""
            for w in reversed(windows):
                win_title = str(w.get("title", ""))
                win_cls = str(w.get("wm_class", ""))
                if target in win_title.lower() or target in win_cls.lower():
                    best_id = str(w.get("id", ""))
                    best_title = win_title
                    break

            if not best_id and target in ("wps", "wps office", "presentation", "powerpoint", "ppt"):
                for w in reversed(windows):
                    wt_lower = str(w.get("title", "")).lower()
                    if any(k in wt_lower for k in ("wps", "presentation", "wpp", "powerpoint")):
                        best_id = str(w.get("id", ""))
                        best_title = str(w.get("title", ""))
                        break

            if best_id:
                _compat_focus(window_id=best_id)
                time.sleep(0.2)
                return {"action": "focus_window", "target": app_or_title, "window_id": best_id, "title": best_title, "success": True}

            ok, matched_id, matched_title = _compat_focus(target=app_or_title)
            time.sleep(0.2)
            return {"action": "focus_window", "target": app_or_title, "window_id": matched_id, "title": matched_title, "success": ok}
        except Exception as e:
            return {"action": "focus_window", "target": app_or_title, "success": False, "error": str(e)}

    def select_file_in_dialog(self, file_path: str) -> dict[str, Any]:
        """Deterministically select a file in an OS file chooser dialog (GTK Ctrl+L or Windows Explorer)."""
        clean_path = os.path.expanduser(file_path.strip())
        if not os.path.isabs(clean_path):
            candidates = [
                Path.cwd() / clean_path,
                Path.home() / clean_path,
                Path.home() / "Downloads" / clean_path,
                Path.home() / "Desktop" / clean_path,
                Path.home() / "Documents" / clean_path,
            ]
            found = next((p for p in candidates if p.exists()), None)
            abs_path = str(found if found else (Path.cwd() / clean_path).resolve())
        else:
            abs_path = os.path.abspath(clean_path)

        dialog_titles = ["open", "choose file", "open file", "upload file", "select a file", "file upload", "save as"]
        focused_dialog = False
        try:
            try:
                from automation.os_desktop_compat import focus_window as _compat_focus, is_windows, key_press, list_open_windows
            except ImportError:
                from backend.automation.os_desktop_compat import focus_window as _compat_focus, is_windows, key_press, list_open_windows

            for w in list_open_windows(timeout=1.0):
                win_id = str(w.get("id", ""))
                win_title = str(w.get("title", ""))
                if any(dt in win_title.lower() for dt in dialog_titles):
                    _compat_focus(window_id=win_id)
                    focused_dialog = True
                    time.sleep(0.25)
                    break

            time.sleep(0.15)
            if not is_windows():
                key_press("ctrl+l")
                time.sleep(0.2)
        except Exception:
            pass

        # Paste absolute path and hit Enter
        self.type_text(abs_path, press_enter=True, clear_first=True)
        time.sleep(0.4)

        return {
            "action": "select_file_in_dialog",
            "file_path": abs_path,
            "dialog_focused": focused_dialog,
            "success": True,
        }

    def focus_popup_window(self, title_keyword: Optional[str] = None) -> dict[str, Any]:
        """Scan open windows for newest modal or OAuth popup window and bring to focus."""
        default_keywords = ["sign in", "google accounts", "authorize", "oauth", "authentication", "popup", "open file", "choose file"]
        target_kws = [title_keyword.lower()] if title_keyword else default_keywords

        try:
            try:
                from automation.os_desktop_compat import focus_window as _compat_focus, list_open_windows
            except ImportError:
                from backend.automation.os_desktop_compat import focus_window as _compat_focus, list_open_windows

            for w in reversed(list_open_windows(timeout=1.0)):
                win_id = str(w.get("id", ""))
                win_title = str(w.get("title", ""))
                if any(kw in win_title.lower() for kw in target_kws):
                    _compat_focus(window_id=win_id)
                    time.sleep(0.25)
                    return {"action": "focus_popup_window", "found": True, "window_id": win_id, "title": win_title}
        except Exception as e:
            return {"action": "focus_popup_window", "found": False, "error": str(e)}

        return {"action": "focus_popup_window", "found": False, "message": "No matching popup window found."}

    def set_timer(self, seconds: float | int, reason: str = "", auto_wakeup: bool = True, wakeup_prompt: str = "") -> dict[str, Any]:
        """Set a countdown timer to wake up SAM or alert Dev."""
        try:
            from automation.scheduler_tools import scheduler_tools
            return scheduler_tools.set_timer(seconds=seconds, reason=reason, auto_wakeup=auto_wakeup, wakeup_prompt=wakeup_prompt)
        except Exception as e:
            return {"success": False, "error": str(e)}

    def cancel_timer(self, timer_id: Optional[str] = None) -> dict[str, Any]:
        """Cancel an active countdown timer."""
        try:
            from automation.scheduler_tools import scheduler_tools
            return scheduler_tools.cancel_timer(timer_id=timer_id)
        except Exception as e:
            return {"success": False, "error": str(e)}

    def set_alarm(self, target_time: str, reason: str = "", auto_wakeup: bool = True, wakeup_prompt: str = "") -> dict[str, Any]:
        """Set a clock alarm (e.g. '14:30', 'in 45 minutes') to wake up SAM or alert Dev."""
        try:
            from automation.scheduler_tools import scheduler_tools
            return scheduler_tools.set_alarm(time_str=target_time, reason=reason, auto_wakeup=auto_wakeup, wakeup_prompt=wakeup_prompt)
        except Exception as e:
            return {"success": False, "error": str(e)}

    def cancel_alarm(self, alarm_id: Optional[str] = None) -> dict[str, Any]:
        """Cancel an active clock alarm."""
        try:
            from automation.scheduler_tools import scheduler_tools
            return scheduler_tools.cancel_alarm(alarm_id=alarm_id)
        except Exception as e:
            return {"success": False, "error": str(e)}


# Global singleton instance
_desktop_driver: Optional[DesktopDriver] = None


def get_desktop_driver() -> DesktopDriver:
    global _desktop_driver
    if _desktop_driver is None:
        _desktop_driver = DesktopDriver()
    return _desktop_driver
