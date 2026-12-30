"""Application-level settings: model providers, models, credentials and discovery.

Providers are shared across workspaces (stored under COCO_HOME or ~/.coco).
API keys live in the write-only credential store; models.yaml only keeps a credential ref.
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import yaml

from coco.core.config import (
    AuxiliaryModelPref,
    ModelInfo,
    ModelsConfig,
    Protocol,
    ProviderConfig,
    SpeechConfig,
    normalize_protocol,
)
from coco.credentials import CredentialError, CredentialStore, mask_credential
from coco.provider_catalog import provider_catalog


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


class SettingsConflict(RuntimeError):
    """Raised when a settings write carries a stale revision."""

    def __init__(self, expected: int, actual: int) -> None:
        super().__init__(f"模型配置已被其他操作修改（revision {expected} != {actual}），请刷新后重试")
        self.expected = expected
        self.actual = actual


@dataclass
class ResolvedModel:
    provider: ProviderConfig
    model: ModelInfo
    api_key: str


def mask_key(key: str | None) -> str:
    """Legacy compact preview retained for UI/api_key_hint compatibility."""
    if not key:
        return ""
    tail = key[-4:] if len(key) >= 4 else ""
    return f"sk-…{tail}" if tail else "sk-…"


def default_api_key_env(provider_id: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9]+", "_", provider_id.strip()).strip("_").upper() or "COCO"
    if stem[0].isdigit():
        stem = "COCO_" + stem
    return stem + "_API_KEY"


def effective_api_key_env(provider: ProviderConfig) -> str:
    ref = (provider.api_key_env or "").strip()
    return ref or default_api_key_env(provider.id)


class ModelRegistry:
    def __init__(self, home: Path | None = None, project_root: Path | None = None) -> None:
        self.home = (home or coco_home()).resolve()
        self.models_file = self.home / "models.yaml"
        self.secrets_file = self.home / "secrets.yaml"  # legacy mirror for compatibility
        self.credentials = CredentialStore(self.home, project_root=project_root)
        self.config = ModelsConfig()
        self.secrets: dict[str, str] = {}
        self._lock = threading.RLock()

    @classmethod
    def load(cls, home: Path | None = None, project_root: Path | None = None) -> ModelRegistry:
        reg = cls(home, project_root=project_root)
        if reg.models_file.exists():
            reg.config = ModelsConfig.model_validate(
                yaml.safe_load(reg.models_file.read_text(encoding="utf-8")) or {}
            )
        legacy: dict[str, str] = {}
        if reg.secrets_file.exists():
            data = yaml.safe_load(reg.secrets_file.read_text(encoding="utf-8")) or {}
            if isinstance(data, dict):
                legacy = {str(k): str(v) for k, v in data.items() if v}
        for provider in reg.config.providers:
            ref = effective_api_key_env(provider)
            if provider.api_key_env is None and provider.id in legacy:
                provider.api_key_env = ref
            if provider.id in legacy:
                info = reg.credentials.describe(ref)
                if info.get("source") != "storage":
                    reg.credentials.set(ref, legacy[provider.id])
            info = reg.credentials.describe(ref)
            if info.get("source") == "storage":
                key = reg.credentials.resolve(ref)
                if key:
                    reg.secrets[provider.id] = key
        return reg

    def _legacy_mirror(self) -> dict[str, str]:
        known = {p.id for p in self.config.providers}
        return {pid: key for pid, key in self.secrets.items() if pid in known and key}

    def save(self) -> None:
        with self._lock:
            self.home.mkdir(parents=True, exist_ok=True)
            _write_text_atomic(
                self.models_file,
                yaml.safe_dump(self.config.model_dump(mode="json"), allow_unicode=True, sort_keys=False),
            )
            mirror = self._legacy_mirror()
            if mirror or self.secrets_file.exists():
                _write_text_atomic(
                    self.secrets_file,
                    yaml.safe_dump(mirror, allow_unicode=True, sort_keys=False),
                )

    def _check_revision(self, expected_revision: int | None) -> None:
        if expected_revision is not None and int(expected_revision) != int(self.config.revision):
            raise SettingsConflict(int(expected_revision), int(self.config.revision))

    def _bump(self) -> None:
        self.config.revision = int(self.config.revision) + 1

    def get_provider(self, provider_id: str) -> ProviderConfig | None:
        return next((p for p in self.config.providers if p.id == provider_id), None)

    def _stored_key(self, provider: ProviderConfig) -> str:
        ref = effective_api_key_env(provider)
        info = self.credentials.describe(ref)
        if info.get("source") == "storage":
            return self.credentials.resolve(ref)
        return self.secrets.get(provider.id, "")

    def _key_for_provider(self, provider: ProviderConfig) -> str:
        ref = effective_api_key_env(provider)
        value = self.credentials.resolve(ref)
        if value:
            return value
        return self.secrets.get(provider.id, "")

    def provider_credential(self, provider: ProviderConfig) -> dict[str, Any]:
        ref = effective_api_key_env(provider)
        stored = self._stored_key(provider)
        info = self.credentials.describe(ref)
        if stored and info.get("source") != "storage":
            info = {
                "ref": ref,
                "configured": True,
                "source": "storage",
                "writable": True,
                "env_var": ref,
                "masked": mask_credential(stored),
            }
        if not stored and info.get("source") != "storage" and self._key_for_provider(provider):
            # Environment fallback resolved; never expose a preview of the env value.
            info = dict(info)
            info["configured"] = True
            info.pop("masked", None)
        key = self._key_for_provider(provider)
        info = dict(info)
        info["has_key"] = bool(key)
        info["api_key_hint"] = mask_key(stored) if stored else ""
        if info.get("source") == "none" and key:
            info["source"] = "env"
            info["configured"] = True
        return info

    def upsert_provider(
        self,
        provider: ProviderConfig,
        api_key: str | None = None,
        *,
        clear_api_key: bool = False,
        expected_revision: int | None = None,
    ) -> ProviderConfig:
        with self._lock:
            self._check_revision(expected_revision)
            existing = self.get_provider(provider.id)
            if existing is not None and not provider.api_key_env:
                provider.api_key_env = existing.api_key_env
            if api_key is not None and api_key != "":
                ref = effective_api_key_env(provider)
                provider.api_key_env = ref
                self.credentials.set(ref, api_key)
                self.secrets[provider.id] = api_key
            if clear_api_key:
                refs = {effective_api_key_env(provider)}
                if existing is not None and existing.api_key_env:
                    refs.add(existing.api_key_env)
                for ref in refs:
                    try:
                        self.credentials.unset(ref)
                    except CredentialError:
                        pass
                self.secrets.pop(provider.id, None)
            if existing is None:
                self.config.providers.append(provider)
            else:
                idx = self.config.providers.index(existing)
                self.config.providers[idx] = provider
            if self.config.default_model and self.find_any_model(self.config.default_model) is None:
                self.config.default_model = None
            self._bump()
            self.save()
            return provider

    def delete_provider(
        self,
        provider_id: str,
        *,
        expected_revision: int | None = None,
    ) -> bool:
        with self._lock:
            self._check_revision(expected_revision)
            provider = self.get_provider(provider_id)
            if provider is None:
                return False
            self.config.providers = [p for p in self.config.providers if p.id != provider_id]
            for ref in {effective_api_key_env(provider), provider.api_key_env or ""}:
                if ref:
                    try:
                        self.credentials.unset(ref)
                    except CredentialError:
                        pass
            if self.config.default_model and any(m.id == self.config.default_model for m in provider.models):
                self.config.default_model = None
                self.config.default_provider = None
            if self.config.speech.provider == provider_id:
                self.config.speech = SpeechConfig()
            self.secrets.pop(provider_id, None)
            self._bump()
            self.save()
            return True

    def set_default_model(
        self,
        model_id: str | None,
        *,
        expected_revision: int | None = None,
    ) -> None:
        with self._lock:
            self._check_revision(expected_revision)
            if model_id is not None and self.find_entry(model_id) is None:
                raise KeyError(f"未知模型：{model_id}")
            self.config.default_model = model_id
            if model_id:
                entry = self.find_entry(model_id)
                self.config.default_provider = entry[0].id if entry else None
            else:
                self.config.default_provider = None
            self._bump()
            self.save()

    def find_entry(self, model_id: str | None) -> tuple[ProviderConfig, ModelInfo] | None:
        if not model_id:
            return None
        if "::" not in model_id and self.config.default_provider:
            provider = self.get_provider(self.config.default_provider)
            if provider is not None:
                for model in provider.models:
                    if model.id == model_id and model.enabled:
                        return provider, model
        return self.config.find_entry(model_id)

    def find_any_model(self, model_id: str) -> ModelInfo | None:
        entry = self.find_entry(model_id)
        return entry[1] if entry else None

    def find_any_provider_model(self, model_id: str) -> tuple[ProviderConfig, ModelInfo] | None:
        return self.find_entry(model_id)

    def enabled_models(self) -> list[dict[str, Any]]:
        default_entry = self.find_entry(self.config.default_model)
        rows: list[dict[str, Any]] = []
        for provider in self.config.providers:
            for model in provider.models:
                if not model.enabled:
                    continue
                rows.append(
                    {
                        "provider_id": provider.id,
                        "provider_name": provider.name,
                        "provider_protocol": provider.protocol.value,
                        "id": model.id,
                        "ref": provider.id + "::" + model.id,
                        "display_name": model.display_name or model.id,
                        "context_window": model.context_window,
                        "max_output_tokens": model.max_output_tokens,
                        "input_modalities": list(model.input_modalities),
                        "reasoning_efforts": dict(model.reasoning_efforts),
                        "is_default": bool(
                            default_entry is not None
                            and default_entry[0].id == provider.id
                            and default_entry[1].id == model.id
                        ),
                    }
                )
        return rows

    def resolve(self, ref: str | None = None) -> ResolvedModel | None:
        wanted = ref if ref and ref != "default" else self.config.default_model
        entry = self.find_entry(wanted)
        if entry is None:
            return None
        provider, model = entry
        return ResolvedModel(provider=provider, model=model, api_key=self._key_for_provider(provider))

    def set_auxiliary(
        self,
        task: str,
        pref: dict[str, Any] | AuxiliaryModelPref,
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._check_revision(expected_revision)
            clean_task = str(task or "").strip()
            if not clean_task:
                raise ValueError("任务名不能为空")
            model = AuxiliaryModelPref.model_validate(pref)
            self.config.auxiliary[clean_task] = model
            self._bump()
            self.save()
            return self.masked()

    def _automatic_auxiliary(self, primary: ResolvedModel) -> ResolvedModel:
        for provider in self.config.providers:
            for model in provider.models:
                if not model.enabled:
                    continue
                mid = model.id.lower()
                if any(token in mid for token in ("flash", "mini", "lite", "haiku", "small")):
                    return ResolvedModel(provider=provider, model=model, api_key=self._key_for_provider(provider))
        return primary

    def resolve_auxiliary(self, task: str, primary: ResolvedModel) -> ResolvedModel:
        pref = self.config.auxiliary.get(task)
        if pref is None:
            return primary
        model_ref = pref.model
        if model_ref in ("primary", "auxiliary"):
            return primary
        if model_ref == "automatic":
            return self._automatic_auxiliary(primary)
        ref = pref.model
        if pref.provider and "::" not in ref:
            ref = pref.provider + "::" + ref
        return self.resolve(ref) or primary

    def speech_settings(self) -> dict[str, Any]:
        with self._lock:
            speech = self.config.speech
            provider = self.get_provider(speech.provider) if speech.provider else None
            configured = bool(provider is not None and speech.model.strip())
            return {
                "provider": speech.provider,
                "model": speech.model,
                "configured": configured,
            }

    def set_speech_settings(self, provider: str, model: str) -> dict[str, Any]:
        with self._lock:
            clean_provider = (provider or "").strip()
            clean_model = (model or "").strip()[:120]
            if not clean_provider and not clean_model:
                self.config.speech = SpeechConfig()
            else:
                if not clean_provider or not clean_model:
                    raise ValueError("请选择服务商并填写语音识别模型")
                if self.get_provider(clean_provider) is None:
                    raise ValueError("找不到这个模型服务商")
                self.config.speech = SpeechConfig(provider=clean_provider, model=clean_model)
            self._bump()
            self.save()
            return self.speech_settings()

    def resolve_speech(self) -> tuple[ProviderConfig, str, str] | None:
        with self._lock:
            speech = self.config.speech
            provider = self.get_provider(speech.provider) if speech.provider else None
            model = speech.model.strip()
            if provider is None or not model:
                return None
            return provider, model, self._key_for_provider(provider)

    def masked(self) -> dict[str, Any]:
        with self._lock:
            return self._masked_locked()

    def _masked_locked(self) -> dict[str, Any]:
        providers = []
        for p in self.config.providers:
            cred = self.provider_credential(p)
            providers.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "type": p.type,
                    "protocol": p.protocol.value,
                    "base_url": p.base_url,
                    "api_key_env": effective_api_key_env(p),
                    "api_key_env_explicit": bool(p.api_key_env),
                    "has_key": cred["has_key"],
                    "api_key_hint": cred["api_key_hint"],
                    "key_source": cred["source"],
                    "credential": cred,
                    "models": [m.model_dump(mode="json") for m in p.models],
                    "retry_policy": p.retry_policy.model_dump(mode="json"),
                    "headers": dict(p.headers),
                }
            )
        return {
            "providers": providers,
            "default_model": self.config.default_model,
            "default_provider": self.config.default_provider,
            "configured": bool(self.config.providers and self.config.default_model),
            "revision": self.config.revision,
            "auxiliary": {k: v.model_dump(mode="json") for k, v in self.config.auxiliary.items()},
        }

    def catalog(self) -> dict[str, Any]:
        data = provider_catalog()
        from coco.core.permissions import preset_catalog

        data["permission_presets"] = preset_catalog()
        return data


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _first_positive(*values: Any) -> int | None:
    for value in values:
        got = _positive_int(value)
        if got:
            return got
    return None


def _label(*values: Any) -> str | None:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _parse_modalities(entry: dict[str, Any]) -> list[str] | None:
    raw = entry.get("input_modalities") or entry.get("inputModalities") or entry.get("input_types")
    found: list[str] = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            text = str(item).strip().lower()
            if text in {"text", "image"} and text not in found:
                found.append(text)
    elif isinstance(raw, str) and raw.strip().lower() in {"text", "image"}:
        found.append(raw.strip().lower())
    caps = entry.get("capabilities")
    vision = entry.get("supports_vision")
    if isinstance(caps, dict):
        vision = vision if vision is not None else caps.get("vision")
    if vision is True and "image" not in found:
        found.append("image")
    if not found:
        return None
    if raw is None and vision is True and "text" not in found:
        # Vision capability flag usually describes an otherwise text model.
        found.insert(0, "text")
    return found


def _candidate_from_entry(
    entry: Any,
    fallback_id: str | None = None,
    *,
    prefer_fallback: bool = False,
) -> dict[str, Any] | None:
    if not isinstance(entry, dict):
        return None
    if prefer_fallback:
        mid = _label(fallback_id, entry.get("id"), entry.get("model"))
    else:
        mid = _label(entry.get("id"), entry.get("model"), fallback_id)
    if not mid:
        return None
    name = _label(entry.get("name"), entry.get("display_name"), entry.get("displayName"), mid) or mid
    limit = entry.get("limit") if isinstance(entry.get("limit"), dict) else {}
    top = entry.get("top_provider") if isinstance(entry.get("top_provider"), dict) else {}
    context = _first_positive(
        entry.get("context_length"),
        entry.get("context_window"),
        entry.get("contextWindow"),
        entry.get("max_input_tokens"),
        entry.get("max_context_length"),
        entry.get("max_model_len"),
        entry.get("input_token_limit"),
        entry.get("inputTokenLimit"),
        limit.get("context"),
        top.get("context_length"),
    )
    max_out = _first_positive(
        entry.get("max_output_tokens"),
        entry.get("max_completion_tokens"),
        entry.get("maxOutputTokens"),
        entry.get("maxTokens"),
        entry.get("max_tokens"),
        entry.get("output_token_limit"),
        entry.get("outputTokenLimit"),
        limit.get("output"),
        top.get("max_completion_tokens"),
    )
    modalities = _parse_modalities(entry)
    candidate: dict[str, Any] = {"id": mid, "name": name}
    if context:
        candidate["context_window"] = context
    if max_out:
        candidate["max_output_tokens"] = max_out
    if modalities:
        candidate["input_modalities"] = modalities
    return candidate


def parse_model_listing(data: Any, protocol: str = Protocol.openai_completions.value) -> list[dict[str, Any]]:
    """Parse common gateway model-list formats into candidate dicts (order preserved)."""
    if not isinstance(data, dict):
        raise ValueError("模型列表响应不是 JSON 对象")
    candidates: list[dict[str, Any]] = []
    proto = normalize_protocol(protocol)
    if proto is Protocol.google_generative_ai and isinstance(data.get("models"), list):
        for raw in data.get("models") or []:
            if not isinstance(raw, dict):
                continue
            methods = raw.get("supportedGenerationMethods")
            if isinstance(methods, list) and "generateContent" not in methods:
                continue
            name = _label(raw.get("name"))
            if not name:
                continue
            mid = name[7:] if name.startswith("models/") else name
            entry = dict(raw)
            entry["id"] = mid
            entry["name"] = raw.get("displayName") or mid
            entry.setdefault("context_window", raw.get("inputTokenLimit"))
            entry.setdefault("max_output_tokens", raw.get("outputTokenLimit"))
            candidate = _candidate_from_entry(entry)
            if candidate:
                candidates.append(candidate)
    elif isinstance(data.get("data"), list):
        for raw in data.get("data") or []:
            candidate = _candidate_from_entry(raw)
            if candidate:
                candidates.append(candidate)
    elif isinstance(data.get("models"), dict):
        for key, raw in (data.get("models") or {}).items():
            if not isinstance(raw, dict):
                continue
            candidate = _candidate_from_entry(
                raw,
                fallback_id=str(key) if str(key).strip() else None,
                prefer_fallback=True,
            )
            if candidate:
                candidates.append(candidate)
    elif isinstance(data.get("models"), list):
        for raw in data.get("models") or []:
            candidate = _candidate_from_entry(raw)
            if candidate:
                candidates.append(candidate)
    else:
        raise ValueError('模型列表响应既没有 "data" 数组，也没有 "models" 列表/映射，请手动填写模型 ID')
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in candidates:
        mid = str(item["id"])
        if mid in seen:
            continue
        seen.add(mid)
        deduped.append(item)
    return deduped


def discovery_request(base_url: str, protocol: str, api_key: str) -> tuple[str, dict[str, str]]:
    proto = normalize_protocol(protocol)
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ValueError("缺少 Base URL")
    headers: dict[str, str] = {}
    if proto is Protocol.anthropic_messages:
        url = base + ("/models" if base.endswith("/v1") else "/v1/models")
        if api_key:
            headers["x-api-key"] = api_key
        headers["anthropic-version"] = "2023-06-01"
    elif proto is Protocol.google_generative_ai:
        url = base + "/models"
        if api_key:
            headers["x-goog-api-key"] = api_key
    else:
        url = base + "/models"
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
    return url, headers


async def discover_models(
    base_url: str,
    api_key: str = "",
    *,
    protocol: str = Protocol.openai_completions.value,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Probe a provider draft/route endpoint for model candidates and metadata."""
    proto = normalize_protocol(protocol).value
    try:
        url, headers = discovery_request(base_url, proto, api_key)
    except ValueError as exc:
        return {
            "ok": False,
            "status": 0,
            "models": [],
            "meta": {},
            "candidates": [],
            "protocol": proto,
            "error": str(exc),
        }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url, headers=headers)
    except Exception as exc:  # noqa: BLE001
        error = (str(exc) or type(exc).__name__)[:200]
        return {
            "ok": False,
            "status": 0,
            "models": [],
            "meta": {},
            "candidates": [],
            "protocol": proto,
            "error": error,
        }
    if resp.status_code >= 400:
        error = (resp.text or "")[:200].strip() or f"HTTP {resp.status_code}"
        return {
            "ok": False,
            "status": resp.status_code,
            "models": [],
            "meta": {},
            "candidates": [],
            "protocol": proto,
            "error": error,
        }
    try:
        data = resp.json()
        candidates = parse_model_listing(data, proto)
    except Exception as exc:  # noqa: BLE001
        error = (str(exc) or type(exc).__name__)[:200]
        return {
            "ok": False,
            "status": resp.status_code,
            "models": [],
            "meta": {},
            "candidates": [],
            "protocol": proto,
            "error": error,
        }
    ids = [c["id"] for c in candidates]
    meta: dict[str, dict[str, Any]] = {}
    for cand in candidates:
        info: dict[str, Any] = {}
        if cand.get("context_window"):
            info["context_window"] = cand["context_window"]
        if cand.get("max_output_tokens"):
            info["max_output_tokens"] = cand["max_output_tokens"]
        if cand.get("input_modalities") and not cand.get("input_modalities") == ["text"]:
            info["input_modalities"] = cand["input_modalities"]
        if info:
            meta[str(cand["id"])] = info
    return {
        "ok": True,
        "status": resp.status_code,
        "models": ids[:80],
        "meta": meta,
        "candidates": candidates,
        "protocol": proto,
        "error": "",
    }


async def test_connection(base_url: str, api_key: str = "", timeout: float = 10.0) -> dict[str, Any]:
    """Legacy OpenAI-compatible probe returning the stable v0.3 shape."""
    full = await discover_models(base_url, api_key, timeout=timeout)
    models = list(full.get("models") or [])
    meta = dict(full.get("meta") or {})
    # Keep the legacy shape: models capped to 80 ids and meta only metadata entries.
    return {
        "ok": bool(full.get("ok")),
        "status": int(full.get("status") or 0),
        "models": models[:80],
        "meta": meta,
        "error": str(full.get("error") or ""),
    }
