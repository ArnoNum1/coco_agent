from __future__ import annotations

import pytest

from coco.core import team


def _board() -> dict[str, dict]:
    return {}


def test_task_dag_claim_complete_release_reopen_and_cas() -> None:
    tasks = _board()
    t1 = team.create_task(
        tasks=tasks,
        actor_id="coco",
        actor_name="coco",
        subject="实现登录修复",
        description="改 refresh",
        write_scopes=["src/auth", "tests/auth"],
    )
    assert t1["id"] == "task-1" and t1["revision"] == 1 and t1["status"] == "pending"
    assert team.task_view(t1, tasks)["ready"] is True

    t2 = team.create_task(
        tasks=tasks,
        actor_id="coco",
        actor_name="coco",
        subject="评审登录修复",
        blocked_by=["task-1"],
        write_scopes=["src/auth/refresh.ts"],
    )
    assert t2["blocked_by"] == ["task-1"]
    assert team.task_view(t2, tasks)["ready"] is False
    warnings = team.task_view(t1, tasks)["write_scope_warnings"]
    assert any("task-2" in w and "重叠" in w for w in warnings)

    with pytest.raises(team.TeamTaskError) as blocked:
        team.update_task(
            tasks=tasks, task_id="task-2", actor_id="inst_rev", actor_name="评审 A", is_lead=False,
            action="claim", expected_revision=1,
        )
    assert blocked.value.code == "TEAM_TASK_BLOCKED"

    with pytest.raises(team.TeamTaskError) as stale:
        team.update_task(
            tasks=tasks, task_id="task-1", actor_id="inst_dev", actor_name="开发者 A", is_lead=False,
            action="claim", expected_revision=99,
        )
    assert stale.value.code == "TEAM_TASK_STALE_REVISION"

    claimed = team.update_task(
        tasks=tasks, task_id="task-1", actor_id="inst_dev", actor_name="开发者 A", is_lead=False,
        action="claim", expected_revision=1,
    )
    assert claimed["status"] == "in_progress" and claimed["owner_id"] == "inst_dev" and claimed["revision"] == 2

    with pytest.raises(team.TeamTaskError) as owned:
        team.update_task(
            tasks=tasks, task_id="task-1", actor_id="inst_other", actor_name="其他人", is_lead=False,
            action="claim", expected_revision=2,
        )
    assert owned.value.code == "TEAM_TASK_ALREADY_OWNED"

    with pytest.raises(team.TeamTaskError) as forbidden:
        team.update_task(
            tasks=tasks, task_id="task-1", actor_id="inst_other", actor_name="其他人", is_lead=False,
            action="complete", expected_revision=2,
        )
    assert forbidden.value.code == "TEAM_TASK_FORBIDDEN"

    completed = team.update_task(
        tasks=tasks, task_id="task-1", actor_id="inst_dev", actor_name="开发者 A", is_lead=False,
        action="complete", expected_revision=2,
    )
    assert completed["status"] == "completed" and completed["revision"] == 3
    assert team.task_view(t2, tasks)["ready"] is True

    rev_claimed = team.update_task(
        tasks=tasks, task_id="task-2", actor_id="inst_rev", actor_name="评审 A", is_lead=False,
        action="claim", expected_revision=1,
    )
    assert rev_claimed["owner_name"] == "评审 A"

    released = team.update_task(
        tasks=tasks, task_id="task-2", actor_id="inst_rev", actor_name="评审 A", is_lead=False,
        action="release", expected_revision=2,
    )
    assert released["status"] == "pending" and released["owner_id"] is None
    reopened = team.update_task(
        tasks=tasks, task_id="task-1", actor_id="coco", actor_name="coco", is_lead=True,
        action="reopen", expected_revision=3,
    )
    assert reopened["status"] == "pending" and reopened["owner_id"] is None


def test_task_assign_only_lead_edit_scopes_cycles_and_delete() -> None:
    tasks = _board()
    team.create_task(tasks=tasks, actor_id="coco", actor_name="coco", subject="A")
    team.create_task(tasks=tasks, actor_id="coco", actor_name="coco", subject="B", blocked_by=["task-1"])

    with pytest.raises(team.TeamTaskError) as forbidden:
        team.update_task(
            tasks=tasks, task_id="task-2", actor_id="inst_dev", actor_name="开发者 A", is_lead=False,
            action="assign", expected_revision=1, owner_id="inst_dev", owner_name="开发者 A",
        )
    assert forbidden.value.code == "TEAM_TASK_FORBIDDEN"

    assigned = team.update_task(
        tasks=tasks, task_id="task-1", actor_id="coco", actor_name="coco", is_lead=True,
        action="assign", expected_revision=1, owner_id="inst_dev", owner_name="开发者 A",
    )
    assert assigned["status"] == "in_progress" and assigned["owner_id"] == "inst_dev"

    edited = team.update_task(
        tasks=tasks, task_id="task-2", actor_id="coco", actor_name="coco", is_lead=True,
        action="edit", expected_revision=1, subject="B2", description="评审 A", write_scopes=["src/"],
    )
    assert edited["subject"] == "B2" and edited["write_scopes"] == ["src"]

    with pytest.raises(team.TeamTaskError) as cycle:
        team.update_task(
            tasks=tasks, task_id="task-1", actor_id="coco", actor_name="coco", is_lead=True,
            action="edit", expected_revision=2, blocked_by=["task-2"],
        )
    assert cycle.value.code == "TEAM_TASK_CYCLE"

    with pytest.raises(team.TeamTaskError) as bad_scope:
        team.create_task(tasks=tasks, actor_id="coco", actor_name="coco", subject="C", write_scopes=["../etc"])
    assert bad_scope.value.code == "INVALID_WRITE_SCOPES"
    with pytest.raises(team.TeamTaskError) as missing_dep:
        team.create_task(tasks=tasks, actor_id="coco", actor_name="coco", subject="D", blocked_by=["task-99"])
    assert missing_dep.value.code == "TEAM_TASK_UNKNOWN_DEPENDENCY"

    deleted = team.update_task(
        tasks=tasks, task_id="task-2", actor_id="coco", actor_name="coco", is_lead=True,
        action="delete", expected_revision=2,
    )
    assert deleted["status"] == "deleted"
    with pytest.raises(team.TeamTaskError) as gone:
        team.update_task(
            tasks=tasks, task_id="task-2", actor_id="coco", actor_name="coco", is_lead=True,
            action="complete", expected_revision=3,
        )
    assert gone.value.code == "TEAM_TASK_DELETED"


def test_task_ids_monotonic_and_task_ref_by_subject() -> None:
    tasks = _board()
    team.create_task(tasks=tasks, actor_id="coco", actor_name="coco", subject="A")
    team.update_task(
        tasks=tasks, task_id="task-1", actor_id="coco", actor_name="coco", is_lead=True,
        action="delete", expected_revision=1,
    )
    second = team.create_task(tasks=tasks, actor_id="coco", actor_name="coco", subject="B")
    assert second["id"] == "task-2"  # tombstones never reuse ids
    assert team.find_task_by_owner_or_name(tasks, "B")["id"] == "task-2"
