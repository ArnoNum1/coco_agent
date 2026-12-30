from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from coco.appconfig import ModelRegistry
from coco.core.config import ModelInfo, ProviderConfig
from coco.server.app import create_app
from coco.speech import transcribe_audio


class _SpeechResponse:
    def __init__(self, status_code: int, payload: dict[str, Any] | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self) -> dict[str, Any]:
        if self._payload is None:
            raise ValueError("invalid json")
        return self._payload


class _SpeechClient:
    def __init__(self, response: _SpeechResponse) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> _SpeechClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def post(self, url: str, headers: dict[str, str] | None = None, files: Any = None, data: Any = None, **kwargs: object):
        del kwargs
        self.calls.append({"url": url, "headers": headers or {}, "files": files, "data": data})
        return self.response


def _registry(tmp_path: Path) -> ModelRegistry:
    reg = ModelRegistry(tmp_path / "coco-home")
    reg.upsert_provider(
        ProviderConfig(
            id="voice",
            name="Voice",
            protocol="openai-completions",
            base_url="https://voice.test/v1",
            models=[ModelInfo(id="chat", context_window=8000)],
        ),
        api_key="sk-voice-secret",
    )
    return reg


def test_speech_settings_and_transcribe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    assert reg.speech_settings() == {"provider": "", "model": "", "configured": False}
    with pytest.raises(ValueError, match="请选择服务商"):
        reg.set_speech_settings("voice", "")
    with pytest.raises(ValueError, match="找不到"):
        reg.set_speech_settings("missing", "whisper-1")
    assert reg.set_speech_settings("voice", "whisper-1") == {
        "provider": "voice",
        "model": "whisper-1",
        "configured": True,
    }
    assert reg.resolve_speech() is not None
    fake = _SpeechClient(_SpeechResponse(200, {"text": "你好世界"}))
    monkeypatch.setattr("coco.speech.httpx.AsyncClient", lambda **kwargs: fake)
    text = asyncio.run(transcribe_audio(reg, b"fake-audio", "audio/webm"))
    assert text == "你好世界"
    call = fake.calls[0]
    assert call["url"] == "https://voice.test/v1/audio/transcriptions"
    assert call["headers"]["Authorization"] == "Bearer sk-voice-secret"
    assert "Content-Type" not in call["headers"]
    assert call["data"]["model"] == "whisper-1"
    assert call["files"]["file"][0].startswith("audio.")
    bad = _SpeechClient(_SpeechResponse(401, text="invalid key"))
    monkeypatch.setattr("coco.speech.httpx.AsyncClient", lambda **kwargs: bad)
    with pytest.raises(ValueError, match="语音识别失败"):
        asyncio.run(transcribe_audio(reg, b"fake-audio"))
    assert reg.set_speech_settings("", "")["configured"] is False
    assert reg.delete_provider("voice") is True


def test_speech_api_routes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    app = create_app(workspace_root=None, demo=True, models=reg)
    with TestClient(app) as client:
        assert client.get("/api/settings/speech").json()["configured"] is False
        assert client.put("/api/settings/speech", json={"provider": "voice", "model": ""}).status_code == 400
        saved = client.put("/api/settings/speech", json={"provider": "voice", "model": "whisper-1"})
        assert saved.status_code == 200 and saved.json()["configured"] is True

        async def fake_transcribe(models: ModelRegistry, audio: bytes, content_type: str = "audio/webm") -> str:
            del models, content_type
            return "转写：" + audio.decode("utf-8")

        monkeypatch.setattr("coco.server.app.transcribe_audio", fake_transcribe)
        res = client.post("/api/speech/transcribe", content=b"hello", headers={"Content-Type": "audio/webm"})
        assert res.status_code == 200 and res.json() == {"text": "转写：hello"}
        assert client.post("/api/speech/transcribe", content=b"", headers={"Content-Type": "audio/webm"}).status_code == 400

        async def failing(models: ModelRegistry, audio: bytes, content_type: str = "audio/webm") -> str:
            del models, audio, content_type
            raise ValueError("调用失败")

        monkeypatch.setattr("coco.server.app.transcribe_audio", failing)
        bad = client.post("/api/speech/transcribe", content=b"hello", headers={"Content-Type": "audio/webm"})
        assert bad.status_code == 400 and "调用失败" in bad.text
