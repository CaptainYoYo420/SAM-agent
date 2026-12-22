from __future__ import annotations

from typing import Any
from automation.chrome_connector import get_actual_chrome, ActualChromeDriver


class PuppeteerSyncDriver:
    """Compatibility shim redirecting legacy Puppeteer calls to Playwright ActualChromeDriver."""

    def __init__(self) -> None:
        self._chrome = get_actual_chrome()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._chrome, name)


_global_sync_driver: ActualChromeDriver | None = None


def get_puppeteer() -> ActualChromeDriver:
    """Return singleton Playwright Chrome driver for legacy compatibility."""
    global _global_sync_driver
    if _global_sync_driver is None:
        _global_sync_driver = get_actual_chrome()
    return _global_sync_driver
