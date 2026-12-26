"""Guarded tool execution pipeline (dsh tools/pre-execute -> guards -> execute -> post).

Engine-owned tool bodies are wrapped by this pipeline so approval, timeouts,
repeat-call reminders, result normalization and logging share one path.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coco.core.permissions import ApprovalOutcome, decision_allows, normalize_approval_decision


@dataclass
class ToolInvocation:
    actor_id: str
    actor_name: str
    tool_name: str
    args: dict[str, Any]
    call_id: str = ""
    is_coco: bool = False
    instance_id: str | None = None
    role: Any = None
    root: Path | None = None
    timeout_ms: int | None = None
    requires_approval: bool = False
    approval_policy: str = "ask"
    request_approval: Callable[[], Awaitable[str]] | None = None
    approval_id: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolOutcome:
    content: str = ""
    is_error: bool = False
    code: str = ""
    status: str = "ok"  # ok | error | denied | timeout
    additional_contexts: list[str] = field(default_factory=list)
    approval_outcome: str | None = None
    duration_ms: int = 0
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class PreDecision:
    kind: str = "allow"  # allow | deny | ask
    outcome: ToolOutcome | None = None


PreHook = Callable[[ToolInvocation], Awaitable[PreDecision | None] | PreDecision | None]
Guard = Callable[[ToolInvocation], ToolOutcome | None]
PostHook = Callable[[ToolInvocation, ToolOutcome], Awaitable[ToolOutcome] | ToolOutcome]


class RepeatToolGuard:
    """Suggest breaking loops when identical calls repeat at configured thresholds."""

    def __init__(
        self,
        thresholds: tuple[int, ...] = (3, 5, 8),
        *,
        exclude: set[str] | None = None,
        restart_after: set[str] | None = None,
        arguments_preview_chars: int = 500,
    ) -> None:
        self.thresholds = tuple(sorted(set(thresholds)))
        self.exclude = exclude if exclude is not None else {
            "todo_write",
            "update_task",
            "team_task_create",
            "team_task_list",
            "team_task_get",
            "team_task_update",
            "wait_agent",
        }
        self.restart_after = restart_after if restart_after is not None else {
            "wait_agent",
            "ask_coco",
            "send_message",
        }
        self.arguments_preview_chars = arguments_preview_chars
        self._chains: dict[str, tuple[str, int]] = {}

    def reset_all(self) -> None:
        self._chains.clear()

    def reset_actor(self, actor_id: str) -> None:
        self._chains.pop(actor_id, None)

    @staticmethod
    def _canonical(args: dict[str, Any]) -> str:
        try:
            return json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
        except (TypeError, ValueError):
            return str(args)

    def observe(self, actor_id: str, tool_name: str, args: dict[str, Any]) -> str | None:
        if tool_name in self.restart_after:
            self._chains.pop(actor_id, None)
            return None
        if tool_name in self.exclude:
            return None
        key = tool_name + ":" + self._canonical(args)
        previous = self._chains.get(actor_id)
        count = previous[1] + 1 if previous is not None and previous[0] == key else 1
        self._chains[actor_id] = (key, count)
        if count not in self.thresholds:
            return None
        if count == self.thresholds[0]:
            return (
                f"[循环提醒] 你已连续 {count} 次用相同参数调用 {tool_name}；"
                "请先检查上一次结果，再决定是否换一种方法或结束任务。"
            )
        preview = self._canonical(args)[: self.arguments_preview_chars]
        return (
            f"[循环提醒] 你已连续 {count} 次用相同参数调用 {tool_name}（参数：{preview}）；"
            "请停止重复，基于已有证据改变方法或汇报进展。"
        )


class ToolPipeline:
    """Composable pre-hooks, monotonic guards, timeout wrapper and post-hooks."""

    def __init__(
        self,
        *,
        repeat_guard: RepeatToolGuard | None = None,
        max_timeout_ms: int = 900_000,
    ) -> None:
        self.pre_hooks: list[PreHook] = []
        self.guards: list[Guard] = []
        self.post_hooks: list[PostHook] = []
        self.repeat_guard = repeat_guard or RepeatToolGuard()
        self.max_timeout_ms = max_timeout_ms

    def add_pre(self, hook: PreHook) -> None:
        self.pre_hooks.append(hook)

    def add_guard(self, guard: Guard) -> None:
        self.guards.append(guard)

    def add_post(self, hook: PostHook) -> None:
        self.post_hooks.append(hook)

    @staticmethod
    def _denied(outcome: ApprovalOutcome) -> ToolOutcome:
        if outcome is ApprovalOutcome.cancelled:
            message = "这次操作已取消（审批被撤回或实例停止），工具没有执行。"
        elif outcome is ApprovalOutcome.unavailable:
            message = "审批不可用（无人应答），已按拒绝处理，工具没有执行。"
        else:
            message = "用户拒绝了这次操作；请不要重复尝试，换一种做法或向 coco 说明。"
        return ToolOutcome(
            content=message,
            is_error=True,
            code="APPROVAL_" + outcome.value.upper().replace("-", "_"),
            status="denied",
            approval_outcome=outcome.value,
        )

    async def execute(
        self,
        invocation: ToolInvocation,
        body: Callable[[ToolInvocation], Awaitable[ToolOutcome | str]],
    ) -> ToolOutcome:
        started = time.perf_counter()
        # 1) pre-execute waterfall hooks (permission / hooks / policy)
        for hook in self.pre_hooks:
            result = hook(invocation)
            decision = await result if asyncio.iscoroutine(result) or hasattr(result, "__await__") else result
            if decision is None:
                continue
            if decision.kind == "deny":
                outcome = decision.outcome or ToolOutcome(
                    content="工具调用被策略拒绝。", is_error=True, code="PRE_DENY", status="denied"
                )
                outcome.duration_ms = int((time.perf_counter() - started) * 1000)
                return outcome
            if decision.kind == "ask":
                if invocation.request_approval is None:
                    outcome = self._denied(ApprovalOutcome.unavailable)
                    outcome.duration_ms = int((time.perf_counter() - started) * 1000)
                    return outcome
                raw_decision = await invocation.request_approval()
                normalized, _ = normalize_approval_decision(raw_decision)
                if not decision_allows(normalized.value):
                    outcome = self._denied(normalized)
                    outcome.duration_ms = int((time.perf_counter() - started) * 1000)
                    return outcome
        # 2) built-in approval gate (fail-closed)
        if invocation.requires_approval:
            if invocation.request_approval is None:
                outcome = self._denied(ApprovalOutcome.unavailable)
                outcome.duration_ms = int((time.perf_counter() - started) * 1000)
                return outcome
            raw_decision = await invocation.request_approval()
            normalized, _ = normalize_approval_decision(raw_decision)
            if not decision_allows(normalized.value):
                outcome = self._denied(normalized)
                outcome.duration_ms = int((time.perf_counter() - started) * 1000)
                return outcome
        # 3) monotonic guards: deny or abstain
        for guard in self.guards:
            blocked = guard(invocation)
            if blocked is not None:
                blocked.duration_ms = int((time.perf_counter() - started) * 1000)
                return blocked
        # 4) execute wrapper (timeout + exception normalization)
        timeout_ms = invocation.timeout_ms
        if timeout_ms is not None and timeout_ms > 0:
            try:
                raw_outcome = await asyncio.wait_for(body(invocation), timeout=min(timeout_ms, self.max_timeout_ms) / 1000.0)
            except TimeoutError:
                outcome = ToolOutcome(
                    content=f"Error: tool call timed out after {timeout_ms}ms",
                    is_error=True,
                    code="TOOL_TIMEOUT",
                    status="timeout",
                )
                raw_outcome = outcome
        else:
            try:
                raw_outcome = await body(invocation)
            except Exception as exc:  # noqa: BLE001
                raw_outcome = ToolOutcome(content=f"工具执行失败：{exc}", is_error=True, code="TOOL_ERROR", status="error")
        if isinstance(raw_outcome, str):
            outcome = ToolOutcome(content=raw_outcome)
        elif isinstance(raw_outcome, ToolOutcome):
            outcome = raw_outcome
        else:
            outcome = ToolOutcome(content=str(raw_outcome))
        # 5) post-execute hooks: accept / block / replace / add context
        for hook in self.post_hooks:
            result = hook(invocation, outcome)
            if asyncio.iscoroutine(result) or hasattr(result, "__await__"):
                result = await result
            if isinstance(result, ToolOutcome):
                outcome = result
        # 6) repeat-tool reminder (suggestive, never blocks)
        reminder = self.repeat_guard.observe(invocation.actor_id, invocation.tool_name, invocation.args)
        if reminder:
            outcome.meta["reminder"] = reminder
            outcome.content = (outcome.content + "\n\n" + reminder).strip()
        # 7) finalize content-only invariant
        outcome.content = str(outcome.content)
        outcome.duration_ms = int((time.perf_counter() - started) * 1000)
        return outcome
