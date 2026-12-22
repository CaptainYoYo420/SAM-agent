import subprocess

html_content = '''<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>SAM OS Architectural Matrix Summary</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 40px; color: #333; }
        h1 { color: #1a73e8; border-bottom: 2px solid #1a73e8; padding-bottom: 10px; }
        h3 { color: #555; }
        table { width: 100%; border-collapse: collapse; margin-top: 20px; }
        th, td { border: 1px solid #ddd; padding: 12px; text-align: left; }
        th { background-color: #f8f9fa; color: #1a73e8; }
        tr:nth-child(even) { background-color: #f9f9f9; }
        .footer { margin-top: 30px; font-size: 12px; color: #777; text-align: center; }
    </style>
</head>
<body>
    <h1>SAM OS Architectural Matrix Summary</h1>
    <p>Generated automatically by SAM OS on Wednesday, 18 November 2026.</p>
    <table>
        <tr>
            <th>Component</th>
            <th>Description</th>
            <th>Key Files</th>
            <th>Status</th>
        </tr>
        <tr>
            <td><strong>Gemini Integration</strong></td>
            <td>Multimodal LLM backend powering reasoning, tool selection, and chat intelligence.</td>
            <td>backend/gemini_service.py, src/ai/</td>
            <td>Active</td>
        </tr>
        <tr>
            <td><strong>SamTools WebSocket Bridge</strong></td>
            <td>Real-time bi-directional communication layer between the UI, core agent, and OS tools.</td>
            <td>backend/websocket_server.py, ws/</td>
            <td>Active</td>
        </tr>
        <tr>
            <td><strong>TOON Context Ledger</strong></td>
            <td>Structured context management, memory recall, and prompt compaction state ledger.</td>
            <td>backend/context_manager.py, memory/</td>
            <td>Active</td>
        </tr>
        <tr>
            <td><strong>Desktop AOM Engine</strong></td>
            <td>Accessibility Object Model and fallback vision tools for precise native OS app control.</td>
            <td>desktop/aom_engine.py, vision/</td>
            <td>Active</td>
        </tr>
        <tr>
            <td><strong>Browser Automation Core</strong></td>
            <td>Full DOM control, DevTools network capture, and API replay capabilities for web navigation.</td>
            <td>browser/dom_controller.py, network/</td>
            <td>Active</td>
        </tr>
        <tr>
            <td><strong>Terminal & Diagnostics</strong></td>
            <td>Command execution, syntax verification, and error recovery for developer workflows.</td>
            <td>utils/terminal.py, diagnostics/</td>
            <td>Active</td>
        </tr>
        <tr>
            <td><strong>Skill & Tool Registry</strong></td>
            <td>Dynamic loader for custom skills, connected tools, and modular agent extensions.</td>
            <td>core/skill_loader.py, tools/</td>
            <td>Active</td>
        </tr>
        <tr>
            <td><strong>WPS & Office Integration</strong></td>
            <td>Automated generation and display of formatted Excel spreadsheets, docs, and reports.</td>
            <td>office/wps_integration.py</td>
            <td>Active</td>
        </tr>
    </table>
    <div class="footer">
        <p>SAM OS Autonomous AI Agent — Confidential & Proprietary</p>
    </div>
</body>
</html>'''

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
html_path = ROOT_DIR / 'sam_architectural_summary.html'
pdf_path = ROOT_DIR / 'sam_architectural_summary.pdf'

with open(html_path, 'w', encoding='utf-8') as f:
    f.write(html_content)

subprocess.run(["libreoffice", "--headless", "--convert-to", "pdf", str(html_path), "--outdir", str(ROOT_DIR)], check=True)
print(f"PDF generated successfully at {pdf_path}")
