from __future__ import annotations

import json
import platform
import subprocess
import sys
from typing import Any


LINUX_SYSTEM_BRIDGE_SCRIPT = r"""
import sys, json, subprocess, time

start_t = time.time()

# 1. Ensure GNOME / X11 toolkit accessibility is enabled for Chromium, GTK & Qt
try:
    subprocess.run(['gsettings', 'set', 'org.gnome.desktop.interface', 'toolkit-accessibility', 'true'], timeout=0.6, check=False)
except Exception:
    pass

import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi

target = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] and sys.argv[1].lower() not in ('all', 'all_apps', 'desktop') else None

# 2. Parse X11 Windows with wmctrl
x11_windows = []
try:
    wm_out = subprocess.check_output(['wmctrl', '-l', '-G', '-p', '-x'], text=True, timeout=1.2)
    for line in wm_out.strip().splitlines():
        parts = line.split(None, 9)
        if len(parts) >= 10:
            x11_windows.append({
                'x11_id': parts[0],
                'desktop': parts[1],
                'pid': int(parts[2]) if parts[2].isdigit() else None,
                'x': int(parts[3]),
                'y': int(parts[4]),
                'w': int(parts[5]),
                'h': int(parts[6]),
                'wm_class': parts[7],
                'client': parts[8],
                'title': parts[9]
            })
except Exception:
    pass

# 3. Active Window Detection & Screen Geometry
active_hex = ''
active_title = ''
screen_w = 1920
screen_h = 1080
try:
    scr_out = subprocess.check_output(['xdotool', 'getdisplaygeometry'], text=True, timeout=0.6).split()
    if len(scr_out) >= 2:
        screen_w, screen_h = int(scr_out[0]), int(scr_out[1])
except Exception:
    pass

try:
    act_out = subprocess.check_output(['xdotool', 'getactivewindow'], text=True, timeout=0.6).strip()
    if act_out.isdigit():
        active_hex = f'0x{int(act_out):08x}'
        active_title = subprocess.check_output(['xdotool', 'getwindowname', act_out], text=True, timeout=0.6).strip()
except Exception:
    pass

desktop = Atspi.get_desktop(0)

def extract_node(node, depth=0, max_depth=28, is_shell_app=False):
    if depth > max_depth or not node:
        return None
    try:
        role = (node.get_role_name() or '').lower().strip()
        name = (node.get_name() or '').strip()

        # Proactively awaken lazy web documents (Chromium, Electron, Edge)
        if 'document' in role or 'frame' in role:
            try:
                node.get_attributes()
            except Exception:
                pass

        is_interactive = any(k in role for k in (
            'button', 'entry', 'text', 'menu', 'tab', 'combo', 'check',
            'radio', 'item', 'link', 'toggle', 'slider', 'spin'
        ))

        states = None
        try:
            states = node.get_state_set()
        except Exception:
            pass

        is_showing = True
        if states:
            is_showing = states.contains(Atspi.StateType.SHOWING)

        # ONLY skip hidden/invisible interactive elements for desktop shell (dock/panel) overlays.
        # Applications (e.g. Google Chrome, web pages, IDEs) must NOT discard elements based on is_showing
        # because background tabs, scrolled elements, and web frames often report is_showing=False.
        if is_shell_app and is_interactive and not is_showing:
            try:
                if node.get_child_count() == 0:
                    return None
            except Exception:
                return None

        rect = None
        try:
            rect = node.get_extents(Atspi.CoordType.SCREEN)
        except Exception:
            pass

        bbox = None
        if rect and rect.width > 0 and rect.height > 0 and -100 <= rect.x <= screen_w + 300 and -100 <= rect.y <= screen_h + 300:
            bbox = {
                'left': rect.x,
                'top': rect.y,
                'right': rect.x + rect.width,
                'bottom': rect.y + rect.height,
                'width': rect.width,
                'height': rect.height
            }

        children = []
        try:
            count = node.get_child_count()
        except Exception:
            count = 0

        # Extract up to 250 children per container
        for c_idx in range(min(count, 250)):
            try:
                ch = node.get_child_at_index(c_idx)
                if ch:
                    c_extracted = extract_node(ch, depth + 1, max_depth, is_shell_app=is_shell_app)
                    if c_extracted:
                        children.append(c_extracted)
            except Exception:
                continue

        if not is_interactive and not children and not name:
            return None

        return {
            'name': name,
            'role': role,
            'showing': is_showing,
            'bbox': bbox,
            'children': children
        }
    except Exception:
        return None

windows_result = []
apps_result = []
elem_counter = [0]
matched_x11_ids = set()

SKIP_APPS = {
    'ibus-x11', 'ibus-extension-gtk3', 'gsd-media-keys', 'gsd-keyboard',
    'gsd-color', 'gsd-wacom', 'gsd-power', 'gsd-xsettings',
    'evolution-alarm-notify', 'kdeconnectd', 'update-notifier',
    'xdg-desktop-portal-gtk'
}

for i in range(desktop.get_child_count()):
    try:
        app = desktop.get_child_at_index(i)
        if not app:
            continue
        app_name = app.get_name() or 'Unknown'
        w_count = app.get_child_count()
        if w_count == 0:
            continue
        if app_name.lower() in SKIP_APPS:
            continue

        app_trees = []

        for j in range(w_count):
            win = app.get_child_at_index(j)
            if not win:
                continue
            wname = win.get_name() or ''

            # Proactively wake up lazy accessibility subtrees (Chromium, Electron, Brave, CEF)
            try:
                win.get_attributes()
                if win.get_child_count() > 0 and win.get_child_at_index(0) is None:
                    for _ in range(6):
                        time.sleep(0.04)
                        if win.get_child_at_index(0) is not None:
                            break
            except Exception:
                pass

            try:
                pid = win.get_process_id()
            except Exception:
                pid = None

            is_desktop_shell = (app_name == 'gnome-shell' or 'panel' in (wname or '').lower())

            # Title normalizer helper for resilient matching
            def clean_str(s):
                import re
                s = (s or '').lower()
                s = re.sub(r' - high memory usage.*', '', s)
                s = re.sub(r' - google chrome.*', '', s)
                s = re.sub(r' – devansh.*', '', s)
                s = re.sub(r' - chromium.*', '', s)
                s = re.sub(r' - microsoft edge.*', '', s)
                s = re.sub(r' - wps office.*', '', s)
                return re.sub(r'[^a-z0-9]', ' ', s).strip()

            c_wname = clean_str(wname)
            matched_xw = None

            # Step A: Cleaned / substring title matching (highest confidence)
            if c_wname:
                for xw in x11_windows:
                    if xw['x11_id'] not in matched_x11_ids:
                        c_xtitle = clean_str(xw['title'])
                        if c_wname in c_xtitle or c_xtitle in c_wname:
                            matched_xw = xw
                            break
                        if len(c_wname) >= 15 and len(c_xtitle) >= 15 and (c_wname[:15] == c_xtitle[:15]):
                            matched_xw = xw
                            break

            # Step B: PID matching
            if not matched_xw and pid:
                for xw in x11_windows:
                    if xw['x11_id'] not in matched_x11_ids and xw['pid'] == pid:
                        matched_xw = xw
                        break

            # Step C: App Name / WM_CLASS correlation
            if not matched_xw:
                aname_low = app_name.lower().replace(' ', '')
                for xw in x11_windows:
                    if xw['x11_id'] not in matched_x11_ids:
                        wm_low = xw['wm_class'].lower().replace('-', '').replace('_', '')
                        if aname_low in wm_low or any(k in aname_low and k in wm_low for k in ('chrome', 'edge', 'antigravity', 'nautilus', 'terminal', 'systemmonitor')):
                            if xw['x11_id'].lower() == active_hex.lower() or not wname or win.get_child_count() > 0:
                                matched_xw = xw
                                break

            # If this is a dummy empty-named frame in Chrome with no matched X11 window, skip it
            if not wname and not matched_xw and 'chrome' in app_name.lower():
                continue

            if matched_xw:
                matched_x11_ids.add(matched_xw['x11_id'])

            if not wname and not matched_xw and win.get_child_count() == 0:
                continue

            display_title = wname or (matched_xw['title'] if matched_xw else app_name)
            wm_class = matched_xw['wm_class'] if matched_xw else ''

            # Target filter matching
            if target:
                t_lower = target.lower()
                matches_target = (
                    t_lower in display_title.lower() or
                    t_lower in app_name.lower() or
                    t_lower in wm_class.lower() or
                    (matched_xw and t_lower in matched_xw['x11_id'].lower())
                )
                if not matches_target:
                    continue

            tree = extract_node(win, depth=0, max_depth=28, is_shell_app=is_desktop_shell)
            if not tree:
                continue

            app_trees.append(tree)

            win_buttons = []
            win_inputs = []
            win_menus = []
            win_other = []
            seen_shell_names = set()

            def collect_elements(nd, parent_path=''):
                bbox = nd.get('bbox')
                role = nd.get('role', '')
                name = nd.get('name', '')
                curr_path = f'{parent_path} > {name or role}' if parent_path else (name or role)

                if bbox and bbox.get('width', 0) > 3 and bbox.get('height', 0) > 3:
                    left = bbox['left']
                    top = bbox['top']
                    w = bbox['width']
                    h = bbox['height']
                    x = left + w // 2
                    y = top + h // 2

                    # Screen boundary check
                    if x < -50 or x > screen_w + 50 or y < -50 or y > screen_h + 100:
                        for ch in nd.get('children', []):
                            collect_elements(ch, curr_path)
                        return

                    # Deduplicate shell launcher items
                    if is_desktop_shell and name:
                        if name in seen_shell_names:
                            for ch in nd.get('children', []):
                                collect_elements(ch, curr_path)
                            return
                        seen_shell_names.add(name)

                    # Tag known dock application launchers
                    app_role = role
                    if is_desktop_shell and any(k in name.lower() for k in ('chrome', 'firefox', 'files', 'terminal', 'wps', 'screenshot', 'code', 'edge', 'ideogram', 'settings')):
                        app_role = 'app_launcher'

                    item = {
                        'id': elem_counter[0],
                        'name': name or f'<{role}>',
                        'role': app_role,
                        'app': app_name,
                        'window_title': display_title,
                        'window_id': matched_xw['x11_id'] if matched_xw else '',
                        'x': x,
                        'y': y,
                        'w': w,
                        'h': h,
                        'bbox': bbox,
                        'path': curr_path
                    }
                    elem_counter[0] += 1

                    if 'button' in role or 'link' in role or 'toggle' in role or app_role == 'app_launcher':
                        win_buttons.append(item)
                    elif any(k in role for k in ('text', 'entry', 'password', 'spin', 'combo')):
                        win_inputs.append(item)
                    elif any(k in role for k in ('menu', 'tab')):
                        win_menus.append(item)
                    elif any(k in role for k in ('check', 'radio', 'item', 'slider')):
                        win_other.append(item)

                for ch in nd.get('children', []):
                    collect_elements(ch, curr_path)

            collect_elements(tree)

            if win_buttons or win_inputs or win_menus or win_other or matched_xw:
                is_active = (matched_xw and matched_xw['x11_id'].lower() == active_hex.lower()) or (active_title and active_title in display_title)
                windows_result.append({
                    'id': f'win-{len(windows_result)}',
                    'x11_id': matched_xw['x11_id'] if matched_xw else '',
                    'app_name': app_name,
                    'title': display_title,
                    'wm_class': wm_class,
                    'pid': pid,
                    'is_active': is_active,
                    'is_shell': is_desktop_shell,
                    'bounds': {
                        'x': matched_xw['x'] if matched_xw else (tree.get('bbox') or {}).get('left', 0),
                        'y': matched_xw['y'] if matched_xw else (tree.get('bbox') or {}).get('top', 0),
                        'w': matched_xw['w'] if matched_xw else (tree.get('bbox') or {}).get('width', 0),
                        'h': matched_xw['h'] if matched_xw else (tree.get('bbox') or {}).get('height', 0),
                    },
                    'buttons_count': len(win_buttons),
                    'inputs_count': len(win_inputs),
                    'menus_count': len(win_menus),
                    'other_count': len(win_other),
                    'buttons': win_buttons,
                    'inputs': win_inputs,
                    'menus': win_menus,
                    'other': win_other,
                    'tree': tree
                })

        if app_trees:
            apps_result.append({'application': app_name, 'tree': app_trees})
    except Exception:
        pass

# Add any remaining X11 windows that do not have active AT-SPI accessible subtrees
if not target:
    for xw in x11_windows:
        if xw['x11_id'] not in matched_x11_ids:
            is_active = (xw['x11_id'].lower() == active_hex.lower()) or (active_title and active_title in xw['title'])
            app_guess = xw['wm_class'].split('.')[0] if '.' in xw['wm_class'] else xw['wm_class']

            # If this is Google Chrome / Chromium and an existing Chrome window with elements exists,
            # attach this X11 window ID to it rather than emitting an empty 0-control card!
            if any(k in xw['wm_class'].lower() for k in ('chrome', 'chromium', 'google-chrome')):
                found_existing_chrome = False
                for existing_w in windows_result:
                    if any(k in existing_w['app_name'].lower() for k in ('chrome', 'google-chrome')) and (existing_w['buttons_count'] + existing_w['inputs_count'] > 0):
                        if not existing_w.get('x11_id') or is_active:
                            existing_w['x11_id'] = xw['x11_id']
                            if is_active:
                                existing_w['is_active'] = True
                        matched_x11_ids.add(xw['x11_id'])
                        found_existing_chrome = True
                        break
                if found_existing_chrome:
                    continue

            # Detect spreadsheet application (WPS Spreadsheets / Calc / Excel)
            is_spreadsheet = any(k in xw['wm_class'].lower() or k in xw['title'].lower() for k in ('wps', 'et', 'calc', 'excel', 'sheet', 'xlsx', 'xls', 'csv'))

            gen_buttons = []
            gen_inputs = []

            if is_spreadsheet:
                wx = xw['x']
                wy = xw['y']
                ww = xw['w']
                wh = xw['h']

                spreadsheet_actions = [
                    ('Cell A1', 'spreadsheet_cell', wx + 90, wy + 215, 80, 24),
                    ('Cell A2', 'spreadsheet_cell', wx + 90, wy + 240, 80, 24),
                    ('Cell A3', 'spreadsheet_cell', wx + 90, wy + 265, 80, 24),
                    ('Cell B1', 'spreadsheet_cell', wx + 170, wy + 215, 80, 24),
                    ('Cell B2', 'spreadsheet_cell', wx + 170, wy + 240, 80, 24),
                    ('Cell B3', 'spreadsheet_cell', wx + 170, wy + 265, 80, 24),
                    ('Cell C1', 'spreadsheet_cell', wx + 250, wy + 215, 80, 24),
                    ('Cell C2', 'spreadsheet_cell', wx + 250, wy + 240, 80, 24),
                    ('Cell C3', 'spreadsheet_cell', wx + 250, wy + 265, 80, 24),
                    ('Next Cell (Tab)', 'push button', wx + 110, wy + 160, 90, 26),
                    ('Next Row (Enter)', 'push button', wx + 210, wy + 160, 90, 26),
                    ('Save (Ctrl+S)', 'push button', wx + 40, wy + 32, 28, 28),
                    ('Undo (Ctrl+Z)', 'push button', wx + 70, wy + 32, 28, 28),
                    ('Redo (Ctrl+Y)', 'push button', wx + 95, wy + 32, 28, 28),
                    ('Ribbon: Home', 'push button', wx + 55, wy + 55, 50, 24),
                    ('Ribbon: Insert', 'push button', wx + 110, wy + 55, 50, 24),
                    ('Ribbon: Page Layout', 'push button', wx + 175, wy + 55, 75, 24),
                    ('Ribbon: Formulas', 'push button', wx + 245, wy + 55, 60, 24),
                    ('Ribbon: Data', 'push button', wx + 310, wy + 55, 50, 24),
                ]

                for b_name, b_role, bx, by, bw, bh in spreadsheet_actions:
                    gen_buttons.append({
                        'id': elem_counter[0],
                        'name': b_name,
                        'role': b_role,
                        'app': app_guess,
                        'window_title': xw['title'],
                        'window_id': xw['x11_id'],
                        'x': bx,
                        'y': by,
                        'w': bw,
                        'h': bh,
                        'bbox': {'left': bx - bw//2, 'top': by - bh//2, 'right': bx + bw//2, 'bottom': by + bh//2, 'width': bw, 'height': bh},
                        'path': f"{xw['title']} > Spreadsheet Grid > {b_name}"
                    })
                    elem_counter[0] += 1

                gen_inputs.append({
                    'id': elem_counter[0],
                    'name': 'Active Cell Value',
                    'role': 'spreadsheet_cell',
                    'app': app_guess,
                    'window_title': xw['title'],
                    'window_id': xw['x11_id'],
                    'x': wx + 180,
                    'y': wy + 160,
                    'w': 300,
                    'h': 24,
                    'bbox': {'left': wx + 30, 'top': wy + 148, 'right': wx + 330, 'bottom': wy + 172, 'width': 300, 'height': 24},
                    'path': f"{xw['title']} > Active Cell Input"
                })
                elem_counter[0] += 1

                gen_inputs.append({
                    'id': elem_counter[0],
                    'name': 'Jump to Cell (e.g. A1, B5)',
                    'role': 'spreadsheet_jump',
                    'app': app_guess,
                    'window_title': xw['title'],
                    'window_id': xw['x11_id'],
                    'x': wx + 75,
                    'y': wy + 160,
                    'w': 60,
                    'h': 24,
                    'bbox': {'left': wx + 45, 'top': wy + 148, 'right': wx + 105, 'bottom': wy + 172, 'width': 60, 'height': 24},
                    'path': f"{xw['title']} > Name Box / Go To"
                })
                elem_counter[0] += 1

            windows_result.append({
                'id': f'win-{len(windows_result)}',
                'x11_id': xw['x11_id'],
                'app_name': app_guess,
                'title': xw['title'],
                'wm_class': xw['wm_class'],
                'pid': xw['pid'],
                'is_active': is_active,
                'is_shell': False,
                'is_spreadsheet': is_spreadsheet,
                'bounds': {'x': xw['x'], 'y': xw['y'], 'w': xw['w'], 'h': xw['h']},
                'buttons_count': len(gen_buttons),
                'inputs_count': len(gen_inputs),
                'menus_count': 0,
                'other_count': 0,
                'buttons': gen_buttons,
                'inputs': gen_inputs,
                'menus': [],
                'other': [],
                'tree': None
            })

def win_sort_key(w):
    if w['is_active']:
        return 0
    if w['is_shell']:
        return 3
    if w['buttons_count'] + w['inputs_count'] > 0:
        return 1
    return 2

windows_result.sort(key=win_sort_key)

output = {
    'status': 'ok',
    'duration_sec': round(time.time() - start_t, 3),
    'active_window': {
        'id': active_hex,
        'title': active_title,
    },
    'total_windows': len(windows_result),
    'windows': windows_result,
    'applications': apps_result
}

print(json.dumps(output))
"""


class UITreeScanner:
    """Live OS Accessibility Tree scanner with deep traversal and structured window grouping."""

    def __init__(self) -> None:
        self._platform = platform.system().lower()

    def scan(self, target_window: str | None = None) -> dict:
        """Scan the OS accessibility tree and return structured window hierarchy."""
        if self._platform == "windows":
            return self._scan_windows(target_window)
        elif self._platform == "linux":
            return self._scan_linux_system_bridge(target_window)
        else:
            return self._scan_fallback(target_window)

    def _scan_windows(self, target_window: str | None) -> dict:
        """Scan using pywinauto UIAutomation backend on Windows."""
        try:
            import pywinauto
            from pywinauto import Desktop

            desktop = Desktop(backend="uia")

            if target_window:
                windows = desktop.windows(title_re=f".*{target_window}.*")
            else:
                windows = desktop.windows()

            if not windows:
                return {"status": "no_windows", "windows": [], "applications": []}

            win_results = []
            elem_id = 0

            for idx, target in enumerate(windows[:12]):
                title = target.window_text() or f"Window {idx}"
                tree = self._extract_tree_pywinauto(target)
                win_buttons = []
                win_inputs = []
                win_menus = []
                win_other = []

                def collect_elements(nd, parent_path=""):
                    nonlocal elem_id
                    bbox = nd.get("bbox", {})
                    left = bbox.get("left", 0)
                    top = bbox.get("top", 0)
                    right = bbox.get("right", 0)
                    bottom = bbox.get("bottom", 0)
                    w = right - left
                    h = bottom - top
                    c_type = (nd.get("control_type") or "").lower()
                    name = nd.get("name") or ""
                    curr_path = f"{parent_path} > {name or c_type}" if parent_path else (name or c_type)

                    if w > 3 and h > 3:
                        elem = {
                            "id": elem_id,
                            "name": name or f"<{c_type}>",
                            "role": c_type,
                            "app": title,
                            "window_title": title,
                            "window_id": f"win-{idx}",
                            "x": left + w // 2,
                            "y": top + h // 2,
                            "w": w,
                            "h": h,
                            "bbox": bbox,
                            "path": curr_path,
                        }
                        elem_id += 1

                        if "button" in c_type:
                            win_buttons.append(elem)
                        elif any(k in c_type for k in ("edit", "text", "combobox", "spinner")):
                            win_inputs.append(elem)
                        elif any(k in c_type for k in ("menu", "tab")):
                            win_menus.append(elem)
                        else:
                            win_other.append(elem)

                    for ch in nd.get("children", []):
                        collect_elements(ch, curr_path)

                for nd in tree:
                    collect_elements(nd)

                win_results.append({
                    "id": f"win-{idx}",
                    "x11_id": f"win-{idx}",
                    "app_name": title,
                    "title": title,
                    "wm_class": "",
                    "is_active": idx == 0,
                    "bounds": {"x": 0, "y": 0, "w": 0, "h": 0},
                    "buttons_count": len(win_buttons),
                    "inputs_count": len(win_inputs),
                    "menus_count": len(win_menus),
                    "other_count": len(win_other),
                    "buttons": win_buttons,
                    "inputs": win_inputs,
                    "menus": win_menus,
                    "other": win_other,
                    "tree": tree,
                })

            return {"status": "ok", "windows": win_results, "total_windows": len(win_results)}
        except ImportError:
            return self._scan_fallback(target_window)
        except Exception as e:
            return {"status": "error", "error": str(e), "windows": []}

    def _extract_tree_pywinauto(
        self, element: Any, depth: int = 0, max_depth: int = 12
    ) -> list[dict]:
        """Recursively extract UI tree from pywinauto element."""
        if depth > max_depth:
            return []

        nodes: list[dict] = []
        try:
            children = element.children()
            for child in children:
                try:
                    rect = child.rectangle()
                    node = {
                        "name": child.window_text() or "",
                        "control_type": child.element_info.control_type or "",
                        "automation_id": child.element_info.automation_id or "",
                        "bbox": {
                            "left": rect.left,
                            "top": rect.top,
                            "right": rect.right,
                            "bottom": rect.bottom,
                        },
                        "children": self._extract_tree_pywinauto(
                            child, depth + 1, max_depth
                        ),
                    }
                    if not node["name"] and not node["automation_id"] and not node["children"]:
                        continue
                    nodes.append(node)
                except Exception:
                    continue
        except Exception:
            pass

        return nodes

    def _scan_linux_system_bridge(self, target_window: str | None) -> dict:
        """Execute deep AT-SPI bridge via system /usr/bin/python3."""
        try:
            res = subprocess.run(
                ["/usr/bin/python3", "-c", LINUX_SYSTEM_BRIDGE_SCRIPT, target_window or ""],
                capture_output=True,
                text=True,
                timeout=25,
            )
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout.strip())
                if data.get("status") == "ok":
                    return data
        except Exception:
            pass

        return self._scan_fallback(target_window)

    def _scan_fallback(self, target_window: str | None = None) -> dict:
        """Fallback when AT-SPI is unavailable: enumerate X11 / OS windows."""
        windows: list[dict] = []
        active_title = ""
        active_id = ""

        try:
            try:
                from automation.os_desktop_compat import get_active_window, list_open_windows
            except ImportError:
                from backend.automation.os_desktop_compat import get_active_window, list_open_windows

            active_id, active_title = get_active_window()
            for idx, w in enumerate(list_open_windows(timeout=2.0)):
                x11_id = str(w.get("id", ""))
                pid = w.get("pid")
                x = int(w.get("x", 0))
                y = int(w.get("y", 0))
                w_px = int(w.get("w", 0))
                h_px = int(w.get("h", 0))
                wm_cls = str(w.get("wm_class", ""))
                title = str(w.get("title", ""))

                if target_window:
                    if (
                        target_window.lower() not in title.lower()
                        and target_window.lower() not in wm_cls.lower()
                    ):
                        continue

                is_active = bool(active_id and x11_id.lower() == active_id.lower())
                app_name = wm_cls.split(".")[0] if "." in wm_cls else wm_cls
                windows.append({
                    "id": f"win-{idx}",
                    "x11_id": x11_id,
                    "app_name": app_name,
                    "title": title,
                    "wm_class": wm_cls,
                    "pid": pid,
                    "is_active": is_active,
                    "bounds": {"x": x, "y": y, "w": w_px, "h": h_px},
                    "buttons_count": 0,
                    "inputs_count": 0,
                    "menus_count": 0,
                    "other_count": 0,
                    "buttons": [],
                    "inputs": [],
                    "menus": [],
                    "other": [],
                    "tree": None,
                })
        except Exception:
            pass

        return {
            "status": "fallback",
            "platform": self._platform,
            "message": "Encountered accessibility fallback; returning enumerated OS windows.",
            "total_windows": len(windows),
            "active_window": {"id": active_id, "title": active_title},
            "windows": windows,
            "applications": [],
        }
