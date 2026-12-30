from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from typing import Any, Callable, Optional

from google import genai
from google.genai import types

logger = logging.getLogger("gemini_client")

# Bounded HTTP / per-attempt ceilings so stalled failover models do not leave the UI stuck in "Thinking..."
# Default raised from 25/28s to 45/50s so heavy gemini-helium / large page-context turns do not prematurely fail over.
_SDK_HTTP_TIMEOUT_SECONDS = float(os.environ.get("SAM_LLM_HTTP_TIMEOUT_SECONDS", "45") or "45")
_CANDIDATE_FAILOVER_TIMEOUT_SECONDS = float(
    os.environ.get("SAM_CANDIDATE_FAILOVER_TIMEOUT_SECONDS", "50") or "50"
)
_SINGLE_CANDIDATE_TIMEOUT_SECONDS = float(
    os.environ.get("SAM_SINGLE_CANDIDATE_TIMEOUT_SECONDS", "60") or "60"
)


def _is_gemini_thinking_config_error(err: Exception) -> bool:
    """Return True only when Gemini rejects thinking_config schema/parameter itself (not 429/503/504/404/timeout)."""
    msg = str(err).lower()
    if any(code in msg for code in ("404", "429", "500", "502", "503", "504", "deadline", "timeout", "unavailable", "quota")):
        return False
    return ("400" in msg or "invalid" in msg) and any(k in msg for k in ("thinking", "budget", "config"))


def _build_gemini_http_options() -> types.HttpOptions:
    """Bounded HTTP timeout + single SDK attempt so failover sequence switches immediately on errors."""
    timeout_ms = max(5000, int(_SDK_HTTP_TIMEOUT_SECONDS * 1000))
    return types.HttpOptions(
        timeout=timeout_ms,
        retry_options=types.HttpRetryOptions(attempts=1),
    )


def _build_openai_timeout() -> Any:
    """Explicit bounded HTTP timeout for OpenAI-compatible clients instead of SDK's 600s default."""
    if httpx is not None:
        return httpx.Timeout(_SDK_HTTP_TIMEOUT_SECONDS, connect=8.0)
    return _SDK_HTTP_TIMEOUT_SECONDS

try:
    import openai
except ImportError:
    openai = None

try:
    import httpx
except ImportError:
    httpx = None


class GeminiClient:
    """Unified Multi-Provider LLM client supporting Google Gemini, NVIDIA NIM, OpenRouter, and AgentRouter."""

    def __init__(self) -> None:
        self._provider: str = "gemini"  # "gemini" | "nvidia" | "openrouter" | "agentrouter" | "local_gguf"
        self._gemini_api_key: str = os.environ.get("GEMINI_API_KEY", "")
        self._gemini_model: str = "gemini-2.5-flash"

        self._local_model: str = ""

        self._nvidia_api_key: str = os.environ.get("NVIDIA_API_KEY", "")
        self._nvidia_model: str = "meta/llama-3.3-70b-instruct"
        self._nvidia_base_url: str = os.environ.get(
            "NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"
        )

        self._openrouter_api_key: str = os.environ.get("OPENROUTER_API_KEY", "")
        self._openrouter_model: str = "anthropic/claude-3.5-sonnet"
        self._openrouter_base_url: str = os.environ.get(
            "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
        )

        self._agentrouter_api_key: str = os.environ.get("AGENTROUTER_API_KEY", "")
        self._agentrouter_model: str = "gpt-6.1-sol"
        self._agentrouter_base_url: str = os.environ.get(
            "AGENTROUTER_BASE_URL", "https://agentrouter.org/v1/responses"
        )

        self._summarizer_provider: str = "gemini"
        self._summarizer_model: str = "gemini-2.5-flash"

        self._skill_creation_provider: str = ""
        self._skill_creation_model: str = ""

        # Separate Media Generation models (Image, Video, Music/Lyria, Audio/TTS)
        self._image_gen_provider: str = "gemini"
        self._image_gen_model: str = "imagen-4.0-generate-001"
        self._video_gen_provider: str = "gemini"
        self._video_gen_model: str = "veo-3.1-generate-preview"
        self._music_gen_provider: str = "gemini"
        self._music_gen_model: str = "lyria-3.5"
        self._audio_gen_provider: str = "gemini"
        self._audio_gen_model: str = "gemini-3.8-flash-tts"

        self._client: genai.Client | None = None
        self._nvidia_client: Optional[openai.AsyncOpenAI] = None
        self._openrouter_client: Optional[openai.AsyncOpenAI] = None

        # Multi-key profiles & ordered failover sequence
        self._key_profiles: list[dict[str, Any]] = []
        self._active_key_id: str = ""
        self._active_key_label: str = ""
        self._failover_sequence: list[dict[str, Any]] = []
        self._client_pool: dict[tuple[str, str, str], Any] = {}

        self._load_local_config()
        self._init_client()

    @staticmethod
    def _normalize_provider_name(provider: str) -> str:
        clean = str(provider or "").lower().strip()
        if "gliner" in clean:
            return "local_gliner"
        if "local" in clean or "gguf" in clean or "huggingface" in clean:
            return "local_gguf"
        if "agent" in clean or "router.org" in clean or "codex" in clean:
            return "agentrouter"
        if "openrouter" in clean:
            return "openrouter"
        if "nvidia" in clean or "nim" in clean:
            return "nvidia"
        return "gemini"

    @staticmethod
    def _resolve_default_local_model() -> str:
        try:
            from core.local_gguf_engine import get_local_gguf_engine
            return get_local_gguf_engine().resolve_model_id_for_role("llm")
        except Exception:
            return ""

    def set_key_profiles(self, profiles: Optional[list[dict[str, Any]]]) -> None:
        """Replace configured per-key profiles (supporting multiple keys & models per provider)."""
        normalized: list[dict[str, Any]] = []
        for idx, item in enumerate(profiles or []):
            if not isinstance(item, dict):
                continue
            prov = self._normalize_provider_name(item.get("provider", "gemini"))
            raw_models = item.get("models")
            models: list[str] = []
            if isinstance(raw_models, list):
                for m in raw_models:
                    m_str = str(m).strip()
                    if m_str and m_str not in models:
                        models.append(m_str)
            single_model = str(item.get("model") or "").strip()
            if single_model and single_model not in models:
                models.append(single_model)
            normalized.append({
                "id": str(item.get("id") or f"key_{prov}_{idx + 1}").strip(),
                "provider": prov,
                "label": str(item.get("label") or f"{prov.upper()} Key #{idx + 1}").strip(),
                "apiKey": str(item.get("apiKey") or item.get("api_key") or "").strip(),
                "baseUrl": str(item.get("baseUrl") or item.get("base_url") or "").strip(),
                "models": models,
            })
        self._key_profiles = normalized
        if self._active_key_id:
            match = self._find_key_profile(self._active_key_id)
            if match:
                self._active_key_label = match.get("label", "")

    def set_active_key_id(self, key_id: Optional[str]) -> None:
        """Bind active runtime key profile when provided."""
        clean_id = str(key_id or "").strip()
        self._active_key_id = clean_id
        prof = self._find_key_profile(clean_id)
        if prof:
            self._active_key_label = prof.get("label", "")
            prov = prof["provider"]
            self._provider = prov
            if prof.get("apiKey"):
                if prov == "agentrouter":
                    self._agentrouter_api_key = prof["apiKey"]
                elif prov == "openrouter":
                    self._openrouter_api_key = prof["apiKey"]
                elif prov == "nvidia":
                    self._nvidia_api_key = prof["apiKey"]
                else:
                    self._gemini_api_key = prof["apiKey"]
            if prof.get("baseUrl"):
                if prov == "agentrouter":
                    self._agentrouter_base_url = prof["baseUrl"]
                elif prov == "openrouter":
                    self._openrouter_base_url = prof["baseUrl"]
                elif prov == "nvidia":
                    self._nvidia_base_url = prof["baseUrl"]
            self._init_client()
        elif not clean_id:
            self._active_key_label = ""

    def set_failover_sequence(self, sequence: Optional[list[dict[str, Any]]]) -> None:
        """Replace ordered failover model sequence entries."""
        cleaned: list[dict[str, Any]] = []
        for idx, item in enumerate(sequence or []):
            if not isinstance(item, dict):
                continue
            prov = self._normalize_provider_name(item.get("provider", "gemini"))
            model = str(item.get("model") or "").strip()
            if not model:
                continue
            cleaned.append({
                "id": str(item.get("id") or f"seq_{idx + 1}").strip(),
                "keyId": str(item.get("keyId") or item.get("key_id") or "").strip(),
                "provider": prov,
                "model": model,
                "enabled": item.get("enabled", True) is not False,
            })
        self._failover_sequence = cleaned

    def _find_key_profile(self, key_id: str) -> Optional[dict[str, Any]]:
        if not key_id:
            return None
        for prof in self._key_profiles:
            if prof.get("id") == key_id:
                return prof
        return None

    def _load_local_config(self) -> None:
        """Load API keys, models, and provider from ~/.sam-config.json (or SAM_APP_HOME) if available."""
        try:
            try:
                from core.platform_utils import get_sam_config_path
                config_path = str(get_sam_config_path())
            except Exception:
                try:
                    from automations.store import get_sam_config_path
                    config_path = str(get_sam_config_path())
                except Exception:
                    config_path = os.path.expanduser("~/.sam-config.json")
            if os.path.isfile(config_path):
                with open(config_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)

                # Explicit provider
                if cfg.get("provider"):
                    self._provider = self._normalize_provider_name(str(cfg["provider"]))

                if cfg.get("localModel"):
                    self._local_model = str(cfg["localModel"]).strip()
                elif isinstance(cfg.get("localModelConfig"), dict) and cfg["localModelConfig"].get("defaultLlmModelId"):
                    self._local_model = str(cfg["localModelConfig"]["defaultLlmModelId"]).strip()

                # Dedicated keys
                if cfg.get("geminiApiKey"):
                    self._gemini_api_key = cfg["geminiApiKey"]
                if cfg.get("geminiModel"):
                    self._gemini_model = cfg["geminiModel"]

                if cfg.get("nvidiaApiKey"):
                    self._nvidia_api_key = cfg["nvidiaApiKey"]
                if cfg.get("nvidiaModel"):
                    self._nvidia_model = cfg["nvidiaModel"]
                if cfg.get("nvidiaBaseUrl"):
                    self._nvidia_base_url = cfg["nvidiaBaseUrl"]

                if cfg.get("openrouterApiKey"):
                    self._openrouter_api_key = cfg["openrouterApiKey"]
                if cfg.get("openrouterModel"):
                    self._openrouter_model = cfg["openrouterModel"]
                if cfg.get("openrouterBaseUrl"):
                    self._openrouter_base_url = cfg["openrouterBaseUrl"]

                if cfg.get("agentrouterApiKey"):
                    self._agentrouter_api_key = cfg["agentrouterApiKey"]
                if cfg.get("agentrouterModel"):
                    self._agentrouter_model = cfg["agentrouterModel"]
                if cfg.get("agentrouterBaseUrl"):
                    self._agentrouter_base_url = cfg["agentrouterBaseUrl"]

                if cfg.get("summarizerProvider"):
                    self._summarizer_provider = str(cfg["summarizerProvider"]).lower().strip()
                if cfg.get("summarizerModel"):
                    self._summarizer_model = cfg["summarizerModel"]

                if cfg.get("skillCreationProvider"):
                    self._skill_creation_provider = str(cfg["skillCreationProvider"]).lower().strip()
                if cfg.get("skillCreationModel"):
                    self._skill_creation_model = str(cfg["skillCreationModel"]).strip()

                if cfg.get("imageGenProvider"):
                    self._image_gen_provider = str(cfg["imageGenProvider"]).lower().strip()
                if cfg.get("imageGenModel"):
                    self._image_gen_model = str(cfg["imageGenModel"]).strip()
                if cfg.get("videoGenProvider"):
                    self._video_gen_provider = str(cfg["videoGenProvider"]).lower().strip()
                if cfg.get("videoGenModel"):
                    self._video_gen_model = str(cfg["videoGenModel"]).strip()
                if cfg.get("musicGenProvider"):
                    self._music_gen_provider = str(cfg["musicGenProvider"]).lower().strip()
                if cfg.get("musicGenModel"):
                    self._music_gen_model = str(cfg["musicGenModel"]).strip()
                if cfg.get("audioGenProvider"):
                    self._audio_gen_provider = str(cfg["audioGenProvider"]).lower().strip()
                if cfg.get("audioGenModel"):
                    self._audio_gen_model = str(cfg["audioGenModel"]).strip()

                # Backward compatibility for flat apiKey / model
                flat_key = cfg.get("apiKey") or cfg.get("api_key")
                if flat_key:
                    if flat_key.startswith("nvapi-"):
                        self._nvidia_api_key = flat_key
                        if not cfg.get("provider"):
                            self._provider = "nvidia"
                    elif flat_key.startswith("sk-or-"):
                        self._openrouter_api_key = flat_key
                        if not cfg.get("provider"):
                            self._provider = "openrouter"
                    elif flat_key.startswith("sk-"):
                        self._agentrouter_api_key = flat_key
                        if not cfg.get("provider"):
                            self._provider = "agentrouter"
                    elif not self._gemini_api_key:
                        self._gemini_api_key = flat_key

                flat_model = cfg.get("model")
                if flat_model:
                    if "sol" in flat_model.lower() or "gpt-6" in flat_model.lower():
                        self._agentrouter_model = flat_model
                        if not cfg.get("provider"):
                            self._provider = "agentrouter"
                    elif any(flat_model.startswith(p) for p in ["anthropic/", "deepseek/"]) and not cfg.get("provider"):
                        self._openrouter_model = flat_model
                        self._provider = "openrouter"
                    elif any(
                        flat_model.startswith(p)
                        for p in [
                            "meta/",
                            "nvidia/",
                            "mistralai/",
                            "deepseek-ai/",
                            "qwen/",
                        ]
                    ):
                        self._nvidia_model = flat_model
                        if not cfg.get("provider"):
                            self._provider = "nvidia"
                    else:
                        if self._provider == "local_gguf":
                            self._local_model = flat_model
                        else:
                            self._gemini_model = flat_model

                # Multi-key profiles & ordered failover sequence
                if isinstance(cfg.get("keyProfiles"), list):
                    self.set_key_profiles(cfg.get("keyProfiles"))
                if isinstance(cfg.get("modelFailoverSequence"), list):
                    self.set_failover_sequence(cfg.get("modelFailoverSequence"))
                active_kid = cfg.get("activeKeyId") or cfg.get("active_key_id")
                if active_kid:
                    self._active_key_id = str(active_kid).strip()
                    prof = self._find_key_profile(self._active_key_id)
                    if prof:
                        self._active_key_label = prof.get("label", "")
                        if not cfg.get("provider"):
                            self._provider = prof["provider"]
                        if prof.get("apiKey"):
                            p = prof["provider"]
                            if p == "agentrouter":
                                self._agentrouter_api_key = prof["apiKey"]
                            elif p == "openrouter":
                                self._openrouter_api_key = prof["apiKey"]
                            elif p == "nvidia":
                                self._nvidia_api_key = prof["apiKey"]
                            else:
                                self._gemini_api_key = prof["apiKey"]
                if not self._gemini_api_key:
                    for prof in self._key_profiles:
                        if prof.get("provider") == "gemini" and str(prof.get("apiKey") or "").strip():
                            self._gemini_api_key = str(prof["apiKey"]).strip()
                            break
                if not self._gemini_api_key and cfg.get("geminiLiveApiKey"):
                    self._gemini_api_key = str(cfg.get("geminiLiveApiKey") or "").strip()
        except Exception:
            pass

    def _init_client(self) -> None:
        """Initialize Google GenAI, OpenAI/NVIDIA, and OpenRouter clients with bounded timeouts."""
        if self._gemini_api_key:
            try:
                self._client = genai.Client(
                    api_key=self._gemini_api_key,
                    http_options=_build_gemini_http_options(),
                )
            except Exception:
                self._client = None

        if self._nvidia_api_key and openai:
            try:
                self._nvidia_client = openai.AsyncOpenAI(
                    base_url=self._nvidia_base_url.rstrip("/") + "/",
                    api_key=self._nvidia_api_key,
                    timeout=_build_openai_timeout(),
                    max_retries=0,
                )
            except Exception:
                self._nvidia_client = None

        if self._openrouter_api_key and openai:
            try:
                self._openrouter_client = openai.AsyncOpenAI(
                    base_url=self._openrouter_base_url.rstrip("/") + "/",
                    api_key=self._openrouter_api_key,
                    timeout=_build_openai_timeout(),
                    max_retries=0,
                    default_headers={
                        "HTTP-Referer": "https://sam-os.local",
                        "X-Title": "SAM OS",
                    },
                )
            except Exception:
                self._openrouter_client = None

    @property
    def provider(self) -> str:
        return self._provider

    @property
    def model(self) -> str:
        if self._provider == "local_gguf":
            return self._local_model or self._resolve_default_local_model() or "local_gguf"
        if self._provider == "agentrouter":
            return self._agentrouter_model
        elif self._provider == "openrouter":
            return self._openrouter_model
        elif self._provider == "nvidia":
            return self._nvidia_model
        return self._gemini_model

    @property
    def _model(self) -> str:
        return self.model

    @_model.setter
    def _model(self, val: str) -> None:
        self.set_model(val)

    @property
    def _api_key(self) -> str:
        if self._provider == "local_gguf":
            return "local"
        if self._provider == "agentrouter":
            return self._agentrouter_api_key
        elif self._provider == "openrouter":
            return self._openrouter_api_key
        elif self._provider == "nvidia":
            return self._nvidia_api_key
        return self._gemini_api_key

    @property
    def is_configured(self) -> bool:
        if self._provider == "local_gguf":
            return bool(self._local_model or self._resolve_default_local_model())
        if self._provider == "agentrouter":
            return bool(self._agentrouter_api_key)
        elif self._provider == "openrouter":
            return bool(self._openrouter_api_key and self._openrouter_client)
        elif self._provider == "nvidia":
            return bool(self._nvidia_api_key and self._nvidia_client)
        return bool(self._gemini_api_key and self._client)

    def set_provider(self, provider: str) -> None:
        """Switch active AI provider ('gemini' | 'nvidia' | 'openrouter' | 'agentrouter' | 'local_gguf')."""
        self._provider = self._normalize_provider_name(provider)
        self._init_client()

    def set_model(self, model: str, provider: Optional[str] = None) -> None:
        """Set active model, automatically inferring provider only when not explicitly given."""
        if provider is not None:
            target_provider = self._normalize_provider_name(provider)
            self._provider = target_provider
        else:
            target_provider = self._provider
            m_lower = model.lower()
            if "sol" in m_lower or "gpt-6" in m_lower or "agentrouter" in m_lower:
                target_provider = "agentrouter"
                self._provider = "agentrouter"
            elif (model.startswith("anthropic/") or model.startswith("openai/")) and target_provider not in ["agentrouter", "nvidia"]:
                target_provider = "openrouter"
                self._provider = "openrouter"
            elif any(
                model.startswith(p)
                for p in ["meta/", "nvidia/", "mistralai/", "deepseek-ai/", "qwen/"]
            ):
                target_provider = "nvidia"
                self._provider = "nvidia"
            elif model.startswith("gemini-"):
                target_provider = "gemini"
                self._provider = "gemini"

        if target_provider in ("local_gguf", "local_gliner"):
            self._local_model = model
        elif target_provider == "agentrouter":
            self._agentrouter_model = model
        elif target_provider == "openrouter":
            self._openrouter_model = model
        elif target_provider == "nvidia":
            self._nvidia_model = model
        else:
            self._gemini_model = model

    def set_api_key(self, key: str, provider: Optional[str] = None) -> None:
        """Set API key for the active or specified provider."""
        if provider is not None:
            target_provider = self._normalize_provider_name(provider)
            self._provider = target_provider
        else:
            target_provider = self._provider
            if key.startswith("sk-or-"):
                target_provider = "openrouter"
                self._provider = "openrouter"
            elif key.startswith("sk-") and not key.startswith("sk-or-") and target_provider not in ["openrouter", "gemini", "nvidia"]:
                target_provider = "agentrouter"
                self._provider = "agentrouter"
            elif key.startswith("nvapi-"):
                target_provider = "nvidia"
                self._provider = "nvidia"
            elif key.startswith("AIza"):
                target_provider = "gemini"
                self._provider = "gemini"

        if target_provider == "agentrouter":
            self._agentrouter_api_key = key
        elif target_provider == "openrouter":
            self._openrouter_api_key = key
        elif target_provider == "nvidia":
            self._nvidia_api_key = key
        else:
            self._gemini_api_key = key
        self._init_client()

    def set_base_url(self, base_url: str, provider: Optional[str] = None) -> None:
        """Set base URL for NVIDIA NIM, OpenRouter, or AgentRouter."""
        target_provider = self._normalize_provider_name(provider) if provider is not None else self._provider
        if base_url:
            cleaned = base_url.strip()
            if target_provider == "agentrouter" or (provider is None and "agentrouter" in cleaned):
                self._agentrouter_base_url = cleaned
            elif target_provider == "openrouter" or (provider is None and "openrouter" in cleaned):
                self._openrouter_base_url = cleaned
            else:
                self._nvidia_base_url = cleaned
            self._init_client()

    def is_provider_configured(self, provider: str) -> bool:
        if provider == "local_gguf":
            return bool(self._local_model or self._resolve_default_local_model())
        if provider == "gemini":
            return bool(self._gemini_api_key)
        elif provider == "openrouter":
            return bool(self._openrouter_api_key)
        elif provider == "agentrouter":
            return bool(self._agentrouter_api_key)
        elif provider == "nvidia":
            return bool(self._nvidia_api_key)
        return False

    def _default_base_url_for(self, provider: str) -> str:
        if provider == "agentrouter":
            return self._agentrouter_base_url
        if provider == "openrouter":
            return self._openrouter_base_url
        if provider == "nvidia":
            return self._nvidia_base_url
        return ""

    def _default_api_key_for(self, provider: str) -> str:
        if provider == "local_gguf":
            return "local"
        if provider == "agentrouter":
            return self._agentrouter_api_key
        if provider == "openrouter":
            return self._openrouter_api_key
        if provider == "nvidia":
            return self._nvidia_api_key
        return self._gemini_api_key

    def _default_model_for(self, provider: str) -> str:
        if provider == "local_gguf":
            return self._local_model or self._resolve_default_local_model()
        if provider == "agentrouter":
            return self._agentrouter_model
        if provider == "openrouter":
            return self._openrouter_model
        if provider == "nvidia":
            return self._nvidia_model
        return self._gemini_model

    def _get_or_create_client_for(self, provider: str, api_key: str, base_url: str = "") -> Any:
        """Return a cached SDK client for any (provider, api_key, base_url) tuple."""
        clean_key = (api_key or "").strip()
        if not clean_key:
            return None

        if provider == "gemini":
            if clean_key == self._gemini_api_key and self._client is not None:
                return self._client
            cache_key = ("gemini", clean_key, "")
            if cache_key not in self._client_pool:
                try:
                    self._client_pool[cache_key] = genai.Client(
                        api_key=clean_key,
                        http_options=_build_gemini_http_options(),
                    )
                except Exception:
                    return None
            return self._client_pool[cache_key]

        if provider in ("nvidia", "openrouter"):
            if not openai:
                return None
            eff_url = (base_url or self._default_base_url_for(provider)).rstrip("/") + "/"
            if (
                provider == "nvidia"
                and self._nvidia_client is not None
                and clean_key == self._nvidia_api_key
                and eff_url == self._nvidia_base_url.rstrip("/") + "/"
            ):
                return self._nvidia_client
            if (
                provider == "openrouter"
                and self._openrouter_client is not None
                and clean_key == self._openrouter_api_key
                and eff_url == self._openrouter_base_url.rstrip("/") + "/"
            ):
                return self._openrouter_client

            cache_key = (provider, clean_key, eff_url)
            if cache_key not in self._client_pool:
                try:
                    headers = (
                        {"HTTP-Referer": "https://sam-os.local", "X-Title": "SAM OS"}
                        if provider == "openrouter"
                        else None
                    )
                    self._client_pool[cache_key] = openai.AsyncOpenAI(
                        base_url=eff_url,
                        api_key=clean_key,
                        timeout=_build_openai_timeout(),
                        max_retries=0,
                        default_headers=headers,
                    )
                except Exception:
                    return None
            return self._client_pool[cache_key]

        return base_url or self._agentrouter_base_url

    def _build_execution_candidates(self) -> list[dict[str, str]]:
        """
        Build ordered execution targets starting with active target, followed by
        the configured failover sequence (or fallback configured providers if no sequence is set).
        """
        candidates: list[dict[str, str]] = []
        seen: set[tuple[str, str, str]] = set()

        def _add_candidate(
            provider: str,
            model: str,
            api_key: str,
            base_url: str = "",
            key_id: str = "",
            key_label: str = "",
        ) -> None:
            p = self._normalize_provider_name(provider)
            m = (model or "").strip()
            k = (api_key or "").strip()
            b = (base_url or self._default_base_url_for(p)).strip()
            if p == "local_gguf":
                k = k or "local"
            if not k or not m:
                return
            sig = (p, key_id or k, m)
            if sig in seen:
                return
            seen.add(sig)
            candidates.append({
                "provider": p,
                "model": m,
                "api_key": k,
                "base_url": b,
                "key_id": key_id,
                "key_label": key_label,
            })

        curr_prov = self._provider if self._provider in ("gemini", "openrouter", "agentrouter", "nvidia", "local_gguf") else "gemini"
        curr_model = self._default_model_for(curr_prov)
        curr_key = self._default_api_key_for(curr_prov)
        curr_base = self._default_base_url_for(curr_prov)
        curr_key_id = ""
        curr_key_label = ""

        if self._active_key_id:
            active_prof = self._find_key_profile(self._active_key_id)
            if active_prof and active_prof.get("provider") == curr_prov and active_prof.get("apiKey"):
                curr_key = active_prof["apiKey"]
                curr_base = active_prof.get("baseUrl") or curr_base
                curr_key_id = active_prof.get("id", "")
                curr_key_label = active_prof.get("label", "")

        _add_candidate(curr_prov, curr_model, curr_key, curr_base, curr_key_id, curr_key_label)

        if self._failover_sequence:
            for seq in self._failover_sequence:
                if not seq.get("enabled", True):
                    continue
                seq_prov = self._normalize_provider_name(seq.get("provider", "gemini"))
                seq_model = str(seq.get("model") or "").strip()
                seq_key_id = str(seq.get("keyId") or "").strip()
                prof = self._find_key_profile(seq_key_id) if seq_key_id else None
                if prof and prof.get("apiKey"):
                    seq_prov = prof["provider"]
                    seq_key = prof["apiKey"]
                    seq_base = prof.get("baseUrl") or self._default_base_url_for(seq_prov)
                    seq_label = prof.get("label", "")
                else:
                    seq_key = self._default_api_key_for(seq_prov)
                    seq_base = self._default_base_url_for(seq_prov)
                    seq_label = ""
                _add_candidate(seq_prov, seq_model, seq_key, seq_base, seq_key_id, seq_label)
        else:
            # No explicit failover sequence saved yet: try other models/profiles on active provider first, then others
            for prof in self._key_profiles:
                if prof.get("apiKey") and prof.get("models"):
                    for pm in prof["models"]:
                        _add_candidate(
                            prof["provider"],
                            pm,
                            prof["apiKey"],
                            prof.get("baseUrl", ""),
                            prof.get("id", ""),
                            prof.get("label", ""),
                        )
            for p in ["gemini", "openrouter", "agentrouter", "nvidia"]:
                if self.is_provider_configured(p):
                    _add_candidate(
                        p,
                        self._default_model_for(p),
                        self._default_api_key_for(p),
                        self._default_base_url_for(p),
                    )

        return candidates

    def _snapshot_active_target(self) -> dict[str, Any]:
        return {
            "provider": self._provider,
            "active_key_id": self._active_key_id,
            "active_key_label": self._active_key_label,
            "gemini_key": self._gemini_api_key,
            "gemini_model": self._gemini_model,
            "local_model": self._local_model,
            "nvidia_key": self._nvidia_api_key,
            "nvidia_model": self._nvidia_model,
            "nvidia_base": self._nvidia_base_url,
            "openrouter_key": self._openrouter_api_key,
            "openrouter_model": self._openrouter_model,
            "openrouter_base": self._openrouter_base_url,
            "agentrouter_key": self._agentrouter_api_key,
            "agentrouter_model": self._agentrouter_model,
            "agentrouter_base": self._agentrouter_base_url,
        }

    def _restore_active_target(self, snap: dict[str, Any]) -> None:
        self._provider = snap["provider"]
        self._active_key_id = snap["active_key_id"]
        self._active_key_label = snap["active_key_label"]
        self._gemini_api_key = snap["gemini_key"]
        self._gemini_model = snap["gemini_model"]
        self._local_model = snap.get("local_model", self._local_model)
        self._nvidia_api_key = snap["nvidia_key"]
        self._nvidia_model = snap["nvidia_model"]
        self._nvidia_base_url = snap["nvidia_base"]
        self._openrouter_api_key = snap["openrouter_key"]
        self._openrouter_model = snap["openrouter_model"]
        self._openrouter_base_url = snap["openrouter_base"]
        self._agentrouter_api_key = snap["agentrouter_key"]
        self._agentrouter_model = snap["agentrouter_model"]
        self._agentrouter_base_url = snap["agentrouter_base"]

    def _apply_active_target(self, target: dict[str, str]) -> None:
        """Promote a working candidate to active runtime state (without clearing user's monkeypatched clients unless key changed)."""
        p = target["provider"]
        m = target["model"]
        k = target["api_key"]
        b = target.get("base_url", "")
        self._provider = p
        self._active_key_id = target.get("key_id", "")
        self._active_key_label = target.get("key_label", "")
        if p == "local_gguf":
            self._local_model = m
        elif p == "agentrouter":
            self._agentrouter_model = m
            if k:
                self._agentrouter_api_key = k
            if b:
                self._agentrouter_base_url = b
        elif p == "openrouter":
            self._openrouter_model = m
            if k and k != self._openrouter_api_key:
                self._openrouter_api_key = k
                self._openrouter_client = self._get_or_create_client_for("openrouter", k, b)
            if b:
                self._openrouter_base_url = b
        elif p == "nvidia":
            self._nvidia_model = m
            if k and k != self._nvidia_api_key:
                self._nvidia_api_key = k
                self._nvidia_client = self._get_or_create_client_for("nvidia", k, b)
            if b:
                self._nvidia_base_url = b
        else:
            self._gemini_model = m
            if k and k != self._gemini_api_key:
                self._gemini_api_key = k
                self._client = self._get_or_create_client_for("gemini", k)

    async def _call_provider_generate(
        self,
        provider: str,
        prompt: str,
        system_instruction: str = "",
        thinking_budget: Optional[int] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> str:
        if provider == "local_gguf":
            from core.local_gguf_engine import get_local_gguf_engine
            return await get_local_gguf_engine().generate_text(
                prompt=prompt,
                system_instruction=system_instruction,
                model_id=model or self._local_model,
                role="llm",
            )
        if provider == "agentrouter":
            return await self._generate_agentrouter(prompt, system_instruction, model=model, api_key=api_key, base_url=base_url)
        elif provider == "openrouter":
            return await self._generate_openrouter(prompt, system_instruction, model=model, api_key=api_key, base_url=base_url)
        elif provider == "nvidia":
            return await self._generate_nvidia(prompt, system_instruction, model=model, api_key=api_key, base_url=base_url)
        return await self._generate_gemini(
            prompt, system_instruction, thinking_budget=thinking_budget, model=model, api_key=api_key
        )

    async def generate(
        self,
        prompt: str,
        system_instruction: str = "",
        thinking_budget: Optional[int] = None,
        on_model_switch: Optional[Callable[[dict[str, Any]], Any]] = None,
        persist_switch: bool = True,
    ) -> str:
        """
        Generate response using active provider/model/key and auto-failover sequence.
        When multiple candidates exist, switches instantly to the next model on error.
        """
        candidates = self._build_execution_candidates()
        if not candidates:
            return "⚠️ No AI provider or API key is configured. Please open Configurations to add a key and model."

        snap = self._snapshot_active_target()
        initial_prov = snap["provider"]
        initial_model = self._default_model_for(initial_prov)
        last_error = ""
        attempts_per_target = 1 if len(candidates) > 1 else 2
        per_attempt_timeout = (
            _CANDIDATE_FAILOVER_TIMEOUT_SECONDS if len(candidates) > 1 else _SINGLE_CANDIDATE_TIMEOUT_SECONDS
        )

        for c_idx, cand in enumerate(candidates):
            provider = cand["provider"]
            model = cand["model"]
            if c_idx > 0 and on_model_switch:
                prev_c = candidates[c_idx - 1]
                on_model_switch({
                    "from_provider": prev_c["provider"],
                    "from_model": prev_c["model"],
                    "provider": provider,
                    "model": model,
                    "key_id": cand.get("key_id", ""),
                    "key_label": cand.get("key_label", ""),
                    "reason": last_error[:180],
                    "attempt_index": c_idx + 1,
                    "total_candidates": len(candidates),
                })

            for attempt in range(1, attempts_per_target + 1):
                try:
                    res = await asyncio.wait_for(
                        self._call_provider_generate(
                            provider,
                            prompt,
                            system_instruction,
                            thinking_budget=thinking_budget,
                            model=model,
                            api_key=cand["api_key"],
                            base_url=cand.get("base_url", ""),
                        ),
                        timeout=per_attempt_timeout,
                    )
                    if res and not str(res).startswith("⚠️"):
                        if c_idx > 0:
                            logger.info(
                                f"Auto-switched from {initial_prov}/{initial_model} to {provider}/{model}."
                            )
                            if persist_switch:
                                self._apply_active_target(cand)
                            else:
                                self._restore_active_target(snap)
                        return res
                    last_error = str(res or f"⚠️ {provider}/{model} returned an empty response.")
                except asyncio.TimeoutError:
                    last_error = f"⚠️ {provider}/{model} timed out after {per_attempt_timeout:.0f}s."
                except Exception as e:
                    last_error = f"Error calling {provider}/{model}: {str(e)}"

                logger.warning(
                    f"Target '{provider}/{model}' attempt {attempt}/{attempts_per_target} failed: {last_error[:150]}."
                )
                if attempt == 1 and attempts_per_target > 1:
                    await asyncio.sleep(0.8)

        self._restore_active_target(snap)
        return last_error or "⚠️ All AI models in your failover sequence failed to generate a response."

    async def generate_turn(
        self,
        messages: list[dict],
        system_instruction: str = "",
        tool_schemas: Optional[list[dict]] = None,
        thinking_budget: Optional[int] = None,
        temperature: float = 0.5,
        on_model_switch: Optional[Callable[[dict[str, Any]], Any]] = None,
    ) -> dict:
        """
        Multi-turn KV-cache-friendly generation with instant failover across keys & models.
        Returns: {"text", "tool_calls", "raw_content", "provider", "model", "key_id", "key_label", "switched", "attempts", "error"}
        """
        required_modalities: set[str] = {
            str(att.get("media_type") or "").strip().lower()
            for m in messages
            if isinstance(m, dict)
            for att in (m.get("media_attachments") or [])
            if isinstance(att, dict) and att.get("media_type")
        }

        candidates = self._build_execution_candidates()
        if required_modalities and candidates:
            try:
                from automation.media_inspector import supports_native_modality
            except ImportError:
                from backend.automation.media_inspector import supports_native_modality
            primary = candidates[0]
            missing_primary = [
                mt for mt in sorted(required_modalities)
                if not supports_native_modality(primary.get("provider", ""), primary.get("model", ""), mt)
            ]
            if missing_primary:
                m_str = ", ".join(missing_primary)
                return {
                    "text": "",
                    "tool_calls": [],
                    "raw_content": None,
                    "provider": primary.get("provider", self._provider),
                    "model": primary.get("model", self.model),
                    "key_id": primary.get("key_id", self._active_key_id),
                    "key_label": primary.get("key_label", self._active_key_label),
                    "switched": False,
                    "attempts": [],
                    "error": (
                        f"⚠️ Active model '{primary.get('provider')}/{primary.get('model')}' does not support "
                        f"native {m_str} input. Switch to a native {m_str} model."
                    ),
                }
            candidates = [
                c for c in candidates
                if all(
                    supports_native_modality(c.get("provider", ""), c.get("model", ""), mt)
                    for mt in required_modalities
                )
            ]

        if not candidates:
            return {
                "text": "",
                "tool_calls": [],
                "raw_content": None,
                "provider": self._provider,
                "model": self.model,
                "key_id": self._active_key_id,
                "key_label": self._active_key_label,
                "switched": False,
                "attempts": [],
                "error": "⚠️ No AI provider or API key is configured. Please add an API key & model in Configurations.",
            }

        snap = self._snapshot_active_target()
        initial_prov = snap["provider"]
        initial_model = self._default_model_for(initial_prov)
        last_err = ""
        attempts_log: list[dict[str, str]] = []
        attempts_per_target = 1 if len(candidates) > 1 else 2
        per_attempt_timeout = (
            _CANDIDATE_FAILOVER_TIMEOUT_SECONDS if len(candidates) > 1 else _SINGLE_CANDIDATE_TIMEOUT_SECONDS
        )
        if required_modalities & {"video", "audio"}:
            per_attempt_timeout = max(per_attempt_timeout, 120.0)

        for c_idx, cand in enumerate(candidates):
            provider = cand["provider"]
            model = cand["model"]
            key_id = cand.get("key_id", "")
            key_label = cand.get("key_label", "")
            api_key = cand["api_key"]
            base_url = cand.get("base_url", "")

            if c_idx > 0 and on_model_switch:
                prev_c = candidates[c_idx - 1]
                on_model_switch({
                    "from_provider": prev_c["provider"],
                    "from_model": prev_c["model"],
                    "provider": provider,
                    "model": model,
                    "key_id": key_id,
                    "key_label": key_label,
                    "reason": last_err[:180],
                    "attempt_index": c_idx + 1,
                    "total_candidates": len(candidates),
                })

            for attempt in range(1, attempts_per_target + 1):
                try:
                    if provider == "local_gguf":
                        from core.local_gguf_engine import get_local_gguf_engine
                        call_coro = get_local_gguf_engine().generate_turn(
                            messages=messages,
                            system_instruction=system_instruction,
                            tool_schemas=tool_schemas,
                            temperature=temperature,
                            model_id=model or self._local_model,
                        )
                    elif provider == "gemini":
                        call_coro = self._generate_turn_gemini(
                            messages,
                            system_instruction,
                            tool_schemas,
                            thinking_budget,
                            temperature,
                            model=model,
                            api_key=api_key,
                        )
                    elif provider in ("openrouter", "nvidia"):
                        call_coro = self._generate_turn_openai_compat(
                            provider,
                            messages,
                            system_instruction,
                            tool_schemas,
                            temperature,
                            model=model,
                            api_key=api_key,
                            base_url=base_url,
                        )
                    else:
                        call_coro = self._generate_turn_agentrouter(
                            messages,
                            system_instruction,
                            model=model,
                            api_key=api_key,
                            base_url=base_url,
                        )

                    res = await asyncio.wait_for(call_coro, timeout=per_attempt_timeout)

                    if not res.get("error"):
                        if c_idx > 0:
                            logger.info(
                                f"Auto-switched turn call from {initial_prov}/{initial_model} to {provider}/{model}."
                            )
                            self._apply_active_target(cand)
                        res.setdefault("model", model)
                        res["key_id"] = key_id
                        res["key_label"] = key_label
                        res["switched"] = c_idx > 0
                        res["attempts"] = attempts_log
                        return res
                    last_err = str(res["error"])
                except asyncio.TimeoutError:
                    last_err = f"⚠️ {provider}/{model} timed out after {per_attempt_timeout:.0f}s."
                except Exception as e:
                    last_err = f"Error calling {provider}/{model}: {e}"

                attempts_log.append({
                    "provider": provider,
                    "model": model,
                    "key_label": key_label,
                    "error": last_err[:240],
                })
                logger.warning(
                    f"Turn call '{provider}/{model}' attempt {attempt}/{attempts_per_target} failed: {last_err[:150]}"
                )
                if attempt == 1 and attempts_per_target > 1:
                    await asyncio.sleep(0.8)

        self._restore_active_target(snap)
        tried_summary = " → ".join(
            f"{a['provider']}/{a['model']}" + (f" ({a['key_label']})" if a.get("key_label") else "")
            for a in attempts_log
        )
        final_error = last_err or "⚠️ All AI models failed to generate a turn response."
        if len(attempts_log) > 1:
            final_error = f"{final_error}\n\nTried failover sequence: {tried_summary}"

        return {
            "text": "",
            "tool_calls": [],
            "raw_content": None,
            "provider": initial_prov,
            "model": initial_model,
            "key_id": snap["active_key_id"],
            "key_label": snap["active_key_label"],
            "switched": False,
            "attempts": attempts_log,
            "error": final_error,
        }

    def supports_modality(self, media_type: str) -> bool:
        """Return True iff the currently active provider/model natively supports `media_type`."""
        try:
            from automation.media_inspector import supports_native_modality
        except ImportError:
            from backend.automation.media_inspector import supports_native_modality
        return supports_native_modality(self._provider, self.model, media_type)

    async def generate_summary(
        self,
        user_message: str,
        accumulated_steps: list,
        custom_provider: Optional[str] = None,
        custom_model: Optional[str] = None,
        chat_history: Optional[list] = None,
        candidate_answer: Optional[str] = None,
    ) -> str:
        """
        Uses the configured summarization model to produce a structured, high-value final answer
        and executive work summary for Dev from the full task execution logs and conversation history.
        """
        formatted_log_lines = []
        for s in accumulated_steps:
            step_num = s.get("step_num") or len(formatted_log_lines) + 1
            action = s.get("action") or s.get("command") or "Tool Step"
            result = s.get("result") or s.get("data") or "Completed"
            status = "SUCCESS" if s.get("success") is not False else "FAILED"
            formatted_log_lines.append(f"Step #{step_num} [{status}] {action}\nOutput/Remarks:\n{str(result)[:4000]}")

        steps_text = "\n---\n".join(formatted_log_lines) if formatted_log_lines else "(No tool actions taken)"

        # Format conversation history so the summarizer understands the whole chat context
        chat_lines = []
        if chat_history:
            for chat in chat_history[-10:]:
                sender = chat.get("sender") or chat.get("role") or "User"
                msg = chat.get("message") or chat.get("text") or chat.get("content") or ""
                t_stamp = chat.get("timestamp") or ""
                if msg:
                    chat_lines.append(f"[{sender}{f' @ {t_stamp}' if t_stamp else ''}]: {msg}")
        chat_history_text = "\n".join(chat_lines) if chat_lines else "(No prior chat history)"

        preliminary_text = f"\nSAM's Initial Working Remarks:\n{candidate_answer}\n" if candidate_answer else ""

        summary_prompt = (
            f"Conversation History (Whole Chat Context):\n"
            f"{chat_history_text}\n\n"
            f"Dev's Active Request:\n\"{user_message}\"\n\n"
            f"Chronological Execution Log of Autonomous Actions Taken by SAM:\n"
            f"{steps_text}\n"
            f"{preliminary_text}\n"
            "INSTRUCTIONS FOR YOUR FINAL ANSWER:\n"
            "You are SAM, Dev's sharp, chill, fiercely loyal female AI agent and best friend.\n"
            "Dev needs a crystal-clear, comprehensive, beautifully structured final response so he doesn't have to inspect raw command logs:\n"
            "1. Executive Answer: Direct, confident answer to Dev's goal. Zero performative filler.\n"
            "2. Factual Integrity & Real Telemetry: Base your report strictly on the REAL data, outputs, and numbers discovered in the execution log above. NEVER invent, fabricate, or assume fictional system configurations, fictional applications, or fake metrics. If the logs show open windows, browser tabs, memory usage, uptime, or process lists, report those EXACT values.\n"
            "3. What Was Accomplished / Found: Clean bullet points or markdown tables summarizing key findings, exact numbers/telemetry, leads, files created/modified, or apps/processes identified.\n"
            "4. Blockers / Diagnostics (if any steps failed): Clearly explain what happened (e.g. host unreachable, missing credentials) and what you or Dev should do next.\n"
            "5. Next Steps: Actionable recommendations.\n"
            "Format your answer with clean Markdown: headers, bold highlights, bullet points, code blocks, and markdown tables where appropriate."
        )

        target_provider = custom_provider or getattr(self, "_summarizer_provider", None) or self._provider
        if target_provider == "same_as_active":
            target_provider = self._provider

        try:
            summary = await self._call_provider_generate(target_provider, summary_prompt, system_instruction="You are SAM's Executive Task Reporter.")
            if summary and not str(summary).startswith("⚠️"):
                return summary
        except Exception as e:
            logger.warning(f"Summarizer failed on {target_provider}: {str(e)}")

        return await self.generate(summary_prompt, system_instruction="You are SAM's Executive Task Reporter.")

    def _build_gemini_thinking_config(
        self,
        thinking_budget: Optional[int],
        model: Optional[str] = None,
        include_thoughts: bool = False,
    ) -> Optional[types.ThinkingConfig]:
        if thinking_budget is None:
            return None
        m_low = ((model or self._gemini_model) or "").lower()
        if any(tag in m_low for tag in ("2.5", "3.", "thinking")):
            try:
                if include_thoughts:
                    try:
                        return types.ThinkingConfig(
                            thinking_budget=int(thinking_budget),
                            include_thoughts=True,
                        )
                    except Exception:
                        pass
                return types.ThinkingConfig(thinking_budget=int(thinking_budget))
            except Exception:
                return None
        return None

    async def _generate_gemini(
        self,
        prompt: str,
        system_instruction: str = "",
        thinking_budget: Optional[int] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> str:
        eff_key = api_key if api_key is not None else self._gemini_api_key
        eff_model = model or self._gemini_model
        client = self._get_or_create_client_for("gemini", eff_key) if eff_key else self._client
        if not eff_key or not client:
            return "⚠️ Gemini API key not configured. Please set your API key in the configuration drawer."

        eff_prompt = prompt
        eff_sys = system_instruction or None
        is_gemma = "gemma" in str(eff_model or "").lower()
        if is_gemma and eff_sys:
            eff_prompt = f"{eff_sys}\n\n{prompt}"
            eff_sys = None

        t_cfg = None if is_gemma else self._build_gemini_thinking_config(thinking_budget, model=eff_model)
        try:
            config = types.GenerateContentConfig(
                system_instruction=eff_sys,
                temperature=0.6,
                max_output_tokens=8192,
                thinking_config=t_cfg,
            )
            response = await client.aio.models.generate_content(
                model=eff_model,
                contents=eff_prompt,
                config=config,
            )
            return response.text or ""
        except Exception as e:
            if (t_cfg is not None and _is_gemini_thinking_config_error(e)) or (is_gemma and eff_sys is not None):
                try:
                    fallback_prompt = f"{eff_sys}\n\n{eff_prompt}" if eff_sys else eff_prompt
                    fallback_cfg = types.GenerateContentConfig(
                        temperature=0.6,
                        max_output_tokens=8192,
                    )
                    response = await client.aio.models.generate_content(
                        model=eff_model,
                        contents=fallback_prompt,
                        config=fallback_cfg,
                    )
                    return response.text or ""
                except Exception as e2:
                    return f"⚠️ Gemini API error ({eff_model}): {str(e2)}"
            return f"⚠️ Gemini API error ({eff_model}): {str(e)}"

    async def _generate_turn_gemini(
        self,
        messages: list[dict],
        system_instruction: str = "",
        tool_schemas: Optional[list[dict]] = None,
        thinking_budget: Optional[int] = None,
        temperature: float = 0.5,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> dict:
        eff_key = api_key if api_key is not None else self._gemini_api_key
        eff_model = model or self._gemini_model
        client = self._get_or_create_client_for("gemini", eff_key) if eff_key else self._client
        if not eff_key or not client:
            return {
                "text": "",
                "tool_calls": [],
                "raw_content": None,
                "provider": "gemini",
                "model": eff_model,
                "error": "⚠️ Gemini API key not configured.",
            }

        contents: list[types.Content] = []
        uploaded_temp_files: list[Any] = []
        last_model_had_raw_fc = False
        try:
            for msg in messages:
                role = msg.get("role", "user")
                if role == "user":
                    last_model_had_raw_fc = False
                    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=str(msg.get("text", "")))]))
                elif role == "model":
                    if isinstance(msg.get("raw_content"), types.Content):
                        raw_c = msg["raw_content"]
                        contents.append(raw_c)
                        last_model_had_raw_fc = any(
                            getattr(p, "function_call", None) is not None for p in (getattr(raw_c, "parts", None) or [])
                        )
                    else:
                        last_model_had_raw_fc = False
                        txt = str(msg.get("text") or "").strip()
                        calls = msg.get("tool_calls") or []
                        if calls:
                            # Prior turn came from a non-Gemini provider without Gemini thought_signature;
                            # represent as plain text so Gemini 3.x does not reject unsigned function_call parts.
                            call_lines = "\n".join(
                                f"[Called tool {tc.get('name')} with args {json.dumps(tc.get('args') or {}, ensure_ascii=False)}]"
                                for tc in calls
                            )
                            combined = f"{txt}\n{call_lines}".strip() if txt else call_lines
                            contents.append(types.Content(role="model", parts=[types.Part.from_text(text=combined)]))
                        elif txt:
                            contents.append(types.Content(role="model", parts=[types.Part.from_text(text=txt)]))
                elif role == "tool":
                    responses = msg.get("responses") or []
                    media_atts = [
                        att for att in (msg.get("media_attachments") or [])
                        if isinstance(att, dict) and att.get("path")
                    ]
                    media_parts: list[types.Part] = []
                    has_av_media = False
                    for att in media_atts:
                        fpath = str(att["path"])
                        mime_t = str(att.get("mime_type") or "application/octet-stream")
                        mtype_att = str(att.get("media_type") or "").lower()
                        sz = int(att.get("size_bytes") or (os.path.getsize(fpath) if os.path.exists(fpath) else 0))
                        if os.path.exists(fpath):
                            if mtype_att in ("video", "audio"):
                                has_av_media = True
                            if sz <= 12 * 1024 * 1024 and mtype_att != "video":
                                with open(fpath, "rb") as mf:
                                    media_parts.append(types.Part.from_bytes(data=mf.read(), mime_type=mime_t))
                            elif sz <= 10 * 1024 * 1024:
                                with open(fpath, "rb") as mf:
                                    media_parts.append(types.Part.from_bytes(data=mf.read(), mime_type=mime_t))
                            else:
                                from automation.media_inspector import _get_or_upload_gemini_file, _make_media_genai_client
                                media_cli = _make_media_genai_client(eff_key)
                                try:
                                    up_file = await _get_or_upload_gemini_file(media_cli, fpath, eff_key)
                                    media_parts.append(up_file)
                                except Exception as up_err:
                                    return {
                                        "text": "",
                                        "tool_calls": [],
                                        "raw_content": None,
                                        "provider": "gemini",
                                        "model": eff_model,
                                        "error": f"⚠️ Gemini media upload failed for {att.get('file_name', fpath)}: {up_err}",
                                    }
                            q_hint = str(att.get("query") or "").strip()
                            cap = f"[Direct Media Attached: {att.get('file_name', os.path.basename(fpath))} ({att.get('media_type', 'media')}, {mime_t})]"
                            if q_hint:
                                cap += f" Requested focus: {q_hint}"
                            media_parts.append(types.Part.from_text(text=cap))

                    if last_model_had_raw_fc:
                        t_parts = []
                        for resp in responses:
                            t_parts.append(
                                types.Part.from_function_response(
                                    name=str(resp["name"]),
                                    response={"result": str(resp.get("result", ""))},
                                )
                            )
                        combined_parts = [*t_parts, *media_parts]
                        if combined_parts:
                            # Google Gemini generate_content requires role='user' (never role='tool') for function_response parts
                            contents.append(types.Content(role="user", parts=combined_parts))
                    else:
                        txt_resps = "\n".join(
                            f"[Tool Output `{resp.get('name')}`]:\n{resp.get('result', '')}"
                            for resp in responses
                        )
                        combined_parts = []
                        if txt_resps:
                            combined_parts.append(types.Part.from_text(text=txt_resps))
                        combined_parts.extend(media_parts)
                        if combined_parts:
                            contents.append(types.Content(role="user", parts=combined_parts))
                    last_model_had_raw_fc = False

            gemini_tools = None
            if tool_schemas:
                decls = [
                    types.FunctionDeclaration(
                        name=t["name"],
                        description=t.get("description", ""),
                        parameters_json_schema=t.get("parameters", {"type": "object", "properties": {}}),
                    )
                    for t in tool_schemas
                ]
                gemini_tools = [types.Tool(function_declarations=decls)]

            is_gemma = "gemma" in str(eff_model or "").lower()
            eff_sys = system_instruction if (system_instruction and not is_gemma) else None
            if is_gemma and system_instruction and contents and contents[0].role == "user":
                first_txt = contents[0].parts[0].text if contents[0].parts else ""
                contents[0] = types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=f"{system_instruction}\n\n{first_txt}")],
                )
            t_cfg = None if is_gemma else self._build_gemini_thinking_config(
                thinking_budget, model=eff_model, include_thoughts=True
            )
            config = types.GenerateContentConfig(
                system_instruction=eff_sys,
                tools=gemini_tools,
                temperature=temperature,
                max_output_tokens=8192,
                thinking_config=t_cfg,
            )

            try:
                response = await client.aio.models.generate_content(
                    model=eff_model,
                    contents=contents,
                    config=config,
                )
            except Exception as e:
                if t_cfg is not None and _is_gemini_thinking_config_error(e):
                    try:
                        config = types.GenerateContentConfig(
                            system_instruction=system_instruction if system_instruction else None,
                            tools=gemini_tools,
                            temperature=temperature,
                            max_output_tokens=8192,
                        )
                        response = await client.aio.models.generate_content(
                            model=eff_model,
                            contents=contents,
                            config=config,
                        )
                    except Exception as e2:
                        return {"text": "", "tool_calls": [], "raw_content": None, "provider": "gemini", "model": eff_model, "error": f"⚠️ Gemini API error ({eff_model}): {e2}"}
                else:
                    return {"text": "", "tool_calls": [], "raw_content": None, "provider": "gemini", "model": eff_model, "error": f"⚠️ Gemini API error ({eff_model}): {e}"}

            raw_content = None
            text_parts: list[str] = []
            thought_parts: list[str] = []
            tool_calls: list[dict] = []
            usage_meta = getattr(response, "usage_metadata", None)
            prompt_tokens = int(getattr(usage_meta, "prompt_token_count", 0) or 0)

            finish_reason_str = ""
            candidates = getattr(response, "candidates", None) or []
            if candidates:
                fr = getattr(candidates[0], "finish_reason", None)
                finish_reason_str = str(getattr(fr, "value", fr) or "")
                if getattr(candidates[0], "content", None):
                    raw_content = candidates[0].content
                    for idx, part in enumerate(getattr(raw_content, "parts", None) or []):
                        fc = getattr(part, "function_call", None)
                        if fc and getattr(fc, "name", None):
                            args_dict = dict(fc.args) if getattr(fc, "args", None) else {}
                            tool_calls.append({
                                "id": getattr(fc, "id", None) or f"call_{idx}_{fc.name}",
                                "name": str(fc.name),
                                "args": args_dict,
                            })
                        elif getattr(part, "text", None) and getattr(part, "thought", False):
                            thought_parts.append(str(part.text))
                        elif getattr(part, "text", None):
                            text_parts.append(str(part.text))
            elif getattr(response, "text", None):
                text_parts.append(str(response.text))

            final_text = "\n".join(text_parts).strip()
            has_any_av = any(
                str(att.get("media_type") or "").lower() in ("video", "audio")
                for m in messages
                if isinstance(m, dict)
                for att in (m.get("media_attachments") or [])
                if isinstance(att, dict)
            )
            if not has_any_av and not final_text and not tool_calls and ("MALFORMED" in finish_reason_str.upper() or gemini_tools):
                try:
                    retry_contents = list(contents) + [
                        types.Content(
                            role="user",
                            parts=[
                                types.Part.from_text(
                                    text=(
                                        f"[SYSTEM TOOL-CALL CORRECTION]: Your previous model turn returned empty "
                                        f"(finish_reason={finish_reason_str or 'EMPTY'}). Call the required tool using clean "
                                        f"structured JSON arguments matching the parameter schema (prefer structured fields over "
                                        f"nested JSON strings), or return a concise direct final answer."
                                    )
                                )
                            ],
                        )
                    ]
                    retry_t_cfg = None if is_gemma else self._build_gemini_thinking_config(
                        512, model=eff_model, include_thoughts=True
                    )
                    retry_cfg = types.GenerateContentConfig(
                        system_instruction=eff_sys,
                        tools=gemini_tools,
                        temperature=min(float(temperature), 0.3),
                        max_output_tokens=8192,
                        thinking_config=retry_t_cfg,
                    )
                    retry_resp = await client.aio.models.generate_content(
                        model=eff_model,
                        contents=retry_contents,
                        config=retry_cfg,
                    )
                    r_cands = getattr(retry_resp, "candidates", None) or []
                    if r_cands:
                        fr2 = getattr(r_cands[0], "finish_reason", None)
                        finish_reason_str = str(getattr(fr2, "value", fr2) or finish_reason_str)
                        if getattr(r_cands[0], "content", None):
                            raw_content = r_cands[0].content
                            for idx, part in enumerate(getattr(raw_content, "parts", None) or []):
                                fc = getattr(part, "function_call", None)
                                if fc and getattr(fc, "name", None):
                                    args_dict = dict(fc.args) if getattr(fc, "args", None) else {}
                                    tool_calls.append({
                                        "id": getattr(fc, "id", None) or f"call_{idx}_{fc.name}",
                                        "name": str(fc.name),
                                        "args": args_dict,
                                    })
                                elif getattr(part, "text", None) and getattr(part, "thought", False):
                                    thought_parts.append(str(part.text))
                                elif getattr(part, "text", None):
                                    text_parts.append(str(part.text))
                    elif getattr(retry_resp, "text", None):
                        text_parts.append(str(retry_resp.text))
                    final_text = "\n".join(text_parts).strip()
                    r_usage = getattr(retry_resp, "usage_metadata", None)
                    if r_usage and int(getattr(r_usage, "prompt_token_count", 0) or 0) > 0:
                        prompt_tokens = int(getattr(r_usage, "prompt_token_count", 0) or 0)
                except Exception as retry_err:
                    logger.warning(f"[GeminiClient] Empty/malformed turn retry failed: {retry_err}")

            thoughts_joined = "\n".join(thought_parts).strip()
            if not final_text and not tool_calls:
                return {
                    "text": "",
                    "thoughts": thoughts_joined,
                    "tool_calls": [],
                    "raw_content": raw_content,
                    "provider": "gemini",
                    "model": eff_model,
                    "prompt_tokens": prompt_tokens,
                    "finish_reason": finish_reason_str,
                    "error": f"⚠️ Gemini returned empty/thought-only response ({eff_model}, finish_reason={finish_reason_str or 'EMPTY'}).",
                }

            return {
                "text": final_text,
                "thoughts": thoughts_joined,
                "tool_calls": tool_calls,
                "raw_content": raw_content,
                "provider": "gemini",
                "model": eff_model,
                "prompt_tokens": prompt_tokens,
                "finish_reason": finish_reason_str,
                "error": None,
            }
        finally:
            for up_f in uploaded_temp_files:
                try:
                    await asyncio.to_thread(client.files.delete, name=up_f.name)
                except Exception:
                    pass

    async def _generate_turn_openai_compat(
        self,
        provider: str,
        messages: list[dict],
        system_instruction: str = "",
        tool_schemas: Optional[list[dict]] = None,
        temperature: float = 0.5,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> dict:
        eff_model = model or (self._openrouter_model if provider == "openrouter" else self._nvidia_model)
        eff_key = api_key if api_key is not None else (
            self._openrouter_api_key if provider == "openrouter" else self._nvidia_api_key
        )
        eff_base = base_url if base_url is not None else self._default_base_url_for(provider)
        client = self._get_or_create_client_for(provider, eff_key, eff_base)
        if not client:
            return {"text": "", "tool_calls": [], "raw_content": None, "provider": provider, "model": eff_model, "error": f"⚠️ {provider} not configured."}

        oai_msgs: list[dict] = []
        if system_instruction:
            oai_msgs.append({"role": "system", "content": system_instruction})
        for msg in messages:
            role = msg.get("role", "user")
            if role == "user":
                oai_msgs.append({"role": "user", "content": str(msg.get("text", ""))})
            elif role == "model":
                entry: dict = {"role": "assistant", "content": str(msg.get("text", "")) or None}
                if msg.get("tool_calls"):
                    entry["tool_calls"] = [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {
                                "name": tc["name"],
                                "arguments": json.dumps(tc.get("args") or {}, ensure_ascii=False),
                            },
                        }
                        for tc in msg["tool_calls"]
                    ]
                oai_msgs.append(entry)
            elif role == "tool":
                for resp in msg.get("responses") or []:
                    oai_msgs.append({
                        "role": "tool",
                        "tool_call_id": str(resp.get("id") or resp.get("name")),
                        "content": str(resp.get("result", "")),
                    })
                img_atts = [
                    att for att in (msg.get("media_attachments") or [])
                    if isinstance(att, dict) and att.get("media_type") == "image" and att.get("path") and os.path.exists(str(att["path"]))
                ]
                if img_atts:
                    user_content: list[dict[str, Any]] = []
                    for att in img_atts:
                        with open(str(att["path"]), "rb") as mf:
                            b64 = base64.b64encode(mf.read()).decode("utf-8")
                        mime_t = str(att.get("mime_type") or "image/jpeg")
                        q_hint = str(att.get("query") or "").strip()
                        cap = f"[Direct Image Attached: {att.get('file_name', os.path.basename(str(att['path'])))}]"
                        if q_hint:
                            cap += f" Requested focus: {q_hint}"
                        user_content.append({"type": "text", "text": cap})
                        user_content.append({"type": "image_url", "image_url": {"url": f"data:{mime_t};base64,{b64}"}})
                    oai_msgs.append({"role": "user", "content": user_content})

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

        kwargs: dict = {
            "model": eff_model,
            "messages": oai_msgs,
            "temperature": temperature,
            "max_tokens": 4096,
        }
        if oai_tools:
            kwargs["tools"] = oai_tools

        try:
            completion = await client.chat.completions.create(**kwargs)
        except Exception as e:
            if oai_tools and any(k in str(e).lower() for k in ("tool", "function", "400", "unsupported")):
                kwargs.pop("tools", None)
                try:
                    completion = await client.chat.completions.create(**kwargs)
                except Exception as e2:
                    return {"text": "", "tool_calls": [], "raw_content": None, "provider": provider, "model": eff_model, "error": f"⚠️ {provider} error ({eff_model}): {e2}"}
            else:
                return {"text": "", "tool_calls": [], "raw_content": None, "provider": provider, "model": eff_model, "error": f"⚠️ {provider} error ({eff_model}): {e}"}

        choices = getattr(completion, "choices", None) or []
        if not choices:
            return {
                "text": "",
                "tool_calls": [],
                "raw_content": None,
                "provider": provider,
                "model": eff_model,
                "error": f"⚠️ {provider} returned no completion choices ({eff_model}).",
            }
        choice_msg = choices[0].message
        text = choice_msg.content or ""
        thought_chunks: list[str] = []
        raw_reasoning = (
            getattr(choice_msg, "reasoning_content", None)
            or getattr(choice_msg, "reasoning", None)
            or ""
        )
        if raw_reasoning:
            thought_chunks.append(str(raw_reasoning).strip())
        if "<think>" in text and "</think>" in text:
            for m_think in re.findall(r"<think>([\s\S]*?)</think>", text):
                if m_think.strip():
                    thought_chunks.append(m_think.strip())
            text = re.sub(r"<think>[\s\S]*?</think>", "", text).strip()
        t_calls: list[dict] = []
        for idx, tc in enumerate(getattr(choice_msg, "tool_calls", None) or []):
            fn = getattr(tc, "function", None)
            if fn:
                try:
                    parsed_args = json.loads(fn.arguments) if fn.arguments else {}
                except Exception:
                    parsed_args = {}
                t_calls.append({
                    "id": getattr(tc, "id", None) or f"call_{idx}_{fn.name}",
                    "name": str(fn.name),
                    "args": parsed_args if isinstance(parsed_args, dict) else {},
                })

        if not text.strip() and not t_calls:
            finish_reason = str(getattr(choices[0], "finish_reason", "") or "")
            return {
                "text": "",
                "tool_calls": [],
                "raw_content": None,
                "provider": provider,
                "model": eff_model,
                "error": f"⚠️ {provider} returned empty response ({eff_model}, finish_reason={finish_reason or 'EMPTY'}).",
            }

        usage = getattr(completion, "usage", None)
        oai_prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        return {
            "text": text,
            "thoughts": "\n".join(c for c in thought_chunks if c).strip(),
            "tool_calls": t_calls,
            "raw_content": None,
            "provider": provider,
            "model": eff_model,
            "prompt_tokens": oai_prompt_tokens,
            "error": None,
        }

    async def _generate_turn_agentrouter(
        self,
        messages: list[dict],
        system_instruction: str = "",
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> dict:
        eff_model = model or self._agentrouter_model
        prompt_lines = []
        image_blocks: list[dict[str, Any]] = []
        for msg in messages:
            role = msg.get("role", "user")
            if role == "user":
                prompt_lines.append(f"User:\n{msg.get('text', '')}")
            elif role == "model":
                txt = msg.get("text", "")
                calls = msg.get("tool_calls") or []
                c_str = "\n".join(f"{c['name']} {json.dumps(c.get('args', {}))}" for c in calls)
                prompt_lines.append(f"Assistant:\n{txt}\n{c_str}".strip())
            elif role == "tool":
                for r in msg.get("responses") or []:
                    prompt_lines.append(f"Tool Output [{r.get('name')}]:\n{r.get('result', '')}")
                for att in msg.get("media_attachments") or []:
                    if isinstance(att, dict) and att.get("media_type") == "image" and att.get("path") and os.path.exists(str(att["path"])):
                        with open(str(att["path"]), "rb") as mf:
                            b64 = base64.b64encode(mf.read()).decode("utf-8")
                        mime_t = str(att.get("mime_type") or "image/jpeg")
                        image_blocks.append({"type": "input_image", "image_url": f"data:{mime_t};base64,{b64}"})
        if image_blocks:
            eff_key = api_key if api_key is not None else self._agentrouter_api_key
            eff_base = base_url or self._agentrouter_base_url
            if not eff_key or not httpx:
                res = "⚠️ AgentRouter API key / httpx missing."
            else:
                try:
                    headers = {
                        "Authorization": f"Bearer {eff_key}",
                        "Content-Type": "application/json",
                        "Originator": "codex_cli_rs",
                        "User-Agent": "codex_cli_rs/0.101.0 (Mac OS; arm64)",
                        "Version": "0.101.0",
                    }
                    content_items = [{"type": "input_text", "text": "\n\n".join(prompt_lines)}] + image_blocks
                    payload = {
                        "model": eff_model or "gpt-6.1-sol",
                        "input": (
                            ([{"role": "system", "content": [{"type": "input_text", "text": system_instruction}]}] if system_instruction else [])
                            + [{"role": "user", "content": content_items}]
                        ),
                    }
                    async with httpx.AsyncClient(timeout=60.0) as hclient:
                        resp = await hclient.post(eff_base, headers=headers, json=payload)
                        if resp.status_code != 200:
                            res = f"⚠️ AgentRouter error ({resp.status_code}): {resp.text}"
                        else:
                            data = resp.json()
                            texts = [
                                c.get("text", "")
                                for item in data.get("output", [])
                                if item.get("type") == "message"
                                for c in item.get("content", [])
                                if c.get("type") == "output_text"
                            ]
                            res = "\n".join(texts).strip() if texts else json.dumps(data)
                except Exception as e:
                    res = f"⚠️ AgentRouter API error ({eff_model}): {e}"
        else:
            res = await self._generate_agentrouter(
                "\n\n".join(prompt_lines), system_instruction, model=eff_model, api_key=api_key, base_url=base_url
            )
        if str(res).startswith("⚠️"):
            return {"text": "", "tool_calls": [], "raw_content": None, "provider": "agentrouter", "model": eff_model, "error": res}
        return {"text": res, "tool_calls": [], "raw_content": None, "provider": "agentrouter", "model": eff_model, "error": None}

    async def _generate_nvidia(
        self,
        prompt: str,
        system_instruction: str = "",
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> str:
        eff_key = api_key if api_key is not None else self._nvidia_api_key
        eff_model = model or self._nvidia_model
        eff_base = base_url if base_url is not None else self._nvidia_base_url
        client = self._get_or_create_client_for("nvidia", eff_key, eff_base) if eff_key else self._nvidia_client
        if not eff_key or not client:
            return "⚠️ NVIDIA NIM API key not configured. Please set your NVIDIA API key in the configuration drawer."

        try:
            messages = []
            if system_instruction:
                messages.append({"role": "system", "content": system_instruction})
            messages.append({"role": "user", "content": prompt})

            completion = await client.chat.completions.create(
                model=eff_model,
                messages=messages,
                temperature=0.7,
                max_tokens=4096,
            )
            return completion.choices[0].message.content or ""
        except Exception as e:
            return f"⚠️ NVIDIA NIM API error ({eff_model}): {str(e)}"

    async def _generate_openrouter(
        self,
        prompt: str,
        system_instruction: str = "",
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> str:
        eff_key = api_key if api_key is not None else self._openrouter_api_key
        eff_model = model or self._openrouter_model
        eff_base = base_url if base_url is not None else self._openrouter_base_url
        if not eff_key:
            return "⚠️ OpenRouter API key not configured. Please set your OpenRouter API key in the configuration drawer."
        client = self._get_or_create_client_for("openrouter", eff_key, eff_base)
        if not client:
            return "⚠️ OpenRouter client initialization failed. Please check your API key."

        try:
            messages = []
            if system_instruction:
                messages.append({"role": "system", "content": system_instruction})
            messages.append({"role": "user", "content": prompt})

            completion = await client.chat.completions.create(
                model=eff_model,
                messages=messages,
                temperature=0.7,
                max_tokens=4096,
            )
            return completion.choices[0].message.content or ""
        except Exception as e:
            return f"⚠️ OpenRouter API error ({eff_model}): {str(e)}"

    async def _generate_agentrouter(
        self,
        prompt: str,
        system_instruction: str = "",
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> str:
        eff_key = api_key if api_key is not None else self._agentrouter_api_key
        eff_model = model or self._agentrouter_model or "gpt-6.1-sol"
        eff_base = base_url or self._agentrouter_base_url
        if not eff_key:
            return "⚠️ AgentRouter API key not configured. Please set your AgentRouter API key in the configuration drawer."
        if not httpx:
            return "⚠️ httpx library is required for AgentRouter."

        try:
            headers = {
                "Authorization": f"Bearer {eff_key}",
                "Content-Type": "application/json",
                "Originator": "codex_cli_rs",
                "User-Agent": "codex_cli_rs/0.101.0 (Mac OS; arm64)",
                "Version": "0.101.0",
            }
            combined_prompt = f"{system_instruction}\n\n{prompt}".strip() if system_instruction else prompt
            payload = {
                "model": eff_model,
                "input": combined_prompt,
            }

            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(eff_base, headers=headers, json=payload)
                if resp.status_code != 200:
                    return f"⚠️ AgentRouter error ({resp.status_code}, {eff_model}): {resp.text}"
                data = resp.json()
                texts = []
                for item in data.get("output", []):
                    if item.get("type") == "message":
                        for c in item.get("content", []):
                            if c.get("type") == "output_text":
                                texts.append(c.get("text", ""))
                if texts:
                    return "\n".join(texts).strip()
                if "choices" in data and len(data["choices"]) > 0:
                    return data["choices"][0].get("message", {}).get("content", "")
                return json.dumps(data)
        except Exception as e:
            return f"⚠️ AgentRouter API error ({eff_model}): {str(e)}"

    async def generate_multimodal(
        self,
        prompt: str,
        image_bytes: bytes,
        mime_type: str = "image/jpeg",
        system_instruction: str = "",
    ) -> str:
        """Generate multimodal response given text prompt and visual screen bytes."""
        if self._provider == "agentrouter":
            return await self._generate_multimodal_agentrouter(
                prompt, image_bytes, mime_type, system_instruction
            )
        elif self._provider == "openrouter":
            return await self._generate_multimodal_openrouter(
                prompt, image_bytes, mime_type, system_instruction
            )
        elif self._provider == "nvidia":
            return await self._generate_multimodal_nvidia(
                prompt, image_bytes, mime_type, system_instruction
            )
        return await self._generate_multimodal_gemini(
            prompt, image_bytes, mime_type, system_instruction
        )

    async def _generate_multimodal_gemini(
        self,
        prompt: str,
        image_bytes: bytes,
        mime_type: str = "image/jpeg",
        system_instruction: str = "",
    ) -> str:
        if not self._gemini_api_key or not self._client:
            return "⚠️ Gemini API key not configured. Please set your API key in the configuration drawer."

        try:
            config = types.GenerateContentConfig(
                system_instruction=system_instruction if system_instruction else None,
                temperature=0.5,
                max_output_tokens=8192,
            )
            image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
            contents = [image_part, prompt]
            response = await self._client.aio.models.generate_content(
                model=self._gemini_model,
                contents=contents,
                config=config,
            )
            return response.text or ""
        except Exception as e:
            return f"⚠️ Gemini Vision error: {str(e)}"

    async def _generate_multimodal_nvidia(
        self,
        prompt: str,
        image_bytes: bytes,
        mime_type: str = "image/jpeg",
        system_instruction: str = "",
    ) -> str:
        if not self._nvidia_api_key or not self._nvidia_client:
            return "⚠️ NVIDIA NIM API key not configured. Please set your NVIDIA API key in the configuration drawer."

        try:
            image_b64 = base64.b64encode(image_bytes).decode("utf-8")
            messages = []
            if system_instruction:
                messages.append({"role": "system", "content": system_instruction})
            messages.append({
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{image_b64}"},
                    },
                ],
            })

            completion = await self._nvidia_client.chat.completions.create(
                model=self._nvidia_model,
                messages=messages,
                temperature=0.5,
                max_tokens=4096,
            )
            return completion.choices[0].message.content or ""
        except Exception as e:
            err_str = str(e).lower()
            if any(k in err_str for k in ["image", "vision", "supported", "400", "payload"]):
                text_prompt = f"{prompt}\n\n[Visual context: Desktop screen snapshot ({len(image_bytes)//1024} KB) captured]"
                return await self._generate_nvidia(text_prompt, system_instruction)
            return f"⚠️ NVIDIA NIM Vision error: {str(e)}"

    async def _generate_multimodal_openrouter(
        self,
        prompt: str,
        image_bytes: bytes,
        mime_type: str = "image/jpeg",
        system_instruction: str = "",
    ) -> str:
        if not self._openrouter_api_key:
            return "⚠️ OpenRouter API key not configured. Please set your OpenRouter API key in the configuration drawer."
        if not self._openrouter_client:
            self._init_client()
        if not self._openrouter_client:
            return "⚠️ OpenRouter client initialization failed."

        try:
            image_b64 = base64.b64encode(image_bytes).decode("utf-8")
            messages = []
            if system_instruction:
                messages.append({"role": "system", "content": system_instruction})
            messages.append({
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{image_b64}"},
                    },
                ],
            })

            completion = await self._openrouter_client.chat.completions.create(
                model=self._openrouter_model,
                messages=messages,
                temperature=0.5,
                max_tokens=4096,
            )
            return completion.choices[0].message.content or ""
        except Exception as e:
            return f"⚠️ OpenRouter Vision error: {str(e)}"

    async def _generate_multimodal_agentrouter(
        self,
        prompt: str,
        image_bytes: bytes,
        mime_type: str = "image/jpeg",
        system_instruction: str = "",
    ) -> str:
        if not self._agentrouter_api_key:
            return "⚠️ AgentRouter API key not configured. Please set your AgentRouter API key in the configuration drawer."
        if not httpx:
            return "⚠️ httpx library is required for AgentRouter."

        try:
            image_b64 = base64.b64encode(image_bytes).decode("utf-8")
            headers = {
                "Authorization": f"Bearer {self._agentrouter_api_key}",
                "Content-Type": "application/json",
                "Originator": "codex_cli_rs",
                "User-Agent": "codex_cli_rs/0.101.0 (Mac OS; arm64)",
                "Version": "0.101.0",
            }
            input_items = []
            if system_instruction:
                input_items.append({
                    "role": "system",
                    "content": [{"type": "input_text", "text": system_instruction}],
                })
            input_items.append({
                "role": "user",
                "content": [
                    {"type": "input_text", "text": prompt},
                    {"type": "input_image", "image_url": f"data:{mime_type};base64,{image_b64}"},
                ],
            })
            payload = {
                "model": self._agentrouter_model or "gpt-6.1-sol",
                "input": input_items,
            }

            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(self._agentrouter_base_url, headers=headers, json=payload)
                if resp.status_code != 200:
                    return f"⚠️ AgentRouter Vision error ({resp.status_code}): {resp.text}"
                data = resp.json()
                texts = []
                for item in data.get("output", []):
                    if item.get("type") == "message":
                        for c in item.get("content", []):
                            if c.get("type") == "output_text":
                                texts.append(c.get("text", ""))
                return "\n".join(texts).strip() if texts else json.dumps(data)
        except Exception as e:
            return f"⚠️ AgentRouter Vision error: {str(e)}"

    async def generate_automation_script(
        self,
        user_prompt: str,
        episodic_context: str,
        procedural_context: str,
        ui_tree: str,
    ) -> str:
        """Generate a Python automation script using full context injection."""
        system_instruction = (
            "You are SAM, an autonomous AI OS agent. Generate executable Python scripts "
            "for desktop/browser automation.\n\n"
            "Toolkit Available in Sandbox:\n"
            "1. Real User Chrome Automation (Playwright CDP port 9222 & browser-use):\n"
            "   chrome.open_or_focus('mail.google.com', 'https://mail.google.com')\n"
            "   chrome.click('selector')\n"
            "   chrome.type_text('selector', 'text here')\n"
            "   chrome.evaluate('document.title')\n"
            "   chrome.run_agent('autonomous multi-step task', max_steps=8)\n"
            "   page.locator('button').click()  # Direct Playwright Page\n\n"
            "2. OS Desktop Automation (xdotool + wmctrl + clipboard):\n"
            "   desktop.focus_window('wps')  # Bring app to foreground\n"
            "   desktop.click_box([ymin, xmin, ymax, xmax], label='Title')\n"
            "   desktop.click_norm(x_norm, y_norm, label='Title')\n"
            "   desktop.type_text('text', press_enter=True)\n"
            "   desktop.press_key('Return')  # Press keyboard key\n"
            "   desktop.hotkey('ctrl', 'm')  # Add new slide in WPS Presentation\n"
            "   desktop.hotkey('ctrl', 's')  # Save document\n"
            "   desktop.select_file_in_dialog('/path')\n\n"
            "3. Internal Headless Terminal:\n"
            "   terminal.run('bash command')\n\n"
            "4. Zero-Occlusion Vision Engine:\n"
            "   shot = vision.capture_clean_screen()\n\n"
            "Rules:\n"
            "- GUI FIRST: If Dev asks to create/edit in an open app (WPS, LibreOffice, GIMP, Browser), INTERACT VIA GUI (`desktop`). NEVER write terminal scripts (python-pptx/pandoc) to create files behind Dev's back!\n"
            "- Output ONLY the Python code block, no markdown outside ```python ... ```\n"
            "- Always wrap operations in try/except blocks\n"
            "- Reference exact control names from the UI tree when available"
        )

        full_prompt = (
            f"USER REQUEST: {user_prompt}\n\n"
            f"EPISODIC MEMORY:\n{episodic_context}\n\n"
            f"PROCEDURAL MEMORY:\n{procedural_context}\n\n"
            f"LIVE UI ACCESSIBILITY TREE:\n{ui_tree}\n\n"
            f"Generate the Python automation script to fulfill this request."
        )

        result = await self.generate(full_prompt, system_instruction)
        if "```python" in result:
            return result.split("```python")[1].split("```")[0].strip()
        elif "```" in result:
            return result.split("```")[1].split("```")[0].strip()
        return result

    async def correct_script(
        self,
        original_script: str,
        error_output: str,
        ui_tree: str,
    ) -> str:
        """Request a corrected version of a failed automation script."""
        system_instruction = (
            "You are SAM, an AI automation agent. Fix the broken Python automation script.\n\n"
            "Rules:\n"
            "- Output ONLY the corrected Python code block, no explanations\n"
            "- Fix the specific error shown in the traceback\n"
            "- Use the updated UI tree for correct element references\n"
            "- Keep the original intent intact"
        )

        prompt = (
            f"ORIGINAL SCRIPT:\n```python\n{original_script}\n```\n\n"
            f"ERROR OUTPUT:\n{error_output}\n\n"
            f"CURRENT UI TREE:\n{ui_tree}\n\n"
            f"Generate the corrected script."
        )

        result = await self.generate(prompt, system_instruction)
        if "```python" in result:
            return result.split("```python")[1].split("```")[0].strip()
        elif "```" in result:
            return result.split("```")[1].split("```")[0].strip()
        return result

    async def generate_skill(self, prompt: str) -> str:
        """Generates a production SKILL.md using the configured skillCreationProvider / skillCreationModel."""
        self._load_local_config()
        provider = self._skill_creation_provider
        model = self._skill_creation_model

        if provider and self.is_provider_configured(provider):
            prev_provider = self._provider
            prev_model = None
            try:
                self.set_provider(provider)
                if model:
                    if provider == "local_gguf":
                        from core.local_gguf_engine import get_local_gguf_engine
                        res = await get_local_gguf_engine().generate_turn(
                            messages=messages,
                            system_instruction=system_instruction,
                            tool_schemas=tool_schemas,
                            temperature=temperature,
                            model_id=model or self._local_model,
                        )
                    elif provider == "gemini":
                        prev_model = self._gemini_model
                        self._gemini_model = model
                    elif provider == "nvidia":
                        prev_model = self._nvidia_model
                        self._nvidia_model = model
                    elif provider == "openrouter":
                        prev_model = self._openrouter_model
                        self._openrouter_model = model
                    elif provider == "agentrouter":
                        prev_model = self._agentrouter_model
                        self._agentrouter_model = model
                return await self.generate(prompt)
            finally:
                self.set_provider(prev_provider)
                if prev_model:
                    if provider == "local_gguf":
                        from core.local_gguf_engine import get_local_gguf_engine
                        res = await get_local_gguf_engine().generate_turn(
                            messages=messages,
                            system_instruction=system_instruction,
                            tool_schemas=tool_schemas,
                            temperature=temperature,
                            model_id=model or self._local_model,
                        )
                    elif provider == "gemini":
                        self._gemini_model = prev_model
                    elif provider == "nvidia":
                        self._nvidia_model = prev_model
                    elif provider == "openrouter":
                        self._openrouter_model = prev_model
                    elif provider == "agentrouter":
                        self._agentrouter_model = prev_model

        return await self.generate(prompt)

    def _collect_gemini_api_keys(self) -> list[str]:
        """Collect all configured Gemini API keys across active profile, keyProfiles, config, and env."""
        ordered: list[str] = []
        seen: set[str] = set()

        def _add_key(raw: Any) -> None:
            k = str(raw or "").strip()
            if k and k not in seen:
                seen.add(k)
                ordered.append(k)

        _add_key(self._gemini_api_key)
        for prof in self._key_profiles:
            if prof.get("provider") == "gemini":
                _add_key(prof.get("apiKey"))

        try:
            try:
                from core.platform_utils import get_sam_config_path
                cfg_path = get_sam_config_path()
            except Exception:
                cfg_path = os.path.expanduser("~/.sam-config.json")
            if os.path.isfile(str(cfg_path)):
                with open(str(cfg_path), "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                active_kid = str(cfg.get("activeKeyId") or cfg.get("active_key_id") or "").strip()
                profiles = cfg.get("keyProfiles") if isinstance(cfg.get("keyProfiles"), list) else []
                for prof in profiles:
                    if isinstance(prof, dict) and str(prof.get("id") or "").strip() == active_kid:
                        if self._normalize_provider_name(prof.get("provider", "")) == "gemini":
                            _add_key(prof.get("apiKey") or prof.get("api_key"))
                _add_key(cfg.get("geminiApiKey") or cfg.get("gemini_api_key"))
                for prof in profiles:
                    if isinstance(prof, dict) and self._normalize_provider_name(prof.get("provider", "")) == "gemini":
                        _add_key(prof.get("apiKey") or prof.get("api_key"))
                _add_key(cfg.get("geminiLiveApiKey") or cfg.get("gemini_live_api_key"))
        except Exception:
            pass

        _add_key(os.environ.get("GEMINI_API_KEY"))
        return ordered

    async def research_with_gemini(self, query: str) -> dict[str, Any]:
        """Performs live web research using Google Gemini search grounding, with resilient fallback."""
        clean_query = query.strip()
        gemini_keys = self._collect_gemini_api_keys()
        if gemini_keys:
            config = types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.2,
                system_instruction=(
                    "You are an expert technical researcher. Search the web and provide comprehensive, "
                    "clean, factual documentation, CLI commands, installation options, current facts, and gotchas for the requested query."
                ),
            )
            candidates: list[str] = []
            for m in (
                self._gemini_model,
                "gemini-2.5-flash",
                "gemini-2.5-flash-lite",
                "gemini-2.0-flash",
                "gemini-flash-latest",
            ):
                ms = str(m or "").strip()
                if ms and ms.startswith("gemini-") and "embedding" not in ms and ms not in candidates:
                    candidates.append(ms)

            for api_key in gemini_keys:
                client = self._get_or_create_client_for("gemini", api_key)
                if not client:
                    continue
                for m in candidates:
                    try:
                        resp = await client.aio.models.generate_content(
                            model=m,
                            contents=f"Conduct thorough web research on: {clean_query}. Include overview, key details/usage, and verified sources.",
                            config=config,
                        )
                        if resp and resp.text:
                            sources = []
                            try:
                                if hasattr(resp, "candidates") and resp.candidates:
                                    meta = getattr(resp.candidates[0], "grounding_metadata", None)
                                    if meta and hasattr(meta, "grounding_chunks") and meta.grounding_chunks:
                                        for ch in meta.grounding_chunks:
                                            web = getattr(ch, "web", None)
                                            if web:
                                                sources.append({
                                                    "title": getattr(web, "title", ""),
                                                    "url": getattr(web, "uri", ""),
                                                })
                            except Exception:
                                pass

                            return {
                                "status": "success",
                                "engine": f"google_gemini_search ({m})",
                                "content": resp.text.strip(),
                                "sources": sources,
                                "query": clean_query,
                            }
                    except Exception as e:
                        logger.warning(f"Gemini search with model {m} failed: {e}")

        # Resilient browser-free HTTP / DuckDuckGo fallback
        return self._fallback_web_search(clean_query)

    def _fallback_web_search(self, query: str) -> dict[str, Any]:
        """Fallback web research using multi-tier DuckDuckGo (ddgs + HTTP) with zero browser dependency."""
        results: list[dict[str, Any]] = []
        engine_used = "web_search_fallback"

        try:
            from connectors.duckduckgo_search import duckduckgo_search
            ddg_res = duckduckgo_search(query, max_results=6, timeout=10.0)
            if ddg_res.get("success") and ddg_res.get("results"):
                engine_used = str(ddg_res.get("engine") or "ddgs")
                for item in ddg_res["results"]:
                    results.append({
                        "title": item.get("title", ""),
                        "url": item.get("url", ""),
                        "body": item.get("snippet", ""),
                    })
        except Exception as e:
            logger.debug(f"connectors.duckduckgo_search fallback failed: {e}")

        if not results:
            try:
                from ddgs import DDGS
                with DDGS() as ddgs:
                    for r in ddgs.text(query, max_results=6):
                        results.append({
                            "title": r.get("title", ""),
                            "url": r.get("href", ""),
                            "body": r.get("body", ""),
                        })
                if results:
                    engine_used = "ddgs"
            except Exception:
                pass

        if results:
            formatted_text = f"# Research Findings for '{query}'\n\n"
            for idx, r in enumerate(results, 1):
                formatted_text += f"### {idx}. {r.get('title')}\n- **URL**: {r.get('url')}\n- {r.get('body')}\n\n"
            return {
                "status": "success",
                "engine": engine_used,
                "content": formatted_text.strip(),
                "sources": results,
                "query": query,
            }

        return {
            "status": "failed",
            "engine": "none",
            "content": f"No live search results found for query: '{query}'. Check internet access or configure a Gemini API key for Google Search Grounding.",
            "sources": [],
            "query": query,
        }

    # ------------------------------------------------------------------
    # Dedicated Media Generation (Image, Video, Lyria Music, Audio/TTS)
    # ------------------------------------------------------------------

    @staticmethod
    def _read_sam_config_dict() -> dict[str, Any]:
        try:
            try:
                from core.platform_utils import get_sam_config_path
                cfg_path = str(get_sam_config_path())
            except Exception:
                cfg_path = os.path.expanduser("~/.sam-config.json")
            if os.path.isfile(cfg_path):
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            pass
        return {}

    def _resolve_media_gen_target(
        self,
        modality: str,
        model_override: str = "",
        provider_override: str = "",
    ) -> tuple[str, str, str]:
        """Resolve (provider, model, api_key) for 'image' | 'video' | 'music' | 'audio'."""
        defaults = {
            "image": ("imageGenProvider", "imageGenModel", self._image_gen_provider, self._image_gen_model or "imagen-4.0-generate-001"),
            "video": ("videoGenProvider", "videoGenModel", self._video_gen_provider, self._video_gen_model or "veo-3.1-generate-preview"),
            "music": ("musicGenProvider", "musicGenModel", self._music_gen_provider, self._music_gen_model or "lyria-3.5"),
            "audio": ("audioGenProvider", "audioGenModel", self._audio_gen_provider, self._audio_gen_model or "gemini-3.8-flash-tts"),
        }
        p_key, m_key, def_prov, def_mod = defaults[modality]
        cfg = self._read_sam_config_dict()
        prov = str(provider_override or cfg.get(p_key) or def_prov or "gemini").lower().strip()
        model = str(model_override or cfg.get(m_key) or def_mod).strip()
        if prov == "gemini" and model.startswith(("google/", "openai/", "black-forest-labs/", "bytedance/", "minimax/")):
            prov = "openrouter"
        if prov == "openrouter":
            api_key = str(cfg.get("openrouterApiKey") or self._openrouter_api_key or "").strip()
            if not api_key:
                for kp in (cfg.get("keyProfiles") or self._key_profiles or []):
                    if isinstance(kp, dict) and kp.get("provider") == "openrouter" and str(kp.get("apiKey") or "").strip():
                        api_key = str(kp["apiKey"]).strip()
                        break
            return "openrouter", model, api_key
        api_key = str(cfg.get("geminiApiKey") or self._gemini_api_key or "").strip()
        if not api_key:
            for kp in (cfg.get("keyProfiles") or self._key_profiles or []):
                if isinstance(kp, dict) and kp.get("provider") == "gemini" and str(kp.get("apiKey") or "").strip():
                    api_key = str(kp["apiKey"]).strip()
                    break
        if not api_key:
            api_key = str(cfg.get("geminiLiveApiKey") or "").strip()
        return "gemini", model, api_key

    @staticmethod
    def _prepare_media_output_path(
        prefix: str,
        ext: str,
        output_path: str = "",
        output_dir: str = "",
    ) -> str:
        import time as _time
        from pathlib import Path

        ext_clean = ext if ext.startswith(".") else f".{ext}"
        if output_path and str(output_path).strip():
            raw = os.path.expanduser(str(output_path).strip())
            p = Path(raw)
            if not p.is_absolute():
                base_dir = Path(os.path.expanduser(output_dir.strip())) if output_dir and output_dir.strip() else (Path.home() / "sam_workspace" / "media")
                p = base_dir / p
        else:
            base_dir = Path(os.path.expanduser(output_dir.strip())) if output_dir and output_dir.strip() else (Path.home() / "sam_workspace" / "media")
            ts = _time.strftime("%Y%m%d_%H%M%S")
            p = base_dir / f"{prefix}_{ts}{ext_clean}"
        p.parent.mkdir(parents=True, exist_ok=True)
        return str(p)

    @staticmethod
    def _save_audio_bytes_or_pcm(
        raw_bytes: bytes,
        mime_type: str,
        output_path: str,
        sample_rate: int = 24000,
    ) -> str:
        import wave

        mime_l = str(mime_type or "").lower()
        is_wav_header = raw_bytes[:4] == b"RIFF"
        is_mp3 = "mpeg" in mime_l or "mp3" in mime_l or raw_bytes[:3] == b"ID3" or raw_bytes[:2] == b"\xff\xfb"
        is_ogg = "ogg" in mime_l or raw_bytes[:4] == b"OggS"
        is_pcm = ("pcm" in mime_l or "l16" in mime_l or not (is_wav_header or is_mp3 or is_ogg))
        if is_pcm:
            rate = sample_rate
            if "rate=" in mime_l:
                try:
                    rate = int(mime_l.split("rate=")[1].split(";")[0].strip())
                except Exception:
                    rate = sample_rate
            if not output_path.lower().endswith(".wav"):
                output_path = os.path.splitext(output_path)[0] + ".wav"
            with wave.open(output_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(rate)
                wf.writeframes(raw_bytes)
            return output_path
        if is_mp3 and not output_path.lower().endswith(".mp3"):
            output_path = os.path.splitext(output_path)[0] + ".mp3"
        elif is_ogg and not output_path.lower().endswith(".ogg"):
            output_path = os.path.splitext(output_path)[0] + ".ogg"
        with open(output_path, "wb") as f:
            f.write(raw_bytes)
        return output_path

    def _build_media_gemini_client(self, api_key: str, timeout_ms: int = 180000) -> genai.Client:
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )

    @staticmethod
    def _decode_data_url(url: str) -> tuple[bytes, str]:
        if url.startswith("data:"):
            header, _, b64 = url.partition(",")
            mime = header[5:].split(";")[0] if ";" in header else "application/octet-stream"
            return base64.b64decode(b64), mime
        return b"", ""

    async def _download_binary(self, url: str, headers: Optional[dict[str, str]] = None) -> tuple[bytes, str]:
        import httpx

        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers or {})
            resp.raise_for_status()
            return resp.content, str(resp.headers.get("content-type", ""))

    async def generate_image(
        self,
        prompt: str,
        aspect_ratio: str = "1:1",
        number_of_images: int = 1,
        model: str = "",
        provider: str = "",
        output_path: str = "",
        output_dir: str = "",
    ) -> dict[str, Any]:
        """Generate one or more images using configured Image provider/model (Gemini Imagen / Nano Banana / OpenRouter)."""
        prov, mdl, api_key = self._resolve_media_gen_target("image", model, provider)
        if not api_key:
            return {"status": "failed", "error": f"No API key configured for image provider '{prov}'."}
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            return {"status": "failed", "error": "Image prompt cannot be empty."}
        ar = str(aspect_ratio or "1:1").strip() or "1:1"
        count = max(1, min(4, int(number_of_images or 1)))
        saved_files: list[str] = []

        try:
            if prov == "openrouter":
                import httpx

                base_url = (self._openrouter_base_url or "https://openrouter.ai/api/v1").rstrip("/")
                payload = {
                    "model": mdl,
                    "messages": [{"role": "user", "content": clean_prompt}],
                    "modalities": ["image", "text"],
                }
                async with httpx.AsyncClient(timeout=120.0) as hc:
                    r = await hc.post(
                        f"{base_url}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                            "HTTP-Referer": "https://sam-os.local",
                            "X-Title": "SAM OS",
                        },
                        json=payload,
                    )
                    r.raise_for_status()
                    data = r.json()
                msg = ((data.get("choices") or [{}])[0] or {}).get("message") or {}
                raw_urls: list[str] = []
                for im in (msg.get("images") or []):
                    u = (im.get("image_url") or {}).get("url") if isinstance(im, dict) else ""
                    if u:
                        raw_urls.append(u)
                if not raw_urls and isinstance(msg.get("content"), list):
                    for part in msg["content"]:
                        if isinstance(part, dict) and part.get("type") == "image_url":
                            u = (part.get("image_url") or {}).get("url")
                            if u:
                                raw_urls.append(u)
                for idx, u in enumerate(raw_urls[:count]):
                    raw_b, mime = self._decode_data_url(u)
                    if not raw_b and u.startswith("http"):
                        raw_b, mime = await self._download_binary(u)
                    if raw_b:
                        ext = ".jpg" if "jpeg" in mime else (".webp" if "webp" in mime else ".png")
                        target = self._prepare_media_output_path(
                            f"img_{idx + 1}" if idx > 0 else "img",
                            ext,
                            output_path if idx == 0 else "",
                            output_dir,
                        )
                        with open(target, "wb") as f:
                            f.write(raw_b)
                        saved_files.append(target)
                if not saved_files:
                    return {"status": "failed", "provider": prov, "model": mdl, "error": f"OpenRouter model '{mdl}' returned no image data."}
                return {"status": "success", "provider": prov, "model": mdl, "files": saved_files, "file_path": saved_files[0]}

            # Gemini / Imagen
            client = self._build_media_gemini_client(api_key, timeout_ms=120000)
            if "imagen" in mdl.lower():
                resp = await client.aio.models.generate_images(
                    model=mdl,
                    prompt=clean_prompt,
                    config=types.GenerateImagesConfig(
                        number_of_images=count,
                        aspect_ratio=ar,
                        output_mime_type="image/png",
                    ),
                )
                for idx, gi in enumerate(getattr(resp, "generated_images", None) or []):
                    img_obj = getattr(gi, "image", None)
                    raw_b = getattr(img_obj, "image_bytes", None)
                    if raw_b:
                        target = self._prepare_media_output_path(
                            f"img_{idx + 1}" if idx > 0 else "img",
                            ".png",
                            output_path if idx == 0 else "",
                            output_dir,
                        )
                        with open(target, "wb") as f:
                            f.write(raw_b)
                        saved_files.append(target)
            else:
                img_cfg = types.ImageConfig(aspect_ratio=ar) if hasattr(types, "ImageConfig") else None
                cfg_kwargs: dict[str, Any] = {"response_modalities": ["IMAGE", "TEXT"]}
                if img_cfg is not None:
                    cfg_kwargs["image_config"] = img_cfg
                resp = await client.aio.models.generate_content(
                    model=mdl,
                    contents=clean_prompt,
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
                for cand in (getattr(resp, "candidates", None) or []):
                    content = getattr(cand, "content", None)
                    for part in (getattr(content, "parts", None) or []):
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            mime = str(getattr(inline, "mime_type", "image/png") or "image/png")
                            ext = ".jpg" if "jpeg" in mime else (".webp" if "webp" in mime else ".png")
                            idx = len(saved_files)
                            target = self._prepare_media_output_path(
                                f"img_{idx + 1}" if idx > 0 else "img",
                                ext,
                                output_path if idx == 0 else "",
                                output_dir,
                            )
                            raw_b = inline.data
                            if isinstance(raw_b, str):
                                raw_b = base64.b64decode(raw_b)
                            with open(target, "wb") as f:
                                f.write(raw_b)
                            saved_files.append(target)
            if not saved_files:
                return {"status": "failed", "provider": prov, "model": mdl, "error": f"Model '{mdl}' returned no image bytes."}
            return {"status": "success", "provider": prov, "model": mdl, "files": saved_files, "file_path": saved_files[0]}
        except Exception as e:
            return {"status": "failed", "provider": prov, "model": mdl, "error": str(e)}

    async def generate_video(
        self,
        prompt: str,
        aspect_ratio: str = "16:9",
        duration_seconds: int = 5,
        resolution: str = "720p",
        image_path: str = "",
        model: str = "",
        provider: str = "",
        output_path: str = "",
        output_dir: str = "",
    ) -> dict[str, Any]:
        """Generate a video using configured Video provider/model (Gemini Veo / Omni / OpenRouter)."""
        prov, mdl, api_key = self._resolve_media_gen_target("video", model, provider)
        if not api_key:
            return {"status": "failed", "error": f"No API key configured for video provider '{prov}'."}
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            return {"status": "failed", "error": "Video prompt cannot be empty."}
        ar = str(aspect_ratio or "16:9").strip() or "16:9"
        dur = max(2, min(16, int(duration_seconds or 5)))

        try:
            if prov == "openrouter":
                import httpx

                base_url = (self._openrouter_base_url or "https://openrouter.ai/api/v1").rstrip("/")
                payload = {
                    "model": mdl,
                    "messages": [{"role": "user", "content": clean_prompt}],
                }
                async with httpx.AsyncClient(timeout=180.0) as hc:
                    r = await hc.post(
                        f"{base_url}/chat/completions",
                        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                        json=payload,
                    )
                    r.raise_for_status()
                    data = r.json()
                msg = ((data.get("choices") or [{}])[0] or {}).get("message") or {}
                raw_url = ""
                if isinstance(msg.get("videos"), list) and msg["videos"]:
                    v0 = msg["videos"][0]
                    raw_url = (v0.get("video_url") or {}).get("url") or v0.get("url") or ""
                if raw_url:
                    raw_b, _ = self._decode_data_url(raw_url)
                    if not raw_b and raw_url.startswith("http"):
                        raw_b, _ = await self._download_binary(raw_url)
                    if raw_b:
                        target = self._prepare_media_output_path("vid", ".mp4", output_path, output_dir)
                        with open(target, "wb") as f:
                            f.write(raw_b)
                        return {"status": "success", "provider": prov, "model": mdl, "file_path": target}
                return {"status": "failed", "provider": prov, "model": mdl, "error": f"OpenRouter model '{mdl}' did not return a downloadable video payload."}

            client = self._build_media_gemini_client(api_key, timeout_ms=240000)
            ref_img = None
            if image_path and os.path.isfile(os.path.expanduser(image_path)):
                ref_img = types.Image.from_file(location=os.path.expanduser(image_path))
            cfg_kwargs: dict[str, Any] = {"aspect_ratio": ar, "duration_seconds": dur}
            if resolution and str(resolution).strip():
                cfg_kwargs["resolution"] = str(resolution).strip()
            op = await client.aio.models.generate_videos(
                model=mdl,
                prompt=clean_prompt,
                image=ref_img,
                config=types.GenerateVideosConfig(**cfg_kwargs),
            )
            elapsed = 0.0
            while not getattr(op, "done", False):
                if elapsed >= 210.0:
                    return {"status": "failed", "provider": prov, "model": mdl, "error": f"Video generation operation '{getattr(op, 'name', '')}' timed out after 210s."}
                await asyncio.sleep(5.0)
                elapsed += 5.0
                op = await client.aio.operations.get(operation=op)
            if getattr(op, "error", None):
                return {"status": "failed", "provider": prov, "model": mdl, "error": str(op.error)}
            res_obj = getattr(op, "response", None) or getattr(op, "result", None)
            gen_vids = getattr(res_obj, "generated_videos", None) or []
            if not gen_vids:
                return {"status": "failed", "provider": prov, "model": mdl, "error": "Veo completed without generated_videos output."}
            vid_obj = getattr(gen_vids[0], "video", None)
            raw_b = getattr(vid_obj, "video_bytes", None)
            if not raw_b and vid_obj is not None:
                try:
                    raw_b = await client.aio.files.download(file=vid_obj)
                except Exception:
                    uri = getattr(vid_obj, "uri", None)
                    if uri:
                        raw_b, _ = await self._download_binary(uri, headers={"x-goog-api-key": api_key})
            if not raw_b:
                return {"status": "failed", "provider": prov, "model": mdl, "error": "Could not download generated video bytes."}
            target = self._prepare_media_output_path("vid", ".mp4", output_path, output_dir)
            with open(target, "wb") as f:
                f.write(raw_b)
            return {"status": "success", "provider": prov, "model": mdl, "file_path": target}
        except Exception as e:
            return {"status": "failed", "provider": prov, "model": mdl, "error": str(e)}

    async def generate_music(
        self,
        prompt: str,
        duration_seconds: int = 30,
        bpm: int = 0,
        instrumental: bool = False,
        model: str = "",
        provider: str = "",
        output_path: str = "",
        output_dir: str = "",
    ) -> dict[str, Any]:
        """Generate music using configured Music provider/model (Lyria 3.5 / Lyria 3 / OpenRouter)."""
        prov, mdl, api_key = self._resolve_media_gen_target("music", model, provider)
        if not api_key:
            return {"status": "failed", "error": f"No API key configured for music provider '{prov}'."}
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            return {"status": "failed", "error": "Music prompt cannot be empty."}
        full_prompt = clean_prompt
        if bpm and int(bpm) > 0:
            full_prompt += f" (Tempo: {int(bpm)} BPM)"
        if instrumental:
            full_prompt += " (Instrumental only, no vocals)"

        try:
            if prov == "openrouter":
                import httpx

                base_url = (self._openrouter_base_url or "https://openrouter.ai/api/v1").rstrip("/")
                payload = {
                    "model": mdl,
                    "messages": [{"role": "user", "content": full_prompt}],
                    "modalities": ["audio", "text"],
                }
                async with httpx.AsyncClient(timeout=180.0) as hc:
                    r = await hc.post(
                        f"{base_url}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                            "HTTP-Referer": "https://sam-os.local",
                            "X-Title": "SAM OS",
                        },
                        json=payload,
                    )
                    r.raise_for_status()
                    data = r.json()
                msg = ((data.get("choices") or [{}])[0] or {}).get("message") or {}
                audio_obj = msg.get("audio") or {}
                if isinstance(audio_obj, dict) and audio_obj.get("data"):
                    raw_b = base64.b64decode(audio_obj["data"])
                    target = self._prepare_media_output_path("music", ".mp3", output_path, output_dir)
                    saved = self._save_audio_bytes_or_pcm(raw_b, str(audio_obj.get("format") or "audio/mpeg"), target)
                    return {"status": "success", "provider": prov, "model": mdl, "file_path": saved}
                if isinstance(msg.get("content"), list):
                    for part in msg["content"]:
                        if isinstance(part, dict) and part.get("type") in ("audio", "input_audio", "output_audio"):
                            b64 = (part.get("audio") or {}).get("data") or part.get("data")
                            if b64:
                                raw_b = base64.b64decode(b64)
                                target = self._prepare_media_output_path("music", ".wav", output_path, output_dir)
                                saved = self._save_audio_bytes_or_pcm(raw_b, "audio/wav", target)
                                return {"status": "success", "provider": prov, "model": mdl, "file_path": saved}
                return {"status": "failed", "provider": prov, "model": mdl, "error": f"OpenRouter music model '{mdl}' returned no audio bytes."}

            client = self._build_media_gemini_client(api_key, timeout_ms=180000)
            audio_bytes = b""
            audio_mime = "audio/mpeg"

            # Path A: Lyria Interactions API (lyria-3.5 / lyria-3-pro-preview / lyria-3-clip-preview)
            if hasattr(client, "aio") and hasattr(client.aio, "interactions"):
                try:
                    interaction = await client.aio.interactions.create(
                        model=mdl,
                        input=full_prompt,
                    )
                    for out in (getattr(interaction, "outputs", None) or []):
                        data_val = getattr(out, "data", None)
                        if data_val:
                            audio_bytes = base64.b64decode(data_val) if isinstance(data_val, str) else bytes(data_val)
                            audio_mime = str(getattr(out, "mime_type", None) or audio_mime)
                            break
                except Exception as inter_err:
                    logger.debug(f"Lyria interactions.create fallback to generate_content for {mdl}: {inter_err}")

            # Path B: Standard generate_content with AUDIO modality
            if not audio_bytes and "realtime" not in mdl.lower():
                try:
                    resp = await client.aio.models.generate_content(
                        model=mdl,
                        contents=full_prompt,
                        config=types.GenerateContentConfig(response_modalities=["AUDIO"]),
                    )
                    for cand in (getattr(resp, "candidates", None) or []):
                        for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                raw = inline.data
                                audio_bytes = base64.b64decode(raw) if isinstance(raw, str) else bytes(raw)
                                audio_mime = str(getattr(inline, "mime_type", None) or audio_mime)
                                break
                        if audio_bytes:
                            break
                except Exception as gc_err:
                    if "realtime" not in mdl.lower():
                        logger.debug(f"Lyria generate_content fallback check: {gc_err}")

            # Path C: Live Music WebSocket (lyria-realtime-exp)
            if not audio_bytes and hasattr(client.aio, "live") and hasattr(client.aio.live, "music"):
                chunks: list[bytes] = []
                dur = max(5, min(60, int(duration_seconds or 15)))
                async with client.aio.live.music.connect(model=mdl) as session:
                    await session.set_weighted_prompts(prompts=[types.WeightedPrompt(text=full_prompt, weight=1.0)])
                    if bpm and int(bpm) > 0:
                        await session.set_music_generation_config(
                            config=types.LiveMusicGenerationConfig(bpm=int(bpm))
                        )
                    await session.play()
                    target_bytes = dur * 48000 * 2 * 2
                    collected = 0
                    async for msg in session.receive():
                        sc = getattr(msg, "server_content", None)
                        for ch in (getattr(sc, "audio_chunks", None) or []):
                            d = getattr(ch, "data", None)
                            if d:
                                chunks.append(d)
                                collected += len(d)
                        if collected >= target_bytes:
                            break
                    await session.stop()
                if chunks:
                    import wave
                    target = self._prepare_media_output_path("music", ".wav", output_path, output_dir)
                    with wave.open(target, "wb") as wf:
                        wf.setnchannels(2)
                        wf.setsampwidth(2)
                        wf.setframerate(48000)
                        wf.writeframes(b"".join(chunks))
                    return {"status": "success", "provider": prov, "model": mdl, "file_path": target}

            if not audio_bytes:
                return {"status": "failed", "provider": prov, "model": mdl, "error": f"Music model '{mdl}' returned no audio data."}
            target = self._prepare_media_output_path("music", ".mp3" if "mpeg" in audio_mime else ".wav", output_path, output_dir)
            saved = self._save_audio_bytes_or_pcm(audio_bytes, audio_mime, target)
            return {"status": "success", "provider": prov, "model": mdl, "file_path": saved}
        except Exception as e:
            return {"status": "failed", "provider": prov, "model": mdl, "error": str(e)}

    async def generate_audio(
        self,
        text: str,
        voice_name: str = "Aoede",
        language_code: str = "",
        model: str = "",
        provider: str = "",
        output_path: str = "",
        output_dir: str = "",
    ) -> dict[str, Any]:
        """Generate speech/audio (TTS) using configured Audio provider/model (Gemini TTS / OpenRouter)."""
        prov, mdl, api_key = self._resolve_media_gen_target("audio", model, provider)
        if not api_key:
            return {"status": "failed", "error": f"No API key configured for audio provider '{prov}'."}
        clean_text = str(text or "").strip()
        if not clean_text:
            return {"status": "failed", "error": "Audio text/prompt cannot be empty."}
        voice = str(voice_name or "Aoede").strip() or "Aoede"

        try:
            if prov == "openrouter":
                import httpx

                base_url = (self._openrouter_base_url or "https://openrouter.ai/api/v1").rstrip("/")
                payload = {
                    "model": mdl,
                    "messages": [{"role": "user", "content": clean_text}],
                    "modalities": ["text", "audio"],
                    "audio": {"voice": voice.lower(), "format": "wav"},
                }
                async with httpx.AsyncClient(timeout=120.0) as hc:
                    r = await hc.post(
                        f"{base_url}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                            "HTTP-Referer": "https://sam-os.local",
                            "X-Title": "SAM OS",
                        },
                        json=payload,
                    )
                    r.raise_for_status()
                    data = r.json()
                msg = ((data.get("choices") or [{}])[0] or {}).get("message") or {}
                audio_obj = msg.get("audio") or {}
                if isinstance(audio_obj, dict) and audio_obj.get("data"):
                    raw_b = base64.b64decode(audio_obj["data"])
                    target = self._prepare_media_output_path("audio", ".wav", output_path, output_dir)
                    saved = self._save_audio_bytes_or_pcm(raw_b, "audio/wav", target)
                    return {"status": "success", "provider": prov, "model": mdl, "voice": voice, "file_path": saved}
                return {"status": "failed", "provider": prov, "model": mdl, "error": f"OpenRouter audio model '{mdl}' returned no audio bytes."}

            client = self._build_media_gemini_client(api_key, timeout_ms=120000)
            speech_kwargs: dict[str, Any] = {
                "voice_config": types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                )
            }
            if language_code and language_code.strip():
                speech_kwargs["language_code"] = language_code.strip()
            resp = await client.aio.models.generate_content(
                model=mdl,
                contents=clean_text,
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(**speech_kwargs),
                ),
            )
            audio_bytes = b""
            audio_mime = "audio/L16;rate=24000"
            for cand in (getattr(resp, "candidates", None) or []):
                for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                    inline = getattr(part, "inline_data", None)
                    if inline and getattr(inline, "data", None):
                        raw = inline.data
                        audio_bytes = base64.b64decode(raw) if isinstance(raw, str) else bytes(raw)
                        audio_mime = str(getattr(inline, "mime_type", None) or audio_mime)
                        break
                if audio_bytes:
                    break
            if not audio_bytes:
                return {"status": "failed", "provider": prov, "model": mdl, "error": f"TTS model '{mdl}' returned no audio data."}
            target = self._prepare_media_output_path("audio", ".wav", output_path, output_dir)
            saved = self._save_audio_bytes_or_pcm(audio_bytes, audio_mime, target)
            return {"status": "success", "provider": prov, "model": mdl, "voice": voice, "file_path": saved}
        except Exception as e:
            return {"status": "failed", "provider": prov, "model": mdl, "error": str(e)}


LLMClient = GeminiClient
