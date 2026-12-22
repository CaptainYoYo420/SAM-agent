# SAM OS 8.5 — Comprehensive Technical Architecture & System Engineering Manual

> **Document Version:** 8.5.0
> **Classification:** Production / Core Engineering Specification
> **Target Audience:** AI Systems Engineers, Software Architects, Autonomous Agent Developers, and Large Language Models
> **Operating Environment:** Linux (X11 Native / Wayland with XWayland) & Cross-Platform Desktop Scaffolding
> **Key Paradigms:** Antigravity / Claude Code Unified Main-Agent Architecture • 3-File Rolling Context Engine (`context.md`) • Real-Time Gemini 3.8 Multimodal Live Voice & Vision Bridge • SamTools Chrome Extension WebSocket Protocol (Port 7331) • Browser Recording Compiler & Executable Macro Engine (`recording_compiler.py`) • Headless API Replay (`send_api_request`) • 1,000-Row Repetitive Batch Engine (`BatchPortalWorker` & `batch_run_excel`) • Zero-Tool Fast Path & Lean Final Synthesis • Toolcall Hippograph Memory (`toolcall_memory.py`) • Slash-Delimited Toolscripts (`toolscript_run`) • Zero-Occlusion 6ms `mss` RAM Vision • WhatsApp-Style Persistent Chat Feed & Episode History Drawer • Smart `@` File/Folder Path Resolving • Interactive PDF Report Cards

---

## Table of Contents

1. [System Overview & Architectural Philosophy](#1-system-overview--architectural-philosophy)
2. [End-to-End System Architecture & Dataflow](#2-end-to-end-system-architecture--dataflow)
3. [Deep Integration of Gemini 3.8 & Multi-Provider AI Architecture](#3-deep-integration-of-gemini-38--multi-provider-ai-architecture)
   - 3.1 Google GenAI SDK (`google-genai`) Client Architecture
   - 3.2 Gemini 3.8 Multimodal Live Voice & Vision WebSocket Bridge (`gemini_live_bridge.py`)
   - 3.3 Live Bidirectional Audio-Visual Streaming Protocol (PCM 24kHz & Screen Frames)
   - 3.4 Live Function Calling, Desktop Computer Use & SamTools Suite
   - 3.5 Real-Time System Context Sync & Memory Recall Directive
   - 3.6 Gemini Native 2D Bounding Box (`box_2d`) Grounding Math
   - 3.7 Multi-Provider Routing (Google Gemini, NVIDIA NIM, OpenRouter, AgentRouter)
4. [SamTools Chrome Extension Integration (Port 7331 WebSocket Bridge)](#4-samtools-chrome-extension-integration-port-7331-websocket-bridge)
   - 4.1 Manifest V3 Architecture: Service Worker, DOM Content Script & DevTools Interceptor
   - 4.2 WebSocket Connection Lifecycle, Handshake & Ping Protocol
   - 4.3 Bidirectional JSON Message Envelope & Correlated Request IDs
   - 4.4 Thread-Safe Synchronous & Asynchronous Python Bridge (`samtools_bridge.py`)
   - 4.5 Complete Catalog of 26+ Extension Tools & JSON Payloads
   - 4.6 Headless Browser API Replay (`send_api_request`) & Session Credential Inheritance
   - 4.7 Fallback Mechanism: Actual ChromeDriver via Playwright CDP (Port 9222)
5. [3-File Rolling Context Window Engine & `context.md` Specification](#5-3-file-rolling-context-window-engine--contextmd-specification)
   - 5.1 The `context.md` Structured JSON Schema
   - 5.2 3-File History Rotation Protocol (`context.md` $\rightarrow$ `history_1..3.md`)
   - 5.3 Output Pruning & Multi-Stage Collapsing Pipeline
   - 5.4 Cross-Turn State Retention (`previous_context_summary`)
   - 5.5 Dynamic Context Window Limit Slider (20K to 100K Tokens)
   - 5.6 Automated AI-Driven Compaction Engine
   - 5.7 Zero-Tool Fast Path on Turn 1 (Instant Response & Zero Token Waste)
   - 5.8 Multi-Tool Lean Synthesis Engine (`build_lean_synthesis_payload`)
6. [Toolcall Hippograph Memory Engine (`backend/memory/toolcall_memory.py`)](#6-toolcall-hippograph-memory-engine-backendmemorytoolcall_memorypy)
   - 6.1 Purpose & Separation from Conversational Memory
   - 6.2 SQLite Relational Schema & NetworkX Graph Topology
   - 6.3 Intent Tokenization & Keyword Overlap Scoring Algorithm
   - 6.4 Storage Rules: The Single-Step vs. `toolscript_run` Constraint
   - 6.5 Zero-Guess Selector Injection Workflow
7. [Global Command & Tool Execution Engine (`global_commands.py` & `extended_tools.py`)](#7-global-command--tool-execution-engine-global_commandspy--extended_toolspy)
   - 7.1 Text Command Parser Grammar & Balanced Bracket Resolution
   - 7.2 The `toolscript_run` Execution Engine (Slash `/` Delimiter)
   - 7.3 Exhaustive Tool Catalog: Signatures, Parameters & Execution Behavior
8. [Codebase Exploration & File Manipulation Engine](#8-codebase-exploration--file-manipulation-engine)
   - 8.1 `explore_folder`: Recursive Visual Tree with Noise Suppression
   - 8.2 `grap_text`: High-Speed Regex & Keyword Code Search
   - 8.3 `find_file` & `read_file`: Targeted Range & Chunk Reading
   - 8.4 `write_code`, Document Generation & Media Collapsing
9. [Desktop Hardware Automation & Zero-Occlusion Vision](#9-desktop-hardware-automation--zero-occlusion-vision)
   - 9.1 Zero-Occlusion 6ms `mss` RAM Screen Capture
   - 9.2 Focus-Safe Window Unmapping & Compositor Repaint Protocol
   - 9.3 Pure X11 Desktop Hardware Automation (`desktop_driver.py`)
   - 9.4 AT-SPI Linux Accessibility Tree Scanner (`ui_tree_scanner.py`)
10. [Dual-Brain Persistent Memory Architecture](#10-dual-brain-persistent-memory-architecture)
    - 10.1 Brain 1: Associative Episodic Memory Graph with 15-Chat Distiller
    - 10.2 Brain 2: Procedural Vector Memory Store (`procedural_store.py`)
    - 10.3 Temporary Task Working Memory (`temp_memory.py`)
11. [Browser Recording Compiler & Executable Macro Engine (`recording_compiler.py`)](#11-browser-recording-compiler--executable-macro-engine)
    - 11.1 DevTools Recorder Protocol & Schema Parsing
    - 11.2 Parameter Detection & Dynamic Template Generation
    - 11.3 Macro Storage (`~/.sam/recorded_macros/`) & Script Registration
    - 11.4 Sequential Execution & Step-Level Failure Reporting (`run_recorded_macro`)
12. [High-Speed 1,000-Row Repetitive Batch Engine (`BatchPortalWorker` & `batch_run_excel`)](#12-high-speed-1000-row-repetitive-batch-engine)
    - 12.1 Out-of-Band Execution Architecture & Context Isolation
    - 12.2 API Replay Mode vs. DOM Macro Mode
    - 12.3 Row-Level Checkpointing & Auto-Save Recovery (`sam_batch_status`)
    - 12.4 The 1,000-Row Repetitive Task Playbook
13. [Frontend Desktop Shell & User Interface Architecture (Electron + React 18)](#13-frontend-desktop-shell--user-interface-architecture-electron--react-18)
    - 13.1 Electron Window Scaffolding & Process Isolation
    - 13.2 WhatsApp-Style Continuous Scrollback Chat Feed (`ChatFeed.tsx`)
    - 13.3 Claude-Style Multi-Stage Thinking Timeline (`ThinkingBlock.tsx`)
    - 13.4 Smart File & Folder Mentions with Real-Time `@` Autocomplete
    - 13.5 Interactive PDF Report Cards (`PdfReportCard.tsx`)
    - 13.6 Sliding History Drawer & One-Click Re-Run
    - 13.7 Full-Screen Liquid Smoke Aura Overlay
14. [Complete REST API & Electron IPC Reference](#14-complete-rest-api--electron-ipc-reference)
    - 14.1 FastAPI Server Endpoints
    - 14.2 Electron IPC Channels
15. [Installation, Configuration & Operational Lifecycle](#15-installation-configuration--operational-lifecycle)
16. [Engineering Verification & Self-Healing Principles](#16-engineering-verification--self-healing-principles)

---

## 1. System Overview & Architectural Philosophy

**SAM OS** (System Automation Machine) is an autonomous, desktop-native AI operating system assistant designed for full-computer control across Linux workstations. Unlike web-confined chatbots or sterile sandbox automations, SAM operates directly inside the user's authentic desktop environment: controlling Google Chrome, interacting with local GUI applications, inspecting multi-gigabyte codebases, managing background processes, and conversing seamlessly through multimodal text, audio, and visual channels.

### Core Architectural Pillars:

1. **Unified Main-Agent Model:** Eliminates high-latency, multi-hop subagent swarms in favor of a single, highly capable ReAct operator modeled on Google Antigravity and Claude Code.
2. **File-Backed Rolling Context (`context.md`):** Replaces monolithic chat histories with a structured, rotating 3-file JSON context engine that isolates transient step snapshots from durable knowledge.
3. **Deep Gemini 3.8 Multimodal Live Integration:** Employs Google's latest multimodal models for sub-second, bidirectional voice calls, live desktop screen vision, and real-time function calling.
4. **Hardware & Extension-Level Web Automation:** Dual-tier browser control featuring the custom **SamTools Chrome Extension** running on port 7331 for in-depth DevTools introspection, complemented by a native Playwright CDP driver on port 9222.
5. **Zero-Guess Toolcall Memory:** Uses an associative graph memory to store historical tool execution sequences and DOM selectors, allowing SAM to execute scripts without guessing element names or repeating prior errors.
6. **Transparent, Controllable Desktop Experience:** Features Claude-style multi-stage thinking timelines, WhatsApp-style persistent chat scrollback, instant hard-stop execution (`SIGKILL`), and an interactive PDF reporting engine.

---

## 2. End-to-End System Architecture & Dataflow

```mermaid
flowchart TD
    subgraph Frontend_Layer ["Electron Desktop Shell & UI Layer (React 18 + Tailwind)"]
        ElectronMain["Electron Main Process (src/main/index.ts)<br/>580x780 Companion Window • Sidecar Supervisor"]
        Preload["Preload Context Bridge (src/preload/index.ts)<br/>window.samAPI (IPC & HTTP Proxy)"]
        ChatUI["Chat Feed (ChatFeed.tsx)<br/>WhatsApp Scrollback • MarkdownRenderer • PdfReportCard"]
        ThinkingUI["Thinking Timeline (ThinkingBlock.tsx)<br/>Reasoning • Real-time Tool Commands • Output Drawer"]
        InputUI["Smart Input Bar (InputBar.tsx)<br/>@ File Autocomplete • Voice Trigger • Hard Stop Button"]
        LiveView["Live Mode View (LiveModeView.tsx)<br/>Gemini 3.8 Real-Time Voice & Screen Stream"]
        SettingsUI["Settings Drawer (ConfigDrawer.tsx)<br/>Model Router • 3 Core Instructions • Context Slider (20K-100K)"]

        ChatUI <--> Preload
        ThinkingUI <--> Preload
        InputUI <--> Preload
        LiveView <--> Preload
        SettingsUI <--> Preload
        Preload <--> ElectronMain
    end

    subgraph Sidecar_Layer ["Persistent Python AI Sidecar (127.0.0.1:8765)"]
        FastAPI["server.py (FastAPI HTTP REST & SSE Dispatcher)"]
        Orchestrator["orchestrator.py (Master Operator)<br/>ReAct Loop (max_turns=25) • Dual-Response Handler"]
        ContextSys["context_window_system.py (Context Manager)<br/>Live context.md • 3-File History • Output Collapsing"]
        LiveBridge["gemini_live_bridge.py (Gemini 3.8 Live Bridge)<br/>WebSocket /ws/gemini-live • Audio/Vision Bidi Stream"]
        AIClient["gemini_client.py (Multi-Provider Client)<br/>Google GenAI SDK • NVIDIA NIM • OpenRouter"]

        FastAPI --> Orchestrator
        FastAPI --> LiveBridge
        Orchestrator --> ContextSys
        Orchestrator --> AIClient
    end

    subgraph Memory_Layer ["Associative Persistent Memory (~/.sam/)"]
        ToolcallMem["toolcall_memory.py (Toolcall Hippograph)<br/>SQLite task_episodes & graph_edges • NetworkX DiGraph"]
        EpisodicMem["episodic_graph.py (Brain 1: Episodic Memory)<br/>15-Chat Unread Buffer • Batch Gemini Distiller"]
        ProceduralMem["procedural_store.py (Brain 2: Procedural Store)<br/>ChromaDB Semantic Vector Store"]
        TempMem["temp_memory.py (Working Memory)<br/>Batch Cursors • Data Tables • Clipboard TSV Export"]

        ContextSys <--> ToolcallMem
        ContextSys <--> EpisodicMem
        ContextSys <--> ProceduralMem
        Orchestrator <--> TempMem
    end

    subgraph Execution_Layer ["Automation Drivers & System Connectors"]
        GlobalCmd["global_commands.py (GlobalCommandExecutor)<br/>Parser Grammar • toolscript_run Engine (Slash / Delimiter)"]
        ExtendedTools["extended_tools.py (ExtendedToolsExecutor)<br/>explore_folder • grap_text • read_file • create_pdf"]
        SamToolsBridge["samtools_bridge.py (WebSocket Server on Port 7331)<br/>Bidirectional JSON RPC to SamTools Extension"]
        ActualChrome["chrome_connector.py (ActualChromeDriver)<br/>Playwright CDP 9222 • Persistent sam-chrome-profile"]
        DesktopDriver["desktop_driver.py (DesktopDriver)<br/>xdotool • xclip • wmctrl Hardware Control"]
        VisionEngine["vision_engine.py (VisionEngine)<br/>mss 6ms RAM Screen Capture • box_2d Math"]

        GlobalCmd --> SamToolsBridge
        GlobalCmd --> ActualChrome
        GlobalCmd --> DesktopDriver
        GlobalCmd --> VisionEngine
        GlobalCmd --> ExtendedTools
    end

    subgraph External_Web ["Chrome Browser & Extension"]
        Extension["SamTools Chrome Extension (Manifest V3)<br/>content.js (DOM) • interceptor.js (DevTools Network/Console)"]
        ChromeCDP["Google Chrome Native Instance (Port 9222)"]

        SamToolsBridge <-->|"ws://localhost:7331"| Extension
        ActualChrome <-->|"CDP WebSocket"| ChromeCDP
    end

    ElectronMain <-->|"HTTP & SSE (127.0.0.1:8765)"| FastAPI
    Orchestrator --> GlobalCmd
```

---

## 3. Deep Integration of Gemini 3.8 & Multi-Provider AI Architecture

SAM OS 8.4 is architected specifically around the state-of-the-art multimodal reasoning capabilities of Google's **Gemini 3.8** and Gemini 2.5/3.1 model families.

### 3.1 Google GenAI SDK (`google-genai`) Client Architecture
Located in [`backend/core/gemini_client.py`](./backend/core/gemini_client.py), SAM leverages the official `google-genai` SDK (`from google import genai` and `from google.genai import types`):
- **Client Instantiation:**
  ```python
  self._client = genai.Client(api_key=self._gemini_api_key)
  ```
- **Asynchronous Execution:** Generation is performed using non-blocking asynchronous coroutines via `client.aio.models.generate_content`:
  ```python
  response = await self._client.aio.models.generate_content(
      model=self._gemini_model,
      contents=prompt,
      config=types.GenerateContentConfig(
          system_instruction=system_instruction or None,
          temperature=0.4,
          max_output_tokens=8192,
      ),
  )
  ```
- **Dual-Response Protocol Support:** Because SAM requires structured dual outputs (`user_message {"..."}` plus an optional `Tool_Name [...]`), the generation configuration avoids restrictive native tool declarations during standard ReAct turns, preserving raw formatting flexibility and eliminating schema mismatch exceptions.

### 3.2 Gemini 3.8 Multimodal Live Voice & Vision Bridge (`gemini_live_bridge.py`)
SAM OS features a real-time, low-latency audio-visual companion engine implemented in [`backend/core/gemini_live_bridge.py`](./backend/core/gemini_live_bridge.py) and exposed via the FastAPI route `WebSocket /ws/gemini-live`:

```text
Electron UI (LiveModeView.tsx)
  │  ▲  Audio Input (PCM 16-bit / 16kHz) + Screen Frames (JPEG base64)
  │  │  Audio Output (PCM 16-bit / 24kHz) + Live Transcripts
  ▼  │
FastAPI WebSocket Handler (/ws/gemini-live)
  │  ▲  bidirectional WebSocket tunnel
  ▼  │
Google Gemini Multimodal Live API (bidiGenerateContent v1alpha)
```

- **Live Model Mapping:**
  ```python
  LIVE_MODEL_MAP = {
      "gemini-3.8-live": "gemini-3.8-live",
      "gemini-3.1-flash-live": "gemini-3.1-flash-live-preview",
      "gemini-2.5-flash-live": "gemini-2.5-flash-native-audio-latest",
  }
  ```
- **Session Establishment:** The bridge initializes a persistent, duplex streaming session using Google's `v1alpha` API:
  ```python
  client = genai.Client(api_key=api_key, http_options={"api_version": "v1alpha"})

  live_config = types.LiveConnectConfig(
      response_modalities=[types.Modality.AUDIO],
      speech_config=types.SpeechConfig(
          voice_config=types.VoiceConfig(
              prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
          )
      ),
      system_instruction=types.Content(parts=[types.Part.from_text(text=live_persona_prompt)]),
      tools=build_live_tool_declarations(),
      input_audio_transcription=types.AudioTranscriptionConfig(),
      output_audio_transcription=types.AudioTranscriptionConfig(),
  )

  async with client.aio.live.connect(model=model, config=live_config) as session:
      # Duplex communication loop
  ```

### 3.3 Live Bidirectional Audio-Visual Streaming Protocol
The WebSocket connection runs two concurrent asynchronous loops:

1. **Client to Gemini Stream (`client_to_gemini`):**
   - **Audio Chunks:** Receives raw PCM 16-bit audio from the frontend microphone and dispatches it via `session.send(input={"data": b64_audio, "mime_type": "audio/pcm;rate=16000"}, end_of_turn=False)`.
   - **Visual Screen Frames:** When vision mode is active, the frontend sends periodic JPEG snapshots of Dev's screen (`mime_type: image/jpeg`), allowing Gemini 3.8 to see exactly what Dev is looking at in sub-second latency.
   - **Text Prompts:** Injects real-time text interruptions or notes as `types.Content(parts=[types.Part.from_text(text=user_text)])`.

2. **Gemini to Client Stream (`gemini_to_client`):**
   - **Audio Playback:** Listens on `session.receive()` and forwards raw audio output (`data.server_content.model_turn.parts[].inline_data.data`) to Electron for continuous playback at 24,000 Hz.
   - **Real-Time Transcripts:** Streams text transcription parts (`input_audio_transcription` and `output_audio_transcription`) directly to the chat feed.

### 3.4 Live Function Calling, Desktop Computer Use & SamTools Suite
Unlike standard voice assistants that only speak, Gemini 3.8 Live is equipped with full native function declarations across both the desktop operating system and Google Chrome:
- **Desktop Computer Use Functions:**
  - `screen_capture [grid_w, grid_h]`: Instant X11 RAM screen grab for visual grounding.
  - `desktop_click [action, target, box_2d]`: Mouse click, double click, or right click. Supports Gemini native normalized bounding boxes `[ymin, xmin, ymax, xmax]` (0..1000) with automatic display pixel scaling, as well as numbered grid targets.
  - `desktop_write [text, focus_window, target_box]`: Keyboard typing into active window selection or grid target.
  - `desktop_key_press [keys, focus_window]`: Native hotkey combinations (`Return`, `ctrl+c`, `Escape`, `alt+Tab`).
  - `focus_window [window_name]`: Brings target desktop window to the foreground via `wmctrl`.
  - `open_app [app_name]`: Launches local Linux desktop application.
  - `get_opened_windows []`: Lists active X11 windows, titles, and IDs.
- **SamTools Extension Browser Suite (Port 7331):**
  - Completely replaces deprecated standalone browser calls with the extension-backed suite: `get_page_context`, `execute_dom_action`, `navigate_tab`, `get_tab_info`, `scan_dom_elements`, `scroll_page`, `get_api_requests`, `get_api_request_details`, `send_api_request`, `run_console_script`, `start_browser_recording`, `stop_browser_recording`.
- **Bidirectional Tool Execution Loop:**
  When Gemini emits a `tool_call`:
  1. The bridge captures `call = data.tool_call.function_calls[0]`.
  2. Notifies Electron via WebSocket: `{"type": "tool_call", "name": call.name, "args": call.args}`.
  3. Executes the command through `GlobalCommandExecutor`.
  4. Returns the result immediately back to the live session:
     ```python
     await session.send(
         input=types.LiveClientContent(
             turns=[
                 types.Content(
                     parts=[
                         types.Part.from_function_response(
                             name=call.name,
                             id=call.id,
                             response={"result": exec_res.get("remarks") or exec_res.get("result")},
                         )
                     ]
                 )
             ]
         )
     )
     ```
  5. The execution event is recorded to `ToolcallMemory` and `live_feed.json`, maintaining a complete audit trail.

### 3.5 Real-Time System Context Sync & Memory Recall Directive
Located in `GeminiLiveBridge._build_context_aware_persona()`:
- **Live State Ingestion:** Injects the active state directly from `context.md` on every connection:
  - `Active Windows:` Open X11 desktop applications and window titles.
  - `Open Chrome Tabs:` Synced tab URLs and titles from the SamTools extension.
  - `Previous Task Summary:` Cross-turn operational knowledge and prior code/file inspection summaries.
  - `Retrieved Long-Term Memories:` Relevant user preferences and workflows from Brain 1.
  - `Recent Conversations:` Last 10 turns formatted cleanly as `Dev:` and `SAM:`.
- **Authentic Vocal Persona & Conciseness Directives:**
  Configured to speak with an authentic, warm, expressive female personality (`voice="Aoede"` or user-configured). Eliminates performative robotic filler ("I would be glad to help") in favor of natural 1–2 sentence spoken turns.
- **Critical Memory Directive & `get_memories`:**
  Whenever Dev asks if SAM remembers a past event, project detail, or preference, SAM says *"Let me recall that..."* and immediately executes `get_memories [query_text]`. The tool executes a dual query against both `EpisodicMemory` (Brain 1) and `ToolcallMemory` (Brain 3), allowing SAM to recall exact previous parameters, selectors, and workflows.
- **Turn Synchronization:**
  Upon completion of live turns, spoken user inputs and assistant transcripts are appended to `recent_chats.json` and synchronized into `previous_context_summary` in `context.md`, ensuring conversational continuity across voice and text modes.

### 3.5 Gemini Native 2D Bounding Box (`box_2d`) Grounding Math
Gemini multimodal models output visual grounding coordinates in a standardized `0..1000` normalized bounding box:
$$\text{box\_2d} = [y_{\text{min}}, x_{\text{min}}, y_{\text{max}}, x_{\text{max}}]$$

Implemented in [`backend/automation/vision_engine.py`](./backend/automation/vision_engine.py):
```python
def box2d_to_native(box_2d: list[float], screen_w: int, screen_h: int) -> tuple[int, int]:
    ymin, xmin, ymax, xmax = box_2d
    cx_norm = (xmin + xmax) / 2.0
    cy_norm = (ymin + ymax) / 2.0
    nx = int(round((cx_norm / 1000.0) * screen_w))
    ny = int(round((cy_norm / 1000.0) * screen_h))
    return max(0, min(screen_w - 1, nx)), max(0, min(screen_h - 1, ny))
```
This mathematical conversion allows SAM to click on buttons, icons, and menus with sub-pixel visual accuracy across arbitrary display resolutions without requiring heavy local vision models.

### 3.6 Multi-Provider Routing
SAM supports hot-swapping between frontier providers via [`gemini_client.py`](./backend/core/gemini_client.py):
- **Google Gemini:** Direct integration with `gemini-3.8-live`, `gemini-3.1-flash-lite`, `gemini-2.5-pro`, and `gemini-2.5-flash`.
- **NVIDIA NIM:** Compatible with OpenAI SDK protocol (`base_url="https://integrate.api.nvidia.com/v1"`), supporting `meta/llama-3.1-70b-instruct`, `meta/llama-3.1-405b-instruct`, and `deepseek-ai/deepseek-r1`.
- **OpenRouter & AgentRouter:** Provides access to arbitrary open-source and proprietary models with custom API keys and base URLs.

---

## 4. SamTools Chrome Extension Integration (Port 7331 WebSocket Bridge)

The **SamTools Chrome Extension** is SAM's flagship browser integration layer, providing native Chrome DevTools Protocol capabilities directly from within the user's authentic browsing session.

```
┌────────────────────────────────────────────────────────┐
│               AI Sidecar (Python Server)               │
│                 ws://localhost:7331                    │
└───────────────────────────▲────────────────────────────┘
                            │ Bidirectional WebSocket JSON
┌───────────────────────────▼────────────────────────────┐
│      SamTools Chrome Extension (Manifest V3)           │
│      background.js (Extension Service Worker)          │
└─────────────▲────────────────────────────▲─────────────┘
              │                            │
┌─────────────▼─────────────┐ ┌────────────▼─────────────┐
│  content.js (DOM Engine)  │ │ interceptor.js (DevTools)│
│  Interactive Elements,    │ │ Captures fetch/XHR APIs, │
│  Clicks, Input, Scrolling │ │ Auth Tokens, Console Logs│
└───────────────────────────┘ └──────────────────────────┘
```

### 4.1 Manifest V3 Architecture & Component Isolation
The extension consists of three distinct layers operating inside Google Chrome:
1. **Background Service Worker (`background.js`):**
   - Maintains the WebSocket client connection to `ws://localhost:7331`.
   - Manages tabs and windows via `chrome.tabs`, `chrome.windows`, and `chrome.debugger` APIs.
   - Captures viewport screenshots via `chrome.tabs.captureVisibleTab(null, {format: 'png'})`.
   - Records user interaction macros in Chrome DevTools Recorder format.
2. **DOM Content Script (`content.js`):**
   - Injected into all web pages matching `<all_urls>`.
   - Traverses the active DOM to generate structured, human-readable element lists (`GET_PAGE_CONTEXT`).
   - Simulates authentic user interactions: scrolling, focus, typing into textareas and contenteditable elements, and dispatching trusted `MouseEvent` sequences.
3. **MAIN World Interceptor (`interceptor.js`):**
   - Injected into the page's execution context (not the isolated extension world).
   - Monkey-patches `window.fetch` and `XMLHttpRequest.prototype.open/send` to capture all API traffic, authorization headers, bearer tokens, request payloads, and response bodies (`GET_API_Requests`).
   - Hooks `console.log`, `console.warn`, and `console.error` to stream runtime errors and logs to the AI (`GET_CONSOLE_LOGS`).

### 4.2 WebSocket Connection Lifecycle & Handshake
- **Connection Target:** Defaults to `ws://localhost:7331` (configurable via `chrome.storage.local` key `st_ws_url`).
- **Automatic Reconnection:** If the Python sidecar restarts, the extension attempts exponential backoff reconnection every 2–5 seconds.
- **Handshake Message:** Upon connecting, the extension transmits an initial handshake frame:
  ```json
  {
    "type": "handshake",
    "agent": "SamTools",
    "version": "1.0.0",
    "capabilities": [
      "SCAN_DOM_ELEMENTS", "SCAN_PAGE_TEXT", "GET_PAGE_CONTEXT",
      "EXECUTE_DOM_ACTION", "EXECUTE_COORDINATE_ACTION", "SIMULATE_KEY",
      "GET_VIEWPORT_SIZE", "CAPTURE_SCREENSHOT", "HIGHLIGHT_ELEMENT",
      "HIGHLIGHT_COORDINATE", "GET_TAB_INFO", "SCROLL_PAGE",
      "NAVIGATE_TAB", "NAVIGATE_CHROME_WINDOW", "GET_API_Requests",
      "GET_API_REQUEST_DETAILS", "GET_INSPECT_ELEMENT", "GET_CONSOLE_LOGS",
      "RUN_CONSOLE_SCRIPT", "Start_browser_recording", "Stop_browser_recording",
      "NAVIGATE_BACK", "NAVIGATE_FORWARD", "DUPLICATE_TAB", "CLOSE_TAB", "RELOAD_TAB"
    ]
  }
  ```

### 4.3 Bidirectional JSON Message Envelope & Correlated Request IDs
Every command dispatched from Python to the extension carries a globally unique request identifier:
```text
req_id = "sam-" + str(int(time.time() * 1000)) + "-" + uuid.uuid4().hex[:6]
```

- **Agent Request Envelope:**
  ```json
  {
    "id": "sam-1731612000000-a1b2c3",
    "action": "EXECUTE_DOM_ACTION",
    "payload": {
      "target": "Compose",
      "action": "click"
    }
  }
  ```
- **Extension Response Envelope:**
  ```json
  {
    "id": "sam-1731612000000-a1b2c3",
    "status": "SUCCESS",
    "result": "Clicked element 'Compose' successfully."
  }
  ```

### 4.4 Thread-Safe Synchronous & Asynchronous Python Bridge (`samtools_bridge.py`)
Located in [`backend/automation/samtools_bridge.py`](./backend/automation/samtools_bridge.py):
- **Singleton Daemon:** Managed via `SamToolsBridge.get_instance(port=7331)`. The WebSocket server runs on its own background thread (`samtools_ws_server`) with a dedicated `asyncio` event loop.
- **Dual Calling Interfaces:**
  - `call_action(action, payload, timeout=25.0)`: Coroutine safe to call from FastAPI endpoints and async ReAct loops.
  - `call_action_sync(action, payload, timeout=25.0)`: Synchronous method utilizing `asyncio.run_coroutine_threadsafe(..., self._loop)` to allow CLI scripts and standalone workers to interact with the browser without managing async event loops.

### 4.5 Complete Catalog of 25+ Extension Tools & JSON Payloads

#### 1. Navigation & Tab Management
- `NAVIGATE_TAB [url_or_name]`: Switches to an existing tab matching the title or URL substring, or navigates to the target URL.
  - Payload: `{"url_or_name": "https://mail.google.com"}`
- `NAVIGATE_CHROME_WINDOW [url_or_name]`: Switches between distinct Chrome OS application windows.
- `GET_TAB_INFO []`: Returns tab IDs, window IDs, titles, and active statuses across all Chrome windows.
- `NAVIGATE_BACK []` / `NAVIGATE_FORWARD []`: Controls browser history navigation.
- `RELOAD_TAB [bypassCache=false]`: Refreshes active tab.
- `CLOSE_TAB [tabId]`: Closes targeted tab (or active tab if omitted).
- `DUPLICATE_TAB [count=1]`: Duplicates active tab.

#### 2. Page Inspection & DOM Extraction (LLM Optimized)
- `GET_PAGE_CONTEXT []`: SAM's primary observation tool. Returns a structured Markdown document containing:
  - `[PAGE INFO]`: URL, page title, viewport dimensions.
  - `[INTERACTIVE DOM ELEMENTS]`: Table of clickable buttons, input fields, links, and dropdowns with exact targeting names.
  - `[PAGE TEXT CONTENT]`: Visible text extracted from the viewport.
- `SCAN_DOM_ELEMENTS [selector]`: Deep recursive extraction of interactive nodes matching CSS selectors.
- `SCAN_PAGE_TEXT []`: Extracts readable text blocks with coordinate positions.

#### 3. Human-Like DOM Interactions
- `EXECUTE_DOM_ACTION [target, action, value]`:
  - `target`: Element visible label or placeholder (e.g. `"Compose"`, `"To"`, `"Subject"`).
  - `action`: `"click"`, `"type"`, `"clear"`, `"press_key"`, or `"wait_for"`.
  - `value`: Text string to type or key to press.
- `EXECUTE_COORDINATE_ACTION [x, y, actionType="click", textValue]`: Direct interaction at viewport pixel coordinates.
- `SIMULATE_KEY [key]`: Dispatches hardware key events (`Enter`, `Tab`, `Escape`, `Backspace`).
- `SCROLL_PAGE [direction="down", amount=500]`: Smoothly scrolls the active tab or container.

#### 4. DevTools Network & Console Introspection
- `GET_API_Requests [tab_name]`: Lists all fetch and XHR network endpoints called by the tab since it opened.
- `GET_API_REQUEST_DETAILS [endpoint, tab_name]`: Extracts complete network request details, including request headers, bearer tokens, request payloads, and JSON response bodies.
- `send_api_request [tab_name, endpoint, method, auth_type, auth_token, body_type, body, headers, timeout]`: Replays API requests headlessly inside the tab context with full session cookie or Bearer auth inheritance.
- `GET_CONSOLE_LOGS [tab_name]`: Returns browser console output, including errors, warnings, and unhandled exceptions.
- `RUN_CONSOLE_SCRIPT [script, tab_name]`: Evaluates arbitrary JavaScript in the page's main window context.

#### 5. Developer Tools Recorder & Visuals
- `Start_browser_recording [tab_name]`: Begins recording user interaction steps.
- `Stop_browser_recording [tab_name]`: Ends recording and auto-compiles captured DevTools Recorder actions into an executable, parameterized macro in `~/.sam/recorded_macros/`.
- `CAPTURE_SCREENSHOT []`: Captures the current viewport as a Base64-encoded PNG image.
- `GET_VIEWPORT_SIZE []`: Returns `{width, height, devicePixelRatio}`.
- `HIGHLIGHT_ELEMENT [elementId]` / `HIGHLIGHT_COORDINATE [x, y]`: Visually flashes a neon border or ripple over elements on screen.

### 4.6 Headless Browser API Replay (`send_api_request`) & Session Credential Inheritance
Form filling, portal searches, and multi-step submissions across heavy single-page web applications (e.g. portals, CRMs, lead engines) often suffer from DOM flakiness, animations, and slow rendering.

SAM OS v8.5 introduces **Headless Browser API Replay** via `send_api_request`:
```json
{
  "id": "req-1731612000000-xyz",
  "action": "send_api_request",
  "payload": {
    "tab_name": "PortalTab",
    "endpoint": "/api/v2/leads/create",
    "method": "POST",
    "auth_type": "none",
    "body_type": "json",
    "body": {
      "name": "Jane Doe",
      "mobile": "9876543210",
      "plan": "Comprehensive"
    },
    "headers": {
      "Accept": "application/json"
    },
    "timeout": 15000
  }
}
```

#### Key Technical Guarantees:
1. **Zero-Login Authentication & Credential Inheritance:**
   When `auth_type="none"` or `""`, the SamTools content script executes the request via native `fetch` with `credentials: "include"`. This automatically attaches the tab's active HTTP-only session cookies, session tokens, and CSRF protection headers without requiring the user to disclose passwords or API tokens.
2. **Bearer Token Support:**
   If the target API uses bearer tokens captured earlier via `GET_API_REQUEST_DETAILS`, setting `auth_type="Bearer"` and `auth_token="<jwt>"` injects standard `Authorization: Bearer <token>` headers.
3. **Dynamic Network Timeout Protection:**
   The bridge dynamically computes the WebSocket and HTTP timeout:
   $$\text{Timeout} = \left(\frac{\text{payload.timeout}}{1000.0}\right) + 5.0\text{ seconds}$$
   Defaulting to 20.0 seconds total, preventing premature connection drops during heavy backend processing.
4. **Context Overflow Protection (4,000-Character Response Guard):**
   Responses are truncated to a maximum of 4,000 characters before inclusion in tool remarks, ensuring that megabyte JSON responses from search queries or database exports never bloat `context.md`.

### 4.7 Fallback Mechanism: Actual ChromeDriver via Playwright CDP (Port 9222)
If the user does not have the SamTools extension installed or active, SAM automatically falls back to [`backend/automation/chrome_connector.py`](./backend/automation/chrome_connector.py):
- Connects directly to Google Chrome via Chrome DevTools Protocol on port `9222`.
- Uses a persistent profile `~/.config/sam-chrome-profile` that copies the user's cookies and sessions while maintaining Secret Service / GNOME Keyring access for decryption.

---

## 5. 3-File Rolling Context Window Engine & `context.md` Specification

Located in [`backend/core/context_window_system.py`](./backend/core/context_window_system.py), the `ContextWindowManager` implements a structured, file-backed context management architecture:

```text
~/.sam/context/
├── context.md               # Active structured JSON context file passed directly to the AI
├── context_history_1.md     # Snapshot of context from Turn N-1
├── context_history_2.md     # Snapshot of context from Turn N-2
├── context_history_3.md     # Snapshot of context from Turn N-3
├── recent_chats.json        # Persistent chat history array (up to 100 entries)
└── live_feed.json           # Live execution feed events with step-by-step logs
```

### 5.1 The `context.md` Structured JSON Schema
The `context.md` file is structured as a valid JSON document with exact keys:

```json
{
  "timestamp": "Saturday, 14 November 2026, 22:40:00 IST",
  "system_instructions": "... [Comprehensive guidelines, tool calling rules, codebase exploration instructions] ...",
  "tools_schema": {
    "System_Automation_and_Screen_Tools": ["Screen_capture", "Click", "Write", "Key_press", "Focus", "Get_opened_windows", "Get_installed_app_name", "Open_app"],
    "Browser_and_DevTools": ["get_page_context", "execute_dom_action", "navigate_tab", "scan_dom_elements", "scan_page_text", "scroll_page", "browser_wait"],
    "Codebase_and_File_Tools": ["explore_folder", "grap_text", "find_file", "read_file", "read_xlsx", "create_pdf", "view_image", "view_video"],
    "Terminal_and_Script_Execution": ["run_cmd", "Run_script", "toolscript_run", "save_script", "list_tools", "get_memories"]
  },
  "recent_chats": [
    {
      "role": "user",
      "text": "check ~/Downloads/Clipjaks project for ffmpeg error",
      "timestamp": "2026-11-14T21:23:00"
    },
    {
      "role": "assistant",
      "text": "I inspected the build.yml and paths.py files...",
      "timestamp": "2026-11-14T21:24:00"
    }
  ],
  "previous_context_summary": {
    "summary": "Explored Clipjaks repository. Discovered ffmpeg executable path resolution failure in paths.py.",
    "read_files_retained": [
      { "path": "~/Downloads/Clipjaks/paths.py", "lines_read": "1-60", "key_finding": "Missing static ffmpeg bundle" },
      { "path": "~/Downloads/Clipjaks/.github/workflows/build.yml", "lines_read": "1-45", "key_finding": "PyInstaller spec does not include ffmpeg binary" }
    ],
    "last_tool_invocations": [
      { "tool": "grap_text", "args": ["ffmpeg", "~/Downloads/Clipjaks"], "status": "success" }
    ]
  },
  "ai_compacted_prior_summary": null,
  "active_user_message": {
    "message": "fix these errors now",
    "timestamp": "Saturday, 14 November 2026, 22:40:00 IST"
  },
  "retrieved_memories": [
    "Dev prefers standard pyinstaller spec modifications over runtime downloads."
  ],
  "previous_toolcalls_for_same_task": {
    "matched_user_message": "fix ffmpeg error in pyinstaller build",
    "similarity_score": 0.88,
    "toolcalls": [
      { "step": 1, "command": "read_file [~/Downloads/Clipjaks/build.yml]", "status": "success" },
      { "step": 2, "command": "write_code [~/Downloads/Clipjaks/build.yml, ...]", "status": "success" }
    ]
  },
  "active_windows_and_tabs": {
    "desktop_windows": [
      "0x03800003  0 user-linux SAM 8.2 Desktop",
      "0x02a0000a  0 user-linux Google Chrome",
      "0x04000001  0 user-linux Terminal: bash"
    ],
    "chrome_tabs": [
      { "id": "tab-1", "title": "Gmail", "url": "https://mail.google.com/mail/u/0/" },
      { "id": "tab-2", "title": "GitHub - example/Clipjaks", "url": "https://github.com/example/Clipjaks" }
    ]
  },
  "tool_invocations": [
    {
      "step": 1,
      "tool": "read_file",
      "command": "read_file [~/Downloads/Clipjaks/paths.py, 1, 50]",
      "status": "success",
      "duration_sec": 0.045,
      "timestamp": "22:40:05",
      "remarks": "Successfully read lines 1-50 of paths.py."
    }
  ],
  "final_response": null
}
```

### 5.2 3-File History Rotation Protocol (`context.md` $\rightarrow$ `history_1..3.md`)
When a new user chat arrives (`handle_user_chat`):
1. `context_history_2.md` is rotated to `context_history_3.md`.
2. `context_history_1.md` is rotated to `context_history_2.md`.
3. The active `context.md` is summarized and saved as `context_history_1.md`.
4. A fresh `context.md` is generated, carrying forward `previous_context_summary` (including retained file paths, line ranges, and key findings) so SAM never suffers from multi-turn amnesia.

### 5.3 Output Pruning & Multi-Stage Collapsing Pipeline
To maintain a lean context size while preserving critical findings:
1. **Interactive Step Collapsing:** When turn $N+1$ begins, any heavy DOM snapshots (`get_page_context`) or screen captures (`screen_capture`) from turn $N$ are pruned to `[viewed]`.
2. **Media Output Collapsing:** High-resolution images and video inspection data are collapsed to structured remarks:
   ```text
   [IMAGE_VIEWED: File '~/project/diagram.png' inspected. Resolution: 1920x1080. Key content: Flowchart of login service.]
   ```
3. **Completion Collapsing:** When the task completes, full read tool payloads (`read_file`, `read_xlsx`, `read_pdf`) are collapsed to `[readed]`, archiving the turn while maintaining references in `previous_context_summary`.

### 5.4 Cross-Turn State Retention (`previous_context_summary`)
When Dev asks follow-up questions (e.g. *"why did ffmpeg fail?"* followed by *"ok fix it"*), SAM retains the read files, function names, and grep outputs in `previous_context_summary`. SAM does not need to re-read files from scratch, jumping directly to executing the fix.

### 5.5 Dynamic Context Window Limit Slider (20K to 100K Tokens)
Configurable in `ConfigDrawer.tsx` and persisted in `~/.sam-config.json` under `contextWindowLimit`:
- **Range:** 20,000 to 100,000 tokens (approx. 80,000 to 400,000 characters).
- Adjustable based on the model tier: lean 20K for fast desktop clicks up to 100K for large-scale codebase refactoring.

### 5.6 Automated AI-Driven Compaction Engine
Every turn, `should_auto_ai_compact()` evaluates the size of `context.md`. If it exceeds `contextWindowLimit`:
1. `auto_ai_compact(ai_client)` sends the active step trace to Gemini with an aggressive distillation prompt.
2. The AI summarizes the key actions, observations, and discoveries into an `ai_compacted_prior_summary`.
3. The bloated `tool_invocations` array is cleared, preventing token limit exhaustion while preserving operational state.

### 5.7 Zero-Tool Fast Path on Turn 1 (Instant Response & Zero Token Waste)
In standard conversational tasks (e.g. conversational chit-chat, conceptual explanations, architectural reviews, or questions where prior context contains all necessary information), emitting tool calls is unnecessary. In previous designs, SAM would perform an initial turn and then redundantly call `generate_final_response` by resending the entire context back to the LLM, doubling token costs and causing 3–5s latency delays.

In SAM OS v8.5, the `Orchestrator` implements the **Zero-Tool Fast Path**:
- **Condition:** If the model emits zero tool invocations on Turn 1 (`len(accumulated_steps) == 0`).
- **Execution:** Bypasses `generate_final_response` entirely.
- **Sanitization:** Sanitizes `candidate_text` directly through `clean_user_message_syntax` and streams it immediately to the Electron frontend via Server-Sent Events (SSE).
- **Impact:** Cuts conversational response latency to under 500ms and reduces LLM token consumption by 50% on zero-tool turns.

### 5.8 Multi-Tool Lean Synthesis Engine (`build_lean_synthesis_payload`)
When SAM executes multi-step investigation, coding, or browser workflows, a final response synthesis is required to transform raw tool outputs into a cohesive, developer-grade Markdown response.

However, re-sending the full `context.md` (which includes 50+ tool schemas, instructions, window states, and conversation histories) wastes thousands of tokens. In v8.5, `ContextWindowManager.build_lean_synthesis_payload()` extracts an ultra-lean JSON object:
```json
{
  "active_user_message": "check why I am getting an error in bscript project...",
  "previous_context_summary": "Inspected paths.py and videngine.py...",
  "ai_compacted_prior_summary": null,
  "tool_invocations": [
    {
      "step": 1,
      "tool": "grap_text",
      "command": "grap_text [ffmpeg, ~/project]",
      "status": "success",
      "remarks": "Found 3 occurrences in videngine.py: lines 45, 82, 104."
    }
  ]
}
```
- **Strict Schema & Instruction Omission:** Strips `system_instructions`, `tools_schema`, `active_windows_and_tabs`, and `recent_chats`.
- **Full Findings Preservation:** Retains uncollapsed output strings from `read_file`, `grap_text`, and execution logs for the active turn.
- **Cost Reduction:** Reduces token overhead during final answer generation by 75–85% while guaranteeing that the user receives complete, comprehensive technical conclusions.

---

## 6. Toolcall Hippograph Memory Engine (`backend/memory/toolcall_memory.py`)

### 6.1 Purpose & Separation from Conversational Memory
Conversational memory captures chats and preferences. However, browser and desktop automations fail when agents **guess DOM selectors and actions**.

The **Toolcall Hippograph Memory** (`backend/memory/toolcall_memory.py`) records **only tool execution sequences**:
- Chat messages are completely excluded.
- It records tool calls, selectors, arguments, success/failure flags, and execution durations.
- **The Toolscript Rule:** Commands run via `toolscript_run` are excluded; only verified, one-by-one sequential tool executions are indexed.

### 6.2 SQLite Relational Schema & NetworkX Graph Topology
Persisted at `~/.sam/toolcall_memory.db`:

```sql
CREATE TABLE IF NOT EXISTS task_episodes (
    id              TEXT PRIMARY KEY,
    timestamp       REAL NOT NULL,
    user_message    TEXT NOT NULL,
    toolcalls_json  TEXT NOT NULL,
    keywords_json   TEXT NOT NULL,
    tool_count      INTEGER NOT NULL,
    success_count   INTEGER NOT NULL,
    failure_count   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS graph_edges (
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    relation  TEXT NOT NULL,
    weight    REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (source_id, target_id, relation)
);
```

### 6.3 Intent Tokenization & Keyword Overlap Scoring Algorithm
Incoming prompts are sanitized by removing conversational stop words:
```python
def tokenize_intent(text: str) -> List[str]:
    cleaned = re.sub(r"[^a-zA-Z0-9_\-\.]", " ", text.lower())
    tokens = [t for t in cleaned.split() if len(t) >= 2 and t not in STOP_WORDS]
    return tokens
```

Similarity between user query $Q$ and stored task $T$ is computed as:
$$\text{Score}(Q, T) = \frac{|K_Q \cap K_T|}{\sqrt{|K_Q| \cdot |K_T|}}$$
Episodes scoring $\ge 0.40$ are retrieved, and the top match is injected into `context.md` under `previous_toolcalls_for_same_task`.

### 6.4 Zero-Guess Selector Injection Workflow
When SAM is instructed to perform a task (e.g. *"send email to team in Gmail"*):
1. Toolcall memory retrieves the historical tool trace.
2. `context.md` shows the exact working DOM elements (`Compose`, `To`, `Subject`, `Message Body`).
3. SAM generates a 100% accurate script on Turn 1, completely bypassing exploratory turns and error loops.

---

## 7. Global Command & Tool Execution Engine (`global_commands.py` & `extended_tools.py`)

### 7.1 Text Command Parser Grammar & Balanced Bracket Resolution
Located in [`backend/automation/global_commands.py`](./backend/automation/global_commands.py), `parse_text_command` implements a quote- and bracket-depth balancing algorithm:
- Parses `Tool_Name [arg1, arg2, ...]` without splitting arguments containing nested brackets, double quotes, triple quotes (`"""`), or commas.
- Strips markdown code fences (` ``` `) automatically.

### 7.2 The `toolscript_run` Execution Engine (Slash `/` Delimiter)
To prevent newline escaping bugs in JSON and shell environments, chained tool calls use the **slash (`/`) delimiter**:

```text
toolscript_run [navigate_tab [https://mail.google.com]/execute_dom_action [Compose, click]/execute_dom_action [To, type, "team@company.com"]]
```

#### Execution Logic:
- Splits commands along `/` boundaries outside nested brackets.
- Executes steps sequentially from `start_step=1`.
- If a step fails, execution halts immediately and returns the exact failing step index, enabling SAM to diagnose and self-heal.

### 7.3 Exhaustive Tool Catalog: Signatures, Parameters & Execution Behavior

| Category | Command Signature | Detailed Functional Behavior |
| :--- | :--- | :--- |
| **Desktop Automation** | `Screen_capture [cols=50, rows=50]` | Grabs desktop screen with overlay grid. Returns box coordinates and image. |
| | `Click [x, y, button="left", clicks=1]` | Hardware mouse click at `(x, y)` native coordinates. |
| | `Write [text, clear_first=false]` | Types text at cursor via `xdotool` with instant clipboard paste fallback. |
| | `Key_press [key]` | Simulates keyboard press (e.g. `Return`, `ctrl+c`, `Escape`). |
| | `Focus [window_name_or_id]` | Focuses target desktop window via `wmctrl -a`. |
| | `Get_opened_windows []` | Lists visible windows with window IDs, workspaces, and titles. |
| | `Get_installed_app_name []` | Returns list of `.desktop` applications installed on the system. |
| | `Open_app [app_name]` | Launches a local desktop application in the background. |
| **SamTools Browser** | `get_page_context []` | Extracts structured Markdown summary of active tab's interactive DOM and text. |
| | `execute_dom_action [target, action, val]` | Performs `click`, `type`, `clear`, or `press_key` on named DOM elements. |
| | `navigate_tab [url_or_name]` | Switches to or navigates active tab to target URL. |
| | `navigate_chrome_window [target]` | Focuses targeted Chrome window. |
| | `get_tab_info []` | Returns metadata on all open Chrome tabs. |
| | `scan_dom_elements [selector]` | Queries DOM nodes matching CSS selector; returns tags and bounds. |
| | `scan_page_text []` | Extracts clean text blocks from active viewport. |
| | `execute_coordinate_action [x, y, action]` | Dispatches CDP mouse events at browser viewport coordinates. |
| | `simulate_key [key]` | Dispatches keyboard events inside browser DOM. |
| | `scroll_page [dir, amount]` | Scrolls tab up, down, top, or bottom. |
| | `get_api_requests [tab]` | Lists network fetch/XHR requests captured by DevTools interceptor. |
| | `get_api_request_details [endpoint]` | Extracts full request headers, auth tokens, and payload for an endpoint. |
| | `send_api_request [tab, endpoint, method, auth_type, token, body_type, body, headers, timeout]` | Dispatches headless HTTP API request in tab context with session cookie / Bearer auth inheritance. |
| | `get_console_logs [tab]` | Returns browser console warnings, errors, and uncaught exceptions. |
| | `run_console_script [code]` | Evaluates JavaScript in the active webpage console context. |
| | `start_browser_recording [name]` | Starts recording user interactions via DevTools Recorder. |
| | `stop_browser_recording [name]` | Stops recording and compiles steps into a parameterized macro. |
| | `browser_wait [seconds]` | Pauses execution for dynamic page rendering. |
| **Terminal & Scripts** | `run_cmd [command, timeout=30]` | Executes bash command asynchronously in shell; returns stdout and stderr. |
| | `Run_script [path_or_code]` | Runs a standalone Python or shell script file. |
| | `toolscript_run [script, start_step=1]` | Executes chained tool sequence separated by `/`. Halts on error. |
| | `run_recorded_macro [macro_name, params]` | Executes compiled browser macro with parameter substitution. |
| | `batch_run_excel [path, mode, config]` | High-throughput out-of-band engine for 50–1,000+ spreadsheet rows. |
| | `save_script [name, content]` | Stores a reusable automation workflow in script memory. |
| | `list_tools []` | Returns complete schema of all registered tools. |
| | `get_memories [query]` | Searches long-term episodic memory for past facts and workflows. |

---

## 8. Codebase Exploration & File Manipulation Engine

Located in [`backend/automation/extended_tools.py`](./backend/automation/extended_tools.py):

### 8.1 `explore_folder [folder_path, max_depth=3]`
- Recursively inspects folder hierarchies while automatically filtering out build noise (`.git`, `node_modules`, `venv`, `dist`, `__pycache__`).
- Generates a visual ASCII tree with file size metrics:
  ```text
  📁 project/
  ├── 📁 src/
  │   ├── 📄 main.py (14.2 KB)
  │   └── 📄 utils.py (3.8 KB)
  └── 📄 package.json (1.2 KB)
  ```

### 8.2 `grap_text [pattern, folder_or_file, file_pattern="*"]`
- Fast regex and keyword search across repositories. Returns file paths, exact line numbers, and matching code context.

### 8.3 `find_file` & `read_file`
- `find_file [name_pattern, start_path]`: Recursive wildcard file search.
- `read_file [file_path, start_line=1, end_line=100]`: Targeted chunked reading that avoids overloading context.

### 8.4 `write_code`, Document Generation & Media Collapsing
- `write_code [file_path, content, overwrite=true]`: Creates or updates code files with directory creation.
- `create_pdf [path, content_markdown, title]`: Renders Markdown into a styled corporate PDF report. Emits path to trigger `PdfReportCard` in the chat UI.
- `view_image [path]` & `view_video [path]`: Multimodal visual inspections that collapse outputs to concise remarks (`[IMAGE_VIEWED: ...]`), preventing multi-megabyte payloads from bloating `context.md`.

---

## 9. Desktop Hardware Automation & Zero-Occlusion Vision

### 9.1 Zero-Occlusion 6ms `mss` RAM Screen Capture
Located in [`backend/automation/vision_engine.py`](./backend/automation/vision_engine.py):
1. **Direct RAM Capture:** Uses `mss.MSS()` to read the X11 primary monitor frame buffer (`sct.monitors[1]`) directly in memory (~6ms latency).
2. **Focus-Safe Auto-Unmapping:**
   - Obtains active window ID via `xdotool getactivewindow`.
   - Temporarily unmaps SAM's Electron window (`xdotool windowunmap`).
   - Waits 0.025s for compositor repaint.
   - Grabs clean desktop buffer.
   - Restores SAM window (`xdotool windowmap`) and reactivates focus (`xdotool windowactivate --sync`).

### 9.2 Pure X11 Desktop Hardware Automation (`desktop_driver.py`)
- Emulates native hardware input via `xdotool` mouse clicks and keyboard shortcuts.
- **Instant Clipboard Paste:** When writing long text, SAM sets the X11 clipboard via `xclip` and simulates `ctrl+v`, achieving instant data entry.
- **GTK Dialog Automation:** Automates native file pickers by firing `ctrl+l` to type absolute paths directly.

### 9.3 AT-SPI Linux Accessibility Tree Scanner (`ui_tree_scanner.py`)
- Traverses the Linux AT-SPI accessibility hierarchy to locate native application controls (buttons, inputs, menus) without vision models.

---

## 10. Dual-Brain Persistent Memory Architecture

### 10.1 Brain 1: Associative Episodic Memory Graph with 15-Chat Distiller
Located in [`backend/memory/episodic_graph.py`](./backend/memory/episodic_graph.py):
- Incoming chat messages buffer into SQLite `chat_messages` labelled `[Unread #1]` through `[Unread #15]`.
- Upon reaching 15 messages, an asynchronous Gemini distillation pipeline extracts atomic facts, preferences, and entity relations into an associative NetworkX graph (`episodes.db`).
- Queries use PageRank spreading activation to return concise summaries (~100–200 tokens).

### 10.2 Brain 2: Procedural Vector Memory Store (`procedural_store.py`)
- Indexes successful UI interaction patterns and selector signatures in ChromaDB.
- Tracks success and failure counters to select proven automation paths.

### 10.3 Temporary Task Working Memory (`temp_memory.py`)
- Persists working state at `~/.config/sam-os/temp_memory.json`.
- Manages queue cursors for multi-item batches, tabular datasets, and TSV clipboard exports.

---

## 11. Browser Recording Compiler & Executable Macro Engine (`recording_compiler.py`)

Located in [`backend/automation/recording_compiler.py`](./backend/automation/recording_compiler.py), the `RecordingCompiler` transforms raw Chrome DevTools user recordings into parameterized, reusable SAM macros.

### 11.1 DevTools Recorder Protocol & Schema Parsing
When `stop_browser_recording` is invoked, the SamTools Chrome Extension exports the user's recorded browser interaction as a Chrome DevTools Recorder JSON payload. The compiler parses the steps and translates them into native SAM tool calls:

| DevTools Step `type` | Compiled SAM Tool Call | Parameter Handling |
| :--- | :--- | :--- |
| `navigate` | `navigate_tab [url]` | Target portal URL preserved. |
| `click` | `execute_dom_action [target, click]` | Best selector chosen: ID (`#...`), descriptive attribute, or visible text. |
| `change` / `input` | `execute_dom_action [target, type, "{{param}}"]` | Dynamic parameter extraction and placeholder replacement. |
| `keyDown` | `simulate_key [key]` | Dispatches key events (`Enter`, `Tab`, `Escape`). |
| `scroll` | `scroll_page [down, y]` | Viewport scrolling commands. |

### 11.2 Parameter Detection & Dynamic Template Generation
The compiler inspects each typed value. If an input field corresponds to a form parameter (e.g. email, phone number, name), it generates a sanitized placeholder:
```text
navigate_tab [https://portal.example.com]/execute_dom_action [#user-email, click]/execute_dom_action [#user-email, type, "{{param_user_email}}"]/execute_dom_action [#submit-btn, click]
```
- Parameters dictionary: `{"param_user_email": "original_value@domain.com"}`
- Step actions are separated by the robust slash (`/`) delimiter to avoid newline escape corruption.

### 11.3 Macro Storage (`~/.sam/recorded_macros/`) & Script Registration
- **Storage Directory:** Auto-created at `~/.sam/recorded_macros/`.
- **Macro Artifact:** Saved as `<macro_name>.macro.json`:
  ```json
  {
    "name": "portal_lead_submission",
    "version": "1.0.0",
    "parameters": {
      "param_user_email": "default@domain.com"
    },
    "toolscript_template": "navigate_tab [...]/execute_dom_action [...]",
    "steps": [ ... ]
  }
  ```
- **Auto-Registration:** The compiled macro is registered into SAM's procedural script catalog via `GlobalCommandExecutor.save_script_tool()`, making it immediately accessible across sessions.

### 11.4 Sequential Execution & Step-Level Failure Reporting (`run_recorded_macro`)
Dispatched via `run_recorded_macro [macro_name, params_json]`:
1. Loads the macro JSON from `~/.sam/recorded_macros/`.
2. Substitutes runtime parameters from `params_json` into `{{placeholders}}`.
3. Executes each step sequentially via `GlobalCommandExecutor.execute_raw_command()`.
4. **Step-Level Diagnostic Reporting:** If step 3 of 5 fails, halts immediately with granular failure metadata:
   ```json
   {
     "status": "failed",
     "remarks": "Macro 'portal_lead_submission' stopped at Step #3/5 [FAILED]: execute_dom_action [#submit-btn, click]\nOutput: Element not found or obstructed.",
     "result": {
       "macro_name": "portal_lead_submission",
       "failed_step": 3,
       "completed_steps": 2,
       "total_steps": 5
     }
   }
   ```

---

## 12. High-Speed 1,000-Row Repetitive Batch Engine (`BatchPortalWorker` & `batch_run_excel`)

Automating repetitive portal tasks (e.g. processing 100 to 1,000+ rows from an Excel or CSV file) by running conversational LLM turns per row quickly exhausts token budgets and crashes agent memory.

The `BatchPortalWorker` in [`backend/workers/excel_worker.py`](./backend/workers/excel_worker.py) and command `batch_run_excel` in [`backend/automation/global_commands.py`](./backend/automation/global_commands.py) execute bulk operations **entirely out-of-band**:

### 12.1 Out-of-Band Execution Architecture & Context Isolation
- **Context Window Protection:** Tabular rows are processed directly inside a headless Python worker. Rows are never fed into the LLM prompt or `context.md`.
- **Zero LLM Token Usage per Row:** Once configured, all 1,000 rows run deterministically without calling the LLM API.
- **Fast Execution:** Throughput reaches 60–120 rows per minute in `api_replay` mode.

### 12.2 API Replay Mode vs. DOM Macro Mode
Configured via `batch_run_excel [excel_path, mode, config_json]`:
- **Mode A: `api_replay` (Recommended for High Speed):**
  - Replays target endpoints directly via `SamToolsBridge.call_action_sync("send_api_request", ...)`.
  - Injects row values into body templates: `{"name": "{{Name}}", "phone": "{{Mobile}}"}`.
  - Automatically captures session cookies and bearer authorization.
- **Mode B: `dom_macro` (Visual UI Replay):**
  - Uses `RecordingCompiler` to replay recorded user macros or step arrays with row parameter substitution across each spreadsheet record.

### 12.3 Row-Level Checkpointing & Auto-Save Recovery (`sam_batch_status`)
To ensure enterprise durability across hours of execution:
1. **Status Column Injection:**
   If the spreadsheet lacks a status column, the worker automatically appends `sam_batch_status` and initializes pending rows to `PENDING`.
2. **Deterministic Status Updates:**
   - On row success: Writes `DONE`.
   - On row failure: Writes `FAILED: <error_message_summary>`.
3. **5-Row Checkpoint Autosave:**
   Every 5 rows, the worker flushes changes to disk (`wb.save(file_path)` or CSV write), ensuring no work is lost if power fails or the browser closes.
4. **Crash Resilience & Auto-Resume:**
   When re-running a batch file, the worker inspects `sam_batch_status` and automatically skips all rows marked `DONE` (`skipped` counter), only executing remaining or failed rows.
5. **Response Extraction:**
   Allows mapping API response fields directly into new columns in the file (e.g. `lead_id`, `confirmation_code`).

### 12.4 The 1,000-Row Repetitive Task Playbook
In `backend/core/context_window_system.py`, SAM is strictly instructed:
> When Dev asks to perform a repetitive task across an Excel or CSV file (50 to 1,000+ rows):
> 1. NEVER loop one-by-one in the chat window.
> 2. Test and verify the workflow on Row 1 (either via `start_browser_recording` $\rightarrow$ `stop_browser_recording` or `get_api_requests` $\rightarrow$ `send_api_request`).
> 3. Once Row 1 succeeds, dispatch `batch_run_excel` out-of-band for the remaining rows.
> 4. Report the completed summary metrics (Total, Processed, Succeeded, Failed, Skipped).

---

## 13. Frontend Desktop Shell & User Interface Architecture (Electron + React 18)

### 13.1 Electron Window Scaffolding & Process Isolation
Defined in [`src/main/index.ts`](./src/main/index.ts):
- **Main Window:** Exactly `580 × 780` pixels (`minWidth: 420`, `minHeight: 600`), floating desktop copilot.
- **Lab Window:** `680 × 780` pixels, launched independently for developer diagnostics.
- **RAM Constrained:** Node process runs with `--max-old-space-size=256` to prevent memory bloat.

### 13.2 WhatsApp-Style Continuous Scrollback Chat Feed (`ChatFeed.tsx`)
- On startup, `App.tsx` queries `GET /chats/history` to load past conversations from `recent_chats.json`.
- Users can smoothly scroll up to review previous messages, commands, and code blocks.
- Clean text pipeline filters out all internal system wrappers.

### 13.3 Claude-Style Multi-Stage Thinking Timeline (`ThinkingBlock.tsx`)
- Displays real-time strategy reasoning duration (`ai_reasoning`).
- Live command badge showing current tool command and execution duration (`running_command`).
- Expandable inspection drawer for viewing raw tool outputs and status badges (`COMPLETED`, `WARNING`, `ERROR`).

### 13.4 Smart File & Folder Mentions with Real-Time `@` Autocomplete
- Typing `@` in `InputBar.tsx` opens a floating popover.
- Queries `GET /api/files/search?q=...` to scan home, Desktop, Downloads, and project directories.
- Automatically resolves `@filename` to its absolute system path before sending the prompt to SAM.

### 13.5 Interactive PDF Report Cards (`PdfReportCard.tsx`)
- Detects generated `.pdf` reports in assistant messages.
- Renders an interactive card with a one-click **"Open PDF"** button that launches Linux's default viewer (`xdg-open`).

### 13.6 Sliding History Drawer & One-Click Re-Run
- Slide-up panel in `HistoryDrawer.tsx` listing past episodes with turn counts and timestamps.
- Features an **"Open / Re-Run"** button to instantly re-execute previous tasks.

### 13.7 Full-Screen Liquid Smoke Aura Overlay
- Frameless, transparent, click-through overlay window covering all monitors.
- Renders a flowing violet/cyan aura around screen borders during active AI execution.

---

## 14. Complete REST API & Electron IPC Reference

### 14.1 FastAPI Server Endpoints (`server.py`)

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/chat` | Initiates autonomous ReAct loop; returns SSE stream (`type: "status" \| "step" \| "chunk" \| "complete" \| "error"`). |
| `POST` | `/chat/stop` | Triggers immediate hard stop (`SIGKILL`) of active execution process. |
| `GET` | `/chats/history` | Returns complete chat history array for WhatsApp-style scrollback. |
| `GET` | `/history` | Returns past episodic sessions and distilled memory episodes. |
| `POST` | `/config` | Updates model, API keys, user instructions, and context window slider. |
| `GET` | `/config` | Retrieves active configuration state. |
| `GET` | `/api/files/search` | File & folder search for `@` mention autocomplete (`?q=query`). |
| `GET` | `/samtools/status` | Returns SamTools Chrome Extension connection status and capabilities. |
| `POST` | `/samtools/action` | Dispatches arbitrary tool action directly to SamTools extension. |
| `GET` | `/health` | Health check verifying sidecar status, version (`8.5.0`), and loaded modules. |
| `WS` | `/ws/gemini-live` | Real-time bidirectional WebSocket bridge for Gemini 3.8 voice & screen streaming. |

### 14.2 Electron IPC Channels (`src/main/ipc.ts`)

| Channel | Direction | Payload & Operational Behavior |
| :--- | :--- | :--- |
| `sam:send-message` | Renderer $\rightarrow$ Main | Dispatches prompt to `/chat` SSE stream; forwards stream chunks to UI. |
| `sam:stop-generation` | Renderer $\rightarrow$ Main | Issues `POST /chat/stop` to sidecar immediately. |
| `sam:load-previous-chats`| Renderer $\rightarrow$ Main | Fetches `GET /chats/history` to hydrate WhatsApp scrollback on mount. |
| `sam:open-path` | Renderer $\rightarrow$ Main | Invokes `shell.openPath(path)` to launch PDF reports or local files. |
| `sam:search-files` | Renderer $\rightarrow$ Main | Calls `/api/files/search` to provide autocomplete for `@` mentions. |
| `sam:config-get` | Renderer $\rightarrow$ Main | Reads `~/.sam-config.json`. |
| `sam:config-update` | Renderer $\rightarrow$ Main | Writes `~/.sam-config.json` and updates sidecar configuration. |

---

## 15. Installation, Configuration & Operational Lifecycle

### 15.1 Prerequisites & System Dependencies
- **OS:** Linux (Ubuntu 20.04+, Debian 11+, Fedora, Arch Linux).
- **Display Server:** X11 native (or Wayland with XWayland).
- **Runtimes:** Node.js 18+ & Python 3.10 / 3.11 / 3.12.
- **Packages:** `sudo apt update && sudo apt install -y xdotool wmctrl xclip libnotify-bin google-chrome-stable`

### 15.2 Python Sidecar Setup
```bash
cd ./backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### 15.3 Frontend Installation & Launch
```bash
cd .
npm install
npm run dev
```

---

## 16. Engineering Verification & Self-Healing Principles

1. **Zero Guessing Principle:**
   SAM leverages Toolcall Memory and live Desktop/Chrome context inspection rather than guessing selectors, ensuring high-fidelity execution.
2. **Crash & Lock Resilience:**
   Chrome singleton locks are automatically unlinked on startup; stale processes are isolated without killing user sessions.
3. **Context Preservation with Collapsible State:**
   By collapsing heavy snapshots to `[viewed]` and media to descriptive remarks, SAM maintains lean token usage while preserving complete operational continuity.
4. **Out-of-Band Durability for High-Volume Tasks:**
   50 to 1,000+ row tasks run through `BatchPortalWorker` with row-level checkpointing, preventing context window limits from choking long operations.
5. **Human-Centric Communication:**
   All internal system tags (`user_message {...}`) are strictly stripped before presentation, delivering clean, professional, and friendly Markdown responses.

---

*Report prepared and validated for the SAM OS 8.5 Engineering Codebase.*
