from __future__ import annotations

import asyncio
import gc
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("core.local_gguf")

CURATED_CATALOG: List[Dict[str, Any]] = [
    # --- Decision Node Specialized Models (Compact, Fast Classification / Routing) ---
    {
        "id": "decision_qwen25_0_5b",
        "model_type": "decision",
        "label": "Qwen 2.5 0.5B Instruct (Ultra-Fast Decision)",
        "repo_id": "Qwen/Qwen2.5-0.5B-Instruct-GGUF",
        "filename": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "quant": "Q4_K_M",
        "approx_size_gb": 0.49,
        "recommended_for": "CPU & GPU · Instant workflow branch routing",
    },
    {
        "id": "decision_qwen25_1_5b",
        "model_type": "decision",
        "label": "Qwen 2.5 1.5B Instruct (Balanced Decision)",
        "repo_id": "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "quant": "Q4_K_M",
        "approx_size_gb": 1.12,
        "recommended_for": "CPU 11GB & RTX 4050 · Accurate SOP / email routing",
    },
    {
        "id": "decision_smollm2_1_7b",
        "model_type": "decision",
        "label": "SmolLM2 1.7B Instruct (Compact Decision)",
        "repo_id": "bartowski/SmolLM2-1.7B-Instruct-GGUF",
        "filename": "SmolLM2-1.7B-Instruct-Q4_K_M.gguf",
        "quant": "Q4_K_M",
        "approx_size_gb": 1.06,
        "recommended_for": "CPU & GPU · Clean binary & multi-branch rules",
    },
    {
        "id": "decision_qwen25_3b",
        "model_type": "decision",
        "label": "Qwen 2.5 3B Instruct (Deep Context Decision)",
        "repo_id": "Qwen/Qwen2.5-3B-Instruct-GGUF",
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "quant": "Q4_K_M",
        "approx_size_gb": 2.10,
        "recommended_for": "RTX 4050 (6GB VRAM) · Complex policy & reference routing",
    },
    # --- General LLM Models (SAM Chat, AI_Scrap, AI_Mind) ---
    {
        "id": "llm_qwen25_1_5b",
        "model_type": "llm",
        "label": "Qwen 2.5 1.5B Instruct (CPU-Friendly LLM)",
        "repo_id": "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "quant": "Q4_K_M",
        "approx_size_gb": 1.12,
        "recommended_for": "CPU 11GB RAM · Fast AI_Scrap & simple chat",
    },
    {
        "id": "llm_qwen25_3b",
        "model_type": "llm",
        "label": "Qwen 2.5 3B Instruct (Balanced Local LLM)",
        "repo_id": "Qwen/Qwen2.5-3B-Instruct-GGUF",
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "quant": "Q4_K_M",
        "approx_size_gb": 2.10,
        "recommended_for": "CPU or RTX 4050 · Reliable JSON scraping & chat",
    },
    {
        "id": "llm_qwen25_7b",
        "model_type": "llm",
        "label": "Qwen 2.5 7B Instruct (RTX 4050 6GB Sweet Spot)",
        "repo_id": "bartowski/Qwen2.5-7B-Instruct-GGUF",
        "filename": "Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        "quant": "Q4_K_M",
        "approx_size_gb": 4.68,
        "recommended_for": "RTX 4050 6GB VRAM · Best all-round Chat, AI_Scrap & AI_Mind",
    },
    {
        "id": "llm_qwen25_coder_7b",
        "model_type": "llm",
        "label": "Qwen 2.5 Coder 7B Instruct (Code & Tool LLM)",
        "repo_id": "bartowski/Qwen2.5-Coder-7B-Instruct-GGUF",
        "filename": "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
        "quant": "Q4_K_M",
        "approx_size_gb": 4.68,
        "recommended_for": "RTX 4050 6GB VRAM · Strong structured JSON & tool calls",
    },
    {
        "id": "llm_llama31_8b",
        "model_type": "llm",
        "label": "Llama 3.1 8B Instruct (RTX 4050 Q4_K_S)",
        "repo_id": "bartowski/Meta-Llama-3.1-8B-Instruct-GGUF",
        "filename": "Meta-Llama-3.1-8B-Instruct-Q4_K_S.gguf",
        "quant": "Q4_K_S",
        "approx_size_gb": 4.69,
        "recommended_for": "RTX 4050 6GB VRAM · Strong general reasoning",
    },
    # --- Entity Extractor Models (GLiNER PyTorch / Zero-Shot AI_Scrap) ---
    {
        "id": "extractor_modern_gliner_bi_large",
        "model_type": "extractor",
        "engine": "gliner",
        "label": "Modern-GLiNER Bi-Large v1.0 (Zero-Shot Extractor)",
        "repo_id": "knowledgator/modern-gliner-bi-large-v1.0",
        "filename": "pytorch_model.bin",
        "quant": "GLiNER",
        "approx_size_gb": 2.02,
        "recommended_for": "CPU 11GB & RTX 4050 · Ultra-fast zero-hallucination AI_Scrap extraction",
    },
    {
        "id": "extractor_gliner_medium_v21",
        "model_type": "extractor",
        "engine": "gliner",
        "label": "GLiNER Medium v2.1 (Compact Fast Extractor)",
        "repo_id": "urchade/gliner_medium-v2.1",
        "filename": "pytorch_model.bin",
        "quant": "GLiNER",
        "approx_size_gb": 0.78,
        "recommended_for": "CPU & Low RAM · Sub-second entity extraction",
    },
    {
        "id": "extractor_gliner_large_v21",
        "model_type": "extractor",
        "engine": "gliner",
        "label": "GLiNER Large v2.1 (High-Accuracy Extractor)",
        "repo_id": "urchade/gliner_large-v2.1",
        "filename": "pytorch_model.bin",
        "quant": "GLiNER",
        "approx_size_gb": 1.75,
        "recommended_for": "CPU 11GB & RTX 4050 · Multi-field NER scraping",
    },
    {
        "id": "extractor_gliner_multitask_large",
        "model_type": "extractor",
        "engine": "gliner",
        "label": "GLiNER Multitask Large v0.5",
        "repo_id": "knowledgator/gliner-multitask-large-v0.5",
        "filename": "pytorch_model.bin",
        "quant": "GLiNER",
        "approx_size_gb": 1.75,
        "recommended_for": "CPU & GPU · Structured entities + relation labels",
    },
]

_DEFAULT_RUNTIME_CONFIG: Dict[str, Any] = {
    "executionMode": "auto",  # "auto" | "gpu" | "cpu"
    "gpuLayers": -1,  # -1 = offload all layers when CUDA active
    "contextSize": 4096,
    "kvCacheType": "q8_0",  # "q8_0" | "q4_0" | "f16"
    "flashAttn": True,
    "threads": 0,  # 0 = auto
    "hfToken": "",
    "defaultDecisionModelId": "",
    "defaultLlmModelId": "",
    "defaultExtractorModelId": "",
    "multiModelEnabled": False,
    "maxLoadedModels": 3,
}


def _get_sam_home() -> Path:
    try:
        from core.platform_utils import get_sam_app_home
        return get_sam_app_home() or Path.home()
    except Exception:
        custom = os.environ.get("SAM_APP_HOME")
        if custom:
            return Path(custom).expanduser()
        return Path.home()


def get_local_models_root() -> Path:
    try:
        from core.platform_utils import get_sam_home_dir
        root = get_sam_home_dir() / "local_models"
    except Exception:
        root = _get_sam_home() / ".sam" / "local_models"
    root.mkdir(parents=True, exist_ok=True)
    (root / "files").mkdir(parents=True, exist_ok=True)
    return root


def _get_config_path() -> Path:
    try:
        from core.platform_utils import get_sam_config_path
        return get_sam_config_path()
    except Exception:
        return _get_sam_home() / ".sam-config.json"


def _infer_quant_from_name(name: str) -> str:
    m = re.search(r"(IQ\d_[A-Z0-9]+|Q\d+_[A-Z0-9_]+|F16|F32|BF16)", name, re.IGNORECASE)
    return m.group(1).upper() if m else "GGUF"


def _slug_model_id(repo_id: str, filename: str, model_type: str) -> str:
    base = f"{model_type}_{repo_id}_{Path(filename).stem}".lower()
    cleaned = re.sub(r"[^a-z0-9._-]+", "_", base).strip("_")
    return cleaned[:96] or f"model_{uuid.uuid4().hex[:8]}"


class LocalGGUFEngine:
    """
    Embedded llama.cpp (llama-cpp-python / GGUF) model manager & runtime engine.

    Supports two clean model pools:
    - 'decision': compact fast GGUFs for Samscript Decision nodes
    - 'llm': chat/extraction/agent GGUFs for SAM Chat, AI_Scrap, and AI_Mind

    Portable across laptops: auto-detects NVIDIA CUDA + offload support at runtime
    so switching from CPU to an RTX 4050 laptop automatically runs on GPU.
    """

    _instance: Optional["LocalGGUFEngine"] = None
    _singleton_lock = threading.Lock()

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._infer_lock = threading.Lock()
        self._loaded_gguf_pool: Dict[str, Dict[str, Any]] = {}
        self._loaded_gliner_pool: Dict[str, Dict[str, Any]] = {}
        self._loaded_model_id: str = ""
        self._loaded_llm: Any = None
        self._loaded_backend: str = ""  # "cuda" | "cpu"
        self._loaded_gpu_layers: int = 0
        self._loaded_ctx: int = 0
        self._loaded_gliner_id: str = ""
        self._loaded_gliner_model: Any = None
        self._loaded_gliner_device: str = ""
        self._load_error: Optional[str] = None
        self._downloads: Dict[str, Dict[str, Any]] = {}
        self._download_cancels: Dict[str, threading.Event] = {}
        self._last_root: str = str(get_local_models_root())

    @classmethod
    def get_instance(cls) -> "LocalGGUFEngine":
        with cls._singleton_lock:
            curr_root = str(get_local_models_root())
            if cls._instance is None or cls._instance._last_root != curr_root:
                cls._instance = cls()
            return cls._instance

    # ------------------------------------------------------------------
    # Settings & Registry Persistence
    # ------------------------------------------------------------------
    def _registry_path(self) -> Path:
        return get_local_models_root() / "registry.json"

    def _read_registry(self) -> List[Dict[str, Any]]:
        p = self._registry_path()
        if not p.exists():
            return []
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list):
                valid: List[Dict[str, Any]] = []
                for item in data:
                    if isinstance(item, dict) and item.get("id") and item.get("file_path"):
                        fp = Path(str(item["file_path"]))
                        if item.get("model_type") == "extractor" or item.get("engine") == "gliner":
                            item["exists"] = fp.is_dir() and any(fp.iterdir()) if fp.exists() else False
                        else:
                            item["exists"] = fp.is_file()
                            if fp.is_file():
                                item["size_bytes"] = fp.stat().st_size
                        valid.append(item)
                return valid
        except Exception as e:
            logger.warning(f"Failed reading local models registry: {e}")
        return []

    def _write_registry(self, items: List[Dict[str, Any]]) -> None:
        clean = [{k: v for k, v in item.items() if k != "exists"} for item in items]
        self._registry_path().write_text(json.dumps(clean, indent=2), encoding="utf-8")

    def list_models(self, model_type: Optional[str] = None) -> List[Dict[str, Any]]:
        items = self._read_registry()
        if model_type in ("decision", "llm", "extractor"):
            items = [m for m in items if m.get("model_type") == model_type]
        return items

    def get_model_entry(self, model_ref: str) -> Optional[Dict[str, Any]]:
        ref = str(model_ref or "").strip()
        if not ref:
            return None
        for m in self._read_registry():
            if m.get("id") == ref or m.get("filename") == ref or m.get("file_path") == ref:
                return m
        # Match direct filesystem .gguf path too
        p = Path(ref).expanduser()
        if p.is_file() and p.suffix.lower() == ".gguf":
            return {
                "id": p.stem,
                "label": p.stem,
                "filename": p.name,
                "file_path": str(p),
                "model_type": "llm",
                "quant": _infer_quant_from_name(p.name),
                "size_bytes": p.stat().st_size,
                "exists": True,
            }
        return None

    def get_runtime_config(self) -> Dict[str, Any]:
        cfg = dict(_DEFAULT_RUNTIME_CONFIG)
        cfg_file = _get_config_path()
        if cfg_file.exists():
            try:
                raw = json.loads(cfg_file.read_text(encoding="utf-8"))
                lmc = raw.get("localModelConfig")
                if isinstance(lmc, dict):
                    for k in _DEFAULT_RUNTIME_CONFIG:
                        if k in lmc and lmc[k] is not None:
                            cfg[k] = lmc[k]
            except Exception:
                pass
        if str(cfg.get("executionMode", "auto")).lower() not in ("auto", "gpu", "cpu"):
            cfg["executionMode"] = "auto"
        cfg["gpuLayers"] = int(cfg.get("gpuLayers", -1))
        cfg["contextSize"] = max(512, min(32768, int(cfg.get("contextSize", 4096))))
        kv = str(cfg.get("kvCacheType", "q8_0")).lower()
        cfg["kvCacheType"] = kv if kv in ("q8_0", "q4_0", "f16") else "q8_0"
        cfg["flashAttn"] = bool(cfg.get("flashAttn", True))
        cfg["threads"] = max(0, int(cfg.get("threads", 0)))
        cfg["hfToken"] = str(cfg.get("hfToken") or "").strip()
        cfg["defaultDecisionModelId"] = str(cfg.get("defaultDecisionModelId") or "").strip()
        cfg["defaultLlmModelId"] = str(cfg.get("defaultLlmModelId") or "").strip()
        cfg["defaultExtractorModelId"] = str(cfg.get("defaultExtractorModelId") or "").strip()
        cfg["multiModelEnabled"] = bool(cfg.get("multiModelEnabled", False))
        cfg["maxLoadedModels"] = max(1, min(8, int(cfg.get("maxLoadedModels", 3))))
        return cfg

    def update_runtime_config(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        cfg_file = _get_config_path()
        cur: Dict[str, Any] = {}
        if cfg_file.exists():
            try:
                cur = json.loads(cfg_file.read_text(encoding="utf-8"))
                if not isinstance(cur, dict):
                    cur = {}
            except Exception:
                cur = {}
        lmc = cur.get("localModelConfig") if isinstance(cur.get("localModelConfig"), dict) else {}
        merged = {**self.get_runtime_config(), **lmc}
        for k, v in (patch or {}).items():
            if k in _DEFAULT_RUNTIME_CONFIG and v is not None:
                merged[k] = v
        cur["localModelConfig"] = merged
        cfg_file.write_text(json.dumps(cur, indent=2), encoding="utf-8")

        # Reload active model cleanly if hardware execution parameters changed while loaded
        runtime_keys = {"executionMode", "gpuLayers", "contextSize", "kvCacheType", "flashAttn", "threads"}
        if any(k in (patch or {}) for k in runtime_keys) and self._loaded_llm is not None:
            self.unload_model()
        return self.get_runtime_config()

    # ------------------------------------------------------------------
    # Hardware & NVIDIA CUDA Auto-Detection
    # ------------------------------------------------------------------
    @staticmethod
    def _detect_system_ram_gb() -> Tuple[float, float]:
        try:
            import psutil
            vm = psutil.virtual_memory()
            return round(vm.total / (1024 ** 3), 2), round(vm.available / (1024 ** 3), 2)
        except Exception:
            pass
        if sys.platform == "win32":
            try:
                import ctypes

                class _MEMORYSTATUSEX(ctypes.Structure):
                    _fields_ = [
                        ("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                    ]

                stat = _MEMORYSTATUSEX()
                stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                    return round(stat.ullTotalPhys / (1024 ** 3), 2), round(stat.ullAvailPhys / (1024 ** 3), 2)
            except Exception:
                pass
        try:
            meminfo = Path("/proc/meminfo")
            if meminfo.exists():
                txt = meminfo.read_text(encoding="utf-8")
                m_tot = re.search(r"MemTotal:\s+(\d+)\s+kB", txt)
                m_avail = re.search(r"MemAvailable:\s+(\d+)\s+kB", txt)
                tot_gb = round(int(m_tot.group(1)) / (1024 * 1024), 2) if m_tot else 0.0
                av_gb = round(int(m_avail.group(1)) / (1024 * 1024), 2) if m_avail else 0.0
                return tot_gb, av_gb
        except Exception:
            pass
        return 0.0, 0.0

    def detect_hardware(self) -> Dict[str, Any]:
        from core.llama_runtime import detect_nvidia_gpus, get_installed_native_runtime

        cpu_cores = int(os.cpu_count() or 4)
        ram_total_gb, ram_avail_gb = self._detect_system_ram_gb()

        nv_info = detect_nvidia_gpus()
        gpus: List[Dict[str, Any]] = list(nv_info.get("gpus") or [])
        driver_cuda_ver = str(nv_info.get("cuda_version") or "")

        torch_cuda = False
        torch_cuda_ver = ""
        try:
            import torch
            torch_cuda = bool(torch.cuda.is_available())
            torch_cuda_ver = str(getattr(torch.version, "cuda", "") or "")
            if torch_cuda and not gpus:
                for i in range(torch.cuda.device_count()):
                    props = torch.cuda.get_device_properties(i)
                    gpus.append({
                        "name": props.name,
                        "vram_total_mb": int(props.total_memory // (1024 * 1024)),
                        "vram_free_mb": 0,
                        "driver_version": torch_cuda_ver,
                    })
        except Exception:
            pass

        native_cuda = get_installed_native_runtime("cuda")
        native_cpu = get_installed_native_runtime("cpu")

        py_llama_installed = False
        py_llama_version = ""
        py_llama_gpu_offload = False
        try:
            import llama_cpp
            py_llama_installed = True
            py_llama_version = str(getattr(llama_cpp, "__version__", "unknown"))
            fn_offload = getattr(llama_cpp, "llama_supports_gpu_offload", None)
            if callable(fn_offload):
                py_llama_gpu_offload = bool(fn_offload())
        except Exception:
            pass

        has_nvidia_gpu = len(gpus) > 0 or torch_cuda
        native_cuda_ready = bool(native_cuda and has_nvidia_gpu)
        llama_gpu_offload = bool(native_cuda_ready or py_llama_gpu_offload)
        llama_installed = bool(native_cuda or native_cpu or py_llama_installed)

        if native_cuda:
            engine_kind = "native_cuda"
            llama_version = f"llama.cpp {native_cuda.get('tag', 'native')} (CUDA {native_cuda.get('cuda_version') or driver_cuda_ver or ''})".strip()
        elif native_cpu:
            engine_kind = "native_cpu"
            llama_version = f"llama.cpp {native_cpu.get('tag', 'native')} (CPU)"
        elif py_llama_installed:
            engine_kind = "python_cuda" if py_llama_gpu_offload else "python_cpu"
            llama_version = f"py-{py_llama_version}"
        else:
            engine_kind = "none"
            llama_version = ""

        cuda_offload_ready = bool(has_nvidia_gpu and llama_gpu_offload)

        cfg = self.get_runtime_config()
        exec_mode = cfg["executionMode"]
        if exec_mode == "cpu":
            resolved_backend = "cpu"
        elif exec_mode == "gpu":
            resolved_backend = "cuda" if cuda_offload_ready else ("cuda_missing_engine" if has_nvidia_gpu else "cpu")
        else:
            resolved_backend = "cuda" if cuda_offload_ready else "cpu"

        return {
            "cpu_cores": cpu_cores,
            "ram_total_gb": ram_total_gb,
            "ram_available_gb": ram_avail_gb,
            "has_nvidia_gpu": has_nvidia_gpu,
            "gpus": gpus,
            "cuda_version": driver_cuda_ver or torch_cuda_ver,
            "torch_cuda_available": torch_cuda,
            "torch_cuda_version": torch_cuda_ver,
            "engine_kind": engine_kind,
            "native_cuda_installed": bool(native_cuda),
            "native_cpu_installed": bool(native_cpu),
            "native_server_path": str((native_cuda or native_cpu or {}).get("server_path") or ""),
            "llama_cpp_installed": llama_installed,
            "llama_cpp_version": llama_version,
            "llama_cpp_gpu_offload": llama_gpu_offload,
            "cuda_offload_ready": cuda_offload_ready,
            "needs_cuda_engine_build": bool(has_nvidia_gpu and not llama_gpu_offload),
            "resolved_backend": resolved_backend,
        }

    # ------------------------------------------------------------------
    # Hugging Face GGUF & GLiNER Inspection + Background Download
    # ------------------------------------------------------------------
    def inspect_hf_repo(
        self, repo_id: str, hf_token: Optional[str] = None, model_type: str = "llm"
    ) -> Dict[str, Any]:
        from huggingface_hub import HfApi

        clean_input = str(repo_id or "").strip()
        for prefix in ("https://huggingface.co/", "http://huggingface.co/"):
            if clean_input.lower().startswith(prefix):
                clean_input = clean_input[len(prefix):].strip("/")
                parts = clean_input.split("/")
                if len(parts) >= 2:
                    clean_input = f"{parts[0]}/{parts[1]}"
                break

        mtype = str(model_type or "llm").lower().strip()
        if not clean_input:
            raise ValueError(
                "Enter a Hugging Face repo ID or keywords (e.g. 'bartowski/Qwen2.5-7B-Instruct-GGUF' or 'modern-gliner')."
            )

        tok = (hf_token or self.get_runtime_config().get("hfToken") or "").strip() or None
        api = HfApi(token=tok)

        def _search_repos(query_text: str, hf_filter: str) -> List[Dict[str, Any]]:
            suggestions: List[Dict[str, Any]] = []
            try:
                hits = list(api.list_models(search=query_text, filter=hf_filter, sort="downloads", limit=8))
                for m in hits:
                    suggestions.append({
                        "id": str(m.id),
                        "downloads": int(getattr(m, "downloads", 0) or 0),
                        "likes": int(getattr(m, "likes", 0) or 0),
                        "pipeline_tag": str(getattr(m, "pipeline_tag", "") or ""),
                    })
            except Exception:
                pass
            return suggestions

        if "/" not in clean_input:
            target_filter = "gliner" if mtype == "extractor" else "gguf"
            suggestions = _search_repos(clean_input, target_filter)
            label_kind = "GLiNER Extractor" if mtype == "extractor" else "GGUF"
            return {
                "repo_id": clean_input,
                "files": [],
                "suggested_repos": suggestions,
                "pipeline_tag": "",
                "tags": [],
                "is_extractor_repo": False,
                "suggested_engine": "gliner" if mtype == "extractor" else "gguf",
                "reason": (
                    f"Found {len(suggestions)} {label_kind} repository match(es) on Hugging Face for '{clean_input}'. Click one to inspect."
                    if suggestions
                    else f"No {label_kind} models found on Hugging Face matching '{clean_input}'."
                ),
            }

        tree = list(api.list_repo_tree(repo_id=clean_input, recursive=True, token=tok))
        pipeline_tag = ""
        tags: List[str] = []
        try:
            info = api.model_info(clean_input, token=tok)
            pipeline_tag = str(getattr(info, "pipeline_tag", "") or "")
            tags = [str(t) for t in (getattr(info, "tags", None) or [])[:15]]
        except Exception:
            pass

        entry_paths: List[Tuple[str, int]] = [
            (
                str(getattr(e, "rfilename", None) or getattr(e, "path", "") or ""),
                int(getattr(e, "size", 0) or 0),
            )
            for e in tree
        ]

        is_gliner_repo = any(Path(p).name == "gliner_config.json" for p, _ in entry_paths) or any(
            t.lower() == "gliner" for t in tags
        )

        gguf_files: List[Dict[str, Any]] = []
        for rpath, size_b in entry_paths:
            if not rpath.lower().endswith(".gguf") or "mmproj" in rpath.lower():
                continue
            size_gb = round(size_b / (1024 ** 3), 2) if size_b else 0.0
            quant = _infer_quant_from_name(rpath)
            gguf_files.append({
                "filename": rpath,
                "size_bytes": size_b,
                "size_gb": size_gb,
                "quant": quant,
                "engine": "gguf",
                "recommended": quant in ("Q4_K_M", "Q4_K_S", "IQ4_XS"),
            })
        gguf_files.sort(key=lambda f: (0 if f["recommended"] else 1, f["size_bytes"] or 999999999999, f["filename"]))

        if mtype == "extractor":
            if is_gliner_repo:
                weight_entries = [
                    (p, sz)
                    for p, sz in entry_paths
                    if p.lower().endswith((".bin", ".safetensors", ".onnx"))
                ]
                total_sz = sum(sz for _, sz in weight_entries) or sum(sz for _, sz in entry_paths)
                main_weight = weight_entries[0][0] if weight_entries else "gliner_snapshot"
                return {
                    "repo_id": clean_input,
                    "files": [{
                        "filename": main_weight,
                        "size_bytes": total_sz,
                        "size_gb": round(total_sz / (1024 ** 3), 2),
                        "quant": "GLiNER",
                        "engine": "gliner",
                        "recommended": True,
                    }],
                    "suggested_repos": [],
                    "pipeline_tag": pipeline_tag,
                    "tags": tags,
                    "is_extractor_repo": True,
                    "suggested_engine": "gliner",
                    "reason": "",
                }
            suggestions = _search_repos(clean_input.split("/")[-1], "gliner")
            return {
                "repo_id": clean_input,
                "files": [],
                "suggested_repos": suggestions,
                "pipeline_tag": pipeline_tag,
                "tags": tags,
                "is_extractor_repo": False,
                "suggested_engine": "gliner",
                "reason": (
                    f"'{clean_input}' is not a GLiNER repository (missing gliner_config.json / gliner tag). Try one of the matching GLiNER repos below or inspect a GLiNER model like 'knowledgator/modern-gliner-bi-large-v1.0'."
                ),
            }

        if gguf_files:
            return {
                "repo_id": clean_input,
                "files": gguf_files,
                "suggested_repos": [],
                "pipeline_tag": pipeline_tag,
                "tags": tags,
                "is_extractor_repo": False,
                "suggested_engine": "gguf",
                "reason": "",
            }

        if is_gliner_repo:
            weight_sz = sum(sz for p, sz in entry_paths if p.lower().endswith((".bin", ".safetensors", ".onnx")))
            return {
                "repo_id": clean_input,
                "files": [],
                "suggested_repos": [],
                "pipeline_tag": pipeline_tag,
                "tags": tags,
                "is_extractor_repo": True,
                "extractor_size_bytes": weight_sz,
                "suggested_engine": "gliner",
                "reason": (
                    f"'{clean_input}' is a GLiNER Entity Extractor model (PyTorch, ~{round(weight_sz / (1024 ** 3), 2)} GB), not a GGUF LLM. "
                    f"Download it directly as an Extractor Model for AI_Scrap below!"
                ),
            }

        model_stem = clean_input.split("/")[-1]
        suggestions = _search_repos(model_stem, "gguf")
        if suggestions:
            reason = f"'{clean_input}' has no .gguf files (pipeline: {pipeline_tag or 'unknown'}), but {len(suggestions)} GGUF repo(s) matched below."
        elif pipeline_tag and pipeline_tag not in ("text-generation", "conversational"):
            reason = (
                f"'{clean_input}' is a '{pipeline_tag}' model ({', '.join(tags[:4]) or 'PyTorch'}) with no .gguf files — "
                f"llama.cpp only runs GGUF text/chat LLMs."
            )
        else:
            reason = f"No .gguf files found in '{clean_input}', and no '-GGUF' conversion was found on Hugging Face."

        return {
            "repo_id": clean_input,
            "files": [],
            "suggested_repos": suggestions,
            "pipeline_tag": pipeline_tag,
            "tags": tags,
            "is_extractor_repo": False,
            "suggested_engine": "gguf",
            "reason": reason,
        }

    def start_download(
        self,
        repo_id: str,
        filename: str = "",
        model_type: str = "llm",
        label: str = "",
        quant_hint: str = "Q4_K_M",
        hf_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_repo = str(repo_id or "").strip()
        raw_mt = str(model_type or "").lower().strip()
        mtype = raw_mt if raw_mt in ("decision", "llm", "extractor") else "llm"
        if not clean_repo or "/" not in clean_repo:
            raise ValueError("Valid Hugging Face repo_id required (e.g. 'Qwen/Qwen2.5-1.5B-Instruct-GGUF').")

        dl_id = f"dl_{uuid.uuid4().hex[:10]}"
        cancel_ev = threading.Event()
        self._download_cancels[dl_id] = cancel_ev

        job: Dict[str, Any] = {
            "download_id": dl_id,
            "repo_id": clean_repo,
            "filename": filename.strip(),
            "model_type": mtype,
            "label": label.strip() or f"{clean_repo.split('/')[-1]}",
            "status": "starting",
            "progress_pct": 0.0,
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "error": None,
            "model_id": "",
        }
        self._downloads[dl_id] = job

        def _worker() -> None:
            try:
                from huggingface_hub import HfApi, hf_hub_download, snapshot_download

                tok = (hf_token or self.get_runtime_config().get("hfToken") or "").strip() or None
                api = HfApi(token=tok)

                if mtype == "extractor":
                    tree = list(api.list_repo_tree(repo_id=clean_repo, recursive=True, token=tok))
                    total_b = sum(
                        int(getattr(e, "size", 0) or 0)
                        for e in tree
                        if not str(getattr(e, "rfilename", None) or getattr(e, "path", "") or "").lower().endswith((".png", ".jpg", ".gif"))
                    )
                    job["filename"] = filename.strip() or "GLiNER snapshot"
                    job["total_bytes"] = total_b
                    job["status"] = "downloading"

                    model_id = _slug_model_id(clean_repo, clean_repo.split("/")[-1], "extractor")
                    target_dir = get_local_models_root() / "files" / model_id
                    target_dir.mkdir(parents=True, exist_ok=True)

                    stop_poll = threading.Event()

                    def _poll_dir_progress() -> None:
                        while not stop_poll.is_set() and not cancel_ev.is_set():
                            try:
                                curr = sum(
                                    p.stat().st_size for p in target_dir.rglob("*") if p.is_file()
                                )
                                job["downloaded_bytes"] = curr
                                if total_b > 0:
                                    job["progress_pct"] = round(min(99.5, (curr / total_b) * 100.0), 1)
                            except Exception:
                                pass
                            stop_poll.wait(0.45)

                    threading.Thread(target=_poll_dir_progress, daemon=True).start()
                    try:
                        snapshot_download(
                            repo_id=clean_repo,
                            local_dir=str(target_dir),
                            token=tok,
                            ignore_patterns=["*.png", "*.jpg", "*.jpeg", "*.gif"],
                        )
                        # Pre-cache referenced base/labels encoder tokenizers (e.g. BAAI/bge-base-en-v1.5)
                        gcfg_path = target_dir / "gliner_config.json"
                        if gcfg_path.is_file():
                            try:
                                from transformers import AutoTokenizer
                                gcfg = json.loads(gcfg_path.read_text(encoding="utf-8"))
                                for ref_key in ("labels_encoder", "model_name"):
                                    ref_repo = str(gcfg.get(ref_key) or "").strip()
                                    if ref_repo and "/" in ref_repo:
                                        try:
                                            AutoTokenizer.from_pretrained(ref_repo, token=tok)
                                        except Exception:
                                            pass
                            except Exception:
                                pass
                    finally:
                        stop_poll.set()

                    if cancel_ev.is_set():
                        job["status"] = "cancelled"
                        return

                    final_size = sum(p.stat().st_size for p in target_dir.rglob("*") if p.is_file() and ".cache" not in p.parts) or total_b
                    entry = {
                        "id": model_id,
                        "repo_id": clean_repo,
                        "filename": "GLiNER PyTorch Snapshot",
                        "engine": "gliner",
                        "model_type": "extractor",
                        "label": job["label"] if job["label"] else clean_repo.split("/")[-1],
                        "file_path": str(target_dir),
                        "size_bytes": final_size,
                        "quant": "GLiNER",
                        "downloaded_at": int(time.time()),
                    }
                    with self._lock:
                        reg_items = [x for x in self._read_registry() if x.get("id") != model_id]
                        reg_items.append(entry)
                        self._write_registry(reg_items)
                        cfg_now = self.get_runtime_config()
                        if not cfg_now.get("defaultExtractorModelId"):
                            self.update_runtime_config({"defaultExtractorModelId": model_id})

                    job["downloaded_bytes"] = final_size
                    job["total_bytes"] = final_size
                    job["progress_pct"] = 100.0
                    job["model_id"] = model_id
                    job["status"] = "completed"
                    return

                chosen_file = job["filename"]
                total_b = 0

                # Resolve exact filename from repo tree if blank or preset mismatch
                tree = list(api.list_repo_tree(repo_id=clean_repo, recursive=True, token=tok))
                ggufs = [
                    (
                        str(getattr(e, "rfilename", None) or getattr(e, "path", "") or ""),
                        int(getattr(e, "size", 0) or 0),
                    )
                    for e in tree
                    if str(getattr(e, "rfilename", None) or getattr(e, "path", "") or "").lower().endswith(".gguf")
                    and "mmproj" not in str(getattr(e, "rfilename", None) or getattr(e, "path", "") or "").lower()
                ]
                if not ggufs:
                    raise FileNotFoundError(f"No .gguf files found in Hugging Face repo '{clean_repo}'.")

                if chosen_file:
                    exact = [g for g in ggufs if g[0] == chosen_file]
                    if not exact:
                        exact = [g for g in ggufs if Path(g[0]).name.lower() == Path(chosen_file).name.lower()]
                    if exact:
                        chosen_file, total_b = exact[0]
                    else:
                        chosen_file = ""

                if not chosen_file:
                    q_hint = (quant_hint or "Q4_K_M").lower()
                    matched = [g for g in ggufs if q_hint in g[0].lower()] or ggufs
                    matched.sort(key=lambda g: (0 if "q4_k_m" in g[0].lower() else 1, g[1] or 999999999999))
                    chosen_file, total_b = matched[0]

                job["filename"] = chosen_file
                job["total_bytes"] = total_b
                job["status"] = "downloading"

                model_id = _slug_model_id(clean_repo, chosen_file, mtype)
                target_dir = get_local_models_root() / "files" / model_id
                target_dir.mkdir(parents=True, exist_ok=True)

                # Poll target dir + huggingface cache .incomplete files to report live progress cleanly
                stop_poll = threading.Event()

                def _poll_progress() -> None:
                    while not stop_poll.is_set() and not cancel_ev.is_set():
                        try:
                            curr_bytes = 0
                            exact_file = target_dir / chosen_file
                            if exact_file.exists():
                                curr_bytes = exact_file.stat().st_size
                            else:
                                for inc in target_dir.rglob("*.incomplete"):
                                    sz = inc.stat().st_size
                                    if sz > curr_bytes:
                                        curr_bytes = sz
                                cache_dir = target_dir / ".cache" / "huggingface" / "download"
                                if cache_dir.exists():
                                    for inc in cache_dir.rglob("*.incomplete"):
                                        sz = inc.stat().st_size
                                        if sz > curr_bytes:
                                            curr_bytes = sz
                            job["downloaded_bytes"] = curr_bytes
                            if total_b > 0:
                                job["progress_pct"] = round(min(99.5, (curr_bytes / total_b) * 100.0), 1)
                        except Exception:
                            pass
                        stop_poll.wait(0.45)

                poller = threading.Thread(target=_poll_progress, daemon=True)
                poller.start()

                try:
                    downloaded_path = hf_hub_download(
                        repo_id=clean_repo,
                        filename=chosen_file,
                        local_dir=str(target_dir),
                        token=tok,
                    )
                finally:
                    stop_poll.set()

                if cancel_ev.is_set():
                    job["status"] = "cancelled"
                    return

                fp = Path(downloaded_path)
                final_size = fp.stat().st_size if fp.exists() else total_b
                entry = {
                    "id": model_id,
                    "repo_id": clean_repo,
                    "filename": chosen_file,
                    "engine": "gguf",
                    "model_type": mtype,
                    "label": job["label"] if job["label"] else Path(chosen_file).stem,
                    "file_path": str(fp),
                    "size_bytes": final_size,
                    "quant": _infer_quant_from_name(chosen_file),
                    "downloaded_at": int(time.time()),
                }
                with self._lock:
                    reg_items = [x for x in self._read_registry() if x.get("id") != model_id]
                    reg_items.append(entry)
                    self._write_registry(reg_items)

                    # Auto-set default for this type if none set yet
                    cfg_now = self.get_runtime_config()
                    if mtype == "decision" and not cfg_now.get("defaultDecisionModelId"):
                        self.update_runtime_config({"defaultDecisionModelId": model_id})
                    elif mtype == "llm" and not cfg_now.get("defaultLlmModelId"):
                        self.update_runtime_config({"defaultLlmModelId": model_id})

                job["downloaded_bytes"] = final_size
                job["total_bytes"] = final_size
                job["progress_pct"] = 100.0
                job["model_id"] = model_id
                job["status"] = "completed"
            except Exception as exc:
                job["status"] = "cancelled" if cancel_ev.is_set() else "failed"
                job["error"] = str(exc)
                logger.warning(f"HF local model download failed ({clean_repo}/{job.get('filename')}): {exc}")

        threading.Thread(target=_worker, daemon=True, name=f"hf-dl-{dl_id}").start()
        return dict(job)

    def cancel_download(self, download_id: str) -> bool:
        ev = self._download_cancels.get(download_id)
        if ev:
            ev.set()
            if download_id in self._downloads:
                self._downloads[download_id]["status"] = "cancelled"
            return True
        return False

    def list_downloads(self) -> List[Dict[str, Any]]:
        return list(self._downloads.values())

    def delete_model(self, model_id: str) -> bool:
        with self._lock:
            self.unload_single_model(model_id)
            items = self._read_registry()
            target = next((m for m in items if m.get("id") == model_id), None)
            if not target:
                return False
            next_items = [m for m in items if m.get("id") != model_id]
            self._write_registry(next_items)

            fp = Path(str(target.get("file_path") or ""))
            files_root = get_local_models_root() / "files"
            try:
                if fp.exists() and (files_root == fp.parent or files_root in fp.parents):
                    model_folder = files_root / model_id
                    if model_folder.is_dir():
                        shutil.rmtree(model_folder, ignore_errors=True)
                    elif fp.is_file():
                        fp.unlink(missing_ok=True)
            except Exception:
                pass

            cfg = self.get_runtime_config()
            patch: Dict[str, Any] = {}
            if cfg.get("defaultDecisionModelId") == model_id:
                patch["defaultDecisionModelId"] = next(
                    (m["id"] for m in next_items if m.get("model_type") == "decision"), ""
                )
            if cfg.get("defaultLlmModelId") == model_id:
                patch["defaultLlmModelId"] = next(
                    (m["id"] for m in next_items if m.get("model_type") == "llm"), ""
                )
            if cfg.get("defaultExtractorModelId") == model_id:
                patch["defaultExtractorModelId"] = next(
                    (m["id"] for m in next_items if m.get("model_type") == "extractor"), ""
                )
            if patch:
                self.update_runtime_config(patch)
            return True

    # ------------------------------------------------------------------
    # Model Lifecycle: Multi-Model Pool Load / Unload (LRU Capped)
    # ------------------------------------------------------------------
    def _sync_legacy_pointers(self) -> None:
        if self._loaded_gguf_pool:
            latest_gid = max(
                self._loaded_gguf_pool.keys(),
                key=lambda k: float(self._loaded_gguf_pool[k].get("loaded_at", 0.0)),
            )
            slot = self._loaded_gguf_pool[latest_gid]
            self._loaded_llm = slot["model"]
            self._loaded_model_id = latest_gid
            self._loaded_backend = str(slot.get("backend") or "")
            self._loaded_gpu_layers = int(slot.get("gpu_layers") or 0)
            self._loaded_ctx = int(slot.get("context_size") or 0)
        else:
            self._loaded_llm = None
            self._loaded_model_id = ""
            self._loaded_backend = ""
            self._loaded_gpu_layers = 0
            self._loaded_ctx = 0

        if self._loaded_gliner_pool:
            latest_eid = max(
                self._loaded_gliner_pool.keys(),
                key=lambda k: float(self._loaded_gliner_pool[k].get("loaded_at", 0.0)),
            )
            eslot = self._loaded_gliner_pool[latest_eid]
            self._loaded_gliner_model = eslot["model"]
            self._loaded_gliner_id = latest_eid
            self._loaded_gliner_device = str(eslot.get("device") or "")
        else:
            self._loaded_gliner_model = None
            self._loaded_gliner_id = ""
            self._loaded_gliner_device = ""

    def _evict_oldest_if_needed(self, max_models: int) -> None:
        cap = max(1, int(max_models))
        while (len(self._loaded_gguf_pool) + len(self._loaded_gliner_pool)) >= cap:
            candidates: List[Tuple[float, str]] = []
            for k, slot in self._loaded_gguf_pool.items():
                candidates.append((float(slot.get("loaded_at", 0.0)), k))
            for k, slot in self._loaded_gliner_pool.items():
                candidates.append((float(slot.get("loaded_at", 0.0)), k))
            if not candidates:
                break
            _, oldest_id = min(candidates, key=lambda x: x[0])
            self.unload_single_model(oldest_id)

    def unload_single_model(self, model_id: str) -> bool:
        with self._lock:
            removed = False
            if model_id in self._loaded_gguf_pool:
                slot = self._loaded_gguf_pool.pop(model_id)
                llm = slot.get("model")
                try:
                    close_fn = getattr(llm, "close", None)
                    if callable(close_fn):
                        close_fn()
                except Exception:
                    pass
                removed = True
            if model_id in self._loaded_gliner_pool:
                self._loaded_gliner_pool.pop(model_id, None)
                try:
                    import torch
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass
                removed = True
            if removed:
                self._sync_legacy_pointers()
                gc.collect()
            return removed

    def unload_extractor(self) -> None:
        with self._lock:
            self._loaded_gliner_pool.clear()
            self._sync_legacy_pointers()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
            gc.collect()

    def unload_all(self) -> None:
        self.unload_model()
        self.unload_extractor()

    def unload_model(self) -> None:
        with self._lock:
            for slot in list(self._loaded_gguf_pool.values()):
                llm = slot.get("model")
                if llm is not None:
                    try:
                        close_fn = getattr(llm, "close", None)
                        if callable(close_fn):
                            close_fn()
                    except Exception:
                        pass
            self._loaded_gguf_pool.clear()
            self._sync_legacy_pointers()
            gc.collect()

    def load_model(self, model_ref: str, keep_existing: Optional[bool] = None) -> Any:
        with self._lock:
            entry = self.get_model_entry(model_ref)
            if not entry:
                raise FileNotFoundError(
                    f"Local GGUF model '{model_ref}' not found. Download one in Configurations -> Local Model Configuration."
                )
            target_id = str(entry["id"])
            fp = Path(str(entry["file_path"]))
            if not fp.is_file():
                raise FileNotFoundError(f"GGUF file missing on disk: {fp}")

            if target_id in self._loaded_gguf_pool:
                self._loaded_gguf_pool[target_id]["loaded_at"] = time.time()
                self._sync_legacy_pointers()
                return self._loaded_gguf_pool[target_id]["model"]

            hw = self.detect_hardware()
            cfg = self.get_runtime_config()
            keep = bool(cfg.get("multiModelEnabled", False)) if keep_existing is None else bool(keep_existing)
            if keep:
                self._evict_oldest_if_needed(int(cfg.get("maxLoadedModels", 3)))
            else:
                self.unload_all()

            from core.llama_runtime import (
                NativeLlamaServer,
                get_installed_native_runtime,
                get_runtime_installer,
            )

            exec_mode = cfg["executionMode"]
            n_ctx = int(cfg["contextSize"])
            n_threads = int(cfg["threads"]) if int(cfg["threads"]) > 0 else max(1, min(8, hw["cpu_cores"]))

            native_cuda = get_installed_native_runtime("cuda")
            native_cpu = get_installed_native_runtime("cpu")

            py_llama_mod = None
            py_llama_gpu_offload = False
            try:
                import llama_cpp as _lc
                py_llama_mod = _lc
                fn_offload = getattr(_lc, "llama_supports_gpu_offload", None)
                if callable(fn_offload):
                    py_llama_gpu_offload = bool(fn_offload())
            except ImportError:
                pass

            use_native_server = False
            server_bin: Optional[Path] = None
            use_gpu = False

            if exec_mode == "cpu":
                use_gpu = False
                if native_cpu:
                    use_native_server = True
                    server_bin = Path(str(native_cpu["server_path"]))
                elif py_llama_mod is not None:
                    use_native_server = False
                elif native_cuda:
                    use_native_server = True
                    server_bin = Path(str(native_cuda["server_path"]))
                else:
                    installed = get_runtime_installer().install_sync("cpu")
                    use_native_server = True
                    server_bin = Path(str(installed["server_path"]))
            else:
                has_gpu = bool(hw["has_nvidia_gpu"])
                if has_gpu and native_cuda:
                    use_gpu = True
                    use_native_server = True
                    server_bin = Path(str(native_cuda["server_path"]))
                elif has_gpu and py_llama_mod is not None and py_llama_gpu_offload:
                    use_gpu = True
                    use_native_server = False
                elif native_cpu:
                    use_gpu = False
                    use_native_server = True
                    server_bin = Path(str(native_cpu["server_path"]))
                elif py_llama_mod is not None:
                    use_gpu = False
                    use_native_server = False
                elif native_cuda:
                    use_gpu = bool(has_gpu)
                    use_native_server = True
                    server_bin = Path(str(native_cuda["server_path"]))
                else:
                    if exec_mode == "gpu" and has_gpu:
                        logger.warning("executionMode='gpu' requested without CUDA engine yet; bootstrapping CPU llama-server fallback.")
                    installed = get_runtime_installer().install_sync("cpu")
                    use_gpu = False
                    use_native_server = True
                    server_bin = Path(str(installed["server_path"]))

            n_gpu_layers = int(cfg["gpuLayers"]) if use_gpu else 0

            try:
                if use_native_server and server_bin is not None:
                    llm = NativeLlamaServer(
                        server_bin=server_bin,
                        model_path=fp,
                        n_ctx=n_ctx,
                        n_threads=n_threads,
                        n_gpu_layers=n_gpu_layers,
                        flash_attn=bool(cfg["flashAttn"]),
                        kv_cache_type=str(cfg["kvCacheType"]),
                    )
                else:
                    LlamaCls = getattr(py_llama_mod, "Llama")
                    kv_map = {
                        "q8_0": getattr(py_llama_mod, "GGML_TYPE_Q8_0", 8),
                        "q4_0": getattr(py_llama_mod, "GGML_TYPE_Q4_0", 2),
                        "f16": getattr(py_llama_mod, "GGML_TYPE_F16", 1),
                    }
                    kv_val = kv_map.get(cfg["kvCacheType"], getattr(py_llama_mod, "GGML_TYPE_Q8_0", 8))
                    kwargs: Dict[str, Any] = {
                        "model_path": str(fp),
                        "n_ctx": n_ctx,
                        "n_threads": n_threads,
                        "n_gpu_layers": n_gpu_layers,
                        "verbose": False,
                        "flash_attn": bool(cfg["flashAttn"]),
                        "type_k": kv_val,
                        "type_v": kv_val,
                    }
                    try:
                        llm = LlamaCls(**kwargs)
                    except TypeError:
                        for opt_k in ("flash_attn", "type_k", "type_v"):
                            kwargs.pop(opt_k, None)
                        llm = LlamaCls(**kwargs)
            except Exception as e:
                self._load_error = str(e)
                raise

            backend = "cuda" if use_gpu else "cpu"
            self._loaded_gguf_pool[target_id] = {
                "model": llm,
                "backend": backend,
                "gpu_layers": n_gpu_layers,
                "context_size": n_ctx,
                "loaded_at": time.time(),
                "entry": dict(entry),
            }
            self._sync_legacy_pointers()
            self._load_error = None
            logger.info(
                f"Loaded local GGUF '{target_id}' ({fp.name}) backend={backend} "
                f"n_gpu_layers={n_gpu_layers} n_ctx={n_ctx} threads={n_threads} "
                f"resident_total={len(self._loaded_gguf_pool) + len(self._loaded_gliner_pool)}"
            )
            return llm

    def resolve_model_id_for_role(self, role: str = "llm", explicit_model: str = "") -> str:
        clean = str(explicit_model or "").strip()
        if clean and self.get_model_entry(clean):
            return clean
        cfg = self.get_runtime_config()
        if role == "decision":
            pref = cfg.get("defaultDecisionModelId") or ""
            if pref and self.get_model_entry(pref):
                return pref
            dec_list = self.list_models("decision")
            if dec_list:
                return str(dec_list[0]["id"])
        elif role == "extractor":
            pref_ext = cfg.get("defaultExtractorModelId") or ""
            if pref_ext and self.get_model_entry(pref_ext):
                return pref_ext
            ext_list = self.list_models("extractor")
            if ext_list:
                return str(ext_list[0]["id"])
            return ""
        pref_llm = cfg.get("defaultLlmModelId") or ""
        if pref_llm and self.get_model_entry(pref_llm):
            return pref_llm
        llm_list = self.list_models("llm")
        if llm_list:
            return str(llm_list[0]["id"])
        all_models = [m for m in self.list_models() if m.get("model_type") != "extractor"]
        return str(all_models[0]["id"]) if all_models else ""

    def load_gliner_model(self, model_ref: str, keep_existing: Optional[bool] = None) -> Any:
        with self._lock:
            entry = self.get_model_entry(model_ref)
            if not entry:
                raise FileNotFoundError(
                    f"Local GLiNER Extractor '{model_ref}' not found. Download one in Configurations -> Local Model Configuration -> Extractor Models."
                )
            target_id = str(entry["id"])
            fp = Path(str(entry["file_path"]))
            if not fp.exists():
                raise FileNotFoundError(f"GLiNER directory missing on disk: {fp}")

            if target_id in self._loaded_gliner_pool:
                self._loaded_gliner_pool[target_id]["loaded_at"] = time.time()
                self._sync_legacy_pointers()
                return self._loaded_gliner_pool[target_id]["model"]

            cfg = self.get_runtime_config()
            keep = bool(cfg.get("multiModelEnabled", False)) if keep_existing is None else bool(keep_existing)
            if keep:
                self._evict_oldest_if_needed(int(cfg.get("maxLoadedModels", 3)))
            else:
                self.unload_all()

            import torch
            from gliner import GLiNER

            exec_mode = cfg["executionMode"]
            device = "cuda" if (exec_mode != "cpu" and torch.cuda.is_available()) else "cpu"

            try:
                model = GLiNER.from_pretrained(str(fp), local_files_only=True)
            except OSError:
                # Bi-encoder GLiNER models (e.g. modern-gliner-bi-large-v1.0) also fetch their small
                # referenced labels_encoder / base tokenizer files once if not yet in ~/.cache/huggingface.
                model = GLiNER.from_pretrained(str(fp), local_files_only=False)
            try:
                model = model.to(device)
            except Exception as dev_err:
                logger.warning(f"GLiNER failed moving to '{device}' ({dev_err}); falling back to CPU.")
                device = "cpu"
                model = model.to("cpu")

            self._loaded_gliner_pool[target_id] = {
                "model": model,
                "device": device,
                "loaded_at": time.time(),
                "entry": dict(entry),
            }
            self._sync_legacy_pointers()
            self._load_error = None
            logger.info(
                f"Loaded local GLiNER Extractor '{target_id}' on device={device} "
                f"resident_total={len(self._loaded_gguf_pool) + len(self._loaded_gliner_pool)}"
            )
            return model

    def load_multiple_models(
        self, model_ids: List[str], enable_multi_mode: bool = True
    ) -> Dict[str, Any]:
        unique_ids: List[str] = []
        for mid in model_ids or []:
            clean = str(mid or "").strip()
            if clean and clean not in unique_ids:
                unique_ids.append(clean)
        if not unique_ids:
            raise ValueError("Select at least one model to load.")

        cfg = self.get_runtime_config()
        if enable_multi_mode:
            needed_cap = max(int(cfg.get("maxLoadedModels", 3)), min(8, len(unique_ids)))
            if not cfg.get("multiModelEnabled") or needed_cap != cfg.get("maxLoadedModels"):
                self.update_runtime_config(
                    {"multiModelEnabled": True, "maxLoadedModels": needed_cap}
                )

        loaded_ids: List[str] = []
        errors: Dict[str, str] = {}
        for mid in unique_ids:
            try:
                entry = self.get_model_entry(mid)
                if not entry:
                    errors[mid] = f"Model '{mid}' not found in local registry."
                    continue
                if entry.get("model_type") == "extractor" or entry.get("engine") == "gliner":
                    self.load_gliner_model(mid, keep_existing=True)
                else:
                    self.load_model(mid, keep_existing=True)
                loaded_ids.append(mid)
            except Exception as e:
                errors[mid] = str(e)

        if not loaded_ids and errors:
            first_err = next(iter(errors.values()))
            raise RuntimeError(first_err)
        return {"loaded": loaded_ids, "errors": errors}

    def list_loaded_models(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for mid, slot in self._loaded_gguf_pool.items():
            entry = slot.get("entry") or {}
            out.append(
                {
                    "id": mid,
                    "label": entry.get("label") or mid,
                    "model_type": entry.get("model_type") or "llm",
                    "engine": "gguf",
                    "backend": slot.get("backend") or "cpu",
                    "size_bytes": int(entry.get("size_bytes") or 0),
                    "gpu_layers": int(slot.get("gpu_layers") or 0),
                    "context_size": int(slot.get("context_size") or 0),
                    "loaded_at": float(slot.get("loaded_at") or 0.0),
                }
            )
        for mid, slot in self._loaded_gliner_pool.items():
            entry = slot.get("entry") or {}
            out.append(
                {
                    "id": mid,
                    "label": entry.get("label") or mid,
                    "model_type": entry.get("model_type") or "extractor",
                    "engine": "gliner",
                    "backend": slot.get("device") or "cpu",
                    "size_bytes": int(entry.get("size_bytes") or 0),
                    "gpu_layers": 0,
                    "context_size": 0,
                    "loaded_at": float(slot.get("loaded_at") or 0.0),
                }
            )
        out.sort(key=lambda item: item["loaded_at"], reverse=True)
        return out

    def get_status(self) -> Dict[str, Any]:
        from core.llama_runtime import get_runtime_installer

        loaded_models = self.list_loaded_models()
        return {
            "hardware": self.detect_hardware(),
            "runtime_config": self.get_runtime_config(),
            "runtime_install": get_runtime_installer().get_status(),
            "loaded_model_id": self._loaded_model_id,
            "loaded_backend": self._loaded_backend,
            "loaded_gpu_layers": self._loaded_gpu_layers,
            "loaded_context_size": self._loaded_ctx,
            "loaded_extractor_id": self._loaded_gliner_id,
            "loaded_extractor_device": self._loaded_gliner_device,
            "loaded_models": loaded_models,
            "loaded_total_size_bytes": sum(m["size_bytes"] for m in loaded_models),
            "load_error": self._load_error,
            "models": {
                "decision": self.list_models("decision"),
                "llm": self.list_models("llm"),
                "extractor": self.list_models("extractor"),
            },
            "downloads": self.list_downloads(),
        }

    # ------------------------------------------------------------------
    # Generation & Tool-Turn APIs (Sync/Thread-Backed for Asyncio)
    # ------------------------------------------------------------------
    def _chat_complete_sync(
        self,
        model_ref: str,
        messages: List[Dict[str, Any]],
        temperature: float = 0.5,
        max_tokens: int = 2048,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        with self._infer_lock:
            llm = self.load_model(model_ref)
            kwargs: Dict[str, Any] = {
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = "auto"

            try:
                return llm.create_chat_completion(**kwargs)
            except Exception as e:
                # Some GGUF chat templates reject native `tools`; fall back gracefully without `tools`
                if tools:
                    logger.warning(f"GGUF native tools fallback ({model_ref}): {e}")
                    kwargs.pop("tools", None)
                    kwargs.pop("tool_choice", None)
                    return llm.create_chat_completion(**kwargs)
                raise

    async def generate_text(
        self,
        prompt: str,
        system_instruction: str = "",
        model_id: str = "",
        temperature: float = 0.6,
        max_tokens: int = 2048,
        role: str = "llm",
    ) -> str:
        eff_id = self.resolve_model_id_for_role(role=role, explicit_model=model_id)
        if not eff_id:
            return "⚠️ No local GGUF model downloaded yet. Open Configurations -> Local Model Configuration to download one."
        msgs: List[Dict[str, Any]] = []
        if system_instruction:
            msgs.append({"role": "system", "content": system_instruction})
        msgs.append({"role": "user", "content": prompt})
        try:
            comp = await asyncio.to_thread(
                self._chat_complete_sync, eff_id, msgs, temperature, max_tokens, None
            )
            choices = comp.get("choices") or []
            if choices:
                return str((choices[0].get("message") or {}).get("content") or "").strip()
            return ""
        except Exception as e:
            return f"⚠️ Local GGUF error ({eff_id}): {e}"

    async def generate_turn(
        self,
        messages: List[Dict[str, Any]],
        system_instruction: str = "",
        tool_schemas: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.5,
        model_id: str = "",
        max_tokens: int = 2048,
    ) -> Dict[str, Any]:
        eff_id = self.resolve_model_id_for_role(role="llm", explicit_model=model_id)
        if not eff_id:
            return {
                "text": "",
                "tool_calls": [],
                "raw_content": None,
                "provider": "local_gguf",
                "model": model_id or "local_gguf",
                "error": "⚠️ No local GGUF LLM downloaded yet. Download one in Configurations -> Local Model Configuration.",
            }

        oai_messages: List[Dict[str, Any]] = []
        if system_instruction:
            oai_messages.append({"role": "system", "content": system_instruction})

        for msg in messages:
            role = msg.get("role", "user")
            if role == "user":
                oai_messages.append({"role": "user", "content": str(msg.get("text", ""))})
            elif role == "model":
                tcs = msg.get("tool_calls") or []
                if tcs:
                    oai_messages.append({
                        "role": "assistant",
                        "content": msg.get("text") or "",
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {
                                    "name": tc["name"],
                                    "arguments": json.dumps(tc.get("args") or {}),
                                },
                            }
                            for tc in tcs
                        ],
                    })
                else:
                    oai_messages.append({"role": "assistant", "content": str(msg.get("text", ""))})
            elif role == "tool":
                for resp in msg.get("responses") or []:
                    oai_messages.append({
                        "role": "tool",
                        "tool_call_id": resp["id"],
                        "content": str(resp.get("result", "")),
                    })

        oai_tools = None
        if tool_schemas:
            oai_tools = [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t.get("description", ""),
                        "parameters": t.get("parameters", {"type": "object", "properties": {}}),
                    },
                }
                for t in tool_schemas
            ]

        try:
            comp = await asyncio.to_thread(
                self._chat_complete_sync, eff_id, oai_messages, temperature, max_tokens, oai_tools
            )
        except Exception as e:
            return {
                "text": "",
                "tool_calls": [],
                "raw_content": None,
                "provider": "local_gguf",
                "model": eff_id,
                "error": f"⚠️ Local GGUF turn error ({eff_id}): {e}",
            }

        choices = comp.get("choices") or []
        msg_out = (choices[0].get("message") or {}) if choices else {}
        text_out = str(msg_out.get("content") or "").strip()
        raw_tcs = msg_out.get("tool_calls") or []
        parsed_tcs: List[Dict[str, Any]] = []
        for idx, tc in enumerate(raw_tcs):
            fn = tc.get("function") or {}
            fname = str(fn.get("name") or "").strip()
            if not fname:
                continue
            raw_args = fn.get("arguments") or "{}"
            try:
                args_dict = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                args_dict = {}
            parsed_tcs.append({
                "id": str(tc.get("id") or f"local_call_{idx}_{fname}"),
                "name": fname,
                "args": args_dict if isinstance(args_dict, dict) else {},
            })

        usage = comp.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
        return {
            "text": text_out,
            "tool_calls": parsed_tcs,
            "raw_content": None,
            "provider": "local_gguf",
            "model": eff_id,
            "prompt_tokens": prompt_tokens,
            "error": None,
        }

    async def choose_decision_option(
        self,
        question: str,
        data_text: str,
        options: List[Dict[str, Any]],
        reference_context: str = "",
        model_id: str = "",
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        if not options:
            return {
                "selected_id": "out",
                "selected_label": "Default",
                "confidence": 1.0,
                "engine": "local_gguf_decision",
                "reasoning": "No branch options defined.",
                "duration_ms": 0.0,
            }

        eff_id = self.resolve_model_id_for_role(role="decision", explicit_model=model_id)
        if not eff_id:
            raise FileNotFoundError(
                "No Local Decision GGUF model downloaded. Open Configurations -> Local Model Configuration -> Decision Models."
            )

        opt_lines: List[str] = []
        opt_map: Dict[str, Dict[str, Any]] = {}
        for idx, opt in enumerate(options):
            oid = str(opt.get("id") or f"opt_{idx}").strip()
            label = str(opt.get("label") or oid).strip()
            desc = str(opt.get("description") or "").strip()
            opt_map[oid] = {"id": oid, "label": label, "description": desc}
            opt_lines.append(f'- option_id="{oid}" | label="{label}"' + (f' | criteria="{desc}"' if desc else ""))

        ctx_block = f"\nREFERENCE CONTEXT:\n{reference_context.strip()}\n" if reference_context.strip() else ""
        prompt = (
            f"QUESTION / RULE:\n{question.strip()}\n"
            f"{ctx_block}\n"
            f"INPUT DATA:\n{(data_text or '').strip() or '(empty)'}\n\n"
            f"AVAILABLE BRANCHES:\n" + "\n".join(opt_lines) + "\n\n"
            "Return ONLY valid JSON matching:\n"
            '{"selected_option_id": "<exact option_id>", "confidence": 0.9, "reasoning": "short reason"}'
        )

        raw = await self.generate_text(
            prompt=prompt,
            system_instruction="You are a fast workflow routing classifier. Reply strictly with one JSON object.",
            model_id=eff_id,
            temperature=0.1,
            max_tokens=220,
            role="decision",
        )
        if str(raw).startswith("⚠️"):
            raise RuntimeError(raw)

        chosen_id = next(iter(opt_map))
        confidence = 0.85
        reasoning = ""
        try:
            cleaned = re.sub(r"<(?:think|thought)>.*?</(?:think|thought)>", "", str(raw), flags=re.DOTALL | re.IGNORECASE)
            cleaned = re.sub(r"<(?:think|thought)>.*$", "", cleaned, flags=re.DOTALL | re.IGNORECASE).strip() or str(raw).strip()
            fenced = re.findall(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
            parsed = None
            decoder = json.JSONDecoder()
            for chunk in [*reversed(fenced), cleaned]:
                idx = 0
                while idx < len(chunk):
                    brace = chunk.find("{", idx)
                    if brace < 0:
                        break
                    try:
                        obj, end_idx = decoder.raw_decode(chunk, brace)
                        if isinstance(obj, dict) and "selected_option_id" in obj:
                            parsed = obj
                            break
                        idx = max(brace + 1, end_idx)
                    except Exception:
                        idx = brace + 1
                if parsed is not None:
                    break
            if parsed is None:
                m = re.search(r"\{.*\}", cleaned, re.DOTALL)
                parsed = json.loads(m.group(0) if m else cleaned)
            cand_id = str(parsed.get("selected_option_id") or "").strip()
            if cand_id in opt_map:
                chosen_id = cand_id
            else:
                for oid, meta in opt_map.items():
                    if meta["label"].lower() == cand_id.lower():
                        chosen_id = oid
                        break
            confidence = float(parsed.get("confidence", 0.9))
            reasoning = str(parsed.get("reasoning") or "").strip()
        except Exception:
            low_raw = str(raw).lower()
            for oid, meta in opt_map.items():
                if oid.lower() in low_raw or meta["label"].lower() in low_raw:
                    chosen_id = oid
                    break
            reasoning = str(raw)[:200]

        entry = self.get_model_entry(eff_id) or {}
        model_label = entry.get("label") or eff_id
        return {
            "selected_id": chosen_id,
            "selected_label": opt_map[chosen_id]["label"],
            "confidence": round(confidence, 4),
            "engine": f"local_gguf ({self._loaded_backend or 'auto'}: {model_label})",
            "model_id": eff_id,
            "reasoning": reasoning or f"Selected '{opt_map[chosen_id]['label']}'.",
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    # ------------------------------------------------------------------
    # Zero-Shot Entity Extraction via GLiNER (AI_Scrap)
    # ------------------------------------------------------------------
    @staticmethod
    def _derive_gliner_label(var_name: str, where_to_get: str) -> str:
        hint = re.sub(r"\s+", " ", str(where_to_get or "")).strip()
        low = hint.lower()
        # Use explicit short descriptive label when not an imperative prompt sentence
        if (
            hint
            and len(hint) <= 36
            and not any(
                low.startswith(v)
                for v in ("find ", "extract ", "get ", "read ", "grab ", "pull ", "return ")
            )
        ):
            return hint
        return var_name.replace("_", " ").strip() or var_name

    def _extract_entities_gliner_sync(
        self,
        model_ref: str,
        input_data: str,
        extractions: List[Dict[str, str]],
        threshold: float = 0.25,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        with self._infer_lock:
            model = self.load_gliner_model(model_ref)
            label_to_vars: Dict[str, List[str]] = {}
            ordered_labels: List[str] = []
            outputs: Dict[str, str] = {}

            for item in extractions:
                vname = str(item.get("variable_name") or "").strip()
                if not vname:
                    continue
                outputs[vname] = ""
                lbl = self._derive_gliner_label(vname, item.get("where_to_get", ""))
                key_l = lbl.lower()
                if key_l not in label_to_vars:
                    label_to_vars[key_l] = []
                    ordered_labels.append(lbl)
                label_to_vars[key_l].append(vname)

            text = str(input_data or "").strip()
            if not text or not ordered_labels:
                return {"outputs": outputs, "remarks": "Empty input text for GLiNER extraction.", "duration_ms": 0.0}

            # Chunk longer inputs cleanly so ModernBERT / DeBERTa windows don't drop tail entities
            chunks: List[str] = []
            if len(text) <= 2400:
                chunks = [text]
            else:
                step = 2000
                overlap = 250
                pos = 0
                while pos < len(text):
                    chunks.append(text[pos : pos + step])
                    if pos + step >= len(text):
                        break
                    pos += step - overlap

            best_scores: Dict[str, float] = {}
            for chunk in chunks:
                preds = model.predict_entities(chunk, ordered_labels, threshold=threshold)
                for ent in preds or []:
                    lbl_l = str(ent.get("label") or "").lower()
                    val = str(ent.get("text") or "").strip()
                    score = float(ent.get("score") or 0.0)
                    if not val:
                        continue
                    for vn in label_to_vars.get(lbl_l, []):
                        if score > best_scores.get(vn, -1.0):
                            best_scores[vn] = score
                            outputs[vn] = val

            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return {
                "outputs": outputs,
                "remarks": (
                    f"[GLiNER {self._loaded_gliner_device}] Extracted {len(outputs)} field(s) in {dur_ms}ms: "
                    + ", ".join(f"{k}={v[:60]}" for k, v in outputs.items())
                ),
                "duration_ms": dur_ms,
            }

    async def extract_entities_gliner(
        self,
        instructions: str,
        input_data: str,
        extractions: List[Dict[str, str]],
        model_id: str = "",
        threshold: float = 0.25,
    ) -> Dict[str, Any]:
        eff_id = self.resolve_model_id_for_role(role="extractor", explicit_model=model_id)
        if not eff_id:
            return {
                "outputs": {},
                "error": "⚠️ No GLiNER Extractor model downloaded. Open Configurations -> Local Model Configuration -> Extractor Models.",
                "remarks": "No GLiNER Extractor model downloaded.",
            }
        try:
            return await asyncio.to_thread(
                self._extract_entities_gliner_sync, eff_id, input_data, extractions, threshold
            )
        except Exception as exc:
            return {
                "outputs": {},
                "error": f"⚠️ GLiNER extraction error ({eff_id}): {exc}",
                "remarks": str(exc),
            }


def get_local_gguf_engine() -> LocalGGUFEngine:
    return LocalGGUFEngine.get_instance()
