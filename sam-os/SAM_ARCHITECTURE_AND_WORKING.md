# SAM 7.7 Desktop — Architecture & Internal Working Guide

Welcome to the internal engineering guide for **SAM 7.7 Desktop** (System Automation Manager). This document explains exactly how all pieces fit together, from the desktop UI to the dual-brain memory system and the automation execution pipeline.

---

## 1. High-Level System Architecture

SAM 7.7 is built using a **hybrid decoupled architecture**:

```mermaid
flowchart TD
    subgraph Frontend["Desktop Shell & UI (Electron + React)"]
        UI["React 18 + Tailwind CSS<br/>(Header, ChatFeed, InputBar, ConfigDrawer)"]
        Preload["Preload Script<br/>contextBridge (window.samAPI)"]
        Main["Electron Main Process<br/>Window (580x780), RAM Flags, Menu Suppression"]

        UI <--> Preload
        Preload <--> Main
    end

    subgraph Sidecar["Persistent Python AI Sidecar (127.0.0.1:8765)"]
        FastAPI["server.py (FastAPI + SSE Stream)"]
        Orchestrator["orchestrator.py (Pipeline Router)"]
        Gemini["gemini_client.py (google-genai SDK)"]
        Executor["code_executor.py (Self-Healing Sandbox)"]

        FastAPI --> Orchestrator
        Orchestrator --> Gemini
        Orchestrator --> Executor
    end

    subgraph Memory["Hybrid Dual-Brain Memory System"]
        Brain1["Brain 1: Episodic Memory<br/>episodic_graph.py (NetworkX + SQLite)<br/>Hippograph PageRank + Temporal Decay"]
        Brain2["Brain 2: Procedural Memory<br/>procedural_store.py (ChromaDB + SQLite)<br/>UI Control Signatures & Success Counts"]

        Orchestrator <--> Brain1
        Orchestrator <--> Brain2
    end

    subgraph Automation["Automation Engines"]
        UIScanner["ui_tree_scanner.py<br/>AT-SPI / pywinauto live accessibility tree"]
        PlaywrightCDP["chrome_connector.py (Playwright CDP + browser-use)<br/>Direct synchronous connection to port 9222"]

        Orchestrator --> UIScanner
        Executor --> PlaywrightCDP
        Executor -->|"pyautogui"| OSDesktop["OS Desktop / Window Controls"]
    end

    Main <-->|"HTTP & SSE (127.0.0.1:8765)"| FastAPI
```

### Why this architecture?
1. **Best of Both Worlds:** Electron + React gives a responsive, modern desktop UI; Python gives native access to the official Gemini SDK (`google-genai`), graph algorithms (`networkx`), vector databases (`chromadb`), and system accessibility APIs.
2. **Persistent Process (No Cold Spawns):** The Python sidecar is spawned once when Electron starts and persists throughout the application lifecycle. It is never cold-started per message.
3. **RAM Optimization:** Electron's Chromium process is constrained via `--max-old-space-size=256` and GPU compositing flags to minimize idle RAM consumption.

---

## 2. Directory Structure & File Map

```text
sam-os/
├── package.json                    # Electron, React, Tailwind, Lucide, Puppeteer MCP deps
├── electron.vite.config.ts         # Multi-target bundler configuration
├── tailwind.config.js              # Tailwind styling config
├── src/
│   ├── main/
│   │   ├── index.ts                # Electron main, 580x780 window, menu removal, sidecar spawn
│   │   └── ipc.ts                  # IPC handlers bridging Renderer <-> Python Sidecar via HTTP/SSE
│   ├── preload/
│   │   ├── index.ts                # contextBridge exposing window.samAPI
│   │   └── index.d.ts              # TypeScript definitions for window.samAPI
│   └── renderer/
│       ├── index.html              # HTML shell (#F8F9FB)
│       └── src/
│           ├── main.tsx            # React root mount
│           ├── index.css           # Tailwind base + Gemini shimmering animations
│           ├── types.ts            # ChatMessage and SamConfig interfaces
│           ├── App.tsx             # State container (messages, currentStatus, loading)
│           └── components/
│               ├── Header.tsx       # Soft gradient (#DFC5FE -> #C2E9FB), pulsing online dot
│               ├── ChatFeed.tsx     # Chat bubbles + Gemini-style animated thinking card
│               ├── InputBar.tsx     # (+) button, pill input, ear icon, cyan send button
│               └── ConfigDrawer.tsx # Slide-up drawer for hot-swapping Gemini Model & API Key
└── backend/
    ├── requirements.txt             # fastapi, uvicorn, google-genai, networkx, chromadb, etc.
    ├── server.py                   # FastAPI server on 127.0.0.1:8765 with /chat, /config, /action
    ├── core/
    │   ├── gemini_client.py        # Dynamic google-genai SDK client accepting any model string
    │   ├── orchestrator.py         # The 4-step pipeline coordinator & self-healing supervisor
    │   └── code_executor.py        # Sandboxed runner with 3-attempt self-healing retry loop
    ├── memory/
    │   ├── episodic_graph.py       # Brain 1: NetworkX + SQLite PageRank temporal graph
    │   └── procedural_store.py     # Brain 2: ChromaDB + SQLite UI element registry
    └── automation/
        ├── ui_tree_scanner.py      # AT-SPI (Linux) / pywinauto (Windows) live tree scanner
        └── browser_agent.py        # Puppeteer MCP Client (JSON-RPC 2.0 stdio dispatcher)
```

---

## 3. How the UI Layer Works (`src/`)

### A. Window Configuration (`src/main/index.ts`)
- **Dimensions:** Default `580x780` (min width 450, min height 600), resizable.
- **Menu Bar Removal:** Both `Menu.setApplicationMenu(null)` and `mainWindow.setMenu(null)` are executed on launch so the default Linux/Windows menu bar (`File Edit View Window Help`) is completely stripped for a clean, app-like look.
- **Python Sidecar Management:** Electron automatically launches `backend/venv/bin/python3 backend/server.py` on `app.whenReady()` and cleanly kills it with `SIGTERM` / `SIGKILL` on `window-all-closed`.

### B. IPC Bridge (`src/main/ipc.ts` & `src/preload/index.ts`)
- The Renderer process never touches Node.js internals directly. It uses `window.samAPI`:
  - `sendMessage(text)`: Posts to `/chat` and establishes an SSE stream.
  - `onReceiveChunk(callback)`: Listens for incoming SSE text chunks.
  - `onTaskStatus(callback)`: Listens for pipeline stage updates ("Querying memory...", "Scanning UI...").
  - `updateConfig(config)`: Persists model and API key to `~/.sam-config.json` and updates the sidecar.
  - `getConfig()`: Loads persisted user configuration.

### C. Gemini-Style Animated Thinking Indicator (`src/renderer/src/components/ChatFeed.tsx`)
Instead of flooding the chat history with 6-7 cluttering status messages (e.g., "Querying memory", "Scanning UI", "Generating code"), SAM uses a live **Thinking Card**:
- Features an animated sparkling badge (`✦`) with a rotating gradient glow.
- Renders shimmering animated gradient text (`.gemini-text-shimmer`) that dynamically transitions through status messages:
  `Thinking...` → `Querying memory systems...` → `Scanning UI accessibility tree...` → `Generating response...`
- As soon as the first token of the real response arrives, the thinking card cleanly dismisses and streaming begins directly into the message card.

---

## 4. How the Python Sidecar Works (`backend/`)

### A. `server.py` (FastAPI + SSE)
Runs on `127.0.0.1:8765`. Key endpoints:
- `POST /chat`: Accepts `{ "text": "...", "model": "...", "apiKey": "..." }`. Streams Server-Sent Events (`EventSourceResponse`) directly back to Electron.
- `POST /config`: Hot-reloads Gemini API Key and Model string without restarting the server.
- `POST /action`: Executes manual UI tree snapshots (`ui_snapshot`) or Laboratory mode.
- `GET /health`: Health-check endpoint for readiness checks.

### B. Dynamic Gemini Client (`core/gemini_client.py`)
- Strictly uses the official SDK: `from google import genai`.
- Dynamically accepts **any** model string (e.g. `gemini-2.5-flash`, `gemini-2.5-pro`, `gemini-2.5-flash-lite`, or experimental models).
- Generates either:
  1. **Conversational response:** Standard text generation with memory context injection.
  2. **Code-Mode automation script:** Generates executable Python scripts using PyAutoGUI or the Puppeteer MCP agent.
  3. **Script correction (`correct_script`):** Injects previous traceback and fresh UI tree to self-heal failed scripts.

---

## 5. The Hybrid Dual-Brain Memory System

SAM uses two complementary memory systems running in parallel:

```mermaid
graph LR
    subgraph Brain1["Brain 1: Episodic Memory (Humanoid Experience)"]
        E1["User Habits & Preferences"]
        E2["Past Script Errors & Tracebacks"]
        E3["UI Theme Quirks"]
        EGraph["NetworkX Knowledge Graph<br/>Personalized PageRank<br/>Temporal Decay exp(-lambda * t)"]
        SQLite1[("SQLite ~/.sam/episodic.db")]

        E1 --> EGraph
        E2 --> EGraph
        E3 --> EGraph
        EGraph <--> SQLite1
    end

    subgraph Brain2["Brain 2: Procedural Memory (Muscle Memory)"]
        P1["Target_Application"]
        P2["Accessibility_Name"]
        P3["Control_Type & Control_ID"]
        P4["Success_Count"]
        Chroma[("ChromaDB ~/.sam/procedural_db<br/>Cosine Embedding Similarity")]
        SQLite2[("SQLite ~/.sam/procedural.db<br/>Exact Token & App Filter")]

        P1 --> Chroma & SQLite2
        P2 --> Chroma & SQLite2
        P3 --> SQLite2
        P4 --> SQLite2
    end
```

### Brain 1: Episodic Memory (`memory/episodic_graph.py`)
- **Mechanism:** Directed Graph using `NetworkX`, persisted to SQLite (`~/.sam/episodic.db`).
- **Entity Linking:** Every episode node is linked to entity nodes extracted from the conversation.
- **Spreading Activation Recall:** When a user queries SAM, entity nodes matching tokens in the prompt are activated. Personalized PageRank computes the most relevant connected episode nodes.
- **Temporal Decay:** Older memories gradually decay according to:
  $$\text{weight} = \text{score} \times \exp(-\lambda \cdot \Delta t_{\text{hours}})$$
- **Error Recording:** When any automation script fails, `record_error()` stores the failure context and traceback so SAM does not repeat the mistake.

### Brain 2: Procedural Memory (`memory/procedural_store.py`)
- **Mechanism:** `ChromaDB` (semantic vector similarity) + `SQLite` (structured exact lookup).
- **Purpose:** Stores deterministic UI signatures for controls across applications:
  `Task_Intent`, `Target_Application`, `Accessibility_Name`, `Control_Type`, `Control_ID`.
- **Learning by Doing:** When a script successfully uses a UI element, `record_success()` increments its `success_count` and updates its `last_used` timestamp, reinforcing the "muscle memory".

---

## 6. Automation Engines

### A. OS UI Tree Scanner (`automation/ui_tree_scanner.py`)
- **Platform-Aware:** Uses **AT-SPI** on Linux, **pywinauto** on Windows, and `wmctrl`/`xdotool` as fallback.
- **Invisible Node Pruning:** Recursively traverses the OS UI accessibility tree and strips:
  - 0×0 bounding boxes (offscreen/hidden elements)
  - Invisible decorative wrappers
  - Empty containers with no name and no automation ID
- Result: A compact JSON tree containing only currently clickable/visible controls.

### B. Puppeteer MCP Browser Agent (`automation/browser_agent.py`)
- **Standards-Compliant MCP:** Spawns `@modelcontextprotocol/server-puppeteer` as an isolated subprocess.
- **JSON-RPC 2.0 over stdio:** Communicates through standard MCP methods:
  - `initialize` & `notifications/initialized`
  - `tools/list` (dynamically queries available tools)
  - `tools/call` (executes tools with arguments)
- **Supported Capabilities:**
  - `puppeteer_navigate(url)`
  - `puppeteer_screenshot(name, selector, width, height, encoded)`
  - `puppeteer_click(selector)`
  - `puppeteer_fill(selector, value)`
  - `puppeteer_select(selector, value)`
  - `puppeteer_hover(selector)`
  - `puppeteer_evaluate(script)` (executes JS in browser console, reads DOM text)

---

## 7. Step-by-Step Prompt Lifecycle (The 4-Step Loop)

When the user enters a prompt (e.g. *"Open my browser, navigate to Wikipedia, and search for Quantum Computing"*):

```mermaid
sequenceDiagram
    participant User as React Frontend
    participant Py as FastAPI Sidecar
    participant Orch as orchestrator.py
    participant B1 as Brain 1 (Episodic)
    participant B2 as Brain 2 (Procedural)
    participant UI as UI Tree Scanner
    participant Gem as Gemini API (google-genai)
    participant Exec as code_executor.py
    participant MCP as Puppeteer MCP Server

    User->>Py: POST /chat (User Message)
    Py->>Orch: orchestrator.process(prompt)

    rect rgb(240, 245, 255)
        Note over Orch,B2: Step 1: Parallel Memory Recall
        Orch->>User: SSE status: "Querying memory systems..."
        par Parallel Gather
            Orch->>B1: recall(prompt) [PageRank + Decay]
            Orch->>B2: query(prompt) [ChromaDB + SQLite]
        end
        B1-->>Orch: Past errors & preferences
        B2-->>Orch: Known UI control maps
    end

    rect rgb(245, 240, 255)
        Note over Orch,UI: Step 2: Live UI Accessibility Scan
        Orch->>User: SSE status: "Scanning UI accessibility tree..."
        Orch->>UI: scan()
        UI-->>Orch: Pruned JSON tree of visible controls
    end

    rect rgb(240, 255, 245)
        Note over Orch,Gem: Step 3: Code-Mode Generation
        Orch->>User: SSE status: "Generating automation script..."
        Orch->>Gem: generate_automation_script(Prompt + Memories + UI Tree)
        Gem-->>Orch: Python automation script
    end

    rect rgb(255, 250, 240)
        Note over Orch,MCP: Step 4: Sandboxed Execution & Self-Healing
        Orch->>User: SSE status: "Executing automation..."
        Orch->>Exec: execute(script)
        Exec->>MCP: tools/call (navigate, fill, click)
        MCP-->>Exec: Success / Traceback

        alt On Failure (Self-Healing Loop - max 3 iterations)
            Exec->>B1: record_error(task, traceback)
            Exec->>UI: scan() (fresh tree)
            Exec->>Gem: correct_script(old_script, error, fresh_tree)
            Gem-->>Exec: Fixed script
            Exec->>MCP: Re-execute
        else On Success
            Exec->>B1: store(success_event)
            Exec->>B2: record_success(procedure_id)
        end
    end

    Orch-->>User: Final SSE completion event
    User->>User: Thinking indicator clears; clean response displays
```

---

## 8. How to Modify & Extend SAM

### 1. How to Add a New Action or Tool
- **To add an MCP Tool:** Modify [backend/automation/browser_agent.py](./backend/automation/browser_agent.py). Call `self.call_tool(tool_name, arguments)` to invoke any tool exposed by the MCP server.
- **To add a Desktop Automation Command:** In [backend/core/gemini_client.py](./backend/core/gemini_client.py), update the `system_instruction` in `generate_automation_script()` to provide examples of your new library or function.

### 2. How to Modify the Gemini Prompts
- Open [backend/core/gemini_client.py](./backend/core/gemini_client.py).
- `generate_automation_script()` contains the system instruction for automation scripts.
- `correct_script()` contains the prompt for self-healing bug fixes.
- `orchestrator.py` contains the conversational system instruction for general Q&A.

### 3. How to Adjust Memory Decay
- Open [backend/memory/episodic_graph.py](./backend/memory/episodic_graph.py).
- Change `_DECAY_LAMBDA`:
  - `0.01`: Standard decay (memories retain significant relevance for several days).
  - `0.05`: Faster decay (prefers recent memories).
  - `0.001`: Slower decay (long-term memory retention).

### 4. How to Customize the UI Theme & Dimensions
- **Dimensions:** Modify `width` and `height` in [src/main/index.ts](./src/main/index.ts).
- **Colors & Gradients:**
  - Header gradient: Edit `linear-gradient(...)` in [src/renderer/src/components/Header.tsx](./src/renderer/src/components/Header.tsx).
  - Shimmer effect: Edit `.gemini-text-shimmer` in [src/renderer/src/index.css](./src/renderer/src/index.css).
  - Chat bubbles: Edit classes in [src/renderer/src/components/ChatFeed.tsx](./src/renderer/src/components/ChatFeed.tsx).

---

## 9. Autonomous Vision, Laya Agent & Internal Terminal Architecture

### 1. Internal Headless Terminal Engine (`automation/terminal_runner.py`)
- Executes shell scripts and terminal commands silently in the background.
- Preserves the user's desktop state without opening unwanted external GUI terminal windows.
- Maintains command history and provides programmatic exit codes and output buffers.

### 2. Vision Feedback Engine (`automation/vision_engine.py`)
- Captures desktop screenshots on demand.
- Automatically downscales (e.g. 800px) and compresses to low-KB JPEG (~10-15 KB).
- Provides vision awareness to Gemini via `types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg")` with minimal token cost.

### 3. Tesseract OCR + AT Filter + Laya Model Agent (`automation/laya_agent.py`)
- For complex multi-click tasks, SAM hands off execution to the **Laya Agent**:
  1. **OCR Scan & AT Filter:** Tesseract scans screen text; the engine filters out static background paragraphs and isolates interactive buttons, links, and input boxes with numbered badges `[1]`, `[2]`, `[3]`.
  2. **Laya Decision:** Laya selects the next button to advance the goal.
  3. **Deadlock Protection:** If Laya encounters the same layout and picks the exact same option twice, the loop terminates immediately and returns control to the primary Gemini orchestrator.

### 4. Code-Mode with Puppeteer MCP (`automation/puppeteer_sync.py`)
- Scripts generated in Code-Mode can directly control Puppeteer MCP synchronously:
  ```python
  from automation.puppeteer_sync import get_puppeteer
  browser = get_puppeteer()
  browser.navigate("https://mail.google.com")
  browser.fill("input[type='email']", "contact@example.com")
  browser.screenshot("mail_preview")
  ```
