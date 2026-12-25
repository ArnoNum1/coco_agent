"""Workspace scaffold stored under ``.coco/``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

WORKSPACE_DIRNAME = ".coco"
WORKSPACE_FILE = "workspace.yaml"
MODELS_FILE = "models.yaml"
SUBDIRS = ("roles", "groups", "runs", "memory")


def _dump_yaml(path: Path, data: dict[str, Any]) -> None:
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


@dataclass(frozen=True)
class WorkspaceLayout:
    root: Path

    @property
    def coco_dir(self) -> Path:
        return self.root / WORKSPACE_DIRNAME

    @property
    def workspace_file(self) -> Path:
        return self.coco_dir / WORKSPACE_FILE

    @property
    def models_file(self) -> Path:
        return self.coco_dir / MODELS_FILE

    @property
    def roles_dir(self) -> Path:
        return self.coco_dir / "roles"

    @property
    def groups_dir(self) -> Path:
        return self.coco_dir / "groups"

    @property
    def runs_dir(self) -> Path:
        return self.coco_dir / "runs"

    @property
    def memory_dir(self) -> Path:
        return self.coco_dir / "memory"


def workspace_layout(root: str | Path) -> WorkspaceLayout:
    return WorkspaceLayout(Path(root).expanduser().resolve())


def default_group_document(name: str = "默认群") -> dict[str, Any]:
    """A fresh group contains only the owner and the built-in supervisor coco."""
    return {
        "id": "default",
        "name": name,
        "goal": "",
        "role_cards": [],
    }


def init_workspace(
    root: str | Path,
    *,
    name: str | None = None,
    force: bool = False,
) -> WorkspaceLayout:
    """Create an empty ``.coco/`` workspace scaffold.

    Raises FileExistsError when ``.coco/`` exists and ``force`` is False.
    """
    layout = workspace_layout(root)
    if layout.coco_dir.exists() and not force:
        raise FileExistsError(f"workspace already initialized: {layout.coco_dir}")

    layout.coco_dir.mkdir(parents=True, exist_ok=True)
    for sub in SUBDIRS:
        (layout.coco_dir / sub).mkdir(parents=True, exist_ok=True)

    # Runtime data (keys, chats, memory) stays out of version control.
    (layout.coco_dir / ".gitignore").write_text("*\n", encoding="utf-8")

    workspace_doc = {
        "name": name or layout.root.name,
        "version": 1,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    models_doc = {
        "providers": [],
        "default_model": None,
    }
    _dump_yaml(layout.workspace_file, workspace_doc)
    _dump_yaml(layout.models_file, models_doc)
    _dump_yaml(layout.groups_dir / "default.yaml", default_group_document())
    return layout
