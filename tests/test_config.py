from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from coco.core.config import GroupConfig, ModelsConfig, PermissionMode, RoleCard

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "roles"


def test_role_card_defaults() -> None:
    card = RoleCard(id="developer", name="开发者")
    assert card.permission_mode is PermissionMode.approval
    assert card.max_concurrent == 1
    assert card.model == "default"


def test_role_card_full_permission_and_concurrency() -> None:
    card = RoleCard(id="developer", name="开发者", permission_mode="full", max_concurrent=2)
    assert card.permission_mode is PermissionMode.full
    assert card.max_concurrent == 2


def test_role_card_rejects_bad_values() -> None:
    with pytest.raises(ValidationError):
        RoleCard(id="developer", name="开发者", max_concurrent=0)
    with pytest.raises(ValidationError):
        RoleCard(id="Bad Id", name="开发者")
    with pytest.raises(ValidationError):
        RoleCard(id="developer", name="   ")


def test_example_role_cards_validate() -> None:
    files = sorted(EXAMPLES.glob("*.yaml"))
    assert files, "expected example role cards"
    for path in files:
        card = RoleCard.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        assert card.name


def test_group_config_defaults() -> None:
    group = GroupConfig(id="login-401", name="登录态 401 修复", role_cards=["developer", "reviewer"])
    assert group.role_cards == ["developer", "reviewer"]
    assert group.max_running_instances == 4
    assert group.coco_model == "default"


def test_models_config_find_model_ignores_disabled() -> None:
    cfg = ModelsConfig.model_validate(
        {
            "providers": [
                {
                    "id": "gw",
                    "name": "Gateway",
                    "type": "openai_compatible",
                    "base_url": "https://example.test/v1",
                    "models": [
                        {"id": "m1", "context_window": 128000},
                        {"id": "m2", "context_window": 32000, "enabled": False},
                    ],
                }
            ],
            "default_model": "m1",
        }
    )
    assert cfg.find_model("m1") is not None
    assert cfg.find_model("m2") is None
    assert cfg.find_model(None) is None
