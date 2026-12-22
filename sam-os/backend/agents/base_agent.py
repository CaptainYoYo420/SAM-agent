from __future__ import annotations

import os
os.environ["ANONYMIZED_TELEMETRY"] = "False"
os.environ["CHROMA_TELEMETRY"] = "False"
try:
    import chromadb.telemetry.product.posthog as _chroma_posthog
    _chroma_posthog.Posthog.capture = lambda *args, **kwargs: None
except Exception:
    pass

import time
import json
from typing import Any, Optional
from pathlib import Path
import chromadb


class AgentScratchpad:
    """Structured scratchpad for subagents and supervisor."""

    def __init__(self, agent_name: str, goal: str = "") -> None:
        self.agent_name = agent_name
        self.goal = goal
        self.steps: list[dict[str, Any]] = []
        self.current_state: str = "Initialized"
        self.errors_faced: list[dict[str, Any]] = []
        self.final_summary: str = ""
        self.completed: bool = False
        self.status: str = "in_progress"  # "in_progress" | "completed" | "needs_user_input" | "handoff_required" | "failed"
        self.blocker_reason: str = ""
        self.recommended_next_agent: str = ""
        self.start_time: float = time.time()
        self.end_time: Optional[float] = None

    def add_step(self, action: str, result: str, success: bool = True) -> None:
        self.steps.append({
            "step_num": len(self.steps) + 1,
            "action": action,
            "result": result,
            "success": success,
            "timestamp": time.time(),
        })
        self.current_state = result

    def record_error(self, error: str, resolution: str = "") -> None:
        self.errors_faced.append({
            "error": str(error),
            "resolution": resolution,
            "timestamp": time.time(),
        })

    def complete(self, summary: str) -> None:
        self.final_summary = summary
        self.completed = True
        self.status = "completed"
        self.end_time = time.time()
        self.current_state = "Completed: " + summary

    def set_needs_user_input(self, reason: str) -> None:
        """Mark subagent blocked by expired session, login, OTP, or CAPTCHA."""
        self.final_summary = reason
        self.blocker_reason = reason
        self.completed = False
        self.status = "needs_user_input"
        self.end_time = time.time()
        self.current_state = "Blocked (Needs User Input): " + reason

    def set_handoff_required(
        self,
        target_or_reason: str = "",
        details: str = "",
        *,
        next_agent: str = "",
        task_summary: str = "",
        reason: str = "",
    ) -> None:
        """Mark subagent finished with its domain part and requiring partner subagent handoff."""
        if target_or_reason in ("OSAgent", "ChromeAgent"):
            agent = target_or_reason
            summary = details or task_summary or reason
        else:
            agent = next_agent or (details if details in ("OSAgent", "ChromeAgent") else "PartnerAgent")
            summary = target_or_reason or details or task_summary or reason

        self.final_summary = summary
        self.blocker_reason = summary
        self.recommended_next_agent = agent
        self.completed = False
        self.status = "handoff_required"
        self.end_time = time.time()
        self.current_state = f"Handoff Required to {agent}: " + summary

    def fail(self, reason: str) -> None:
        self.final_summary = reason
        self.completed = False
        self.status = "failed"
        self.end_time = time.time()
        self.current_state = "Failed: " + reason

    def format_markdown(self) -> str:
        duration = round((self.end_time or time.time()) - self.start_time, 1)
        status_label = {
            "completed": "✅ COMPLETED",
            "needs_user_input": "🛑 BLOCKED - NEEDS USER INPUT",
            "handoff_required": f"🔄 HANDOFF TO {self.recommended_next_agent.upper() or 'PARTNER AGENT'}",
            "failed": "❌ FAILED",
            "in_progress": "⏳ IN PROGRESS",
        }.get(self.status, self.status.upper())

        lines = [
            f"### [{self.agent_name.upper()} SCRATCHPAD - {status_label}] ({duration}s)",
            f"**Goal:** {self.goal}",
            f"**Status:** `{self.status}`",
            f"**Current State:** {self.current_state}",
        ]
        if self.blocker_reason:
            lines.append(f"**Blocker / Handoff Note:** {self.blocker_reason}")
        if self.recommended_next_agent:
            lines.append(f"**Recommended Partner Agent:** `{self.recommended_next_agent}`")

        lines.extend([
            "",
            "**Execution Steps:**",
        ])
        if not self.steps:
            lines.append("  *(No steps logged yet)*")
        for s in self.steps:
            icon = "✅" if s["success"] else "⚠️"
            lines.append(f"  {s['step_num']}. {icon} **{s['action']}** -> {s['result']}")

        if self.errors_faced:
            lines.append("\n**Errors & Self-Healing:**")
            for e in self.errors_faced:
                lines.append(f"  • Error: `{e['error']}` | Solved by: {e['resolution'] or 'Self-healing retry'}")

        if self.final_summary:
            lines.append(f"\n**Final Remark:** {self.final_summary}")

        return "\n".join(lines)


class BaseAgent:
    """Base class for specialized SAM Subagents with isolated ChromaDB memory."""

    def __init__(self, name: str, role: str, description: str, db_path: Optional[str] = None) -> None:
        self.name = name
        self.role = role
        self.description = description

        # Initialize isolated ChromaDB collection for this subagent
        storage_dir = Path(db_path or (Path.home() / ".config" / "sam-os" / "agents_memory"))
        storage_dir.mkdir(parents=True, exist_ok=True)

        self._chroma = chromadb.PersistentClient(
            path=str(storage_dir),
            settings=chromadb.config.Settings(anonymized_telemetry=False),
        )
        self._collection = self._chroma.get_or_create_collection(
            name=f"agent_{self.name.lower().replace(' ', '_')}_memory"
        )

    @property
    def collection(self):
        return self._collection

    @property
    def memory_count(self) -> int:
        try:
            return self._collection.count()
        except Exception:
            return 0

    def store_memory(self, content: str, metadata: Optional[dict[str, Any]] = None) -> None:
        """Persist task memory, what worked, or error solutions."""
        doc_id = f"{self.name}_{int(time.time() * 1000)}"
        meta = metadata or {}
        meta["timestamp"] = time.time()
        meta["agent"] = self.name
        try:
            self._collection.add(
                documents=[content],
                metadatas=[meta],
                ids=[doc_id],
            )
        except Exception:
            pass

    def recall_memory(self, query: str, top_k: int = 3) -> list[str]:
        """Retrieve relevant past experiences or solutions."""
        try:
            results = self._collection.query(query_texts=[query], n_results=top_k)
            docs = results.get("documents", [[]])[0]
            return [d for d in docs if d]
        except Exception:
            return []

    def clear_memory(self) -> None:
        """Clear all memories stored in this subagent's ChromaDB collection."""
        try:
            col_name = f"agent_{self.name.lower().replace(' ', '_')}_memory"
            self._chroma.delete_collection(col_name)
            self._collection = self._chroma.get_or_create_collection(name=col_name)
        except Exception:
            pass
