from __future__ import annotations

import logging
from typing import Any, Optional

from workers.base_worker import BaseHeadlessWorker
from workers.excel_worker import ExcelWorker
from workers.codebase_worker import CodebaseWorker

logger = logging.getLogger(__name__)


class WorkerRegistry:
    """Central registry and dispatch hub for Headless Data Workers in SAM OS 8.0."""

    def __init__(self) -> None:
        self._workers: dict[str, BaseHeadlessWorker] = {}
        self._execution_history: list[dict[str, Any]] = []

        # Register standard workers
        self.register_worker(ExcelWorker())
        self.register_worker(CodebaseWorker())

    def register_worker(self, worker: BaseHeadlessWorker) -> None:
        """Register a headless worker instance."""
        self._workers[worker.name] = worker
        logger.info(f"Registered headless worker: '{worker.name}'")

    def get_worker(self, name: str) -> Optional[BaseHeadlessWorker]:
        """Look up worker by name (fuzzy case-insensitive)."""
        clean_name = name.lower().strip()
        if clean_name in self._workers:
            return self._workers[clean_name]
        for key, w in self._workers.items():
            if clean_name in key or key in clean_name:
                return w
        return None

    def list_workers(self) -> list[dict[str, Any]]:
        """Return status and metadata for all available workers."""
        return [
            {
                "name": w.name,
                "description": w.description,
                "capabilities": w.capabilities,
                "status": "ready",
            }
            for w in self._workers.values()
        ]

    async def dispatch_data_worker(
        self, worker_name: str, target: str, instructions: str = ""
    ) -> dict[str, Any]:
        """Dispatch task to named worker, capturing metrics and history."""
        worker = self.get_worker(worker_name)
        if not worker:
            available = list(self._workers.keys())
            return {
                "worker": worker_name,
                "success": False,
                "summary": f"Worker '{worker_name}' not found. Available workers: {available}",
                "metrics": {},
                "data": {},
            }

        result = await worker.run(target=target, instructions=instructions)
        self._execution_history.append({
            "worker": worker.name,
            "target": target,
            "instructions": instructions,
            "success": result.get("success", False),
            "summary_preview": result.get("summary", "")[:120],
        })
        return result


_GLOBAL_REGISTRY: Optional[WorkerRegistry] = None


def get_worker_registry() -> WorkerRegistry:
    global _GLOBAL_REGISTRY
    if _GLOBAL_REGISTRY is None:
        _GLOBAL_REGISTRY = WorkerRegistry()
    return _GLOBAL_REGISTRY
