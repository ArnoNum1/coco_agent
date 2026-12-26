"""Frozen group history: full-visible messages, search and read helpers.

The raw ledger never loses a message; this module only provides read-only views
used by the history tools (search_history / read_history) and by tests.
"""

from __future__ import annotations

from typing import Any

from coco.core.events import Event, EventType

VISIBLE_TYPES = frozenset(
    {
        EventType.USER_MESSAGE,
        EventType.COCO_MESSAGE,
        EventType.AGENT_REPORT,
        EventType.AGENT_QUESTION,
        EventType.AGENT_MESSAGE,
        EventType.SYSTEM_NOTICE,
    }
)


def _actor_label(event: Event) -> str:
    if event.actor == "owner":
        return "你"
    if event.actor == "coco":
        return "coco"
    return str(event.payload.get("display_name") or event.payload.get("role_name") or event.actor)


def visible_messages(events: list[Event]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ev in events:
        if ev.type not in VISIBLE_TYPES:
            continue
        text = str(ev.payload.get("text") or "")
        if not text:
            continue
        out.append(
            {
                "id": ev.id,
                "seq": ev.seq,
                "ts": ev.ts.isoformat(),
                "type": ev.type.value,
                "actor": _actor_label(ev),
                "text": text,
            }
        )
    return out


def _snippet(text: str, term: str, width: int = 140) -> str:
    flat = " ".join(text.split())
    if not term:
        return flat[:width]
    pos = flat.lower().find(term.lower())
    if pos < 0:
        return flat[:width]
    start = max(0, pos - width // 3)
    piece = flat[start : start + width]
    return ("…" if start > 0 else "") + piece + ("…" if start + width < len(flat) else "")


def search_history(
    events: list[Event],
    query: str = "",
    *,
    kind: str | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Keyword search across all group-visible messages (frozen originals)."""
    messages = visible_messages(events)
    terms = [t for t in (query or "").strip().lower().split() if t]
    scored: list[tuple[int, dict[str, Any]]] = []
    for msg in messages:
        if kind and msg["type"] != kind:
            continue
        text_l = msg["text"].lower()
        if terms:
            score = sum(text_l.count(term) for term in terms)
            if score <= 0:
                continue
        else:
            score = 1
        scored.append((score, msg))
    scored.sort(key=lambda item: (-item[0], -item[1]["seq"]))
    capped = max(1, min(limit, 10))
    results: list[dict[str, Any]] = []
    for _, msg in scored[:capped]:
        results.append(
            {
                "id": msg["id"],
                "seq": msg["seq"],
                "ts": msg["ts"],
                "type": msg["type"],
                "actor": msg["actor"],
                "snippet": _snippet(msg["text"], terms[0] if terms else ""),
            }
        )
    return results


def read_history(
    events: list[Event],
    *,
    message_id: str | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Return a message with its neighbours (or the latest few when no id given)."""
    messages = visible_messages(events)
    capped = max(1, min(limit, 10))
    if message_id:
        idx = next(
            (i for i, m in enumerate(messages) if m["id"] == message_id or str(m["seq"]) == str(message_id)),
            None,
        )
        if idx is None:
            return []
        lo, hi = max(0, idx - 1), min(len(messages), idx + 2)
        return messages[lo:hi]
    return messages[-capped:]
