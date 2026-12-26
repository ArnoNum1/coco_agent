"""Projection of the append-only ledger into the room snapshot used by the UI and engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from coco.core.events import Event, EventType
from coco.core.permissions import ApprovalOutcome, normalize_approval_decision, preset_key_for
from coco.core.team import task_view


def _iso(event: Event) -> str:
    return event.ts.isoformat()


def _task_sort_key(task_id: str) -> tuple[int, str]:
    if task_id.startswith("task-") and task_id[5:].isdigit():
        return (int(task_id[5:]), task_id)
    return (0, task_id)


@dataclass
class InstanceState:
    id: str
    role_id: str
    role_name: str
    display_name: str
    task: str = ""
    status: str = "running"
    steps: list[dict[str, Any]] = field(default_factory=list)
    todo: list[dict[str, Any]] = field(default_factory=list)
    started_at: str = ""
    finished_at: str | None = None
    worktree: str = ""
    branch: str = ""

    @property
    def working(self) -> bool:
        return self.status in {"running", "waiting_coco", "waiting_approval"}

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "role_id": self.role_id,
            "role_name": self.role_name,
            "display_name": self.display_name,
            "task": self.task,
            "status": self.status,
            "working": self.working,
            "steps": self.steps,
            "todo": self.todo,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "worktree": self.worktree,
            "branch": self.branch,
        }


@dataclass
class RoomState:
    group: dict[str, Any]
    messages: list[dict[str, Any]] = field(default_factory=list)
    instances: dict[str, InstanceState] = field(default_factory=dict)
    approvals: dict[str, dict[str, Any]] = field(default_factory=dict)
    role_requests: dict[str, dict[str, Any]] = field(default_factory=dict)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    state_brief: str = ""
    group_todos: list[dict[str, Any]] = field(default_factory=list)
    team_tasks: dict[str, dict[str, Any]] = field(default_factory=dict)
    plan_mode: bool = False
    plan_requests: dict[str, dict[str, Any]] = field(default_factory=dict)
    approval_policy: str = "ask"
    permission_preset: str = "workspace-write"
    sandbox_mode: str = "workspace-write"
    team_enabled: bool = True
    context_snapshot: dict[str, Any] = field(default_factory=dict)

    def instance_name(self, instance_id: str) -> str:
        inst = self.instances.get(instance_id)
        return inst.display_name if inst else instance_id

    def tasks(self) -> list[dict[str, Any]]:
        if self.group_todos:
            return [
                {
                    "id": str(t.get("id", "")),
                    "title": str(t.get("title", "")),
                    "by": str(t.get("by", "coco")),
                    "status": str(t.get("status", "pending")),
                    "role_name": "",
                }
                for t in self.group_todos
            ]
        rows: list[dict[str, Any]] = []
        for inst in self.instances.values():
            if inst.status == "done":
                tstatus = "done"
            elif inst.status == "failed":
                tstatus = "failed"
            elif inst.status == "running":
                tstatus = "active"
            else:
                tstatus = "waiting"
            rows.append(
                {
                    "id": inst.id,
                    "title": inst.task,
                    "by": inst.display_name,
                    "status": tstatus,
                    "role_name": inst.role_name,
                }
            )
        return rows

    def team_task_views(self) -> list[dict[str, Any]]:
        active_ids = [
            tid for tid, task in self.team_tasks.items() if task.get("status") != "deleted"
        ]
        return [
            task_view(self.team_tasks[tid], self.team_tasks)
            for tid in sorted(active_ids, key=_task_sort_key)
        ]

    def to_dict(self, roles: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        return {
            "group": self.group,
            "messages": self.messages,
            "instances": [inst.to_dict() for inst in self.instances.values()],
            "approvals": list(self.approvals.values()),
            "role_requests": list(self.role_requests.values()),
            "artifacts": self.artifacts,
            "state_brief": self.state_brief,
            "tasks": self.tasks(),
            "team_tasks": self.team_task_views(),
            "team_enabled": self.team_enabled,
            "plan_mode": self.plan_mode,
            "plan_requests": list(self.plan_requests.values()),
            "approval_policy": self.approval_policy,
            "permission_preset": preset_key_for(self.sandbox_mode, self.approval_policy),
            "sandbox_mode": self.sandbox_mode,
            "context_snapshot": self.context_snapshot,
            "working": [inst.id for inst in self.instances.values() if inst.working],
            "roles": roles or [],
        }


def reduce_events(events: list[Event], group: dict[str, Any]) -> RoomState:
    state = RoomState(
        group=group,
        approval_policy=str(group.get("approval_policy") or "ask"),
        sandbox_mode=str(group.get("sandbox_mode") or "workspace-write"),
        team_enabled=bool(group.get("team_enabled", True)),
    )
    for ev in events:
        p = ev.payload
        t = ev.type
        if t is EventType.USER_MESSAGE:
            state.messages.append(
                {"id": ev.id, "seq": ev.seq, "ts": _iso(ev), "kind": "user", "actor": "owner", "actor_name": "你", "text": str(p.get("text", ""))}
            )
        elif t is EventType.COCO_MESSAGE:
            state.messages.append(
                {
                    "id": ev.id,
                    "seq": ev.seq,
                    "ts": _iso(ev),
                    "kind": "coco",
                    "actor": "coco",
                    "actor_name": "coco",
                    "text": str(p.get("text", "")),
                    "to": str(p.get("to", "")),
                }
            )
        elif t is EventType.AGENT_REPORT:
            iid = str(p.get("instance_id", ev.actor))
            inst = state.instances.get(iid)
            name = str(p.get("display_name") or (inst.display_name if inst else p.get("role_name") or iid))
            role_name = str(p.get("role_name") or (inst.role_name if inst else ""))
            for idx, art in enumerate(p.get("artifacts") or []):
                if not isinstance(art, dict):
                    continue
                state.artifacts.append(
                    {
                        "id": f"{iid}-{ev.seq}-{idx}",
                        "name": str(art.get("name", f"artifact-{idx}")),
                        "kind": str(art.get("kind", "text")),
                        "desc": str(art.get("desc", "")),
                        "by": name,
                        "body": str(art.get("body", art.get("html", ""))),
                    }
                )
            state.messages.append(
                {
                    "id": ev.id,
                    "seq": ev.seq,
                    "ts": _iso(ev),
                    "kind": "report",
                    "actor": iid,
                    "actor_name": name,
                    "role_name": role_name,
                    "text": str(p.get("text", "")),
                }
            )
        elif t is EventType.AGENT_QUESTION:
            iid = str(p.get("instance_id", ev.actor))
            inst = state.instances.get(iid)
            name = str(p.get("display_name") or (inst.display_name if inst else iid))
            state.messages.append(
                {
                    "id": ev.id,
                    "seq": ev.seq,
                    "ts": _iso(ev),
                    "kind": "question",
                    "actor": iid,
                    "actor_name": name,
                    "role_name": str(p.get("role_name") or (inst.role_name if inst else "")),
                    "text": str(p.get("text", "")),
                }
            )
        elif t is EventType.SYSTEM_NOTICE:
            state.messages.append(
                {"id": ev.id, "seq": ev.seq, "ts": _iso(ev), "kind": "system", "actor": "system", "actor_name": "system", "text": str(p.get("text", ""))}
            )
        elif t is EventType.INSTANCE_SPAWNED:
            iid = str(p["instance_id"])
            state.instances[iid] = InstanceState(
                id=iid,
                role_id=str(p.get("role_id", "")),
                role_name=str(p.get("role_name", "")),
                display_name=str(p.get("display_name", iid)),
                task=str(p.get("task", "")),
                started_at=_iso(ev),
                worktree=str(p.get("worktree", "")),
                branch=str(p.get("branch", "")),
            )
        elif t is EventType.INSTANCE_STATUS:
            inst = state.instances.get(str(p.get("instance_id", "")))
            if inst:
                inst.status = str(p.get("status", inst.status))
        elif t is EventType.INSTANCE_STEP:
            inst = state.instances.get(str(p.get("instance_id", "")))
            if inst:
                inst.steps.append(
                    {"s": str(p.get("s", "done")), "t": str(p.get("t", "")), "m": str(p.get("m", "")), "ts": _iso(ev)}
                )
        elif t is EventType.TODO_UPDATED:
            inst = state.instances.get(str(p.get("instance_id", "")))
            if inst:
                inst.todo = [
                    {"s": str(item.get("s", "pending")), "t": str(item.get("t", ""))}
                    for item in (p.get("items") or [])
                    if isinstance(item, dict)
                ]
        elif t is EventType.INSTANCE_FINISHED:
            inst = state.instances.get(str(p.get("instance_id", "")))
            if inst:
                inst.status = str(p.get("status", "done"))
                inst.finished_at = _iso(ev)
        elif t is EventType.INSTANCE_WORKTREE:
            inst = state.instances.get(str(p.get("instance_id", "")))
            if inst:
                inst.worktree = str(p.get("worktree", ""))
                inst.branch = str(p.get("branch", ""))
        elif t is EventType.APPROVAL_REQUESTED:
            aid = str(p.get("id", ev.id))
            iid = str(p.get("instance_id", ""))
            name = state.instance_name(iid)
            state.approvals[aid] = {
                "id": aid,
                "instance_id": iid,
                "actor_name": name,
                "action": str(p.get("action", "")),
                "detail": str(p.get("detail", "")),
                "status": "pending",
                "outcome": None,
                "call_id": str(p.get("call_id", "")),
                "ts": _iso(ev),
            }
            state.messages.append(
                {
                    "id": ev.id,
                    "seq": ev.seq,
                    "ts": _iso(ev),
                    "kind": "approval",
                    "actor": iid,
                    "actor_name": name,
                    "approval_id": aid,
                    "text": str(p.get("detail", "")),
                }
            )
        elif t is EventType.APPROVAL_RESOLVED:
            aid = str(p.get("id", ""))
            if aid in state.approvals:
                raw_decision = str(p.get("decision", "approved"))
                if p.get("outcome"):
                    try:
                        outcome = ApprovalOutcome(str(p["outcome"]))
                    except ValueError:
                        outcome, _ = normalize_approval_decision(raw_decision)
                else:
                    outcome, _ = normalize_approval_decision(raw_decision)
                _, legacy = normalize_approval_decision(
                    raw_decision if raw_decision in {"approved", "rejected"} else outcome.value
                )
                state.approvals[aid]["status"] = p.get("legacy_status") or legacy
                state.approvals[aid]["outcome"] = outcome.value
        elif t is EventType.ROLE_CARD_REQUESTED:
            rid = str(p.get("id", ev.id))
            draft = p.get("draft") or {}
            state.role_requests[rid] = {
                "id": rid,
                "draft": draft,
                "markdown": str(p.get("markdown") or ""),
                "status": "pending",
                "ts": _iso(ev),
                "role_id": str(draft.get("id", "")),
                "mode": str(p.get("mode") or "create"),
            }
            state.messages.append(
                {
                    "id": ev.id,
                    "seq": ev.seq,
                    "ts": _iso(ev),
                    "kind": "role_card_request",
                    "actor": "coco",
                    "actor_name": "coco",
                    "request_id": rid,
                    "text": str(p.get("reason", "建议新增一个岗位卡，请确认权限与模型。")),
                }
            )
        elif t is EventType.ROLE_CARD_RESOLVED:
            rid = str(p.get("id", ""))
            if rid in state.role_requests:
                state.role_requests[rid]["status"] = str(p.get("decision", "approved"))
                if p.get("role_id"):
                    state.role_requests[rid]["role_id"] = str(p["role_id"])
        elif t is EventType.GROUP_STATE_UPDATED:
            state.state_brief = str(p.get("text", ""))
        elif t is EventType.TASK_UPDATED:
            state.group_todos = [
                {
                    "id": str(item.get("id", "")) or f"task-{idx + 1}",
                    "title": str(item.get("title", "")),
                    "status": str(item.get("status", "pending")),
                    "by": str(item.get("by", "coco")),
                }
                for idx, item in enumerate(p.get("items") or [])
                if isinstance(item, dict)
            ]
        elif t is EventType.TEAM_TASK:
            task = p.get("task")
            if isinstance(task, dict) and task.get("id"):
                tid = str(task["id"])
                current = state.team_tasks.get(tid)
                if current is None or int(task.get("revision", 0)) >= int(current.get("revision", 0)):
                    state.team_tasks[tid] = dict(task)
        elif t is EventType.AGENT_MESSAGE:
            iid = str(p.get("instance_id") or ev.actor)
            inst = state.instances.get(iid)
            state.messages.append(
                {
                    "id": ev.id,
                    "seq": ev.seq,
                    "ts": _iso(ev),
                    "kind": "agent_message",
                    "actor": iid,
                    "actor_name": str(p.get("display_name") or (inst.display_name if inst else iid)),
                    "to": str(p.get("to", "")),
                    "text": str(p.get("text", "")),
                }
            )
        elif t is EventType.PLAN_MODE:
            state.plan_mode = bool(p.get("active", False))
        elif t is EventType.PLAN_REQUESTED:
            pid = str(p.get("id", ev.id))
            plan_text = str(p.get("plan", ""))
            state.plan_requests[pid] = {
                "id": pid,
                "plan": plan_text,
                "status": "pending",
                "feedback": "",
                "ts": _iso(ev),
            }
            state.messages.append(
                {
                    "id": ev.id,
                    "seq": ev.seq,
                    "ts": _iso(ev),
                    "kind": "plan_request",
                    "actor": "coco",
                    "actor_name": "coco",
                    "request_id": pid,
                    "text": str(p.get("reason") or "coco 提交了执行计划，等待你批准。"),
                }
            )
        elif t is EventType.PLAN_RESOLVED:
            pid = str(p.get("id", ""))
            if pid in state.plan_requests:
                state.plan_requests[pid]["status"] = str(p.get("decision", "approved"))
                state.plan_requests[pid]["feedback"] = str(p.get("feedback", ""))
        elif t is EventType.APPROVAL_POLICY:
            state.approval_policy = str(p.get("policy") or state.approval_policy)
        elif t is EventType.PERMISSION_PRESET:
            if p.get("preset"):
                state.permission_preset = str(p["preset"])
            if p.get("sandbox_mode"):
                state.sandbox_mode = str(p["sandbox_mode"])
            if p.get("approval_policy"):
                state.approval_policy = str(p["approval_policy"])
        elif t is EventType.CONTEXT_SNAPSHOT:
            snap = p.get("snapshot")
            if isinstance(snap, dict):
                state.context_snapshot = dict(snap)
    return state
