"""Replay helpers: reconstruct model-visible requests and inspect ledger history.

The append-only ledger is the source of truth. LLM_REQUEST events snapshot the
exact messages sent to the model; LLM_ATTEMPT/LLM_RETRY record failures without
ever entering derived model history.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from coco.core.events import Event, EventType


def model_requests(events: list[Event]) -> list[dict[str, Any]]:
    """Return recorded LLM request payloads in ledger order."""
    return [
        dict(ev.payload)
        for ev in events
        if ev.type is EventType.LLM_REQUEST
    ]


def derive_model_messages(
    events: list[Event], request_id: str | None = None
) -> list[dict[str, Any]]:
    """Reconstruct the exact messages of a recorded request (last request when no id)."""
    requests = model_requests(events)
    if not requests:
        return []
    if request_id is None:
        payload = requests[-1]
    else:
        payload = next((p for p in requests if str(p.get("request_id")) == request_id), {})
    messages = payload.get("messages") if isinstance(payload, dict) else None
    return [dict(m) for m in messages if isinstance(m, dict)] if isinstance(messages, list) else []


def replay_summary(events: list[Event]) -> dict[str, Any]:
    """Aggregate log-only facts for inspection without calling any model."""
    counts = Counter(ev.type.value for ev in events)
    retries = [
        {
            "retry_id": ev.payload.get("retry_id"),
            "code": ev.payload.get("code"),
            "delay_ms": ev.payload.get("delay_ms"),
            "attempt": ev.payload.get("attempt"),
        }
        for ev in events
        if ev.type is EventType.LLM_RETRY
    ]
    attempts = [
        {
            "request_id": ev.payload.get("request_id"),
            "attempt": ev.payload.get("attempt"),
            "status": ev.payload.get("status"),
            "code": ev.payload.get("code"),
        }
        for ev in events
        if ev.type is EventType.LLM_ATTEMPT
    ]
    tool_calls = [
        {
            "call_id": ev.payload.get("call_id"),
            "tool": ev.payload.get("tool"),
            "instance_id": ev.payload.get("instance_id"),
        }
        for ev in events
        if ev.type is EventType.TOOL_CALL
    ]
    compactions = [
        {
            "lock_id": ev.payload.get("lock_id"),
            "session": ev.payload.get("session"),
            "summary": ev.payload.get("summary"),
            "shadowed_seqs": ev.payload.get("shadowed_seqs"),
        }
        for ev in events
        if ev.type is EventType.COMPACTION_SUMMARY
    ]
    snapshots = [ev.payload for ev in events if ev.type is EventType.CONTEXT_SNAPSHOT]
    return {
        "events": len(events),
        "counts": dict(sorted(counts.items())),
        "retries": retries,
        "attempts": attempts,
        "tool_calls": tool_calls,
        "compactions": compactions,
        "last_context_snapshot": snapshots[-1] if snapshots else None,
    }


def validate_event_log(events: list[Event]) -> list[str]:
    """Return human-readable problems with seq ordering / required references."""
    problems: list[str] = []
    last_seq = 0
    seen_ids: set[str] = set()
    for idx, ev in enumerate(events):
        if ev.seq <= last_seq:
            problems.append(f"事件 #{idx + 1} seq 非递增：{ev.seq} <= {last_seq}")
        last_seq = ev.seq
        if ev.id in seen_ids:
            problems.append(f"事件 seq={ev.seq} id 重复：{ev.id}")
        seen_ids.add(ev.id)
        if ev.type in {EventType.TOOL_RESULT, EventType.LLM_ATTEMPT, EventType.COMPACTION_END}:
            if not ev.payload:
                problems.append(f"事件 seq={ev.seq} {ev.type.value} 缺少 payload")
    return problems
