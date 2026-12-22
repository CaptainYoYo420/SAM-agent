from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from automations.portability import collect_workflow_closure
from automations.store import (
    get_automations_dir,
    get_exports_dir,
    get_samtools_extension_dir,
)

# Slim Python site-packages required to execute any SAM Automation + AI + SamTools workflow cleanly
SLIM_SITE_PACKAGE_PREFIXES = (
    "fastapi",
    "starlette",
    "uvicorn",
    "click",
    "h11",
    "anyio",
    "sniffio",
    "idna",
    "certifi",
    "pydantic",
    "pydantic_core",
    "annotated_types",
    "typing_extensions",
    "typing_inspection",
    "httpx",
    "httpcore",
    "sse_starlette",
    "websockets",
    "python_multipart",
    "multipart",
    "openpyxl",
    "et_xmlfile",
    "openai",
    "jiter",
    "distro",
    "tqdm",
    "google",
    "pyasn1",
    "pyasn1_modules",
    "rsa",
    "cachetools",
    "requests",
    "urllib3",
    "charset_normalizer",
    "yaml",
    "pyyaml",
    "aiofiles",
    "PIL",
    "pillow",
    "mcp",
    "mcp_types",
    "pydantic_settings",
    "python_dotenv",
    "dotenv",
    "tenacity",
    "aiohttp",
    "aiohappyeyeballs",
    "aiosignal",
    "frozenlist",
    "multidict",
    "propcache",
    "yarl",
    "attr",
    "attrs",
    "orjson",
    "watchfiles",
    "_brotli",
    "brotli",
    "_cffi_backend",
    "cffi",
    "pycparser",
    "cryptography",
    "grpc",
    "grpcio",
    "protobuf",
    "rich",
    "pygments",
    "markdown_it",
    "mdurl",
    "_distutils_hack",
    "packaging",
    "exceptiongroup",
)

BACKEND_FILES_TO_COPY = [
    ("runner_server.py", "runner_server.py"),
    ("core/__init__.py", "core/__init__.py"),
    ("core/gemini_client.py", "core/gemini_client.py"),
    ("core/tool_registry.py", "core/tool_registry.py"),
    ("automation/__init__.py", "automation/__init__.py"),
    ("automation/samtools_bridge.py", "automation/samtools_bridge.py"),
    ("automation/global_commands.py", "automation/global_commands.py"),
    ("automation/terminal_runner.py", "automation/terminal_runner.py"),
]


def _slugify(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9-]+", "-", str(name or "sam-automation").lower()).strip("-")
    clean = re.sub(r"-{2,}", "-", clean)
    return clean[:48] or "sam-automation"


def _copy_clean_tree(src: Path, dst: Path) -> None:
    def _ignore(_dir: str, names: List[str]) -> List[str]:
        return [n for n in names if n in ("__pycache__", ".pytest_cache") or n.endswith(".pyc")]

    if dst.exists():
        shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst, ignore=_ignore)


def _generate_runner_main_js(app_slug: str, app_name: str, default_wf_id: str) -> str:
    manifest_json = json.dumps({"app_slug": app_slug, "app_name": app_name, "default_workflow_id": default_wf_id})
    return f"""const {{ app, BrowserWindow, Menu, shell }} = require('electron');
const path = require('path');
const fs = require('fs');
const net = require('net');
const os = require('os');
const http = require('http');
const {{ spawn }} = require('child_process');

const APP_META = {manifest_json};
app.disableHardwareAcceleration();
if (app.commandLine) {{
  app.commandLine.appendSwitch('no-sandbox');
  app.commandLine.appendSwitch('disable-dev-shm-usage');
  app.commandLine.appendSwitch('disable-gpu');
}}

let mainWindow = null;
let sidecarProc = null;
let sidecarPort = 18765;
let isQuitting = false;

function findFreePort(startPort) {{
  return new Promise((resolve) => {{
    const srv = net.createServer();
    srv.unref();
    srv.on('error', () => resolve(findFreePort(startPort + 1)));
    srv.listen(startPort, '127.0.0.1', () => {{
      const port = srv.address().port;
      srv.close(() => resolve(port));
    }});
  }});
}}

function waitForHealth(port, timeoutMs = 20000) {{
  const deadline = Date.now() + timeoutMs;
  return new Promise((resolve) => {{
    const probe = () => {{
      const req = http.get(`http://127.0.0.1:${{port}}/health`, (res) => {{
        if (res.statusCode === 200) return resolve(true);
        if (Date.now() < deadline) setTimeout(probe, 250);
        else resolve(false);
      }});
      req.on('error', () => {{
        if (Date.now() < deadline) setTimeout(probe, 250);
        else resolve(false);
      }});
    }};
    probe();
  }});
}}

function resolveAppPaths() {{
  const baseDir = __dirname;
  const parentDir = path.dirname(baseDir);
  const bundledPythonCandidates = [
    path.join(parentDir, 'python', 'bin', 'python3.11'),
    path.join(parentDir, 'python', 'bin', 'python3'),
    path.join(baseDir, 'python', 'bin', 'python3.11'),
    path.join(baseDir, 'python', 'python.exe'),
  ];
  const pythonBin = bundledPythonCandidates.find((p) => fs.existsSync(p)) || (process.platform === 'win32' ? 'python' : 'python3');
  const pythonLib = path.join(parentDir, 'python', 'lib', 'python3.11', 'site-packages');
  const backendDir = path.join(baseDir, 'backend');
  const bundleDir = path.join(baseDir, 'bundle');
  const rendererHtml = path.join(baseDir, 'renderer', 'index.html');
  const extDir = path.join(baseDir, 'samtools-extension');
  const iconPath = path.join(baseDir, 'icon.png');
  return {{ baseDir, pythonBin, pythonLib, backendDir, bundleDir, rendererHtml, extDir, iconPath }};
}}

function spawnSidecar(port) {{
  const paths = resolveAppPaths();
  const appHome = path.join(os.homedir(), '.sam-apps', APP_META.app_slug);
  fs.mkdirSync(appHome, {{ recursive: true }});

  const pyPaths = [paths.backendDir];
  if (fs.existsSync(paths.pythonLib)) pyPaths.push(paths.pythonLib);
  if (process.env.PYTHONPATH) pyPaths.push(process.env.PYTHONPATH);

  const env = {{
    ...process.env,
    PYTHONUNBUFFERED: '1',
    PYTHONPATH: pyPaths.join(path.delimiter),
    SAM_APP_HOME: appHome,
    SAM_BUNDLE_DIR: paths.bundleDir,
    SAM_SAMTOOLS_EXT_DIR: paths.extDir,
    SAM_DEFAULT_WORKFLOW_ID: APP_META.default_workflow_id,
    SAM_APP_NAME: APP_META.app_name,
    SAM_SIDECAR_PORT: String(port),
  }};

  sidecarProc = spawn(paths.pythonBin, [path.join(paths.backendDir, 'runner_server.py')], {{
    cwd: paths.backendDir,
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
  }});
  sidecarProc.stdout && sidecarProc.stdout.on('data', (d) => console.log('[Runner]', d.toString().trim()));
  sidecarProc.stderr && sidecarProc.stderr.on('data', (d) => console.error('[Runner ERR]', d.toString().trim()));
  sidecarProc.on('exit', (code) => {{
    console.log('[Runner] exited', code);
    sidecarProc = null;
  }});
}}

function killSidecar() {{
  isQuitting = true;
  if (sidecarProc && !sidecarProc.killed) {{
    try {{ sidecarProc.kill('SIGTERM'); }} catch {{}}
    setTimeout(() => {{
      try {{ if (sidecarProc && !sidecarProc.killed) sidecarProc.kill('SIGKILL'); }} catch {{}}
    }}, 800);
  }}
}}

async function createWindow() {{
  Menu.setApplicationMenu(null);
  sidecarPort = await findFreePort(18765);
  spawnSidecar(sidecarPort);
  await waitForHealth(sidecarPort, 15000);

  const paths = resolveAppPaths();
  mainWindow = new BrowserWindow({{
    width: 1180,
    height: 820,
    minWidth: 820,
    minHeight: 620,
    title: APP_META.app_name,
    icon: fs.existsSync(paths.iconPath) ? paths.iconPath : undefined,
    backgroundColor: '#f8fafc',
    autoHideMenuBar: true,
    webPreferences: {{
      sandbox: false,
      contextIsolation: true,
      webSecurity: false,
    }},
  }});

  mainWindow.webContents.setWindowOpenHandler(({{ url }}) => {{
    if (url.startsWith('http://') || url.startsWith('https://')) shell.openExternal(url);
    return {{ action: 'deny' }};
  }});

  const search = `?api=${{encodeURIComponent(`http://127.0.0.1:${{sidecarPort}}`)}}&wf=${{encodeURIComponent(APP_META.default_workflow_id)}}&app=${{encodeURIComponent(APP_META.app_name)}}`;
  mainWindow.loadFile(paths.rendererHtml, {{ search, hash: '/runner' }});
  mainWindow.on('closed', () => {{ mainWindow = null; }});
}}

app.whenReady().then(createWindow);
app.on('window-all-closed', () => {{ killSidecar(); app.quit(); }});
app.on('will-quit', killSidecar);
process.on('SIGINT', () => {{ killSidecar(); process.exit(0); }});
process.on('SIGTERM', () => {{ killSidecar(); process.exit(0); }});
"""


def _write_bundle_and_app_dir(
    target_app_dir: Path,
    workflow_id: str,
    app_name: str,
    app_description: str,
    include_memorybases: bool = True,
) -> Dict[str, Any]:
    closure = collect_workflow_closure(workflow_id)
    wf = closure["workflow"]
    clean_name = (app_name or wf.get("name") or "SAM Automation").strip()
    clean_desc = (app_description or wf.get("description") or "").strip()
    slug = _slugify(clean_name)

    sam_os_root = Path(__file__).resolve().parents[2]
    backend_src = sam_os_root / "backend"
    renderer_src = sam_os_root / "out" / "renderer"
    if not (renderer_src / "index.html").exists():
        raise RuntimeError(
            "Renderer build output not found at sam-os/out/renderer. Run 'npm run build' in sam-os first."
        )

    target_app_dir.mkdir(parents=True, exist_ok=True)

    # 1. Copy compiled frontend renderer
    _copy_clean_tree(renderer_src, target_app_dir / "renderer")

    # 2. Copy bundled SamTools Chrome extension + logo icon
    ext_src = get_samtools_extension_dir()
    if ext_src.exists():
        _copy_clean_tree(ext_src, target_app_dir / "samtools-extension")
    icon_src = sam_os_root / "resources" / "icon.png"
    if not icon_src.exists():
        icon_src = sam_os_root / "src" / "renderer" / "src" / "assets" / "sam-logo.png"
    if icon_src.exists():
        shutil.copy2(icon_src, target_app_dir / "icon.png")

    # 3. Copy lightweight backend runtime modules
    backend_dst = target_app_dir / "backend"
    backend_dst.mkdir(parents=True, exist_ok=True)
    for rel_src, rel_dst in BACKEND_FILES_TO_COPY:
        s = backend_src / rel_src
        d = backend_dst / rel_dst
        if s.exists():
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)

    # Copy automations package WITHOUT heavy app_exporter recursion or pycache
    aut_dst = backend_dst / "automations"
    _copy_clean_tree(backend_src / "automations", aut_dst)

    # 4. Write stripped bundle/ directory (workflow JSON, child workflows, used custom nodes & tools, auth schemas)
    bundle_dst = target_app_dir / "bundle"
    (bundle_dst / "workflows").mkdir(parents=True, exist_ok=True)
    (bundle_dst / "workflows" / f"{wf['id']}.json").write_text(
        json.dumps(wf, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    if closure["child_workflows"]:
        cw_dir = bundle_dst / "child_workflows"
        cw_dir.mkdir(parents=True, exist_ok=True)
        for cwf in closure["child_workflows"]:
            (cw_dir / f"{cwf['id']}.json").write_text(
                json.dumps(cwf, indent=2, ensure_ascii=False), encoding="utf-8"
            )
    if closure["custom_nodes"]:
        nodes_dir = bundle_dst / "nodes"
        nodes_dir.mkdir(parents=True, exist_ok=True)
        for cn in closure["custom_nodes"]:
            (nodes_dir / cn["file_name"]).write_text(cn["code"], encoding="utf-8")
    if closure["custom_tools"]:
        tools_dir = bundle_dst / "tools"
        tools_dir.mkdir(parents=True, exist_ok=True)
        for ct in closure["custom_tools"]:
            (tools_dir / ct["file_name"]).write_text(ct["code"], encoding="utf-8")
    if include_memorybases and closure["memorybase_ids"]:
        mb_src_root = get_automations_dir() / "memorybases"
        mb_dst_root = bundle_dst / "memorybases"
        for mb_id in closure["memorybase_ids"]:
            src_mb = mb_src_root / mb_id
            if src_mb.exists():
                _copy_clean_tree(src_mb, mb_dst_root / mb_id)

    if closure["required_auth_profiles"]:
        profiles_dict = {
            p["id"]: {
                **p,
                "token": "",
                "cookies": "",
                "updated_at": time.time(),
            }
            for p in closure["required_auth_profiles"]
            if p.get("id")
        }
        (bundle_dst / "auth_vault_template.json").write_text(
            json.dumps({"profiles": profiles_dict}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    app_manifest = {
        "app_slug": slug,
        "app_name": clean_name,
        "app_description": clean_desc,
        "default_workflow_id": wf["id"],
        "uses_samtools": bool(closure["uses_samtools"]),
        "required_auth_profiles": closure["required_auth_profiles"],
        "exported_at": time.time(),
    }
    (bundle_dst / "app-manifest.json").write_text(
        json.dumps(app_manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # 5. Write Electron package.json & zero-dep main.js
    pkg = {
        "name": slug,
        "productName": clean_name,
        "version": "1.0.0",
        "description": clean_desc or f"SAM Standalone Automation App for {wf['name']}",
        "main": "main.js",
    }
    (target_app_dir / "package.json").write_text(json.dumps(pkg, indent=2), encoding="utf-8")
    (target_app_dir / "main.js").write_text(
        _generate_runner_main_js(slug, clean_name, wf["id"]), encoding="utf-8"
    )

    return {"slug": slug, "app_name": clean_name, "app_description": clean_desc, "manifest": app_manifest}


def _copy_slim_python_runtime(python_dst: Path) -> None:
    """Copy self-contained CPython 3.11 interpreter + slim verified automation site-packages (no torch/transformers)."""
    base_py = Path(sys.base_prefix).resolve()
    _copy_clean_tree(base_py, python_dst)

    sp_src = Path(sys.prefix).resolve() / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    if not sp_src.is_dir():
        return
    sp_dst = python_dst / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    sp_dst.mkdir(parents=True, exist_ok=True)

    lower_prefixes = tuple(p.lower() for p in SLIM_SITE_PACKAGE_PREFIXES)
    for item in sp_src.iterdir():
        nm = item.name.lower()
        # Match module folder/file or matching .dist-info metadata
        stem = nm.split("-")[0].replace("-", "_") if ".dist-info" in nm else nm.split(".")[0]
        if any(stem == p or stem.startswith(p + "_") or nm.startswith(p) for p in lower_prefixes):
            if "torch" in nm or "chromadb" in nm or "transformers" in nm or "onnxruntime" in nm:
                continue
            dst_item = sp_dst / item.name
            try:
                if item.is_dir():
                    _copy_clean_tree(item, dst_item)
                else:
                    shutil.copy2(item, dst_item)
            except Exception:
                pass


def build_deb_installer(
    workflow_id: str,
    app_name: str = "",
    app_description: str = "",
    include_memorybases: bool = True,
) -> Dict[str, Any]:
    dpkg_deb = shutil.which("dpkg-deb")
    if not dpkg_deb:
        raise RuntimeError("dpkg-deb is not installed on this Linux system.")

    sam_os_root = Path(__file__).resolve().parents[2]
    electron_dist = sam_os_root / "node_modules" / "electron" / "dist"
    if not (electron_dist / "electron").exists():
        raise RuntimeError(f"Electron runtime binary not found at {electron_dist}.")

    exports_dir = get_exports_dir()
    stage_root = exports_dir / f".stage_deb_{int(time.time())}"
    if stage_root.exists():
        shutil.rmtree(stage_root, ignore_errors=True)

    try:
        tmp_probe_slug = _slugify(app_name or workflow_id)
        install_base = stage_root / "opt" / "sam-apps" / tmp_probe_slug
        meta = _write_bundle_and_app_dir(
            install_base / "app",
            workflow_id=workflow_id,
            app_name=app_name,
            app_description=app_description,
            include_memorybases=include_memorybases,
        )
        slug = meta["slug"]
        clean_name = meta["app_name"]

        if slug != tmp_probe_slug:
            real_base = stage_root / "opt" / "sam-apps" / slug
            real_base.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(install_base), str(real_base))
            install_base = real_base

        # 1. Copy Electron runtime
        electron_dst = install_base / "electron"
        shutil.copytree(electron_dist, electron_dst, symlinks=True)
        electron_bin = electron_dst / "electron"
        if electron_bin.exists():
            os.chmod(electron_bin, 0o755)
        sandbox_bin = electron_dst / "chrome-sandbox"
        if sandbox_bin.exists():
            os.chmod(sandbox_bin, 0o4755)

        # 2. Copy self-contained Python + slim automation libs
        _copy_slim_python_runtime(install_base / "python")
        for py_exe in (install_base / "python" / "bin").glob("python*"):
            try:
                os.chmod(py_exe, 0o755)
            except Exception:
                pass

        # 3. Create /usr/local/bin/<slug> launcher
        bin_dir = stage_root / "usr" / "local" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        launcher_path = bin_dir / slug
        launcher_path.write_text(
            f"""#!/bin/sh
unset ELECTRON_RUN_AS_NODE
exec /opt/sam-apps/{slug}/electron/electron /opt/sam-apps/{slug}/app --no-sandbox --disable-gpu --disable-dev-shm-usage "$@"
""",
            encoding="utf-8",
        )
        os.chmod(launcher_path, 0o755)

        # 4. Desktop menu entry + icon
        pix_dir = stage_root / "usr" / "share" / "pixmaps"
        pix_dir.mkdir(parents=True, exist_ok=True)
        icon_file = install_base / "app" / "icon.png"
        if icon_file.exists():
            shutil.copy2(icon_file, pix_dir / f"{slug}.png")

        desk_dir = stage_root / "usr" / "share" / "applications"
        desk_dir.mkdir(parents=True, exist_ok=True)
        (desk_dir / f"{slug}.desktop").write_text(
            f"""[Desktop Entry]
Name={clean_name}
Comment={meta['app_description'] or 'SAM Automation Standalone Desktop App'}
Exec=/usr/local/bin/{slug}
Icon={slug}
Terminal=false
Type=Application
Categories=Utility;Office;
""",
            encoding="utf-8",
        )

        # 5. DEBIAN metadata
        deb_meta_dir = stage_root / "DEBIAN"
        deb_meta_dir.mkdir(parents=True, exist_ok=True)
        safe_desc = (meta["app_description"] or f"Standalone SAM Automation App for {clean_name}").replace("\n", " ")[:180]
        (deb_meta_dir / "control").write_text(
            f"""Package: {slug}
Version: 1.0.0
Section: utils
Priority: optional
Architecture: amd64
Maintainer: SAM OS App Builder <sam@localhost>
Description: {clean_name} - {safe_desc}
""",
            encoding="utf-8",
        )

        deb_out = exports_dir / f"{slug}_1.0.0_amd64.deb"
        proc = subprocess.run(
            [dpkg_deb, "-Zgzip", "-z1", "--build", "--root-owner-group", str(stage_root), str(deb_out)],
            capture_output=True,
            text=True,
            timeout=240,
        )
        if proc.returncode != 0 or not deb_out.exists():
            raise RuntimeError(f"dpkg-deb failed: {proc.stderr or proc.stdout}")

        size_mb = round(deb_out.stat().st_size / (1024 * 1024), 2)
        return {
            "status": "ok",
            "target_format": "deb",
            "artifact_path": str(deb_out),
            "file_name": deb_out.name,
            "size_mb": size_mb,
            "app_slug": slug,
            "app_name": clean_name,
            "install_command": f"sudo dpkg -i {deb_out}",
            "manifest": meta["manifest"],
        }
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


def build_windows_exe_package(
    workflow_id: str,
    app_name: str = "",
    app_description: str = "",
    include_memorybases: bool = True,
) -> Dict[str, Any]:
    exports_dir = get_exports_dir()
    meta_probe = _slugify(app_name or workflow_id)
    proj_dir = exports_dir / f"{meta_probe}-win-project"
    if proj_dir.exists():
        shutil.rmtree(proj_dir, ignore_errors=True)

    meta = _write_bundle_and_app_dir(
        proj_dir / "app",
        workflow_id=workflow_id,
        app_name=app_name,
        app_description=app_description,
        include_memorybases=include_memorybases,
    )
    slug = meta["slug"]
    clean_name = meta["app_name"]
    if slug != meta_probe:
        final_proj = exports_dir / f"{slug}-win-project"
        if final_proj.exists():
            shutil.rmtree(final_proj, ignore_errors=True)
        shutil.move(str(proj_dir), str(final_proj))
        proj_dir = final_proj

    # Move app files to project root for standard electron-builder layout
    app_sub = proj_dir / "app"
    for item in list(app_sub.iterdir()):
        shutil.move(str(item), str(proj_dir / item.name))
    app_sub.rmdir()

    # Slim requirements.txt for Windows bundled python / build-exe.bat
    (proj_dir / "requirements.txt").write_text(
        "\n".join([
            "fastapi>=0.115.0",
            "uvicorn>=0.30.0",
            "pydantic>=2.7.0",
            "httpx>=0.27.0",
            "sse-starlette>=2.1.0",
            "websockets>=12.0",
            "openpyxl>=3.1.0",
            "openai>=1.30.0",
            "google-genai>=1.0.0",
            "python-multipart>=0.0.9",
            "pyyaml>=6.0",
            "pillow>=10.0.0",
        ]) + "\n",
        encoding="utf-8",
    )

    builder_pkg = {
        "name": slug,
        "productName": clean_name,
        "version": "1.0.0",
        "description": meta["app_description"] or f"Standalone SAM Automation App for {clean_name}",
        "main": "main.js",
        "scripts": {"dist:win": "electron-builder --win nsis"},
        "devDependencies": {"electron": "^33.2.0", "electron-builder": "^25.1.8"},
        "build": {
            "appId": f"com.samos.{slug.replace('-', '.')}",
            "productName": clean_name,
            "directories": {"output": "dist"},
            "files": ["main.js", "package.json", "renderer/**/*", "backend/**/*", "bundle/**/*", "samtools-extension/**/*", "icon.png"],
            "win": {"target": ["nsis"], "icon": "icon.png"},
            "nsis": {"oneClick": False, "allowToChangeInstallationDirectory": True},
        },
    }
    (proj_dir / "package.json").write_text(json.dumps(builder_pkg, indent=2), encoding="utf-8")
    (proj_dir / "build-exe.bat").write_text(
        """@echo off
echo [1/3] Setting up bundled Python environment...
python -m venv python-win
call python-win\\Scripts\\activate.bat
pip install -r requirements.txt
echo [2/3] Installing Electron Builder...
call npm install
echo [3/3] Building Windows NSIS .exe installer...
call npx electron-builder --win nsis
echo Done! Installer created in dist\\
pause
""",
        encoding="utf-8",
    )

    makensis = shutil.which("makensis")
    eb = shutil.which("electron-builder")
    if makensis and eb:
        proc = subprocess.run([eb, "--win", "nsis"], cwd=str(proj_dir), capture_output=True, text=True, timeout=300)
        exes = list((proj_dir / "dist").glob("*.exe")) if (proj_dir / "dist").exists() else []
        if proc.returncode == 0 and exes:
            out_exe = exports_dir / exes[0].name
            shutil.copy2(exes[0], out_exe)
            return {
                "status": "ok",
                "target_format": "exe",
                "artifact_path": str(out_exe),
                "file_name": out_exe.name,
                "size_mb": round(out_exe.stat().st_size / (1024 * 1024), 2),
                "app_slug": slug,
                "app_name": clean_name,
                "project_dir": str(proj_dir),
                "manifest": meta["manifest"],
            }

    return {
        "status": "project_ready",
        "target_format": "exe",
        "artifact_path": str(proj_dir),
        "file_name": proj_dir.name,
        "app_slug": slug,
        "app_name": clean_name,
        "manifest": meta["manifest"],
        "message": (
            f"Exported complete Windows Electron + SamTools project to {proj_dir}. "
            "NSIS (makensis) + Windows Electron binary are required to compile the final .exe installer: "
            "run build-exe.bat on Windows or install nsis + electron-builder."
        ),
    }


def export_standalone_app(
    workflow_id: str,
    target_format: str = "deb",
    app_name: str = "",
    app_description: str = "",
    include_memorybases: bool = True,
) -> Dict[str, Any]:
    fmt = (target_format or "deb").lower().strip().lstrip(".")
    if fmt in ("deb", "linux", "ubuntu"):
        return build_deb_installer(
            workflow_id=workflow_id,
            app_name=app_name,
            app_description=app_description,
            include_memorybases=include_memorybases,
        )
    if fmt in ("exe", "win", "windows"):
        return build_windows_exe_package(
            workflow_id=workflow_id,
            app_name=app_name,
            app_description=app_description,
            include_memorybases=include_memorybases,
        )
    raise ValueError(f"Unsupported target_format '{target_format}'. Use 'deb' or 'exe'.")


def list_exported_artifacts() -> List[Dict[str, Any]]:
    root = get_exports_dir()
    out: List[Dict[str, Any]] = []
    for p in sorted(root.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.name.startswith("."):
            continue
        is_dir = p.is_dir()
        sz = sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if is_dir else p.stat().st_size
        out.append({
            "name": p.name,
            "path": str(p),
            "is_dir": is_dir,
            "size_mb": round(sz / (1024 * 1024), 2),
            "modified_at": p.stat().st_mtime,
        })
    return out
