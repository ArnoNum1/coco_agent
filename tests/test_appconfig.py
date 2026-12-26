from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from coco.appconfig import ModelRegistry, mask_key
from coco.appconfig import test_connection as probe_connection
from coco.core.config import ModelInfo, ProviderConfig


def _provider() -> ProviderConfig:
    return ProviderConfig(
        id="gw",
        name="Gateway",
        base_url="https://example.test/v1",
        models=[
            ModelInfo(id="m-one", display_name="M One", context_window=128000, max_output_tokens=4096),
            ModelInfo(id="m-two", context_window=32000, enabled=False),
        ],
    )


def test_mask_key() -> None:
    assert mask_key(None) == ""
    assert mask_key("sk-abcdef1234") == "sk-…1234"
    assert mask_key("abc") == "sk-…"


def test_registry_persists_and_masks_keys(tmp_path: Path) -> None:
    home = tmp_path / "coco-home"
    reg = ModelRegistry.load(home)
    assert reg.config.providers == []
    assert reg.resolve() is None

    reg.upsert_provider(_provider(), api_key="sk-secret-9876")
    reg.set_default_model("m-one")
    assert (home / "models.yaml").exists()
    assert (home / "secrets.yaml").exists()
    assert "sk-secret-9876" not in (home / "models.yaml").read_text(encoding="utf-8")

    masked = reg.masked()
    text = json.dumps(masked, ensure_ascii=False)
    assert "sk-secret-9876" not in text
    assert masked["providers"][0]["has_key"] is True
    assert masked["providers"][0]["api_key_hint"] == "sk-…9876"
    assert masked["default_model"] == "m-one"
    assert masked["configured"] is True

    reloaded = ModelRegistry.load(home)
    resolved = reloaded.resolve()
    assert resolved is not None
    assert resolved.provider.id == "gw"
    assert resolved.model.id == "m-one"
    assert resolved.api_key == "sk-secret-9876"
    assert reloaded.resolve("m-two") is None  # disabled models are not resolvable


def test_registry_upsert_without_key_keeps_existing_secret(tmp_path: Path) -> None:
    reg = ModelRegistry(tmp_path)
    reg.upsert_provider(_provider(), api_key="sk-keep")
    reg.upsert_provider(_provider(), api_key=None)
    assert reg.secrets["gw"] == "sk-keep"
    reg.upsert_provider(_provider(), api_key="sk-new")
    assert reg.secrets["gw"] == "sk-new"


def test_registry_delete_provider_clears_default_and_secret(tmp_path: Path) -> None:
    reg = ModelRegistry(tmp_path)
    reg.upsert_provider(_provider(), api_key="sk-1")
    reg.set_default_model("m-one")
    assert reg.delete_provider("gw") is True
    assert reg.delete_provider("gw") is False
    assert reg.config.default_model is None
    assert "gw" not in reg.secrets

    reloaded = ModelRegistry.load(tmp_path)
    assert reloaded.config.providers == []
    assert reloaded.secrets == {}


def test_registry_set_default_model_unknown(tmp_path: Path) -> None:
    reg = ModelRegistry(tmp_path)
    with pytest.raises(KeyError):
        reg.set_default_model("missing")
    reg.set_default_model(None)
    assert reg.config.default_model is None


class _FakeResp:
    def __init__(self, status_code: int = 200, payload: dict[str, object] | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self) -> dict[str, object]:
        return self._payload


class _FakeClient:
    def __init__(self, response: _FakeResp | None = None, exc: Exception | None = None) -> None:
        self.response = response
        self.exc = exc
        self.calls: list[dict[str, object]] = []

    async def __aenter__(self) -> _FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def get(self, url: str, headers: dict[str, str] | None = None) -> _FakeResp:
        self.calls.append({"url": url, "headers": headers or {}})
        if self.exc is not None:
            raise self.exc
        assert self.response is not None
        return self.response


def test_test_connection_handles_success_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeClient(response=_FakeResp(200, {"data": [{"id": "m-one"}, {"id": "m-two"}]}))
    monkeypatch.setattr("coco.appconfig.httpx.AsyncClient", lambda **kwargs: fake)
    ok = asyncio.run(probe_connection("https://example.test/v1/", "sk-test", timeout=2.0))
    assert ok == {"ok": True, "status": 200, "models": ["m-one", "m-two"], "meta": {}, "error": ""}
    assert fake.calls[0]["url"] == "https://example.test/v1/models"
    headers = fake.calls[0]["headers"]
    assert isinstance(headers, dict)
    assert headers["Authorization"] == "Bearer sk-test"

    fake_meta = _FakeClient(
        response=_FakeResp(
            200,
            {
                "data": [
                    {"id": "m-one", "context_length": 1000000, "max_output_tokens": 128000},
                    {"id": "m-two", "context_window": 32000},
                    {"id": "m-three"},
                ]
            },
        )
    )
    monkeypatch.setattr("coco.appconfig.httpx.AsyncClient", lambda **kwargs: fake_meta)
    meta_ok = asyncio.run(probe_connection("https://example.test/v1", "sk-test", timeout=2.0))
    assert meta_ok["models"] == ["m-one", "m-two", "m-three"]
    assert meta_ok["meta"] == {
        "m-one": {"context_window": 1000000, "max_output_tokens": 128000},
        "m-two": {"context_window": 32000},
    }

    fake_err = _FakeClient(exc=RuntimeError("connection refused"))
    monkeypatch.setattr("coco.appconfig.httpx.AsyncClient", lambda **kwargs: fake_err)
    bad = asyncio.run(probe_connection("https://example.test/v1", "sk-test", timeout=2.0))
    assert bad["ok"] is False
    assert bad["status"] == 0
    assert "connection refused" in bad["error"]

    fake_http = _FakeClient(response=_FakeResp(500, text=""))
    monkeypatch.setattr("coco.appconfig.httpx.AsyncClient", lambda **kwargs: fake_http)
    http_bad = asyncio.run(probe_connection("https://example.test/v1", "", timeout=2.0))
    assert http_bad["ok"] is False
    assert http_bad["status"] == 500
    assert http_bad["error"] == "HTTP 500"
    no_auth = fake_http.calls[0]["headers"]
    assert isinstance(no_auth, dict)
    assert "Authorization" not in no_auth
