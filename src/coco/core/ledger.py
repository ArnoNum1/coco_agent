"""Append-only JSONL ledger stored per group under ``.coco/runs/<group>/``."""

from __future__ import annotations

from pathlib import Path

from coco.core.events import Event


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
            if line:
                events.append(Event.model_validate_json(line))
        return events

    def append(self, event: Event) -> Event:
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(event.model_dump_json() + "\n")
        return event
