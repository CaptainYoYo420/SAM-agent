from __future__ import annotations

import json
import logging
import platform
import subprocess
import time
from typing import Any

logger = logging.getLogger(__name__)

LINUX_ATSPI_ACTION_SCRIPT = r"""
import sys, json, time
import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi

app_name = sys.argv[1] if len(sys.argv) > 1 else ''
action_type = sys.argv[2] if len(sys.argv) > 2 else 'click'
x = int(float(sys.argv[3])) if len(sys.argv) > 3 and sys.argv[3] else None
y = int(float(sys.argv[4])) if len(sys.argv) > 4 and sys.argv[4] else None
name_filter = sys.argv[5] if len(sys.argv) > 5 else ''
role_filter = sys.argv[6] if len(sys.argv) > 6 else ''
text_to_fill = sys.argv[7] if len(sys.argv) > 7 else ''
window_title = sys.argv[8] if len(sys.argv) > 8 else ''

desktop = Atspi.get_desktop(0)
target = None

def poke_lazy_tree(win):
    try:
        win.get_attributes()
        if win.get_child_count() > 0 and win.get_child_at_index(0) is None:
            for _ in range(6):
                time.sleep(0.04)
                if win.get_child_at_index(0) is not None:
                    break
    except Exception:
        pass

def find_by_point(app):
    for j in range(app.get_child_count()):
        win = app.get_child_at_index(j)
        if not win: continue
        wname = (win.get_name() or '').lower()
        if window_title and window_title.lower() not in wname and wname not in window_title.lower():
            pass
        poke_lazy_tree(win)
        curr = win
        for _ in range(30):
            try:
                comp = curr.get_component_iface()
                if not comp: break
                ch = comp.get_accessible_at_point(x, y, Atspi.CoordType.SCREEN)
                if ch and ch != curr:
                    curr = ch
                else:
                    break
            except Exception:
                break
        if curr and curr != win:
            return curr
    return None

def find_by_name(node, depth=0):
    if depth > 30 or not node: return None
    try:
        r = (node.get_role_name() or '').lower()
        n = (node.get_name() or '').lower()
        has_action = False
        try:
            has_action = node.get_n_actions() > 0
        except Exception:
            pass

        if role_filter and role_filter.lower() in r:
            if not name_filter or name_filter.lower() in n:
                return node

        if name_filter and name_filter.lower() == n:
            if r not in ('frame', 'window', 'application') or has_action:
                return node

        for c in range(min(node.get_child_count(), 100)):
            res = find_by_name(node.get_child_at_index(c), depth + 1)
            if res: return res
    except Exception:
        pass
    return None

def normalize_app(s):
    return s.lower().replace('-', ' ').replace('_', ' ').replace('.desktop', '').strip()

for i in range(desktop.get_child_count()):
    app = desktop.get_child_at_index(i)
    if not app: continue
    aname = app.get_name() or ''
    norm_aname = normalize_app(aname)
    norm_target = normalize_app(app_name) if app_name else ''

    if norm_target and norm_target not in norm_aname and norm_aname not in norm_target:
        # Also check if any window matches window_title
        matched_by_title = False
        if window_title:
            for j in range(app.get_child_count()):
                w = app.get_child_at_index(j)
                if w and (window_title.lower() in (w.get_name() or '').lower()):
                    matched_by_title = True
                    break
        if not matched_by_title:
            continue

    if x is not None and y is not None:
        target = find_by_point(app)
    if not target and (name_filter or role_filter):
        for j in range(app.get_child_count()):
            win = app.get_child_at_index(j)
            if win:
                poke_lazy_tree(win)
                target = find_by_name(win)
                if target: break
    if target: break

if not target:
    print(json.dumps({'success': False, 'reason': 'node_not_found'}))
    sys.exit(0)

# If leaf target has 0 actions, climb to nearest ancestor that has actions
actionable_node = target
while actionable_node:
    try:
        if actionable_node.get_n_actions() > 0:
            break
    except Exception:
        pass
    try:
        p = actionable_node.get_parent()
        if not p or p.get_role_name() in ('frame', 'window', 'application'):
            break
        actionable_node = p
    except Exception:
        break

if action_type == 'click':
    try:
        if actionable_node and actionable_node.get_n_actions() > 0:
            act_name = actionable_node.get_action_name(0)
            ok = actionable_node.do_action(0)
            print(json.dumps({'success': ok, 'method': 'atspi_do_action', 'action_name': act_name}))
            sys.exit(0)
    except Exception as e:
        print(json.dumps({'success': False, 'reason': str(e)}))
        sys.exit(0)
    print(json.dumps({'success': False, 'reason': 'no_actions'}))

elif action_type == 'fill':
    focused = False
    try:
        focused = target.grab_focus()
    except Exception:
        pass
    if not focused and actionable_node and actionable_node != target:
        try:
            focused = actionable_node.grab_focus()
        except Exception:
            pass
    try:
        edit = target.get_editable_text_iface()
        if not edit and actionable_node:
            edit = actionable_node.get_editable_text_iface()
        if edit:
            ok = edit.set_text_contents(text_to_fill)
            print(json.dumps({'success': ok, 'method': 'atspi_set_text_contents', 'focused': focused}))
            sys.exit(0)
    except Exception:
        pass
    print(json.dumps({'success': focused, 'method': 'atspi_grab_focus', 'focused': focused}))
"""


class AOMActionEngine:
    """Playwright-like programmatic desktop interaction engine.

    Executes clicks and text fills without moving physical mouse pointer,
    auto-raises background/covered windows, and dispatches native AT-SPI actions.
    """

    def __init__(self) -> None:
        self._platform = platform.system().lower()

    def get_mouse_location(self) -> tuple[int, int]:
        """Get current mouse cursor coordinates."""
        try:
            from automation.os_desktop_compat import get_mouse_location as _compat_mouse
        except ImportError:
            from backend.automation.os_desktop_compat import get_mouse_location as _compat_mouse
        return _compat_mouse()

    def bring_to_front(
        self, window_id: str | None = None, window_title: str | None = None
    ) -> bool:
        """Guarantee target window is raised, unminimized, and active."""
        if not window_id and not window_title:
            return False
        try:
            from automation.os_desktop_compat import focus_window as _compat_focus
        except ImportError:
            from backend.automation.os_desktop_compat import focus_window as _compat_focus

        ok, _, _ = _compat_focus(target=window_title or "", window_id=window_id or "")
        if ok:
            time.sleep(0.08)
        return ok

    def click(
        self,
        x: float | None = None,
        y: float | None = None,
        window_id: str | None = None,
        window_title: str | None = None,
        app_name: str | None = None,
        name: str | None = None,
        role: str | None = None,
        mode: str = "programmatic",
        restore_mouse: bool = True,
        auto_raise: bool = True,
    ) -> dict[str, Any]:
        """Execute a click on a target element.

        In programmatic mode (Playwright-like), attempts direct AT-SPI action dispatch
        without moving the mouse pointer. If fallback is needed, activates the window
        and performs an atomic click with instantaneous cursor position restoration.
        """
        # Step 1: Auto-raise window to prevent clicks landing on overlapping windows
        if auto_raise and (window_id or window_title):
            self.bring_to_front(window_id, window_title)

        # Step 2: Programmatic Mode (Zero physical mouse movement)
        if mode == "programmatic":
            # 2a. Check if clicking a dock/launcher application item
            clean_name = (name or "").lower().strip()
            is_shell = app_name in ("gnome-shell", "dock", "panel") or role == "app_launcher"
            known_launchers = {
                "google chrome": ("google-chrome", "chrome"),
                "chrome": ("google-chrome", "chrome"),
                "wps 2019": ("wps-office-et", "wps"),
                "wps": ("wps-office-et", "wps"),
                "visual studio code": ("code", "code"),
                "code": ("code", "code"),
                "firefox web browser": ("firefox", "firefox"),
                "firefox": ("firefox", "firefox"),
                "files": ("org.gnome.Nautilus", "nautilus"),
                "terminal": ("org.gnome.Terminal", "gnome-terminal"),
                "screenshot": ("org.gnome.Screenshot", "gnome-screenshot"),
                "system monitor": ("gnome-system-monitor", "system-monitor"),
                "microsoft edge": ("microsoft-edge", "edge"),
                "ideogram": ("chrome-agimnkijcaahngcdmfeangaknmldooml-Default", "ideogram"),
            }

            if is_shell:
                for key, (desktop_file, class_keyword) in known_launchers.items():
                    if key in clean_name or clean_name in key:
                        try:
                            from automation.os_desktop_compat import list_open_windows, open_file_or_app
                        except ImportError:
                            from backend.automation.os_desktop_compat import list_open_windows, open_file_or_app

                        for w in list_open_windows(timeout=0.8):
                            combined = f"{w.get('wm_class', '')} {w.get('title', '')}".lower()
                            if class_keyword in combined or key in combined:
                                target_id = str(w.get("id", ""))
                                self.bring_to_front(window_id=target_id)
                                return {
                                    "success": True,
                                    "method": "dock_app_window_activated",
                                    "app": name,
                                    "window_id": target_id,
                                    "mouse_moved": False,
                                }

                        if open_file_or_app(desktop_file):
                            return {
                                "success": True,
                                "method": "dock_app_launched",
                                "app": name,
                                "desktop_file": desktop_file,
                                "mouse_moved": False,
                            }

            # 2b. Check if clicking a spreadsheet virtual cell or shortcut
            if name and (name.startswith("Cell ") or role == "spreadsheet_cell"):
                from automation.os_desktop_compat import key_press, type_text as _compat_type
                cell_addr = name.replace("Cell ", "").strip().upper()
                self.bring_to_front(window_id, window_title)
                key_press("ctrl+g")
                time.sleep(0.12)
                _compat_type(cell_addr)
                time.sleep(0.04)
                key_press("Return")
                return {
                    "success": True,
                    "method": "spreadsheet_cell_navigate",
                    "cell": cell_addr,
                    "mouse_moved": False,
                }

            if name and name.startswith("Ribbon:"):
                from automation.os_desktop_compat import key_press
                tab = name.split("Ribbon:")[1].strip().lower()
                key_map = {"home": "alt+h", "insert": "alt+n", "page layout": "alt+p", "formulas": "alt+m", "data": "alt+a"}
                k = key_map.get(tab, "alt+h")
                self.bring_to_front(window_id, window_title)
                key_press(k)
                return {"success": True, "method": "ribbon_hotkey", "tab": tab, "key": k, "mouse_moved": False}

            _quick_keys = {
                "Save (Ctrl+S)": "ctrl+s",
                "Save": "ctrl+s",
                "Undo (Ctrl+Z)": "ctrl+z",
                "Undo": "ctrl+z",
                "Redo (Ctrl+Y)": "ctrl+y",
                "Redo": "ctrl+y",
                "Next Cell (Tab)": "Tab",
                "Tab": "Tab",
                "Next Row (Enter)": "Return",
                "Enter": "Return",
            }
            if name in _quick_keys:
                from automation.os_desktop_compat import key_press
                k = _quick_keys[name]
                self.bring_to_front(window_id, window_title)
                key_press(k)
                return {"success": True, "method": "hotkey", "key": k, "mouse_moved": False}

            # 2c. Attempt native AT-SPI programmatic action
            try:
                res = subprocess.run(
                    [
                        "/usr/bin/python3",
                        "-c",
                        LINUX_ATSPI_ACTION_SCRIPT,
                        app_name or "",
                        "click",
                        str(x) if x is not None else "",
                        str(y) if y is not None else "",
                        name or "",
                        role or "",
                        "",
                        window_title or "",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=2.0,
                )
                if res.returncode == 0 and res.stdout.strip():
                    atspi_data = json.loads(res.stdout.strip())
                    if atspi_data.get("success"):
                        return {
                            "success": True,
                            "method": "atspi_programmatic",
                            "action_name": atspi_data.get("action_name", "click"),
                            "mouse_moved": False,
                        }
            except Exception as e:
                logger.debug(f"AT-SPI action dispatch error: {e}")

            # 2d. Xlib synthetic event click directly into target window (zero mouse cursor movement)
            if window_id and x is not None and y is not None:
                try:
                    import Xlib.display
                    import Xlib.X
                    import Xlib.protocol.event

                    disp = Xlib.display.Display()
                    root = disp.screen().root
                    int_wid = int(window_id, 16) if isinstance(window_id, str) and window_id.startswith("0x") else int(window_id)
                    win = disp.create_resource_object("window", int_wid)
                    coords = root.translate_coords(win, int(x), int(y))
                    rel_x, rel_y = coords.x, coords.y

                    press_event = Xlib.protocol.event.ButtonPress(
                        time=Xlib.X.CurrentTime,
                        root=root,
                        window=win,
                        same_screen=1,
                        child=Xlib.X.NONE,
                        root_x=int(x),
                        root_y=int(y),
                        event_x=rel_x,
                        event_y=rel_y,
                        state=0,
                        detail=1,
                    )
                    release_event = Xlib.protocol.event.ButtonRelease(
                        time=Xlib.X.CurrentTime,
                        root=root,
                        window=win,
                        same_screen=1,
                        child=Xlib.X.NONE,
                        root_x=int(x),
                        root_y=int(y),
                        event_x=rel_x,
                        event_y=rel_y,
                        state=Xlib.X.Button1Mask,
                        detail=1,
                    )
                    win.send_event(press_event, event_mask=Xlib.X.ButtonPressMask)
                    win.send_event(release_event, event_mask=Xlib.X.ButtonReleaseMask)
                    disp.sync()
                    return {
                        "success": True,
                        "method": "xlib_direct_window_click",
                        "mouse_moved": False,
                        "coordinates": [int(x), int(y)],
                    }
                except Exception as ex:
                    logger.debug(f"Xlib direct event error: {ex}")

            # Coordinate-based atomic click with cursor restore as last resort
            if x is not None and y is not None:
                from automation.os_desktop_compat import mouse_click
                int_x, int_y = int(round(x)), int(round(y))
                if restore_mouse:
                    ok = mouse_click(x=int_x, y=int_y, button=1, count=1, restore_mouse=True)
                    if ok:
                        return {
                            "success": True,
                            "method": "atomic_click_with_cursor_restore",
                            "mouse_moved": False,
                            "coordinates": [int_x, int_y],
                        }
                    return {"success": False, "error": "Unable to execute atomic click."}

            return {
                "success": False,
                "error": "Unable to execute programmatic click: no valid AT-SPI node or screen coordinates.",
            }

        # Step 3: Physical Mouse Mode
        if x is not None and y is not None:
            from automation.os_desktop_compat import mouse_click
            int_x, int_y = int(round(x)), int(round(y))
            mouse_click(x=int_x, y=int_y, button=1, count=1)
            return {
                "success": True,
                "method": "physical_mouse",
                "mouse_moved": True,
                "coordinates": [int_x, int_y],
            }

        return {"success": False, "error": "Missing coordinates for physical mouse click."}

    def fill(
        self,
        text: str,
        x: float | None = None,
        y: float | None = None,
        window_id: str | None = None,
        window_title: str | None = None,
        app_name: str | None = None,
        name: str | None = None,
        role: str | None = None,
        clear_first: bool = True,
        press_enter: bool = False,
        mode: str = "programmatic",
        restore_mouse: bool = True,
        auto_raise: bool = True,
    ) -> dict[str, Any]:
        """Type text into a target field.

        In programmatic mode (Playwright-like), pre-activates the window, programmatically
        focuses the input element, attempts direct AT-SPI value setting, and types via
        synthetic window event stream without moving physical mouse pointer.
        """
        from automation.os_desktop_compat import key_press, mouse_click, type_text as _compat_type
        # Step 1: Guarantee target window is raised and active
        if auto_raise and (window_id or window_title):
            self.bring_to_front(window_id, window_title)

        # Step 2: Programmatic Mode
        if mode == "programmatic":
            # 2a. Check if filling a spreadsheet cell or Jump To
            if name and ("Active Cell" in name or role == "spreadsheet_cell"):
                self.bring_to_front(window_id, window_title)
                if clear_first:
                    key_press("BackSpace")
                    time.sleep(0.04)
                ok = _compat_type(text, delay_ms=10)
                if press_enter:
                    time.sleep(0.04)
                    key_press("Return")
                return {
                    "success": ok,
                    "method": "spreadsheet_cell_fill",
                    "text": text,
                    "mouse_moved": False,
                    "press_enter": press_enter,
                }

            if name and "Jump to Cell" in name:
                cell_addr = text.strip().upper()
                self.bring_to_front(window_id, window_title)
                key_press("ctrl+g")
                time.sleep(0.12)
                ok = _compat_type(cell_addr, delay_ms=10)
                time.sleep(0.04)
                key_press("Return")
                return {
                    "success": ok,
                    "method": "spreadsheet_cell_jump",
                    "cell": cell_addr,
                    "mouse_moved": False,
                }

            # Attempt AT-SPI grab_focus and set_text_contents
            atspi_result = {}
            try:
                res = subprocess.run(
                    [
                        "/usr/bin/python3",
                        "-c",
                        LINUX_ATSPI_ACTION_SCRIPT,
                        app_name or "",
                        "fill",
                        str(x) if x is not None else "",
                        str(y) if y is not None else "",
                        name or "",
                        role or "",
                        text,
                        window_title or "",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=2.0,
                )
                if res.returncode == 0 and res.stdout.strip():
                    atspi_result = json.loads(res.stdout.strip())
                    if atspi_result.get("method") == "atspi_set_text_contents" and atspi_result.get("success"):
                        if press_enter:
                            key_press("Return")
                        return {
                            "success": True,
                            "method": "atspi_set_text_contents",
                            "mouse_moved": False,
                            "text": text,
                        }
            except Exception as e:
                logger.debug(f"AT-SPI fill error: {e}")

            # Clear existing text if requested (zero mouse movement)
            if clear_first:
                key_press(["ctrl+a", "BackSpace"])
                time.sleep(0.03)

            ok = _compat_type(text, delay_ms=10, window_id=window_id)

            if press_enter:
                time.sleep(0.03)
                key_press("Return")

            return {
                "success": ok,
                "method": "silent_window_type_stream",
                "mouse_moved": False,
                "text": text,
                "press_enter": press_enter,
            }

        # Step 3: Physical Mouse Mode
        if x is not None and y is not None:
            int_x, int_y = int(round(x)), int(round(y))
            mouse_click(x=int_x, y=int_y, button=1, count=1)
            time.sleep(0.08)

        if clear_first:
            key_press(["ctrl+a", "BackSpace"])
            time.sleep(0.03)

        _compat_type(text, delay_ms=8)

        if press_enter:
            time.sleep(0.03)
            key_press("Return")

        return {
            "success": True,
            "method": "physical_mouse_and_keyboard",
            "mouse_moved": True,
            "text": text,
        }

    def get_box_coordinates(
        self,
        box_id: int,
        cols: int = 50,
        rows: int = 50,
    ) -> tuple[int, int]:
        """Convert a 1-based grid box number to native desktop center pixel coordinates."""
        from automation.os_desktop_compat import get_display_geometry
        screen_w, screen_h = get_display_geometry()

        total = max(1, cols * rows)
        clamped_id = max(1, min(total, int(box_id)))
        idx = clamped_id - 1
        r = idx // cols
        c = idx % cols

        cell_w = screen_w / float(cols)
        cell_h = screen_h / float(rows)

        cx = int(round((c + 0.5) * cell_w))
        cy = int(round((r + 0.5) * cell_h))
        return max(0, min(screen_w - 1, cx)), max(0, min(screen_h - 1, cy))

    def click_box(
        self,
        box_id: int,
        cols: int = 50,
        rows: int = 50,
        button: str = "left",
        clicks: int = 1,
        mode: str = "physical",
        restore_mouse: bool = False,
        auto_raise: bool = True,
    ) -> dict[str, Any]:
        """Click on the center of a grid box on the desktop with real physical mouse movement."""
        cx, cy = self.get_box_coordinates(box_id, cols=cols, rows=rows)
        button_name = str(button).lower().strip()
        if button_name not in ["left", "middle", "right"]:
            button_name = "left"

        btn_map = {"left": "1", "middle": "2", "right": "3"}
        btn_num = btn_map.get(button_name, "1")

        # Perform real physical mouse movement using pyautogui or xdotool
        try:
            import pyautogui
            pyautogui.FAILSAFE = False
            # Physical smooth movement to target coordinates
            pyautogui.moveTo(cx, cy, duration=0.15)
            time.sleep(0.04)
            if clicks >= 2:
                pyautogui.doubleClick(x=cx, y=cy, button=button_name)
            else:
                pyautogui.click(x=cx, y=cy, button=button_name)

            return {
                "success": True,
                "box_id": box_id,
                "x": cx,
                "y": cy,
                "button": button_name,
                "clicks": clicks,
                "method": "grid_click_physical_pyautogui",
                "mouse_moved": True,
            }
        except Exception:
            # Fallback to physical movement via os_desktop_compat
            from automation.os_desktop_compat import mouse_click
            ok = mouse_click(x=cx, y=cy, button=int(btn_num), count=clicks, delay_ms=50 if clicks >= 2 else None)
            return {
                "success": ok,
                "box_id": box_id,
                "x": cx,
                "y": cy,
                "button": button_name,
                "clicks": clicks,
                "method": "grid_click_physical_os",
                "mouse_moved": True,
            }

    def type_on_box(
        self,
        box_id: int,
        text: str,
        cols: int = 50,
        rows: int = 50,
        clear_first: bool = False,
        press_enter: bool = False,
        press_tab: bool = False,
        mode: str = "physical",
        restore_mouse: bool = False,
    ) -> dict[str, Any]:
        """Physically move mouse to Box #N center, click to place cursor/focus, then type text and optionally press Enter/Tab."""
        from automation.os_desktop_compat import key_press, type_text as _compat_type
        cx, cy = self.get_box_coordinates(box_id, cols=cols, rows=rows)
        # Step 1: Physically move mouse and click to activate the target window and set cursor
        self.click_box(box_id=box_id, cols=cols, rows=rows, button="left", clicks=1, mode="physical", restore_mouse=False)
        # Allow the OS window manager and active application (e.g. spreadsheet) to register focus
        time.sleep(0.12)

        # Step 2: Clear first only if explicitly requested
        if clear_first:
            key_press(["ctrl+a", "BackSpace"])
            time.sleep(0.05)

        # Step 3: Type text
        ok = _compat_type(text, delay_ms=12)

        # Step 4: Optional Enter or Tab
        if press_enter:
            time.sleep(0.08)
            key_press("Return")
        elif press_tab:
            time.sleep(0.08)
            key_press("Tab")

        return {
            "success": ok,
            "box_id": box_id,
            "x": cx,
            "y": cy,
            "text": text,
            "press_enter": press_enter,
            "press_tab": press_tab,
            "method": "grid_type_physical",
            "mouse_moved": True,
        }

    def press_keys(
        self,
        keys: str | list[str],
        box_id: int | None = None,
        cols: int = 50,
        rows: int = 50,
        is_sequence: bool = False,
        delay_ms: int = 80,
        mode: str = "physical",
        restore_mouse: bool = False,
    ) -> dict[str, Any]:
        """Press multi-key chords (e.g. 2-3 keys at once: ctrl+shift+t) or key sequences (Tab -> Tab -> Enter)."""
        import re

        cx, cy = None, None
        if box_id is not None:
            cx, cy = self.get_box_coordinates(box_id, cols=cols, rows=rows)
            self.click_box(box_id=box_id, cols=cols, rows=rows, button="left", clicks=1, mode=mode, restore_mouse=restore_mouse)
            time.sleep(0.06)

        mapping = {
            "ctrl": "ctrl", "control": "ctrl",
            "alt": "alt",
            "shift": "shift",
            "super": "super", "win": "super", "meta": "super",
            "enter": "Return", "return": "Return",
            "tab": "Tab",
            "esc": "Escape", "escape": "Escape",
            "backspace": "BackSpace", "bksp": "BackSpace",
            "del": "Delete", "delete": "Delete",
            "space": "space",
            "up": "Up", "down": "Down", "left": "Left", "right": "Right",
            "pgup": "Page_Up", "pageup": "Page_Up",
            "pgdn": "Page_Down", "pagedown": "Page_Down",
            "home": "Home", "end": "End",
        }

        def norm_key(k: str) -> str:
            k = k.strip()
            return mapping.get(k.lower(), k)

        steps = []
        if isinstance(keys, list):
            if is_sequence:
                for step in keys:
                    parts = [norm_key(p) for p in str(step).split("+") if p.strip()]
                    steps.append("+".join(parts))
            else:
                parts = [norm_key(p) for p in keys if str(p).strip()]
                steps.append("+".join(parts))
        else:
            s = str(keys).strip()
            if is_sequence or "->" in s or ("," in s and not ("+" in s and "," not in s.split("+")[0])):
                raw_steps = [p.strip() for p in re.split(r"->|,", s) if p.strip()]
                for st in raw_steps:
                    parts = [norm_key(p) for p in st.split("+") if p.strip()]
                    steps.append("+".join(parts))
            else:
                parts = [norm_key(p) for p in s.split("+") if p.strip()]
                steps.append("+".join(parts))

        from automation.os_desktop_compat import key_press
        executed = []
        for idx, chord in enumerate(steps):
            if idx > 0 and delay_ms > 0:
                time.sleep(delay_ms / 1000.0)
            ok = key_press(chord)
            executed.append({"step": chord, "status": "ok" if ok else "error"})

        return {
            "success": True,
            "box_id": box_id,
            "x": cx,
            "y": cy,
            "keys_input": keys,
            "executed_steps": executed,
            "is_sequence": len(steps) > 1,
            "mouse_moved": False,
        }


# Singleton accessor
_engine_instance: AOMActionEngine | None = None


def get_aom_action_engine() -> AOMActionEngine:
    """Retrieve global AOMActionEngine instance."""
    global _engine_instance
    if _engine_instance is None:
        _engine_instance = AOMActionEngine()
    return _engine_instance
