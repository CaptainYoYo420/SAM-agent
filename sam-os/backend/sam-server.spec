# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir specification for SAM 9.1 FastAPI Sidecar."""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

block_cipher = None

BACKEND_DIR = Path(SPECPATH).resolve()

INTERNAL_PACKAGES = [
    "agents",
    "automation",
    "automations",
    "channels",
    "connectors",
    "core",
    "memory",
    "skills",
    "subagents",
    "workers",
]

THIRD_PARTY_SUBMODULE_PACKAGES = [
    "uvicorn",
    "fastapi",
    "starlette",
    "sse_starlette",
    "anyio",
    "pydantic",
    "pydantic_core",
    "chromadb",
    "google.genai",
    "openai",
    "langchain_google_genai",
    "langchain_openai",
    "toon_format",
    "ddgs",
    "openpyxl",
    "huggingface_hub",
]

DATA_PACKAGES = [
    "chromadb",
    "toon_format",
    "ddgs",
    "certifi",
    "browser_use",
    "huggingface_hub",
]

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "anyio._backends._asyncio",
    "chromadb.telemetry.product.posthog",
    "sqlite3",
    "ctypes",
    "mss",
    "pyperclip",
    "PIL",
    "requests",
    "aiohttp",
    "websockets",
    "bs4",
    "lxml",
    "pypdf",
    "fitz",
    "pymupdf",
    "docx",
    "pptx",
    "psutil",
    "networkx",
    "scipy",
    "playwright",
]

for pkg in INTERNAL_PACKAGES:
    if (BACKEND_DIR / pkg).is_dir():
        try:
            hiddenimports.extend(collect_submodules(pkg))
        except Exception:
            pass

for pkg in THIRD_PARTY_SUBMODULE_PACKAGES:
    if importlib.util.find_spec(pkg.split(".")[0]) is not None:
        try:
            hiddenimports.extend(collect_submodules(pkg))
        except Exception:
            pass

datas = []
binaries = []

# Bundle raw built-in automation node & tool .py files so AddonRegistry.ensure_seeded()
# populates every built-in tool on fresh installs (Linux, Windows, macOS).
for rel_dir in ("automations/builtin_nodes", "automations/builtin_tools"):
    src_dir = BACKEND_DIR / rel_dir
    if src_dir.is_dir():
        for py_file in sorted(src_dir.glob("*.py")):
            datas.append((str(py_file), rel_dir))

for pkg in DATA_PACKAGES:
    if importlib.util.find_spec(pkg.split(".")[0]) is not None:
        try:
            datas.extend(collect_data_files(pkg))
        except Exception:
            pass

# Walk implicit namespace packages (subdirs without __init__.py) in chromadb & browser_use
for ns_pkg in ("chromadb", "browser_use"):
    if importlib.util.find_spec(ns_pkg) is not None:
        try:
            mod = importlib.import_module(ns_pkg)
            root = Path(mod.__file__).parent
            for py_file in root.rglob("*.py"):
                rel = py_file.relative_to(root)
                parts = list(rel.parts)
                if "__pycache__" in parts or "test" in parts or "tests" in parts:
                    continue
                mod_parts = parts[:-1] if py_file.name == "__init__.py" else parts[:-1] + [py_file.stem]
                if mod_parts:
                    hiddenimports.append(f"{ns_pkg}.{'.'.join(mod_parts)}")
        except Exception:
            pass

for all_pkg in ("chromadb", "chromadb_rust_bindings", "onnxruntime", "huggingface_hub", "pymupdf"):
    if importlib.util.find_spec(all_pkg) is not None:
        try:
            d, b, h = collect_all(all_pkg)
            datas.extend(d)
            binaries.extend(b)
            hiddenimports.extend(h)
        except Exception:
            pass

a = Analysis(
    [str(BACKEND_DIR / "server.py")],
    pathex=[str(BACKEND_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter.test",
        "unittest",
        "pytest",
        "IPython",
        "jupyter",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="sam-server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="sam-server",
)
