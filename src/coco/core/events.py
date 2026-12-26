"""Append-only group ledger event model and coco trigger classification."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class EventType(StrEnum):
    # The only three events that wake coco (debounced and serialized per group).
    USER_MESSAGE = "user.message"
    AGENT_REPORT = "agent.report"
    AGENT_QUESTION = "agent.question"

    # Recorded in the ledger for transparency, but never wake coco.
    COCO_MESSAGE = "coco.message"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_RESOLVED = "approval.resolved"
    ROLE_CARD_REQUESTED = "role_card.requested"
    ROLE_CARD_RESOLVED = "role_card.resolved"
    INSTANCE_SPAWNED = "instance.spawned"
    INSTANCE_STATUS = "instance.status"
    INSTANCE_STEP = "instance.step"
    INSTANCE_FINISHED = "instance.finished"
    INSTANCE_WORKTREE = "instance.worktree"
    TODO_UPDATED = "todo.updated"
    TASK_UPDATED = "task.updated"
    GROUP_STATE_UPDATED = "group.state.updated"
    SYSTEM_NOTICE = "system.notice"

    # ---- dsh-aligned runtime/session events (log-only, never wake coco) ----
    LLM_REQUEST = "llm.request"
    LLM_ATTEMPT = "llm.attempt"
    LLM_RETRY = "llm.retry"
    LLM_RETRY_STARTED = "llm.retry_started"
    TOOL_CALL = "tool.call"
    TOOL_RESULT = "tool.result"
    TOOL_REMINDER = "tool.reminder"
    CONTEXT_INJECTED = "context.injected"
    CONTEXT_SNAPSHOT = "context.snapshot"
    COMPACTION_START = "compaction.start"
    COMPACTION_SUMMARY = "compaction.summary"
    COMPACTION_END = "compaction.end"
    COMPACTION_PRUNE = "compaction.prune"
    TODO_REMINDER = "todo.reminder"
    TEAM_TASK = "team.task"
    AGENT_MESSAGE = "agent.message"
    PLAN_MODE = "plan.mode"
    PLAN_REQUESTED = "plan.requested"
    PLAN_RESOLVED = "plan.resolved"
    PERMISSION_PRESET = "permission.preset"
    APPROVAL_POLICY = "approval.policy"


COCO_TRIGGER_EVENTS: frozenset[EventType] = frozenset(
    {
        EventType.USER_MESSAGE,
        EventType.AGENT_REPORT,
        EventType.AGENT_QUESTION,
    }
)


def wakes_coco(event_type: EventType | str) -> bool:
    """Return True only for the three events that wake coco."""
    return EventType(event_type) in COCO_TRIGGER_EVENTS


SCHEMA_VERSION = 2


class Event(BaseModel):
    """Envelope stored in the append-only group ledger."""

    model_config = ConfigDict(extra="allow")

    schema_version: int = SCHEMA_VERSION
    seq: int = Field(default=0, ge=0)
    id: str = Field(default_factory=lambda: uuid4().hex)
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))
    group_id: str
    type: EventType
    actor: str = "system"
    payload: dict[str, Any] = Field(default_factory=dict)
    source_event_seqs: list[int] = Field(default_factory=list)

    @property
    def triggers_coco(self) -> bool:
        return wakes_coco(self.type)
