from __future__ import annotations

import abc
import time
from typing import Any, Optional


class BaseHeadlessWorker(abc.ABC):
    """Abstract Base Class for Headless Data Workers in SAM OS 8.0.

    Modeled after Claude Code / Antigravity sub-task workers.
    Designed for offloading heavy, context-bloating data processing (massive Excel spreadsheets,
    CSV logs, database queries, and whole-codebase AST scans) into sandboxed background execution.

    Contract:
    - Never dumps raw bulk records into stdout or the caller context.
    - Always returns a compact, high-density structured summary (<500 tokens).
    """

    def __init__(self, name: str, description: str, capabilities: Optional[list[str]] = None) -> None:
        self.name: str = name
        self.description: str = description
        self.capabilities: list[str] = capabilities or []

    @abc.abstractmethod
    async def run(self, target: str, instructions: str = "") -> dict[str, Any]:
        """Execute headless data extraction and analysis.

        Args:
            target: File path, directory, database connection, or structured query.
            instructions: Focus instructions (e.g. 'find all pending orders' or 'summarize API architecture').

        Returns:
            Dict containing:
                - worker: Worker name
                - success: Boolean status
                - summary: Compact high-density summary (<500 tokens / ~2000 chars)
                - metrics: Basic stats (rows, files, processing time)
                - data: Optional structured payload
        """
        pass

    def truncate_summary(self, text: str, max_chars: int = 2000) -> str:
        """Enforce strict context-safe ceiling on output summaries."""
        if len(text) <= max_chars:
            return text
        return text[:max_chars].rstrip() + "\n... [Summary truncated to preserve context]"
