"""Built-in provider catalog, protocol metadata and auxiliary task slots (dsh-inspired)."""

from __future__ import annotations

from typing import Any

from coco.core.config import Protocol, RetryPolicy

PROTOCOL_INFO: list[dict[str, Any]] = [
    {
        "id": Protocol.openai_completions.value,
        "label": "OpenAI Chat Completions",
        "base_url_hint": "https://api.openai.com/v1",
        "description": "OpenAI 兼容 /chat/completions（大多数中转站与自建网关）",
    },
    {
        "id": Protocol.openai_responses.value,
        "label": "OpenAI Responses",
        "base_url_hint": "https://api.openai.com/v1",
        "description": "OpenAI /responses（支持新 Responses 格式的端点）",
    },
    {
        "id": Protocol.anthropic_messages.value,
        "label": "Anthropic Messages",
        "base_url_hint": "https://api.anthropic.com",
        "description": "Anthropic /v1/messages",
    },
    {
        "id": Protocol.google_generative_ai.value,
        "label": "Gemini API",
        "base_url_hint": "https://generativelanguage.googleapis.com/v1beta",
        "description": "Google Gemini generateContent（Base URL 含版本路径）",
    },
]

PROVIDER_PRESETS: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "protocol": Protocol.openai_completions.value,
        "base_url": "https://api.deepseek.com/v1",
        "api_key_env": "DEEPSEEK_API_KEY",
        "description": "DeepSeek 官方 OpenAI 兼容接口",
        "models": [],
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "protocol": Protocol.openai_completions.value,
        "base_url": "https://api.openai.com/v1",
        "api_key_env": "OPENAI_API_KEY",
        "description": "OpenAI 官方接口",
        "models": [],
    },
    {
        "id": "anthropic",
        "name": "Anthropic",
        "protocol": Protocol.anthropic_messages.value,
        "base_url": "https://api.anthropic.com",
        "api_key_env": "ANTHROPIC_API_KEY",
        "description": "Claude Messages 接口",
        "models": [],
    },
    {
        "id": "google",
        "name": "Google Gemini",
        "protocol": Protocol.google_generative_ai.value,
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "api_key_env": "GEMINI_API_KEY",
        "description": "Gemini API",
        "models": [],
    },
    {
        "id": "moonshotai",
        "name": "Moonshot Kimi",
        "protocol": Protocol.openai_completions.value,
        "base_url": "https://api.moonshot.cn/v1",
        "api_key_env": "MOONSHOT_API_KEY",
        "description": "Kimi OpenAI 兼容接口",
        "models": [],
    },
    {
        "id": "zai",
        "name": "Zhipu GLM",
        "protocol": Protocol.openai_completions.value,
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "api_key_env": "ZAI_API_KEY",
        "description": "智谱 GLM OpenAI 兼容接口",
        "models": [],
    },
    {
        "id": "minimax",
        "name": "MiniMax M Plan",
        "protocol": Protocol.openai_completions.value,
        "base_url": "https://api.minimax.cn/v1",
        "api_key_env": "MINIMAX_API_KEY",
        "description": "MiniMax M Plan 的 OpenAI 兼容接口；填订阅 Key（不是按量 API Key）",
        "models": [],
    },
]

AUXILIARY_TASKS: list[dict[str, str]] = [
    {
        "id": "compaction",
        "label": "压缩摘要",
        "description": "群聊/实例记忆压缩时使用的模型；automatic 时回退主模型。",
    },
    {
        "id": "session-title",
        "label": "标题生成",
        "description": "为群或会话生成简短标题时使用的模型。",
    },
]


def provider_catalog() -> dict[str, Any]:
    return {
        "protocols": PROTOCOL_INFO,
        "providers": PROVIDER_PRESETS,
        "auxiliary_tasks": AUXILIARY_TASKS,
        "retry_policy_default": RetryPolicy().model_dump(mode="json"),
    }


def preset_for(provider_id: str) -> dict[str, Any] | None:
    return next((p for p in PROVIDER_PRESETS if p["id"] == provider_id), None)
