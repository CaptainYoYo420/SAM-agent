# SAM 9.1 OS — Complete Features, Architecture & Extreme-Task Guide

This document details every section, header, toolset, internal mechanism, step-by-step workflow, and extreme-scale capability built into **SAM 9.1 Desktop**.

---

## 1. Application Layout & Header Bar

The top header (`Header.tsx`) stays pinned across the main workspace so you can switch modes, models, keys, and themes without losing state:

| Header Zone | Element | What It Does |
| :--- | :--- | :--- |
| **Left Zone** | **SAM 9.1 Logo + Status Pill** | Shows animated thinking orb (`WORKING`) while executing tools or streaming, and `ONLINE` when idle. |
| **Center Zone** | **Icon Workspace Switcher** | Pure-icon toggle between **SAM Chat** (`💬`) and **Multi-Agent Room** (`👥`). Shows pulsing unread badges when a human-in-the-loop `ask_user` prompt awaits your answer. |
| **Right Zone** | **Model & Key Profile Switcher** | Displays active provider color dot (`Gemini`, `NVIDIA NIM`, `OpenRouter`, `AgentRouter`, `Local GGUF`), model name, and active key profile label. Click to switch models or failover order on the fly. |
| **Right Zone** | **Appearance Control** | Compact theme (`System` / `Light` / `Dark`) and global typography scaler (`Aa 85%`–`125%`) synced across every window. |
| **Right Zone** | **Account / Lock Controls** | Optional Firebase Access Gate sign-out & Admin Portal shortcut when enterprise lock mode is enabled. |

---

## 2. Section 1: SAM Chat (Main Autonomous Orchestrator)

### How SAM Chat Works Under the Hood
1. **KV-Cache Append-Only Context (`ContextWindowManager`)**:
   - `stable_prefix` contains SAM's core instructions, active tools, matched skills, available specialist subagent summaries (`@handle`), and pinned Daily Favorites (names only).
   - `context.md` tracks the active turn, compacted past tool calls (`[readed]`, `[viewed]`), and pinned `working_artifacts` (URLs, tokens, file paths) so critical data survives across long multi-turn runs while keeping idle context compact (`< 7,000` chars).
2. **Progressive Tool Disclosure (`tool_registry.py`)**:
   - Core, Automations, and DevTools declarations stay active on Main SAM.
   - Heavy groups (`browser`, `media`, `desktop`) activate automatically from query intent or via `activate_toolset [group]`.
3. **Parallel Native Tool Execution (`orchestrator.py`)**:
   - SAM dispatches multiple independent tool calls concurrently in a single turn and feeds all results back together without mutating earlier prefix turns.

### Input Bar & Controls (`InputBar.tsx`)
- **`+` Control Menu:**
  - **New Chat / Chat History:** Start isolated threads or resume previous conversations.
  - **Developer Laboratory:** Opens the dedicated Lab window.
  - **SAM Automations:** Opens the visual Samscript Workflow Studio.
  - **Live Notepad:** Opens the always-on-top Live Notepad & HTML Design window.
  - **Wipe Chat & HippoGraph:** Clears conversation and episodic memory when starting fresh.
- **`@` File Mentions:** Type `@filename` to fuzzy-search local files (`~/Downloads`, `~/Desktop`, `~/Documents`, workspace) and attach paths directly to your prompt.
- **Wake-Up Voice Controls (`Wake ON` + Slider):** Hands-free wake word detection (`"Wake up SAM"`, `"Hey SAM"`) with live mic level bar and adjustable **0–100% Voice Sensitivity**.
- **Voice Button:** Launches inline **Gemini Live** overlay right above the input bar.

### Implementation Plan Gate (`ImplementationPlanCard.tsx`)
- For complex multi-step coding or architecture tasks, SAM creates a structured `.md` plan file (`save_implementation_plan`), pauses cleanly at `pending_approval`, and waits for your approval or edits.
- Once approved, live step statuses (`pending` → `in_progress` → `done` / `failed` / `skipped`) update in real time inside the card.

### Resizable In-Panel Artifact Viewer (`ArtifactViewerPanel.tsx`)
- Clicking any generated file link, card, or header chip opens the split viewer directly inside SAM Chat.
- **Drag-to-Resize:** Drag the left vertical edge of the panel (`300px` up to full-split width; double-click handle to reset to `520px`). Width persists automatically.
- **Supported Native Previews:**
  - **Spreadsheets (`.xlsx`, `.csv`, `.tsv`):** Multi-sheet tabs + clickable rows.
  - **Documents (`.pdf`, `.docx`, `.pptx`):** Embedded PDF viewer + selectable extracted Text tab; structured Word headings/tables; PowerPoint slide cards + speaker notes.
  - **HTML / Markdown / Code:** Sandboxed HTML preview with text-selection bridge, rendered Markdown, and line-numbered source view.
  - **Video / Audio / Images:** HTTP `Range` streaming player with **`Ask SAM about current timestamp`** (`@MM:SS`) button.
- **Selection-to-Ask:** Highlight any text, click any Excel row, or capture a video/audio timestamp, then click **Ask SAM** to attach the exact excerpt as a quoted context chip in your next message.

---

## 3. Section 2: Multi-Agent Collaboration Room (`SubagentTeamPanel.tsx`)

Designed for parallel specialist execution where complex projects require isolated reasoning, dedicated workspaces, and supervisor coordination.

### Features & Working Steps
1. **Specialist Subagent Templates:** Each `@handle` defines a role, system prompt, allowed tools, allowed automation nodes, model/key override, and max turns (`2–200`, default `32`).
2. **Auto-Delegation from Main SAM:** Active subagent summaries are injected into SAM's `stable_prefix`, allowing Main SAM to call `run_subagent [handle, task]` automatically without you needing to type `@handle`.
3. **Live Agent Cards & Spinout Protection:**
   - Displays streaming thoughts, active tool badges, and step logs in real time.
   - Built-in **thought-only spinout circuit breaker** halts empty-turn loops early, prompts repeated-failure pivots, emits a 3-turns-remaining synthesis notice, and reports unfinished `max_turns_reached` runs honestly as `failed` instead of false success.
4. **Shared Artifacts & Project Feeds:** Subagents collaborate in isolated per-project rooms (`~/.sam/projects/<project_id>/`) and publish files into shared project artifacts.

---

## 4. Section 3: Gemini 4 Live & 3.8 Live Voice + Vision Mode

### Key Capabilities (`gemini_live_bridge.py`, `LiveVoiceContext.tsx`, `LiveModeView.tsx`)
- **Models Supported:** `gemini-4-live` (with configurable `minimal` / `low` / `medium` / `high` / `off` thinking levels and automatic fallback), `gemini-3.8-live`, `gemini-3.1-flash-live-preview`, and `gemini-2.5-flash-native-audio-latest`.
- **Two Live Vision Streams:**
  - **Chrome Tab Stream (`🌐 Chrome`):** Captures ~1 FPS JPEG frames directly from your active Chrome tab via the SAM Chrome Extension (`CAPTURE_LIVE_FRAME` over `ws://localhost:7331`), even when SAM OS sits over Chrome.
  - **OS Screen Share (`👁️ Vision`):** Uses `getDisplayMedia` for full-screen or application-window streaming.
- **Smart Delegation (`delegate_to_main_sam`):**
  - Live Voice handles fast, direct actions itself (switching Chrome tabs, DOM clicks, quick read-only terminal checks like `git status` or `nvidia-smi`, timers, notepad).
  - Complex tasks (package installs, multi-file codebases, building Excel/PDF/Word reports, deep research) are handed off cleanly to Main SAM in Chat Mode, and SAM Live speaks the verified outcome once Main SAM finishes.
- **Live Notepad Window (`LiveNotepadWindow.tsx`):**
  - Always-on-top notes window supporting Markdown tables, Mermaid diagrams, and **`write_html` live HTML design preview** inside a sandboxed frame.

---

## 5. Section 4: SAM Automations & Workflow Studio

A visual node-graph automation engine (`@xyflow/react`) supporting both deterministic flows and AI-driven batch loops:

### 1. Manual Samscripts (`M-samscript`)
- Sequential/branching visual flows combining browser navigation, DOM actions, API requests, Python scripts, file operations, and AI decision nodes (`Laya` / `AI_Scrap` / `AI_Mind`).

### 2. Auto-Samscripts (`Auto-samscript`, 1,000-Row Excel Batch Engine)
- Bind any workflow to an `.xlsx` / `.csv` sheet; SAM iterates rows automatically, substituting `[column_name]` variables into any node field (`supports_vars: true`) and writing outputs back into result columns.

### 3. Browser Recording → Parameterized Nodes (`recording_compiler.py`)
1. Call `start_browser_recording` (or use the Extension Recorder tab), perform clicks/inputs/navigation in Chrome, then call `stop_browser_recording`.
2. SAM automatically compiles:
   - A `.macro.json` + `.puppeteer.cjs` / `.playwright.js` script.
   - A dedicated **`macro_<slug>.py` Addon Node** with extracted input fields (`param_*`, `supports_vars: True`) ready for `run_node_tool` or Excel Auto-Samscripts.
   - The reusable built-in **`recorded_macro`** node (`Browser Macros` category).

### 4. API Replay & Auth Vault
- `get_api_requests` / `get_api_request_details` inspect live XHR/fetch traffic in Chrome.
- `capture_auth_profile` harvests native session cookies (including `HttpOnly`), headers, and tokens into Auth Vault.
- `generate_api_nodes` converts captured APIs or OpenAPI specs into reusable grouped API nodes; `send_api_request` replays requests directly inside tab context.

---

## 6. Section 5: Developer Laboratory (`LabWorkbench.tsx`)

Open via the `+` menu (`Developer Laboratory`) to manage every underlying subsystem:

| Lab Tab | Purpose & Controls |
| :--- | :--- |
| **Configuration ⚙️** | Manage multi-key Provider Profiles & Failover Sequence (`Gemini`, `NVIDIA NIM`, `OpenRouter`, `AgentRouter`, `Local GGUF`), **Local GGUF / llama.cpp** GPU model manager, **Media Generation Models** (separate Image, Video/Veo, Lyria Music, Audio/TTS selectors), **Skill Creation Engine**, **Context Window Limit** (`20K–100K`), **Live Voice & Thinking Level**, **Wake Sensitivity**, and **Persistent User Instructions**. |
| **Skills 🧠** | Browse all learned `SKILL.md` skills, inspect contents, and create new skills manually or via `create_tool_skill`. |
| **Favorites ⭐** | Pin up to **15 daily nodes/tools** and **5 tool groups** into SAM's `stable_prefix` as names only—preserving KV cache and minimal token footprint while keeping daily tools top-of-mind. |
| **Connected Tools & Extension 🛠️** | Live-test browser/DOM/filesystem/OS tools, inspect SamTools WebSocket status (`:7331`), and attach custom tools. |
| **Brain 1: Hippograph 🧠** | Query PageRank + decay episodic graph memories, inspect node/edge counts, or reset episodic/chat memory. |
| **Laya Decision Node 🔀** | Test and calibrate structured decision routing nodes. |

---

## 7. SAM Chrome Extension (Manifest V3)

Bundled in `sam-os/resources/samtools-extension/` under the **SAM** brand and icon:
- **Unified Exact Selector Engine (`content.js`):** Pierces open Shadow DOM and same-origin iframes (`querySelectorAllShadows`), verifies CSS uniqueness (`match_count === 1`), and emits `css`, `pierce`, `xpath`, `playwright`, and `puppeteer` locators.
- **Action Recovery (`get_inspect_element`):** If `execute_dom_action` misses an element, `get_inspect_element` locates exact verified selectors and can execute `click`, `type`, `clear`, `hover`, or interactive `pick` directly in one step.
- **DevTools & Media Capture:** Intercepts fetch/XHR traffic (`interceptor.js`), captures authenticated `blob:`/`CDN` video/image/audio streams (`grab_page_media`, `download_page_media`), uploads local files into `<input type="file">`, and streams ~1 FPS JPEG tab frames (`CAPTURE_LIVE_FRAME`) to Gemini Live.

---

## 8. How SAM Handles Extreme-Level Tasks

1. **1,000-Row Browser + API Data Pipelines:**
   - Record one web flow → compile to `macro_<slug>` → attach an Excel sheet in an Auto-Samscript → execute across hundreds of rows with `[column]` variable binding and Auth Vault session tokens.
2. **Multi-Day / Long-Horizon Codebase Engineering:**
   - Line-ranged `read_file`, `grap_text`, automatic disk spill (`~/.sam/spill/`) for huge outputs, KV-cache stable prefix, `compact_context` collapsing old reads into `[readed]`/`[viewed]`, and `research_codebase` offloading deep scans to isolated subagents.
3. **End-to-End Multimodal Content & Asset Creation:**
   - Generate images (`generate_image`), videos (`generate_video` via Veo/Omni), original music (`generate_music` via Lyria 3.5 / Lyria 3), voiceovers (`generate_audio` via Gemini TTS), and styled HTML/PDF/PPTX/Excel reports—then preview every output directly in the resizable Artifact Viewer and iterate via highlighted quotes.
4. **Hands-Free Voice + Live Browser Co-Piloting:**
   - Wake SAM with `"Wake up SAM"`, turn on `🌐 Chrome` Live Vision so SAM sees your active tab at ~1 FPS, collaborate on an implementation plan on screen, and let Live SAM delegate heavy coding or terminal builds to Main SAM while continuing to converse with you.
