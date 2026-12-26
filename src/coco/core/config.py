"""Pydantic configuration schemas for workspaces, groups, role cards and models."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PermissionMode(StrEnum):
    """Permission mode of a non-coco role card."""

    approval = "approval"  # 只读放行；有副作用的动作先征求用户批准
    full = "full"  # 设定卡里的工具直接执行，不逐次询问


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
    tools: list[str] = Field(default_factory=list)
    permission_mode: PermissionMode = PermissionMode.approval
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
    enabled: bool = True


class ProviderConfig(BaseModel):
    """OpenAI-compatible provider (v0.1). API keys never live in role cards."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1)
    type: str = "openai_compatible"
    base_url: str = ""
    api_key_env: str | None = None
    models: list[ModelInfo] = Field(default_factory=list)


class ModelsConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    providers: list[ProviderConfig] = Field(default_factory=list)
    default_model: str | None = None

    def find_model(self, model_id: str | None) -> ModelInfo | None:
        if not model_id:
            return None
        for provider in self.providers:
            for model in provider.models:
                if model.id == model_id and model.enabled:
                    return model
        return None
