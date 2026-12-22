import pandas as pd

# Data for the top 8 architectural components of SAM OS
data = [
    {
        "Component": "Gemini Integration",
        "Description": "Multimodal LLM backend powering reasoning, tool selection, and chat intelligence.",
        "Key Files": "backend/gemini_service.py, src/ai/",
        "Status": "Active"
    },
    {
        "Component": "SamTools WebSocket Bridge",
        "Description": "Real-time bi-directional communication layer between the UI, core agent, and OS tools.",
        "Key Files": "backend/websocket_server.py, ws/",
        "Status": "Active"
    },
    {
        "Component": "TOON Context Ledger",
        "Description": "Structured context management, memory recall, and prompt compaction state ledger.",
        "Key Files": "backend/context_manager.py, memory/",
        "Status": "Active"
    },
    {
        "Component": "Desktop AOM Engine",
        "Description": "Accessibility Object Model and fallback vision tools for precise native OS app control.",
        "Key Files": "desktop/aom_engine.py, vision/",
        "Status": "Active"
    },
    {
        "Component": "Browser Automation Core",
        "Description": "Full DOM control, DevTools network capture, and API replay capabilities for web navigation.",
        "Key Files": "browser/dom_controller.py, network/",
        "Status": "Active"
    },
    {
        "Component": "Terminal & Diagnostics",
        "Description": "Command execution, syntax verification, and error recovery for developer workflows.",
        "Key Files": "utils/terminal.py, diagnostics/",
        "Status": "Active"
    },
    {
        "Component": "Skill & Tool Registry",
        "Description": "Dynamic loader for custom skills, connected tools, and modular agent extensions.",
        "Key Files": "core/skill_loader.py, tools/",
        "Status": "Active"
    },
    {
        "Component": "WPS & Office Integration",
        "Description": "Automated generation and display of formatted Excel spreadsheets, docs, and reports.",
        "Key Files": "office/wps_integration.py",
        "Status": "Active"
    }
]

df = pd.DataFrame(data)
from pathlib import Path

output_path = Path(__file__).resolve().parent / 'sam_architectural_matrix.xlsx'
df.to_excel(output_path, index=False)
print(f'Architectural matrix successfully created at {output_path}')
