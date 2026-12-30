"""
Global Commands Dispatcher and Executor for SAM-OS.
Converts text-based tool commands into actions across:
  - AT and System Screenshot Tools (Screen_capture, Click, Write, Key_press, Focus, Get_opened_windows, Get_installed_app_name, Open_app)
  - SamTools Browser & DevTools (get_page_context, execute_dom_action, navigate_tab, navigate_chrome_window,
                                get_tab_info, scan_dom_elements, scan_page_text, execute_coordinate_action,
                                simulate_key, scroll_page, get_api_requests, get_api_request_details,
                                get_console_logs, run_console_script, get_inspect_element,
                                start_browser_recording, stop_browser_recording, capture_browser_screenshot,
                                browser_go_back, browser_reload_tab, browser_close_tab)
  - Terminal Tools (run_cmd, Run_script)

Every tool returns structured execution remarks:
  {
      "status": "success" | "failed",
      "remarks": str,
      "command": str,
      "tool": str,
      "result": Any,
      "duration_sec": float
  }
"""

import os
import re
import csv
import io
import time
import json
import glob
import shlex
import sys
import shutil
import subprocess
import asyncio
import concurrent.futures
from pathlib import Path
from typing import Any, Optional, Dict, List, Tuple


def _run_coroutine_sync(coro):
    """Executes an async coroutine synchronously, working inside or outside an active event loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    else:
        return asyncio.run(coro)


def strip_large_data_urls(text: str) -> str:
    """Replaces data:image/... base64 blobs and long base64 strings with a compact placeholder."""
    if not text or not isinstance(text, str):
        return text if text is not None else ""
    text = re.sub(r"data:image\/[a-zA-Z0-9\+\-\.]+;base64,[A-Za-z0-9+/=]{100,}", "[IMAGE_DATA_ATTACHED]", text)
    text = re.sub(r'("[a-zA-Z0-9_]*base64[a-zA-Z0-9_]*"\s*:\s*")[A-Za-z0-9+/=]{100,}(")', r'\1[IMAGE_DATA_EXCLUDED]\2', text)
    text = re.sub(r'("[a-zA-Z0-9_]*image[a-zA-Z0-9_]*"\s*:\s*")[A-Za-z0-9+/=]{100,}(")', r'\1[IMAGE_DATA_EXCLUDED]\2', text)
    return text


def parse_text_command(cmd_str: str) -> Tuple[Optional[str], List[str]]:
    """
    Parse a command formatted like:
      Command_Name [arg1, arg2, ...]
      Command_Name []
      Command_Name
    Correctly balances nested brackets, parentheses, and quotes so that
    complex tools like `toolscript_run`, `save_script`, and scripts with
    nested tool calls are never truncated or improperly split.
    """
    cmd_str = cmd_str.strip()
    if not cmd_str:
        return None, []

    # Strip leading markdown code fences or backticks if any
    if cmd_str.startswith("```"):
        cmd_str = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", cmd_str)
    if cmd_str.endswith("```"):
        cmd_str = cmd_str[:-3].strip()
    cmd_str = cmd_str.strip("`").strip()

    # Match Name followed by [ or ( or standalone identifier
    m = re.match(r"^([A-Za-z0-9_& -]+?)(?:\s*([\[\(])(.*))?$", cmd_str, re.DOTALL)
    if not m:
        return None, []

    raw_name = m.group(1).strip()
    open_bracket = m.group(2)
    rest = m.group(3)

    if open_bracket is None or rest is None:
        return raw_name, []

    close_bracket = "]" if open_bracket == "[" else ")"

    # Find the matching closing bracket by depth
    depth = 1
    in_quote = False
    quote_char = ""
    i = 0
    matched_end = -1

    while i < len(rest):
        c = rest[i]
        if not in_quote:
            if rest[i : i + 3] in ('"""', "'''"):
                in_quote = True
                quote_char = rest[i : i + 3]
                i += 3
                continue
            elif c in ('"', "'"):
                in_quote = True
                quote_char = c
                i += 1
                continue
            elif c == open_bracket:
                depth += 1
            elif c == close_bracket:
                depth -= 1
                if depth == 0:
                    matched_end = i
                    break
        else:
            if len(quote_char) == 3:
                if rest[i : i + 3] == quote_char:
                    in_quote = False
                    quote_char = ""
                    i += 3
                    continue
            else:
                if c == "\\" and i + 1 < len(rest):
                    i += 2
                    continue
                elif c == quote_char:
                    in_quote = False
                    quote_char = ""
                    i += 1
                    continue
        i += 1

    if matched_end != -1:
        args_content = rest[:matched_end].strip()
    else:
        # Bracket was unclosed; strip single trailing close_bracket if present
        args_content = rest.strip()
        if args_content.endswith(close_bracket):
            args_content = args_content[:-1].strip()

    if not args_content:
        return raw_name, []

    # Split args_content by comma ONLY at depth 0
    bracket_depth = 0
    paren_depth = 0
    brace_depth = 0
    in_quote = False
    quote_char = ""
    tokens = []
    curr = []
    i = 0

    while i < len(args_content):
        c = args_content[i]
        if not in_quote:
            if args_content[i : i + 3] in ('"""', "'''"):
                in_quote = True
                quote_char = args_content[i : i + 3]
                curr.append(quote_char)
                i += 3
                continue
            elif c in ('"', "'"):
                in_quote = True
                quote_char = c
                curr.append(c)
                i += 1
                continue
            elif c == "[":
                bracket_depth += 1
                curr.append(c)
            elif c == "]":
                bracket_depth = max(0, bracket_depth - 1)
                curr.append(c)
            elif c == "(":
                paren_depth += 1
                curr.append(c)
            elif c == ")":
                paren_depth = max(0, paren_depth - 1)
                curr.append(c)
            elif c == "{":
                brace_depth += 1
                curr.append(c)
            elif c == "}":
                brace_depth = max(0, brace_depth - 1)
                curr.append(c)
            elif c == "," and bracket_depth == 0 and paren_depth == 0 and brace_depth == 0:
                token = "".join(curr).strip()
                if token:
                    tokens.append(token)
                curr = []
                i += 1
                continue
            else:
                curr.append(c)
        else:
            if len(quote_char) == 3:
                if args_content[i : i + 3] == quote_char:
                    in_quote = False
                    quote_char = ""
                    curr.append(args_content[i : i + 3])
                    i += 3
                    continue
                else:
                    curr.append(c)
            else:
                if c == "\\" and i + 1 < len(args_content):
                    curr.append(c)
                    curr.append(args_content[i + 1])
                    i += 2
                    continue
                elif c == quote_char:
                    in_quote = False
                    quote_char = ""
                    curr.append(c)
                    i += 1
                    continue
                else:
                    curr.append(c)
        i += 1

    if curr:
        token = "".join(curr).strip()
        if token:
            tokens.append(token)

    # Clean enclosing quotes from each token
    cleaned_args = []
    for t in tokens:
        item = t.strip()
        if (item.startswith('\\"') and item.endswith('\\"') and len(item) >= 4) or (
            item.startswith("\\'") and item.endswith("\\'") and len(item) >= 4
        ):
            item = item[2:-2].strip()
        elif (item.startswith('"""') and item.endswith('"""') and len(item) >= 6) or (
            item.startswith("'''") and item.endswith("'''") and len(item) >= 6
        ):
            item = item[3:-3]
        elif (item.startswith('"') and item.endswith('"') and len(item) >= 2) or (
            item.startswith("'") and item.endswith("'") and len(item) >= 2
        ):
            item = item[1:-1]
        cleaned_args.append(item)

    return raw_name, cleaned_args


def normalize_command_name(raw: str) -> str:
    cleaned = raw.strip().lower().replace("&", "_and_")
    cleaned = re.sub(r"[\s_]+", "_", cleaned)
    mapping = {
        # AT and Screen Tools (3 simple tools)
        "screen_capture": "screen_capture",
        "screencapture": "screen_capture",
        "capture_screen": "screen_capture",
        "capture_screenshot": "screen_capture",
        "screenshot": "screen_capture",
        "clean_screen_capture": "screen_capture",
        "click": "click",
        "desktop_click": "click",
        "mouse_click": "click",
        "click_coordinate": "click",
        "click_xy": "click",
        "click_and_type": "click_and_type",
        "click_type": "click_and_type",
        "clicktype": "click_and_type",
        "click_and_write": "click_and_type",

        # Agent Desktop AOM Tools
        "aom_snapshot": "aom_snapshot",
        "aomsnapshot": "aom_snapshot",
        "aom_scan": "aom_snapshot",
        "desktop_aom_snapshot": "aom_snapshot",
        "get_aom_snapshot": "aom_snapshot",
        "aom_click": "aom_click",
        "aomclick": "aom_click",
        "desktop_aom_click": "aom_click",
        "aom_type": "aom_type",
        "aomtype": "aom_type",
        "aom_fill": "aom_type",
        "desktop_aom_type": "aom_type",
        "focus_window": "focus",
        "focus": "focus",
        "get_open_windows": "get_opened_windows",
        "get_opened_windows": "get_opened_windows",
        "open_windows": "get_opened_windows",
        "list_windows": "get_opened_windows",

        # Skills & Universal Tool Loaders
        "terminal_cmd": "terminal_command",
        "terminalcmd": "terminal_command",
        "terminal_command": "terminal_command",
        "terminalcommand": "terminal_command",
        "run_cmd": "terminal_command",
        "cmd": "terminal_command",
        "terminal": "terminal_command",
        "bash": "terminal_command",

        "research": "research",
        "web_research": "research",
        "webresearch": "research",
        "web_search": "research",
        "gemini_search": "research",
        "google_search": "research",
        "live_search": "live_search",
        "livesearch": "live_search",
        "notepad_live": "notepad_live",
        "live_notepad": "notepad_live",
        "save_implementation_plan": "save_implementation_plan",
        "update_implementation_plan": "update_implementation_plan",
        "edit_implementation_plan": "update_implementation_plan",

        "save_skill": "save_skill",
        "saveskill": "save_skill",
        "learn_skill": "save_skill",
        "learnskill": "save_skill",
        "store_skill": "save_skill",
        "storeskill": "save_skill",
        "add_skill": "save_skill",
        "create_skill": "save_skill",
        "create_tool_skill": "save_skill",
        "write_skill": "save_skill",
        "writeskill": "save_skill",

        "load_skill": "load_skill",
        "loadskill": "load_skill",
        "load_tool": "load_tool",
        "loadtool": "load_tool",
        "notepad": "notepad",
        "notes": "notepad",
        "note_pad": "notepad",
        "double_click": "double_click",
        "doubleclick": "double_click",
        "right_click": "right_click",
        "rightclick": "right_click",
        "write": "write",
        "type": "write",
        "write_f2": "write_f2",
        "writef2": "write_f2",
        "type_f2": "write_f2",
        "key_press": "key_press",
        "keypress": "key_press",
        "press_key": "key_press",
        "press_keys": "key_press",
        "focus": "focus",
        "focus_window": "focus",
        "get_opened_windows": "get_opened_windows",
        "get_open_windows": "get_opened_windows",
        "get_windows": "get_opened_windows",
        "opened_windows": "get_opened_windows",
        "list_windows": "get_opened_windows",
        "open_windows": "get_opened_windows",
        "get_installed_app_name": "get_installed_app_name",
        "get_installed_app_names": "get_installed_app_name",
        "get_installed_apps": "get_installed_app_name",
        "get_installed_app": "get_installed_app_name",
        "open_app": "open_app",
        "openapp": "open_app",
        "launch_app": "open_app",
        "start_app": "open_app",
        # --- SamTools Browser & DevTools Commands (toolsuse.md) ---
        "get_page_context": "get_page_context",
        "page_context": "get_page_context",
        "browser_get_snapshot": "get_page_context",
        "browser_snapshot": "get_page_context",
        "browser_find_snap": "get_page_context",
        "scan_dom_elements": "scan_dom_elements",
        "scan_dom": "scan_dom_elements",
        "scan_page_text": "scan_page_text",
        "scan_text": "scan_page_text",
        "execute_dom_action": "execute_dom_action",
        "dom_action": "execute_dom_action",
        "browser_click": "browser_click",
        "fill": "browser_fill",
        "browser_fill": "browser_fill",
        "browser_type": "browser_fill",
        "type_text": "browser_fill",
        "browser_type_text": "browser_fill",
        "enter_text": "browser_fill",
        "find&click": "find_and_click",
        "find_and_click": "find_and_click",
        "find_click": "find_and_click",
        "findclick": "find_and_click",
        "browser_find&click": "find_and_click",
        "browser_find_click": "find_and_click",
        "browser_find_and_click": "find_and_click",
        "find&fill": "find_and_fill",
        "find_and_fill": "find_and_fill",
        "find_fill": "find_and_fill",
        "findfill": "find_and_fill",
        "browser_find&fill": "find_and_fill",
        "browser_find_fill": "find_and_fill",
        "browser_find_and_fill": "find_and_fill",
        "find&wait": "find_and_wait",
        "find_and_wait": "find_and_wait",
        "find_wait": "find_and_wait",
        "findwait": "find_and_wait",
        "browser_find&wait": "find_and_wait",
        "browser_find_wait": "find_and_wait",
        "browser_find_and_wait": "find_and_wait",
        "wait_for_element": "find_and_wait",
        "wait_element": "find_and_wait",
        "get_dom_element": "get_dom_element",
        "get_dom_elements": "get_dom_element",
        "get_dom": "get_dom_element",
        "dom_elements": "get_dom_element",
        "dom_element": "get_dom_element",
        "get_elements": "get_dom_element",
        "coordinate_click_type": "coordinate_click_type",
        "click_and_type": "coordinate_click_type",
        "click_at": "coordinate_click_type",
        "simulate_key": "simulate_key",
        "key_simulate": "simulate_key",
        "browser_send_keys": "simulate_key",
        "browser_press_keys": "simulate_key",
        "scroll_page": "scroll_page",
        "scroll": "scroll_page",
        "get_api_requests": "get_api_requests",
        "api_requests": "get_api_requests",
        "browser_network_monitor": "get_api_requests",
        "get_api_request_details": "get_api_request_details",
        "api_request_details": "get_api_request_details",
        "send_api_request": "send_api_request",
        "send_api": "send_api_request",
        "api_request": "send_api_request",
        "browser_api_request": "send_api_request",
        "get_console_logs": "get_console_logs",
        "console_logs": "get_console_logs",
        "run_console_script": "run_console_script",
        "console_script": "run_console_script",
        "browser_js_console": "run_console_script",
        "browser_console": "run_console_script",
        "get_inspect_element": "get_inspect_element",
        "inspect_element": "get_inspect_element",
        "browser_inspect": "get_inspect_element",
        "start_browser_recording": "start_browser_recording",
        "start_recording": "start_browser_recording",
        "stop_browser_recording": "stop_browser_recording",
        "stop_recording": "stop_browser_recording",
        "run_recorded_macro": "run_recorded_macro",
        "run_macro": "run_recorded_macro",
        "execute_macro": "run_recorded_macro",
        "capture_screenshot": "capture_screenshot",
        "screenshot": "capture_screenshot",
        "highlight_element": "highlight_element",
        "highlight_coordinate": "highlight_coordinate",
        "navigate_tab": "navigate_tab",
        "browser_navigate": "navigate_tab",
        "browser_switch_tab": "navigate_tab",
        "browser_opentab": "navigate_tab",
        "browser_openurl": "navigate_tab",
        "browser_open_new_tab": "navigate_tab",
        "browser_new_tab": "navigate_tab",
        "navigate_chrome_window": "navigate_chrome_window",
        "navigate_window": "navigate_chrome_window",
        "get_tab_info": "get_tab_info",
        "tab_info": "get_tab_info",
        "browser_get_tablist": "get_tab_info",
        "browser_get_tabs": "get_tab_info",
        "get_tablist": "get_tab_info",
        "browser_tabs": "get_tab_info",
        "list_tabs": "get_tab_info",
        "get_tabs": "get_tab_info",
        "tablist": "get_tab_info",
        "navigate_back": "navigate_back",
        "browser_go_back": "navigate_back",
        "browser_back": "navigate_back",
        "navigate_forward": "navigate_forward",
        "browser_go_forward": "navigate_forward",
        "reload_tab": "reload_tab",
        "browser_refresh_page": "reload_tab",
        "browser_refresh": "reload_tab",
        "browser_reload": "reload_tab",
        "close_tab": "close_tab",
        "browser_close_tab": "close_tab",
        "duplicate_tab": "duplicate_tab",
        "browser_tab_create_duplicate": "duplicate_tab",
        "browser_duplicate_tab": "duplicate_tab",
        "browser_wait": "browser_wait",
        "wait": "browser_wait",
        "sleep": "browser_wait",
        "browser_wait_for_text": "browser_wait_for_text",
        "wait_for_text": "browser_wait_for_text",
        "browser_upload_file": "browser_upload_file",
        "browser_send_request": "browser_send_request",
        "browser_request": "browser_send_request",
        "run_cmd": "terminal_command",
        "tool_run_cmd": "terminal_command",
        "tool_cmd": "terminal_command",
        "run_command": "terminal_command",
        "terminal": "terminal_command",
        "bash": "terminal_command",
        "sh": "terminal_command",
        "cmd": "terminal_command",
        "shell": "terminal_command",
        "exec_cmd": "terminal_command",
        "exec_bash": "terminal_command",
        "run_bash": "terminal_command",
        "research_codebase": "research_codebase",
        "codebase_research": "research_codebase",
        "analyze_codebase": "research_codebase",
        "activate_toolset": "activate_toolset",
        "load_toolset": "activate_toolset",
        "run_script": "run_script",
        "tool_run_script": "run_script",
        "run_python": "run_script",
        "exec_python": "run_script",
        "python_script": "run_script",
        "run_py": "run_script",
        "grap_text": "grap_text",
        "grep_text": "grap_text",
        "explore_folder": "explore_folder",
        "find_file": "find_file",
        "read_file": "read_file",
        "read_xlsx": "read_xlsx",
        "read_csv": "read_xlsx",
        "read_excel": "read_xlsx",
        "read_pptx": "read_pptx",
        "read_ppt": "read_pptx",
        "read_pdf": "read_pdf",
        "write_xlsx": "write_xlsx",
        "write_excel": "write_xlsx",
        "batch_run_excel": "batch_run_excel",
        "batch_excel": "batch_run_excel",
        "excel_batch": "batch_run_excel",
        "run_batch_excel": "batch_run_excel",
        "write_code": "write_code",
        "code_write": "write_code",
        "edit_code": "write_code",
        "update_code": "write_code",
        "write_pptx": "write_pptx",
        "create_pdf": "create_pdf",
        "view_image": "view_image",
        "viewimage": "view_image",
        "view_img": "view_image",
        "viewimg": "view_image",
        "image": "view_image",
        "inspect_image": "view_image",
        "view_video": "view_video",
        "viewvideo": "view_video",
        "view_vid": "view_video",
        "viewvid": "view_video",
        "video": "view_video",
        "inspect_video": "view_video",
        "listen_file": "listen_file",
        "inspect_media_notes": "inspect_media_notes",
        "media_notes": "inspect_media_notes",
        "analyze_media_notes": "inspect_media_notes",
        "extract_video_frames": "extract_video_frames",
        "video_frames": "extract_video_frames",
        "slice_video": "extract_video_frames",
        "render_html_to_image": "render_html_to_image",
        "html_to_png": "render_html_to_image",
        "html_to_image": "render_html_to_image",
        "query_table": "query_table",
        "query_excel": "query_table",
        "sql_table": "query_table",
        "capture_desktop_screenshot": "capture_desktop_screenshot",
        "desktop_screenshot": "capture_desktop_screenshot",
        "generate_image": "generate_image",
        "create_image": "generate_image",
        "imagen": "generate_image",
        "generate_video": "generate_video",
        "create_video": "generate_video",
        "veo": "generate_video",
        "generate_music": "generate_music",
        "create_music": "generate_music",
        "lyria": "generate_music",
        "generate_audio": "generate_audio",
        "create_audio": "generate_audio",
        "tts": "generate_audio",
        "web_research": "web_research",
        "edit_video": "edit_video",
        "run_tool": "run_tool",
        "execute_tool": "run_tool",
        "list_tools": "list_tools",
        "list_script_tools": "list_tools",
        "toolscript_run": "toolscript_run",
        "toolscriptrun": "toolscript_run",
        "script_run": "toolscript_run",
        "run_toolscript": "toolscript_run",
        "save_script": "save_script",
        "savescript": "save_script",
        "save_tool": "save_script",
        "create_tool": "save_script",
        "save_memory": "save_memory",
        "savememory": "save_memory",
        "store_memory": "save_memory",
        "add_memory": "save_memory",
        "remember": "save_memory",
        "memorize": "save_memory",
        "save_fact": "save_memory",
        "record_memory": "save_memory",
        "get_memories": "get_memories",
        "getmemories": "get_memories",
        "get_memory": "get_memories",
        "search_memory": "get_memories",
        "search_memories": "get_memories",
        "hippograph": "get_memories",
        "episodic_memory": "get_memories",
        "recall_memory": "get_memories",
        "ask_user": "ask_user",
        "askuser": "ask_user",
        "ask_human": "ask_user",
        "askhuman": "ask_user",
        "ask": "ask_user",
        "user_input": "ask_user",
        "prompt_user": "ask_user",
        "output": "output",
        "output_tool": "output",
        "tool_output": "output",
        "manage_output": "output",
        "special_remark": "output",
        "compact_context": "compact_context",
        "compactcontext": "compact_context",
        "context_compact": "compact_context",

        # Timer & Alarm auto-wakeup tools
        "set_timer": "set_timer",
        "settimer": "set_timer",
        "timer": "set_timer",
        "start_timer": "set_timer",
        "create_timer": "set_timer",
        "cancel_timer": "cancel_timer",
        "canceltimer": "cancel_timer",
        "stop_timer": "cancel_timer",
        "set_alarm": "set_alarm",
        "setalarm": "set_alarm",
        "alarm": "set_alarm",
        "create_alarm": "set_alarm",
        "cancel_alarm": "cancel_alarm",
        "cancelalarm": "cancel_alarm",
        "stop_alarm": "cancel_alarm",
        "list_schedules": "list_schedules",
        "list_timers": "list_schedules",
        "list_alarms": "list_schedules",
        "get_schedules": "list_schedules",
        "schedules": "list_schedules",
    }
    return mapping.get(cleaned, cleaned)


def split_line_commands(line: str) -> List[str]:
    """Splits a line if it contains multiple tool calls separated by commas or semicolons at bracket depth 0."""
    line = line.strip()
    if not line:
        return []
    # If it is a variable assignment line (e.g. var = ...), do not split
    if re.match(r"^[A-Za-z0-9_ -]+\s*=\s*", line):
        return [line]

    sub_cmds = []
    current = []
    bracket_depth = 0
    in_quote = False
    quote_char = ""

    for i, c in enumerate(line):
        if not in_quote and (c == '"' or c == "'"):
            in_quote = True
            quote_char = c
            current.append(c)
        elif in_quote and c == quote_char:
            if i > 0 and line[i - 1] == "\\":
                current.append(c)
            else:
                in_quote = False
                quote_char = ""
                current.append(c)
        elif not in_quote and (c == "[" or c == "("):
            bracket_depth += 1
            current.append(c)
        elif not in_quote and (c == "]" or c == ")"):
            bracket_depth = max(0, bracket_depth - 1)
            current.append(c)
        elif not in_quote and bracket_depth == 0 and (c == ";" or c == "," or c == "/"):
            # Check if remainder starts a new tool call or variable assignment
            remainder = line[i + 1:].strip()
            if re.match(r"^[A-Za-z0-9_& -]+(?:\s*\[|\s*\(|\s*=)", remainder):
                cmd = "".join(current).strip()
                if cmd:
                    sub_cmds.append(cmd)
                current = []
                continue
            else:
                current.append(c)
        else:
            current.append(c)

    if current:
        cmd = "".join(current).strip()
        if cmd:
            sub_cmds.append(cmd)

    return sub_cmds if sub_cmds else [line]


def normalize_script_text(script_text: str) -> str:
    """
    Converts literal \\n outside quotes and bracket depth 0 into real newlines.
    Ensures nested commands with internal \\n (e.g. run_cmd ["printf 'hello\\nworld'"])
    are preserved without distortion while unchaining multi-step batch scripts.
    """
    result = []
    i = 0
    in_quote = False
    quote_char = ""
    bracket_depth = 0
    paren_depth = 0
    brace_depth = 0
    n = len(script_text)

    while i < n:
        # Check triple quotes
        if not in_quote and (script_text[i : i + 3] in ('"""', "'''")):
            in_quote = True
            quote_char = script_text[i : i + 3]
            result.append(quote_char)
            i += 3
            continue
        elif in_quote and len(quote_char) == 3 and script_text[i : i + 3] == quote_char:
            in_quote = False
            quote_char = ""
            result.append(quote_char)
            i += 3
            continue
        # Check single/double quotes
        elif not in_quote and script_text[i] in ('"', "'"):
            in_quote = True
            quote_char = script_text[i]
            result.append(quote_char)
            i += 1
            continue
        elif in_quote and len(quote_char) == 1 and script_text[i] == quote_char:
            if i > 0 and script_text[i - 1] == "\\" and (i < 2 or script_text[i - 2] != "\\"):
                result.append(script_text[i])
                i += 1
            else:
                in_quote = False
                quote_char = ""
                result.append(script_text[i])
                i += 1
            continue

        if not in_quote:
            c = script_text[i]
            if c == "[":
                bracket_depth += 1
                result.append(c)
                i += 1
            elif c == "]":
                bracket_depth = max(0, bracket_depth - 1)
                result.append(c)
                i += 1
            elif c == "(":
                paren_depth += 1
                result.append(c)
                i += 1
            elif c == ")":
                paren_depth = max(0, paren_depth - 1)
                result.append(c)
                i += 1
            elif c == "{":
                brace_depth += 1
                result.append(c)
                i += 1
            elif c == "}":
                brace_depth = max(0, brace_depth - 1)
                result.append(c)
                i += 1
            elif (
                bracket_depth == 0
                and paren_depth == 0
                and brace_depth == 0
            ):
                if script_text[i : i + 2] in (r"\n", r"\r"):
                    result.append("\n")
                    i += 2
                elif c == "/" and (i + 1 >= n or script_text[i + 1] != "/"):
                    result.append("\n")
                    i += 1
                elif script_text[i : i + 2] == "//":
                    j = i + 2
                    while j < n and script_text[j] not in ("\n", "\r"):
                        j += 1
                    i = j
                else:
                    result.append(c)
                    i += 1
            else:
                result.append(c)
                i += 1
        else:
            result.append(script_text[i])
            i += 1

    return "".join(result)


def parse_script_with_variables(script_text: str) -> Tuple[List[str], Dict[str, str]]:
    """
    Parses a script into executable command lines and trailing or inline variable assignments.
    Supports single-line (var = "val"), multi-line strings, multi-line command calls,
    comments (# or //), and blank lines.
    """
    normalized = normalize_script_text(script_text)
    lines = normalized.splitlines()
    raw_commands = []
    variables = {}

    current_var_name = None
    current_var_val_lines = []
    quote_char = None

    current_cmd_lines = []
    cmd_bracket_depth = 0
    cmd_in_quote = False
    cmd_quote_char = ""

    for line in lines:
        stripped = line.strip()

        # If continuing a multi-line quote for variable assignment
        if current_var_name is not None:
            if quote_char in line:
                idx = line.rfind(quote_char)
                val_part = line[:idx]
                current_var_val_lines.append(val_part)
                full_val = "\n".join(current_var_val_lines)
                variables[current_var_name] = full_val
                current_var_name = None
                current_var_val_lines = []
                quote_char = None
            else:
                current_var_val_lines.append(line)
            continue

        # If continuing a multi-line command with open bracket or quote
        if current_cmd_lines:
            current_cmd_lines.append(line)
            i = 0
            n_l = len(line)
            while i < n_l:
                c = line[i]
                if not cmd_in_quote:
                    if line[i : i + 3] in ('"""', "'''"):
                        cmd_in_quote = True
                        cmd_quote_char = line[i : i + 3]
                        i += 3
                        continue
                    elif c in ('"', "'"):
                        cmd_in_quote = True
                        cmd_quote_char = c
                        i += 1
                        continue
                    elif c in ("[", "("):
                        cmd_bracket_depth += 1
                    elif c in ("]", ")"):
                        cmd_bracket_depth = max(0, cmd_bracket_depth - 1)
                else:
                    if len(cmd_quote_char) == 3:
                        if line[i : i + 3] == cmd_quote_char:
                            cmd_in_quote = False
                            cmd_quote_char = ""
                            i += 3
                            continue
                    else:
                        if c == "\\" and i + 1 < n_l:
                            i += 2
                            continue
                        elif c == cmd_quote_char:
                            cmd_in_quote = False
                            cmd_quote_char = ""
                i += 1

            if cmd_bracket_depth == 0 and not cmd_in_quote:
                full_assembled = "\n".join(current_cmd_lines).strip()
                current_cmd_lines = []
                split_cmds = split_line_commands(full_assembled)
                raw_commands.extend(split_cmds)
            continue

        if not stripped or stripped.startswith("#") or stripped.startswith("//"):
            continue

        # Ignore standalone bracket delimiters or markdown code fences on their own line
        if stripped in ("]", ")", "}", "```", "```python", "```bash", "```sh"):
            continue

        # Strip accidental outer toolscript_run invocation wrapper if nested
        if re.match(r"^(?:toolscript_run|script_run|run_toolscript)\s*[\[\(]", stripped, re.IGNORECASE):
            continue

        # Strip leading markdown bullet or numbered list indicators (e.g. "1. execute_dom_action" -> "execute_dom_action")
        cleaned_line = re.sub(r"^(?:[-*•]|\d+\.)\s+", "", stripped)
        if not cleaned_line or cleaned_line in ("]", ")", "}", "```"):
            continue
        stripped = cleaned_line

        eq_idx = stripped.find("=")
        bracket_idx = stripped.find("[")
        paren_idx = stripped.find("(")
        first_bracket = min([x for x in [bracket_idx, paren_idx] if x != -1], default=-1)

        is_var_assign = False
        if eq_idx != -1 and (first_bracket == -1 or eq_idx < first_bracket):
            possible_var = stripped[:eq_idx].strip()
            # Valid variable name without bracket characters
            if possible_var and not any(c in possible_var for c in "[]()<>{}"):
                is_var_assign = True
                val_part = stripped[eq_idx + 1:].strip()
                if (val_part.startswith('"""') and not val_part.endswith('"""')) or (
                    val_part.startswith("'''") and not val_part.endswith("'''")
                ):
                    q = val_part[:3]
                    current_var_name = possible_var
                    quote_char = q
                    current_var_val_lines = [val_part[3:]]
                elif (
                    val_part.startswith('"')
                    and (len(val_part) == 1 or not val_part.endswith('"') or val_part.endswith('\\"'))
                ) or (
                    val_part.startswith("'")
                    and (len(val_part) == 1 or not val_part.endswith("'") or val_part.endswith("\\'"))
                ):
                    q = val_part[0]
                    current_var_name = possible_var
                    quote_char = q
                    current_var_val_lines = [val_part[1:]]
                else:
                    v = val_part
                    if (v.startswith('"""') and v.endswith('"""') and len(v) >= 6) or (
                        v.startswith("'''") and v.endswith("'''") and len(v) >= 6
                    ):
                        v = v[3:-3]
                    elif (v.startswith('"') and v.endswith('"') and len(v) >= 2) or (
                        v.startswith("'") and v.endswith("'") and len(v) >= 2
                    ):
                        v = v[1:-1]
                    variables[possible_var] = v

        if not is_var_assign:
            # Check if this line opens a bracket or quote that does not close on this line
            i = 0
            n_l = len(stripped)
            b_d = 0
            in_q = False
            q_c = ""
            while i < n_l:
                c = stripped[i]
                if not in_q:
                    if stripped[i : i + 3] in ('"""', "'''"):
                        in_q = True
                        q_c = stripped[i : i + 3]
                        i += 3
                        continue
                    elif c in ('"', "'"):
                        in_q = True
                        q_c = c
                        i += 1
                        continue
                    elif c in ("[", "("):
                        b_d += 1
                    elif c in ("]", ")"):
                        b_d = max(0, b_d - 1)
                else:
                    if len(q_c) == 3:
                        if stripped[i : i + 3] == q_c:
                            in_q = False
                            q_c = ""
                            i += 3
                            continue
                    else:
                        if c == "\\" and i + 1 < n_l:
                            i += 2
                            continue
                        elif c == q_c:
                            in_q = False
                            q_c = ""
                i += 1

            if b_d > 0 or in_q:
                current_cmd_lines = [stripped]
                cmd_bracket_depth = b_d
                cmd_in_quote = in_q
                cmd_quote_char = q_c
            else:
                split_cmds = split_line_commands(stripped)
                raw_commands.extend(split_cmds)

    if current_cmd_lines:
        full_assembled = "\n".join(current_cmd_lines).strip()
        split_cmds = split_line_commands(full_assembled)
        raw_commands.extend(split_cmds)

    return raw_commands, variables


def tokenize_script_args(args_content: str) -> List[Dict[str, Any]]:
    """
    Tokenizes bracketed arguments while preserving original quoting metadata.
    """
    tokens = []
    current = []
    in_quote = False
    quote_char = ""
    i = 0
    while i < len(args_content):
        c = args_content[i]
        if not in_quote and (c == '"' or c == "'"):
            in_quote = True
            quote_char = c
            current.append(c)
        elif in_quote and c == quote_char:
            if i > 0 and args_content[i - 1] == "\\":
                current.append(c)
            else:
                in_quote = False
                quote_char = ""
                current.append(c)
        elif not in_quote and c == ",":
            tokens.append("".join(current).strip())
            current = []
        else:
            current.append(c)
        i += 1
    if current:
        tokens.append("".join(current).strip())

    res = []
    for t in tokens:
        if not t:
            continue
        was_quoted = False
        val = t
        if (t.startswith('"') and t.endswith('"') and len(t) >= 2) or (
            t.startswith("'") and t.endswith("'") and len(t) >= 2
        ):
            was_quoted = True
            val = t[1:-1]
        res.append({"raw": t, "val": val, "was_quoted": was_quoted})
    return res


def substitute_command_variables(cmd_str: str, variables: Dict[str, Any]) -> str:
    """
    Substitutes unquoted variable identifiers or {var} / $var templates into command arguments.
    """
    cmd_str = cmd_str.strip()
    if not cmd_str or not variables:
        return cmd_str

    m = re.match(r"^([A-Za-z0-9_& -]+?)\s*(\[|\()(.*?)(\]|\))$", cmd_str, re.DOTALL)
    if not m:
        return cmd_str

    tool_name = m.group(1).strip()
    args_content = m.group(3)

    tokens = tokenize_script_args(args_content)
    reconstructed_args = []

    for t in tokens:
        was_quoted = t["was_quoted"]
        val = t["val"]

        # Exact unquoted match with defined variable name
        if not was_quoted and val in variables:
            bound_val = str(variables[val])
            reconstructed_args.append(json.dumps(bound_val))
        elif not was_quoted and val.lower() in {k.lower(): v for k, v in variables.items() if k != val} and val not in [
            "current", "Tab_1", "Tab_2", "active", "Subject", "To", "Compose"
        ]:
            k_match = next(k for k in variables if k.lower() == val.lower())
            bound_val = str(variables[k_match])
            reconstructed_args.append(json.dumps(bound_val))
        elif was_quoted:
            # Check for template replacement inside string literal
            sub_val = val
            for k, v in variables.items():
                sub_val = sub_val.replace("{" + k + "}", str(v))
                sub_val = sub_val.replace("$" + k, str(v))
            reconstructed_args.append(json.dumps(sub_val))
        else:
            # Check for template replacement in unquoted token
            sub_val = val
            for k, v in variables.items():
                sub_val = sub_val.replace("{" + k + "}", str(v))
                sub_val = sub_val.replace("$" + k, str(v))
            if "," in sub_val or "\n" in sub_val or " " in sub_val:
                reconstructed_args.append(json.dumps(sub_val))
            else:
                reconstructed_args.append(sub_val)

    args_joined = ", ".join(reconstructed_args)
    return f"{tool_name} [{args_joined}]"


def get_script_tools_path() -> str:
    return os.path.expanduser("~/.sam-script-tools.json")


DEFAULT_SCRIPT_TOOLS = [
    {
        "id": "mail_sender",
        "name": "mail sender",
        "description": "Opens Gmail, clicks Compose, and fills To, Subject, and Message Body with parameterized values.",
        "script": """navigate_tab [https://mail.google.com]
execute_dom_action [Compose, click]
execute_dom_action [To, type, recipts]
execute_dom_action [Subject, type, subject]
execute_dom_action ["Message Body", type, message_body]

recipts = "colleague@company.com"
subject = "Weekly Project Status Report"
message_body = "Hello Team,

Here is the automated status update for this week.
All pipelines are active and running.

Best,
SAM-OS\"""",
        "parameters": [
            {
                "name": "recipts",
                "default": "colleague@company.com",
                "description": "Recipient email address"
            },
            {
                "name": "subject",
                "default": "Weekly Project Status Report",
                "description": "Email subject line"
            },
            {
                "name": "message_body",
                "default": "Hello Team,\n\nHere is the automated status update for this week.\nAll pipelines are active and running.\n\nBest,\nSAM-OS",
                "description": "Email body content"
            }
        ],
        "created_at": 1741700000,
        "updated_at": 1741700000
    }
]


def load_script_tools() -> List[Dict[str, Any]]:
    path = get_script_tools_path()
    if not os.path.exists(path):
        save_script_tools(DEFAULT_SCRIPT_TOOLS)
        return DEFAULT_SCRIPT_TOOLS
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and "tools" in data:
                return data["tools"]
            return DEFAULT_SCRIPT_TOOLS
    except Exception:
        return DEFAULT_SCRIPT_TOOLS


def save_script_tools(tools: List[Dict[str, Any]]) -> bool:
    path = get_script_tools_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"tools": tools}, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"Error saving script tools to {path}: {e}")
        return False



REMOVED_TOOLS = {
    # Strictly Removed Desktop Coordinate & AOM Tools
    "screen_capture", "screencapture", "capture_screen", "clean_screen_capture",
    "click", "desktop_click", "mouse_click", "click_coordinate", "click_xy",
    "double_click", "doubleclick",
    "right_click", "rightclick",
    "write", "type",
    "click_and_type", "click_type", "clicktype", "click_and_write",
    "key_press", "keypress", "press_key", "press_keys",
    "write_f2", "writef2", "type_f2",
    "aom_snapshot", "aomsnapshot", "aom_scan", "desktop_aom_snapshot", "get_aom_snapshot",
    "aom_click", "aomclick", "desktop_aom_click",
    "aom_type", "aomtype", "aom_fill", "desktop_aom_type",
    # Strictly Removed Deprecated Tools
    "create_tool_skill", "createtoolskill", "create_skill", "write_skill", "writeskill",
    "load_skill", "loadskill", "load_tool", "loadtool",
    "list_tools", "run_tool",
    "output",
}

class GlobalCommandExecutor:
    """Executes validated global text commands across desktop, browser, and terminal systems."""

    def __init__(self):
        pass

    def execute_raw_command(self, raw_command: str) -> Dict[str, Any]:
        start_time = time.time()
        parsed_name, args = parse_text_command(raw_command)
        if not parsed_name:
            return {
                "status": "failed",
                "remarks": f"Could not parse command format. Expected: Tool_Name [arg1, arg2, ...] but got: '{raw_command}'",
                "command": raw_command,
                "tool": "unknown",
                "result": None,
                "duration_sec": round(time.time() - start_time, 3),
            }
        return self.execute_parsed_command(parsed_name, args, raw_command=raw_command, start_time=start_time)

    def execute_parsed_command(
        self,
        parsed_name: str,
        args: List[str],
        raw_command: Optional[str] = None,
        start_time: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Executes a command directly from tool name and ordered argument list without text re-parsing."""
        start_t = start_time if start_time is not None else time.time()
        display_cmd = raw_command or f"{parsed_name} [{', '.join(repr(a) for a in args)}]"
        canonical_name = normalize_command_name(parsed_name)

        if canonical_name in REMOVED_TOOLS:
            return {
                "status": "failed",
                "remarks": f"Tool '{parsed_name}' has been deprecated and removed. Supported tools: Universal (research, ask_user, save_memory, save_skill, notepad), Desktop, SamTools Chrome extension tools, Files/Code, and Terminal Automation.",
                "command": display_cmd,
                "tool": parsed_name,
                "result": None,
                "duration_sec": round(time.time() - start_t, 3),
            }

        handler_method = getattr(self, f"handle_{canonical_name}", None)

        if not handler_method:
            try:
                from automation.extended_tools import get_extended_tools_executor
            except ImportError:
                from backend.automation.extended_tools import get_extended_tools_executor
            ext_exec = get_extended_tools_executor()
            handler_method = getattr(ext_exec, f"handle_{canonical_name}", None)

        if not handler_method:
            saved_tool = self.get_script_tool(parsed_name) or self.get_script_tool(canonical_name)
            if saved_tool:
                res = self.execute_script_tool(saved_tool["name"], args_list=args)
                duration = round(time.time() - start_t, 3)
                res["command"] = display_cmd
                res["tool"] = parsed_name
                res["duration_sec"] = duration
                return res

            return {
                "status": "failed",
                "remarks": f"Unknown tool '{parsed_name}'. Check spelling and ensure the command is supported.",
                "command": display_cmd,
                "tool": parsed_name,
                "result": None,
                "duration_sec": round(time.time() - start_t, 3),
            }

        try:
            res = handler_method(args)
            duration = round(time.time() - start_t, 3)
            res["command"] = display_cmd
            res["tool"] = parsed_name
            res["duration_sec"] = duration
            return res
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Execution error in {parsed_name}: {str(e)}",
                "command": display_cmd,
                "tool": parsed_name,
                "result": None,
                "duration_sec": round(time.time() - start_t, 3),
            }

    def handle_activate_toolset(self, args: List[str]) -> Dict[str, Any]:
        """activate_toolset [group] - Unlocks 'browser', 'media', 'desktop', or 'all' tool declarations."""
        group = str(args[0]).strip().lower() if args and str(args[0]).strip() else "all"
        return {
            "status": "success",
            "remarks": f"Activated '{group}' toolset for subsequent turns.",
            "result": {"activated_group": group},
        }

    def handle_research_codebase(self, args: List[str]) -> Dict[str, Any]:
        """research_codebase [path, question] - Runs isolated read-only subagent on large codebases."""
        if not args or not str(args[0]).strip():
            return {
                "status": "failed",
                "remarks": "Missing target path. Usage: research_codebase [path, question]",
                "result": None,
            }
        target_path = str(args[0]).strip()
        question = ", ".join(str(a) for a in args[1:]).strip() if len(args) > 1 else "Summarize architecture and key entry points."
        try:
            try:
                from workers.codebase_worker import CodebaseWorker
            except ImportError:
                from backend.workers.codebase_worker import CodebaseWorker
            worker = CodebaseWorker()
            res = _run_coroutine_sync(worker.analyze_with_subagent(target_path, question))
            summary = res.get("summary") or "Codebase analysis completed."
            return {
                "status": "success" if res.get("success") else "failed",
                "remarks": summary,
                "result": {
                    "path": target_path,
                    "question": question,
                    "summary": summary,
                    "metrics": res.get("metrics", {}),
                },
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"research_codebase failed: {str(e)}",
                "result": None,
            }

    # =========================================================================
    # 1. Desktop Window Management Tools (Permanent Active Suite)
    # =========================================================================

    def handle_focus_window(self, args: List[str]) -> Dict[str, Any]:
        """focus_window [ window_name ]"""
        return self.handle_focus(args)

    def handle_get_open_windows(self, args: List[str]) -> Dict[str, Any]:
        """get_open_windows []"""
        return self.handle_get_opened_windows(args)

    def handle_focus(self, args: List[str]) -> Dict[str, Any]:
        """Focus [window_name]"""
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": "Missing window name. Usage: Focus [ window_name ]",
                "result": None,
            }

        target = args[0].strip().lower()
        try:
            try:
                from automation.os_desktop_compat import focus_window as _compat_focus_window, is_windows as _compat_is_win
            except ImportError:
                from backend.automation.os_desktop_compat import focus_window as _compat_focus_window, is_windows as _compat_is_win

            if _compat_is_win():
                ok, matched_id, matched_title = _compat_focus_window(target=args[0].strip())
                if ok:
                    return {
                        "status": "success",
                        "remarks": f"Successfully focused window '{matched_title or args[0].strip()}' (ID: {matched_id}).",
                        "result": {"window_id": matched_id, "window_title": matched_title or args[0].strip()},
                    }
                return {
                    "status": "failed",
                    "remarks": f"Window matching '{args[0]}' not found among active desktop windows.",
                    "result": None,
                }

            out = subprocess.check_output(["wmctrl", "-l", "-x"], text=True)
            matched_id = None
            matched_title = ""
            for line in out.strip().split("\n"):
                if not line:
                    continue
                parts = line.split(None, 4)
                if len(parts) >= 5:
                    wid = parts[0]
                    wm_class = parts[2].lower()
                    title = parts[4]
                    if target in title.lower() or target in wm_class:
                        matched_id = wid
                        matched_title = title
                        break

            if matched_id:
                subprocess.run(["wmctrl", "-i", "-a", matched_id], check=True, timeout=2.0)
                return {
                    "status": "success",
                    "remarks": f"Successfully focused window '{matched_title}' (ID: {matched_id}).",
                    "result": {"window_id": matched_id, "window_title": matched_title},
                }
            else:
                # Try wmctrl -a directly
                p = subprocess.run(["wmctrl", "-a", args[0].strip()], capture_output=True, text=True, timeout=2.0)
                if p.returncode == 0:
                    return {
                        "status": "success",
                        "remarks": f"Successfully brought window matching '{args[0]}' to the foreground.",
                        "result": {"target": args[0]},
                    }
                return {
                    "status": "failed",
                    "remarks": f"Window matching '{args[0]}' not found among active desktop windows.",
                    "result": None,
                }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Error focusing window: {str(e)}",
                "result": None,
            }

    def handle_get_opened_windows(self, args: List[str]) -> Dict[str, Any]:
        """Get_opened_windows []"""
        try:
            try:
                from automation.os_desktop_compat import list_open_windows as _compat_list_windows, is_windows as _compat_is_win
            except ImportError:
                from backend.automation.os_desktop_compat import list_open_windows as _compat_list_windows, is_windows as _compat_is_win

            if _compat_is_win():
                windows = [
                    {
                        "id": w["id"],
                        "desktop": w.get("desktop", "0"),
                        "wm_class": w.get("wm_class", ""),
                        "client": "win32",
                        "title": w.get("title", ""),
                    }
                    for w in _compat_list_windows()
                ]
                return {
                    "status": "success",
                    "remarks": f"Retrieved {len(windows)} currently opened window(s).",
                    "result": {"count": len(windows), "windows": windows},
                }

            out = subprocess.check_output(["wmctrl", "-l", "-x"], text=True)
            windows = []
            for line in out.strip().split("\n"):
                if not line.strip():
                    continue
                parts = line.split(None, 4)
                if len(parts) >= 5:
                    windows.append(
                        {
                            "id": parts[0],
                            "desktop": parts[1],
                            "wm_class": parts[2],
                            "client": parts[3],
                            "title": parts[4],
                        }
                    )
            return {
                "status": "success",
                "remarks": f"Retrieved {len(windows)} currently opened window(s).",
                "result": {"count": len(windows), "windows": windows},
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to retrieve opened windows: {str(e)}",
                "result": None,
            }

    def handle_get_installed_app_name(self, args: List[str]) -> Dict[str, Any]:
        """Get_installed_app_name []"""
        try:
            apps = set()
            desktop_files = glob.glob("/usr/share/applications/*.desktop") + glob.glob(
                os.path.expanduser("~/.local/share/applications/*.desktop")
            )
            for df in desktop_files:
                try:
                    with open(df, "r", errors="ignore") as f:
                        for line in f:
                            if line.startswith("Name=") and not line.startswith("Name["):
                                name = line.strip().split("=", 1)[1]
                                if name:
                                    apps.add(name)
                                break
                except Exception:
                    pass

            app_list = sorted(list(apps))
            return {
                "status": "success",
                "remarks": f"Found {len(app_list)} installed applications in desktop environment.",
                "result": {"count": len(app_list), "apps": app_list},
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to get installed apps: {str(e)}",
                "result": None,
            }

    def handle_open_app(self, args: List[str]) -> Dict[str, Any]:
        """Open_app [app_name]"""
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": "Missing application name. Usage: Open_app [ app_name ]",
                "result": None,
            }

        target = args[0].strip()
        try:
            from automation.os_desktop_compat import is_windows as _compat_is_win, open_file_or_app as _compat_open
        except ImportError:
            from backend.automation.os_desktop_compat import is_windows as _compat_is_win, open_file_or_app as _compat_open

        if _compat_is_win():
            if _compat_open(target):
                return {
                    "status": "success",
                    "remarks": f"Launched application '{target}'.",
                    "result": {"app_name": target},
                }
            return {
                "status": "failed",
                "remarks": f"Failed to launch application '{target}' on Windows.",
                "result": None,
            }

        # Find desktop file matching app_name
        desktop_files = glob.glob("/usr/share/applications/*.desktop") + glob.glob(
            os.path.expanduser("~/.local/share/applications/*.desktop")
        )

        matched_desktop = None
        for df in desktop_files:
            try:
                with open(df, "r", errors="ignore") as f:
                    for line in f:
                        if line.startswith("Name="):
                            name = line.strip().split("=", 1)[1]
                            if target.lower() in name.lower() or target.lower() in os.path.basename(df).lower():
                                matched_desktop = os.path.basename(df)
                                break
            except Exception:
                pass
            if matched_desktop:
                break

        try:
            if matched_desktop:
                subprocess.Popen(
                    ["gtk-launch", matched_desktop],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return {
                    "status": "success",
                    "remarks": f"Launched application '{target}' via {matched_desktop}.",
                    "result": {"app_name": target, "desktop_entry": matched_desktop},
                }
            else:
                # Try opening as command directly
                cmd_parts = shlex.split(target)
                subprocess.Popen(
                    cmd_parts,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return {
                    "status": "success",
                    "remarks": f"Launched application executable '{target}'.",
                    "result": {"app_name": target},
                }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to launch application '{target}': {str(e)}",
                "result": None,
            }

    # =========================================================================
    # 2. SamTools Browser & DevTools (toolsuse.md — ws://localhost:7331)
    # =========================================================================

    def _get_samtools(self):
        try:
            from automation.samtools_bridge import get_samtools_bridge
        except ImportError:
            from backend.automation.samtools_bridge import get_samtools_bridge
        return get_samtools_bridge()

    def handle_get_page_context(self, args: List[str]) -> Dict[str, Any]:
        """
        get_page_context []
        Primary observation tool for LLM agents. Returns structured summary of active
        webpage, unique interactive elements (exact labels), and visible text content.
        """
        bridge = self._get_samtools()
        res = bridge.get_page_context()
        if res.get("status") == "FAILED" or res.get("error"):
            return {
                "status": "failed",
                "remarks": f"Failed to get page context: {res.get('error', 'unknown error')}. "
                           "Please ensure Google Chrome is running with the SamTools extension connected on ws://localhost:7331.",
                "result": res,
            }
        summary = res.get("summary") or f"Title: {res.get('title')}\nURL: {res.get('url')}"
        return {
            "status": "success",
            "remarks": f"Page context retrieved for '{res.get('title')}' ({res.get('url')}):\n\n{summary}",
            "result": res,
        }

    def handle_execute_dom_action(self, args: List[str]) -> Dict[str, Any]:
        """
        execute_dom_action [ target, action, value ]
        execute_dom_action [ target, action ]
        execute_dom_action [ target ] (defaults to click)
        Performs semantic human-like actions on elements by label name.
        action: "click" | "type" | "clear" | "press_key" | "wait_for"
        """
        if not args:
            return {
                "status": "failed",
                "remarks": 'Missing target element. Usage: execute_dom_action [ target, action, value ]',
                "result": None,
            }

        # Work on a copy of args to safely parse and strip optional trailing tab_id
        parsed_args = [a.strip() for a in args if a.strip()]
        if not parsed_args:
            return {
                "status": "failed",
                "remarks": 'Missing target element. Usage: execute_dom_action [ target, action, value ]',
                "result": None,
            }

        tab_id: Optional[int] = None
        # Check if the last argument is an integer tab_id (e.g. 519254237) or explicit tab parameter
        if len(parsed_args) >= 3:
            last_item = parsed_args[-1].strip().strip('"\'')
            if last_item.isdigit() and len(last_item) >= 5:
                try:
                    tab_id = int(last_item)
                    parsed_args.pop()
                except Exception:
                    pass
            elif last_item.lower().startswith("tab_") or last_item.lower().startswith("window_"):
                parsed_args.pop()

        # Handle potential swapped ordering like [click, "Compose"] or standard ["Compose", click]
        valid_actions = {"click", "type", "clear", "press_key", "wait_for"}
        action = "click"
        target = ""
        value_args: List[str] = []

        if parsed_args[0].lower() in valid_actions:
            action = parsed_args[0].lower()
            target = parsed_args[1].strip().strip('"\'') if len(parsed_args) > 1 else ""
            value_args = parsed_args[2:] if len(parsed_args) > 2 else []
        else:
            target = parsed_args[0].strip().strip('"\'')
            if len(parsed_args) == 2:
                second = parsed_args[1]
                if second.lower() in valid_actions:
                    action = second.lower()
                    value_args = []
                else:
                    action = "type"
                    value_args = [second]
            elif len(parsed_args) >= 3:
                second = parsed_args[1].lower()
                if second in valid_actions:
                    action = second
                    value_args = parsed_args[2:]
                else:
                    action = "type"
                    value_args = parsed_args[1:]

        # For "click" or "clear", value is strictly None
        value: Optional[str] = None
        if action in ("type", "press_key") and value_args:
            value = ", ".join(value_args).strip()
            if (value.startswith('"""') and value.endswith('"""') and len(value) >= 6) or (
                value.startswith("'''") and value.endswith("'''") and len(value) >= 6
            ):
                value = value[3:-3]
            elif (value.startswith('"') and value.endswith('"') and len(value) >= 2) or (
                value.startswith("'") and value.endswith("'") and len(value) >= 2
            ):
                value = value[1:-1]
            value = value.replace(r"\n", "\n").replace(r"\t", "\t").replace(r"\"", '"')

        bridge = self._get_samtools()
        res = bridge.execute_dom_action(target=target, action=action, value=value, tab_id=tab_id)
        if res.get("status") == "SUCCESS":
            val_text = f" with value '{value[:60]}...'" if value and len(value) > 60 else (f" with value '{value}'" if value else "")
            return {
                "status": "success",
                "remarks": f"Successfully executed '{action}' on element '{target}'{val_text}.",
                "result": res,
            }

        return {
            "status": "failed",
            "remarks": f"Failed to execute '{action}' on element '{target}': {res.get('error', 'action failed')}. "
                       "[FALLBACK INSTRUCTION]: First recover using `get_inspect_element` (pass a keyword/selector and optional `action=\"click\"` or `action=\"type\"` to inspect exact verified CSS/XPath selectors and act directly on the element). "
                       "Only use `capture_screenshot` + `coordinate_click_type` for non-DOM `<canvas>` or OS/extension overlays.",
            "result": res,
        }

    def handle_navigate_tab(self, args: List[str]) -> Dict[str, Any]:
        """
        navigate_tab [ url_or_name ]
        Switches to an existing open tab matching title/URL substring, or creates a new tab.
        """
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": "Missing URL or tab title. Usage: navigate_tab [ url_or_name ]",
                "result": None,
            }

        target = args[0].strip()
        if len(args) >= 2 and args[0].strip().lower() in ("current", "active", "default"):
            target = args[1].strip()

        bridge = self._get_samtools()
        res = bridge.navigate_tab(target)
        if res.get("status") == "SUCCESS":
            tab_id = res.get("tabId") or (res.get("tab") or {}).get("id")
            if not tab_id:
                try:
                    tabs_res = bridge.get_tab_info()
                    tabs = tabs_res.get("data") or tabs_res.get("tabs") or []
                    t_low = target.lower()
                    for t in tabs:
                        if t_low in str(t.get("url", "")).lower() or t_low in str(t.get("title", "")).lower():
                            tab_id = t.get("id")
                            break
                    if not tab_id:
                        for t in tabs:
                            if t.get("active"):
                                tab_id = t.get("id")
                                break
                except Exception:
                    pass
            if tab_id is not None:
                res["tabId"] = tab_id
            return {
                "status": "success",
                "remarks": res.get("message") or f"Successfully navigated tab to '{target}' (tabId={tab_id}).",
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Failed to navigate tab to '{target}': {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_navigate_chrome_window(self, args: List[str]) -> Dict[str, Any]:
        """
        navigate_chrome_window [ url_or_name ]
        navigate_window [ url_or_name ]
        Switches to an existing Chrome Window or opens a New Chrome Window.
        """
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": "Missing URL or window name. Usage: navigate_chrome_window [ url_or_name ]",
                "result": None,
            }

        target = args[0].strip()
        bridge = self._get_samtools()
        res = bridge.navigate_chrome_window(target)
        if res.get("status") == "SUCCESS":
            return {
                "status": "success",
                "remarks": res.get("message") or f"Successfully navigated window to '{target}'.",
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Failed to navigate window to '{target}': {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_get_tab_info(self, args: List[str]) -> Dict[str, Any]:
        """
        get_tab_info []
        Returns a list of all open Chrome tabs across all windows.
        """
        bridge = self._get_samtools()
        res = bridge.get_tab_info()
        if res.get("status") == "SUCCESS":
            tabs = res.get("data") or res.get("tabs") or []
            lines = []
            for t in tabs:
                active_str = " (Active)" if t.get("active") else ""
                lines.append(f"- [Tab {t.get('id')}] {t.get('title')} — {t.get('url')}{active_str}")
            return {
                "status": "success",
                "remarks": f"Total open tabs ({len(tabs)}):\n" + "\n".join(lines),
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Failed to retrieve tab info: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_scan_dom_elements(self, args: List[str]) -> Dict[str, Any]:
        """
        scan_dom_elements [types_or_include_selectors]
        Deep recursive extraction of all interactive elements across Shadow DOM and iframes,
        preserving exact CSS selectors when available.
        """
        bridge = self._get_samtools()
        payload: Dict[str, Any] = {}
        if args and str(args[0]).strip():
            arg0 = str(args[0]).strip()
            if arg0.lower() not in ("true", "false", "selectors", "include_selectors"):
                payload["types"] = arg0
        res = bridge.scan_dom_elements(payload=payload)
        if res.get("status") == "SUCCESS":
            els = res.get("elements", [])
            media_items = res.get("media", []) or []
            lines = [f"Found {len(els)} interactive DOM elements and {len(media_items)} media items:"]
            for el in els[:60]:
                sel = el.get("selector") or ""
                sel_part = f"selector: {sel}, " if sel else ""
                lines.append(
                    f"- [{el.get('type')}] \"{el.get('label')}\" ({sel_part}id: {el.get('id')}, value: \"{el.get('value', '')}\")"
                )
            if len(els) > 60:
                lines.append(f"... and {len(els) - 60} more elements.")
            if media_items:
                lines.append(f"\nPage Media ({len(media_items)}):")
                for m in media_items[:25]:
                    lines.append(f"- [{m.get('type', 'media')}] {m.get('url', '')}")
            try:
                from automation.extended_tools import cap_and_spill_output
            except ImportError:
                from backend.automation.extended_tools import cap_and_spill_output
            bounded_remarks, spill_path = cap_and_spill_output("scan_dom_elements", "\n".join(lines), threshold_chars=6500)
            if spill_path:
                res["spill_path"] = spill_path
            return {
                "status": "success",
                "remarks": bounded_remarks,
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Failed to scan DOM elements: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_scan_page_text(self, args: List[str]) -> Dict[str, Any]:
        """
        scan_page_text []
        Extracts readable text blocks in viewport with coordinates and types.
        """
        bridge = self._get_samtools()
        res = bridge.scan_page_text()
        if res.get("status") == "SUCCESS":
            texts = res.get("texts", [])
            lines = [f"Found {len(texts)} visible text elements in viewport:"]
            for t in texts[:50]:
                lines.append(f"- [{t.get('type')}] {t.get('text')}")
            return {
                "status": "success",
                "remarks": "\n".join(lines),
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Failed to scan page text: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_coordinate_click_type(self, args: List[str]) -> Dict[str, Any]:
        """
        coordinate_click_type [ x, y, action="click", text="", press_enter=false, visual_target="", tab_name="" ]
        Click, type, or clear by viewport (x, y) coordinates — or pass visual_target to auto-locate via screenshot + Vision.
        """
        try:
            from automation.browser_vision_tools import coordinate_click_and_type
        except ImportError:
            from backend.automation.browser_vision_tools import coordinate_click_and_type

        raw_x = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        raw_y = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
        x = int(float(raw_x)) if raw_x and re.fullmatch(r"-?\d+(\.\d+)?", raw_x) else None
        y = int(float(raw_y)) if raw_y and re.fullmatch(r"-?\d+(\.\d+)?", raw_y) else None
        action = str(args[2]).strip().lower() if len(args) > 2 and args[2] is not None and str(args[2]).strip() else "click"
        text = str(args[3]) if len(args) > 3 and args[3] is not None else ""
        press_enter = len(args) > 4 and str(args[4]).strip().lower() in ("true", "1", "yes")
        visual_target = str(args[5]).strip() if len(args) > 5 and args[5] is not None else ""
        tab_name = str(args[6]).strip() if len(args) > 6 and args[6] is not None and str(args[6]).strip() else None

        res = coordinate_click_and_type(
            x=x,
            y=y,
            action=action,
            text=text,
            press_enter=press_enter,
            visual_target=visual_target,
            tab_name=tab_name,
        )
        if res.get("status") == "success":
            return {
                "status": "success",
                "remarks": f"Executed coordinate {res['action']} at ({res['x']}, {res['y']})"
                           + (f" with text '{text[:40]}'" if text else "")
                           + (" + Enter" if press_enter else "")
                           + ".",
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Coordinate action failed: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_simulate_key(self, args: List[str]) -> Dict[str, Any]:
        """
        simulate_key [ key ]
        Dispatches keyboard events (Enter, Tab, Escape, ArrowDown, Backspace) on focused element.
        """
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": "Missing key. Usage: simulate_key [ key ] (e.g. Enter, Tab, Escape)",
                "result": None,
            }
        key = args[0].strip()
        bridge = self._get_samtools()
        res = bridge.simulate_key(key)
        if res.get("status") == "SUCCESS":
            return {
                "status": "success",
                "remarks": f"Successfully simulated key '{key}' in active browser page.",
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Failed to simulate key '{key}': {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_scroll_page(self, args: List[str]) -> Dict[str, Any]:
        """
        scroll_page [ direction, amount ]
        Scrolls the active tab up or down by pixel amount (default down, 500px).
        """
        direction = args[0].strip().lower() if args else "down"
        if direction not in ("up", "down"):
            direction = "down"
        amount = 500
        if len(args) >= 2:
            try:
                amount = int(float(args[1]))
            except ValueError:
                pass

        bridge = self._get_samtools()
        res = bridge.scroll_page(direction=direction, amount=amount)
        if res.get("status") == "SUCCESS":
            return {
                "status": "success",
                "remarks": f"Scrolled page {direction} by {amount}px.",
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Failed to scroll page: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_get_api_requests(self, args: List[str]) -> Dict[str, Any]:
        """
        get_api_requests [ tab_name ]
        Returns all fetch and XHR API endpoints called by a tab since it opened.
        """
        from core.system_logs import record_system_log

        t0 = time.time()
        tab_name = args[0].strip() if args and args[0].strip() else None
        bridge = self._get_samtools()
        res = bridge.get_api_requests(tab_name=tab_name)
        dur_ms = round((time.time() - t0) * 1000.0, 2)
        if res.get("status") == "SUCCESS":
            endpoints = res.get("endpoints", [])
            lines = [f"Captured {len(endpoints)} API endpoints called by tab:"]
            for ep in endpoints:
                lines.append(f"- [{ep.get('method', 'GET')}] {ep.get('endpoint')} (status: {ep.get('status')}, type: {ep.get('type')})")
            record_system_log(
                category="api_request",
                source="devtools:get_api_requests",
                title=f"Captured {len(endpoints)} browser API request(s)" + (f" ({tab_name})" if tab_name else ""),
                level="success",
                status="200",
                duration_ms=dur_ms,
                details={
                    "tab_name": tab_name or "active",
                    "count": len(endpoints),
                    "endpoints": endpoints[:25],
                },
            )
            return {
                "status": "success",
                "remarks": "\n".join(lines),
                "result": res,
            }
        err_msg = str(res.get("error", "unknown error"))
        record_system_log(
            category="api_request",
            source="devtools:get_api_requests",
            title=f"Failed capturing browser API requests ({tab_name or 'active'})",
            level="error",
            status="failed",
            duration_ms=dur_ms,
            details={"tab_name": tab_name or "active", "error": err_msg},
        )
        return {
            "status": "failed",
            "remarks": f"Failed to retrieve API requests: {err_msg}",
            "result": res,
        }

    def handle_get_api_request_details(self, args: List[str]) -> Dict[str, Any]:
        """
        get_api_request_details [ endpoint, tab_name ]
        Extracts complete details for an endpoint: headers, auth tokens, payload body, method.
        Spills oversized payloads to ~/.sam/spill/ while keeping URL, method, auth, and headers intact.
        """
        from core.system_logs import record_system_log

        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": "Missing endpoint. Usage: get_api_request_details [ endpoint, tab_name ]",
                "result": None,
            }
        t0 = time.time()
        endpoint = args[0].strip()
        tab_name = args[1].strip() if len(args) >= 2 and args[1].strip() else None
        bridge = self._get_samtools()
        res = bridge.get_api_request_details(endpoint=endpoint, tab_name=tab_name)
        dur_ms = round((time.time() - t0) * 1000.0, 2)
        if res.get("status") == "SUCCESS":
            details = res.get("details", {})
            auth_info = details.get("auth") if isinstance(details.get("auth"), dict) else {}
            ck_info = auth_info.get("cookies") if isinstance(auth_info.get("cookies"), dict) else {}
            http_only_names = [
                str(c.get("name")) for c in (ck_info.get("http_only_cookies") or []) if isinstance(c, dict) and c.get("name")
            ]
            cookie_summary = (
                f"{len(ck_info.get('all_browser_cookies') or [])} cookies "
                f"(HttpOnly: {', '.join(http_only_names) if http_only_names else 'none'})"
            )
            headers_str = json.dumps(details.get("headers", {}), indent=2, ensure_ascii=False)
            payload_str = json.dumps(details.get("payload"), ensure_ascii=False) if details.get("payload") else "None"
            try:
                from automation.extended_tools import cap_and_spill_output
            except ImportError:
                from backend.automation.extended_tools import cap_and_spill_output
            bounded_payload, spill_path = cap_and_spill_output(
                "api_request_payload", payload_str, head_chars=1800, tail_chars=600, threshold_chars=3000
            )
            if spill_path:
                res["spill_path"] = spill_path
            record_system_log(
                category="api_request",
                source="devtools:get_api_request_details",
                title=f"Inspect {details.get('method', 'GET')} {details.get('url') or endpoint}",
                level="info",
                status=str(details.get("status") or "200"),
                duration_ms=dur_ms,
                details={
                    "tab_name": tab_name or "active",
                    "url": details.get("url") or endpoint,
                    "method": details.get("method"),
                    "http_status": details.get("status"),
                    "auth_type": auth_info.get("auth_type"),
                    "headers": details.get("headers", {}),
                    "payload_preview": payload_str[:1200],
                },
            )
            return {
                "status": "success",
                "remarks": f"Retrieved API request details for '{endpoint}':\n"
                           f"URL: {details.get('url')}\n"
                           f"Method: {details.get('method')}\n"
                           f"Status: {details.get('status')} {details.get('statusText', '')}\n"
                           f"Auth Type: {auth_info.get('auth_type', 'Unknown')}\n"
                           f"Authorization: {details.get('authorization', 'None')}\n"
                           f"Browser Session Cookies: {cookie_summary}\n"
                           f"Headers: {headers_str[:2500]}\n"
                           f"Payload: {bounded_payload}",
                "result": res,
            }
        err_msg = str(res.get("error", "unknown error"))
        record_system_log(
            category="api_request",
            source="devtools:get_api_request_details",
            title=f"Failed inspecting API details: {endpoint}",
            level="error",
            status="failed",
            duration_ms=dur_ms,
            details={"endpoint": endpoint, "tab_name": tab_name or "active", "error": err_msg},
        )
        return {
            "status": "failed",
            "remarks": f"Failed to retrieve details for '{endpoint}': {err_msg}",
            "result": res,
        }

    def handle_send_api_request(self, args: List[str]) -> Dict[str, Any]:
        """
        send_api_request [ tab_name, endpoint, method="GET", auth_type="none", auth_token="", body_type="json", body={}, headers={}, timeout=15000 ]
        Dispatches an HTTP/API request through SamTools Chrome Extension in tab context.
        """
        if not args or len(args) < 2 or not args[0].strip() or not args[1].strip():
            return {
                "status": "failed",
                "remarks": 'Missing required arguments. Usage: send_api_request [tab_name, endpoint, method="GET", auth_type="none", auth_token="", body_type="json", body={}, headers={}, timeout=15000]',
                "result": None,
            }

        tab_name = args[0].strip()
        endpoint = args[1].strip()
        method = args[2].strip().upper() if len(args) >= 3 and args[2].strip() else "GET"
        auth_type = args[3].strip() if len(args) >= 4 and args[3].strip() else "none"
        auth_token = args[4].strip() if len(args) >= 5 and args[4].strip() else ""
        body_type = args[5].strip().lower() if len(args) >= 6 and args[5].strip() else "json"

        body = None
        if len(args) >= 7 and args[6] is not None:
            raw_body = args[6]
            if isinstance(raw_body, str):
                raw_body_stripped = raw_body.strip()
                if body_type == "json":
                    try:
                        body = json.loads(raw_body_stripped)
                    except Exception:
                        body = raw_body_stripped
                else:
                    body = raw_body_stripped
            else:
                body = raw_body

        headers = {}
        if len(args) >= 8 and args[7]:
            raw_headers = args[7]
            if isinstance(raw_headers, str):
                try:
                    headers = json.loads(raw_headers.strip())
                except Exception:
                    headers = {}
            elif isinstance(raw_headers, dict):
                headers = raw_headers

        timeout = 15000
        if len(args) >= 9 and args[8]:
            try:
                timeout = int(str(args[8]).strip())
            except Exception:
                timeout = 15000

        payload: Dict[str, Any] = {
            "tab_name": tab_name,
            "endpoint": endpoint,
            "method": method,
            "body_type": body_type,
            "timeout": timeout,
        }
        if auth_type and auth_type.lower() != "none":
            payload["auth_type"] = auth_type
            if auth_token:
                payload["auth_token"] = auth_token
        if body is not None:
            payload["body"] = body
        if headers:
            payload["headers"] = headers

        from core.system_logs import record_system_log

        t0 = time.time()
        dyn_timeout = (float(timeout) / 1000.0) + 5.0
        bridge = self._get_samtools()
        res = bridge.call_action_sync("send_api_request", payload, timeout=dyn_timeout)
        dur_ms = round((time.time() - t0) * 1000.0, 2)

        if res.get("status") == "SUCCESS":
            status_code = res.get("statusCode") or res.get("status_code") or res.get("responseStatus") or 200
            resp_headers = res.get("headers") or res.get("responseHeaders") or {}
            raw_resp_body = res.get("body") or res.get("data") or res.get("result") or res.get("response") or ""
            if isinstance(raw_resp_body, (dict, list)):
                resp_body_str = json.dumps(raw_resp_body, indent=2, ensure_ascii=False)
            else:
                resp_body_str = str(raw_resp_body)

            truncated_body = resp_body_str[:4000]
            if len(resp_body_str) > 4000:
                truncated_body += f"\n... [Truncated {len(resp_body_str) - 4000} additional characters]"

            http_ok = True
            try:
                http_ok = int(status_code) < 400
            except Exception:
                http_ok = True

            record_system_log(
                category="api_request",
                source="devtools:send_api_request",
                title=f"{method} {endpoint} -> HTTP {status_code}",
                level="success" if http_ok else "warning",
                status=f"HTTP {status_code}",
                duration_ms=dur_ms,
                details={
                    "tab_name": tab_name,
                    "method": method,
                    "endpoint": endpoint,
                    "auth_type": auth_type,
                    "request_headers": headers,
                    "request_body": body,
                    "statusCode": status_code,
                    "response_headers": resp_headers,
                    "response_preview": resp_body_str[:1500],
                },
            )

            remarks = (
                f"API Request [{method}] '{endpoint}' -> HTTP {status_code}\n"
                f"Response Headers: {json.dumps(resp_headers, indent=2) if resp_headers else 'None'}\n"
                f"Response Body:\n{truncated_body}"
            )
            return {
                "status": "success",
                "remarks": remarks,
                "result": {
                    "statusCode": status_code,
                    "headers": resp_headers,
                    "body": raw_resp_body,
                },
            }
        else:
            err_msg = res.get("error") or res.get("message") or "Unknown error"
            record_system_log(
                category="api_request",
                source="devtools:send_api_request",
                title=f"{method} {endpoint} FAILED",
                level="error",
                status="failed",
                duration_ms=dur_ms,
                details={
                    "tab_name": tab_name,
                    "method": method,
                    "endpoint": endpoint,
                    "request_headers": headers,
                    "request_body": body,
                    "error": str(err_msg),
                },
            )
            return {
                "status": "failed",
                "remarks": f"API Request [{method}] '{endpoint}' FAILED: {err_msg}",
                "result": res,
            }

    def handle_get_console_logs(self, args: List[str]) -> Dict[str, Any]:
        """
        get_console_logs [ tab_name ]
        Returns all console.log, info, warn, error, and uncaught window errors captured.
        """
        tab_name = args[0].strip() if args and args[0].strip() else None
        bridge = self._get_samtools()
        res = bridge.get_console_logs(tab_name=tab_name)
        if res.get("status") == "SUCCESS":
            logs = res.get("logs", [])
            lines = [f"Captured {len(logs)} console logs:"]
            for l in logs[-30:]:
                lines.append(f"[{l.get('level', 'log').upper()}] {l.get('text', '')}")
            return {
                "status": "success",
                "remarks": "\n".join(lines),
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Failed to retrieve console logs: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_run_console_script(self, args: List[str]) -> Dict[str, Any]:
        """
        run_console_script [ script, tab_name ]
        run_console_script [ script ]
        Executes JavaScript in the page's MAIN DevTools console context with top-level await.
        """
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": 'Missing script. Usage: run_console_script [ "script", tab_name ]',
                "result": None,
            }
        script = args[0]
        tab_name = args[1].strip() if len(args) >= 2 and args[1].strip() else None
        bridge = self._get_samtools()
        res = bridge.run_console_script(script=script, tab_name=tab_name)
        if res.get("status") == "SUCCESS":
            resp_val = res.get("response")
            return {
                "status": "success",
                "remarks": f"JavaScript executed successfully:\n{json.dumps(resp_val, indent=2) if isinstance(resp_val, (dict, list)) else str(resp_val)}",
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"JavaScript execution error: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_get_inspect_element(self, args: List[str]) -> Dict[str, Any]:
        """
        get_inspect_element [ selector, tab_name, action, value, x, y, pick ]
        Inspects element(s) across Document/Shadow DOM/iframes returning exact verified CSS, XPath,
        Playwright/Puppeteer locators, rect, accessibility, and optionally performs `action` directly.
        """
        selector = str(args[0]).strip() if args and args[0] is not None and str(args[0]).strip() else None
        tab_name = str(args[1]).strip() if len(args) >= 2 and args[1] is not None and str(args[1]).strip() else None
        action = str(args[2]).strip().lower() if len(args) >= 3 and args[2] is not None and str(args[2]).strip() else None
        value = str(args[3]) if len(args) >= 4 and args[3] is not None and str(args[3]) != "" else None
        x_val = None
        y_val = None
        pick = False
        if len(args) >= 5 and args[4] is not None and str(args[4]).strip():
            try:
                x_val = int(float(str(args[4]).strip()))
            except Exception:
                pass
        if len(args) >= 6 and args[5] is not None and str(args[5]).strip():
            try:
                y_val = int(float(str(args[5]).strip()))
            except Exception:
                pass
        if len(args) >= 7 and args[6] is not None:
            pick = str(args[6]).strip().lower() in ("1", "true", "yes")

        bridge = self._get_samtools()
        res = bridge.get_inspect_element(
            selector=selector,
            tab_name=tab_name,
            action=action,
            value=value,
            x=x_val,
            y=y_val,
            pick=pick,
        )
        if res.get("status") == "SUCCESS":
            elements = res.get("elements", [])
            lines = [f"Found {len(elements)} element(s) matching inspection:"]
            if res.get("action_result"):
                lines.append(f"Action Executed ({action}): {res['action_result']}")
            for el in elements[:20]:
                sels = el.get("selectors") or {}
                css_sel = sels.get("css") or el.get("selector") or ""
                m_cnt = sels.get("match_count", el.get("matchCount", ""))
                pw_loc = sels.get("playwright") or ""
                pp_loc = sels.get("puppeteer") or ""
                lines.append(
                    f"- Tag: <{el.get('tag')}> | ID: '{el.get('id')}' | UniqueCSS (matches={m_cnt}): `{css_sel}`\n"
                    f"  XPath: `{sels.get('xpath') or el.get('xpath')}`\n"
                    + (f"  Playwright: `{pw_loc}` | Puppeteer: `{pp_loc}`\n" if (pw_loc or pp_loc) else "")
                    + f"  Rect: {el.get('rect')} | Visible: {el.get('isVisible')}\n"
                    f"  Accessibility: {el.get('accessibility')}"
                )
            return {
                "status": "success",
                "remarks": "\n".join(lines),
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Failed to inspect element: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_start_browser_recording(self, args: List[str]) -> Dict[str, Any]:
        """
        start_browser_recording [ tab_name ]
        Starts recording user interactions on tab in Chrome DevTools Recorder format.
        """
        tab_name = args[0].strip() if args and args[0].strip() else None
        bridge = self._get_samtools()
        res = bridge.start_browser_recording(tab_name=tab_name)
        if res.get("status") == "SUCCESS":
            return {
                "status": "success",
                "remarks": res.get("message") or "Browser recording started successfully.",
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Failed to start browser recording: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_stop_browser_recording(self, args: List[str]) -> Dict[str, Any]:
        """
        stop_browser_recording [ tab_name, macro_name="recorded_workflow" ]
        Stops active recording, automatically compiles Chrome DevTools steps into an executable
        parameterized SAM macro stored at ~/.sam/recorded_macros/<macro_name>.macro.json,
        and returns the compiled template and parameters.
        """
        tab_name = args[0].strip() if args and args[0].strip() else None
        macro_name = args[1].strip() if len(args) >= 2 and args[1].strip() else "recorded_workflow"

        bridge = self._get_samtools()
        res = bridge.stop_browser_recording(tab_name=tab_name)
        if res.get("status") == "SUCCESS":
            compiled_info = {}
            node_info = {}
            script_paths: Dict[str, str] = {}
            try:
                from automation.recording_compiler import get_recording_compiler, slugify
                compiler = get_recording_compiler()
                compiled_info = compiler.compile_and_save(res, macro_name=macro_name)
                try:
                    node_info = compiler.generate_macro_node_addon(macro_name, compiled_info)
                except Exception as node_err:
                    logger.warning(f"Failed to generate macro node addon: {node_err}")

                macro_slug = slugify(macro_name) or "recorded_workflow"
                if res.get("script"):
                    pup_path = compiler.storage_dir / f"{macro_slug}.puppeteer.cjs"
                    pup_path.write_text(str(res["script"]), encoding="utf-8")
                    script_paths["puppeteer"] = str(pup_path)
                if res.get("playwright_script"):
                    pw_path = compiler.storage_dir / f"{macro_slug}.playwright.js"
                    pw_path.write_text(str(res["playwright_script"]), encoding="utf-8")
                    script_paths["playwright"] = str(pw_path)
            except Exception as comp_err:
                logger.warning(f"Failed to compile recorded macro: {comp_err}")

            template = compiled_info.get("toolscript_template", "")
            params = compiled_info.get("parameters", {})
            file_path = compiled_info.get("file_path", "")
            steps_count = len(compiled_info.get("steps_list", [])) or res.get("totalSteps", 0)
            node_kind = node_info.get("kind", "")

            remarks = (
                f"Recording stopped for tab '{tab_name or 'active'}'. Compiled macro '{macro_name}' ({steps_count} steps).\n"
                f"Saved Macro Artifact: {file_path}\n"
                + (f"Generated Automation Node: `{node_kind}` (ready for `run_node_tool` & Auto-Samscript Excel tables)\n" if node_kind else "")
                + (f"Exported Scripts: {json.dumps(script_paths)}\n" if script_paths else "")
                + f"Discovered Variables: {json.dumps(params, indent=2)}\n"
                f"Compiled Toolscript Template:\n{template}\n\n"
                f"To run directly via SAM's node runner: `run_node_tool(kind=\"{node_kind or 'recorded_macro'}\", config_json=...)` "
                f"or bind columns in an Auto-Samscript (`type=\"auto\"`)."
            )
            return {
                "status": "success",
                "remarks": remarks,
                "result": {
                    "macro_name": macro_name,
                    "node_kind": node_kind,
                    "node_file": node_info.get("file_path", ""),
                    "script_paths": script_paths,
                    "file_path": file_path,
                    "parameters": params,
                    "toolscript_template": template,
                    "steps_count": steps_count,
                    "raw_recording": res,
                },
            }
        return {
            "status": "failed",
            "remarks": f"Failed to stop browser recording: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_run_recorded_macro(self, args: List[str]) -> Dict[str, Any]:
        """
        run_recorded_macro [ macro_name, params_json="{}", tab_id="" ]
        Loads ~/.sam/recorded_macros/<macro_name>.macro.json, substitutes parameters,
        and executes each step sequentially through execute_parsed_command (safe from commas/brackets).
        """
        if not args or not str(args[0]).strip():
            return {
                "status": "failed",
                "remarks": 'Missing macro name. Usage: run_recorded_macro [ macro_name, params_json="{}", tab_id ]',
                "result": None,
            }

        macro_name = str(args[0]).strip()
        params = {}
        if len(args) >= 2 and args[1]:
            raw_p = args[1]
            if isinstance(raw_p, str):
                try:
                    params = json.loads(raw_p.strip())
                except Exception:
                    params = {}
            elif isinstance(raw_p, dict):
                params = raw_p
        target_tab_id = str(args[2]).strip() if len(args) >= 3 and args[2] is not None and str(args[2]).strip() else ""

        try:
            from automation.recording_compiler import get_recording_compiler
            compiler = get_recording_compiler()
            macro_data = compiler.load_macro(macro_name)
            if not macro_data:
                return {
                    "status": "failed",
                    "remarks": f"Macro '{macro_name}' not found in ~/.sam/recorded_macros/. Check spelling or record a new macro.",
                    "result": None,
                }

            _, resolved_steps = compiler.substitute_params(macro_data, params)
            if not resolved_steps:
                return {
                    "status": "failed",
                    "remarks": f"Macro '{macro_name}' has no executable steps.",
                    "result": None,
                }

            results_log = []
            bridge = self._get_samtools()
            for idx, step_info in enumerate(resolved_steps, 1):
                tool = str(step_info.get("tool") or "").strip()
                step_args = [str(a) for a in (step_info.get("args") or [])]
                exec_args = list(step_args)
                if target_tab_id and tool == "execute_dom_action":
                    exec_args.append(target_tab_id)

                disp_cmd = f"{tool} [{', '.join(exec_args)}]"
                step_res = self.execute_parsed_command(tool, exec_args, disp_cmd)

                # If DOM action failed on primary target, try recorded CSS/XPath fallback selectors via SamTools
                if step_res.get("status") != "success" and tool == "execute_dom_action":
                    raw_sels = step_info.get("selectors") or []
                    flat_cands: List[str] = []
                    for s_item in raw_sels:
                        if isinstance(s_item, list) and s_item:
                            flat_cands.append(str(s_item[0]))
                        elif isinstance(s_item, str):
                            flat_cands.append(s_item)
                    dom_act = step_args[1] if len(step_args) > 1 else "click"
                    dom_val = step_args[2] if len(step_args) > 2 else None
                    int_tid = int(target_tab_id) if target_tab_id.isdigit() else None
                    for cand in flat_cands:
                        if cand.startswith(("xpath/", "text/", "aria/")):
                            alt_res = self.execute_parsed_command("execute_dom_action", [cand, dom_act] + ([dom_val] if dom_val is not None else []) + ([target_tab_id] if target_tab_id else []), f"execute_dom_action [{cand}]")
                        else:
                            clean_css = cand[len("pierce/"):] if cand.startswith("pierce/") else cand
                            css_res = bridge.execute_css_action(selector=clean_css, action=dom_act, value=dom_val, tab_id=int_tid)
                            alt_res = {"status": "success" if css_res.get("status") == "SUCCESS" else "failed", "remarks": str(css_res)}
                        if alt_res.get("status") == "success":
                            step_res = alt_res
                            break

                results_log.append({
                    "step": idx,
                    "command": disp_cmd,
                    "status": step_res.get("status"),
                    "remarks": step_res.get("remarks"),
                })
                if step_res.get("status") != "success":
                    return {
                        "status": "failed",
                        "remarks": f"Macro '{macro_name}' stopped at Step #{idx}/{len(resolved_steps)} [FAILED]: {disp_cmd}\nOutput: {step_res.get('remarks')}",
                        "result": {
                            "macro_name": macro_name,
                            "failed_step": idx,
                            "completed_steps": idx - 1,
                            "total_steps": len(resolved_steps),
                            "log": results_log,
                        },
                    }

            return {
                "status": "success",
                "remarks": f"Macro '{macro_name}' completed all {len(resolved_steps)} step(s) successfully.",
                "result": {
                    "macro_name": macro_name,
                    "total_steps": len(resolved_steps),
                    "log": results_log,
                },
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Error executing macro '{macro_name}': {str(e)}",
                "result": None,
            }

    def handle_batch_run_excel(self, args: List[str]) -> Dict[str, Any]:
        """
        batch_run_excel [ excel_path, mode="api_replay", config_json="{}" ]
        High-throughput headless batch processor for spreadsheets (CSV or XLSX).
        Executes out-of-band across hundreds/thousands of rows without context bloat,
        using either direct HTTP API replay or recorded DOM macro replay with row-level checkpointing.
        """
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": 'Missing excel_path. Usage: batch_run_excel [ excel_path, mode="api_replay", config_json="{}" ]',
                "result": None,
            }

        excel_path = args[0].strip().strip('"').strip("'")
        mode = "api_replay"
        if len(args) >= 2 and args[1].strip():
            mode = args[1].strip().strip('"').strip("'").lower()

        config_dict = {}
        if len(args) >= 3 and args[2]:
            raw_cfg = args[2]
            if isinstance(raw_cfg, str):
                try:
                    config_dict = json.loads(raw_cfg.strip())
                except Exception as e:
                    return {
                        "status": "failed",
                        "remarks": f"Invalid config_json passed to batch_run_excel: {e}",
                        "result": None,
                    }
            elif isinstance(raw_cfg, dict):
                config_dict = raw_cfg

        if "mode" in config_dict and not (len(args) >= 2 and args[1].strip()):
            mode = str(config_dict["mode"]).lower()

        try:
            from workers.excel_worker import BatchPortalWorker
            worker = BatchPortalWorker()
            return worker.run_batch(excel_path=excel_path, mode=mode, config=config_dict)
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Batch execution error on '{excel_path}': {str(e)}",
                "result": None,
            }

    def handle_capture_screenshot(self, args: List[str]) -> Dict[str, Any]:
        """
        capture_screenshot [ find_target="", tab_name="" ]
        Saves Chrome viewport PNG to ~/.sam/media_cache/, returns viewport width/height,
        and optionally locates `find_target` via Gemini Vision to return exact CSS (x, y) coordinates.
        """
        try:
            from automation.browser_vision_tools import capture_browser_screenshot_file
        except ImportError:
            from backend.automation.browser_vision_tools import capture_browser_screenshot_file

        find_target = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        tab_name = str(args[1]).strip() if len(args) > 1 and args[1] is not None and str(args[1]).strip() else None

        res = capture_browser_screenshot_file(tab_name=tab_name, find_target=find_target)
        if res.get("status") == "success":
            loc_msg = (
                f" | Located '{find_target}' at ({res['x']}, {res['y']})"
                if "x" in res and "y" in res
                else (f" | Locate note: {res['locate_error']}" if res.get("locate_error") else "")
            )
            return {
                "status": "success",
                "remarks": f"Saved screenshot to {res['file_path']} (viewport {res['width']}x{res['height']}){loc_msg}.",
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Screenshot capture failed: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_highlight_element(self, args: List[str]) -> Dict[str, Any]:
        """highlight_element [ element_id ]"""
        if not args or not args[0].strip():
            return {"status": "failed", "remarks": "Missing elementId.", "result": None}
        try:
            eid = int(float(args[0]))
        except ValueError:
            return {"status": "failed", "remarks": "elementId must be an integer.", "result": None}
        bridge = self._get_samtools()
        res = bridge.highlight_element(eid)
        return {"status": "success" if res.get("status") == "SUCCESS" else "failed", "remarks": "Highlighted element.", "result": res}

    def handle_highlight_coordinate(self, args: List[str]) -> Dict[str, Any]:
        """highlight_coordinate [ x, y ]"""
        if len(args) < 2:
            return {"status": "failed", "remarks": "Missing x, y coordinates.", "result": None}
        try:
            x, y = int(float(args[0])), int(float(args[1]))
        except ValueError:
            return {"status": "failed", "remarks": "Coordinates must be integers.", "result": None}
        bridge = self._get_samtools()
        res = bridge.highlight_coordinate(x, y)
        return {"status": "success" if res.get("status") == "SUCCESS" else "failed", "remarks": f"Highlighted coordinate ({x}, {y}).", "result": res}

    def handle_navigate_back(self, args: List[str]) -> Dict[str, Any]:
        """navigate_back []"""
        bridge = self._get_samtools()
        res = bridge.navigate_back()
        return {"status": "success" if res.get("status") == "SUCCESS" else "failed", "remarks": "Navigated back in browser history.", "result": res}

    def handle_navigate_forward(self, args: List[str]) -> Dict[str, Any]:
        """navigate_forward []"""
        bridge = self._get_samtools()
        res = bridge.navigate_forward()
        return {"status": "success" if res.get("status") == "SUCCESS" else "failed", "remarks": "Navigated forward in browser history.", "result": res}

    def handle_reload_tab(self, args: List[str]) -> Dict[str, Any]:
        """reload_tab [ bypass_cache ]"""
        bypass = False
        if args and args[0].strip().lower() in ("true", "1", "hard"):
            bypass = True
        bridge = self._get_samtools()
        res = bridge.reload_tab(bypass_cache=bypass)
        return {"status": "success" if res.get("status") == "SUCCESS" else "failed", "remarks": "Reloaded active tab.", "result": res}

    def handle_close_tab(self, args: List[str]) -> Dict[str, Any]:
        """close_tab [ tab_id ]"""
        tab_id = None
        if args and args[0].strip().isdigit():
            tab_id = int(args[0].strip())
        bridge = self._get_samtools()
        res = bridge.close_tab(tab_id=tab_id)
        return {"status": "success" if res.get("status") == "SUCCESS" else "failed", "remarks": "Closed tab.", "result": res}

    def handle_duplicate_tab(self, args: List[str]) -> Dict[str, Any]:
        """duplicate_tab [ count ]"""
        count = 1
        if args and args[0].strip().isdigit():
            count = min(10, int(args[0].strip()))
        bridge = self._get_samtools()
        res = bridge.duplicate_tab(count=count)
        return {"status": "success" if res.get("status") == "SUCCESS" else "failed", "remarks": f"Duplicated tab ({count} time(s)).", "result": res}

    def handle_browser_wait(self, args: List[str]) -> Dict[str, Any]:
        """browser_Wait [ time_in_ms ]"""
        ms = 1000
        if args and args[0].strip().isdigit():
            ms = min(60000, max(50, int(args[0].strip())))
        time.sleep(ms / 1000.0)
        return {
            "status": "success",
            "remarks": f"Waited for {ms}ms ({round(ms/1000.0, 2)}s).",
            "result": {"wait_ms": ms},
        }

    def handle_browser_wait_for_text(self, args: List[str]) -> Dict[str, Any]:
        """browser_wait_for_text [ target_text, timeout_ms ] OR [ tab_id, target_text, timeout_ms ]"""
        if not args or not any(str(a).strip() for a in args):
            return {"status": "failed", "remarks": "Missing text to wait for.", "result": None}

        tab_id: Optional[str] = None
        if len(args) >= 2 and (str(args[0]).strip().isdigit() or str(args[0]).strip().lower() in ("current", "active")):
            raw_tab = str(args[0]).strip()
            tab_id = None if raw_tab.lower() in ("current", "active") else raw_tab
            raw_target = str(args[1]).strip()
            timeout_arg = args[2] if len(args) >= 3 else None
        else:
            raw_target = str(args[0]).strip()
            timeout_arg = args[1] if len(args) >= 2 else None

        if not raw_target:
            return {"status": "failed", "remarks": "Missing text to wait for.", "result": None}

        target_text = raw_target.lower()
        timeout_ms = 5000
        if timeout_arg is not None and str(timeout_arg).strip().isdigit():
            timeout_ms = min(60000, max(500, int(str(timeout_arg).strip())))

        bridge = self._get_samtools()
        start = time.time()
        while (time.time() - start) * 1000 < timeout_ms:
            ctx = bridge.get_page_context(tab_id=tab_id)
            summary = str(ctx.get("summary", "")).lower()
            if target_text in summary:
                return {
                    "status": "success",
                    "remarks": f"Found text '{raw_target}' on page after {round(time.time() - start, 2)}s.",
                    "result": {"matched_text": raw_target, "tab_id": tab_id},
                }
            pt_res = bridge.scan_page_text(tab_id=tab_id)
            texts = " ".join(str(t.get("text", "")) for t in (pt_res.get("texts") or [])).lower()
            if target_text in texts:
                return {
                    "status": "success",
                    "remarks": f"Found text '{raw_target}' on page after {round(time.time() - start, 2)}s.",
                    "result": {"matched_text": raw_target, "tab_id": tab_id},
                }
            time.sleep(0.5)

        return {
            "status": "failed",
            "remarks": f"Timed out after {timeout_ms}ms waiting for text '{raw_target}'.",
            "result": None,
        }

    def handle_browser_send_request(self, args: List[str]) -> Dict[str, Any]:
        """browser_Send_request [ url, method, payload, authorization, headers, params, timeout ]"""
        if not args or not args[0].strip():
            return {"status": "failed", "remarks": "Missing URL.", "result": None}
        import requests
        url = args[0].strip()
        method = args[1].strip().upper() if len(args) >= 2 and args[1].strip() else "GET"
        headers = {}
        if len(args) >= 4 and args[3].strip():
            headers["Authorization"] = args[3].strip()
        if len(args) >= 5 and args[4].strip():
            try:
                headers.update(json.loads(args[4]))
            except Exception:
                pass
        try:
            resp = requests.request(method=method, url=url, headers=headers, timeout=15.0)
            return {"status": "success", "remarks": f"HTTP {resp.status_code} ({len(resp.text)} bytes)", "result": {"status": resp.status_code, "body": resp.text[:10000]}}
        except Exception as e:
            return {"status": "failed", "remarks": str(e), "result": None}

    # --- Legacy Playwright Bridge Compatibility Mappings ---
    def handle_browser_get_snapshot(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_get_page_context(args)

    def handle_browser_find_snap(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_get_page_context(args)

    def handle_browser_click(self, args: List[str]) -> Dict[str, Any]:
        if not args:
            return {"status": "failed", "remarks": "Missing element to click.", "result": None}
        target = args[1].strip() if len(args) >= 2 and args[0].strip().lower() in ("current", "active", "default") else args[0].strip()
        return self.handle_execute_dom_action([target, "click"])

    def handle_browser_fill(self, args: List[str]) -> Dict[str, Any]:
        if len(args) < 2:
            return {"status": "failed", "remarks": "Missing target or text to fill.", "result": None}
        cand1, cand2 = args[0].strip(), args[1]
        c1_is_id = cand1.isdigit() or cand1.startswith("[") or cand1.startswith("#")
        c2_is_id = cand2.isdigit() or cand2.startswith("[") or cand2.startswith("#")
        if c2_is_id and not c1_is_id:
            target, text = cand2, cand1
        else:
            target, text = cand1, cand2
        return self.handle_execute_dom_action([target, "type", text])

    def _extract_dom_elements(self) -> Dict[str, Any]:
        """
        Runs get_dom_element internally via SamTools bridge.
        Returns categorized interactive elements: buttons, links, textfields, dropdowns.
        """
        bridge = self._get_samtools()
        res = bridge.scan_dom_elements()
        if res.get("status") != "SUCCESS":
            return {
                "status": "failed",
                "error": res.get("error", "Failed to retrieve DOM elements from active browser page."),
                "buttons": [],
                "links": [],
                "textfields": [],
                "dropdowns": [],
                "all": [],
            }

        elements = res.get("elements", [])
        buttons: List[Dict[str, Any]] = []
        links: List[Dict[str, Any]] = []
        textfields: List[Dict[str, Any]] = []
        dropdowns: List[Dict[str, Any]] = []

        for el in elements:
            etype = (el.get("type") or "").lower()
            tag = (el.get("tagName") or "").upper()
            role = (el.get("role") or "").lower()
            desc = (el.get("description") or "").lower()

            if etype == "button" or tag == "BUTTON" or role == "button" or "button" in desc:
                buttons.append(el)
            elif etype == "link" or tag == "A" or role == "link" or "link" in desc:
                links.append(el)
            elif etype in ("textfield", "input", "textarea") or tag in ("INPUT", "TEXTAREA") or role in ("textbox", "searchbox") or "input" in desc:
                textfields.append(el)
            elif etype in ("dropdown", "select") or tag == "SELECT" or role in ("combobox", "listbox") or "dropdown" in desc:
                dropdowns.append(el)
            else:
                if el.get("options") or "select" in desc or "dropdown" in desc:
                    dropdowns.append(el)
                elif "button" in tag.lower() or "submit" in tag.lower():
                    buttons.append(el)
                else:
                    textfields.append(el)

        return {
            "status": "success",
            "buttons": buttons,
            "links": links,
            "textfields": textfields,
            "dropdowns": dropdowns,
            "all": elements,
        }

    def _find_best_matching_element(
        self, query: str, candidate_elements: List[Dict[str, Any]]
    ) -> Optional[Tuple[Dict[str, Any], int]]:
        """
        Finds the highest-scoring candidate element for a given target query string.
        """
        q = query.strip().lower()
        if not q or not candidate_elements:
            return None

        scored: List[Tuple[int, Dict[str, Any]]] = []
        q_words = set(re.findall(r"\w+", q))

        for el in candidate_elements:
            label = (el.get("label") or "").strip()
            aria = (el.get("ariaLabel") or "").strip()
            placeholder = (el.get("placeholder") or "").strip()
            selector = (el.get("selector") or "").strip()
            desc = (el.get("description") or "").strip()
            eid = str(el.get("id") or "").strip()

            label_l = label.lower()
            aria_l = aria.lower()
            ph_l = placeholder.lower()
            desc_l = desc.lower()

            score = 0

            # 1. Exact match on label, ariaLabel, placeholder, or selector ID
            if q == label_l or q == aria_l or q == ph_l:
                score += 1000
            elif q == selector.lower() or q == eid.lower():
                score += 900
            elif label_l.startswith("[hover reveal] ") and q == label_l[15:].strip():
                score += 950
            # 2. Exact word boundary match
            elif re.search(r"\b" + re.escape(q) + r"\b", label_l) or re.search(r"\b" + re.escape(q) + r"\b", aria_l):
                score += 500
            # 3. Starts with query
            elif label_l.startswith(q) or aria_l.startswith(q) or ph_l.startswith(q):
                score += 350
            # 4. Substring match (if query is longer than 2 characters)
            elif len(q) >= 3 and (q in label_l or q in aria_l or q in ph_l):
                score += 250
            elif len(q) >= 3 and q in desc_l:
                score += 150
            # 5. Token word overlap
            if q_words:
                cand_words = set(re.findall(r"\w+", f"{label_l} {aria_l} {ph_l} {desc_l}"))
                overlap = q_words.intersection(cand_words)
                if overlap == q_words:
                    score += 200
                elif overlap:
                    score += len(overlap) * 30

            # Favor visible / non-disabled elements
            if el.get("disabled") is True:
                score -= 100
            if el.get("readOnly") is True:
                score -= 50

            if score > 0:
                scored.append((score, el))

        if not scored:
            return None

        # Sort descending by score, tiebreak with shorter label length (closer exact match)
        scored.sort(key=lambda item: (item[0], -len(item[1].get("label") or "")), reverse=True)
        return scored[0][1], scored[0][0]

    def handle_get_dom_element(self, args: List[str]) -> Dict[str, Any]:
        """
        get_dom_element []
        Extracts and returns categorized buttons, links, textfields, and dropdowns
        from the active browser tab via SamTools.
        """
        dom_data = self._extract_dom_elements()
        if dom_data.get("status") != "success":
            return {
                "status": "failed",
                "remarks": f"Failed to retrieve DOM elements: {dom_data.get('error')}",
                "result": None,
            }

        buttons = dom_data.get("buttons", [])
        links = dom_data.get("links", [])
        textfields = dom_data.get("textfields", [])
        dropdowns = dom_data.get("dropdowns", [])

        summary_lines = [
            f"=== DOM Elements Breakdown ({len(dom_data['all'])} total) ===",
            f"Buttons ({len(buttons)}):",
        ]
        for b in buttons[:20]:
            summary_lines.append(f"  - [button] \"{b.get('label')}\" (selector: {b.get('selector')})")
        if len(buttons) > 20:
            summary_lines.append(f"  ... and {len(buttons) - 20} more buttons.")

        summary_lines.append(f"\nLinks ({len(links)}):")
        for l in links[:15]:
            summary_lines.append(f"  - [link] \"{l.get('label')}\" (selector: {l.get('selector')})")
        if len(links) > 15:
            summary_lines.append(f"  ... and {len(links) - 15} more links.")

        summary_lines.append(f"\nTextFields ({len(textfields)}):")
        for t in textfields[:20]:
            val = f", val: \"{t.get('value')}\"" if t.get("value") else ""
            summary_lines.append(f"  - [textField] \"{t.get('label')}\" (selector: {t.get('selector')}{val})")
        if len(textfields) > 20:
            summary_lines.append(f"  ... and {len(textfields) - 20} more textfields.")

        summary_lines.append(f"\nDropdowns ({len(dropdowns)}):")
        for d in dropdowns[:15]:
            summary_lines.append(f"  - [dropdown] \"{d.get('label')}\" (selector: {d.get('selector')})")
        if len(dropdowns) > 15:
            summary_lines.append(f"  ... and {len(dropdowns) - 15} more dropdowns.")

        return {
            "status": "success",
            "remarks": "\n".join(summary_lines),
            "result": {
                "buttons_count": len(buttons),
                "links_count": len(links),
                "textfields_count": len(textfields),
                "dropdowns_count": len(dropdowns),
                "buttons": buttons,
                "links": links,
                "textfields": textfields,
                "dropdowns": dropdowns,
            },
        }

    def handle_find_and_click(self, args: List[str]) -> Dict[str, Any]:
        """find&click has been removed as requested."""
        return {
            "status": "failed",
            "remarks": "The 'find&click' tool has been removed. Please use 'execute_dom_action [target, click]' or desktop vision tools.",
            "result": None,
        }

    def handle_find_and_fill(self, args: List[str]) -> Dict[str, Any]:
        """find&fill has been removed as requested."""
        return {
            "status": "failed",
            "remarks": "The 'find&fill' tool has been removed. Please use 'execute_dom_action [target, type, value]' or desktop vision tools.",
            "result": None,
        }

    def handle_find_and_wait(self, args: List[str]) -> Dict[str, Any]:
        """
        find&wait [ element_name, timeout ]
        find&wait [ element_name ] (default timeout 15s)
        Internally runs get_dom_element every 3 seconds, searching for the element name
        in the scanned output until found or timeout is exceeded.
        Returns error if unable to find within time, else success.
        """
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": "Missing element name. Usage: find&wait [ element name, timeout ]",
                "result": None,
            }

        # Handle tab parameter if passed e.g. [ current, "Compose", 10 ] or [ Compose, 10 ]
        if len(args) >= 3 and args[0].strip().lower() in ("current", "active", "default"):
            target_name = args[1].strip().strip('"\'')
            raw_timeout = args[2].strip()
        elif len(args) >= 2:
            target_name = args[0].strip().strip('"\'')
            raw_timeout = args[1].strip()
        else:
            target_name = args[0].strip().strip('"\'')
            raw_timeout = "15"

        if not target_name:
            return {
                "status": "failed",
                "remarks": "Empty element name provided to find&wait.",
                "result": None,
            }

        timeout_sec = 15.0
        try:
            val = float(re.sub(r"[^\d.]", "", raw_timeout))
            if val > 1000:
                timeout_sec = val / 1000.0
            else:
                timeout_sec = val
        except Exception:
            timeout_sec = 15.0

        # Clamp timeout between 1s and 120s
        timeout_sec = max(1.0, min(120.0, timeout_sec))

        poll_interval = 3.0
        start_time = time.time()
        attempt = 0
        last_candidates: List[Dict[str, Any]] = []

        while True:
            attempt += 1
            # 1. Run get_dom_element internally
            dom_data = self._extract_dom_elements()
            if dom_data.get("status") == "success":
                all_elements = dom_data.get("all", [])
                last_candidates = all_elements

                # 2. Search for the element name in the scanned output
                match_result = self._find_best_matching_element(target_name, all_elements)
                if match_result:
                    matched_el, match_score = match_result
                    selector = matched_el.get("selector") or ""
                    label = matched_el.get("label") or target_name
                    el_type = matched_el.get("type") or "element"
                    total_time = round(time.time() - start_time, 2)
                    return {
                        "status": "success",
                        "remarks": (
                            f"Successfully found {el_type} '{label}' on page after {total_time}s "
                            f"(attempt {attempt}, selector: '{selector}', match score: {match_score})."
                        ),
                        "result": {
                            "matched_element": matched_el,
                            "elapsed_sec": total_time,
                            "attempts": attempt,
                            "status": "SUCCESS",
                        },
                    }

            # Check if time is over
            elapsed = time.time() - start_time
            remaining = timeout_sec - elapsed
            if remaining <= 0:
                break

            # Sleep 3 seconds (or remaining time until timeout)
            sleep_time = min(poll_interval, remaining)
            time.sleep(sleep_time)

        total_time = round(time.time() - start_time, 2)
        sample_candidates = [
            repr(c.get("label") or c.get("selector"))
            for c in last_candidates[:12]
            if (c.get("label") or c.get("selector"))
        ]
        samples_str = (
            f" Available elements ({len(last_candidates)}): {', '.join(sample_candidates)}..."
            if sample_candidates
            else ""
        )
        return {
            "status": "failed",
            "remarks": (
                f"Timed out after {total_time}s ({attempt} attempts) waiting for element '{target_name}'.{samples_str}"
            ),
            "result": None,
        }

    def handle_browser_find_and_wait(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_find_and_wait(args)

    def handle_browser_find_and_click(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_find_and_click(args)

    def handle_browser_find_and_fill(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_find_and_fill(args)

    def handle_browser_send_keys(self, args: List[str]) -> Dict[str, Any]:
        key = args[1].strip() if len(args) >= 2 and args[0].strip().lower() in ("current", "active", "default") else (args[0].strip() if args else "Enter")
        return self.handle_simulate_key([key])

    def handle_browser_upload_file(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_upload_file_to_web(args)

    def handle_upload_file_to_web(self, args: List[str]) -> Dict[str, Any]:
        """upload_file_to_web [ file_path, selector, target_label, tab_name ]"""
        if not args or not str(args[0]).strip():
            return {
                "status": "failed",
                "remarks": "Missing file_path. Usage: upload_file_to_web [file_path, selector, target_label, tab_name]",
                "result": None,
            }
        file_path = str(args[0]).strip()
        selector = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
        target_label = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""
        tab_name = str(args[3]).strip() if len(args) > 3 and args[3] is not None else None
        bridge = self._get_samtools()
        res = bridge.upload_file_to_input(file_path=file_path, selector=selector, target=target_label, tab_name=tab_name)
        if res.get("status") == "SUCCESS":
            return {
                "status": "success",
                "remarks": f"Uploaded '{res.get('fileName')}' ({res.get('sizeBytes', 0)} bytes) into web file input on tab '{(res.get('tab') or {}).get('title', '')}'.",
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Web file upload failed: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def handle_grab_page_media(self, args: List[str]) -> Dict[str, Any]:
        """
        grab_page_media [ media_name="", tab_name="", media_type="all", limit=25, download=false, mode="", min_image_kb=500 ]
        - mode='names_only' (or omitted with no media_name and download=false): returns ONLY media names & sizes.
        - mode='download' (or download=true): grabs and downloads available/matching media directly.
        - Images below min_image_kb (default 500 KB) are filtered out automatically.
        """
        media_name = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        tab_name = str(args[1]).strip() if len(args) > 1 and args[1] is not None and str(args[1]).strip() else None
        media_type = str(args[2]).strip().lower() if len(args) > 2 and args[2] is not None and str(args[2]).strip() else "all"
        limit = int(args[3]) if len(args) > 3 and str(args[3]).strip().isdigit() else 25
        do_download = len(args) > 4 and str(args[4]).strip().lower() in ("true", "1", "yes")
        raw_mode = str(args[5]).strip().lower() if len(args) > 5 and args[5] is not None else ""
        raw_min_kb = str(args[6]).strip() if len(args) > 6 and args[6] is not None else ""
        min_image_kb = int(raw_min_kb) if raw_min_kb.isdigit() else 500

        if raw_mode in ("names_only", "download", "urls_only"):
            effective_mode = raw_mode
        elif do_download:
            effective_mode = "download"
        elif media_name:
            effective_mode = "urls_only"
        else:
            effective_mode = "names_only"

        bridge = self._get_samtools()
        res = bridge.get_page_media(
            tab_name=tab_name,
            media_type=media_type,
            limit=limit,
            media_name=media_name,
            mode=effective_mode,
            min_image_kb=min_image_kb,
        )
        if res.get("status") != "SUCCESS":
            return {
                "status": "failed",
                "remarks": f"Failed grabbing page media: {res.get('error', 'unknown error')}",
                "result": res,
            }

        items = res.get("media") or []
        if effective_mode == "names_only":
            lines = [
                f"Available media names on '{res.get('pageTitle', '')}' ({len(items)} shown of {res.get('total', len(items))}; images >= {min_image_kb} KB). "
                "Call grab_page_media with mode='download' (and optional media_name='<name>') to download:"
            ]
            for idx, it in enumerate(items[:40], 1):
                sz = f" ({it['size_kb']} KB)" if it.get("size_kb") else ""
                lines.append(f"{idx}. [{it.get('type', 'media')}{sz}] {it.get('name', 'media_item')}")
            return {
                "status": "success",
                "remarks": "\n".join(lines),
                "result": res,
            }

        downloaded_files: List[Dict[str, Any]] = []
        filtered_items: List[Dict[str, Any]] = []
        min_image_bytes = max(0, min_image_kb) * 1024
        image_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}

        if effective_mode == "download" and items:
            try:
                from automation.media_downloader import download_page_media
            except ImportError:
                from backend.automation.media_downloader import download_page_media
            for it in items[:min(len(items), max(1, min(limit, 20)))]:
                is_video_item = media_type == "video" or it.get("type") == "video"
                dl_url = str(it.get("url") or "")
                if is_video_item and it.get("link_url") and (not dl_url or dl_url.startswith("blob:")):
                    dl_url = str(it.get("link_url") or "")
                if not dl_url:
                    filtered_items.append(it)
                    continue
                target_mt = media_type if media_type != "all" else it.get("type", "auto")
                item_tab = tab_name or ((res.get("tab") or {}).get("id") and str(res["tab"]["id"])) or None
                dl = download_page_media(url=dl_url, media_type=target_mt, tab_name=item_tab)
                if dl.get("status") == "success":
                    saved_path = Path(str(dl["file_path"]))
                    size_bytes = int(dl.get("size_bytes") or (saved_path.stat().st_size if saved_path.exists() else 0))
                    is_img = dl.get("media_type") == "image" or it.get("type") == "image" or saved_path.suffix.lower() in image_exts
                    is_hd_dom = (
                        it.get("source") == "dom_img"
                        and max(int(it.get("width") or 0), int(it.get("height") or 0)) >= 720
                        and min(int(it.get("width") or 0), int(it.get("height") or 0)) >= 480
                    )
                    if is_img and min_image_bytes > 0 and size_bytes < min_image_bytes and not (is_hd_dom and size_bytes >= 50 * 1024):
                        saved_path.unlink(missing_ok=True)
                        continue
                    it["local_file"] = str(saved_path)
                    it["size_bytes"] = size_bytes
                    it["size_kb"] = round(size_bytes / 1024.0, 1)
                    downloaded_files.append(dl)
                    filtered_items.append(it)
                else:
                    filtered_items.append(it)
        else:
            filtered_items = list(items)

        label = f"'{media_name}'" if media_name else f"available media (images >= {min_image_kb} KB)"
        lines = [f"Matched {len(filtered_items)} media item(s) for {label} on '{res.get('pageTitle', '')}' ({len(downloaded_files)} downloaded):"]
        for it in filtered_items[:25]:
            lf = f" -> saved: {it['local_file']}" if it.get("local_file") else ""
            sz = f" [{it['size_kb']} KB]" if it.get("size_kb") else ""
            lines.append(f"- [{it.get('type', 'media')}{sz}] \"{it.get('name', '')}\" | {it.get('url', '')}{lf}")
        return {
            "status": "success",
            "remarks": "\n".join(lines),
            "result": {**res, "media": filtered_items, "downloaded_files": downloaded_files},
        }

    def handle_download_page_media(self, args: List[str]) -> Dict[str, Any]:
        """download_page_media [ url, media_type, tab_name, max_height, filename, output_dir ]"""
        url = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        media_type = str(args[1]).strip() if len(args) > 1 and args[1] is not None and str(args[1]).strip() else "auto"
        tab_name = str(args[2]).strip() if len(args) > 2 and args[2] is not None and str(args[2]).strip() else None
        max_height = str(args[3]).strip() if len(args) > 3 and args[3] is not None and str(args[3]).strip() else "720"
        filename = str(args[4]).strip() if len(args) > 4 and args[4] is not None else ""
        output_dir = str(args[5]).strip() if len(args) > 5 and args[5] is not None and str(args[5]).strip() else None

        try:
            from automation.media_downloader import download_page_media
        except ImportError:
            from backend.automation.media_downloader import download_page_media

        res = download_page_media(
            url=url,
            media_type=media_type,
            tab_name=tab_name,
            max_height=max_height,
            filename=filename,
            output_dir=output_dir,
        )
        if res.get("status") == "success":
            return {
                "status": "success",
                "remarks": (
                    f"Downloaded {res.get('media_type', 'media')} to {res.get('file_path')} "
                    f"({res.get('size_bytes', 0)} bytes). Use view_video / view_image on this path to inspect it."
                ),
                "result": res,
            }
        return {
            "status": "failed",
            "remarks": f"Media download failed: {res.get('error', 'unknown error')}",
            "result": res,
        }

    def _get_media_gen_client(self):
        try:
            from core.gemini_client import GeminiClient
        except ImportError:
            from backend.core.gemini_client import GeminiClient
        return GeminiClient()

    def handle_generate_image(self, args: List[str]) -> Dict[str, Any]:
        """generate_image [ prompt, aspect_ratio, number_of_images, output_path, model, provider ]"""
        prompt = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        aspect_ratio = str(args[1]).strip() if len(args) > 1 and args[1] else "1:1"
        try:
            num = int(args[2]) if len(args) > 2 and str(args[2]).strip() else 1
        except Exception:
            num = 1
        output_path = str(args[3]).strip() if len(args) > 3 and args[3] else ""
        model = str(args[4]).strip() if len(args) > 4 and args[4] else ""
        provider = str(args[5]).strip() if len(args) > 5 and args[5] else ""
        res = _run_coroutine_sync(
            self._get_media_gen_client().generate_image(
                prompt=prompt,
                aspect_ratio=aspect_ratio,
                number_of_images=num,
                model=model,
                provider=provider,
                output_path=output_path,
            )
        )
        if res.get("status") == "success":
            files = res.get("files") or [res.get("file_path")]
            return {
                "status": "success",
                "remarks": f"Generated {len(files)} image(s) with {res.get('model')} ({res.get('provider')}): {', '.join(str(f) for f in files if f)}",
                "result": res,
            }
        return {"status": "failed", "remarks": f"Image generation failed: {res.get('error', 'unknown error')}", "result": res}

    def handle_generate_video(self, args: List[str]) -> Dict[str, Any]:
        """generate_video [ prompt, aspect_ratio, duration_seconds, image_path, output_path, model, provider ]"""
        prompt = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        aspect_ratio = str(args[1]).strip() if len(args) > 1 and args[1] else "16:9"
        try:
            dur = int(args[2]) if len(args) > 2 and str(args[2]).strip() else 5
        except Exception:
            dur = 5
        image_path = str(args[3]).strip() if len(args) > 3 and args[3] else ""
        output_path = str(args[4]).strip() if len(args) > 4 and args[4] else ""
        model = str(args[5]).strip() if len(args) > 5 and args[5] else ""
        provider = str(args[6]).strip() if len(args) > 6 and args[6] else ""
        res = _run_coroutine_sync(
            self._get_media_gen_client().generate_video(
                prompt=prompt,
                aspect_ratio=aspect_ratio,
                duration_seconds=dur,
                image_path=image_path,
                model=model,
                provider=provider,
                output_path=output_path,
            )
        )
        if res.get("status") == "success":
            return {
                "status": "success",
                "remarks": f"Generated video with {res.get('model')} ({res.get('provider')}): {res.get('file_path')}",
                "result": res,
            }
        return {"status": "failed", "remarks": f"Video generation failed: {res.get('error', 'unknown error')}", "result": res}

    def handle_generate_music(self, args: List[str]) -> Dict[str, Any]:
        """generate_music [ prompt, duration_seconds, bpm, instrumental, output_path, model, provider ]"""
        prompt = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        try:
            dur = int(args[1]) if len(args) > 1 and str(args[1]).strip() else 30
        except Exception:
            dur = 30
        try:
            bpm = int(args[2]) if len(args) > 2 and str(args[2]).strip() else 0
        except Exception:
            bpm = 0
        inst_raw = str(args[3]).strip().lower() if len(args) > 3 and args[3] is not None else "false"
        instrumental = inst_raw in ("true", "1", "yes", "on")
        output_path = str(args[4]).strip() if len(args) > 4 and args[4] else ""
        model = str(args[5]).strip() if len(args) > 5 and args[5] else ""
        provider = str(args[6]).strip() if len(args) > 6 and args[6] else ""
        res = _run_coroutine_sync(
            self._get_media_gen_client().generate_music(
                prompt=prompt,
                duration_seconds=dur,
                bpm=bpm,
                instrumental=instrumental,
                model=model,
                provider=provider,
                output_path=output_path,
            )
        )
        if res.get("status") == "success":
            return {
                "status": "success",
                "remarks": f"Generated music track with {res.get('model')} ({res.get('provider')}): {res.get('file_path')}",
                "result": res,
            }
        return {"status": "failed", "remarks": f"Music generation failed: {res.get('error', 'unknown error')}", "result": res}

    def handle_generate_audio(self, args: List[str]) -> Dict[str, Any]:
        """generate_audio [ text, voice_name, language_code, output_path, model, provider ]"""
        text = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        voice_name = str(args[1]).strip() if len(args) > 1 and args[1] else "Aoede"
        language_code = str(args[2]).strip() if len(args) > 2 and args[2] else ""
        output_path = str(args[3]).strip() if len(args) > 3 and args[3] else ""
        model = str(args[4]).strip() if len(args) > 4 and args[4] else ""
        provider = str(args[5]).strip() if len(args) > 5 and args[5] else ""
        res = _run_coroutine_sync(
            self._get_media_gen_client().generate_audio(
                text=text,
                voice_name=voice_name,
                language_code=language_code,
                model=model,
                provider=provider,
                output_path=output_path,
            )
        )
        if res.get("status") == "success":
            return {
                "status": "success",
                "remarks": f"Generated speech/audio ({res.get('voice', voice_name)}) with {res.get('model')}: {res.get('file_path')}",
                "result": res,
            }
        return {"status": "failed", "remarks": f"Audio generation failed: {res.get('error', 'unknown error')}", "result": res}

    def handle_browser_network_monitor(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_get_api_requests(args)

    def handle_browser_inspect(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_get_inspect_element(args)

    def handle_browser_js_console(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_run_console_script(args)

    def handle_browser_get_tablist(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_get_tab_info(args)

    def handle_browser_navigate(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_navigate_tab(args)

    def handle_browser_opentab(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_navigate_tab(args)

    def handle_browser_openurl(self, args: List[str]) -> Dict[str, Any]:
        url = args[1].strip() if len(args) >= 2 else (args[0].strip() if args else "https://google.com")
        return self.handle_navigate_tab([url])

    def handle_browser_open_new_tab(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_navigate_tab(["https://google.com"])

    def handle_browser_go_back(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_navigate_back(args)

    def handle_browser_refresh_page(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_reload_tab(args)

    def handle_browser_close_tab(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_close_tab(args)

    def handle_browser_tab_create_duplicate(self, args: List[str]) -> Dict[str, Any]:
        return self.handle_duplicate_tab(args)

    # =========================================================================
    # 3. Terminal Tools
    # =========================================================================

    def handle_research(self, args: List[str]) -> Dict[str, Any]:
        """
        research [query]
        Conducts live web research via Google Gemini search grounding (with resilient fallback).
        """
        if not args or not any(str(a).strip() for a in args):
            return {
                "status": "failed",
                "remarks": "Missing research query. Usage: research [query]",
                "result": None,
            }
        query = ", ".join(args).strip().strip("'\"")

        try:
            from core.gemini_client import GeminiClient
            client = GeminiClient()
            res = _run_coroutine_sync(client.research_with_gemini(query))
            status = res.get("status", "success")
            content = str(res.get("content", "") or "")
            if len(content) > 2400:
                content = content[:2400].rstrip() + "\n[... trimmed concise research summary ...]"
            engine = res.get("engine", "google_gemini_search")
            sources = list(res.get("sources", []) or [])[:5]
            preview = (content[:250] + "...") if len(content) > 250 else content
            remarks_text = (
                f"Research completed ({engine}): {preview}"
                if status == "success"
                else f"Research failed ({engine}): {content or 'No live search results returned.'} (Note: research uses Gemini Search Grounding / HTTP fallback and does NOT require Chrome or SamTools extension.)"
            )
            return {
                "status": status,
                "remarks": remarks_text,
                "result": {
                    "query": query,
                    "engine": engine,
                    "content": content,
                    "sources": sources,
                },
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Research failed for '{query}': {str(e)}",
                "result": None,
            }

    def handle_ask_user(
        self,
        args: List[Any],
        cancel_checker: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        ask_user [question, options="", questions_json="", multi_select=false]
        Displays an inline interactive prompt card inside the active SAM Chat or Multi-Agent Room.
        Supports one or multiple questions simultaneously with preset choices and free-text answers.
        Never spawns external OS dialogs or auto-accepts a silent default.
        """
        try:
            from core.ask_user_manager import get_ask_user_manager, normalize_ask_user_questions
        except ImportError:
            from backend.core.ask_user_manager import get_ask_user_manager, normalize_ask_user_questions

        if not args or not any(str(a).strip() for a in args):
            return {
                "status": "failed",
                "remarks": "Missing question. Usage: ask_user [question, options] or ask_user [questions_json]",
                "result": None,
            }

        questions = normalize_ask_user_questions(list(args))
        if not questions:
            return {
                "status": "failed",
                "remarks": "Could not parse any valid question for ask_user.",
                "result": None,
            }

        try:
            mgr = get_ask_user_manager()
            res = mgr.request_input(
                questions=questions,
                timeout=300,
                cancel_checker=cancel_checker if callable(cancel_checker) else None,
            )
            if res.get("status") == "success":
                summary = str(res.get("summary") or "").strip()
                return {
                    "status": "success",
                    "remarks": "User responded to inline prompt card.",
                    "result": summary,
                    "answers": res.get("answers") or {},
                }
            err_summary = str(res.get("summary") or "User cancelled or prompt timed out.").strip()
            return {
                "status": "failed",
                "remarks": err_summary,
                "result": {
                    "cancelled": bool(res.get("cancelled")),
                    "timed_out": bool(res.get("timed_out")),
                    "summary": err_summary,
                },
            }
        except Exception as e:
            logger.error(f"Error in ask_user: {e}")
            return {
                "status": "failed",
                "remarks": f"Failed to get user input: {str(e)}",
                "result": {"summary": f"Error: {str(e)}"},
            }

    def _show_ask_user_dialog(self, question: str, options: List[str], timeout: int = 300) -> str:
        """Routes any direct callers through the inline UI card session manager (zero OS popups)."""
        try:
            from core.ask_user_manager import get_ask_user_manager, normalize_ask_user_questions
        except ImportError:
            from backend.core.ask_user_manager import get_ask_user_manager, normalize_ask_user_questions

        questions = normalize_ask_user_questions([question, options])
        res = get_ask_user_manager().request_input(questions=questions, timeout=timeout)
        return str(res.get("summary") or "(No response entered)")

    def list_script_tools(self) -> List[Dict[str, Any]]:
        """Returns all registered reusable script tools."""
        return load_script_tools()

    def get_script_tool(self, name_or_id: str) -> Optional[Dict[str, Any]]:
        """Finds a registered script tool by exact ID, display name, or normalized name."""
        tools = self.list_script_tools()
        target_norm = normalize_command_name(name_or_id)
        for t in tools:
            if t.get("id") == name_or_id or t.get("name", "").strip().lower() == name_or_id.strip().lower():
                return t
            if normalize_command_name(t.get("name", "")) == target_norm:
                return t
            if normalize_command_name(t.get("id", "")) == target_norm:
                return t
        return None

    def save_script_tool(
        self,
        name: str,
        script: str,
        description: str = "",
        parameters: Optional[List[Any]] = None,
    ) -> Dict[str, Any]:
        """Saves or updates a reusable script tool with parameter definitions."""
        if not name or not name.strip():
            return {"status": "failed", "remarks": "Tool name cannot be empty."}
        if not script or not script.strip():
            return {"status": "failed", "remarks": "Script cannot be empty."}

        clean_name = name.strip()
        tool_id = normalize_command_name(clean_name)

        # Parse default variables from script
        _, script_vars = parse_script_with_variables(script)

        norm_params = []
        if parameters:
            for p in parameters:
                if isinstance(p, dict):
                    p_name = p.get("name", "").strip()
                    p_def = p.get("default", script_vars.get(p_name, ""))
                    p_desc = p.get("description", f"Parameter {p_name}")
                else:
                    p_name = str(p).strip()
                    p_def = script_vars.get(p_name, "")
                    p_desc = f"Parameter {p_name}"
                if p_name:
                    norm_params.append({
                        "name": p_name,
                        "default": p_def,
                        "description": p_desc
                    })
        else:
            # Auto-extract parameters from script variables
            for k, v in script_vars.items():
                norm_params.append({
                    "name": k,
                    "default": v,
                    "description": f"Parameter {k}"
                })

        now = int(time.time())
        tools = self.list_script_tools()
        existing_idx = None
        for idx, t in enumerate(tools):
            if t.get("id") == tool_id or normalize_command_name(t.get("name", "")) == tool_id:
                existing_idx = idx
                break

        tool_record = {
            "id": tool_id,
            "name": clean_name,
            "description": description.strip() or f"Automated reusable tool: {clean_name}",
            "script": script.strip(),
            "parameters": norm_params,
            "created_at": tools[existing_idx].get("created_at", now) if existing_idx is not None else now,
            "updated_at": now,
        }

        if existing_idx is not None:
            tools[existing_idx] = tool_record
        else:
            tools.append(tool_record)

        save_script_tools(tools)
        return {
            "status": "success",
            "remarks": f"Saved reusable tool '{clean_name}' with {len(norm_params)} parameter(s).",
            "tool": tool_record,
        }

    def delete_script_tool(self, name_or_id: str) -> Dict[str, Any]:
        """Deletes a saved script tool."""
        tools = self.list_script_tools()
        target_norm = normalize_command_name(name_or_id)
        original_count = len(tools)
        filtered = [
            t for t in tools
            if t.get("id") != name_or_id
            and t.get("name", "").strip().lower() != name_or_id.strip().lower()
            and normalize_command_name(t.get("name", "")) != target_norm
            and normalize_command_name(t.get("id", "")) != target_norm
        ]

        if len(filtered) == original_count:
            return {"status": "failed", "remarks": f"Tool '{name_or_id}' was not found."}

        save_script_tools(filtered)
        return {"status": "success", "remarks": f"Tool '{name_or_id}' deleted successfully."}

    def handle_run_script(self, args: List[str]) -> Dict[str, Any]:
        """Run_script [script]"""
        if not args or not any(str(a).strip() for a in args):
            return {
                "status": "failed",
                "remarks": "Missing script code. Usage: Run_script [ script ]",
                "result": None,
            }

        script_code = ", ".join(args) if len(args) > 1 else args[0]
        script_code = script_code.strip()

        # Clean enclosing quotes & code blocks
        if script_code.startswith("```"):
            script_code = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", script_code)
        if script_code.endswith("```"):
            script_code = script_code[:-3].strip()

        if (script_code.startswith('"""') and script_code.endswith('"""') and len(script_code) >= 6) or (
            script_code.startswith("'''") and script_code.endswith("'''") and len(script_code) >= 6
        ):
            script_code = script_code[3:-3].strip()
        elif (script_code.startswith('"') and script_code.endswith('"') and len(script_code) >= 2) or (
            script_code.startswith("'") and script_code.endswith("'") and len(script_code) >= 2
        ):
            script_code = script_code[1:-1].strip()

        # Unescape \n and \t if present literally and no raw newlines exist
        if "\\n" in script_code and "\n" not in script_code:
            try:
                script_code = script_code.encode("utf-8").decode("unicode_escape", errors="ignore")
            except Exception:
                pass

        try:
            try:
                from core.workspace import get_sam_workspace_dir
            except ImportError:
                from backend.core.workspace import get_sam_workspace_dir
            ws_dir = str(get_sam_workspace_dir())
            env = dict(os.environ)
            try:
                from core.platform_utils import run_python_snippet
            except ImportError:
                from backend.core.platform_utils import run_python_snippet
            backend_dir = str(Path(__file__).resolve().parents[1])
            existing_pp = env.get("PYTHONPATH", "")
            sep = os.pathsep
            env["PYTHONPATH"] = f"{backend_dir}{sep}{existing_pp}" if existing_pp else backend_dir
            env["SAM_WORKSPACE_DIR"] = ws_dir
            p = run_python_snippet(script_code, cwd=ws_dir, timeout=60.0, env=env)
            is_success = p["returncode"] == 0
            stdout_text = p["stdout"] or ""
            stderr_text = p["stderr"] or ""

            if is_success:
                lines = [l for l in stdout_text.splitlines() if l.strip()]
                preview = (lines[0][:150] + "...") if lines else "Script executed successfully with no output."
                remarks = f"Python script succeeded (exit code 0): {preview}"
            else:
                err_detail = stderr_text.strip() or stdout_text.strip() or f"exit code {p['returncode']}"
                remarks = f"Python script error (code {p['returncode']}): {err_detail[:350]}"

            return {
                "status": "success" if is_success else "failed",
                "remarks": remarks,
                "result": {
                    "stdout": stdout_text,
                    "stderr": stderr_text,
                    "exit_code": p["returncode"],
                },
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "failed",
                "remarks": "Python script execution timed out after 60 seconds.",
                "result": None,
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to run python script: {str(e)}",
                "result": None,
            }

    def execute_script(
        self,
        script_text: str,
        stop_on_failure: bool = True,
        default_delay_ms: int = 500,
        variables: Optional[Dict[str, Any]] = None,
        start_step: int = 1,
    ) -> Dict[str, Any]:
        """
        Executes a multi-line script of text commands sequentially.
        Extracts embedded variable declarations and performs parameter substitution
        prior to executing each command step.
        Supports resuming from an arbitrary start_step (1-based index).
        """
        start_time = time.time()
        raw_commands, script_vars = parse_script_with_variables(script_text)

        merged_vars = dict(script_vars)
        if variables:
            merged_vars.update(variables)

        if "start_step" in merged_vars and str(merged_vars["start_step"]).strip().isdigit():
            try:
                start_step = int(str(merged_vars["start_step"]).strip())
            except Exception:
                pass

        total_steps = len(raw_commands)
        if total_steps == 0:
            return {
                "status": "failed",
                "remarks": "Script is empty or contains only comments/variables.",
                "total_steps": 0,
                "completed_steps": 0,
                "steps": [],
                "duration_sec": 0,
                "bound_variables": merged_vars,
            }

        start_step = max(1, min(start_step, total_steps))
        step_results = []
        completed_count = 0
        all_success = True
        failed_step = None

        for idx, cmd in enumerate(raw_commands, 1):
            cmd_to_run = substitute_command_variables(cmd, merged_vars) if merged_vars else cmd

            if idx < start_step:
                step_results.append({
                    "step_number": idx,
                    "command": cmd_to_run,
                    "raw_command": cmd,
                    "tool": "skipped",
                    "status": "skipped",
                    "remarks": f"Skipped (script execution started at step #{start_step}).",
                    "duration_sec": 0,
                    "result": None,
                })
                completed_count += 1
                continue

            step_res = self.execute_raw_command(cmd_to_run)
            step_status = step_res.get("status", "failed")

            step_res_cleaned = step_res.get("result")
            if isinstance(step_res_cleaned, dict):
                step_res_cleaned = {
                    k: v for k, v in step_res_cleaned.items()
                    if not any(img_key in k.lower() for img_key in ("image", "base64", "jpeg", "png", "screenshot"))
                }
            elif isinstance(step_res_cleaned, str):
                step_res_cleaned = strip_large_data_urls(step_res_cleaned)

            step_info = {
                "step_number": idx,
                "command": cmd_to_run,
                "raw_command": cmd,
                "tool": step_res.get("tool", "unknown"),
                "status": step_status,
                "remarks": strip_large_data_urls(step_res.get("remarks", "")),
                "duration_sec": step_res.get("duration_sec", 0),
                "result": step_res_cleaned,
            }
            step_results.append(step_info)

            if step_status == "success":
                completed_count += 1
            else:
                all_success = False
                failed_step = idx
                if stop_on_failure:
                    break

            if default_delay_ms > 0 and idx < total_steps:
                time.sleep(default_delay_ms / 1000.0)

        total_duration = round(time.time() - start_time, 3)
        overall_status = "success" if all_success else "failed"

        step_output_summaries = []
        for s in step_results:
            step_num = s.get("step_number")
            cmd = s.get("command")
            s_rem = s.get("remarks") or ""
            s_res = s.get("result")
            s_stat = s.get("status", "unknown").upper()

            out_text = ""
            if s_res is not None:
                if isinstance(s_res, dict):
                    clean_res = {
                        k: v for k, v in s_res.items()
                        if not any(img_key in k.lower() for img_key in ("image", "base64", "jpeg", "png", "screenshot"))
                    }
                    out_text = json.dumps(clean_res, indent=2, ensure_ascii=False)
                elif isinstance(s_res, list):
                    out_text = json.dumps(s_res, indent=2, ensure_ascii=False)
                else:
                    out_text = str(s_res)
            elif s_rem:
                out_text = s_rem

            out_text = strip_large_data_urls(out_text)
            out_summary = f"Step #{step_num} [{s_stat}] {cmd}\nOutput: {out_text.strip()}"
            step_output_summaries.append(out_summary)

        detailed_output = "\n\n".join(step_output_summaries)

        if all_success:
            base_remarks = f"Script executed successfully: all {completed_count}/{total_steps} steps succeeded in {total_duration}s."
        else:
            base_remarks = (
                f"Script stopped at Step #{failed_step}/{total_steps} with status FAILED. "
                f"Completed {completed_count}/{total_steps} steps. "
                f"Run inspection tools to diagnose and resume from Step #{failed_step}."
            )

        full_remarks = strip_large_data_urls(f"{base_remarks}\n\n{detailed_output}" if detailed_output else base_remarks)

        return {
            "status": overall_status,
            "remarks": full_remarks,
            "result": detailed_output or base_remarks,
            "failed_step": failed_step,
            "start_step": start_step,
            "total_steps": total_steps,
            "completed_steps": completed_count,
            "steps": step_results,
            "duration_sec": total_duration,
            "bound_variables": merged_vars,
        }

    def handle_toolscript_run(self, args: List[str]) -> Dict[str, Any]:
        """
        toolscript_run [ script, start_step ]
        Executes a sequential script or chained tool calls, reporting step-by-step remarks.
        """
        if not args:
            return {
                "status": "failed",
                "remarks": "Missing script. Usage: toolscript_run [ script, start_step=1 ]",
                "total_steps": 0,
                "completed_steps": 0,
                "steps": [],
            }

        start_step = 1
        script_text = ""
        found_json = False

        raw_combined = " ".join(str(a) for a in args).strip()
        for candidate in (args[0].strip(), raw_combined):
            cand_stripped = candidate.strip()
            if cand_stripped.startswith("[") and cand_stripped.endswith("]"):
                cand_stripped = cand_stripped[1:-1].strip()

            if cand_stripped.startswith("{") and ('"script"' in cand_stripped or "'script'" in cand_stripped):
                try:
                    data = json.loads(cand_stripped)
                    if isinstance(data, dict) and "script" in data:
                        script_text = str(data["script"])
                        if "start_step" in data:
                            try:
                                start_step = int(data["start_step"])
                            except Exception:
                                pass
                        found_json = True
                        break
                except Exception:
                    pass

        if not found_json:
            script_parts = list(args)
            if len(script_parts) > 1:
                last_arg = str(script_parts[-1]).strip()
                step_m = re.match(r"^(?:start_step|step|from_step)?\s*=?\s*(\d+)$", last_arg, re.IGNORECASE)
                if step_m:
                    start_step = int(step_m.group(1))
                    script_parts.pop()

            script_text = "\n".join(script_parts) if len(script_parts) > 1 else script_parts[0]

        script_text = script_text.strip()
        if script_text.startswith("script="):
            script_text = script_text[7:].strip()

        if script_text.startswith("```"):
            script_text = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", script_text)
        if script_text.endswith("```"):
            script_text = script_text[:-3].strip()

        if (script_text.startswith('"""') and script_text.endswith('"""') and len(script_text) >= 6) or (
            script_text.startswith("'''") and script_text.endswith("'''") and len(script_text) >= 6
        ):
            script_text = script_text[3:-3].strip()
        elif (script_text.startswith('"') and script_text.endswith('"') and len(script_text) >= 2) or (
            script_text.startswith("'") and script_text.endswith("'") and len(script_text) >= 2
        ):
            script_text = script_text[1:-1].strip()

        if r"\n" in script_text:
            if "\n" not in script_text:
                script_text = script_text.replace(r"\n", "\n").replace(r"\r", "")
            else:
                script_text = re.sub(r'([\]\)])\\n\s*([A-Za-z0-9_& -]+?\s*[\[\(])', r'\1\n\2', script_text)

        return self.execute_script(script_text=script_text, start_step=start_step)

    def handle_save_script(self, args: List[str]) -> Dict[str, Any]:
        """
        save_script [ name, script, [parameters...] ]
        Saves a script into the custom tools library so it can be called as a custom tool.
        """
        if not args:
            return {
                "status": "failed",
                "remarks": "Missing tool name. Usage: save_script [ name, script, parameters ]",
            }

        tool_name = args[0].strip()
        script_text = args[1].strip() if len(args) > 1 else ""
        params = args[2:] if len(args) > 2 else None

        if not script_text:
            return {
                "status": "failed",
                "remarks": f"Cannot save tool '{tool_name}' with empty script body.",
            }

        return self.save_script_tool(name=tool_name, script=script_text, parameters=params)

    def execute_script_tool(
        self,
        name_or_id: str,
        params_dict: Optional[Dict[str, Any]] = None,
        args_list: Optional[List[Any]] = None,
        stop_on_failure: bool = True,
        default_delay_ms: int = 500,
    ) -> Dict[str, Any]:
        """
        Executes a saved script tool with merged parameters (defaults + keyword overrides + positional args).
        """
        tool = self.get_script_tool(name_or_id)
        if not tool:
            return {
                "status": "failed",
                "remarks": f"Saved script tool '{name_or_id}' was not found. Use list_tools [] to view available tools.",
                "total_steps": 0,
                "completed_steps": 0,
                "steps": [],
                "duration_sec": 0,
            }

        # 1. Parse script default variables
        _, script_vars = parse_script_with_variables(tool["script"])
        merged_vars = dict(script_vars)

        # 2. Add defaults from tool metadata if not in script_vars
        for p in tool.get("parameters", []):
            p_name = p.get("name")
            if p_name and p_name not in merged_vars and "default" in p:
                merged_vars[p_name] = p["default"]

        # 3. Apply passed params dictionary
        if params_dict:
            merged_vars.update(params_dict)

        # 4. Apply passed positional / key=value arguments
        if args_list:
            param_names = [p.get("name") for p in tool.get("parameters", []) if p.get("name")]
            if not param_names:
                param_names = list(merged_vars.keys())

            pos_idx = 0
            for arg in args_list:
                arg_str = str(arg).strip()
                if "=" in arg_str and not (arg_str.startswith('"') or arg_str.startswith("'")):
                    k, v = arg_str.split("=", 1)
                    k = k.strip()
                    v = v.strip().strip("\"'")
                    merged_vars[k] = v
                else:
                    if pos_idx < len(param_names):
                        p_name = param_names[pos_idx]
                        merged_vars[p_name] = arg_str.strip("\"'")
                        pos_idx += 1

        exec_res = self.execute_script(
            script_text=tool["script"],
            stop_on_failure=stop_on_failure,
            default_delay_ms=default_delay_ms,
            variables=merged_vars,
        )
        exec_res["tool_name"] = tool["name"]
        exec_res["tool_id"] = tool.get("id")
        return exec_res

    def handle_save_memory(self, args: List[str]) -> Dict[str, Any]:
        """
        save_memory [ text, category='durable_fact', entities=None ]
        Saves the text directly into HippoGraph / EpisodicMemory as a permanent memory node.
        """
        if not args or not str(args[0]).strip():
            return {
                "status": "failed",
                "remarks": "Missing text. Usage: save_memory [ text ]",
                "result": None,
            }

        text = str(args[0]).strip()
        category = "durable_fact"
        if len(args) > 1 and str(args[1]).strip():
            category = str(args[1]).strip()

        entities = ["User", "SAM"]
        if len(args) > 2 and str(args[2]).strip():
            entities = [e.strip() for e in str(args[2]).split(",") if e.strip()]
        else:
            words = [w.strip('.,;:"\'()[]{}') for w in text.split()]
            cap_words = [w for w in words if w.istitle() and len(w) > 2 and w not in ("User", "The", "This", "That", "When", "What", "Where", "How")]
            entities.extend(cap_words[:5])
            entities = list(dict.fromkeys(entities))

        try:
            from memory.episodic_graph import EpisodicMemory
            ep = EpisodicMemory()
            meta = {
                "category": category,
                "source": "save_memory_tool",
                "created_at": time.time(),
                "entities": entities,
            }
            ep_id = ep.store(content=text, entities=entities, metadata=meta)
            return {
                "status": "success",
                "remarks": f"Memory saved directly into HippoGraph (ID: {ep_id[:8]}...): '{text}'",
                "result": {
                    "id": ep_id,
                    "content": text,
                    "category": category,
                    "entities": entities,
                },
                "id": ep_id,
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to save memory into HippoGraph: {str(e)}",
                "result": None,
            }

    def handle_save_skill(self, args: List[str]) -> Dict[str, Any]:
        """
        save_skill [ text ]
        Saves a newly learned skill in plain text directly into HippoGraph Skill Memory.
        Whenever SAM learns something new, he saves it as a skill (without any name or description, just simple plain text).
        """
        if not args or not any(str(a).strip() for a in args):
            return {
                "status": "failed",
                "remarks": "Missing skill text. Usage: save_skill [ text of learned skill ]",
                "result": None,
            }

        if len(args) == 1:
            skill_text = str(args[0]).strip()
        else:
            skill_text = " ".join(str(a).strip() for a in args if str(a).strip())

        try:
            try:
                from memory.skill_graph import SkillMemory
            except ImportError:
                from backend.memory.skill_graph import SkillMemory

            sm = SkillMemory()
            skill_id = sm.store(content=skill_text, metadata={"source": "save_skill_tool"})
            return {
                "status": "success",
                "remarks": f"Skill saved into HippoGraph Skill Memory (ID: {skill_id[:8]}...): '{skill_text}'",
                "result": {
                    "id": skill_id,
                    "content": skill_text,
                },
                "id": skill_id,
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to save skill into Skill Memory: {str(e)}",
                "result": None,
            }

    def handle_compact_context(self, args: List[str]) -> Dict[str, Any]:
        """
        compact_context [ preserve_steps=4 ]
        Compacts earlier context steps into a large, detailed chronological summary using Gemini,
        preserving the 3-4 most recent steps intact.
        """
        preserve = 4
        if args and str(args[0]).strip().isdigit():
            preserve = max(1, min(10, int(str(args[0]).strip())))

        try:
            try:
                from core.context_window_system import get_context_window_manager
                from core.gemini_client import GeminiClient
            except ImportError:
                from backend.core.context_window_system import get_context_window_manager
                from backend.core.gemini_client import GeminiClient

            mgr = get_context_window_manager()
            gemini = GeminiClient()

            import asyncio
            import concurrent.futures
            try:
                res = asyncio.run(mgr.auto_ai_compact(gemini, preserve_count=preserve))
            except RuntimeError:
                pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
                try:
                    fut = pool.submit(asyncio.run, mgr.auto_ai_compact(gemini, preserve_count=preserve))
                    res = fut.result(timeout=10.0)
                except Exception:
                    res = False
                finally:
                    pool.shutdown(wait=False, cancel_futures=True)
            except Exception as e:
                res = False

            if res:
                return {
                    "status": "success",
                    "remarks": f"Context successfully compacted using Gemini. Earlier steps converted into a large detailed summary in previous_context_summary, preserving the {preserve} most recent steps.",
                    "result": {"compacted": True, "preserved_steps": preserve},
                }
            else:
                return {
                    "status": "success",
                    "remarks": f"Context compaction evaluated. Active steps already within limit or <= {preserve} steps present.",
                    "result": {"compacted": False, "preserved_steps": preserve},
                }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Context compaction failed: {str(e)}",
                "result": None,
            }

    def handle_terminal_command(self, args: List[str]) -> Dict[str, Any]:
        """terminal_command [ command ]
        Executes shell command in bash and returns bounded stdout/stderr (spilling oversized output).
        """
        if not args or not str(args[0]).strip():
            return {
                "status": "failed",
                "remarks": "Missing command. Usage: terminal_command [ command ]",
                "result": None,
            }
        cmd = str(args[0]).strip()
        try:
            try:
                from core.workspace import get_sam_workspace_dir
            except ImportError:
                from backend.core.workspace import get_sam_workspace_dir
            ws_dir = str(get_sam_workspace_dir())
            env = dict(os.environ)
            env["SAM_WORKSPACE_DIR"] = ws_dir
            try:
                from automation.os_desktop_compat import default_shell_executable
            except ImportError:
                from backend.automation.os_desktop_compat import default_shell_executable
            try:
                from core.platform_utils import subprocess_kwargs
            except ImportError:
                from backend.core.platform_utils import subprocess_kwargs
            p = subprocess.run(
                cmd,
                shell=True,
                capture_output=True,
                text=True,
                timeout=60,
                executable=default_shell_executable(),
                cwd=ws_dir,
                env=env,
                **subprocess_kwargs(),
            )
            out = p.stdout.strip()
            err = p.stderr.strip()
            status = "success" if p.returncode == 0 else "failed"
            raw_text = out if out else (err if err else "(Command executed with no output)")
            if out and err:
                raw_text = f"{out}\n\n[STDERR]:\n{err}"

            try:
                from automation.extended_tools import cap_and_spill_output
            except ImportError:
                from backend.automation.extended_tools import cap_and_spill_output

            bounded_text, spill_path = cap_and_spill_output(
                "terminal", raw_text, head_chars=3500, tail_chars=1500, threshold_chars=5500
            )
            remarks = f"Command exited with code {p.returncode}."
            if spill_path:
                remarks += f" Full output ({len(raw_text):,} chars) saved to '{spill_path}'."

            return {
                "status": status,
                "remarks": remarks,
                "result": bounded_text,
                "returncode": p.returncode,
                "spill_path": spill_path,
                "output": bounded_text,
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "failed",
                "remarks": f"Command timed out after 60s: '{cmd}'",
                "result": None,
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Execution error: {str(e)}",
                "result": None,
            }

    def handle_notepad(self, args: List[str]) -> Dict[str, Any]:
        """notepad [action, section, content]
        Persistent task notepad pinned in working_artifacts across turns and messages.
        Actions: write | append | read | clear (or shorthand: notepad [section, content]).
        """
        try:
            try:
                from core.context_window_system import get_context_window_manager
            except ImportError:
                from backend.core.context_window_system import get_context_window_manager
            notepad_path = get_context_window_manager().base_dir / "notepad.json"
        except Exception:
            notepad_path = Path.home() / ".sam" / "context" / "notepad.json"
        notepad_path.parent.mkdir(parents=True, exist_ok=True)
        notes: Dict[str, str] = {}
        if notepad_path.exists():
            try:
                loaded = json.loads(notepad_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    notes = {str(k): str(v) for k, v in loaded.items()}
            except Exception:
                notes = {}

        if not args or not any(str(a).strip() for a in args):
            return {
                "status": "success",
                "remarks": f"Notepad has {len(notes)} section(s).",
                "result": {"notes": notes},
                "output": json.dumps(notes, indent=2, ensure_ascii=False) if notes else "(Notepad is empty)",
            }

        a0 = str(args[0]).strip().lower()
        actions = {"write", "set", "append", "add", "read", "get", "clear", "delete"}
        if a0 in actions:
            action = a0
            section = str(args[1]).strip() if len(args) > 1 and str(args[1]).strip() else "general"
            content = ", ".join(str(x) for x in args[2:]).strip() if len(args) > 2 else ""
        else:
            action = "write"
            section = str(args[0]).strip()
            content = ", ".join(str(x) for x in args[1:]).strip() if len(args) > 1 else ""
            if not content:
                action = "read"

        if action in ("read", "get"):
            if len(args) == 1 or section == "all":
                return {
                    "status": "success",
                    "remarks": f"Read all {len(notes)} notepad section(s).",
                    "result": {"notes": notes},
                    "output": json.dumps(notes, indent=2, ensure_ascii=False) if notes else "(Notepad is empty)",
                }
            val = notes.get(section, "")
            return {
                "status": "success",
                "remarks": f"Notepad section '{section}'." if val else f"Notepad section '{section}' is empty.",
                "result": {"section": section, "content": val},
                "output": val or "(empty)",
            }

        if action in ("clear", "delete"):
            if len(args) == 1 or section == "all":
                notes.clear()
                notepad_path.write_text("{}", encoding="utf-8")
                return {
                    "status": "success",
                    "remarks": "Cleared all notepad sections.",
                    "result": {"notes": {}},
                }
            notes.pop(section, None)
            notepad_path.write_text(json.dumps(notes, indent=2, ensure_ascii=False), encoding="utf-8")
            return {
                "status": "success",
                "remarks": f"Cleared notepad section '{section}'.",
                "result": {"section": section, "notes": notes},
            }

        if not content:
            return {
                "status": "failed",
                "remarks": f"Missing content for notepad {action}. Usage: notepad [{action}, section, content]",
                "result": None,
            }

        if action in ("append", "add") and section in notes and notes[section].strip():
            notes[section] = f"{notes[section].rstrip()}\n{content}"
        else:
            notes[section] = content

        # Bound total notepad size to keep pinned context lean (~6,000 chars total)
        if len(notes[section]) > 2500:
            notes[section] = notes[section][-2500:]

        notepad_path.write_text(json.dumps(notes, indent=2, ensure_ascii=False), encoding="utf-8")
        return {
            "status": "success",
            "remarks": f"Saved notepad section '{section}' ({len(notes[section])} chars).",
            "result": {"section": section, "content": notes[section], "notes": notes},
        }

    def handle_live_search(self, args: List[str]) -> Dict[str, Any]:
        """live_search [query, max_results=5] - Real-time web search for latest info during Live & Chat."""
        if not args or not any(str(a).strip() for a in args):
            return {
                "status": "failed",
                "remarks": "Missing live_search query.",
                "result": None,
            }
        query = str(args[0]).strip().strip("'\"")
        max_results = 5
        if len(args) > 1 and str(args[1]).strip():
            try:
                max_results = max(1, min(10, int(float(str(args[1]).strip()))))
            except Exception:
                pass
        try:
            from core.gemini_client import GeminiClient
            client = GeminiClient()
            res = _run_coroutine_sync(client.research_with_gemini(query))
            content = str(res.get("content", "") or "")
            if len(content) > 2200:
                content = content[:2200].rstrip() + "\n[... summarized ...]"
            sources = list(res.get("sources", []) or [])[:max_results]
            engine = res.get("engine", "google_gemini_search")
            source_lines = "\n".join(
                f"- {s.get('title') or s.get('url')}: {s.get('url')}"
                for s in sources
                if s.get("url")
            )
            combined = content if not source_lines else f"{content}\n\nSources:\n{source_lines}"
            st_val = res.get("status", "success")
            if st_val != "success":
                combined = f"{combined} (Note: live_search runs without Chrome extension.)"
            return {
                "status": st_val,
                "remarks": combined,
                "result": {
                    "query": query,
                    "engine": engine,
                    "content": content,
                    "sources": sources,
                },
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Live search failed for '{query}': {str(e)}",
                "result": None,
            }

    def handle_notepad_live(self, args: List[str]) -> Dict[str, Any]:
        """notepad_live [action, content, file_name, line_number, end_line, table_json, graph_json, listen_and_note]"""
        try:
            from core.live_notepad import get_live_notepad_manager
        except ImportError:
            from backend.core.live_notepad import get_live_notepad_manager

        mgr = get_live_notepad_manager()
        action = str(args[0]).strip().lower() if len(args) > 0 and args[0] is not None else "open"
        content = str(args[1]) if len(args) > 1 and args[1] is not None else ""
        file_name = str(args[2]).strip() if len(args) > 2 and args[2] is not None and str(args[2]).strip() else None
        line_number: Optional[int] = None
        if len(args) > 3 and str(args[3]).strip():
            try:
                line_number = int(float(str(args[3]).strip()))
            except Exception:
                line_number = None
        end_line: Optional[int] = None
        if len(args) > 4 and str(args[4]).strip():
            try:
                end_line = int(float(str(args[4]).strip()))
            except Exception:
                end_line = None
        table_json_str = str(args[5]).strip() if len(args) > 5 and args[5] is not None else ""
        graph_json_str = str(args[6]).strip() if len(args) > 6 and args[6] is not None else ""
        listen_flag: Optional[bool] = None
        if len(args) > 7 and str(args[7]).strip():
            listen_flag = str(args[7]).strip().lower() in ("true", "1", "yes", "on")

        try:
            if action == "open":
                snap = mgr.open_note(file_name=file_name, title=content or None, listen_and_note=listen_flag)
                return {
                    "status": "success",
                    "remarks": f"Opened Live Notepad '{snap['active_file']}' (auto-saving at {snap['active_path']}).",
                    "result": snap,
                }
            if action == "set_listen_and_note":
                enabled = True if listen_flag is None else listen_flag
                snap = mgr.set_listen_and_note(enabled=enabled, file_name=file_name)
                if content.strip():
                    snap = mgr.append_text(content, file_name=file_name)
                return {
                    "status": "success",
                    "remarks": f"Listen & Note mode {'ENABLED' if enabled else 'DISABLED'} on {snap['active_file']} ({snap['active_path']}).",
                    "result": snap,
                }
            if action == "read":
                snap = mgr.get_state()
                return {
                    "status": "success",
                    "remarks": f"Note '{snap['active_file']}' ({snap['line_count']} lines):\n{snap['content'][:2000]}",
                    "result": snap,
                }
            if action == "list_notes":
                notes = mgr.list_notes()
                summary = "\n".join(f"- {n['file_name']}: {n.get('preview', '')}" for n in notes[:20])
                return {
                    "status": "success",
                    "remarks": f"Found {len(notes)} note file(s) in {mgr.notes_dir}:\n{summary}",
                    "result": {"notes": notes, "notes_dir": str(mgr.notes_dir)},
                }
            if action == "load_note":
                target = file_name or content.strip()
                if not target:
                    return {"status": "failed", "remarks": "Missing file_name to load.", "result": None}
                snap = mgr.load_note(target)
                return {
                    "status": "success",
                    "remarks": f"Loaded note '{snap['active_file']}' ({snap['line_count']} lines).",
                    "result": snap,
                }
            if action == "write_html":
                if not content.strip():
                    return {"status": "failed", "remarks": "Missing HTML content for write_html.", "result": None}
                snap = mgr.write_html(content, file_name=file_name)
                return {
                    "status": "success",
                    "remarks": f"Rendered HTML design in Live Notepad '{snap['active_file']}' (saved at {snap['active_path']}).",
                    "result": snap,
                }
            if action == "append":
                if not content.strip():
                    return {"status": "failed", "remarks": "Missing content to append.", "result": None}
                snap = mgr.append_text(content, file_name=file_name)
                return {
                    "status": "success",
                    "remarks": f"Appended to '{snap['active_file']}' (lines {snap.get('last_edited_lines')}, saved at {snap['active_path']}).",
                    "result": snap,
                }
            if action == "replace_line":
                if line_number is None:
                    return {"status": "failed", "remarks": "Missing line_number for replace_line.", "result": None}
                snap = mgr.replace_line(line_number, content, file_name=file_name)
                return {
                    "status": "success",
                    "remarks": f"Updated line {line_number} in '{snap['active_file']}' (auto-saved).",
                    "result": snap,
                }
            if action == "edit_lines":
                if line_number is None:
                    return {"status": "failed", "remarks": "Missing line_number (start_line) for edit_lines.", "result": None}
                snap = mgr.edit_lines(line_number, end_line, content, file_name=file_name)
                return {
                    "status": "success",
                    "remarks": f"Edited lines {line_number}..{end_line or line_number} in '{snap['active_file']}' (auto-saved).",
                    "result": snap,
                }
            if action == "insert_table":
                raw_tbl = table_json_str or content
                tbl = json.loads(raw_tbl) if raw_tbl.strip().startswith("{") else {}
                headers = tbl.get("headers") or []
                rows = tbl.get("rows") or []
                title = tbl.get("title")
                snap = mgr.insert_table(headers=headers, rows=rows, title=title, file_name=file_name)
                return {
                    "status": "success",
                    "remarks": f"Inserted table into '{snap['active_file']}' ({len(rows)} row(s), auto-saved).",
                    "result": snap,
                }
            if action == "insert_graph":
                raw_gr = graph_json_str or content
                gr = json.loads(raw_gr) if raw_gr.strip().startswith("{") else {"kind": "mermaid", "mermaid_code": raw_gr}
                snap = mgr.insert_graph(
                    kind=gr.get("kind", "bar"),
                    title=gr.get("title", "Chart"),
                    mermaid_code=gr.get("mermaid_code"),
                    labels=gr.get("labels"),
                    values=gr.get("values"),
                    series=gr.get("series"),
                    file_name=file_name,
                )
                return {
                    "status": "success",
                    "remarks": f"Inserted {gr.get('kind', 'chart')} graph into '{snap['active_file']}' (auto-saved).",
                    "result": snap,
                }
            if action == "set_content":
                snap = mgr.set_content(content, file_name=file_name)
                return {
                    "status": "success",
                    "remarks": f"Saved full content to '{snap['active_file']}' ({snap['line_count']} lines).",
                    "result": snap,
                }
            if action == "clear":
                snap = mgr.clear_note(file_name=file_name)
                return {
                    "status": "success",
                    "remarks": f"Cleared '{snap['active_file']}'.",
                    "result": snap,
                }
            return {"status": "failed", "remarks": f"Unknown notepad_live action '{action}'.", "result": None}
        except Exception as e:
            return {"status": "failed", "remarks": f"notepad_live error: {str(e)}", "result": None}

    def handle_save_implementation_plan(
        self,
        args: List[str],
        wait_for_approval: Optional[bool] = None,
        cancel_checker: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """save_implementation_plan [title, steps_json, target_files, plan_id?]"""
        try:
            from core.live_notepad import get_implementation_plan_manager, get_plan_wait_context
        except ImportError:
            from backend.core.live_notepad import get_implementation_plan_manager, get_plan_wait_context

        if not args or not str(args[0]).strip():
            return {"status": "failed", "remarks": "Missing title. Usage: save_implementation_plan [title, steps_json, target_files]", "result": None}
        title = str(args[0]).strip()
        steps_json = args[1] if len(args) > 1 else "[]"
        target_files = args[2] if len(args) > 2 else "[]"
        plan_id = str(args[3]).strip() if len(args) > 3 and args[3] is not None and str(args[3]).strip() else None

        wait_ctx = get_plan_wait_context()
        eff_wait = bool(wait_ctx.get("wait_for_approval")) if wait_for_approval is None else bool(wait_for_approval)
        eff_cancel = cancel_checker or wait_ctx.get("cancel_checker")
        eff_chat_id = str(wait_ctx.get("chat_id") or "").strip() or None

        try:
            mgr = get_implementation_plan_manager()
            plan = mgr.save_plan(
                title=title,
                steps_json=steps_json,
                target_files=target_files,
                plan_id=plan_id,
                status="pending_approval" if eff_wait else "draft",
                chat_id=eff_chat_id,
                awaiting_approval=eff_wait,
            )
            if eff_wait:
                approval = mgr.request_approval(
                    plan["plan_id"],
                    timeout=600.0,
                    cancel_checker=eff_cancel,
                )
                latest_plan = mgr.get_plan(plan_id=plan["plan_id"], include_inactive=True) or plan
                if approval.get("cancelled"):
                    return {
                        "status": "cancelled",
                        "remarks": f"Implementation plan '{latest_plan['title']}' cancelled before approval: {approval.get('feedback') or 'stopped by user'}.",
                        "result": latest_plan,
                    }
                if approval.get("approved"):
                    steps_summary = "; ".join(
                        f"{s.get('index')}. {s.get('title')}" for s in (latest_plan.get("steps") or [])
                    )
                    fb = approval.get("feedback", "").strip()
                    fb_note = f" User note: {fb}." if fb else ""
                    return {
                        "status": "success",
                        "remarks": (
                            f"Dev APPROVED implementation plan '{latest_plan['title']}' (ID: {latest_plan['plan_id']}, "
                            f"markdown: {latest_plan.get('markdown_path', '')}).{fb_note} "
                            f"Approved steps: {steps_summary}. "
                            "Execute each step in order and update live status via "
                            "`update_implementation_plan(plan_id=..., operation='set_step_status', step_index=N, step_status='in_progress'|'done'|'failed')`, "
                            "then mark the plan completed (`status='completed'`) when finished."
                        ),
                        "result": latest_plan,
                    }
                fb = approval.get("feedback", "").strip()
                return {
                    "status": "needs_revision",
                    "remarks": (
                        f"Dev did NOT approve implementation plan '{latest_plan['title']}' yet and requested changes"
                        + (f": {fb}" if fb else ".")
                        + " Update the plan using `update_implementation_plan` or reply directly without starting implementation."
                    ),
                    "result": latest_plan,
                }

            return {
                "status": "success",
                "remarks": (
                    f"Saved implementation plan '{plan['title']}' (ID: {plan['plan_id']}, "
                    f"{len(plan['steps'])} steps, {len(plan['target_files'])} target files, md={plan.get('markdown_path', '')}). "
                    "Stop and wait for Dev's approval before executing implementation steps."
                ),
                "result": plan,
            }
        except Exception as e:
            return {"status": "failed", "remarks": f"save_implementation_plan failed: {str(e)}", "result": None}

    def handle_update_implementation_plan(self, args: List[str]) -> Dict[str, Any]:
        """update_implementation_plan [plan_id, title, steps_json, target_files, operation, step_index, step_text, status, step_status]"""
        try:
            from core.live_notepad import get_implementation_plan_manager
        except ImportError:
            from backend.core.live_notepad import get_implementation_plan_manager

        plan_id = str(args[0]).strip() if len(args) > 0 and args[0] is not None and str(args[0]).strip() else None
        title = str(args[1]).strip() if len(args) > 1 and args[1] is not None and str(args[1]).strip() else None
        steps_json = args[2] if len(args) > 2 and args[2] is not None and str(args[2]).strip() else None
        target_files = args[3] if len(args) > 3 and args[3] is not None and str(args[3]).strip() else None
        operation = str(args[4]).strip() if len(args) > 4 and args[4] is not None and str(args[4]).strip() else None
        step_index: Optional[int] = None
        if len(args) > 5 and args[5] is not None and str(args[5]).strip():
            try:
                step_index = int(float(str(args[5]).strip()))
            except Exception:
                step_index = None
        step_text = str(args[6]) if len(args) > 6 and args[6] is not None and str(args[6]).strip() else None
        status = str(args[7]).strip() if len(args) > 7 and args[7] is not None and str(args[7]).strip() else None
        step_status = str(args[8]).strip() if len(args) > 8 and args[8] is not None and str(args[8]).strip() else None

        try:
            mgr = get_implementation_plan_manager()
            plan = mgr.update_plan(
                plan_id=plan_id,
                title=title,
                steps_json=steps_json,
                target_files=target_files,
                operation=operation,
                step_index=step_index,
                step_text=step_text,
                status=status,
                step_status=step_status,
            )
            return {
                "status": "success",
                "remarks": (
                    f"Updated implementation plan '{plan['title']}' (v{plan['version']}, "
                    f"status={plan['status']}, {len(plan['steps'])} steps)."
                ),
                "result": plan,
            }
        except Exception as e:
            return {"status": "failed", "remarks": f"update_implementation_plan failed: {str(e)}", "result": None}

    def handle_get_memories(self, args: List[str]) -> Dict[str, Any]:
        """get_memories [ query=None ]
        Recalls stored memories from HippoGraph episodic memory.
        """
        query = args[0].strip() if args and str(args[0]).strip() else ""
        try:
            from memory.episodic_graph import EpisodicMemory
            ep = EpisodicMemory()
            if query:
                results = ep.recall(query, top_k=10)
            else:
                results = ep.get_history(limit=10)
            formatted = []
            for r in results:
                content = r.get("content", "") or r.get("summary", "")
                cat = r.get("metadata", {}).get("category", "memory")
                formatted.append(f"[{cat}] {content}")
            return {
                "status": "success",
                "remarks": f"Recalled {len(formatted)} memory node(s) from HippoGraph.",
                "result": {
                    "query": query,
                    "memories": formatted,
                    "raw": results,
                },
                "output": "\n".join(formatted) if formatted else "(No memories found)",
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Error recalling memories from HippoGraph: {str(e)}",
                "result": None,
            }

    # --- Phase 2: SAM Automations Integration Handlers ---
    def handle_search_automations(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_search_automations

        return exec_search_automations(args)

    def handle_run_node_tool(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_run_node_tool

        return exec_run_node_tool(args, _run_coroutine_sync)

    def handle_test_node_addon(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_run_node_tool

        return exec_run_node_tool(args, _run_coroutine_sync)

    def handle_run_samscript_tool(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_run_samscript_tool

        return exec_run_samscript_tool(args, _run_coroutine_sync)

    def handle_list_samscripts(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_list_samscripts

        return exec_list_samscripts(args)

    def handle_get_samscript(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_get_samscript

        return exec_get_samscript(args)

    def handle_save_samscript(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_save_samscript

        res = exec_save_samscript(args)
        if res.get("status") == "success":
            try:
                from core.live_notepad import get_live_event_hub
                get_live_event_hub().emit("workflow_updated", {"result": res.get("result")})
            except Exception:
                pass
        return res

    def handle_list_node_addons(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_list_node_addons

        return exec_list_node_addons(args)

    def handle_create_or_update_node_addon(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_create_or_update_node_addon

        res = exec_create_or_update_node_addon(args)
        if res.get("status") == "success":
            try:
                from core.live_notepad import get_live_event_hub
                get_live_event_hub().emit("addons_updated", {"result": res.get("result")})
            except Exception:
                pass
        return res

    def handle_save_auth_profile(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_save_auth_profile

        return exec_save_auth_profile(args)

    def handle_list_auth_profiles(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_list_auth_profiles

        return exec_list_auth_profiles(args)

    def handle_capture_auth_profile(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_capture_auth_profile

        return exec_capture_auth_profile(args)

    def handle_register_mcp_server_nodes(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_register_mcp_server_nodes

        res = exec_register_mcp_server_nodes(args, _run_coroutine_sync)
        if res.get("status") == "success":
            try:
                from core.live_notepad import get_live_event_hub
                get_live_event_hub().emit("addons_updated", {"result": res.get("result")})
            except Exception:
                pass
        return res

    def handle_generate_api_nodes(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_generate_api_nodes

        res = exec_generate_api_nodes(args)
        if res.get("status") == "success":
            try:
                from core.live_notepad import get_live_event_hub
                get_live_event_hub().emit("addons_updated", {"result": res.get("result")})
            except Exception:
                pass
        return res

    def handle_install_node_dependency(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_install_node_dependency

        return exec_install_node_dependency(args)

    def handle_generate_cli_nodes(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_generate_cli_nodes

        res = exec_generate_cli_nodes(args)
        if res.get("status") == "success":
            try:
                from core.live_notepad import get_live_event_hub
                get_live_event_hub().emit("addons_updated", {"result": res.get("result")})
            except Exception:
                pass
        return res

    def handle_validate_samscript(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_validate_samscript

        return exec_validate_samscript(args)

    def handle_list_subagents(self, args: List[str]) -> Dict[str, Any]:
        from subagents.sam_tools import exec_list_subagents

        return exec_list_subagents(args)

    def handle_get_subagent(self, args: List[str]) -> Dict[str, Any]:
        from subagents.sam_tools import exec_get_subagent

        return exec_get_subagent(args)

    def handle_create_subagent(self, args: List[str]) -> Dict[str, Any]:
        from subagents.sam_tools import exec_create_subagent

        return exec_create_subagent(args)

    def handle_update_subagent(self, args: List[str]) -> Dict[str, Any]:
        from subagents.sam_tools import exec_update_subagent

        return exec_update_subagent(args)

    def handle_run_subagent(self, args: List[str]) -> Dict[str, Any]:
        from subagents.sam_tools import exec_run_subagent

        return exec_run_subagent(args, _run_coroutine_sync)

    def handle_create_project(self, args: List[str]) -> Dict[str, Any]:
        from subagents.sam_tools import exec_create_project

        return exec_create_project(args)

    def handle_list_projects(self, args: List[str]) -> Dict[str, Any]:
        from subagents.sam_tools import exec_list_projects

        return exec_list_projects(args)

    def handle_post_team_message(self, args: List[str]) -> Dict[str, Any]:
        from subagents.sam_tools import exec_post_team_message

        return exec_post_team_message(args, _run_coroutine_sync)

    def handle_ingest_subagent_dataset(self, args: List[str]) -> Dict[str, Any]:
        from subagents.sam_tools import exec_ingest_subagent_dataset

        return exec_ingest_subagent_dataset(args)

    def handle_list_trigger_bindings(self, args: List[str]) -> Dict[str, Any]:
        from channels.sam_tools import exec_list_trigger_bindings

        return exec_list_trigger_bindings(args)

    def handle_create_trigger_binding(self, args: List[str]) -> Dict[str, Any]:
        from channels.sam_tools import exec_create_or_update_trigger_binding

        return exec_create_or_update_trigger_binding(args, _run_coroutine_sync)

    def handle_simulate_trigger_message(self, args: List[str]) -> Dict[str, Any]:
        from channels.sam_tools import exec_simulate_trigger_message

        return exec_simulate_trigger_message(args, _run_coroutine_sync)

    def handle_get_channel_chats(self, args: List[str]) -> Dict[str, Any]:
        from channels.sam_tools import exec_get_channel_chats

        return exec_get_channel_chats(args)

    def handle_export_automation_app(self, args: List[str]) -> Dict[str, Any]:
        from automations.sam_chat_tools import exec_export_automation_app

        return exec_export_automation_app(args)

    # --- Timer & Alarm Auto-Wakeup Handlers ---
    def handle_set_timer(self, args: List[str]) -> Dict[str, Any]:
        """set_timer [seconds, goal, wakeup_prompt]"""
        if not args or not str(args[0]).strip():
            return {
                "status": "failed",
                "remarks": "Missing duration in seconds. Usage: set_timer [seconds, goal, wakeup_prompt]",
                "result": None,
            }
        raw_sec = str(args[0]).strip().lower().rstrip("s")
        try:
            seconds = float(raw_sec)
        except ValueError:
            return {
                "status": "failed",
                "remarks": f"Invalid seconds value '{args[0]}'. Provide a number of seconds (e.g. 5 or 60).",
                "result": None,
            }
        goal = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
        wakeup_prompt = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""
        try:
            from automation.scheduler_tools import scheduler_tools
        except ImportError:
            from backend.automation.scheduler_tools import scheduler_tools
        res = scheduler_tools.set_timer(
            seconds=seconds,
            reason=goal,
            auto_wakeup=True,
            wakeup_prompt=wakeup_prompt,
            goal=goal,
        )
        t_obj = res.get("timer") or {}
        return {
            "status": "success" if res.get("success") else "failed",
            "remarks": (
                f"Timer set for {int(t_obj.get('duration_seconds', seconds))}s (ID: {t_obj.get('id')}, Goal: '{t_obj.get('goal') or t_obj.get('label')}'). "
                + (
                    "SAM will execute the follow-up task automatically when time expires."
                    if wakeup_prompt
                    else "SAM will notify you in chat as soon as the timer finishes."
                )
            ),
            "result": res,
            "timer": t_obj,
        }

    def handle_cancel_timer(self, args: List[str]) -> Dict[str, Any]:
        """cancel_timer [timer_id]"""
        timer_id = str(args[0]).strip() if args and str(args[0]).strip() else None
        try:
            from automation.scheduler_tools import scheduler_tools
        except ImportError:
            from backend.automation.scheduler_tools import scheduler_tools
        res = scheduler_tools.cancel_timer(timer_id=timer_id)
        return {
            "status": "success" if res.get("success") else "failed",
            "remarks": str(res.get("message") or ""),
            "result": res,
        }

    def handle_set_alarm(self, args: List[str]) -> Dict[str, Any]:
        """set_alarm [time, goal, wakeup_prompt]"""
        if not args or not str(args[0]).strip():
            return {
                "status": "failed",
                "remarks": "Missing time. Usage: set_alarm [time, goal, wakeup_prompt] (e.g. '17:30', '5:00 PM', 'in 10 minutes')",
                "result": None,
            }
        time_str = str(args[0]).strip()
        goal = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
        wakeup_prompt = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""
        try:
            from automation.scheduler_tools import scheduler_tools
        except ImportError:
            from backend.automation.scheduler_tools import scheduler_tools
        res = scheduler_tools.set_alarm(
            time_str=time_str,
            reason=goal,
            auto_wakeup=True,
            wakeup_prompt=wakeup_prompt,
            goal=goal,
        )
        a_obj = res.get("alarm") or {}
        return {
            "status": "success" if res.get("success") else "failed",
            "remarks": (
                f"Alarm scheduled for {a_obj.get('target_clock', time_str)} (ID: {a_obj.get('id')}, Goal: '{a_obj.get('goal') or a_obj.get('label')}'). "
                + (
                    "SAM will execute the scheduled action at the alarm time."
                    if wakeup_prompt
                    else "SAM will send an alarm notification message when the time arrives."
                )
            ),
            "result": res,
            "alarm": a_obj,
        }

    def handle_cancel_alarm(self, args: List[str]) -> Dict[str, Any]:
        """cancel_alarm [alarm_id]"""
        alarm_id = str(args[0]).strip() if args and str(args[0]).strip() else None
        try:
            from automation.scheduler_tools import scheduler_tools
        except ImportError:
            from backend.automation.scheduler_tools import scheduler_tools
        res = scheduler_tools.cancel_alarm(alarm_id=alarm_id)
        return {
            "status": "success" if res.get("success") else "failed",
            "remarks": str(res.get("message") or ""),
            "result": res,
        }

    def handle_list_schedules(self, _args: List[str]) -> Dict[str, Any]:
        """list_schedules []"""
        try:
            from automation.scheduler_tools import scheduler_tools
        except ImportError:
            from backend.automation.scheduler_tools import scheduler_tools
        st = scheduler_tools.get_status()
        timers = st.get("active_timers") or []
        alarms = st.get("active_alarms") or []
        return {
            "status": "success",
            "remarks": f"Active schedules: {len(timers)} timer(s), {len(alarms)} alarm(s).",
            "result": st,
        }

    def handle_get_system_logs(self, args: List[str]) -> Dict[str, Any]:
        """get_system_logs [limit=40, category='all', search='', include_details=true]"""
        from core.system_logs import get_system_log_store

        limit = 40
        if len(args) > 0 and str(args[0]).strip():
            try:
                limit = max(1, min(100, int(str(args[0]).strip())))
            except Exception:
                limit = 40
        category = str(args[1]).strip() if len(args) > 1 and args[1] is not None else "all"
        search = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""
        include_details = (
            str(args[3]).strip().lower() != "false"
            if len(args) > 3 and args[3] is not None and str(args[3]).strip() != ""
            else True
        )

        data = get_system_log_store().list_logs(
            limit=limit,
            category=category or "all",
            search=search,
            include_details=include_details,
        )
        logs = data.get("logs") or []
        lines = [
            f"System Logs: showing {len(logs)} of {data.get('total_stored', 0)} rolling entries "
            f"(category={category or 'all'}, counts={data.get('counts')})."
        ]
        for row in logs[:20]:
            dur_s = f" [{row.get('duration_ms')}ms]" if row.get("duration_ms") is not None else ""
            lines.append(
                f"- [{row.get('category')}/{row.get('level')}] ({row.get('source')}){dur_s}: {row.get('title')}"
            )
        return {
            "status": "success",
            "remarks": "\n".join(lines),
            "result": data,
        }


_executor = None


def get_global_command_executor() -> GlobalCommandExecutor:
    global _executor
    if _executor is None:
        _executor = GlobalCommandExecutor()
    return _executor
