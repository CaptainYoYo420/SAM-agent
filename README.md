# SAM OS 9.1

<p align="center">
  <strong>Autonomous Desktop, Browser, Coding & Real-Time Voice AI Agent</strong><br/>
  Built with Electron, React, TypeScript, FastAPI, Google Gemini (WebSocket & WebRTC Live), and Cross-Platform Computer Use.
</p>

<p align="center">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/Version-9.1.0-emerald.svg" alt="Version 9.1.0" />
  <img src="https://img.shields.io/badge/Platform-Linux%20%7C%20Windows%20%7C%20macOS-lightgrey.svg" alt="Platforms" />
</p>

---

## Overview

**SAM OS** is an open-source desktop AI operating environment that unifies real-time multimodal voice/vision interaction, native OS automation, Chrome browser control, coding workflows, multi-agent delegation, and visual workflow automation in a single Electron application backed by a FastAPI Python sidecar.

> For a deep dive into every panel, tool, and advanced workflow, see [sam_os_features.md](./sam_os_features.md).

---

## Key Features

- **Hybrid Real-Time Live Mode (WebSocket & WebRTC):**
  - **WebSocket (`BidiGenerateContent`):** `gemini-4-live`, `gemini-3.8-live`, `gemini-3.1-flash-live-preview`, `gemini-2.5-flash-native-audio-latest` (with automatic failover and `thinking_level` clamping for reliable tool calls on Gemini 4 Live).
  - **WebRTC (`v1beta/interactions` Live Interactions API):** `gemini-live-1` and `gemini-live-duplex-1` with ephemeral auth tokens, native RTP audio/video tracks, binary UTF-8 `"events"` DataChannel parsing, and full tool execution.
  - **Hybrid Chat Handoff (`delegate_to_main_sam`):** Small immediate tasks run in Live Voice; heavy multi-file builds, research, office files, and package installs delegate cleanly to the Main SAM Orchestrator and stream live into the Chat Window.
  - **Hands-Free Wake Word:** Configurable phrase list and sensitivity slider in Developer Laboratory.
- **Computer Use (`vercel-labs/agent-desktop`):**
  - Cross-platform OS-aware installer card in **Developer Laboratory → Configuration → Computer Use** supporting **Windows**, **Linux**, and **macOS**.
  - Uses accessibility-tree snapshots and element refs (`list-windows`, `snapshot -i`, `click @ref`, `type`, `press`, `scroll`) rather than fragile pixel clicking.
  - Automatically asks the user to install `agent-desktop` if missing before attempting native desktop GUI actions.
- **Browser Automation (SAM Chrome Extension):**
  - Connects over `ws://localhost:7331` (`sam-os/resources/samtools-extension`).
  - Supports tab navigation, DOM scanning, CSS selector inspection & recovery (`get_inspect_element`), live browser vision streaming (~1 FPS), network/API capture & replay, and DevTools recording compilation into parameterized Samscript nodes.
- **Live Notepad & Artifacts Viewer:**
  - Dedicated `#/notepad` auto-saved Markdown/HTML window supporting tables, Mermaid diagrams, charts, and *Listen & Note* mode.
  - Resizable built-in Artifact Viewer for PDFs, spreadsheets, docs, videos, and code files generated inside `~/sam_workspace`.
- **Context Memory, KV Caching & Subagents:**
  - File-backed `context.md` + HippoGraph episodic memory with automatic deduplication, compaction, and KV-cache-friendly prompt prefixes.
  - Specialist subagents with configurable turn limits (up to 200), team messaging, and automatic delegation.
  - Daily Favorite Tools/Nodes pinning (up to 15 tools / 5 groups).
- **Automations Studio & Multi-Modal Media Generation:**
  - Visual node-based Samscript builder (`@xyflow/react`) with Excel batch runners and built-in/custom Python nodes.
  - Per-modality model selectors for **Image**, **Video**, **Music (Lyria)**, and **Audio (TTS)**.
- **Multi-Provider Support:**
  - Google Gemini, NVIDIA NIM, OpenRouter, AgentRouter, and local GGUF models with key profiles and automatic failover sequences.

---

## Quick Start

### Prerequisites
- **Node.js** 18+ (20/22 recommended) and `npm`
- **Python** 3.11+
- *(Optional)* **Google Chrome** with the bundled extension from `sam-os/resources/samtools-extension`
- *(Optional)* **`vercel-labs/agent-desktop`** (install directly from Developer Laboratory inside SAM OS)

### 1. Clone the repository
```bash
git clone https://github.com/CaptainYoYo420/SAM-agent.git
cd SAM-agent/sam-os
```

### 2. Set up environment variables (optional)
Copy the template and add your keys, **or** configure keys later inside the app's **Developer Laboratory** UI:
```bash
cp .env.example .env
```
> SAM OS launches directly into the app in **open-source mode** with **no login or sign-in required**.

### 3. Install Python backend dependencies
**Linux / macOS:**
```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cd ..
```
**Windows (PowerShell):**
```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd ..
```

### 4. Install Node dependencies & run in dev mode
```bash
npm install
npm run dev
```

---

## Configuration & Security

- All runtime API keys and preferences are stored locally in `~/.sam-config.json` (never committed to git).
- Reference [sam-os/.env.example](./sam-os/.env.example) for supported environment variables.
- **No secrets or personal paths** are hardcoded in the source tree.
- Optional multi-user **Firebase Access Lock** lives under `sam-os/firebase-admin/` and activates only when `SAM_FIREBASE_PROJECT_ID` and `SAM_FIREBASE_API_KEY` (and matching `VITE_FIREBASE_*` vars for the admin portal) are provided.

---

## Loading the SAM Chrome Extension

1. Open `chrome://extensions` in Google Chrome.
2. Enable **Developer mode**.
3. Click **Load unpacked** and select `sam-os/resources/samtools-extension`.
4. Ensure SAM OS is running — the extension connects automatically to `ws://localhost:7331`.

---

## Building Desktop Installers

### Ubuntu / Debian (`.deb` & `AppImage`)
```bash
cd sam-os
npm run build
npm run pack:backend
npx electron-builder --linux deb
# Output: sam-os/dist/sam-os-desktop_9.1.0_amd64.deb
```

### Windows (`.exe` NSIS & Portable)
Run on a Windows machine:
```powershell
cd sam-os
npm run dist:win
# Output: sam-os/dist/*.exe
```
Or trigger the **`Build SAM OS Installers`** GitHub Actions workflow (`.github/workflows/release-installers.yml`), which builds both Ubuntu (`.deb` / `AppImage`) and Windows (`.exe`) artifacts automatically on `ubuntu-24.04` and `windows-latest`.

---

## Repository Structure

```text
SAM-agent/
├── .github/workflows/release-installers.yml   # CI builds for Ubuntu & Windows installers
├── sam_os_features.md                         # Full feature & usage guide
├── LICENSE                                    # MIT License
├── README.md
└── sam-os/
    ├── .env.example                           # Environment variable template
    ├── backend/
    │   ├── server.py                          # FastAPI HTTP/WebSocket/SSE sidecar
    │   ├── core/
    │   │   ├── gemini_live_bridge.py          # WebSocket & WebRTC Live API bridge
    │   │   ├── agent_desktop.py               # OS-aware vercel-labs/agent-desktop helper
    │   │   ├── context_window_system.py       # Context memory, KV cache & system prompt
    │   │   ├── live_notepad.py                # Live Notepad, Plans & EventHub
    │   │   └── tool_registry.py               # Native tool schemas & dispatch
    │   ├── automation/                        # SamTools, Chrome, desktop & macro tools
    │   ├── automations/                       # Samscript runner & node addons
    │   └── memory/                            # HippoGraph episodic & toolcall memory
    ├── resources/samtools-extension/          # Chrome extension (ws://localhost:7331)
    ├── firebase-admin/                        # Optional Firebase Access Lock admin portal
    ├── scripts/                               # PyInstaller builder & test suites
    └── src/
        ├── main/                              # Electron main process, IPC & window manager
        ├── preload/                           # Context bridge
        └── renderer/                          # React + Vite + Tailwind UI
```

---

## Testing

```bash
cd sam-os
backend/venv/bin/python3 scripts/test_live_upgrades.py
backend/venv/bin/python3 scripts/test_context_and_flash_upgrades.py
npm run build
```

---

## Contributing

Contributions, bug reports, and pull requests are welcome!
1. Fork the repository and create a feature branch.
2. Never commit `.env` files, API keys, or local user paths.
3. Run the relevant Python tests and `npm run build` before opening a PR.

---

## License

Licensed under the [MIT License](./LICENSE).
