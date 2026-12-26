"""Minimal async OpenAI-compatible chat client (tool calling, non-streaming)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import httpx

from coco.appconfig import ResolvedModel


class LLMError(RuntimeError):
    """Raised when a model call fails."""


@dataclass
class LLMReply:
    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


async def chat(
    model: ResolvedModel,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    *,
    temperature: float = 0.2,
    timeout: float = 90.0,
) -> LLMReply:
    base = model.provider.base_url.rstrip("/")
    if not base:
        raise LLMError("模型服务商还没有填写 Base URL")
    url = base + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if model.api_key:
        headers["Authorization"] = f"Bearer {model.api_key}"
    body: dict[str, Any] = {
        "model": model.model.id,
        "messages": messages,
        "temperature": temperature,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=body)
    except Exception as exc:  # noqa: BLE001
        raise LLMError(f"请求模型失败：{exc}") from exc
    if resp.status_code >= 400:
        detail = resp.text[:300].strip()
        raise LLMError(f"模型返回 {resp.status_code}" + (f"：{detail}" if detail else ""))
    try:
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise LLMError("模型返回不是合法 JSON") from exc
    choices = data.get("choices") or []
    if not choices:
        raise LLMError("模型没有返回 choices")
    message = choices[0].get("message") or {}
    content = message.get("content") or ""
    if isinstance(content, list):
        content = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    calls: list[dict[str, Any]] = []
    for idx, raw_call in enumerate(message.get("tool_calls") or []):
        fn = raw_call.get("function") or {}
        raw_args = fn.get("arguments") or "{}"
        if isinstance(raw_args, str):
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError:
                args = {"_raw": raw_args}
        elif isinstance(raw_args, dict):
            args = raw_args
        else:
            args = {}
        calls.append(
            {
                "id": str(raw_call.get("id") or f"call_{idx}"),
                "name": str(fn.get("name") or ""),
                "arguments": args,
            }
        )
    return LLMReply(content=str(content), tool_calls=calls)
