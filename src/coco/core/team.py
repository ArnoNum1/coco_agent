"""Shared Team task board primitives (dsh agent-team semantics).

Tasks are durable full snapshots with revision CAS, blockedBy DAG edges, owner
identity, writeScopes hints and tombstone deletion. The room projection folds
`team.task` events; tools call the pure operations below through the engine.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

MAX_TASKS = 256
ACTIVE_STATUSES = frozenset({"pending", "in_progress"})
ALL_STATUSES = frozenset({"pending", "in_progress", "completed", "deleted"})


class TeamTaskError(ValueError):
    """Typed task board error surfaced to the model as a compact failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def normalize_write_scopes(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise TeamTaskError("INVALID_WRITE_SCOPES", "write_scopes 必须是相对路径前缀数组")
    scopes: list[str] = []
    for item in raw:
        text = str(item or "").strip().replace("\\", "/")
        if not text or text.startswith("/") or re.match(r"^[A-Za-z]:", text):
            raise TeamTaskError("INVALID_WRITE_SCOPES", f"write_scopes 只接受相对工作区路径：{item}")
        parts = [part for part in text.split("/") if part not in ("", ".")]
        if any(part == ".." for part in parts):
            raise TeamTaskError("INVALID_WRITE_SCOPES", f"write_scopes 不能包含 ..：{item}")
        scope = "/".join(parts)
        if scope and scope not in scopes:
            scopes.append(scope)
    return scopes


def _validate_dependencies(
    task_id: str,
    blocked_by: list[str],
    tasks: dict[str, dict[str, Any]],
) -> list[str]:
    cleaned: list[str] = []
    for raw in blocked_by:
        dep = str(raw or "").strip()
        if not dep:
            continue
        if dep == task_id:
            raise TeamTaskError("TEAM_TASK_CYCLE", f"任务不能依赖自己：{task_id}")
        target = tasks.get(dep)
        if target is None or target.get("status") == "deleted":
            raise TeamTaskError("TEAM_TASK_UNKNOWN_DEPENDENCY", f"依赖的任务不存在或已删除：{dep}")
        if dep not in cleaned:
            cleaned.append(dep)
    # Cycle detection walking the proposed graph.
    graph = {tid: list(str(x) for x in (task.get("blocked_by") or [])) for tid, task in tasks.items()}
    graph[task_id] = cleaned

    def visit(node: str, trail: set[str]) -> None:
        if node in trail:
            raise TeamTaskError("TEAM_TASK_CYCLE", f"任务依赖形成环：{node}")
        trail.add(node)
        for nxt in graph.get(node, []):
            if nxt in graph:
                visit(nxt, trail)
        trail.remove(node)

    visit(task_id, set())
    return cleaned


def _scopes_overlap(a: str, b: str) -> bool:
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def task_view(task: dict[str, Any], tasks: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Decorate a stored task snapshot with readiness and write-scope warnings."""
    view = dict(task)
    blocked_by = [str(x) for x in (task.get("blocked_by") or [])]
    status = str(task.get("status") or "pending")
    ready = status == "pending" and all(
        (tasks.get(dep) or {}).get("status") == "completed" for dep in blocked_by
    )
    view["ready"] = ready
    warnings: list[str] = []
    if status in ACTIVE_STATUSES:
        mine = [str(x) for x in (task.get("write_scopes") or [])]
        for other_id, other in sorted(tasks.items()):
            if other_id == task.get("id") or other.get("status") not in ACTIVE_STATUSES:
                continue
            theirs = [str(x) for x in (other.get("write_scopes") or [])]
            for a in mine:
                for b in theirs:
                    if _scopes_overlap(a, b):
                        warnings.append(
                            f"与 {other_id}（{other.get('status')}）写入范围可能重叠：{a} / {b}"
                        )
    view["write_scope_warnings"] = warnings
    return view


def create_task(
    *,
    tasks: dict[str, dict[str, Any]],
    actor_id: str,
    actor_name: str,
    subject: str,
    description: str = "",
    blocked_by: Any = None,
    write_scopes: Any = None,
    owner_id: str | None = None,
    owner_name: str | None = None,
) -> dict[str, Any]:
    clean_subject = str(subject or "").strip()
    if not clean_subject:
        raise TeamTaskError("TEAM_TASK_INVALID", "缺少任务标题 subject")
    active = [t for t in tasks.values() if t.get("status") != "deleted"]
    if len(active) >= MAX_TASKS:
        raise TeamTaskError("TEAM_TASK_LIMIT", f"任务板最多 {MAX_TASKS} 个未删除任务")
    max_num = 0
    for tid in tasks:
        match = re.match(r"^task-(\d+)$", tid)
        if match:
            max_num = max(max_num, int(match.group(1)))
    tid = f"task-{max_num + 1}"
    deps_raw = blocked_by if isinstance(blocked_by, list) else []
    deps = _validate_dependencies(tid, [str(x) for x in deps_raw], tasks)
    scopes = normalize_write_scopes(write_scopes)
    now = now_iso()
    task = {
        "id": tid,
        "revision": 1,
        "subject": clean_subject,
        "description": str(description or "").strip(),
        "status": "pending",
        "owner_id": owner_id,
        "owner_name": owner_name,
        "blocked_by": deps,
        "write_scopes": scopes,
        "created_by": actor_id,
        "created_by_name": actor_name,
        "created_at": now,
        "updated_at": now,
    }
    tasks[tid] = task
    return task


def update_task(
    *,
    tasks: dict[str, dict[str, Any]],
    task_id: str,
    actor_id: str,
    actor_name: str,
    is_lead: bool,
    action: str,
    expected_revision: int,
    subject: str | None = None,
    description: str | None = None,
    blocked_by: Any = None,
    write_scopes: Any = None,
    owner_id: str | None = None,
    owner_name: str | None = None,
) -> dict[str, Any]:
    task = tasks.get(task_id)
    if task is None:
        raise TeamTaskError("TEAM_TASK_NOT_FOUND", f"找不到任务：{task_id}")
    if task.get("status") == "deleted":
        raise TeamTaskError("TEAM_TASK_DELETED", f"任务已删除：{task_id}")
    if int(expected_revision) != int(task.get("revision", 0)):
        raise TeamTaskError(
            "TEAM_TASK_STALE_REVISION",
            f"任务 {task_id} 修订已过期：expected {expected_revision}, actual {task.get('revision')}",
        )
    status = str(task.get("status") or "pending")
    owner = task.get("owner_id")
    is_owner = owner == actor_id
    new = dict(task)
    if action == "claim":
        if owner is not None and owner != actor_id:
            raise TeamTaskError("TEAM_TASK_ALREADY_OWNED", f"任务 {task_id} 已被 {task.get('owner_name') or owner} 认领")
        if status != "pending":
            raise TeamTaskError("TEAM_TASK_BLOCKED", f"任务 {task_id} 当前状态 {status}，只有 pending 可认领")
        deps = [str(x) for x in (task.get("blocked_by") or [])]
        pending_deps = [dep for dep in deps if (tasks.get(dep) or {}).get("status") != "completed"]
        if pending_deps:
            raise TeamTaskError("TEAM_TASK_BLOCKED", f"任务 {task_id} 依赖未完成：{', '.join(pending_deps)}")
        new["status"] = "in_progress"
        new["owner_id"] = actor_id
        new["owner_name"] = actor_name
    elif action == "complete":
        if not (is_owner or is_lead):
            raise TeamTaskError("TEAM_TASK_FORBIDDEN", "只有任务负责人或 coco 可以完成任务")
        if status != "in_progress":
            raise TeamTaskError("TEAM_TASK_INVALID_STATE", f"任务 {task_id} 当前状态 {status}，不能完成")
        new["status"] = "completed"
    elif action == "release":
        if not (is_owner or is_lead):
            raise TeamTaskError("TEAM_TASK_FORBIDDEN", "只有任务负责人或 coco 可以释放任务")
        new["status"] = "pending"
        new["owner_id"] = None
        new["owner_name"] = None
    elif action == "reopen":
        if not (is_owner or is_lead):
            raise TeamTaskError("TEAM_TASK_FORBIDDEN", "只有任务负责人或 coco 可以重新打开任务")
        if status != "completed":
            raise TeamTaskError("TEAM_TASK_INVALID_STATE", "只有 completed 任务可以重新打开")
        new["status"] = "pending"
        new["owner_id"] = None
        new["owner_name"] = None
    elif action in ("assign", "reassign"):
        if not is_lead:
            raise TeamTaskError("TEAM_TASK_FORBIDDEN", "只有 coco 可以重新分配任务")
        if not owner_id:
            raise TeamTaskError("TEAM_TASK_INVALID", "缺少 owner")
        new["owner_id"] = owner_id
        new["owner_name"] = owner_name or owner_id
        if status == "pending":
            deps = [str(x) for x in (task.get("blocked_by") or [])]
            pending_deps = [dep for dep in deps if (tasks.get(dep) or {}).get("status") != "completed"]
            if pending_deps:
                raise TeamTaskError("TEAM_TASK_BLOCKED", f"任务 {task_id} 依赖未完成：{', '.join(pending_deps)}")
            new["status"] = "in_progress"
    elif action == "edit":
        if not (is_owner or is_lead):
            raise TeamTaskError("TEAM_TASK_FORBIDDEN", "只有任务负责人或 coco 可以编辑任务")
        if subject is not None:
            clean = str(subject).strip()
            if not clean:
                raise TeamTaskError("TEAM_TASK_INVALID", "任务标题不能为空")
            new["subject"] = clean
        if description is not None:
            new["description"] = str(description).strip()
        if blocked_by is not None:
            new["blocked_by"] = _validate_dependencies(task_id, [str(x) for x in blocked_by], tasks)
        if write_scopes is not None:
            new["write_scopes"] = normalize_write_scopes(write_scopes)
    elif action == "delete":
        if not (is_owner or is_lead):
            raise TeamTaskError("TEAM_TASK_FORBIDDEN", "只有任务负责人或 coco 可以删除任务")
        new["status"] = "deleted"
    else:
        raise TeamTaskError("TEAM_TASK_INVALID_ACTION", f"未知任务操作：{action}")
    new["revision"] = int(task.get("revision", 0)) + 1
    new["updated_at"] = now_iso()
    new["updated_by"] = actor_id
    new["updated_by_name"] = actor_name
    tasks[task_id] = new
    return new


def find_task_by_owner_or_name(
    tasks: dict[str, dict[str, Any]],
    ref: str,
) -> dict[str, Any] | None:
    key = str(ref or "").strip()
    if not key:
        return None
    if key in tasks:
        return tasks[key]
    for task in tasks.values():
        if task.get("subject") == key:
            return task
    return None
