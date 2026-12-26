from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pydantic import ValidationError

from coco.appconfig import ModelRegistry, discover_models, parse_model_listing
from coco.core.config import (
    ModelInfo,
    ProviderConfig,
    RetryPolicy,
    normalize_protocol,
)
from coco.provider_catalog import provider_catalog


def test_parse_listing_formats_and_modalities() -> None:
    data_listing = {
        "data": [
            {
                "id": "m-one",
                "name": "Model One",
                "context_length": 200000,
                "max_output_tokens": 8192,
                "input_modalities": ["text", "image"],
            },
            {
                "id": "m-two",
                "context_window": 64000,
                "max_completion_tokens": 4096,
                "supports_vision": True,
            },
            {"id": "m-one", "context_length": 1},  # duplicate id ignored
            {"id": "plain"},
            "not-a-dict",
        ]
    }
    cands = parse_model_listing(data_listing)
    assert [c["id"] for c in cands] == ["m-one", "m-two", "plain"]
    assert cands[0]["context_window"] == 200000
    assert cands[0]["max_output_tokens"] == 8192
    assert cands[0]["input_modalities"] == ["text", "image"]
    assert cands[1]["context_window"] == 64000
    assert cands[1]["input_modalities"] == ["text", "image"]
    assert "context_window" not in cands[2]

    models_map = {
        "models": {
            "alias-one": {"id": "nested-id", "limit": {"context": 128000, "output": 2048}},
            "broken": "x",
        }
    }
    mapped = parse_model_listing(models_map)
    assert mapped == [
        {"id": "alias-one", "name": "alias-one", "context_window": 128000, "max_output_tokens": 2048}
    ]

    gemini = {
        "models": [
            {"name": "models/gemini-2.5-pro", "displayName": "Gemini Pro", "inputTokenLimit": 1000000, "outputTokenLimit": 65536},
            {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]},
            {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"], "inputTokenLimit": 1000000},
        ]
    }
    parsed_gemini = parse_model_listing(gemini, "google-generative-ai")
    assert [c["id"] for c in parsed_gemini] == ["gemini-2.5-pro", "gemini-2.5-flash"]
    assert parsed_gemini[0]["context_window"] == 1000000
    assert parsed_gemini[0]["name"] == "Gemini Pro"

    with pytest.raises(ValueError):
        parse_model_listing({"unexpected": []})


class _FakeResp:
    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = "{}"

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> _FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def get(self, url: str, headers: dict[str, str] | None = None) -> _FakeResp:
        self.calls.append({"url": url, "headers": headers or {}})
        return _FakeResp(self.payload)


def test_discover_models_protocol_urls_headers_and_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "data": [
            {"id": "m-one", "context_length": 200000, "max_output_tokens": 8192, "input_modalities": ["text", "image"]},
            {"id": "plain"},
        ]
    }
    fake = _FakeClient(payload)
    monkeypatch.setattr("coco.appconfig.httpx.AsyncClient", lambda **kwargs: fake)
    result = asyncio.run(discover_models("https://gw.test/v1/", "sk-key", protocol="openai-completions"))
    assert result["ok"] is True
    assert result["models"] == ["m-one", "plain"]
    assert result["candidates"][0]["context_window"] == 200000
    assert fake.calls[0]["url"] == "https://gw.test/v1/models"
    assert fake.calls[0]["headers"]["Authorization"] == "Bearer sk-key"

    fake_anth = _FakeClient({"data": [{"id": "claude"}]})
    monkeypatch.setattr("coco.appconfig.httpx.AsyncClient", lambda **kwargs: fake_anth)
    anth = asyncio.run(discover_models("https://api.anthropic.com", "ak-key", protocol="anthropic-messages"))
    assert anth["ok"] is True and anth["models"] == ["claude"]
    assert fake_anth.calls[0]["url"] == "https://api.anthropic.com/v1/models"
    assert fake_anth.calls[0]["headers"]["x-api-key"] == "ak-key"
    assert "Authorization" not in fake_anth.calls[0]["headers"]

    fake_gem = _FakeClient(
        {"models": [{"name": "models/gemini-pro", "supportedGenerationMethods": ["generateContent"], "inputTokenLimit": 999}]}
    )
    monkeypatch.setattr("coco.appconfig.httpx.AsyncClient", lambda **kwargs: fake_gem)
    gem = asyncio.run(
        discover_models("https://g.test/v1beta", "gk", protocol="google-generative-ai")
    )
    assert gem["ok"] is True and gem["models"] == ["gemini-pro"]
    assert fake_gem.calls[0]["url"] == "https://g.test/v1beta/models"
    assert fake_gem.calls[0]["headers"]["x-goog-api-key"] == "gk"

    empty = asyncio.run(discover_models("", "sk"))
    assert empty["ok"] is False and "Base URL" in empty["error"]


def test_provider_protocol_aliases_and_model_validation() -> None:
    assert normalize_protocol("openai_compatible").value == "openai-completions"
    assert normalize_protocol("anthropic").value == "anthropic-messages"
    assert normalize_protocol("gemini").value == "google-generative-ai"
    p = ProviderConfig(id="a", name="A", type="anthropic_messages")
    assert p.protocol.value == "anthropic-messages" and p.type == "anthropic-messages"
    p2 = ProviderConfig(id="b", name="B", protocol="openai-responses")
    assert p2.protocol.value == "openai-responses"

    m = ModelInfo(
        id="m",
        context_window=1000,
        input_modalities=["text", "image", "text"],
        reasoning_efforts={"off": "", "low": "low", "high": "high"},
    )
    assert m.input_modalities == ["text", "image"]
    assert m.reasoning_efforts["high"] == "high"
    with pytest.raises(ValidationError):
        ModelInfo(id="m", context_window=1000, input_modalities=[])
    with pytest.raises(ValidationError):
        ModelInfo(id="m", context_window=1000, input_modalities=["audio"])

    with pytest.raises(ValidationError):
        RetryPolicy(mode="sometimes")
    with pytest.raises(ValidationError):
        RetryPolicy(initial_delay_ms=100, max_delay_ms=50)


def test_catalog_and_auxiliary_resolution(tmp_path) -> None:
    catalog = provider_catalog()
    assert {p["id"] for p in catalog["providers"]} >= {"deepseek", "openai", "anthropic", "google"}
    assert {p["id"] for p in catalog["protocols"]} == {
        "openai-completions",
        "openai-responses",
        "anthropic-messages",
        "google-generative-ai",
    }
    assert {t["id"] for t in catalog["auxiliary_tasks"]} >= {"compaction", "session-title"}

    reg = ModelRegistry(tmp_path / "home")
    reg.upsert_provider(
        ProviderConfig(
            id="gw",
            name="Gateway",
            base_url="https://gw.test/v1",
            retry_policy=RetryPolicy(mode="normal", max_retries=2, initial_delay_ms=1, max_delay_ms=2),
            models=[
                ModelInfo(id="main-model", context_window=128000),
                ModelInfo(id="flash-mini", context_window=64000),
            ],
        )
    )
    reg.set_default_model("main-model")
    primary = reg.resolve()
    assert primary is not None
    assert reg.resolve_auxiliary("compaction", primary).model.id == "main-model"  # no pref -> primary

    reg.set_auxiliary("compaction", {"model": "automatic"})
    assert reg.resolve_auxiliary("compaction", primary).model.id == "flash-mini"
    reg.set_auxiliary("compaction", {"model": "primary"})
    assert reg.resolve_auxiliary("compaction", primary).model.id == "main-model"
    reg.set_auxiliary("compaction", {"model": "flash-mini"})
    assert reg.resolve_auxiliary("compaction", primary).model.id == "flash-mini"
    reg.set_auxiliary("compaction", {"model": "missing-model"})
    assert reg.resolve_auxiliary("compaction", primary).model.id == "main-model"

    masked = reg.masked()
    assert masked["auxiliary"]["compaction"]["model"] == "missing-model"
    assert masked["providers"][0]["retry_policy"]["max_retries"] == 2
    # Model order and new metadata survive persistence.
    reloaded = ModelRegistry.load(tmp_path / "home")
    assert [m.id for m in reloaded.get_provider("gw").models] == ["main-model", "flash-mini"]
    assert reloaded.get_provider("gw").retry_policy.mode == "normal"
