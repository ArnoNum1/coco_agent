"""Workspace configuration store: groups and role cards under .coco/."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from coco.core.config import GroupConfig, RoleCard, WorkspaceConfig
from coco.workspace import WorkspaceLayout, workspace_layout


def _slug(value: str) -> str:
    raw = "".join(
        ch.lower() if ch.isascii() and (ch.isalnum() or ch in "_-") else "-" for ch in value.strip()
    )
    slug = "-".join(part for part in raw.split("-") if part)
    return slug[:50] or "group"


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-" + uuid4().hex[:8])
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _dump_yaml_atomic(path: Path, data: Any) -> None:
    """Write YAML via a temp file + os.replace so concurrent readers never see partial content."""
    _write_text_atomic(path, yaml.safe_dump(data, allow_unicode=True, sort_keys=False))


class WorkspaceStore:
    def __init__(self, root: str | Path) -> None:
        self.layout: WorkspaceLayout = workspace_layout(root)
        self.root = self.layout.root
        self._lock = threading.RLock()

    @property
    def initialized(self) -> bool:
        return self.layout.workspace_file.exists()

    def workspace_name(self) -> str:
        with self._lock:
            if self.layout.workspace_file.exists():
                doc = yaml.safe_load(self.layout.workspace_file.read_text(encoding="utf-8")) or {}
                return WorkspaceConfig.model_validate(doc).name
            return self.root.name

    def set_workspace_name(self, name: str) -> str:
        clean = (name or "").strip()
        if not clean:
            raise ValueError("工作空间名称不能为空")
        with self._lock:
            if self.layout.workspace_file.exists():
                doc = yaml.safe_load(self.layout.workspace_file.read_text(encoding="utf-8")) or {}
                if not isinstance(doc, dict):
                    doc = {}
                doc["name"] = clean[:80]
                _dump_yaml_atomic(self.layout.workspace_file, doc)
                return clean[:80]
            return self.root.name

    # ---- groups -----------------------------------------------------
    def list_groups(self) -> list[GroupConfig]:
        with self._lock:
            groups: list[GroupConfig] = []
            if self.layout.groups_dir.is_dir():
                for path in sorted(self.layout.groups_dir.glob("*.yaml")):
                    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                    groups.append(GroupConfig.model_validate(doc))
            return groups

    def get_group(self, group_id: str) -> GroupConfig | None:
        return next((g for g in self.list_groups() if g.id == group_id), None)

    def save_group(self, group: GroupConfig) -> GroupConfig:
        with self._lock:
            _dump_yaml_atomic(self.layout.groups_dir / f"{group.id}.yaml", group.model_dump(mode="json"))
            return group

    def create_group(self, name: str, goal: str = "", group_id: str | None = None) -> GroupConfig:
        with self._lock:
            gid = _slug(group_id or name)
            existing = {g.id for g in self.list_groups()}
            base, n = gid, 2
            while gid in existing:
                gid = f"{base}-{n}"
                n += 1
            group = GroupConfig(id=gid, name=name.strip() or "新群", goal=goal)
            return self.save_group(group)

    # ---- roles ------------------------------------------------------
    def list_roles(self) -> list[RoleCard]:
        with self._lock:
            roles: list[RoleCard] = []
            if self.layout.roles_dir.is_dir():
                for path in sorted(self.layout.roles_dir.glob("*.yaml")):
                    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                    roles.append(RoleCard.model_validate(doc))
            return roles

    def get_role(self, role_id: str) -> RoleCard | None:
        return next((r for r in self.list_roles() if r.id == role_id), None)

    def save_role(self, card: RoleCard) -> RoleCard:
        with self._lock:
            _dump_yaml_atomic(self.layout.roles_dir / f"{card.id}.yaml", card.model_dump(mode="json"))
            return card

    def role_markdown_path(self, role_id: str) -> Path:
        return self.layout.roles_dir / f"{role_id}.md"

    def read_role_markdown(self, role_id: str) -> str:
        with self._lock:
            path = self.role_markdown_path(role_id)
            if not path.exists():
                return ""
            try:
                return path.read_text(encoding="utf-8")
            except OSError:
                return ""

    def save_role_markdown(self, role_id: str, markdown: str) -> None:
        with self._lock:
            _write_text_atomic(self.role_markdown_path(role_id), markdown)

    def add_role_to_group(self, group_id: str, role_id: str) -> GroupConfig:
        with self._lock:
            group = self.get_group(group_id)
            if group is None:
                raise KeyError(f"group not found: {group_id}")
            if role_id not in group.role_cards:
                group.role_cards.append(role_id)
                self.save_group(group)
            return group

    @staticmethod
    def role_dict(card: RoleCard) -> dict[str, Any]:
        return card.model_dump(mode="json")

    # ---- org architecture copy (settings + relations only) -----------
    def export_org(self) -> dict[str, Any]:
        """Export role cards and reporting relations only.

        Never includes groups, memory, todo lists, chat history, runs or artifacts.
        """
        cards = self.list_roles()
        markdowns = {card.id: self.read_role_markdown(card.id) for card in cards}
        return {
            "version": 1,
            "roles": [card.model_dump(mode="json") for card in cards],
            "relations": [{"role": card.id, "reports_to": "coco"} for card in cards],
            "markdowns": {rid: text for rid, text in markdowns.items() if text},
        }

    def import_org(self, doc: Any) -> list[RoleCard]:
        raw_roles = doc.get("roles") if isinstance(doc, dict) else None
        if not isinstance(raw_roles, list):
            raise ValueError("组织架构文件缺少 roles 列表")
        cards = [RoleCard.model_validate(item) for item in raw_roles]
        for card in cards:
            self.save_role(card)
        markdowns = doc.get("markdowns") if isinstance(doc, dict) else None
        if isinstance(markdowns, dict):
            for rid, text in markdowns.items():
                if isinstance(text, str) and text.strip():
                    self.save_role_markdown(str(rid), text)
        return cards
