from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from channels.models import TriggerBinding, normalize_trigger_id


def _triggers_dir() -> Path:
    d = Path.home() / ".sam" / "triggers"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _secrets_dir() -> Path:
    d = Path.home() / ".sam" / "trigger_secrets"
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except Exception:
        pass
    return d


SECRET_FIELDS = (
    "bot_token",
    "access_token",
    "app_secret",
    "verify_token",
    "webhook_secret",
)


def mask_secrets(secrets: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in SECRET_FIELDS:
        val = str(secrets.get(k) or "")
        if val:
            masked = f"{val[:4]}...{val[-2:]}" if len(val) > 8 else "••••••"
            out[f"has_{k}"] = True
            out[f"{k}_masked"] = masked
        else:
            out[f"has_{k}"] = False
            out[f"{k}_masked"] = ""
    return out


class TriggerStore:
    """Thread-safe file store for channel/webhook TriggerBindings & isolated secrets."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _binding_path(self, trigger_id: str) -> Path:
        return _triggers_dir() / f"{normalize_trigger_id(trigger_id)}.json"

    def _secret_path(self, trigger_id: str) -> Path:
        return _secrets_dir() / f"{normalize_trigger_id(trigger_id)}.json"

    def list_bindings(self) -> List[TriggerBinding]:
        with self._lock:
            out: List[TriggerBinding] = []
            for p in sorted(_triggers_dir().glob("*.json")):
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    out.append(TriggerBinding.model_validate(raw))
                except Exception:
                    continue
            out.sort(key=lambda b: b.updated_at, reverse=True)
            return out

    def get_binding(self, trigger_id: str) -> Optional[TriggerBinding]:
        with self._lock:
            p = self._binding_path(trigger_id)
            if not p.exists():
                return None
            try:
                return TriggerBinding.model_validate(json.loads(p.read_text(encoding="utf-8")))
            except Exception:
                return None

    def get_secrets(self, trigger_id: str) -> Dict[str, str]:
        with self._lock:
            p = self._secret_path(trigger_id)
            if not p.exists():
                return {}
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                return {str(k): str(v or "") for k, v in raw.items()} if isinstance(raw, dict) else {}
            except Exception:
                return {}

    def save_binding(
        self,
        data: Dict[str, Any] | TriggerBinding,
        secrets: Optional[Dict[str, Any]] = None,
    ) -> TriggerBinding:
        with self._lock:
            now = time.time()
            raw = data.model_dump() if isinstance(data, TriggerBinding) else dict(data)
            tid = normalize_trigger_id(raw.get("id") or raw.get("name") or "trigger")
            raw["id"] = tid
            existing = self.get_binding(tid)
            raw["created_at"] = existing.created_at if existing else raw.get("created_at", now)
            raw["updated_at"] = now

            # Strip any accidentally supplied secret keys from binding JSON before validating/writing
            extracted_secrets: Dict[str, str] = {}
            for sk in SECRET_FIELDS:
                if sk in raw:
                    val = str(raw.pop(sk) or "").strip()
                    if val:
                        extracted_secrets[sk] = val

            binding = TriggerBinding.model_validate(raw)
            bp = self._binding_path(binding.id)
            bp.write_text(json.dumps(binding.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8")

            if isinstance(secrets, dict):
                for sk in SECRET_FIELDS:
                    if sk in secrets:
                        val = str(secrets[sk] or "").strip()
                        if val:
                            extracted_secrets[sk] = val

            if extracted_secrets:
                current_secrets = self.get_secrets(binding.id)
                current_secrets.update(extracted_secrets)
                sp = self._secret_path(binding.id)
                sp.write_text(json.dumps(current_secrets, indent=2, ensure_ascii=False), encoding="utf-8")
                try:
                    os.chmod(sp, 0o600)
                except Exception:
                    pass

            return binding

    def delete_binding(self, trigger_id: str) -> bool:
        with self._lock:
            tid = normalize_trigger_id(trigger_id)
            bp = self._binding_path(tid)
            sp = self._secret_path(tid)
            removed = False
            if bp.exists():
                bp.unlink()
                removed = True
            if sp.exists():
                sp.unlink()
                removed = True
            wa_auth = _triggers_dir() / "wa_qr_auth" / tid
            if wa_auth.exists() and wa_auth.is_dir():
                shutil.rmtree(wa_auth, ignore_errors=True)
            return removed


_STORE = TriggerStore()


def get_trigger_store() -> TriggerStore:
    return _STORE
