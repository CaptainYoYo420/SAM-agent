from __future__ import annotations

from typing import Any
from automation.chrome_connector import get_actual_chrome, ActualChromeDriver


class BrowserAgent:
    """Compatibility shim redirecting legacy BrowserAgent to Playwright ActualChromeDriver."""

    def __init__(self, workspace_dir: str | None = None) -> None:
        self._chrome = get_actual_chrome()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._chrome, name)
