from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional


class SkillManager:
    """Manages custom user-defined skills (workflows, instructions, and tool bindings) like in Gemini."""

    def __init__(self, storage_path: Optional[str] = None) -> None:
        self.skills_file = Path(
            storage_path or (Path.home() / ".config" / "sam-os" / "skills.json")
        )
        self.skills_file.parent.mkdir(parents=True, exist_ok=True)
        self.skills: dict[str, dict[str, Any]] = self._load_skills()

    def _load_skills(self) -> dict[str, dict[str, Any]]:
        default_skills = {
            "report_automation": {
                "id": "report_automation",
                "name": "MTD & Daily Report Automation",
                "description": "Extracts registered users from CSV, creates a new spreadsheet, and emails or WhatsApps summary.",
                "triggers": ["report", "mtd", "registered users", "spreadsheet"],
                "instructions": (
                    "1. Use NativeAppConnectors or OSAgent to filter CSV for registered users.\n"
                    "2. Use ChromeAgent to open https://sheets.new and paste the table.\n"
                    "3. Use ChromeAgent to send status summary via WhatsApp or Gmail.\n"
                ),
                "subagents": ["OSAgent", "ChromeAgent"],
            },
            "email_assistant": {
                "id": "email_assistant",
                "name": "Proactive Email Composer",
                "description": "Composes emails in Gmail with polite professional tone (e.g., using Ma'am/Sir for seniors) and confirms sending.",
                "triggers": ["email", "gmail", "write mail", "send mail", "leave request"],
                "instructions": (
                    "1. Use ChromeAgent to open mail.google.com.\n"
                    "2. Click Compose, enter recipient, subject, and polite body.\n"
                    "3. Verify sent message in sent box.\n"
                ),
                "subagents": ["ChromeAgent"],
            },
            "extension_builder": {
                "id": "extension_builder",
                "name": "Autonomous Chrome Extension Builder & Tester",
                "description": "Scaffolds Manifest V3 Chrome extensions, writes background scripts & popup UI, loads into Chrome via --load-extension, and verifies functionality.",
                "triggers": ["extension", "chrome extension", "build extension", "manifest v3", "create extension"],
                "instructions": (
                    "1. Use TerminalRunner or OSAgent to scaffold extension folder (~/sam-extensions/<name>) with manifest.json, background.js, popup.html, popup.js.\n"
                    "2. Use ChromeAgent to relaunch Chrome with --load-extension=~/sam-extensions/<name>.\n"
                    "3. Verify active tab and inspect chrome.get_console_errors() to confirm clean execution.\n"
                ),
                "subagents": ["OSAgent", "ChromeAgent"],
            },
            "external_ai_delegator": {
                "id": "external_ai_delegator",
                "name": "External AI Meta-Delegator",
                "description": "Delegates complex coding, planning, or architectural queries to Antigravity IDE, Claude, Gemini Web, or ChatGPT.",
                "triggers": ["antigravity", "claude", "chatgpt", "external ai", "ask claude", "ask chatgpt", "ask gemini"],
                "instructions": (
                    "1. If targeting Antigravity IDE: Use OSAgent to focus the Antigravity window or send prompt via terminal / local socket.\n"
                    "2. If targeting Web AI (Claude / ChatGPT / Gemini): Use ChromeAgent to open or focus the respective tab, type prompt into chat box, and wait for response generation.\n"
                    "3. Extract generated response and present clean summary to Dev.\n"
                ),
                "subagents": ["ChromeAgent", "OSAgent"],
            },
        }
        loaded = {}
        if self.skills_file.exists():
            try:
                loaded = json.loads(self.skills_file.read_text(encoding="utf-8"))
            except Exception:
                loaded = {}

        # Auto-merge default flagship skills if missing
        updated = False
        for k, v in default_skills.items():
            if k not in loaded:
                loaded[k] = v
                updated = True

        if updated:
            self._save_skills(loaded)
        return loaded

    def _save_skills(self, skills: dict[str, dict[str, Any]]) -> None:
        self.skills_file.write_text(json.dumps(skills, indent=2), encoding="utf-8")
        self.skills = skills

    def create_skill(
        self,
        name: str,
        description: str,
        triggers: list[str],
        instructions: str,
        subagents: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Create and store a new user skill."""
        skill_id = name.lower().replace(" ", "_")
        skill_entry = {
            "id": skill_id,
            "name": name,
            "description": description,
            "triggers": [t.lower().strip() for t in triggers],
            "instructions": instructions,
            "subagents": subagents or ["ChromeAgent", "OSAgent"],
        }
        skills = self._load_skills()
        skills[skill_id] = skill_entry
        self._save_skills(skills)
        return {"success": True, "skill": skill_entry}

    def delete_skill(self, skill_id: str) -> bool:
        skills = self._load_skills()
        if skill_id in skills:
            del skills[skill_id]
            self._save_skills(skills)
            return True
        return False

    def list_skills(self) -> list[dict[str, Any]]:
        return list(self._load_skills().values())

    def match_skill(self, user_message: str) -> Optional[dict[str, Any]]:
        """Find if a user message matches an installed skill trigger."""
        lower_msg = user_message.lower()
        for skill in self._load_skills().values():
            for trigger in skill.get("triggers", []):
                if trigger in lower_msg:
                    return skill
        return None

    def get_skills_prompt(self) -> str:
        """Format installed skills for supervisor injection."""
        skills = self._load_skills()
        lines = []
        for s in skills.values():
            lines.append(f"- **Skill: {s['name']}** (Triggers: {', '.join(s['triggers'][:3])}): {s['description']}")
        return "\n".join(lines) if lines else "No custom skills installed."
