"""Append-only JSONL ledger stored per group under ``.coco/runs/<group>/``."""

from __future__ import annotations

import json
from pathlib import Path

from coco.core.events import SCHEMA_VERSION, Event


class EventLedger:
    """Stores every event; when ``base_dir`` is None the ledger is memory-only."""

    def __init__(self, base_dir: Path | None = None, group_id: str = "default") -> None:
        self.path: Path | None = None
        if base_dir is not None:
            self.path = base_dir / group_id / "events.jsonl"
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> list[Event]:
        if self.path is None or not self.path.exists():
            return []
        events: list[Event] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"事件账本损坏（无法解析 JSON）：{exc}") from exc
            version = int(raw.get("schema_version", 1) or 1)
            if version > SCHEMA_VERSION:
                raise ValueError(f"事件账本格式版本过新：{version} > {SCHEMA_VERSION}")
            raw["schema_version"] = SCHEMA_VERSION
            events.append(Event.model_validate(raw))
        return events

    def append(self, event: Event) -> Event:
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(event.model_dump_json() + "\n")
        return event
