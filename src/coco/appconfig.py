"""Application-level settings: model providers, models and local secrets.

Model providers are shared across all workspaces (stored under COCO_HOME or ~/.coco).
API keys live in a separate local secrets file and are never written to role cards.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import yaml

from coco.core.config import ModelInfo, ModelsConfig, ProviderConfig


def coco_home() -> Path:
    import os

    env = os.environ.get("COCO_HOME")
    home = Path(env).expanduser() if env else Path.home() / ".coco"
    return home.resolve()


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-" + uuid4().hex[:8])
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class ResolvedModel:
    provider: ProviderConfig
    model: ModelInfo
    api_key: str


def mask_key(key: str | None) -> str:
    if not key:
        return ""
    tail = key[-4:] if len(key) >= 4 else ""
    return f"sk-…{tail}" if tail else "sk-…"


class ModelRegistry:
    def __init__(self, home: Path | None = None) -> None:
        self.home = (home or coco_home()).resolve()
        self.models_file = self.home / "models.yaml"
        self.secrets_file = self.home / "secrets.yaml"
        self.config = ModelsConfig()
        self.secrets: dict[str, str] = {}
        self._lock = threading.RLock()

    @classmethod
    def load(cls, home: Path | None = None) -> ModelRegistry:
        reg = cls(home)
        if reg.models_file.exists():
            reg.config = ModelsConfig.model_validate(
                yaml.safe_load(reg.models_file.read_text(encoding="utf-8")) or {}
            )
        if reg.secrets_file.exists():
            data = yaml.safe_load(reg.secrets_file.read_text(encoding="utf-8")) or {}
            reg.secrets = {str(k): str(v) for k, v in data.items() if v}
        return reg

    def save(self) -> None:
        with self._lock:
            self.home.mkdir(parents=True, exist_ok=True)
            _write_text_atomic(
                self.models_file,
                yaml.safe_dump(self.config.model_dump(mode="json"), allow_unicode=True, sort_keys=False),
            )
            if self.secrets:
                _write_text_atomic(
                    self.secrets_file, yaml.safe_dump(self.secrets, allow_unicode=True, sort_keys=False)
                )
            elif self.secrets_file.exists():
                _write_text_atomic(self.secrets_file, "{}\n")

    def get_provider(self, provider_id: str) -> ProviderConfig | None:
        return next((p for p in self.config.providers if p.id == provider_id), None)

    def upsert_provider(
        self,
        provider: ProviderConfig,
        api_key: str | None = None,
    ) -> ProviderConfig:
        with self._lock:
            existing = self.get_provider(provider.id)
            if existing is None:
                self.config.providers.append(provider)
            else:
                idx = self.config.providers.index(existing)
                self.config.providers[idx] = provider
            if api_key is not None and api_key != "":
                self.secrets[provider.id] = api_key
            self.save()
            return provider

    def delete_provider(self, provider_id: str) -> bool:
        with self._lock:
            provider = self.get_provider(provider_id)
            if provider is None:
                return False
            self.config.providers = [p for p in self.config.providers if p.id != provider_id]
            if self.config.default_model and any(m.id == self.config.default_model for m in provider.models):
                self.config.default_model = None
            self.secrets.pop(provider_id, None)
            self.save()
            return True

    def set_default_model(self, model_id: str | None) -> None:
        with self._lock:
            if model_id is not None and self.find_any_model(model_id) is None:
                raise KeyError(f"unknown model: {model_id}")
            self.config.default_model = model_id
            self.save()

    def find_any_model(self, model_id: str) -> ModelInfo | None:
        for provider in self.config.providers:
            for model in provider.models:
                if model.id == model_id:
                    return model
        return None

    def resolve(self, ref: str | None = None) -> ResolvedModel | None:
        wanted = ref if ref and ref != "default" else self.config.default_model
        if not wanted:
            return None
        for provider in self.config.providers:
            for model in provider.models:
                if model.id == wanted and model.enabled:
                    return ResolvedModel(provider=provider, model=model, api_key=self.secrets.get(provider.id, ""))
        return None

    def masked(self) -> dict[str, Any]:
        with self._lock:
            return self._masked_locked()

    def _masked_locked(self) -> dict[str, Any]:
        providers = []
        for p in self.config.providers:
            providers.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "type": p.type,
                    "base_url": p.base_url,
                    "has_key": bool(self.secrets.get(p.id)),
                    "api_key_hint": mask_key(self.secrets.get(p.id)),
                    "models": [m.model_dump(mode="json") for m in p.models],
                }
            )
        return {
            "providers": providers,
            "default_model": self.config.default_model,
            "configured": bool(self.config.providers and self.config.default_model),
        }


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


async def test_connection(base_url: str, api_key: str = "", timeout: float = 10.0) -> dict[str, Any]:
    """Probe an OpenAI-compatible /models endpoint; returns model ids and any context metadata."""
    url = base_url.rstrip("/") + "/models"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url, headers=headers)
        if resp.status_code >= 400:
            error = resp.text[:200].strip() or f"HTTP {resp.status_code}"
            return {"ok": False, "status": resp.status_code, "models": [], "meta": {}, "error": error}
        data = resp.json()
        ids: list[str] = []
        meta: dict[str, dict[str, int]] = {}
        for item in data.get("data", []):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            mid = str(item["id"])
            ids.append(mid)
            info: dict[str, int] = {}
            for key in ("context_length", "context_window", "max_context_length", "max_model_len", "max_input_tokens", "input_token_limit"):
                ctx = _positive_int(item.get(key))
                if ctx:
                    info["context_window"] = ctx
                    break
            for key in ("max_output_tokens", "max_completion_tokens", "output_token_limit", "max_tokens"):
                out = _positive_int(item.get(key))
                if out:
                    info["max_output_tokens"] = out
                    break
            if info:
                meta[mid] = info
        return {"ok": True, "status": resp.status_code, "models": ids[:80], "meta": meta, "error": ""}
    except Exception as exc:  # noqa: BLE001
        error = (str(exc) or type(exc).__name__)[:200]
        return {"ok": False, "status": 0, "models": [], "meta": {}, "error": error}
