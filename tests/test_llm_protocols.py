from __future__ import annotations

import asyncio
import random
from typing import Any

import pytest

from coco.appconfig import ResolvedModel
from coco.core.config import ModelInfo, ProviderConfig, RetryPolicy
from coco.core.llm import (
    LLMError,
    chat,
    compute_retry_delay,
    prepare_call,
    should_retry,
)


class _Resp:
    def __init__(self, status_code: int, payload: dict[str, Any] | None = None, text: str = "", headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.headers = headers or {}

    def json(self) -> dict[str, Any]:
        if self._payload is None:
            raise ValueError("invalid json")
        return self._payload


class _Client:
    def __init__(self, response: _Resp) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> _Client:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def post(self, url: str, headers: dict[str, str] | None = None, json: dict[str, Any] | None = None, **kwargs: object) -> _Resp:
        del kwargs
        self.calls.append({"url": url, "headers": headers or {}, "json": json or {}})
        return self.response


def _model(protocol: str, *, base_url: str = "https://example.test/v1", **model_kwargs: Any) -> ResolvedModel:
    provider = ProviderConfig(
        id="gw",
        name="Gateway",
        protocol=protocol,
        base_url=base_url,
    )
    info = ModelInfo(id="m-one", context_window=128000, **model_kwargs)
    return ResolvedModel(provider=provider, model=info, api_key="sk-test")


def _patch(monkeypatch: pytest.MonkeyPatch, client: _Client) -> None:
    monkeypatch.setattr("coco.core.llm.httpx.AsyncClient", lambda **kwargs: client)


def test_openai_responses_adapter_request_and_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "你好"}]},
            {"type": "function_call", "call_id": "call_9", "name": "send_message", "arguments": "{\"text\": \"hi\"}"},
        ]
    }
    client = _Client(_Resp(200, payload))
    _patch(monkeypatch, client)
    model = _model("openai-responses", max_output_tokens=2048)
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hi"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read", "arguments": "{\"path\": \"a\"}"}}],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "file-body"},
    ]
    tools = [{"type": "function", "function": {"name": "read", "description": "read", "parameters": {"type": "object"}}}]
    reply = asyncio.run(chat(model, messages, tools))
    assert reply.content == "你好"
    assert reply.tool_calls == [{"id": "call_9", "name": "send_message", "arguments": {"text": "hi"}}]
    call = client.calls[0]
    assert call["url"] == "https://example.test/v1/responses"
    assert call["headers"]["Authorization"] == "Bearer sk-test"
    body = call["json"]
    assert body["model"] == "m-one" and body["instructions"] == "sys"
    assert body["max_output_tokens"] == 2048
    assert body["tools"] == [{"type": "function", "name": "read", "description": "read", "parameters": {"type": "object"}}]
    types = [item.get("type") for item in body["input"]]
    assert "function_call" in types and "function_call_output" in types


def test_anthropic_messages_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "content": [
            {"type": "text", "text": "思考完成"},
            {"type": "tool_use", "id": "toolu_1", "name": "read", "input": {"path": "README.md"}},
        ]
    }
    client = _Client(_Resp(200, payload))
    _patch(monkeypatch, client)
    model = _model("anthropic-messages", base_url="https://api.anthropic.com", max_output_tokens=4096)
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "看一下"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read", "arguments": "{\"path\": \"README.md\"}"}}],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "hello"},
    ]
    tools = [{"type": "function", "function": {"name": "read", "description": "read", "parameters": {"type": "object"}}}]
    reply = asyncio.run(chat(model, messages, tools))
    assert reply.content == "思考完成"
    assert reply.tool_calls == [{"id": "toolu_1", "name": "read", "arguments": {"path": "README.md"}}]
    call = client.calls[0]
    assert call["url"] == "https://api.anthropic.com/v1/messages"
    assert call["headers"]["x-api-key"] == "sk-test"
    assert call["headers"]["anthropic-version"] == "2023-06-01"
    assert "Authorization" not in call["headers"]
    body = call["json"]
    assert body["system"] == "sys" and body["max_tokens"] == 4096
    assert body["tools"][0]["input_schema"] == {"type": "object"}
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["user", "assistant", "user"]
    assert body["messages"][1]["content"][0]["type"] == "tool_use"
    assert body["messages"][2]["content"][0]["type"] == "tool_result"


def test_gemini_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "好的"},
                        {"functionCall": {"name": "read", "args": {"path": "a.txt"}}},
                    ]
                }
            }
        ]
    }
    client = _Client(_Resp(200, payload))
    _patch(monkeypatch, client)
    model = _model("google-generative-ai", base_url="https://g.test/v1beta")
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hi"},
    ]
    tools = [{"type": "function", "function": {"name": "read", "description": "read", "parameters": {"type": "object"}}}]
    reply = asyncio.run(chat(model, messages, tools))
    assert reply.content == "好的"
    assert reply.tool_calls == [{"id": "call_0", "name": "read", "arguments": {"path": "a.txt"}}]
    call = client.calls[0]
    assert call["url"] == "https://g.test/v1beta/models/m-one:generateContent"
    assert call["headers"]["x-goog-api-key"] == "sk-test"
    body = call["json"]
    assert body["systemInstruction"]["parts"][0]["text"] == "sys"
    assert body["tools"][0]["functionDeclarations"][0]["name"] == "read"


def test_prepare_call_validates_controls() -> None:
    model = _model(
        "openai-completions",
        max_output_tokens=4096,
        reasoning_efforts={"off": "", "low": "low", "high": "max"},
    )
    prepared = prepare_call(model, reasoning_effort="high")
    assert prepared.controls.max_output_tokens == 4096
    assert prepared.reasoning_value == "max"
    with pytest.raises(LLMError) as bad_effort:
        prepare_call(model, reasoning_effort="ultra")
    assert bad_effort.value.code == "UNSUPPORTED_REASONING_EFFORT"
    with pytest.raises(LLMError) as too_big:
        prepare_call(model, max_output_tokens=999999)
    assert too_big.value.code == "INVALID_CONTROLS"
    with pytest.raises(LLMError) as no_effort:
        prepare_call(_model("openai-completions"), reasoning_effort="high")
    assert no_effort.value.code == "UNSUPPORTED_REASONING_EFFORT"


def test_retry_policy_helpers() -> None:
    policy = RetryPolicy(
        mode="normal",
        max_retries=2,
        retry_codes=["RATE_LIMIT", "SERVER"],
        initial_delay_ms=500,
        max_delay_ms=3000,
        jitter_ratio=0.0,
    )
    limited = LLMError("429", code="RATE_LIMIT", status=429, retry_after=2.0)
    assert should_retry(policy, limited, 1) is True
    assert should_retry(policy, limited, 2) is True
    assert should_retry(policy, limited, 3) is False
    assert should_retry(policy, LLMError("auth", code="INVALID_CREDENTIAL"), 1) is False
    always = RetryPolicy(mode="always", max_retries=0, initial_delay_ms=10, max_delay_ms=20, jitter_ratio=0.0)
    assert should_retry(always, LLMError("x", code="NOT_RETRYABLE"), 99) is True

    assert compute_retry_delay(policy, 1) == 0.5
    assert compute_retry_delay(policy, 2) == 1.0
    assert compute_retry_delay(policy, 3) == 2.0
    assert compute_retry_delay(policy, 2, retry_after=2.0) == 2.0
    assert compute_retry_delay(policy, 2, retry_after=99.0) == 3.0

    jittered = RetryPolicy(initial_delay_ms=1000, max_delay_ms=5000, jitter_ratio=0.2)
    d1 = compute_retry_delay(jittered, 1, rng=random.Random(1))
    d2 = compute_retry_delay(jittered, 1, rng=random.Random(2))
    assert 0.8 <= d1 <= 1.2 and 0.8 <= d2 <= 1.2 and d1 != d2


def test_retry_after_header_is_captured(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client(_Resp(429, {"error": "slow"}, text="rate limited", headers={"Retry-After": "1.5"}))
    _patch(monkeypatch, client)
    with pytest.raises(LLMError) as err:
        asyncio.run(chat(_model("openai-completions"), [{"role": "user", "content": "hi"}]))
    assert err.value.code == "RATE_LIMIT"
    assert err.value.retry_after == 1.5
