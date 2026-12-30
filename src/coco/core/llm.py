"""Provider-agnostic model call layer: prepare controls, adapters, retry helpers.

Single chat() performs exactly one provider attempt and always returns or raises
LLMError. Retry execution lives at the persistent agent-step boundary (engine).
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from coco.appconfig import ResolvedModel
from coco.core.config import Protocol, RetryPolicy, normalize_protocol


class LLMError(RuntimeError):
    """Raised when a model call fails; carries stable code/status for retry decisions."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "LLM_ERROR",
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.retry_after = retry_after


@dataclass
class LLMReply:
    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    reasoning: str = ""


@dataclass(frozen=True)
class CallControls:
    temperature: float = 0.2
    timeout: float = 90.0
    max_output_tokens: int | None = None
    reasoning_effort: str | None = None


@dataclass(frozen=True)
class PreparedCall:
    model: ResolvedModel
    controls: CallControls
    reasoning_value: str | None = None


def prepare_call(
    model: ResolvedModel,
    *,
    temperature: float = 0.2,
    timeout: float = 90.0,
    max_output_tokens: int | None = None,
    reasoning_effort: str | None = None,
    controls: CallControls | None = None,
) -> PreparedCall:
    """Validate and freeze call controls before any provider I/O."""
    if controls is None:
        controls = CallControls(
            temperature=temperature,
            timeout=timeout,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
        )
    effective_max = controls.max_output_tokens
    if effective_max is None:
        effective_max = model.model.max_output_tokens
    if effective_max is not None:
        if effective_max <= 0:
            raise LLMError("max_output_tokens 必须是正整数", code="INVALID_CONTROLS")
        if model.model.context_window > 0 and effective_max > model.model.context_window:
            raise LLMError(
                f"max_output_tokens={effective_max} 超过模型上下文窗口 {model.model.context_window}",
                code="INVALID_CONTROLS",
            )
        controls = CallControls(
            temperature=controls.temperature,
            timeout=controls.timeout,
            max_output_tokens=effective_max,
            reasoning_effort=controls.reasoning_effort,
        )
    reasoning_value: str | None = None
    effort = controls.reasoning_effort
    if effort is not None and str(effort).strip():
        effort = str(effort).strip()
        mapping = model.model.reasoning_efforts or {}
        if effort not in mapping:
            allowed = ", ".join(sorted(mapping)) or "（未声明）"
            raise LLMError(
                f"模型 {model.model.id} 不支持推理等级 {effort}（可选：{allowed}）",
                code="UNSUPPORTED_REASONING_EFFORT",
            )
        reasoning_value = str(mapping[effort])
        controls = CallControls(
            temperature=controls.temperature,
            timeout=controls.timeout,
            max_output_tokens=controls.max_output_tokens,
            reasoning_effort=effort,
        )
    return PreparedCall(model=model, controls=controls, reasoning_value=reasoning_value)


def _headers(model: ResolvedModel, base: dict[str, str] | None = None) -> dict[str, str]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    headers.update(model.provider.headers or {})
    if base:
        headers.update(base)
    if model.api_key:
        headers["Authorization"] = f"Bearer {model.api_key}"
    return headers


def _parse_tool_calls(raw_calls: Any) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for idx, raw_call in enumerate(raw_calls or []):
        if not isinstance(raw_call, dict):
            continue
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
    return calls


def _content_text(content: Any) -> str:
    if isinstance(content, list):
        return "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return str(content or "")


def _reasoning_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("content", "text", "reasoning"):
            if isinstance(value.get(key), str):
                return value[key]
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "".join(parts)
    return ""


def _error_for_status(resp: Any, text: str) -> LLMError:
    status = int(getattr(resp, "status_code", 0) or 0)
    detail = (text or "").strip()[:300]
    if status == 529:
        message = "模型服务繁忙（529）" + (f"：{detail}" if detail else "")
    else:
        message = f"模型返回 {status}" + (f"：{detail}" if detail else "")
    if status == 429:
        code = "RATE_LIMIT"
    elif status in (401, 403):
        code = "INVALID_CREDENTIAL"
    elif status >= 500:
        code = "SERVER"
    elif status == 408:
        code = "TIMEOUT"
    else:
        code = "HTTP_ERROR"
    retry_after: float | None = None
    headers = getattr(resp, "headers", None)
    if headers:
        try:
            raw = headers.get("retry-after") or headers.get("Retry-After")
            if raw is not None:
                retry_after = max(0.0, float(raw))
        except (TypeError, ValueError):
            retry_after = None
    return LLMError(message, code=code, status=status, retry_after=retry_after)


def _transport_error(exc: Exception, timeout: float | None = None) -> LLMError:
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        wait = f"（{timeout:g} 秒）" if timeout else ""
        return LLMError(f"请求模型超时{wait}：服务器长时间没有响应", code="TIMEOUT")
    detail = str(exc).strip() or type(exc).__name__
    if isinstance(exc, httpx.ConnectError):
        message = f"无法连接模型服务：{detail}"
    elif isinstance(exc, (httpx.RemoteProtocolError, httpx.ReadError)):
        message = f"模型连接中断：{detail}"
    else:
        message = f"请求模型失败：{detail}"
    return LLMError(message, code="TRANSPORT")


async def _call_openai_completions(
    prepared: PreparedCall, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
) -> LLMReply:
    model = prepared.model
    controls = prepared.controls
    base = model.provider.base_url.rstrip("/")
    if not base:
        raise LLMError("模型服务商还没有填写 Base URL", code="INVALID_CONFIG")
    url = base + "/chat/completions"
    headers = _headers(model)
    body: dict[str, Any] = {
        "model": model.model.id,
        "messages": messages,
        "temperature": controls.temperature,
    }
    if controls.max_output_tokens is not None:
        body["max_tokens"] = controls.max_output_tokens
    if prepared.reasoning_value:
        body["reasoning_effort"] = prepared.reasoning_value
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    try:
        async with httpx.AsyncClient(timeout=controls.timeout) as client:
            resp = await client.post(url, headers=headers, json=body)
    except Exception as exc:  # noqa: BLE001
        raise _transport_error(exc, controls.timeout) from exc
    if resp.status_code >= 400:
        raise _error_for_status(resp, resp.text)
    try:
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise LLMError("模型返回不是合法 JSON", code="INVALID_RESPONSE") from exc
    choices = data.get("choices") or []
    if not choices:
        raise LLMError("模型没有返回 choices", code="EMPTY_RESPONSE")
    message = choices[0].get("message") or {}
    content = _content_text(message.get("content"))
    reasoning = _reasoning_text(message.get("reasoning_content")) or _reasoning_text(message.get("reasoning"))
    calls = _parse_tool_calls(message.get("tool_calls") or [])
    return LLMReply(content=content, tool_calls=calls, reasoning=reasoning)


async def _call_openai_completions_streaming(
    prepared: PreparedCall,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    on_delta: Callable[[str, str], None],
) -> LLMReply:
    model = prepared.model
    controls = prepared.controls
    base = model.provider.base_url.rstrip("/")
    if not base:
        raise LLMError("模型服务商还没有填写 Base URL", code="INVALID_CONFIG")
    url = base + "/chat/completions"
    headers = _headers(model)
    body: dict[str, Any] = {
        "model": model.model.id,
        "messages": messages,
        "temperature": controls.temperature,
        "stream": True,
    }
    if controls.max_output_tokens is not None:
        body["max_tokens"] = controls.max_output_tokens
    if prepared.reasoning_value:
        body["reasoning_effort"] = prepared.reasoning_value
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    def emit(kind: str, text: str) -> None:
        if not text:
            return
        try:
            on_delta(kind, text)
        except Exception:  # noqa: BLE001
            pass

    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    tool_acc: dict[int, dict[str, str]] = {}
    raw_lines: list[str] = []
    saw_data = False
    try:
        async with httpx.AsyncClient(timeout=controls.timeout) as client:
            async with client.stream("POST", url, headers=headers, json=body) as resp:
                if resp.status_code >= 400:
                    raw = await resp.aread()
                    raise _error_for_status(resp, raw.decode("utf-8", errors="replace"))
                async for line in resp.aiter_lines():
                    if line is None:
                        continue
                    stripped = line.strip()
                    if not stripped:
                        continue
                    if not stripped.startswith("data:"):
                        if not stripped.startswith(":"):
                            raw_lines.append(stripped)
                        continue
                    saw_data = True
                    payload = stripped[5:].strip()
                    if not payload:
                        continue
                    if payload == "[DONE]":
                        break
                    try:
                        data = json.loads(payload)
                    except Exception:  # noqa: BLE001
                        continue
                    if not isinstance(data, dict):
                        continue
                    if data.get("error"):
                        err = data.get("error")
                        message = err.get("message") if isinstance(err, dict) else str(err)
                        raise LLMError(f"模型返回错误：{message}", code="STREAM_ERROR")
                    choices = data.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if not isinstance(delta, dict):
                        continue
                    reasoning = _reasoning_text(delta.get("reasoning_content")) or _reasoning_text(delta.get("reasoning"))
                    if reasoning:
                        reasoning_parts.append(reasoning)
                        emit("reasoning", reasoning)
                    content = _content_text(delta.get("content"))
                    if content:
                        content_parts.append(content)
                        emit("content", content)
                    for call in delta.get("tool_calls") or []:
                        if not isinstance(call, dict):
                            continue
                        idx = call.get("index", 0)
                        if not isinstance(idx, int):
                            idx = 0
                        acc = tool_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                        if call.get("id"):
                            acc["id"] = str(call["id"])
                        fn = call.get("function") or {}
                        if isinstance(fn, dict):
                            if fn.get("name"):
                                acc["name"] += str(fn["name"])
                            raw_args = fn.get("arguments")
                            if isinstance(raw_args, str):
                                acc["arguments"] += raw_args
                            elif isinstance(raw_args, dict):
                                acc["arguments"] += json.dumps(raw_args, ensure_ascii=False)
    except LLMError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _transport_error(exc, controls.timeout) from exc

    if not saw_data and raw_lines:
        try:
            data = json.loads("\n".join(raw_lines))
        except Exception as exc:  # noqa: BLE001
            raise LLMError("模型返回不是合法流式数据", code="INVALID_RESPONSE") from exc
        if isinstance(data, dict) and data.get("error"):
            err = data.get("error")
            message = err.get("message") if isinstance(err, dict) else str(err)
            raise LLMError(f"模型返回错误：{message}", code="STREAM_ERROR")
        choices = data.get("choices") if isinstance(data, dict) else None
        if not choices:
            raise LLMError("模型没有返回 choices", code="EMPTY_RESPONSE")
        message = choices[0].get("message") or {}
        content = _content_text(message.get("content"))
        reasoning = _reasoning_text(message.get("reasoning_content")) or _reasoning_text(message.get("reasoning"))
        if reasoning:
            emit("reasoning", reasoning)
        if content:
            emit("content", content)
        return LLMReply(
            content=content,
            tool_calls=_parse_tool_calls(message.get("tool_calls") or []),
            reasoning=reasoning,
        )

    raw_calls: list[dict[str, Any]] = []
    for idx in sorted(tool_acc):
        acc = tool_acc[idx]
        raw_calls.append(
            {
                "id": acc["id"] or f"call_{idx}",
                "function": {"name": acc["name"], "arguments": acc["arguments"] or "{}"},
            }
        )
    content = "".join(content_parts)
    reasoning = "".join(reasoning_parts)
    calls = _parse_tool_calls(raw_calls)
    if not content and not calls and not reasoning:
        raise LLMError("模型没有返回内容", code="EMPTY_RESPONSE")
    return LLMReply(content=content, tool_calls=calls, reasoning=reasoning)


def _responses_input(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    instructions: list[str] = []
    items: list[dict[str, Any]] = []
    for msg in messages:
        role = str(msg.get("role") or "user")
        content = _content_text(msg.get("content"))
        if role in ("system", "developer"):
            if content:
                instructions.append(content)
            continue
        if role == "tool":
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": str(msg.get("tool_call_id") or ""),
                    "output": content,
                }
            )
            continue
        if role == "assistant":
            if content:
                items.append({"role": "assistant", "content": content})
            for call in msg.get("tool_calls") or []:
                fn = call.get("function") or {}
                raw_args = fn.get("arguments") or "{}"
                if not isinstance(raw_args, str):
                    raw_args = json.dumps(raw_args, ensure_ascii=False)
                items.append(
                    {
                        "type": "function_call",
                        "call_id": str(call.get("id") or ""),
                        "name": str(fn.get("name") or ""),
                        "arguments": raw_args,
                    }
                )
            continue
        items.append({"role": "user", "content": content})
    return "\n\n".join(instructions), items


async def _call_openai_responses(
    prepared: PreparedCall, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
) -> LLMReply:
    model = prepared.model
    controls = prepared.controls
    base = model.provider.base_url.rstrip("/")
    if not base:
        raise LLMError("模型服务商还没有填写 Base URL", code="INVALID_CONFIG")
    url = base + "/responses"
    headers = _headers(model)
    instructions, items = _responses_input(messages)
    body: dict[str, Any] = {"model": model.model.id, "input": items}
    if instructions:
        body["instructions"] = instructions
    if controls.max_output_tokens is not None:
        body["max_output_tokens"] = controls.max_output_tokens
    if prepared.reasoning_value:
        body["reasoning"] = {"effort": prepared.reasoning_value}
    if tools:
        converted = []
        for tool in tools:
            fn = tool.get("function") if isinstance(tool, dict) and "function" in tool else tool
            if not isinstance(fn, dict):
                continue
            converted.append(
                {
                    "type": "function",
                    "name": str(fn.get("name") or ""),
                    "description": str(fn.get("description") or ""),
                    "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
                }
            )
        body["tools"] = converted
    try:
        async with httpx.AsyncClient(timeout=controls.timeout) as client:
            resp = await client.post(url, headers=headers, json=body)
    except Exception as exc:  # noqa: BLE001
        raise _transport_error(exc, controls.timeout) from exc
    if resp.status_code >= 400:
        raise _error_for_status(resp, resp.text)
    try:
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise LLMError("模型返回不是合法 JSON", code="INVALID_RESPONSE") from exc
    if isinstance(data.get("choices"), list):
        choices = data.get("choices") or []
        if not choices:
            raise LLMError("模型没有返回 choices", code="EMPTY_RESPONSE")
        message = choices[0].get("message") or {}
        return LLMReply(
            content=_content_text(message.get("content")),
            tool_calls=_parse_tool_calls(message.get("tool_calls") or []),
        )
    output = data.get("output")
    if not isinstance(output, list):
        raise LLMError("模型没有返回 output", code="EMPTY_RESPONSE")
    texts: list[str] = []
    calls: list[dict[str, Any]] = []
    for idx, item in enumerate(output):
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "message":
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("type") in ("output_text", "text"):
                    texts.append(str(part.get("text") or ""))
        elif kind == "function_call":
            raw_args = item.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError:
                args = {"_raw": raw_args}
            calls.append(
                {
                    "id": str(item.get("call_id") or item.get("id") or f"call_{idx}"),
                    "name": str(item.get("name") or ""),
                    "arguments": args if isinstance(args, dict) else {},
                }
            )
    content = _content_text(data.get("output_text")) if data.get("output_text") else "".join(texts)
    return LLMReply(content=content, tool_calls=calls)


def _anthropic_messages(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    system_parts: list[str] = []
    converted: list[dict[str, Any]] = []
    call_names: dict[str, tuple[str, str]] = {}

    def append(role: str, blocks: list[dict[str, Any]]) -> None:
        if not blocks:
            return
        if converted and converted[-1]["role"] == role:
            converted[-1]["content"].extend(blocks)
        else:
            converted.append({"role": role, "content": list(blocks)})

    for msg in messages:
        role = str(msg.get("role") or "user")
        content = _content_text(msg.get("content"))
        if role in ("system", "developer"):
            if content:
                system_parts.append(content)
            continue
        if role == "assistant":
            blocks: list[dict[str, Any]] = []
            if content:
                blocks.append({"type": "text", "text": content})
            for call in msg.get("tool_calls") or []:
                fn = call.get("function") or {}
                raw_args = fn.get("arguments") or "{}"
                if isinstance(raw_args, str):
                    try:
                        parsed = json.loads(raw_args) if raw_args.strip() else {}
                    except json.JSONDecodeError:
                        parsed = {"_raw": raw_args}
                elif isinstance(raw_args, dict):
                    parsed = raw_args
                else:
                    parsed = {}
                cid = str(call.get("id") or "")
                name = str(fn.get("name") or "")
                call_names[cid] = (name, str(msg.get("call_id") or ""))
                blocks.append({"type": "tool_use", "id": cid, "name": name, "input": parsed})
            append("assistant", blocks)
            continue
        if role == "tool":
            cid = str(msg.get("tool_call_id") or "")
            append(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": cid,
                        "content": content,
                    }
                ],
            )
            continue
        append("user", [{"type": "text", "text": content}])
    return "\n\n".join(system_parts), converted


async def _call_anthropic_messages(
    prepared: PreparedCall, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
) -> LLMReply:
    model = prepared.model
    controls = prepared.controls
    base = model.provider.base_url.rstrip("/")
    if not base:
        raise LLMError("模型服务商还没有填写 Base URL", code="INVALID_CONFIG")
    url = base + ("/messages" if base.endswith("/v1") else "/v1/messages")
    headers = _headers(model, {"anthropic-version": "2023-06-01"})
    if model.api_key:
        headers.pop("Authorization", None)
        headers["x-api-key"] = model.api_key
    system, converted = _anthropic_messages(messages)
    body: dict[str, Any] = {
        "model": model.model.id,
        "max_tokens": controls.max_output_tokens or 4096,
        "messages": converted,
        "temperature": controls.temperature,
    }
    if system:
        body["system"] = system
    if tools:
        converted_tools = []
        for tool in tools:
            fn = tool.get("function") if isinstance(tool, dict) and "function" in tool else tool
            if not isinstance(fn, dict):
                continue
            converted_tools.append(
                {
                    "name": str(fn.get("name") or ""),
                    "description": str(fn.get("description") or ""),
                    "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
                }
            )
        body["tools"] = converted_tools
    try:
        async with httpx.AsyncClient(timeout=controls.timeout) as client:
            resp = await client.post(url, headers=headers, json=body)
    except Exception as exc:  # noqa: BLE001
        raise _transport_error(exc, controls.timeout) from exc
    if resp.status_code >= 400:
        raise _error_for_status(resp, resp.text)
    try:
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise LLMError("模型返回不是合法 JSON", code="INVALID_RESPONSE") from exc
    blocks = data.get("content")
    if not isinstance(blocks, list):
        raise LLMError("模型没有返回内容", code="EMPTY_RESPONSE")
    texts: list[str] = []
    calls: list[dict[str, Any]] = []
    for idx, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            texts.append(str(block.get("text") or ""))
        elif block.get("type") == "tool_use":
            args = block.get("input")
            calls.append(
                {
                    "id": str(block.get("id") or f"call_{idx}"),
                    "name": str(block.get("name") or ""),
                    "arguments": args if isinstance(args, dict) else {},
                }
            )
    return LLMReply(content="".join(texts), tool_calls=calls)


def _google_contents(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    call_names: dict[str, str] = {}
    for msg in messages:
        role = str(msg.get("role") or "user")
        content = _content_text(msg.get("content"))
        if role in ("system", "developer"):
            if content:
                system_parts.append(content)
            continue
        if role == "assistant":
            parts: list[dict[str, Any]] = []
            if content:
                parts.append({"text": content})
            for call in msg.get("tool_calls") or []:
                fn = call.get("function") or {}
                raw_args = fn.get("arguments") or "{}"
                if isinstance(raw_args, str):
                    try:
                        parsed = json.loads(raw_args) if raw_args.strip() else {}
                    except json.JSONDecodeError:
                        parsed = {"_raw": raw_args}
                elif isinstance(raw_args, dict):
                    parsed = raw_args
                else:
                    parsed = {}
                cid = str(call.get("id") or "")
                name = str(fn.get("name") or "")
                call_names[cid] = name
                parts.append({"functionCall": {"name": name, "args": parsed}})
            if parts:
                contents.append({"role": "model", "parts": parts})
            continue
        if role == "tool":
            cid = str(msg.get("tool_call_id") or "")
            name = call_names.get(cid, "tool")
            contents.append(
                {
                    "role": "user",
                    "parts": [{"functionResponse": {"name": name, "response": {"content": content}}}],
                }
            )
            continue
        contents.append({"role": "user", "parts": [{"text": content}]})
    return "\n\n".join(system_parts), contents


async def _call_google_generative_ai(
    prepared: PreparedCall, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
) -> LLMReply:
    model = prepared.model
    controls = prepared.controls
    base = model.provider.base_url.rstrip("/")
    if not base:
        raise LLMError("模型服务商还没有填写 Base URL", code="INVALID_CONFIG")
    url = base + "/models/" + model.model.id + ":generateContent"
    headers = _headers(model)
    if model.api_key:
        headers.pop("Authorization", None)
        headers["x-goog-api-key"] = model.api_key
    system, contents = _google_contents(messages)
    body: dict[str, Any] = {"contents": contents}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    generation: dict[str, Any] = {"temperature": controls.temperature}
    if controls.max_output_tokens is not None:
        generation["maxOutputTokens"] = controls.max_output_tokens
    body["generationConfig"] = generation
    if tools:
        declarations = []
        for tool in tools:
            fn = tool.get("function") if isinstance(tool, dict) and "function" in tool else tool
            if not isinstance(fn, dict):
                continue
            declarations.append(
                {
                    "name": str(fn.get("name") or ""),
                    "description": str(fn.get("description") or ""),
                    "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
                }
            )
        if declarations:
            body["tools"] = [{"functionDeclarations": declarations}]
    try:
        async with httpx.AsyncClient(timeout=controls.timeout) as client:
            resp = await client.post(url, headers=headers, json=body)
    except Exception as exc:  # noqa: BLE001
        raise _transport_error(exc, controls.timeout) from exc
    if resp.status_code >= 400:
        raise _error_for_status(resp, resp.text)
    try:
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise LLMError("模型返回不是合法 JSON", code="INVALID_RESPONSE") from exc
    candidates = data.get("candidates") or []
    if not candidates:
        raise LLMError("模型没有返回内容", code="EMPTY_RESPONSE")
    parts = ((candidates[0] or {}).get("content") or {}).get("parts") or []
    texts: list[str] = []
    calls: list[dict[str, Any]] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        if "text" in part:
            texts.append(str(part.get("text") or ""))
        elif "functionCall" in part:
            fc = part.get("functionCall") or {}
            calls.append(
                {
                    "id": f"call_{len(calls)}",
                    "name": str(fc.get("name") or ""),
                    "arguments": fc.get("args") if isinstance(fc.get("args"), dict) else {},
                }
            )
    return LLMReply(content="".join(texts), tool_calls=calls)


async def chat(
    model: ResolvedModel,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    *,
    temperature: float = 0.2,
    timeout: float = 90.0,
    max_output_tokens: int | None = None,
    reasoning_effort: str | None = None,
    controls: CallControls | None = None,
    on_delta: Callable[[str, str], None] | None = None,
) -> LLMReply:
    """Perform one provider attempt using the route's protocol adapter."""
    prepared = prepare_call(
        model,
        temperature=temperature,
        timeout=timeout,
        max_output_tokens=max_output_tokens,
        reasoning_effort=reasoning_effort,
        controls=controls,
    )
    protocol = normalize_protocol(model.provider.protocol)
    if protocol is Protocol.openai_completions and on_delta is not None:
        return await _call_openai_completions_streaming(prepared, messages, tools, on_delta)
    if protocol is Protocol.openai_responses:
        return await _call_openai_responses(prepared, messages, tools)
    if protocol is Protocol.anthropic_messages:
        return await _call_anthropic_messages(prepared, messages, tools)
    if protocol is Protocol.google_generative_ai:
        return await _call_google_generative_ai(prepared, messages, tools)
    return await _call_openai_completions(prepared, messages, tools)


def effective_retry_policy(model: ResolvedModel) -> RetryPolicy:
    return model.provider.retry_policy or RetryPolicy()


def should_retry(policy: RetryPolicy, error: LLMError, failures: int) -> bool:
    """Whether another retry should be attempted after failures failed attempts."""
    if policy.mode == "always":
        return True
    if failures > policy.max_retries:
        return False
    return error.code in set(policy.retry_codes)


def compute_retry_delay(
    policy: RetryPolicy,
    failure_number: int,
    *,
    retry_after: float | None = None,
    rng: random.Random | None = None,
) -> float:
    """Return backoff seconds for the next retry (retry_after wins inside policy bounds)."""
    max_delay_ms = policy.max_delay_ms
    if retry_after is not None and retry_after >= 0:
        return min(max_delay_ms, max(0.0, retry_after * 1000.0)) / 1000.0
    base_ms = float(policy.initial_delay_ms) * (2 ** max(0, failure_number - 1))
    capped = min(float(max_delay_ms), base_ms)
    jitter = policy.jitter_ratio
    if jitter > 0:
        rand = (rng or random).uniform(-1.0, 1.0)
        capped = max(0.0, capped * (1.0 + jitter * rand))
    return capped / 1000.0
