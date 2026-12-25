from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from coco.core.config import GroupConfig, ModelsConfig, WorkspaceConfig
from coco.workspace import init_workspace, workspace_layout


def test_init_workspace_creates_scaffold(tmp_path: Path) -> None:
    layout = init_workspace(tmp_path, name="demo")
    root = tmp_path.resolve()
    assert layout.coco_dir == root / ".coco"
    for sub in ("roles", "groups", "runs", "memory"):
        assert (layout.coco_dir / sub).is_dir()
    assert (layout.coco_dir / ".gitignore").read_text(encoding="utf-8") == "*\n"

    workspace_doc = yaml.safe_load(layout.workspace_file.read_text(encoding="utf-8"))
    assert WorkspaceConfig.model_validate(workspace_doc).name == "demo"

    models_doc = yaml.safe_load(layout.models_file.read_text(encoding="utf-8"))
    models = ModelsConfig.model_validate(models_doc)
    assert models.providers == []
    assert models.default_model is None

    group_doc = yaml.safe_load((layout.groups_dir / "default.yaml").read_text(encoding="utf-8"))
    group = GroupConfig.model_validate(group_doc)
    assert group.id == "default"
    assert group.role_cards == []
    assert group.max_running_instances == 4


def test_init_workspace_refuses_existing_without_force(tmp_path: Path) -> None:
    init_workspace(tmp_path)
    with pytest.raises(FileExistsError):
        init_workspace(tmp_path)
    layout = init_workspace(tmp_path, force=True)
    assert layout.workspace_file.exists()


def test_workspace_layout_properties(tmp_path: Path) -> None:
    layout = workspace_layout(tmp_path)
    assert layout.roles_dir == tmp_path.resolve() / ".coco" / "roles"
    assert layout.memory_dir == tmp_path.resolve() / ".coco" / "memory"
