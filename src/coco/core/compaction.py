"""Token estimation and deterministic tool-result pruning for compaction."""

from __future__ import annotations

import json
from typing import Any

PRUNE_THRESHOLD_CHARS = 8192
PRUNE_HEAD_CHARS = 4096
PRUNE_TAIL_CHARS = 1024


def tokens_from_chars(chars: int) -> int:
    """Cheap token estimate (~0.7 tokens per char for mixed CJK/Latin text)."""
    return max(1, int(chars * 0.7))


def estimate_text_tokens(text: str) -> int:
    return tokens_from_chars(len(text or ""))


def estimate_messages_tokens(messages: list[dict[str, Any]]) -> int:
    try:
        raw = json.dumps(messages, ensure_ascii=False)
    except (TypeError, ValueError):
        raw = str(messages)
    return tokens_from_chars(len(raw))


def prune_text(
    text: str,
    *,
    threshold_chars: int = PRUNE_THRESHOLD_CHARS,
    head_chars: int = PRUNE_HEAD_CHARS,
    tail_chars: int = PRUNE_TAIL_CHARS,
) -> tuple[str, bool]:
    """Replace the middle of oversized tool text with a bounded marker."""
    raw = str(text)
    if len(raw) <= threshold_chars:
        return raw, False
    head = max(0, min(head_chars, len(raw)))
    tail = max(0, min(tail_chars, max(0, len(raw) - head)))
    removed = len(raw) - head - tail
    marker = f"\n...[middle pruned: {removed} chars]...\n"
    if head + len(marker) + tail > threshold_chars:
        budget = max(0, threshold_chars - len(marker))
        head = budget // 2
        tail = budget - head
        if tail > len(raw) - head:
            tail = len(raw) - head
    out = raw[:head] + marker + (raw[-tail:] if tail > 0 else "")
    return out, True


def prune_messages_tool_results(
    messages: list[dict[str, Any]],
    *,
    threshold_chars: int = PRUNE_THRESHOLD_CHARS,
    head_chars: int = PRUNE_HEAD_CHARS,
    tail_chars: int = PRUNE_TAIL_CHARS,
) -> list[dict[str, Any]]:
    """Return messages with oversized tool result contents pruned (does not mutate input)."""
    out: list[dict[str, Any]] = []
    for msg in messages:
        if msg.get("role") != "tool":
            out.append(msg)
            continue
        content, pruned = prune_text(
            str(msg.get("content") or ""),
            threshold_chars=threshold_chars,
            head_chars=head_chars,
            tail_chars=tail_chars,
        )
        if pruned:
            copy = dict(msg)
            copy["content"] = content
            out.append(copy)
        else:
            out.append(msg)
    return out
