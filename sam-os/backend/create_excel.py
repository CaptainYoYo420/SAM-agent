from pathlib import Path
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent

# Read technical report
with open(ROOT_DIR / 'TECHNICAL_REPORT.md', 'r', encoding='utf-8') as f:
    content = f.read()

print("Read TECHNICAL_REPORT.md successfully, length:", len(content))

data = [
    {"Category": "Overview", "Key Point": "Sam OS Architecture", "Details": "Autonomous AI agent OS built for seamless desktop and browser execution."},
    {"Category": "Core Capabilities", "Key Point": "Computer Use & AOM", "Details": "Accessibility Object Model and fallback vision tools for native app control."},
    {"Category": "Core Capabilities", "Key Point": "Browser Automation", "Details": "Full DOM control, DevTools network capture, and API replay capabilities."},
    {"Category": "Execution & Safety", "Key Point": "Terminal & Codebase", "Details": "Surgical edits, Python syntax safety, and robust terminal diagnostics."},
    {"Category": "Productivity", "Key Point": "WPS & Office Integration", "Details": "Direct generation and display of professional spreadsheets and reports."}
]

df = pd.DataFrame(data)
output_path = ROOT_DIR / "technical_summary.xlsx"
df.to_excel(output_path, index=False)
print("Excel sheet created at:", output_path)
