"""Persisted registry of local workspaces (stored under COCO_HOME/workspaces.yaml)."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml


class WorkspaceRegistry:
    """Keeps a small list of known workspace folders and the active workspace id."""

    def __init__(self, home: Path) -> None:
        self.home = Path(home).expanduser().resolve()
        self.path = self.home / "workspaces.yaml"
        self._data = self._load()

    @staticmethod
    def _default() -> dict[str, Any]:
        return {"version": 1, "active_id": None, "workspaces": []}

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._default()
        try:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return self._default()
        if not isinstance(raw, dict):
            return self._default()
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in raw.get("workspaces") or []:
            if not isinstance(item, dict):
                continue
            wid = str(item.get("id") or "").strip()
            path = str(item.get("path") or "").strip()
            name = str(item.get("name") or "").strip()
            if not wid or not path or wid in seen:
                continue
            seen.add(wid)
            rows.append(
                {
                    "id": wid,
                    "name": name or Path(path).name or wid,
                    "path": path,
                    "created_at": str(item.get("created_at") or ""),
                }
            )
        active = str(raw.get("active_id") or "").strip() or None
        if active and all(row["id"] != active for row in rows):
            active = rows[0]["id"] if rows else None
        return {"version": 1, "active_id": active, "workspaces": rows}

    def _save(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(yaml.safe_dump(self._data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        tmp.replace(self.path)

    @staticmethod
    def _norm(path: str | Path) -> str:
        try:
            return os.path.normcase(str(Path(path).expanduser().resolve()))
        except OSError:
            return os.path.normcase(str(path))

    def list(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._data.get("workspaces") or []]

    def get(self, workspace_id: str | None) -> dict[str, Any] | None:
        if not workspace_id:
            return None
        for row in self._data.get("workspaces") or []:
            if row.get("id") == workspace_id:
                return dict(row)
        return None

    def active_id(self) -> str | None:
        return self._data.get("active_id")

    def find_by_path(self, path: str | Path) -> dict[str, Any] | None:
        target = self._norm(path)
        for row in self._data.get("workspaces") or []:
            if self._norm(row.get("path") or "") == target:
                return dict(row)
        return None

    def add(self, name: str, path: str | Path, *, workspace_id: str | None = None) -> dict[str, Any]:
        resolved = str(Path(path).expanduser().resolve())
        existing = self.find_by_path(resolved)
        if existing is not None:
            return existing
        entry = {
            "id": workspace_id or ("ws_" + uuid4().hex[:10]),
            "name": (name or "").strip() or Path(resolved).name or "工作空间",
            "path": resolved,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        self._data.setdefault("workspaces", []).append(entry)
        self._save()
        return dict(entry)

    def rename(self, workspace_id: str, name: str) -> dict[str, Any]:
        clean = (name or "").strip()
        if not clean:
            raise ValueError("工作空间名称不能为空")
        for row in self._data.get("workspaces") or []:
            if row.get("id") == workspace_id:
                row["name"] = clean[:80]
                self._save()
                return dict(row)
        raise KeyError(workspace_id)

    def remove(self, workspace_id: str) -> dict[str, Any]:
        rows = self._data.get("workspaces") or []
        for idx, row in enumerate(rows):
            if row.get("id") == workspace_id:
                removed = rows.pop(idx)
                if self._data.get("active_id") == workspace_id:
                    self._data["active_id"] = None
                self._save()
                return dict(removed)
        raise KeyError(workspace_id)

    def set_active(self, workspace_id: str | None) -> None:
        if workspace_id is not None and self.get(workspace_id) is None:
            raise KeyError(workspace_id)
        self._data["active_id"] = workspace_id
        self._save()
