"""
Native Tool Registry & Progressive Tool Disclosure for SAM-OS.

Provides JSON-schema FunctionDeclarations for Gemini / OpenAI-compatible native
parallel tool calling, intent-based progressive toolset selection, and lossless
conversion from native argument dictionaries into GlobalCommandExecutor arg lists.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Set, Tuple


def _schema_obj(properties: Dict[str, Dict[str, Any]], required: Optional[List[str]] = None) -> Dict[str, Any]:
    s: Dict[str, Any] = {
        "type": "object",
        "properties": properties,
    }
    if required:
        s["required"] = required
    return s


# Ordered argument keys for lossless dispatch into GlobalCommandExecutor handlers
TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    # --- CORE TOOLS (Always loaded) ---
    {
        "name": "read_file",
        "group": "core",
        "description": "Read a line-numbered slice from text files (default 1-200), page ranges from PDFs (with scanned-page OCR flag), or a compact schema card from Excel/CSV files (use query_table for SQL queries over all rows). Pass outline=true for symbol headings / PDF TOC.",
        "parameters": _schema_obj({
            "path": {"type": "string", "description": "File path to read."},
            "start_line": {"type": "integer", "description": "1-based start line (text) or start page (PDF)."},
            "end_line": {"type": "integer", "description": "1-based end line (text, max 300) or end page (PDF)."},
            "outline": {"type": "boolean", "description": "If true, return only function/class/section outline or PDF TOC."},
        }, ["path"]),
        "arg_order": ["path", "start_line", "end_line", "outline"],
    },
    {
        "name": "query_table",
        "group": "core",
        "description": "Run fast read-only SQL (SELECT / GROUP BY / SUM / COUNT / WHERE / ORDER BY) over large Excel (.xlsx/.xlsm) or CSV/TSV files via cached SQLite without dumping thousands of rows into context.",
        "parameters": _schema_obj({
            "path": {"type": "string", "description": "Path to .xlsx, .xlsm, .csv, or .tsv file."},
            "sql": {"type": "string", "description": "Read-only SQL query. Table alias `data` points to the first sheet; omit to inspect schema."},
            "limit": {"type": "integer", "description": "Max rows to return (default 50, max 200)."},
        }, ["path"]),
        "arg_order": ["path", "sql", "limit"],
    },
    {
        "name": "write_code",
        "group": "core",
        "description": (
            "Write or edit source files (<200 lines). Provide old_text to replace an existing snippet, "
            "or omit/leave old_text empty (\"\") to append new_text onto the next empty lines of the file "
            "(creating the file and parent directories if missing)."
        ),
        "parameters": _schema_obj({
            "file_path": {"type": "string", "description": "Target file path."},
            "old_text": {"type": "string", "description": "Optional exact existing snippet to replace. Leave empty or omit to append new_text to the next empty line (or create file)."},
            "new_text": {"type": "string", "description": "New code or replacement snippet to write."},
        }, ["file_path", "new_text"]),
        "arg_order": ["file_path", "old_text", "new_text"],
    },
    {
        "name": "grap_text",
        "group": "core",
        "description": "Search for regex or text pattern across a file or directory to locate exact line numbers.",
        "parameters": _schema_obj({
            "path": {"type": "string", "description": "File or directory path to search."},
            "query": {"type": "string", "description": "Search text or pattern."},
        }, ["path", "query"]),
        "arg_order": ["path", "query"],
    },
    {
        "name": "explore_folder",
        "group": "core",
        "description": "List files and subdirectories in a folder.",
        "parameters": _schema_obj({
            "path": {"type": "string", "description": "Directory path to list."},
        }, ["path"]),
        "arg_order": ["path"],
    },
    {
        "name": "find_file",
        "group": "core",
        "description": "Find files or folders matching a name pattern.",
        "parameters": _schema_obj({
            "query": {"type": "string", "description": "Filename substring to search for."},
        }, ["query"]),
        "arg_order": ["query"],
    },
    {
        "name": "research_codebase",
        "group": "core",
        "description": "Run an isolated read-only subagent to inspect a large codebase or module (>400 lines) and return a concise summary with file:line citations.",
        "parameters": _schema_obj({
            "path": {"type": "string", "description": "Directory or large file path to analyze."},
            "question": {"type": "string", "description": "Specific architectural or code question to answer."},
        }, ["path", "question"]),
        "arg_order": ["path", "question"],
    },
    {
        "name": "terminal_command",
        "group": "core",
        "description": "Execute a non-interactive bash command on the host OS. Large outputs auto-spill to ~/.sam/spill/.",
        "parameters": _schema_obj({
            "command": {"type": "string", "description": "Bash command to run."},
        }, ["command"]),
        "arg_order": ["command"],
    },
    {
        "name": "notepad",
        "group": "core",
        "description": (
            "Persistent task notepad pinned in working_artifacts across turns. Use to save verified CSS selectors, "
            "API notes, progress, and concise test errors/results (1-3 lines in section='test_results' whenever testing created nodes or code, never full stack traces)."
        ),
        "parameters": _schema_obj({
            "action": {"type": "string", "enum": ["write", "append", "read", "clear"], "description": "Operation to perform."},
            "section": {"type": "string", "description": "Section name (e.g. 'selectors', 'api_notes', 'plan')."},
            "content": {"type": "string", "description": "Text content for write/append."},
        }, ["action", "section"]),
        "arg_order": ["action", "section", "content"],
    },
    {
        "name": "research",
        "group": "core",
        "description": (
            "Search the live web using standalone Gemini Google Search Grounding (with automatic HTTP web search fallback) — "
            "works natively WITHOUT Google Chrome or the SamTools extension. "
            "Use this for any documentation, news, facts, API specs, error solutions, or general web search."
        ),
        "parameters": _schema_obj({
            "query": {"type": "string", "description": "Web search query (include library/API name, error text, or doc topic)."},
        }, ["query"]),
        "arg_order": ["query"],
    },
    {
        "name": "live_search",
        "group": "core",
        "description": (
            "Perform a fast browser-free live web search (Gemini Google Search Grounding + DuckDuckGo fallback; zero Chrome extension needed) "
            "for current news, live facts, documentation, prices, or latest developments, returning concise spoken-ready bullets and source URLs."
        ),
        "parameters": _schema_obj({
            "query": {"type": "string", "description": "Live web search query."},
            "max_results": {"type": "integer", "description": "Max key sources/bullets to return (default 5)."},
        }, ["query"]),
        "arg_order": ["query", "max_results"],
    },
    {
        "name": "notepad_live",
        "group": "core",
        "description": (
            "Write and live-edit rich Markdown notes (text, numbered lines, tables, and Mermaid/SVG bar/line/pie graphs) "
            "in the dedicated Live Notepad window, auto-saved immediately to ~/sam_workspace/notes/. "
            "Use action='open' or action='set_listen_and_note' when Dev says 'listen and note' or asks to open the notepad."
        ),
        "parameters": _schema_obj({
            "action": {
                "type": "string",
                "enum": [
                    "open",
                    "read",
                    "append",
                    "replace_line",
                    "edit_lines",
                    "insert_table",
                    "insert_graph",
                    "set_content",
                    "clear",
                    "list_notes",
                    "load_note",
                    "set_listen_and_note",
                    "write_html",
                ],
                "description": "Live notepad operation.",
            },
            "content": {"type": "string", "description": "Text/markdown lines or full content for append/replace_line/edit_lines/set_content, or title when opening."},
            "file_name": {"type": "string", "description": "Optional .md filename inside ~/sam_workspace/notes/ (defaults to current active note)."},
            "line_number": {"type": "integer", "description": "1-based line number for replace_line or start line for edit_lines."},
            "end_line": {"type": "integer", "description": "1-based inclusive end line for edit_lines."},
            "table_json": {"type": "string", "description": "JSON string with {title?, headers: string[], rows: string[][]} for insert_table."},
            "graph_json": {"type": "string", "description": "JSON string with {kind: 'mermaid'|'bar'|'line'|'pie'|'area', title, mermaid_code?, labels?, values?} for insert_graph."},
            "listen_and_note": {"type": "boolean", "description": "Enable/disable continuous 'listen and note' mode."},
        }, ["action"]),
        "arg_order": ["action", "content", "file_name", "line_number", "end_line", "table_json", "graph_json", "listen_and_note"],
    },
    {
        "name": "save_implementation_plan",
        "group": "core",
        "description": (
            "Save a Markdown Implementation Plan (.md in ~/sam_workspace/plans/) and present an inline approval card to Dev. "
            "Use ONLY for complex multi-file builds, architecture changes, or >=4-step workflows (NEVER for simple Q&A, single-file edits, or quick lookups). "
            "In chat mode, calling this automatically pauses until Dev clicks Approve or requests changes."
        ),
        "parameters": _schema_obj({
            "title": {"type": "string", "description": "Short descriptive title of the implementation plan."},
            "steps_json": {"type": "string", "description": "JSON array of step strings or objects [{title, description, status?}]."},
            "target_files": {"type": "string", "description": "JSON array or comma-separated list of target file paths/node kinds."},
            "plan_id": {"type": "string", "description": "Optional existing plan_id to overwrite."},
        }, ["title", "steps_json", "target_files"]),
        "arg_order": ["title", "steps_json", "target_files", "plan_id"],
    },
    {
        "name": "update_implementation_plan",
        "group": "core",
        "description": (
            "Update an existing Implementation Plan's Markdown file and live UI progress card. "
            "Use operation='set_step_status' with step_index and step_status ('in_progress', 'done', 'failed', 'skipped', 'pending') "
            "as you execute each step, and set status='completed' when all steps finish."
        ),
        "parameters": _schema_obj({
            "plan_id": {"type": "string", "description": "Target plan ID (omit to update the current active plan)."},
            "title": {"type": "string", "description": "Updated plan title."},
            "steps_json": {"type": "string", "description": "Full updated JSON array of steps (replaces steps if provided)."},
            "target_files": {"type": "string", "description": "Updated JSON array or comma-separated list of target files."},
            "operation": {
                "type": "string",
                "enum": ["set_step_status", "add_step", "edit_step", "remove_step", "toggle_step", "add_target", "remove_target", "approve", "complete"],
                "description": "Incremental edit or live step-tracking operation.",
            },
            "step_index": {"type": "integer", "description": "1-based step index for set_step_status/add_step/edit_step/remove_step/toggle_step."},
            "step_text": {"type": "string", "description": "Step text or target file path used by add_step/edit_step/add_target/remove_target."},
            "status": {"type": "string", "enum": ["pending_approval", "draft", "approved", "completed"], "description": "Overall plan lifecycle status."},
            "step_status": {"type": "string", "enum": ["pending", "in_progress", "done", "failed", "skipped"], "description": "Live status for the target step when operation='set_step_status'."},
        }),
        "arg_order": ["plan_id", "title", "steps_json", "target_files", "operation", "step_index", "step_text", "status", "step_status"],
    },
    {
        "name": "ask_user",
        "group": "core",
        "description": (
            "Ask Dev one or more clarifying questions inline inside the active SAM Chat or Multi-Agent Room. "
            "Provide either a single (question, options, multi_select) OR questions_json for multiple questions at once."
        ),
        "parameters": _schema_obj({
            "question": {"type": "string", "description": "Single clarifying question to ask Dev."},
            "options": {"type": "string", "description": "Optional comma-separated choices or JSON array of choice strings."},
            "questions_json": {
                "type": "string",
                "description": (
                    "Optional JSON array to ask multiple questions together in one interactive card: "
                    "[{\"id\":\"q1\",\"question\":\"...\",\"options\":[\"A\",\"B\"],\"multi_select\":false}, ...]."
                ),
            },
            "multi_select": {"type": "boolean", "description": "Allow selecting multiple options for a single question."},
        }),
        "arg_order": ["question", "options", "questions_json", "multi_select"],
    },
    {
        "name": "get_memories",
        "group": "core",
        "description": "Search long-term HippoGraph episodic memories from previous sessions.",
        "parameters": _schema_obj({
            "query": {"type": "string", "description": "Keywords to search in memory."},
        }),
        "arg_order": ["query"],
    },
    {
        "name": "save_memory",
        "group": "core",
        "description": "Save a durable user preference, file path, credential note, or long-term fact to HippoGraph.",
        "parameters": _schema_obj({
            "text": {"type": "string", "description": "Factual memory statement to store."},
        }, ["text"]),
        "arg_order": ["text"],
    },
    {
        "name": "save_skill",
        "group": "core",
        "description": "Save a reusable learned procedure, API pattern, or command fix in plain text.",
        "parameters": _schema_obj({
            "skill_text": {"type": "string", "description": "Plain-text reusable skill description."},
        }, ["skill_text"]),
        "arg_order": ["skill_text"],
    },
    {
        "name": "set_timer",
        "group": "core",
        "description": (
            "Set a non-blocking countdown timer (e.g. 5 seconds, 30 seconds). "
            "When time is over, SAM delivers a timer completion response in chat. "
            "Only pass `wakeup_prompt` if SAM must execute a deferred follow-up action after the timer expires; leave it empty for normal timers."
        ),
        "parameters": _schema_obj({
            "seconds": {"type": "number", "description": "Countdown duration in seconds (e.g. 5, 30, 120)."},
            "goal": {"type": "string", "description": "Timer label or reminder message (e.g. 'Tea is ready' or 'Check portal status')."},
            "wakeup_prompt": {"type": "string", "description": "Optional follow-up instruction ONLY if SAM should run tools after the timer finishes."},
        }, ["seconds", "goal"]),
        "arg_order": ["seconds", "goal", "wakeup_prompt"],
    },
    {
        "name": "cancel_timer",
        "group": "core",
        "description": "Cancel an active timer by ID (or cancel the latest active timer if omitted).",
        "parameters": _schema_obj({
            "timer_id": {"type": "string", "description": "Optional timer ID."},
        }),
        "arg_order": ["timer_id"],
    },
    {
        "name": "set_alarm",
        "group": "core",
        "description": (
            "Set an alarm for a clock time or relative delay (e.g. '17:30', '5:00 PM', 'in 10 minutes'). "
            "When the alarm time arrives, SAM sends an alarm notification message in chat. "
            "Only pass `wakeup_prompt` if SAM must run an automated task when the alarm rings; leave it empty for normal alarms."
        ),
        "parameters": _schema_obj({
            "time": {"type": "string", "description": "Target time ('17:30', '5:00 PM', 'in 15 minutes', or ISO timestamp)."},
            "goal": {"type": "string", "description": "Alarm label or reminder message (e.g. 'Join standup' or 'check inbox')."},
            "wakeup_prompt": {"type": "string", "description": "Optional follow-up instruction ONLY if SAM should run tools when the alarm rings."},
        }, ["time", "goal"]),
        "arg_order": ["time", "goal", "wakeup_prompt"],
    },
    {
        "name": "cancel_alarm",
        "group": "core",
        "description": "Cancel an active alarm by ID (or cancel the latest active alarm if omitted).",
        "parameters": _schema_obj({
            "alarm_id": {"type": "string", "description": "Optional alarm ID."},
        }),
        "arg_order": ["alarm_id"],
    },
    {
        "name": "list_schedules",
        "group": "core",
        "description": "List all currently active countdown timers and scheduled alarms with remaining time and goals.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "get_system_logs",
        "group": "core",
        "description": (
            "Inspect SAM's rolling last 100 system activity logs (API requests & responses, Main SAM & channel chats, "
            "subagent runs/thoughts/tools, workflows, and errors) with sensitive tokens safely masked."
        ),
        "parameters": _schema_obj({
            "limit": {"type": "integer", "description": "Maximum number of recent log entries to return (1..100, default 40)."},
            "category": {
                "type": "string",
                "enum": ["all", "api_request", "chat", "subagent", "workflow", "error"],
                "description": "Optional log category filter (default 'all').",
            },
            "search": {"type": "string", "description": "Optional case-insensitive substring filter (URL, handle, tool, error)."},
            "include_details": {"type": "boolean", "description": "Include structured headers/payload/thought details (default true)."},
        }),
        "arg_order": ["limit", "category", "search", "include_details"],
    },
    {
        "name": "activate_toolset",
        "group": "core",
        "description": "Dynamically load an additional toolset ('browser', 'media', 'desktop', 'devtools', 'automations', 'subagent_devtools', 'subagent_builder', or 'all') when needed mid-task.",
        "parameters": _schema_obj({
            "group": {
                "type": "string",
                "enum": ["browser", "media", "desktop", "devtools", "automations", "subagent_devtools", "subagent_builder", "all"],
                "description": "Toolset group to activate.",
            },
        }, ["group"]),
        "arg_order": ["group"],
    },
    # --- TEAM LEADER SUBAGENT & TEAM ROOM TOOLS (Always loaded) ---
    {
        "name": "list_subagents",
        "group": "core",
        "description": "List all specialist subagents (handle, name, role, status, terminal mode, allowed nodes/tools).",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "get_subagent",
        "group": "core",
        "description": "Inspect a subagent's config (agent.json), domain playbook (subagent.md), bound node file paths, and live validation errors (including broken node contracts).",
        "parameters": _schema_obj({"handle": {"type": "string", "description": "Subagent handle (e.g. 'video_editor')."}}, ["handle"]),
        "arg_order": ["handle"],
    },
    {
        "name": "create_subagent",
        "group": "core",
        "description": (
            "Stage or create a declarative specialist subagent (agent.json + subagent.md). "
            "TOOL-FIRST RULE: Check list_node_addons, audit existing nodes, and check install_node_dependency(kind='check') first; "
            "if tools/nodes/CLIs are missing or broken, ask Dev to install/build/test them first (rejects broken node addons). "
            "Write multi-stage domain playbooks (Story Bible + Critic pass for writing; EDL normalization + view_video QA for video; shared/ publishing). "
            "Leaves confirm_preview=true by default for Dev approval."
        ),
        "parameters": _schema_obj({
            "handle": {"type": "string", "description": "Snake_case subagent @handle (e.g. 'excel_data', 'video_editor')."},
            "name": {"type": "string", "description": "Human display name (e.g. 'Video Editor Specialist')."},
            "role": {"type": "string", "description": "Concise 1-sentence specialty visible in Team Roster."},
            "system_prompt": {"type": "string", "description": "Core specialist persona & output contract."},
            "playbook_md": {"type": "string", "description": "Detailed domain manual saved to subagent.md (CLI recipes, workflow steps, edge cases)."},
            "allowed_nodes": {"type": "string", "description": "JSON array or comma-separated allowed node kinds (compiled into native typed tools)."},
            "allowed_tools": {"type": "string", "description": "JSON array or comma-separated built-in core tools."},
            "allowed_commands": {"type": "string", "description": "JSON array or comma-separated CLI commands permitted in scoped terminal (e.g. 'ffmpeg,ffprobe,python3')."},
            "terminal_mode": {"type": "string", "enum": ["scoped", "full", "none"], "description": "Default 'scoped' enforces allowed_commands inside workspace/project folders."},
            "confirm_preview": {"type": "boolean", "description": "Default true: stage editable Preview Card in UI for Dev approval; set false only after Dev approved."},
            "spec_json": {"type": "string", "description": "Optional full JSON object with all template fields (env_dir, model_profile, allowed_mcp, allowed_auth_profiles)."},
        }, ["handle", "name"]),
        "arg_order": ["handle", "name", "role", "system_prompt", "playbook_md", "allowed_nodes", "allowed_tools", "allowed_commands", "terminal_mode", "confirm_preview", "spec_json"],
    },
    {
        "name": "update_subagent",
        "group": "core",
        "description": "Update an existing subagent's template/subagent.md or approve an active preview draft (pass approve_draft_id inside updates_json).",
        "parameters": _schema_obj({
            "handle": {"type": "string", "description": "Subagent @handle."},
            "updates_json": {"type": "string", "description": "JSON object of fields to update (system_prompt, playbook_md, allowed_nodes, allowed_tools, allowed_commands, terminal_mode, env_dir, approve_draft_id)."},
        }, ["handle", "updates_json"]),
        "arg_order": ["handle", "updates_json"],
    },
    {
        "name": "run_subagent",
        "group": "core",
        "description": "Delegate a concrete task to a specialist subagent (using its own isolated memory, workspace/shared artifacts, and FAILOVER client) and get back summary + published artifact paths.",
        "parameters": _schema_obj({
            "handle": {"type": "string", "description": "Subagent @handle (e.g. 'api_devtools', 'automation_builder', 'video_editor')."},
            "task": {"type": "string", "description": "Clear actionable task prompt including constraints and expected outputs."},
            "input_files": {"type": "string", "description": "Optional JSON array or comma-separated local file paths to expose cleanly."},
            "project_id": {"type": "string", "description": "Optional Multi-Project Team Room ID (defaults cleanly to per-chat shared session workspace)."},
        }, ["handle", "task"]),
        "arg_order": ["handle", "task", "input_files", "project_id"],
    },
    {
        "name": "create_project",
        "group": "core",
        "description": "Create or update a Multi-Project Team Room with shared deliverables folder ~/sam_workspace/teams/<id>/.",
        "parameters": _schema_obj({
            "title": {"type": "string"},
            "description": {"type": "string"},
            "members": {"type": "string", "description": "Comma-separated or JSON array of subagent handles."},
        }, ["title"]),
        "arg_order": ["title", "description", "members"],
    },
    {
        "name": "list_projects",
        "group": "core",
        "description": "List active Multi-Project Team Rooms.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "post_team_message",
        "group": "core",
        "description": "Post a message or @mention handoff into a Multi-Project Team Room and run woken specialist agents.",
        "parameters": _schema_obj({
            "project_id": {"type": "string"},
            "message": {"type": "string", "description": "Message text with @handle mentions (e.g. '@video_editor trim clip 1 and hand to @social_media_manager')."},
            "input_files": {"type": "string", "description": "Optional JSON array or comma-separated file paths attached to the room."},
            "wait_for_completion": {"type": "boolean", "description": "Wait for the @mention wave to finish (default true)."},
        }, ["project_id", "message"]),
        "arg_order": ["project_id", "message", "input_files", "wait_for_completion"],
    },
    {
        "name": "ingest_subagent_dataset",
        "group": "automations",
        "description": "Ingest a large CSV/XLSX/PDF/JSON/Markdown/text dataset into a subagent's 2-scope HippoGraph Knowledge Graph for multi-user queries.",
        "parameters": _schema_obj({
            "handle": {"type": "string", "description": "Subagent @handle (e.g. 'whatsapp_support')."},
            "file_or_text": {"type": "string", "description": "Local dataset file path OR raw dataset text/Markdown."},
            "dataset_name": {"type": "string", "description": "Optional readable dataset label."},
            "replace_knowledge": {"type": "boolean", "description": "If true, clear existing knowledge dataset before indexing."},
        }, ["handle", "file_or_text"]),
        "arg_order": ["handle", "file_or_text", "dataset_name", "replace_knowledge"],
    },
    {
        "name": "list_trigger_bindings",
        "group": "automations",
        "description": "List configured WhatsApp Cloud/QR, Telegram, Instagram, and Webhook channel trigger bindings and live statuses.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "create_trigger_binding",
        "group": "automations",
        "description": (
            "Create or update a WhatsApp/Telegram/Instagram/Webhook channel trigger. "
            "Multi-user chats MUST use a Subagent (`routing_mode='subagent_multiuser'` or `'hybrid_owner_and_subagent'`). "
            "Main SAM control (`'main_sam_owner_only'`) restricts access to 1 `owner_sender_id`."
        ),
        "parameters": _schema_obj({
            "channel": {"type": "string", "enum": ["webhook", "telegram", "whatsapp_cloud", "whatsapp_qr", "instagram"]},
            "name": {"type": "string", "description": "Display name (e.g. 'Support WhatsApp')."},
            "routing_mode": {"type": "string", "enum": ["subagent_multiuser", "main_sam_owner_only", "hybrid_owner_and_subagent", "samscript_workflow"]},
            "subagent_handle": {"type": "string", "description": "Subagent handle for customer/multi-user replies."},
            "owner_sender_id": {"type": "string", "description": "Single verified owner phone/user ID for Main SAM control."},
            "unauthorized_policy": {"type": "string", "enum": ["ignore", "fixed_reply", "subagent"]},
            "workflow_id": {"type": "string", "description": "Samscript workflow ID when routing_mode='samscript_workflow'."},
            "spec_json": {"type": "string", "description": "Optional JSON object with extra fields (id, allowlist_only, allowed_senders, blocked_senders, debounce_ms, max_concurrent_users, secrets, allow_self_chat)."},
        }, ["channel", "name"]),
        "arg_order": ["channel", "name", "routing_mode", "subagent_handle", "owner_sender_id", "unauthorized_policy", "workflow_id", "spec_json"],
    },
    {
        "name": "simulate_trigger_message",
        "group": "automations",
        "description": "Simulate an inbound WhatsApp/Telegram/Webhook message through the concurrent channel dispatcher & HippoGraph subagent memory.",
        "parameters": _schema_obj({
            "trigger_id": {"type": "string"},
            "sender_id": {"type": "string", "description": "Caller phone number / Telegram ID / handle (e.g. '+919876543210')."},
            "text": {"type": "string"},
            "sender_name": {"type": "string"},
        }, ["trigger_id", "sender_id", "text"]),
        "arg_order": ["trigger_id", "sender_id", "text", "sender_name"],
    },
    {
        "name": "get_channel_chats",
        "group": "core",
        "description": "List or read persisted WhatsApp, Telegram, Instagram, and Webhook conversation threads & previous messages per caller.",
        "parameters": _schema_obj({
            "channel": {"type": "string", "enum": ["all", "whatsapp", "telegram", "webhook"], "description": "Filter threads by channel (default 'all')."},
            "thread_id": {"type": "string", "description": "Optional specific thread_id to read full caller message history."},
            "search": {"type": "string", "description": "Optional caller name, number, or message search filter."},
            "limit": {"type": "integer", "description": "Max threads or messages to return (default 20)."},
        }),
        "arg_order": ["channel", "thread_id", "search", "limit"],
    },
    # --- KV-CACHE-SAFE AUTOMATION META-TOOLS (Always available, ~120 tokens total) ---
    {
        "name": "search_automations",
        "group": "core",
        "description": "Search the Automation Memorybase for saved M-samscripts, Auto-samscripts, Node Addons (API, MCP, Custom), or Tools. Pass `group` to list all nodes of an API/MCP group.",
        "parameters": _schema_obj({
            "query": {"type": "string", "description": "Search keywords or task description."},
            "kind": {"type": "string", "enum": ["all", "node", "tool", "m_samscript", "auto_samscript", "samscript"], "description": "Optional type filter."},
            "group": {"type": "string", "description": "Optional API/MCP group name to include all nodes in that group."},
            "top_k": {"type": "integer", "description": "Max semantic results (default 8)."},
        }),
        "arg_order": ["query", "kind", "group", "top_k"],
    },
    {
        "name": "run_node_tool",
        "group": "core",
        "description": "Execute any Node Addon (MCP node, API endpoint node, or custom Python node) directly as a tool.",
        "parameters": _schema_obj({
            "kind": {"type": "string", "description": "Node kind ID discovered via search_automations."},
            "config_json": {"type": "string", "description": "JSON object of node field config values."},
            "variables_json": {"type": "string", "description": "Optional JSON object of workflow variables."},
        }, ["kind"]),
        "arg_order": ["kind", "config_json", "variables_json"],
    },
    {
        "name": "run_samscript_tool",
        "group": "core",
        "description": "Execute any M-samscript (with variables_json) or Auto-samscript (with .xlsx/.csv sheet_path).",
        "parameters": _schema_obj({
            "script_id": {"type": "string", "description": "Samscript ID or name (e.g. from /slash command or search_automations)."},
            "variables_json": {"type": "string", "description": "JSON object of input variables for M-samscript."},
            "sheet_path": {"type": "string", "description": "File path to .xlsx or .csv sheet for Auto-samscript."},
        }, ["script_id"]),
        "arg_order": ["script_id", "variables_json", "sheet_path"],
    },
    # --- SAMSCRIPT AUTHORING TOOLS (Offloaded to @automation_builder) ---
    {
        "name": "list_samscripts",
        "group": "subagent_builder",
        "description": "List all saved M-samscripts and Auto-samscripts with IDs and declared variables.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "get_samscript",
        "group": "subagent_builder",
        "description": "Inspect full nodes, edges, and variables JSON of a saved samscript.",
        "parameters": _schema_obj({"script_id": {"type": "string"}}, ["script_id"]),
        "arg_order": ["script_id"],
    },
    {
        "name": "save_samscript",
        "group": "subagent_builder",
        "description": "Create or update an M-samscript or Auto-samscript workflow from JSON and re-index it.",
        "parameters": _schema_obj({"workflow_json": {"type": "string", "description": "Full SamscriptWorkflow JSON string."}}, ["workflow_json"]),
        "arg_order": ["workflow_json"],
    },
    {
        "name": "validate_samscript",
        "group": "subagent_builder",
        "description": "Validate node existence, edge wiring, required fields, and [variable] input/output contracts of a saved samscript or workflow JSON.",
        "parameters": _schema_obj({"script_id_or_json": {"type": "string", "description": "Saved script_id or raw SamscriptWorkflow JSON."}}, ["script_id_or_json"]),
        "arg_order": ["script_id_or_json"],
    },
    # --- MAIN SAM NODE & DEPENDENCY CREATION TOOLS ---
    {
        "name": "list_node_addons",
        "group": "automations",
        "description": "List installed node addon manifests (optionally filtered by API/MCP/CLI/domain group name).",
        "parameters": _schema_obj({"group": {"type": "string", "description": "Optional group filter."}}),
        "arg_order": ["group"],
    },
    {
        "name": "install_node_dependency",
        "group": "automations",
        "description": (
            "Safely check or install domain packages/CLIs into isolated user-space (~/.sam/tool_envs/<group>/.venv or ~/.sam/bin) without sudo or breaking backend venv."
        ),
        "parameters": _schema_obj({
            "package_or_binary": {"type": "string", "description": "Python packages (e.g. 'duckdb pandas xlsxwriter'), npm package, or binary name."},
            "kind": {"type": "string", "enum": ["check", "python", "npm", "binary"], "description": "Operation type ('check' verifies whether binary exists)."},
            "group": {"type": "string", "description": "Isolated domain group name (e.g. 'excel_data', 'video_editor')."},
            "timeout_sec": {"type": "integer", "description": "Install timeout seconds (default 240)."},
            "install_cmd": {"type": "string", "description": "Optional non-sudo user-space bash install command when kind='binary' (uses $SAM_BIN_DIR)."},
        }, ["package_or_binary"]),
        "arg_order": ["package_or_binary", "kind", "group", "timeout_sec", "install_cmd"],
    },
    {
        "name": "generate_cli_nodes",
        "group": "automations",
        "description": (
            "Generate grouped CLI wrapper Node Addons (~/.sam/automations/nodes/<kind>.py) using shell=False ctx.run_cli(...) "
            "so installed CLIs/libraries become usable both in Samscripts and as native Subagent tools. "
            "For flag-based binaries without subcommands (ffmpeg, ffprobe, magick, yt-dlp), put fixed flags in preset_args and leave subcommand empty."
        ),
        "parameters": _schema_obj({
            "group": {"type": "string", "description": "Domain group name (e.g. 'excel_data', 'video_editor')."},
            "binary": {"type": "string", "description": "CLI binary name (e.g. 'ffmpeg', 'ffprobe', 'duckdb', 'qsv')."},
            "commands": {
                "type": "array",
                "description": "Commands/subcommands to materialize as grouped nodes.",
                "items": {
                    "type": "object",
                    "properties": {
                        "kind": {"type": "string"},
                        "title": {"type": "string"},
                        "subcommand": {"type": "string", "description": "Real CLI subcommand only (omit for single-command binaries like ffmpeg)."},
                        "preset_args": {"type": "array", "items": {"type": "string"}, "description": "Fixed flags inserted right after binary (e.g. ['-y'])."},
                        "description": {"type": "string"},
                        "timeout_sec": {"type": "integer"},
                        "args_schema": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "key": {"type": "string"},
                                    "flag": {"type": "string"},
                                    "type": {"type": "string"},
                                    "required": {"type": "boolean"},
                                    "description": {"type": "string"},
                                },
                            },
                        },
                    },
                },
            },
            "env_dir": {"type": "string", "description": "Optional ~/.sam/tool_envs/<group> directory."},
            "timeout_sec": {"type": "integer", "description": "Default node execution timeout (e.g. 180 or 300)."},
        }, ["group", "binary", "commands"]),
        "arg_order": ["group", "binary", "commands", "env_dir", "timeout_sec"],
    },
    {
        "name": "create_or_update_node_addon",
        "group": "automations",
        "description": (
            "Create or update a pluggable grouped Python node addon (~/.sam/automations/nodes/<kind>.py). "
            "Supports EITHER full Python `code` (defining NODE_MANIFEST + async def execute(ctx)) "
            "OR Scaffold Mode passing `group`, `title`, `description`, `fields_json`, `execute_body`, `imports`. "
            "STRICT CONTRACT: Read inputs ONLY via `ctx.get('field')` and use `ctx.workspace_dir` (NEVER bare `config.get`). "
            "Contract-checked automatically on save; always run test_node_addon afterward."
        ),
        "parameters": _schema_obj({
            "kind": {"type": "string", "description": "Snake_case node kind."},
            "code": {"type": "string", "description": "Complete Python module (leave empty if using Scaffold Mode below)."},
            "group": {"type": "string", "description": "Group name (e.g. 'excel_data', 'video_editor') for Automation Labs & Subagent binding."},
            "title": {"type": "string", "description": "Human title (Scaffold Mode)."},
            "description": {"type": "string", "description": "Node description (Scaffold Mode)."},
            "fields_json": {"type": "string", "description": "JSON array of NODE_MANIFEST field dicts (Scaffold Mode)."},
            "execute_body": {"type": "string", "description": "Body lines of async def execute(ctx) (Scaffold Mode)."},
            "imports": {"type": "string", "description": "Optional top-level import lines (Scaffold Mode)."},
        }, ["kind"]),
        "arg_order": ["kind", "code", "group", "title", "description", "fields_json", "execute_body", "imports"],
    },
    {
        "name": "test_node_addon",
        "group": "automations",
        "description": "Live-test any node addon once with custom config and variables before assigning to a subagent or samscript.",
        "parameters": _schema_obj({
            "kind": {"type": "string"},
            "config_json": {"type": "string"},
            "variables_json": {"type": "string"},
        }, ["kind"]),
        "arg_order": ["kind", "config_json", "variables_json"],
    },
    {
        "name": "save_auth_profile",
        "group": "devtools",
        "description": "Create or update an Auth Vault profile (ALWAYS include login_url for JWT/Session portals; use auth_type='basic' for APIKey:X Basic Auth).",
        "parameters": _schema_obj({
            "id": {"type": "string", "description": "Snake_case profile ID (e.g. 'pos_auth')."},
            "label": {"type": "string", "description": "Human-readable profile label."},
            "login_url": {"type": "string", "description": "Full https:// login or portal URL."},
            "auth_type": {"type": "string", "enum": ["jwt_bearer", "basic", "api_key", "session_cookie", "custom_header"], "description": "Auth Vault authentication scheme."},
            "token": {"type": "string", "description": "Bearer token, API key, or session cookie/secret."},
            "header_name": {"type": "string", "description": "Optional custom header name when auth_type is api_key or custom_header."},
            "profile_json": {"type": "string", "description": "Optional full JSON object alternative if not passing structured fields."},
        }),
        "arg_order": ["id", "label", "login_url", "auth_type", "token", "header_name", "profile_json"],
    },
    {
        "name": "list_auth_profiles",
        "group": "devtools",
        "description": "List Auth Vault profiles with login URLs and token expiry status.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "capture_auth_profile",
        "group": "devtools",
        "description": (
            "Harvest live authentication (JWT/Bearer tokens, HttpOnly session cookies, custom auth headers, and "
            "localStorage tokens) directly from an open logged-in Chrome tab into Auth Vault."
        ),
        "parameters": _schema_obj({
            "profile_id": {"type": "string", "description": "Existing or new Auth Vault profile ID (e.g. 'pos_crm_auth')."},
            "login_url": {"type": "string", "description": "Full https:// portal/base URL to match in Chrome tabs."},
            "tab_id": {"type": "string", "description": "Optional Chrome tab ID/name to target directly."},
            "label": {"type": "string", "description": "Optional display label if creating a new profile."},
            "auth_type": {"type": "string", "enum": ["jwt_bearer", "basic", "api_key", "session_cookie", "custom_header"], "description": "Optional initial auth scheme (auto-refined from captured auth)."},
        }),
        "arg_order": ["profile_id", "login_url", "tab_id", "label", "auth_type"],
    },
    {
        "name": "register_mcp_server_nodes",
        "group": "automations",
        "description": "Connect an MCP server (stdio or http/sse), discover its tools, and generate grouped MCP node addons.",
        "parameters": _schema_obj({
            "server_config_json": {"type": "string", "description": "JSON with id, label, group, transport, command/args/env or url/headers."},
            "group": {"type": "string", "description": "Group name for generated MCP nodes."},
        }, ["server_config_json"]),
        "arg_order": ["server_config_json", "group"],
    },
    {
        "name": "generate_api_nodes",
        "group": "automations",
        "description": (
            "Convert an endpoint list or OpenAPI spec + API key/login_url into grouped API endpoint nodes (~/.sam/automations/nodes/*.py) wired to Auth Vault. "
            "Pass structured fields (group, base_url, endpoints, auth_type, login_url) cleanly; NEVER fake node creation. "
            "Verify safe GET nodes via test_node_addon afterward."
        ),
        "parameters": _schema_obj({
            "group": {"type": "string", "description": "Group name for generated API nodes (e.g. 'pos_crm')."},
            "base_url": {"type": "string", "description": "Full https:// API base URL (e.g. 'https://api.example.com/v1')."},
            "endpoints": {
                "type": "array",
                "description": "API endpoints to materialize into node addons.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Snake_case node suffix (e.g. 'get_lead_details')."},
                        "method": {"type": "string", "description": "HTTP method (GET, POST, PUT, PATCH, DELETE)."},
                        "path": {"type": "string", "description": "Endpoint path or full URL (e.g. '/leads/{lead_id}')."},
                        "description": {"type": "string", "description": "Concise endpoint description."},
                        "params": {"type": "array", "items": {"type": "string"}, "description": "Path or query parameter names."},
                        "body_fields": {"type": "array", "items": {"type": "string"}, "description": "JSON request body field names."},
                    },
                    "required": ["name", "path"],
                },
            },
            "auth_profile_id": {"type": "string", "description": "Existing or new Auth Vault profile ID."},
            "login_url": {"type": "string", "description": "Full https:// portal login URL."},
            "auth_type": {"type": "string", "enum": ["jwt_bearer", "basic", "api_key", "session_cookie", "custom_header"], "description": "Authentication scheme."},
            "api_key_or_token": {"type": "string", "description": "Optional token or API key to save into Auth Vault."},
            "spec_text": {"type": "string", "description": "Optional raw OpenAPI/Swagger spec text when not passing endpoints."},
            "api_spec_json": {"type": "string", "description": "Optional raw JSON spec alternative containing the fields above."},
        }),
        "arg_order": ["group", "base_url", "endpoints", "auth_profile_id", "login_url", "auth_type", "api_key_or_token", "spec_text", "api_spec_json"],
    },
    {
        "name": "export_automation_app",
        "group": "subagent_builder",
        "description": (
            "Package any saved Auto-samscript or M-samscript into a standalone installable Electron desktop application "
            "(.deb installer on Linux, or Windows .exe project/installer) bundling SamTools extension, CSV Runner UI, "
            "multi-provider Configuration tab, and manual + Login & Capture Auth Vault."
        ),
        "parameters": _schema_obj({
            "script_id": {"type": "string", "description": "Workflow ID or exact script name."},
            "target_format": {"type": "string", "enum": ["deb", "exe"], "description": "Target installer format ('deb' or 'exe')."},
            "app_name": {"type": "string", "description": "Optional custom application display name."},
            "app_description": {"type": "string", "description": "Optional app description."},
        }, ["script_id"]),
        "arg_order": ["script_id", "target_format", "app_name", "app_description"],
    },

    # --- DESKTOP TOOLS ---
    {
        "name": "get_open_windows",
        "group": "desktop",
        "description": "List open desktop windows.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "focus_window",
        "group": "desktop",
        "description": "Focus a desktop window by title or class.",
        "parameters": _schema_obj({"window_name": {"type": "string"}}, ["window_name"]),
        "arg_order": ["window_name"],
    },
    {
        "name": "get_installed_app_name",
        "group": "desktop",
        "description": "List installed desktop applications.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "open_app",
        "group": "desktop",
        "description": "Launch a desktop application by name.",
        "parameters": _schema_obj({"app_name": {"type": "string"}}, ["app_name"]),
        "arg_order": ["app_name"],
    },
    {
        "name": "create_pdf",
        "group": "desktop",
        "description": "Render an HTML/CSS string to a PDF file (saved inside ~/sam_workspace by default).",
        "parameters": _schema_obj({
            "html": {"type": "string"},
            "output_path": {"type": "string", "description": "Filename or path (relative paths save inside ~/sam_workspace)."},
        }, ["html"]),
        "arg_order": ["html", "output_path"],
    },

    # --- MEDIA TOOLS ---
    {
        "name": "capture_desktop_screenshot",
        "group": "desktop",
        "description": "Capture a full OS desktop screenshot PNG cross-platform (Linux/Windows/macOS) into ~/.sam/media_cache/ so SAM can visually inspect the current desktop view.",
        "parameters": _schema_obj({
            "output_path": {"type": "string", "description": "Optional output PNG path."},
        }),
        "arg_order": ["output_path"],
    },
    {
        "name": "view_image",
        "group": "media",
        "description": "Attach and inspect a small image file directly in the current turn on a native vision model (unloads to [viewed] next turn). For permanent saved notes or OCR, use inspect_media_notes.",
        "parameters": _schema_obj({
            "path": {"type": "string", "description": "Local path to the image file."},
            "query": {"type": "string", "description": "Optional specific inspection focus."},
        }, ["path"]),
        "arg_order": ["path", "query"],
    },
    {
        "name": "view_video",
        "group": "media",
        "description": "Analyze a video via isolated FFmpeg-proxy inspector (no raw blob bloat or 1-turn memory loss) and return permanent timestamped notes.",
        "parameters": _schema_obj({
            "path": {"type": "string", "description": "Local path to the video file."},
            "query": {"type": "string", "description": "Optional specific inspection focus."},
        }, ["path"]),
        "arg_order": ["path", "query"],
    },
    {
        "name": "listen_file",
        "group": "media",
        "description": "Transcribe and summarize an audio file via isolated native audio inspector and return permanent notes.",
        "parameters": _schema_obj({
            "path": {"type": "string", "description": "Local path to the audio file."},
            "query": {"type": "string", "description": "Optional specific listening/transcription focus."},
        }, ["path"]),
        "arg_order": ["path", "query"],
    },
    {
        "name": "inspect_media_notes",
        "group": "media",
        "description": "Send an image, FFmpeg-compressed video (or time window), or audio file with your specific context to an isolated multimodal model, save permanent structured Markdown notes in ~/sam_workspace/media_notes/ (optionally pin to Live Notepad), and return the notes into context.",
        "parameters": _schema_obj({
            "path": {"type": "string", "description": "Local image, video, or audio file path."},
            "context_prompt": {"type": "string", "description": "What to analyze, transcribe, OCR, or remember."},
            "detail_level": {"type": "string", "enum": ["skim", "balanced", "detailed"], "description": "Compression/resolution tier (default 'balanced')."},
            "start_sec": {"type": "number", "description": "Optional video start timestamp in seconds."},
            "end_sec": {"type": "number", "description": "Optional video end timestamp in seconds."},
            "save_notes_path": {"type": "string", "description": "Optional custom .md output path."},
            "pin_to_notepad": {"type": "boolean", "description": "Set true to also append notes to Live Notepad."},
        }, ["path"]),
        "arg_order": ["path", "context_prompt", "detail_level", "start_sec", "end_sec", "save_notes_path", "pin_to_notepad"],
    },
    {
        "name": "extract_video_frames",
        "group": "media",
        "description": "Extract still image slices from a video using bundled ffmpeg (`scene_change`, `interval`, or `timestamps` mode) and optionally stitch them into 1 labeled contact-sheet grid PNG with MM:SS badges.",
        "parameters": _schema_obj({
            "path": {"type": "string", "description": "Local video file path."},
            "mode": {"type": "string", "enum": ["scene_change", "interval", "timestamps"]},
            "interval_sec": {"type": "number", "description": "Seconds between frames in 'interval' mode (default 5)."},
            "timestamps": {"type": "array", "items": {"type": "number"}, "description": "Exact timestamps in seconds for 'timestamps' mode."},
            "scene_threshold": {"type": "number", "description": "Scene change sensitivity 0.05-0.95 (default 0.3)."},
            "start_sec": {"type": "number"},
            "end_sec": {"type": "number"},
            "max_frames": {"type": "integer", "description": "Max frames to extract (default 12, cap 60)."},
            "width": {"type": "integer", "description": "Max frame width in px (default 960)."},
            "contact_sheet": {"type": "boolean", "description": "Stitch frames into 1 labeled grid PNG (default true)."},
            "output_dir": {"type": "string"},
        }, ["path"]),
        "arg_order": ["path", "mode", "interval_sec", "timestamps", "scene_threshold", "start_sec", "end_sec", "max_frames", "width", "contact_sheet", "output_dir"],
    },
    {
        "name": "render_html_to_image",
        "group": "media",
        "description": "Convert raw HTML code or a local .html file into a crisp PNG screenshot (via Playwright or headless Chrome) so SAM can visually inspect designs, charts, invoices, or dashboards.",
        "parameters": _schema_obj({
            "html": {"type": "string", "description": "Raw HTML string to render (omit if passing html_path)."},
            "html_path": {"type": "string", "description": "Local .html file path to render."},
            "output_path": {"type": "string", "description": "Optional output PNG path (defaults to ~/sam_workspace/media/)."},
            "width": {"type": "integer", "description": "Viewport width px (default 1280)."},
            "height": {"type": "integer", "description": "Viewport height px (default 720)."},
            "full_page": {"type": "boolean", "description": "Capture full scrollable page (default true)."},
            "wait_ms": {"type": "integer", "description": "Extra settle time in ms (default 300)."},
        }),
        "arg_order": ["html", "html_path", "output_path", "width", "height", "full_page", "wait_ms"],
    },
    {
        "name": "grab_page_media",
        "group": "browser",
        "description": (
            "Inspect or download webpage media (.mp4/.mkv/.mov/.mp3 and .png/.jpeg/.webp/.gif, excluding .svg) across YouTube, Google Gemini, Flow Studio, and web apps (including authenticated and blob: media). "
            "Automatically filters out icons/thumbnails/social logos (keeps images >= min_image_kb [500 KB] or verified HD DOM images). "
            "Select `mode='download'` to download available/matching media directly to ~/.sam/media_cache/, or `mode='names_only'` to list media names only."
        ),
        "parameters": _schema_obj({
            "mode": {
                "type": "string",
                "enum": ["download", "names_only"],
                "description": "Select 'download' to grab & download available/matching media directly to disk, or 'names_only' to list available media names.",
            },
            "media_name": {"type": "string", "description": "Optional media title/name filter. Leave blank with mode='download' to download all available filtered media up to limit."},
            "tab_name": {"type": "string", "description": "Optional Chrome tab ID, URL substring, or title."},
            "media_type": {"type": "string", "enum": ["all", "video", "image", "audio"], "description": "Filter by media type (no SVGs)."},
            "limit": {"type": "integer", "description": "Max items to return/download (default 25)."},
            "download": {"type": "boolean", "description": "Set true to download media directly to ~/.sam/media_cache/ (equivalent to mode='download')."},
            "min_image_kb": {"type": "integer", "description": "Minimum image size in KB (default 500; filters out icons and small thumbnails)."},
        }),
        "arg_order": ["media_name", "tab_name", "media_type", "limit", "download", "mode", "min_image_kb"],
    },
    {
        "name": "download_page_media",
        "group": "media",
        "description": "Download a video, Reel, audio, image, or file from YouTube, Instagram, Facebook, TikTok, or any direct URL (or active Chrome tab) to output_dir or ~/.sam/media_cache/.",
        "parameters": _schema_obj({
            "url": {"type": "string", "description": "Target webpage/Reel/video/media URL (omit to grab from active Chrome tab)."},
            "media_type": {"type": "string", "enum": ["auto", "video", "image", "audio", "file"]},
            "tab_name": {"type": "string", "description": "Optional Chrome tab for session cookies/fallback extraction."},
            "max_height": {"type": "string", "description": "Max video height (e.g. '720', '1080', 'best')."},
            "filename": {"type": "string", "description": "Optional output filename."},
            "output_dir": {"type": "string", "description": "Optional target download directory (defaults to scratch/ in subagents or ~/.sam/media_cache/)."},
        }),
        "arg_order": ["url", "media_type", "tab_name", "max_height", "filename", "output_dir"],
    },
    {
        "name": "generate_image",
        "group": "media",
        "description": "Generate an image file (.png/.jpg) from a text prompt using the configured Image Generation model (Imagen / Nano Banana / OpenRouter).",
        "parameters": _schema_obj({
            "prompt": {"type": "string", "description": "Detailed visual prompt describing the image."},
            "aspect_ratio": {"type": "string", "description": "Optional aspect ratio ('1:1', '16:9', '9:16', '4:3', '3:4')."},
            "number_of_images": {"type": "integer", "description": "Number of images (1-4, default 1)."},
            "output_path": {"type": "string", "description": "Optional output filename or path (defaults to ~/sam_workspace/media/)."},
            "model": {"type": "string", "description": "Optional model override."},
            "provider": {"type": "string", "description": "Optional provider override ('gemini' or 'openrouter')."},
        }, ["prompt"]),
        "arg_order": ["prompt", "aspect_ratio", "number_of_images", "output_path", "model", "provider"],
    },
    {
        "name": "generate_video",
        "group": "media",
        "description": "Generate an MP4 video from a text prompt (and optional reference image) using the configured Video Generation model (Veo / Omni / OpenRouter).",
        "parameters": _schema_obj({
            "prompt": {"type": "string", "description": "Motion/scene prompt for video generation."},
            "aspect_ratio": {"type": "string", "description": "Optional aspect ratio ('16:9', '9:16')."},
            "duration_seconds": {"type": "integer", "description": "Clip length in seconds (default 5)."},
            "image_path": {"type": "string", "description": "Optional local seed image path for image-to-video."},
            "output_path": {"type": "string", "description": "Optional output filename or path (defaults to ~/sam_workspace/media/)."},
            "model": {"type": "string", "description": "Optional model override."},
            "provider": {"type": "string", "description": "Optional provider override ('gemini' or 'openrouter')."},
        }, ["prompt"]),
        "arg_order": ["prompt", "aspect_ratio", "duration_seconds", "image_path", "output_path", "model", "provider"],
    },
    {
        "name": "generate_music",
        "group": "media",
        "description": "Generate original music / song / soundtrack using the configured Music model (Lyria 3.5 / Lyria 3 / OpenRouter).",
        "parameters": _schema_obj({
            "prompt": {"type": "string", "description": "Musical style, instruments, vocals/lyrics, and mood prompt."},
            "duration_seconds": {"type": "integer", "description": "Duration in seconds (default 30)."},
            "bpm": {"type": "integer", "description": "Optional tempo in BPM."},
            "instrumental": {"type": "boolean", "description": "Set true for instrumental-only music without vocals."},
            "output_path": {"type": "string", "description": "Optional output filename or path (defaults to ~/sam_workspace/media/)."},
            "model": {"type": "string", "description": "Optional model override."},
            "provider": {"type": "string", "description": "Optional provider override ('gemini' or 'openrouter')."},
        }, ["prompt"]),
        "arg_order": ["prompt", "duration_seconds", "bpm", "instrumental", "output_path", "model", "provider"],
    },
    {
        "name": "generate_audio",
        "group": "media",
        "description": "Synthesize voiceover or speech audio (.wav) from text using the configured Audio/TTS model (Gemini TTS / OpenRouter).",
        "parameters": _schema_obj({
            "text": {"type": "string", "description": "Speech text or script to synthesize."},
            "voice_name": {"type": "string", "description": "Optional voice name (Aoede, Puck, Charon, Kore, Fenrir)."},
            "language_code": {"type": "string", "description": "Optional BCP-47 language code (e.g. 'en-US')."},
            "output_path": {"type": "string", "description": "Optional output filename or path (defaults to ~/sam_workspace/media/)."},
            "model": {"type": "string", "description": "Optional model override."},
            "provider": {"type": "string", "description": "Optional provider override ('gemini' or 'openrouter')."},
        }, ["text"]),
        "arg_order": ["text", "voice_name", "language_code", "output_path", "model", "provider"],
    },
    {
        "name": "upload_file_to_web",
        "group": "browser",
        "description": "Upload a local file (video, image, .xlsx, .csv, .pdf) directly into a webpage <input type='file'> upload field in Chrome.",
        "parameters": _schema_obj({
            "file_path": {"type": "string", "description": "Local path to the file to upload."},
            "selector": {"type": "string", "description": "Optional CSS selector for the <input type='file'> or upload container."},
            "target_label": {"type": "string", "description": "Optional visible label/button text near the upload input."},
            "tab_name": {"type": "string", "description": "Optional Chrome tab ID or URL substring."},
        }, ["file_path"]),
        "arg_order": ["file_path", "selector", "target_label", "tab_name"],
    },

    # --- BROWSER TOOLS (SamTools Chrome Extension) ---
    {
        "name": "get_tab_info",
        "group": "browser",
        "description": "List open Chrome tabs with IDs, titles, and URLs.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "navigate_tab",
        "group": "browser",
        "description": "Switch to an existing Chrome tab by title/URL substring or open a new URL.",
        "parameters": _schema_obj({"url_or_title": {"type": "string"}}, ["url_or_title"]),
        "arg_order": ["url_or_title"],
    },
    {
        "name": "navigate_chrome_window",
        "group": "browser",
        "description": "Switch to a Chrome window or open a new Chrome window.",
        "parameters": _schema_obj({"url_or_name": {"type": "string"}}, ["url_or_name"]),
        "arg_order": ["url_or_name"],
    },
    {
        "name": "get_page_context",
        "group": "browser",
        "description": "Get lightweight page metadata, visible text, and interactive element labels for the active tab.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "get_dom_element",
        "group": "devtools",
        "description": "Get categorized interactive buttons, links, inputs, and dropdowns with CSS selectors.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "scan_dom_elements",
        "group": "devtools",
        "description": "Recursively scan interactive DOM elements (including Shadow DOM/iframes) with CSS selectors.",
        "parameters": _schema_obj({"types": {"type": "string", "description": "Optional element types filter."}}),
        "arg_order": ["types"],
    },
    {
        "name": "scan_page_text",
        "group": "browser",
        "description": "Extract clean visible text blocks from the active viewport.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "find_and_wait",
        "group": "browser",
        "description": "Wait until an element appears on the page.",
        "parameters": _schema_obj({
            "element_name": {"type": "string"},
            "timeout": {"type": "integer"},
        }, ["element_name"]),
        "arg_order": ["element_name", "timeout"],
    },
    {
        "name": "execute_dom_action",
        "group": "browser",
        "description": "Interact with a page element by label or selector (click, type, clear, press_key, wait_for). Do not pass tab IDs.",
        "parameters": _schema_obj({
            "target": {"type": "string", "description": "Element label, text, or selector."},
            "action": {"type": "string", "enum": ["click", "type", "clear", "press_key", "wait_for"]},
            "value": {"type": "string", "description": "Text to type or key to press (for type/press_key)."},
        }, ["target", "action"]),
        "arg_order": ["target", "action", "value"],
    },
    {
        "name": "scroll_page",
        "group": "browser",
        "description": "Scroll the active Chrome page up/down.",
        "parameters": _schema_obj({
            "direction": {"type": "string", "enum": ["up", "down", "top", "bottom"]},
            "amount": {"type": "integer"},
        }, ["direction"]),
        "arg_order": ["direction", "amount"],
    },
    {
        "name": "capture_screenshot",
        "group": "browser",
        "description": (
            "Capture the Chrome tab viewport as a PNG saved to ~/.sam/media_cache/ with exact CSS viewport dimensions, "
            "and optionally locate any visual UI target (`find_target`) via Gemini Vision to get exact (x, y) coordinates."
        ),
        "parameters": _schema_obj({
            "find_target": {"type": "string", "description": "Optional visual description of UI element to locate (returns x, y coordinates)."},
            "tab_name": {"type": "string", "description": "Optional Chrome tab ID or URL substring."},
        }),
        "arg_order": ["find_target", "tab_name"],
    },
    {
        "name": "coordinate_click_type",
        "group": "browser",
        "description": (
            "Click, type, or clear at exact viewport (x, y) coordinates (or pass `visual_target` to auto-screenshot & locate) "
            "when DOM scan cannot find canvas/custom/unlabeled elements."
        ),
        "parameters": _schema_obj({
            "x": {"type": "integer", "description": "X viewport CSS pixel coordinate (omit if passing visual_target)."},
            "y": {"type": "integer", "description": "Y viewport CSS pixel coordinate (omit if passing visual_target)."},
            "action": {"type": "string", "enum": ["click", "type", "clear_and_type", "clear"], "description": "Action to perform at (x, y)."},
            "text": {"type": "string", "description": "Text to type (for type / clear_and_type)."},
            "press_enter": {"type": "boolean", "description": "Press Enter key after typing/clicking."},
            "visual_target": {"type": "string", "description": "Optional UI element description to locate visually if x/y are omitted."},
            "tab_name": {"type": "string", "description": "Optional Chrome tab ID or URL substring."},
        }),
        "arg_order": ["x", "y", "action", "text", "press_enter", "visual_target", "tab_name"],
    },
    {
        "name": "get_inspect_element",
        "group": "devtools",
        "description": (
            "Inspect element(s) across Document/Shadow DOM/iframes to return exact verified CSS selectors "
            "(match_count=1), XPath, Playwright/Puppeteer locators, rect, and accessibility; also supports "
            "optional `action` ('click'|'type'|'clear'|'hover') to recover failed DOM clicks immediately."
        ),
        "parameters": _schema_obj({
            "selector": {"type": "string", "description": "CSS selector, XPath (`xpath/...`), or visible text/label query."},
            "tab_name": {"type": "string"},
            "action": {"type": "string", "enum": ["click", "type", "clear", "hover"], "description": "Optional DOM action to perform right on the inspected element."},
            "value": {"type": "string", "description": "Text to type when action='type'."},
            "x": {"type": "integer", "description": "Optional viewport X coordinate to inspect element at point."},
            "y": {"type": "integer", "description": "Optional viewport Y coordinate to inspect element at point."},
            "pick": {"type": "boolean", "description": "Interactive Chrome picker mode: lets Dev hover and click any element to return its exact selectors."},
        }),
        "arg_order": ["selector", "tab_name", "action", "value", "x", "y", "pick"],
    },
    {
        "name": "run_console_script",
        "group": "devtools",
        "description": "Execute JavaScript in the active page's MAIN DevTools console context.",
        "parameters": _schema_obj({
            "script": {"type": "string"},
            "tab_name": {"type": "string"},
        }, ["script"]),
        "arg_order": ["script", "tab_name"],
    },
    {
        "name": "get_console_logs",
        "group": "devtools",
        "description": "Fetch captured browser console logs and errors.",
        "parameters": _schema_obj({"tab_name": {"type": "string"}}),
        "arg_order": ["tab_name"],
    },
    {
        "name": "get_api_requests",
        "group": "devtools",
        "description": "List captured fetch/XHR API requests made by a browser tab.",
        "parameters": _schema_obj({"tab_name": {"type": "string"}}),
        "arg_order": ["tab_name"],
    },
    {
        "name": "get_api_request_details",
        "group": "devtools",
        "description": "Extract exact URL, method, auth tokens, headers, and payload for a captured API request (auto-pinned to working_artifacts).",
        "parameters": _schema_obj({
            "endpoint": {"type": "string", "description": "Endpoint substring or URL from get_api_requests."},
            "tab_name": {"type": "string"},
        }, ["endpoint"]),
        "arg_order": ["endpoint", "tab_name"],
    },
    {
        "name": "send_api_request",
        "group": "devtools",
        "description": "Send an HTTP/API request through the active tab session with cookies or Bearer auth.",
        "parameters": _schema_obj({
            "tab_name": {"type": "string"},
            "endpoint": {"type": "string"},
            "method": {"type": "string"},
            "auth_type": {"type": "string"},
            "auth_token": {"type": "string"},
            "body_type": {"type": "string"},
            "body": {"type": "string"},
            "headers": {"type": "string"},
            "timeout": {"type": "integer"},
        }, ["tab_name", "endpoint"]),
        "arg_order": ["tab_name", "endpoint", "method", "auth_type", "auth_token", "body_type", "body", "headers", "timeout"],
    },
    {
        "name": "start_browser_recording",
        "group": "devtools",
        "description": "Start recording browser DOM interactions.",
        "parameters": _schema_obj({"tab_name": {"type": "string"}}),
        "arg_order": ["tab_name"],
    },
    {
        "name": "stop_browser_recording",
        "group": "devtools",
        "description": (
            "Stop browser recording, compile DevTools steps with extracted variables into ~/.sam/recorded_macros/, "
            "and generate a variable-driven Automation Node (`macro_<slug>`) runnable via `run_node_tool` or Auto-Samscripts."
        ),
        "parameters": _schema_obj({
            "tab_name": {"type": "string"},
            "macro_name": {"type": "string"},
        }),
        "arg_order": ["tab_name", "macro_name"],
    },
    {
        "name": "navigate_back",
        "group": "browser",
        "description": "Navigate back in active tab history.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "navigate_forward",
        "group": "browser",
        "description": "Navigate forward in active tab history.",
        "parameters": _schema_obj({}),
        "arg_order": [],
    },
    {
        "name": "reload_tab",
        "group": "browser",
        "description": "Reload active browser tab.",
        "parameters": _schema_obj({"bypass_cache": {"type": "boolean"}}),
        "arg_order": ["bypass_cache"],
    },
    {
        "name": "close_tab",
        "group": "browser",
        "description": "Close a browser tab.",
        "parameters": _schema_obj({"tab_id": {"type": "integer"}}),
        "arg_order": ["tab_id"],
    },
]

_TOOL_BY_NAME: Dict[str, Dict[str, Any]] = {t["name"]: t for t in TOOL_DEFINITIONS}


def detect_initial_toolsets(user_text: str) -> Set[str]:
    """Determines initial conditional toolsets to load based on user intent."""
    q = (user_text or "").lower()
    # Always keep automations + devtools active on Main SAM so node authoring, API inspection,
    # DOM/console debugging, and Auth Vault capture never require indirect offloading.
    groups: Set[str] = {"core", "automations", "devtools"}
    if any(
        k in q
        for k in (
            "http", "www.", ".com", ".in", ".org", "tab", "chrome", "browser", "website", "webpage", "web page",
            "page", "site", "portal", "gmail", "email", "mail", "login", "click",
            "selector", "dom", "api", "endpoint", "token", "extension", "scrape", "leads",
            "instagram", "youtube", "facebook", "reel", "shorts", "grab", "download", "upload",
        )
    ):
        groups.add("browser")
    if any(
        k in q
        for k in (
            "image", "photo", "screenshot", "png", "jpg", "video", "mp4", "audio", "mp3", "wav", "transcribe",
            "instagram", "youtube", "facebook", "reel", "shorts", "media", "download", "grab", "watch", "see",
            "music", "song", "lyria", "soundtrack", "tts", "voiceover", "speech", "imagen", "veo", "generate ", "render ",
        )
    ):
        groups.add("media")
    if any(
        k in q
        for k in ("window", "open app", "launch", "desktop", "pdf", "wps", "excel", "app ")
    ):
        groups.add("desktop")
    if q.strip().startswith("/") or any(
        k in q
        for k in (
            "samscript", "automation", "workflow", "node", "labs", "addon", "add-on", "mcp",
            "auth", "jwt", "openapi", "swagger", "excel", ".xlsx", ".csv",
            ".deb", ".exe", "installer", "export app",
        )
    ):
        groups.add("automations")
    return groups


def get_tool_schemas(active_groups: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
    """Returns native JSON tool definitions for the requested progressive toolsets."""
    groups = set(active_groups or {"core", "automations", "devtools"})
    if "all" in groups:
        return list(TOOL_DEFINITIONS)
    if "subagent_devtools" in groups:
        groups.add("devtools")
    groups.add("core")
    groups.add("automations")
    groups.add("devtools")
    return [t for t in TOOL_DEFINITIONS if t["group"] in groups]


def native_call_to_args_and_display(tool_name: str, args_dict: Optional[Dict[str, Any]]) -> Tuple[List[str], str]:
    """
    Converts a native tool-call argument dictionary into:
      (ordered_args_list_for_handler, human_readable_command_string)
    Preserves multi-line strings and JSON without regex bracket splitting bugs.
    """
    args_dict = args_dict if isinstance(args_dict, dict) else {}
    spec = _TOOL_BY_NAME.get(tool_name)

    if tool_name == "read_file":
        path = str(args_dict.get("path", "")).strip()
        if args_dict.get("outline"):
            args_list = [path, "outline"]
            return args_list, f"read_file [{json.dumps(path)}, outline]"
        sl = args_dict.get("start_line")
        el = args_dict.get("end_line")
        if sl is not None and el is not None:
            args_list = [path, str(int(sl)), str(int(el))]
            return args_list, f"read_file [{json.dumps(path)}, {int(sl)}, {int(el)}]"
        if sl is not None:
            args_list = [path, str(int(sl))]
            return args_list, f"read_file [{json.dumps(path)}, {int(sl)}]"
        return [path], f"read_file [{json.dumps(path)}]"

    if not spec:
        args_list = [str(v) for v in args_dict.values() if v is not None and str(v) != ""]
        disp = f"{tool_name} [{', '.join(json.dumps(a) for a in args_list)}]"
        return args_list, disp

    args_list: List[str] = []
    arg_order = spec.get("arg_order", [])
    # Keep trailing non-empty values so positional slots stay aligned
    raw_vals: List[Optional[str]] = []
    for key in arg_order:
        val = args_dict.get(key)
        if val is None:
            raw_vals.append(None)
        elif isinstance(val, bool):
            raw_vals.append("true" if val else "false")
        elif isinstance(val, (dict, list)):
            raw_vals.append(json.dumps(val, ensure_ascii=False))
        else:
            s_val = str(val)
            raw_vals.append(s_val if s_val != "" else None)

    # Trim trailing Nones, convert intermediate Nones to ""
    while raw_vals and raw_vals[-1] is None:
        raw_vals.pop()
    args_list = [v if v is not None else "" for v in raw_vals]

    disp_parts = [json.dumps(a, ensure_ascii=False) if len(a) < 180 else json.dumps(a[:180] + "...", ensure_ascii=False) for a in args_list]
    return args_list, f"{tool_name} [{', '.join(disp_parts)}]"
