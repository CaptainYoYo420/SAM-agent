from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

# Ensure backend dir is on sys.path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from automations.routes import router as automations_router
from automations.store import (
    get_automations_dir,
    get_sam_app_home,
    get_samtools_extension_dir,
)

app = FastAPI(title="SAM Standalone Automation Runner")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def runner_health():
    return {
        "status": "ok",
        "mode": "standalone_runner",
        "app_name": os.environ.get("SAM_APP_NAME", "SAM Automation App"),
        "default_workflow_id": os.environ.get("SAM_DEFAULT_WORKFLOW_ID", ""),
    }


@app.get("/lab/samtools/status")
async def api_samtools_status():
    try:
        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge(7331)
        ext_dir = get_samtools_extension_dir()
        return {
            "status": "ok",
            "connected": bool(bridge.is_connected),
            "extension_dir": str(ext_dir),
            "extension_exists": ext_dir.exists(),
        }
    except Exception as e:
        return {"status": "failed", "connected": False, "error": str(e)}


@app.post("/lab/samtools/launch-chrome")
def launch_chrome_with_samtools():
    ext_path = get_samtools_extension_dir()
    if not ext_path.exists():
        return {"status": "failed", "remarks": f"Extension directory not found at {ext_path}"}
    try:
        chrome_bin = (
            shutil.which("google-chrome")
            or shutil.which("chromium")
            or shutil.which("chromium-browser")
            or shutil.which("msedge")
            or "google-chrome"
        )
        cmd = [chrome_bin, f"--load-extension={str(ext_path)}"]
        app_home = get_sam_app_home()
        if app_home is not None:
            prof_dir = app_home / "chrome-profile"
            prof_dir.mkdir(parents=True, exist_ok=True)
            cmd.append(f"--user-data-dir={str(prof_dir)}")
        cmd.append("about:blank")
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {
            "status": "success",
            "remarks": f"Browser launched with SamTools extension from {ext_path} (PID: {proc.pid})",
            "pid": proc.pid,
            "extension_dir": str(ext_path),
        }
    except Exception as e:
        return {"status": "failed", "remarks": f"Failed to launch browser: {e}"}


app.include_router(automations_router)


@app.on_event("startup")
async def startup_event():
    get_automations_dir()
    try:
        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge(7331)
        bridge.start()
        print("[SAM Runner] SamTools WebSocket Bridge listening on ws://127.0.0.1:7331")
    except Exception as e:
        print(f"[SAM Runner] SamToolsBridge note: {e}")


if __name__ == "__main__":
    port = int(os.environ.get("SAM_SIDECAR_PORT", "18765"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
