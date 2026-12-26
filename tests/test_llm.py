from __future__ import annotations

import asyncio
from typing import Any

import pytest

from coco.appconfig import ResolvedModel
from coco.core.config import ModelInfo, ProviderConfig
from coco.core.llm import LLMError, chat


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, Any] | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self) -> dict[str, Any]:
        if self._payload is None:
            raise ValueError("invalid json")
        return self._payload


class _FakeClient:
    def __init__(self, response: _FakeResponse | None = None, exc: Exception | None = None) -> None:
        self.response = response
        self.exc = exc
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> _FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def post(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        **kwargs: object,
    ) -> _FakeResponse:
        del kwargs
        self.calls.append({"url": url, "headers": headers or {}, "json": json or {}})
        if self.exc is not None:
            raise self.exc
        assert self.response is not None
        return self.response


def _model(base_url: str = "https://example.test/v1", api_key: str = "sk-test") -> ResolvedModel:
    provider = ProviderConfig(
        id="gw",
        name="Gateway",
        base_url=base_url,
        models=[ModelInfo(id="m-one", context_window=128000)],
    )
    return ResolvedModel(provider=provider, model=provider.models[0], api_key=api_key)


def _patch_client(monkeypatch: pytest.MonkeyPatch, fake: _FakeClient) -> None:
    monkeypatch.setattr("coco.core.llm.httpx.AsyncClient", lambda **kwargs: fake)


def test_chat_sends_openai_request_and_parses_tool_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "choices": [
            {
                "message": {
                    "content": [{"type": "text", "text": "好"}, {"type": "text", "text": "的"}],
                    "tool_calls": [
                        {"id": "call_a", "function": {"name": "spawn_instance", "arguments": "{\"role_id\": \"developer\"}"}},
                        {"function": {"name": "send_message", "arguments": "not json"}},
                    ],
                }
            }
        ]
    }
    fake = _FakeClient(response=_FakeResponse(200, payload))
    _patch_client(monkeypatch, fake)

    tools = [{"type": "function", "function": {"name": "spawn_instance"}}]
    reply = asyncio.run(chat(_model(), [{"role": "user", "content": "hi"}], tools))

    assert reply.content == "好的"
    assert reply.tool_calls[0] == {
        "id": "call_a",
        "name": "spawn_instance",
        "arguments": {"role_id": "developer"},
    }
    assert reply.tool_calls[1] == {"id": "call_1", "name": "send_message", "arguments": {"_raw": "not json"}}
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["url"] == "https://example.test/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-test"
    assert call["json"]["model"] == "m-one"
    assert call["json"]["tools"] == tools
    assert call["json"]["tool_choice"] == "auto"


def test_chat_without_tools_omits_tools_field(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"choices": [{"message": {"content": "ok"}}]}
    fake = _FakeClient(response=_FakeResponse(200, payload))
    _patch_client(monkeypatch, fake)
    reply = asyncio.run(chat(_model(api_key=""), [{"role": "user", "content": "hi"}]))
    assert reply.content == "ok"
    assert reply.tool_calls == []
    assert "tools" not in fake.calls[0]["json"]
    assert "Authorization" not in fake.calls[0]["headers"]


def test_chat_error_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(LLMError, match="Base URL"):
        asyncio.run(chat(_model(base_url=""), [{"role": "user", "content": "hi"}]))

    fake = _FakeClient(response=_FakeResponse(502, text=""))
    _patch_client(monkeypatch, fake)
    with pytest.raises(LLMError, match="^模型返回 502$"):
        asyncio.run(chat(_model(), [{"role": "user", "content": "hi"}]))

    fake = _FakeClient(response=_FakeResponse(500, text="upstream exploded"))
    _patch_client(monkeypatch, fake)
    with pytest.raises(LLMError, match="模型返回 500：upstream exploded"):
        asyncio.run(chat(_model(), [{"role": "user", "content": "hi"}]))

    fake = _FakeClient(exc=RuntimeError("boom"))
    _patch_client(monkeypatch, fake)
    with pytest.raises(LLMError, match="请求模型失败：boom"):
        asyncio.run(chat(_model(), [{"role": "user", "content": "hi"}]))

    fake = _FakeClient(response=_FakeResponse(200, payload=None))
    _patch_client(monkeypatch, fake)
    with pytest.raises(LLMError, match="不是合法 JSON"):
        asyncio.run(chat(_model(), [{"role": "user", "content": "hi"}]))

    fake = _FakeClient(response=_FakeResponse(200, payload={"choices": []}))
    _patch_client(monkeypatch, fake)
    with pytest.raises(LLMError, match="choices"):
        asyncio.run(chat(_model(), [{"role": "user", "content": "hi"}]))
