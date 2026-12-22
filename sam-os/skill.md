# SAM OS Permanent Skills Library

This file contains the complete, highly detailed specifications and operational procedures for SAM OS's **3 Permanent Skills**.
These skills are specifically aligned with the permanent tools schema (`permanent_tools_schema`) to enable SAM to execute codebase maintenance, desktop computer use, and web automation with maximum determinism and autonomy.

You can paste each skill directly into **Permanent Skill Slot #1, #2, and #3** in the SAM OS Configuration panel (`ConfigDrawer`).

---

## 📌 Quick Summary of Permanent Skill Slots

| Slot | Skill Name | Core Tool Categories Covered |
|---|---|---|
| **Slot 1** | Codebase Exploration, Terminal Diagnostics & Bug Fixing | Files & Core Tools (`terminal_command`, `read_file`, `write_code`, `grap_text`, `explore_folder`, `find_file`, `ask_user`) |
| **Slot 2** | Desktop Computer Use, AOM Accessibility & Vision Pointer Navigation | Computer Use & Vision Tools (`aom_snapshot`, `aom_click`, `aom_type`, `focus_window`, `get_open_windows`, `screen_capture`, `click`, `click_and_type`) |
| **Slot 3** | Browser Automation, DOM Control, DevTools Network & API Replay | Browser Tools & DevTools (`get_page_context`, `execute_dom_action`, `find_and_wait`, `navigate_tab`, `get_api_requests`, `send_api_request`, `start_browser_recording`) |

---

## 🛠️ Permanent Skill 1: Codebase Exploration, Terminal Diagnostics & Bug Fixing

### Purpose & Scope
Empowers SAM to autonomously explore unfamiliar software repositories, diagnose errors, search symbols, run terminal test suites, execute surgical source code modifications, and verify bug fixes without hallucinations or redundant reads.

### Covered Tools
- `terminal_command [command]`: Execute non-interactive bash commands (linters, pytest, npm test, python -m py_compile, git status, cargo check).
- `explore_folder [path, folder_name]`: List folder contents, file sizes, and subdirectories.
- `find_file [filename]`: Rapidly locate files or directories by name across the workspace.
- `grap_text [path, search_string]`: Search codebases for exact strings, functions, variables, or error traces with line numbers.
- `read_file [folder_path, file_name]`: Read source code (.py, .ts, .tsx, .json, .md, .sh, .yaml, .toml).
- `write_code [folder_path, file_name, old_string, new_string]`: Perform exact targeted code and text replacements.
- `ask_user [question, options]`: Prompt the user for architectural direction or confirmation before modifying external/production assets.

### 6-Phase Standard Operating Procedure

#### Phase 1: High-Level Architecture Reconnaissance
1. Never guess folder paths. Run `explore_folder [".", ""]` or locate project manifests first.
2. Locate setup and dependency manifests immediately: `package.json`, `requirements.txt`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `pom.xml`, `Dockerfile`, `tsconfig.json`.
3. Read the manifest to identify the tech stack, entrypoints, and active testing scripts.

#### Phase 2: Targeted Symbol & Error Tracing
1. When investigating a bug report or traceback, use `grap_text [workspace_dir, "exact_error_or_function_name"]` to pinpoint the exact line number.
2. Locate supporting modules using `find_file ["target_module.py"]`.
3. **STRICT PROHIBITION**: NEVER attempt to inspect or open media assets (`.png`, `.jpg`, `.mp4`, `.mov`) found in the project directory when exploring codebases. Codebases consist of code and configs; inspect media only if explicitly instructed by Dev.

#### Phase 3: Non-Redundant File Reading
1. ALWAYS check `previously_read_files_and_code` in `context.md` before invoking `read_file`.
2. If the file contents are already preserved from earlier turns, immediately proceed to analysis or editing without re-reading.
3. When reading a new file, call `read_file [folder_path, file_name]`.

#### Phase 4: Diagnostic & Reproduction via Terminal
1. Reproduce the bug or check compilation before making edits using `terminal_command [command]`.
   - Python: `terminal_command [python3 -m py_compile path/to/file.py]` or `terminal_command [pytest tests/test_target.py]`
   - Node/TypeScript: `terminal_command [npm run build]` or `terminal_command [npm test]`
2. Terminal tool outputs NEVER collapse in `context.md`—use the exit codes and error logs to locate the failure.

#### Phase 5: Surgical Code Modification (`write_code`)
1. Never rewrite entire files from scratch when fixing bugs. Use `write_code [folder_path, file_name, "old_string", "new_string"]`.
2. Ensure `old_string` matches existing code character-for-character, including whitespace, indentation, and newlines.
3. For multi-line replacements, include sufficient surrounding context (2-3 lines before and after) to ensure unambiguous replacement.

#### Phase 6: Post-Fix Verification & Reporting
1. Run `terminal_command` again to re-compile or execute the test suite to confirm the fix succeeded.
2. Deliver a clear, concise report to Dev summarizing:
   - Root cause identified
   - Files and line numbers modified
   - Verification command output and test results

### 📋 Copy-Ready Snippet for Config Slot #1
```text
Codebase Exploration & Bug Fixing: First explore manifests (package.json, requirements.txt, pyproject.toml) using explore_folder and find_file. Trace error messages and symbols with grap_text. Check previously_read_files_and_code before reading files; never re-read existing files. Never view media files during codebase exploration. Reproduce and verify issues using terminal_command (compiler/tests). Apply targeted surgical edits using write_code with exact whitespace matching. Verify all fixes by compiling or running tests in terminal_command before delivering the final response. Use ask_user whenever clarification or design decisions are needed.
```

---

## 🖥️ Permanent Skill 2: Desktop Computer Use, AOM Accessibility & Vision Pointer Navigation

### Purpose & Scope
Enables SAM to control native Linux desktop applications (Calculators, Terminals, File Managers, LibreOffice, IDEs, System Monitors) via the AT-SPI Accessibility Object Model (AOM), with a seamless computer use vision fallback (`screen_capture` + `click` + `click_and_type`) when accessibility trees are unexposed.

### Covered Tools
- `get_open_windows []`: List all active OS desktop windows, titles, X11 IDs, and application classes.
- `focus_window [window_name]`: Bring any open desktop window into active foreground OS focus.
- `aom_snapshot [window_name]`: Scan the Linux AT-SPI accessibility tree to discover all buttons, text fields, tables, and menus with accessible labels and coordinates.
- `aom_click [element_name, window_name]`: Click an interactive element by accessible name, role, or visible label in the targeted window.
- `aom_type [element_name, text, window_name]`: Focus an accessible text field or combo box and type text.
- `screen_capture []`: Capture a high-resolution, unblocked screenshot of the desktop, saving to `~/.sam/screenshots/desktop_latest.jpg` and returning exact screen dimensions (e.g. 1920x1080).
- `click [x, y]`: Move the physical cursor to exact desktop pixel coordinates (X, Y) and click.
- `click_and_type [x, y, text]`: Click desktop coordinate (X, Y) to focus the target, then type the specified string.
- `ask_user [question, options]`: Prompt the user if authentication or confirmation is needed.

### 5-Phase Standard Operating Procedure

#### Phase 1: Window Discovery & Foreground Activation
1. Check `active_opened_windows_and_tabs` in `context.md` first. If window titles are already present, do not waste a turn calling `get_open_windows`.
2. Bring the target desktop application into active foreground focus using `focus_window ["Application Title or Class"]`.

#### Phase 2: Structural AOM Inspection (Fastest & Most Reliable)
1. Run `aom_snapshot ["window_name"]` (or `aom_snapshot ["all"]`).
2. AOM snapshots return semantic UI nodes: buttons (`[button]`), text entries (`[text]`), tabs (`[page tab]`), and menu items (`[menu item]`) along with accessible names and bounding boxes.
3. Identify target element names from the snapshot.

#### Phase 3: Executing Accessibility Actions
1. For buttons, tabs, and checkboxes: call `aom_click ["Element Label", "window_name"]`.
2. For editable text inputs: call `aom_type ["Input Field Label", "text to type", "window_name"]`.
3. AOM snapshots collapse to `"[viewed]"` immediately on the subsequent turn, preventing context bloat while keeping actions clean.

#### Phase 4: Mandatory Computer Use Vision Fallback Protocol
If `aom_snapshot` reports no matching elements, or the target window is a custom Canvas, nested Electron frame, or legacy application that does not expose AT-SPI nodes:
1. Immediately invoke `screen_capture []` to take a clean, full-resolution desktop screenshot without grid blockage.
2. Read the returned screen resolution (e.g., 1920x1080) and calculate the visual (X, Y) pixel coordinates of the target control.
3. To click a button or tab: call `click [x, y]`.
4. To focus and type into an editor or text field: call `click_and_type [x, y, "text to type"]`.
5. Never surrender or declare an action impossible—always trigger this Computer Use coordinate fallback!

#### Phase 5: Verification & Completion
1. Confirm that the desktop action changed the application state by inspecting AOM or checking window output.
2. If confirmation is needed from the user before executing destructive OS operations (e.g., closing unsaved files or deleting folders), call `ask_user ["Do you want to proceed with this desktop action?", "Yes, No"]`.

### 📋 Copy-Ready Snippet for Config Slot #2
```text
Desktop Computer Use & AOM: First focus the target OS application using focus_window. Inspect interactive UI elements via aom_snapshot. Execute clicks and typing using deterministic accessibility commands: aom_click [element_name] and aom_type [element_name, text]. If an element is missing, unexposed, or fails via AOM, immediately trigger Computer Use vision fallback: call screen_capture [] to get clean desktop coordinates, then dispatch click [x, y] or click_and_type [x, y, text]. Never report inability to click native desktop apps—always use the vision coordinate fallback. Use ask_user for confirmation before closing unsaved documents or modifying external system state.
```

---

## 🌐 Permanent Skill 3: Browser Automation, DOM Control, DevTools Network & API Replay

### Purpose & Scope
Governs web browsing, deterministic DOM navigation, form automation, network traffic inspection, authenticated API replay, and interaction recording via SamTools Chrome extension bridge on port 7331.

### Covered Tools
- `get_tab_info [tab_id, window_id]`: List open browser tabs, window IDs, active status, titles, and URLs.
- `navigate_tab [url, tab_id, window_id]`: Open URL in active tab, specific tab, or new tab (`tab_id="new"`).
- `get_page_context [tab_id, window_id]`: Return clean markdown of current page state, interactive DOM elements with target labels, and readable text.
- `get_dom_element []`: Categorized interactive elements (buttons, links, inputs, selects) with selectors.
- `find_and_wait [element_name, timeout]`: Poll DOM every 3s until the target element appears or timeout expires.
- `execute_dom_action [target, action, value, tab_id]`: Execute `click`, `type`, `clear`, or `press_key` on target by label, text, or selector.
- `scroll_page [direction, amount, selector, tab_id]`: Scroll page or container by pixels.
- `get_api_requests [limit, method, url_filter, status_filter, tab_id]`: Retrieve captured in-browser fetch/XHR API requests, endpoints, and timings.
- `get_api_request_details [request_id, tab_id]`: Retrieve full headers, request payload, and response JSON of a captured API call.
- `send_api_request [tab_name, endpoint, method, auth_type, auth_token, body_type, body, headers, timeout]`: Send HTTP/API request directly within tab context using authenticated session cookies or Bearer token.
- `start_browser_recording [recording_name]` & `stop_browser_recording []`: Record and export DevTools interaction sequences.
- `ask_user [question, options]`: Prompt user for login OTPs, missing form data, or decision points.

### 6-Phase Standard Operating Procedure

#### Phase 1: Tab Awareness & Safe Navigation
1. Check `active_opened_windows_and_tabs` in `context.md` before navigating.
2. If Dev already has an active portal open in a tab, **DO NOT** navigate over it or replace its URL. Use `navigate_tab [url, "new"]` to open a dedicated fresh tab.
3. Switch or focus tabs using `navigate_tab ["", tab_id]`.

#### Phase 2: Page State & Interactive Element Inspection
1. Call `get_page_context []` as the primary tool to inspect browser state.
2. `get_page_context` produces structured markdown of visible text and interactive controls with actionable labels (`[Button: "Submit"]`, `[Input: "Search"]`).
3. If waiting for dynamic single-page applications (React, Angular, Vue) to render, use `find_and_wait [element_name, timeout]`.
4. Previous DOM snapshots collapse to `"[viewed]"` on the next turn, maintaining a clean context window.

#### Phase 3: Deterministic DOM Interaction
1. Click elements: `execute_dom_action ["Submit", "click"]`
2. Fill text inputs: `execute_dom_action ["Search Lead", "type", "John Doe"]`
3. Clear fields: `execute_dom_action ["Username", "clear"]`
4. Keyboard navigation: `execute_dom_action ["Search Input", "press_key", "Enter"]`
5. If the element is located below the fold: call `scroll_page ["down", 500]`.

#### Phase 4: Network Inspection & Direct API Replay Protocol
For form submissions, portal queries, or high-volume data extraction:
1. Intercept in-browser traffic using `get_api_requests [20, "POST"]` or `get_api_requests [20, "GET", "api/v2"]`.
2. Inspect the request payload and headers using `get_api_request_details [request_id]`.
3. Bypass fragile GUI clicking by executing the request directly via `send_api_request`:
   - `auth_type="none"` (relies on tab session cookies automatically)
   - `method="POST"`, `body_type="json"`, `body={...}`
4. API requests and details NEVER collapse in `context.md`, giving SAM full awareness of API responses.

#### Phase 5: Browser Recording & Macro Creation
1. If the user wants to record a multi-step routine: call `start_browser_recording ["macro_name"]`.
2. Once the workflow is finished: call `stop_browser_recording []` to retrieve structured Chrome Recorder JSON.

#### Phase 6: Mid-Turn User Input (`ask_user`)
1. If a login form presents an MFA/OTP prompt, captcha, or ambiguous form choices: call `ask_user ["Please enter the 6-digit OTP sent to your phone:", ""]`.
2. Dev's response is written directly into `context.md` as tool output, allowing SAM to complete login in the same execution turn without losing session state.

### 📋 Copy-Ready Snippet for Config Slot #3
```text
Browser Automation & API Replay: Inspect active_opened_windows_and_tabs before navigating; open new portals in new tabs (navigate_tab [url, "new"]) without overwriting existing tabs. Inspect page state and interactive buttons using get_page_context. Use find_and_wait for dynamic elements. Execute actions with execute_dom_action [target, action, value]. For data forms or table searches, capture traffic with get_api_requests and get_api_request_details, then replay directly via send_api_request using authenticated tab cookies. If DOM tools fail on complex webapps, trigger Computer Use coordinate fallback (screen_capture -> click [x,y]). Use ask_user for OTPs, credentials, or user form choices.
```
