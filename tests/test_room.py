from coco.core.demo import build_demo_events, demo_group, demo_roles
from coco.core.room import reduce_events


def _state():
    return reduce_events(build_demo_events(), demo_group().model_dump(mode="json"))


def test_demo_scenario_snapshot() -> None:
    state = _state()
    kinds = [m["kind"] for m in state.messages]
    assert kinds.count("user") == 2
    assert "report" in kinds
    assert "question" in kinds
    assert "approval" in kinds
    assert "role_card_request" in kinds

    assert state.approvals["appr-demo-1"]["status"] == "approved"
    req = state.role_requests["rc-demo-1"]
    assert req["status"] == "pending"
    assert req["mode"] == "create"
    assert req["draft"]["id"] == "security-auditor"
    assert req["markdown"].startswith("# 安全审计")
    assert "安全审计" in req["draft"]["name"]

    assert {a["name"] for a in state.artifacts} == {
        "root-cause.md",
        "fix/token-refresh.diff",
        "tests/auth/refresh.test.ts",
    }
    assert "single-flight" in state.state_brief

    rev = state.instances["inst_rev"]
    assert rev.status == "running"
    assert rev.working
    assert rev.steps and rev.todo

    arch = state.instances["inst_arch"]
    assert arch.status == "done"
    assert not arch.working
    assert arch.finished_at

    tasks = state.tasks()
    assert len(tasks) == 4
    assert {t["by"] for t in tasks} == {"架构师 A", "开发者 A", "开发者 B", "评审 A"}
    assert [i.id for i in state.instances.values() if i.working] == ["inst_rev"]


def test_demo_roles_concurrency_and_permission() -> None:
    roles = demo_roles()
    assert roles["developer"].max_concurrent == 2
    assert roles["reviewer"].max_concurrent == 1
    assert roles["architect"].max_concurrent == 1
    assert roles["architect"].permission_mode.value == "approval"
