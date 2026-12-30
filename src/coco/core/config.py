"""Pydantic configuration schemas for workspaces, groups, role cards and models."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class PermissionMode(StrEnum):
    """Permission mode of a non-coco role card."""

    approval = "approval"  # 只读放行；有副作用的动作先征求用户批准
    full = "full"  # 设定卡里的工具直接执行，不逐次询问


class Protocol(StrEnum):
    """Wire protocol used by a model provider (one provider = one protocol)."""

    openai_completions = "openai-completions"
    openai_responses = "openai-responses"
    anthropic_messages = "anthropic-messages"
    google_generative_ai = "google-generative-ai"


PROTOCOL_LABELS: dict[str, str] = {
    Protocol.openai_completions.value: "OpenAI Chat Completions",
    Protocol.openai_responses.value: "OpenAI Responses",
    Protocol.anthropic_messages.value: "Anthropic Messages",
    Protocol.google_generative_ai.value: "Gemini API",
}

_PROTOCOL_ALIASES: dict[str, Protocol] = {
    "openai_compatible": Protocol.openai_completions,
    "openai-compatible": Protocol.openai_completions,
    "openai_completions": Protocol.openai_completions,
    "openai-completions": Protocol.openai_completions,
    "openai_responses": Protocol.openai_responses,
    "openai-responses": Protocol.openai_responses,
    "anthropic": Protocol.anthropic_messages,
    "anthropic_messages": Protocol.anthropic_messages,
    "anthropic-messages": Protocol.anthropic_messages,
    "google": Protocol.google_generative_ai,
    "gemini": Protocol.google_generative_ai,
    "google_generative_ai": Protocol.google_generative_ai,
    "google-generative-ai": Protocol.google_generative_ai,
}


def normalize_protocol(value: str | Protocol | None) -> Protocol:
    if isinstance(value, Protocol):
        return value
    key = str(value or "").strip().lower()
    if key in _PROTOCOL_ALIASES:
        return _PROTOCOL_ALIASES[key]
    return Protocol.openai_completions


class ApprovalPolicy(StrEnum):
    ask = "ask"
    never = "never"


class SandboxMode(StrEnum):
    read_only = "read-only"
    workspace_write = "workspace-write"
    danger_full_access = "danger-full-access"


class RetryPolicy(BaseModel):
    """Provider-scoped model request retry policy (mirrors dsh llm-retry semantics)."""

    model_config = ConfigDict(extra="forbid")

    mode: str = "normal"  # normal | always
    max_retries: int = Field(default=5, ge=0, le=100)
    retry_codes: list[str] = Field(
        default_factory=lambda: [
            "EMPTY_RESPONSE",
            "INVALID_TOOL_ARGUMENTS",
            "RATE_LIMIT",
            "SERVER",
            "TIMEOUT",
            "TRANSPORT",
        ]
    )
    initial_delay_ms: int = Field(default=500, ge=0, le=600_000)
    max_delay_ms: int = Field(default=10_000, ge=0, le=3_600_000)
    jitter_ratio: float = Field(default=0.1, ge=0.0, le=1.0)

    @field_validator("mode")
    @classmethod
    def _check_mode(cls, value: str) -> str:
        if value not in {"normal", "always"}:
            raise ValueError("retry mode must be normal or always")
        return value

    @model_validator(mode="after")
    def _check_delays(self) -> RetryPolicy:
        if self.max_delay_ms < self.initial_delay_ms:
            raise ValueError("max_delay_ms must be >= initial_delay_ms")
        return self


class RoleCard(BaseModel):
    """An abstract role template — a long-lived team member of a group.

    Role cards never carry personal names: one role card (e.g. 开发者) can spawn
    several concurrent task instances up to ``max_concurrent``.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=40)
    summary: str = ""
    persona: str = ""
    instructions: str = ""
    model: str = "default"
    reasoning_effort: str | None = None
    tools: list[str] = Field(default_factory=list)
    permission_mode: PermissionMode = PermissionMode.approval
    approval_policy: ApprovalPolicy | None = None
    sandbox_mode: SandboxMode | None = None
    max_concurrent: int = Field(default=1, ge=1, le=16)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("role name must not be empty")
        return value


class GroupConfig(BaseModel):
    """One group is one long-lived team: owner + coco + member role cards."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=80)
    goal: str = ""
    role_cards: list[str] = Field(default_factory=list)
    max_running_instances: int = Field(default=4, ge=1, le=64)
    coco_model: str = "default"
    coco_reasoning_effort: str | None = None
    approval_policy: ApprovalPolicy = ApprovalPolicy.ask
    sandbox_mode: SandboxMode = SandboxMode.workspace_write
    team_enabled: bool = True
    todo_reminder_steps: int = Field(default=64, ge=1, le=10000)


class WorkspaceConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    version: int = 1
    created_at: str | None = None


class ModelInfo(BaseModel):
    """A model exposed by a configured provider (context_window drives compaction)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    display_name: str = ""
    context_window: int = Field(gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    input_modalities: list[str] = Field(default_factory=lambda: ["text"])
    reasoning_efforts: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True

    @field_validator("input_modalities")
    @classmethod
    def _check_modalities(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("input_modalities must contain at least one of text/image")
        cleaned: list[str] = []
        for raw in value:
            mode = str(raw).strip().lower()
            if mode not in {"text", "image"}:
                raise ValueError(f"unknown input modality: {raw}")
            if mode not in cleaned:
                cleaned.append(mode)
        return cleaned

    @field_validator("reasoning_efforts")
    @classmethod
    def _check_efforts(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for key, raw in value.items():
            level = str(key).strip()
            if not level:
                raise ValueError("reasoning effort level must not be empty")
            cleaned[level] = str(raw if raw is not None else "")
        return cleaned


class ProviderConfig(BaseModel):
    """A model provider route. API keys never live in config; only a credential ref does."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1)
    type: str = Protocol.openai_completions.value
    protocol: Protocol = Protocol.openai_completions
    base_url: str = ""
    api_key_env: str | None = None
    models: list[ModelInfo] = Field(default_factory=list)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    headers: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _normalize_protocol(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        doc = dict(data)
        raw = doc.get("protocol") or doc.get("api") or doc.get("type")
        proto = normalize_protocol(raw) if raw else Protocol.openai_completions
        doc["protocol"] = proto.value
        doc["type"] = proto.value
        return doc


class AuxiliaryModelPref(BaseModel):
    """Per-task auxiliary model preference (compaction/title/...)."""

    model_config = ConfigDict(extra="forbid")

    model: str = "automatic"  # automatic | primary | auxiliary | model id / provider::model
    provider: str | None = None
    reasoning_effort: str | None = None

    @field_validator("model")
    @classmethod
    def _strip_model(cls, value: str) -> str:
        return value.strip() or "automatic"


class SpeechConfig(BaseModel):
    """Global speech-to-text model choice (reuses a configured provider's route/key)."""

    model_config = ConfigDict(extra="forbid")

    provider: str = ""
    model: str = ""


class ModelsConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    providers: list[ProviderConfig] = Field(default_factory=list)
    default_model: str | None = None
    default_provider: str | None = None
    auxiliary: dict[str, AuxiliaryModelPref] = Field(default_factory=dict)
    speech: SpeechConfig = Field(default_factory=SpeechConfig)
    revision: int = 0

    def find_model(self, model_id: str | None) -> ModelInfo | None:
        if not model_id:
            return None
        for provider in self.providers:
            for model in provider.models:
                if model.id == model_id and model.enabled:
                    return model
        return None

    def find_entry(self, model_id: str | None) -> tuple[ProviderConfig, ModelInfo] | None:
        if not model_id:
            return None
        provider_id: str | None = None
        wanted = model_id
        if "::" in model_id:
            provider_id, wanted = model_id.split("::", 1)
        # Exact model id match first keeps legacy model-only references working.
        for provider in self.providers:
            if provider_id is not None and provider.id != provider_id:
                continue
            for model in provider.models:
                if model.id == wanted and model.enabled:
                    return provider, model
        if provider_id is None and "/" in model_id:
            left, right = model_id.split("/", 1)
            for provider in self.providers:
                if provider.id != left:
                    continue
                for model in provider.models:
                    if model.id == right and model.enabled:
                        return provider, model
        return None

    def find_provider(self, provider_id: str) -> ProviderConfig | None:
        return next((p for p in self.providers if p.id == provider_id), None)
