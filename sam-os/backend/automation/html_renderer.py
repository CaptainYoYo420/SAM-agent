"""Render raw HTML strings or local .html files into crisp PNG images for visual inspection."""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


def _default_output_path() -> Path:
    from core.workspace import get_sam_workspace_dir

    out_dir = get_sam_workspace_dir() / "media"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir / f"html_render_{int(time.time() * 1000)}.png"


def render_html_to_image(
    html: str = "",
    html_path: str = "",
    output_path: str = "",
    width: int = 1280,
    height: int = 720,
    full_page: bool = True,
    wait_ms: int = 300,
) -> Dict[str, Any]:
    """
    Convert an HTML string or local `.html` file into a PNG screenshot using
    Playwright (best for `full_page=True`) with headless Chrome/Chromium fallback.
    """
    eff_w = max(320, min(3840, int(width or 1280)))
    eff_h = max(240, min(4096, int(height or 720)))
    eff_wait = max(0, min(10000, int(wait_ms or 300)))

    src_html = str(html or "")
    src_file: Optional[Path] = None
    tmp_html_path: Optional[Path] = None

    if html_path and str(html_path).strip():
        cand = Path(str(html_path).strip()).expanduser().resolve()
        if not cand.exists() or not cand.is_file():
            return {"status": "failed", "remarks": f"HTML file does not exist: '{html_path}'", "result": None}
        src_file = cand
    elif src_html.strip():
        fd, name = tempfile.mkstemp(prefix="sam_html_render_", suffix=".html")
        os.close(fd)
        tmp_html_path = Path(name)
        tmp_html_path.write_text(src_html, encoding="utf-8")
        src_file = tmp_html_path
    else:
        return {"status": "failed", "remarks": "Provide either 'html' code or 'html_path'.", "result": None}

    if output_path and str(output_path).strip():
        from automation.extended_tools import resolve_workspace_output_path

        out_file = Path(resolve_workspace_output_path(output_path, default_name="html_render.png")).resolve()
    else:
        out_file = _default_output_path().resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    errors: List[str] = []
    engine_used = ""

    try:
        # 1. Prefer Playwright (supports true full_page screenshots & wait_ms cleanly)
        try:
            from playwright.sync_api import sync_playwright

            file_uri = src_file.resolve().as_uri()
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": eff_w, "height": eff_h})
                    page.goto(file_uri, wait_until="networkidle", timeout=15000)
                    if eff_wait > 0:
                        page.wait_for_timeout(eff_wait)
                    page.screenshot(path=str(out_file), full_page=bool(full_page))
                finally:
                    browser.close()
            if out_file.exists() and out_file.stat().st_size > 0:
                engine_used = "playwright"
        except Exception as pw_err:
            errors.append(f"playwright: {pw_err}")

        # 2. Fallback: local Chrome / Chromium / Edge headless --screenshot
        if not engine_used:
            try:
                from automation.chrome_connector import find_chrome_executable
                from core.platform_utils import subprocess_kwargs

                chrome_bin = find_chrome_executable()
                file_uri = src_file.resolve().as_uri()
                for flag in ("--headless=new", "--headless"):
                    subprocess.run(
                        [
                            chrome_bin,
                            flag,
                            "--disable-gpu",
                            "--no-sandbox",
                            "--hide-scrollbars",
                            f"--window-size={eff_w},{eff_h}",
                            f"--screenshot={out_file}",
                            file_uri,
                        ],
                        capture_output=True,
                        text=True,
                        timeout=30.0,
                        **subprocess_kwargs(),
                    )
                    if out_file.exists() and out_file.stat().st_size > 0:
                        engine_used = f"chromium ({flag})"
                        break
            except Exception as ch_err:
                errors.append(f"chromium: {ch_err}")

        if not engine_used or not out_file.exists() or out_file.stat().st_size == 0:
            return {
                "status": "failed",
                "remarks": "Failed to render HTML to PNG: " + "; ".join(errors or ["unknown error"]),
                "result": None,
            }

        dims = {}
        try:
            from PIL import Image

            with Image.open(out_file) as im:
                dims = {"width": im.width, "height": im.height}
        except Exception:
            dims = {"width": eff_w, "height": eff_h}

        size_bytes = out_file.stat().st_size
        return {
            "status": "success",
            "remarks": (
                f"Rendered HTML to PNG at '{out_file}' "
                f"({dims.get('width')}x{dims.get('height')}, {size_bytes} bytes, engine={engine_used})."
            ),
            "result": {
                "output_path": str(out_file),
                "file_name": out_file.name,
                "size_bytes": size_bytes,
                "engine": engine_used,
                **dims,
            },
        }
    finally:
        if tmp_html_path and tmp_html_path.exists():
            try:
                tmp_html_path.unlink(missing_ok=True)
            except OSError:
                pass
