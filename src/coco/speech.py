"""Speech-to-text via an OpenAI-compatible /audio/transcriptions endpoint."""

from __future__ import annotations

import json

import httpx

from coco.appconfig import ModelRegistry


def _audio_extension(content_type: str) -> str:
    low = (content_type or "").lower()
    if "wav" in low:
        return "wav"
    if "ogg" in low:
        return "ogg"
    if "mpeg" in low or "mp3" in low:
        return "mp3"
    if "mp4" in low or "m4a" in low:
        return "m4a"
    return "webm"


async def transcribe_audio(models: ModelRegistry, audio: bytes, content_type: str = "audio/webm") -> str:
    target = models.resolve_speech()
    if target is None:
        raise ValueError("还没有配置语音识别模型")
    provider, model, api_key = target
    base = (provider.base_url or "").rstrip("/")
    if not base:
        raise ValueError("语音识别服务商还没有填写 Base URL")
    url = base + "/audio/transcriptions"
    headers: dict[str, str] = dict(provider.headers or {})
    headers.pop("Content-Type", None)
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    filename = "audio." + _audio_extension(content_type)
    files = {"file": (filename, audio, content_type or "audio/webm")}
    data = {"model": model, "response_format": "json"}
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(url, headers=headers, files=files, data=data)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"语音识别请求失败：{exc}") from exc
    if resp.status_code >= 400:
        detail = (resp.text or "").strip()[:240]
        raise ValueError(f"语音识别失败（{resp.status_code}）" + (f"：{detail}" if detail else ""))
    try:
        payload = resp.json()
    except Exception:  # noqa: BLE001
        return (resp.text or "").strip()
    if isinstance(payload, dict):
        text = payload.get("text")
        if text is None:
            choices = payload.get("choices") or []
            if choices and isinstance(choices[0], dict):
                message = choices[0].get("message") or {}
                text = message.get("content") if isinstance(message, dict) else ""
        return str(text or "").strip()
    if isinstance(payload, str):
        return payload.strip()
    return json.dumps(payload, ensure_ascii=False)
