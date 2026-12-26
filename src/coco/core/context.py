"""Runtime context snapshots: provenance + stable hashes for model-visible context."""

from __future__ import annotations

import hashlib
from typing import Any


def text_hash(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()[:16]


def build_context_snapshot(
    *,
    sections: dict[str, str],
    permission: dict[str, Any] | None = None,
    plan_mode: bool = False,
    team_enabled: bool = True,
    model: str | None = None,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    section_meta = {
        name: {"hash": text_hash(text), "chars": len(text)}
        for name, text in sections.items()
    }
    snapshot: dict[str, Any] = {
        "sections": section_meta,
        "permission": dict(permission or {}),
        "plan_mode": bool(plan_mode),
        "team_enabled": bool(team_enabled),
        "model": model,
        "reasoning_effort": reasoning_effort,
    }
    raw = repr(sorted(section_meta.items())) + repr(sorted((permission or {}).items())) + repr(plan_mode)
    snapshot["hash"] = text_hash(raw)
    return snapshot
