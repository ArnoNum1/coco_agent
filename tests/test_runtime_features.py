from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from coco.appconfig import ModelRegistry
from coco.core.config import (
    ModelInfo,
    ProviderConfig,
    RetryPolicy,
    RoleCard,
)
from coco.core.engine import RoomEngine
from coco.core.events import EventType
from coco.core.llm import LLMError, LLMReply
from coco.core.permissions import effective_permission, preset_catalog
from coco.core.replay import derive_model_messages, model_requests, replay_summary
from coco.core.store import WorkspaceStore
from coco.core.toolpipe import RepeatToolGuard, ToolInvocation, ToolOutcome, ToolPipeline
from coco.workspace import init_workspace


def _models(tmp_path: Path, *, configured: bool = True, retry: RetryPolicy | None = None) -> ModelRegistry:
    reg = ModelRegistry(tmp_path / "coco-home")
    if configured:
        reg.upsert_provider(
            ProviderConfig(
                id="gw",
                name="Gateway",
                base_url="http://127.0.0.1:1/v1",
                retry_policy=retry
                or RetryPolicy(max_retries=2, initial_delay_ms=0, max_delay_ms=0, jitter_ratio=0.0),
                models=[ModelInfo(id="m-one", context_window=128000, max_output_tokens=2048)],
            ),
            api_key="sk-test",
        )
        reg.set_default_model("m-one")
    return reg


def _role(role_id: str = "developer", **overrides: Any) -> RoleCard:
    data: dict[str, Any] = {
        "id": role_id,
        "name": "开发者",
        "summary": "写代码",
        "persona": "务实",
        "instructions": "完成任务",
        "tools": ["read", "write", "edit", "run_tests"],
        "permission_mode": "approval",
        "max_concurrent": 1,
    }
    data.update(overrides)
    return RoleCard.model_validate(data)


def _engine(
    tmp_path: Path,
    *,
    roles: list[RoleCard] | None = None,
    configured: bool = True,
    retry: RetryPolicy | None = None,
    ask_timeout: float = 2.0,
) -> RoomEngine:
    root = tmp_path / "proj"
    if not root.exists():
        init_workspace(root, name="Proj")
    store = WorkspaceStore(root)
    cards = roles or []
    for card in cards:
        store.save_role(card)
    group = store.get_group("default")
    assert group is not None
    group.role_cards = [c.id for c in cards]
    store.save_group(group)
    return RoomEngine(
        store,
        "default",
        _models(tmp_path, configured=configured, retry=retry),
        ask_timeout=ask_timeout,
    )


async def _spawn_state(engine: RoomEngine, iid: str, role: RoleCard, display_name: str) -> None:
    await engine._emit(
        EventType.INSTANCE_SPAWNED,
        "coco",
        {
            "instance_id": iid,
            "role_id": role.id,
            "role_name": role.name,
            "display_name": display_name,
            "task": "task",
        },
        notify=False,
    )


def test_llm_request_attempt_retry_events_and_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path, retry=RetryPolicy(mode="normal", max_retries=1, initial_delay_ms=0, max_delay_ms=0, jitter_ratio=0.0))
        calls = {"n": 0}

        async def fake_chat(model: object, messages: object, tools: object = None, **kwargs: object) -> LLMReply:
            del model, messages, tools, kwargs
            calls["n"] += 1
            if calls["n"] == 1:
                raise LLMError("upstream down", code="SERVER", status=503)
            return LLMReply(content="恢复后回复", tool_calls=[])

        monkeypatch.setattr("coco.core.engine.chat", fake_chat)
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "你好"}, notify=False)
        await engine.run_coco_appraisal()
        assert calls["n"] == 2
        assert any(m["kind"] == "coco" and m["text"] == "恢复后回复" for m in engine.state.messages)

        types = [ev.type for ev in engine.events]
        assert types.count(EventType.LLM_REQUEST) == 1
        assert types.count(EventType.LLM_ATTEMPT) == 2
        assert types.count(EventType.LLM_RETRY) == 1
        assert types.count(EventType.LLM_RETRY_STARTED) == 1
        attempt_events = [ev for ev in engine.events if ev.type is EventType.LLM_ATTEMPT]
        assert [ev.payload["status"] for ev in attempt_events] == ["error", "ok"]
        assert attempt_events[0].payload["code"] == "SERVER"
        retry_ev = next(ev for ev in engine.events if ev.type is EventType.LLM_RETRY)
        assert retry_ev.payload["delay_ms"] == 0 and retry_ev.payload["mode"] == "normal"
        # Retry event is persisted before the retry starts.
        assert types.index(EventType.LLM_RETRY) < types.index(EventType.LLM_RETRY_STARTED) < len(types) - 1

        requests = model_requests(engine.events)
        assert len(requests) == 1
        assert requests[0]["purpose"] == "appraisal"
        derived = derive_model_messages(engine.events)
        assert derived and "你好" in json.dumps(derived, ensure_ascii=False)
        assert "upstream down" not in json.dumps(derived, ensure_ascii=False)
        summary = replay_summary(engine.events)
        assert len(summary["attempts"]) == 2 and len(summary["retries"]) == 1

        # Non-retryable errors fail once and surface a system notice.
        engine2 = _engine(tmp_path / "b", retry=RetryPolicy(max_retries=5, initial_delay_ms=0, max_delay_ms=0, jitter_ratio=0.0))
        calls2 = {"n": 0}

        async def bad_chat(model: object, messages: object, tools: object = None, **kwargs: object) -> LLMReply:
            del model, messages, tools, kwargs
            calls2["n"] += 1
            raise LLMError("bad key", code="INVALID_CREDENTIAL", status=401)

        monkeypatch.setattr("coco.core.engine.chat", bad_chat)
        await engine2._emit(EventType.USER_MESSAGE, "owner", {"text": "hi"}, notify=False)
        await engine2.run_coco_appraisal()
        assert calls2["n"] == 1
        assert [ev.type for ev in engine2.events].count(EventType.LLM_RETRY) == 0
        assert any(ev.type is EventType.SYSTEM_NOTICE and "coco 调用模型失败" in ev.payload["text"] for ev in engine2.events)

    asyncio.run(scenario())


def test_repeat_guard_and_tool_pipeline_timeout() -> None:
    guard = RepeatToolGuard(thresholds=(3, 5), exclude={"todo_write"})
    assert guard.observe("a", "read", {"path": "x"}) is None
    assert guard.observe("a", "read", {"path": "x"}) is None
    third = guard.observe("a", "read", {"path": "x"})
    assert third is not None and "循环提醒" in third and "read" in third
    # Excluded calls neither count nor reset; different args restart the chain.
    assert guard.observe("a", "todo_write", {"items": []}) is None
    assert guard.observe("a", "read", {"path": "x"}) is None
    assert guard.observe("a", "read", {"path": "y"}) is None
    guard.reset_all()

    async def scenario() -> None:
        pipeline = ToolPipeline(repeat_guard=guard)
        seen: list[str] = []

        def guard_hook(inv: ToolInvocation) -> ToolOutcome | None:
            seen.append(inv.tool_name)
            return None

        pipeline.add_guard(guard_hook)

        async def slow_body(inv: ToolInvocation) -> ToolOutcome:
            await asyncio.sleep(0.2)
            return ToolOutcome(content="done")

        inv = ToolInvocation(actor_id="x", actor_name="X", tool_name="read", args={}, timeout_ms=20)
        outcome = await pipeline.execute(inv, slow_body)
        assert outcome.status == "timeout" and outcome.code == "TOOL_TIMEOUT"
        assert "timed out after 20ms" in outcome.content
        assert seen == ["read"]

        async def fast_body(inv: ToolInvocation) -> str:
            return "ok-body"

        outcome2 = await pipeline.execute(ToolInvocation(actor_id="y", actor_name="Y", tool_name="read", args={"path": "z"}), fast_body)
        assert outcome2.status == "ok" and outcome2.content == "ok-body"

    asyncio.run(scenario())


def test_approval_outcomes_and_permission_presets(tmp_path: Path) -> None:
    async def scenario() -> None:
        role = _role("developer", tools=["write"])
        engine = _engine(tmp_path, roles=[role])
        await _spawn_state(engine, "inst_a", role, "开发者 A")
        target = Path(engine.workspace_root) / "notes" / "a.txt"

        # cancelled outcome fails closed with a distinct message
        task = asyncio.create_task(
            engine._exec_worker_tool("inst_a", role, "write", {"path": "notes/a.txt", "content": "x"})
        )
        await asyncio.sleep(0.05)
        pending = [a for a in engine.state.approvals.values() if a["status"] == "pending"]
        assert len(pending) == 1 and pending[0]["call_id"]
        assert await engine.resolve_approval(pending[0]["id"], "cancelled") is True
        cancelled = await asyncio.wait_for(task, timeout=2)
        assert "取消" in cancelled
        assert not target.exists()
        assert engine.state.approvals[pending[0]["id"]]["outcome"] == "cancelled"

        # closed outcome unavailable also rejects
        task2 = asyncio.create_task(
            engine._exec_worker_tool("inst_a", role, "write", {"path": "notes/b.txt", "content": "x"})
        )
        await asyncio.sleep(0.05)
        pending2 = [a for a in engine.state.approvals.values() if a["status"] == "pending"]
        assert await engine.resolve_approval(pending2[0]["id"], "unavailable") is True
        unavailable = await asyncio.wait_for(task2, timeout=2)
        assert "拒绝" in unavailable
        assert engine.state.approvals[pending2[0]["id"]]["outcome"] == "unavailable"

        # group approval_policy=never deterministically rejects without waiting
        assert await engine.set_approval_policy("never") == "never"
        before = len(engine.state.approvals)
        denied = await engine._exec_worker_tool("inst_a", role, "write", {"path": "notes/c.txt", "content": "x"})
        assert "拒绝" in denied
        assert not (Path(engine.workspace_root) / "notes" / "c.txt").exists()
        assert len(engine.state.approvals) == before + 1
        newest = list(engine.state.approvals.values())[-1]
        assert newest["status"] == "rejected" and newest["outcome"] == "rejected"
        assert engine.snapshot()["approval_policy"] == "never"

        # preset switching updates knobs and snapshot
        payload = await engine.set_permission_preset("danger-full-access")
        assert payload["preset"] == "danger-full-access"
        assert engine.group.sandbox_mode.value == "danger-full-access"
        assert engine.group.approval_policy.value == "never"
        assert engine.snapshot()["permission_preset"] == "danger-full-access"
        await engine.set_permission_preset("workspace-write")
        assert engine.group.approval_policy.value == "ask"
        with pytest.raises(ValueError):
            await engine.set_permission_preset("nope")
        assert {p["id"] for p in preset_catalog()} >= {"workspace-write", "danger-full-access", "custom"}

        full = effective_permission(_role("full", permission_mode="full"))
        assert full["preset"] == "danger-full-access" and full["approval_policy"] == "never"
        ask = effective_permission(_role("ask"))
        assert ask["preset"] == "workspace-write" and ask["approval_policy"] == "ask"

        # read-only sandbox rejects side-effect tools before prompting for approval
        await engine.update_group(sandbox_mode="read-only", approval_policy="ask")
        before_ro = len(engine.state.approvals)
        ro_denied = await engine._exec_worker_tool("inst_a", role, "write", {"path": "notes/ro.txt", "content": "x"})
        assert "只读沙箱" in ro_denied
        assert len(engine.state.approvals) == before_ro
        assert not (Path(engine.workspace_root) / "notes" / "ro.txt").exists()

    asyncio.run(scenario())


def test_team_task_tools_and_snapshot_projection(tmp_path: Path) -> None:
    async def scenario() -> None:
        dev = _role("developer", name="开发者")
        rev = _role("reviewer", name="评审", tools=["read"])
        engine = _engine(tmp_path, roles=[dev, rev])
        await _spawn_state(engine, "inst_dev", dev, "开发者 A")
        await _spawn_state(engine, "inst_rev", rev, "评审 A")

        created = json.loads(await engine._exec_coco_tool("team_task_create", {"subject": "实现登录", "write_scopes": ["src/auth"]}))
        assert created["ok"] is True and created["task"]["id"] == "task-1" and created["task"]["ready"] is True
        created2 = json.loads(
            await engine._exec_coco_tool(
                "team_task_create",
                {"subject": "评审登录", "blocked_by": ["task-1"], "write_scopes": ["src/auth/refresh.ts"]},
            )
        )
        assert created2["task"]["id"] == "task-2" and created2["task"]["ready"] is False

        blocked = json.loads(
            await engine._exec_worker_tool(
                "inst_rev", rev, "team_task_update", {"task_id": "task-2", "action": "claim", "revision": 1}
            )
        )
        assert blocked["ok"] is False and blocked["code"] == "TEAM_TASK_BLOCKED"

        claimed = json.loads(
            await engine._exec_worker_tool(
                "inst_dev", dev, "team_task_update", {"task_id": "task-1", "action": "claim", "revision": 1}
            )
        )
        assert claimed["ok"] is True and claimed["task"]["status"] == "in_progress"
        assert claimed["task"]["owner_id"] == "inst_dev" and claimed["task"]["owner_name"] == "开发者 A"
        snap = engine.snapshot()
        t1 = next(t for t in snap["team_tasks"] if t["id"] == "task-1")
        assert any("task-2" in w for w in t1["write_scope_warnings"])

        stale = json.loads(
            await engine._exec_worker_tool(
                "inst_dev", dev, "team_task_update", {"task_id": "task-1", "action": "complete", "revision": 1}
            )
        )
        assert stale["ok"] is False and stale["code"] == "TEAM_TASK_STALE_REVISION"

        completed = json.loads(
            await engine._exec_worker_tool(
                "inst_dev", dev, "team_task_update", {"task_id": "task-1", "action": "complete", "revision": 2}
            )
        )
        assert completed["ok"] is True and completed["task"]["status"] == "completed"
        rev_claim = json.loads(
            await engine._exec_worker_tool(
                "inst_rev", rev, "team_task_update", {"task_id": "task-2", "action": "claim", "revision": 1}
            )
        )
        assert rev_claim["ok"] is True and rev_claim["task"]["status"] == "in_progress"

        listed = json.loads(await engine._exec_worker_tool("inst_dev", dev, "team_task_list", {"status": "completed"}))
        assert [t["id"] for t in listed["tasks"]] == ["task-1"]
        got = json.loads(await engine._exec_worker_tool("inst_rev", rev, "team_task_get", {"task_id": "task-2"}))
        assert got["ok"] is True and got["task"]["owner_name"] == "评审 A"
        worker_assign = json.loads(
            await engine._exec_worker_tool(
                "inst_dev", dev, "team_task_update",
                {"task_id": "task-2", "action": "assign", "revision": 2, "owner": "inst_dev"},
            )
        )
        assert worker_assign["code"] == "TEAM_TASK_FORBIDDEN"
        reassigned = json.loads(
            await engine._exec_coco_tool(
                "team_task_update",
                {"task_id": "task-2", "action": "assign", "revision": 2, "owner": "inst_dev"},
            )
        )
        assert reassigned["ok"] is True and reassigned["task"]["owner_name"] == "开发者 A"
        deleted = json.loads(
            await engine._exec_coco_tool(
                "team_task_update", {"task_id": "task-2", "action": "delete", "revision": 3}
            )
        )
        assert deleted["ok"] is True and deleted["task"]["status"] == "deleted"
        assert [t["id"] for t in engine.snapshot()["team_tasks"]] == ["task-1"]
        agents = await engine._exec_worker_tool("inst_dev", dev, "list_agents", {})
        assert "coco" in agents and "开发者 A" in agents and "评审 A" in agents
        team_state = await engine._exec_coco_tool("read_group_state", {})
        assert "共享任务板" in team_state and "task-1" in team_state

    asyncio.run(scenario())


def test_plan_mode_and_exit_plan_mode(tmp_path: Path) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path, roles=[_role()])
        await engine.submit_user_message("/plan")
        assert engine.snapshot()["plan_mode"] is True
        await engine.submit_user_message("/plan off")
        assert engine.snapshot()["plan_mode"] is False
        assert not any((s.get("function") or {}).get("name") == "exit_plan_mode" for s in engine._coco_tool_specs())

        await engine.submit_user_message("/plan 设计登录修复方案")
        assert engine.snapshot()["plan_mode"] is True
        assert engine.state.messages[-1]["kind"] == "user" and engine.state.messages[-1]["text"] == "设计登录修复方案"
        assert any((s.get("function") or {}).get("name") == "exit_plan_mode" for s in engine._coco_tool_specs())

        task = asyncio.create_task(
            engine._exec_coco_tool("exit_plan_mode", {"plan": "# 计划\n1. 改 refresh\n2. 补测试"})
        )
        for _ in range(40):
            pending = [r for r in engine.state.plan_requests.values() if r["status"] == "pending"]
            if pending:
                break
            await asyncio.sleep(0.01)
        assert pending
        req = pending[0]
        assert "# 计划" in req["plan"]
        assert any(m["kind"] == "plan_request" and m.get("request_id") == req["id"] for m in engine.state.messages)
        assert await engine.resolve_plan(req["id"], "keep_planning", "补上回滚方案") is True
        kept = await asyncio.wait_for(task, timeout=2)
        assert "继续规划" in kept and "补上回滚方案" in kept
        assert engine.snapshot()["plan_mode"] is True
        assert engine.state.plan_requests[req["id"]]["status"] == "keep_planning"

        task2 = asyncio.create_task(engine._exec_coco_tool("exit_plan_mode", {"plan": "# 计划 v2"}))
        for _ in range(40):
            pending2 = [r for r in engine.state.plan_requests.values() if r["status"] == "pending"]
            if pending2:
                break
            await asyncio.sleep(0.01)
        assert pending2
        req2 = pending2[0]
        assert await engine.resolve_plan(req2["id"], "approved") is True
        approved = await asyncio.wait_for(task2, timeout=2)
        assert "批准" in approved
        assert engine.snapshot()["plan_mode"] is False
        assert engine.state.plan_requests[req2["id"]]["status"] == "approved"
        assert await engine.resolve_plan(req2["id"], "approved") is False
        # exit_plan_mode outside plan mode returns a hint instead of hanging
        assert "不在计划模式" in await engine._exec_coco_tool("exit_plan_mode", {"plan": "x"})

    asyncio.run(scenario())


def test_worker_messaging_wait_agent_and_todo_reminder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        dev = _role("developer", name="开发者", tools=["read"], max_concurrent=2)
        rev = _role("reviewer", name="评审", tools=["read"])
        engine = _engine(tmp_path, roles=[dev, rev])
        group = engine.store.get_group("default")
        assert group is not None
        group.todo_reminder_steps = 2
        engine.group.todo_reminder_steps = 2
        engine.store.save_group(group)
        await _spawn_state(engine, "inst_dev", dev, "开发者 A")
        await _spawn_state(engine, "inst_rev", rev, "评审 A")

        sent = await engine._exec_worker_tool("inst_dev", dev, "send_message", {"to": "评审 A", "text": "请看一下"})
        assert "已发送给 评审 A" in sent
        got = await engine._exec_worker_tool("inst_rev", rev, "wait_agent", {"timeout": 0.05})
        assert got == "来自 开发者 A 的消息：请看一下"
        empty = await engine._exec_worker_tool("inst_rev", rev, "wait_agent", {"timeout": 0.02})
        assert empty == "暂无新消息。"
        to_coco = await engine._exec_worker_tool("inst_dev", dev, "send_message", {"to": "coco", "text": "需要确认"})
        assert "coco" in to_coco
        assert any(ev.type is EventType.AGENT_QUESTION and ev.payload.get("text") == "需要确认" for ev in engine.events)
        assert any(m["kind"] == "agent_message" and m["text"] == "请看一下" for m in engine.state.messages)

        # Full worker loop: todo_write -> repeated reads -> reminder injected + repeat guard reminder.
        (Path(engine.workspace_root) / "note.txt").write_text("hello", encoding="utf-8")
        script = [
            LLMReply(content="", tool_calls=[{"id": "c1", "name": "todo_write", "arguments": {"items": [{"text": "看代码", "status": "in_progress"}]}}]),
            LLMReply(content="", tool_calls=[{"id": "c2", "name": "read", "arguments": {"path": "note.txt"}}]),
            LLMReply(content="", tool_calls=[{"id": "c3", "name": "read", "arguments": {"path": "note.txt"}}]),
            LLMReply(content="", tool_calls=[{"id": "c4", "name": "read", "arguments": {"path": "note.txt"}}]),
            LLMReply(content="", tool_calls=[{"id": "c5", "name": "post_report", "arguments": {"summary": "完成"}}]),
        ]
        snapshots: list[str] = []

        async def fake_chat(model: object, messages: list[dict[str, Any]], tools: object = None, **kwargs: object) -> LLMReply:
            del model, tools, kwargs
            snapshots.append(json.dumps(messages, ensure_ascii=False))
            return script.pop(0)

        monkeypatch.setattr("coco.core.engine.chat", fake_chat)
        iid, err = await engine._spawn_instance("developer", "实现功能")
        assert iid is not None and err == ""
        worker = engine._instance_tasks[iid]
        await asyncio.wait_for(worker, timeout=5)
        assert not script
        assert engine.state.instances[iid].status == "done"
        todo_events = [ev for ev in engine.events if ev.type is EventType.TODO_REMINDER]
        assert todo_events and "待办提醒" in todo_events[0].payload["text"]
        assert any("[待办提醒]" in snap for snap in snapshots)
        reminder_events = [ev for ev in engine.events if ev.type is EventType.TOOL_REMINDER]
        assert reminder_events and "循环提醒" in reminder_events[0].payload["text"]
        # tool call/result events were recorded for the worker loop
        assert any(ev.type is EventType.TOOL_CALL and ev.payload.get("tool") == "read" for ev in engine.events)
        assert any(ev.type is EventType.TOOL_RESULT and ev.payload.get("tool") == "read" for ev in engine.events)

    asyncio.run(scenario())


def test_worker_compaction_prunes_tool_output_and_logs_events(tmp_path: Path) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path, configured=True)
        model = engine.models.resolve(None)
        assert model is not None
        huge = "A" * 9000 + "B" * 100 + "C" * 1500
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "task"},
        ]
        for i in range(5):
            messages.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}", "type": "function", "function": {"name": "read", "arguments": "{}"}}]})
            messages.append({"role": "tool", "tool_call_id": f"c{i}", "content": huge if i == 4 else "small " + str(i)})

        async def fake_summarize(text: str, model: object, system_prompt: str) -> str:
            del model, system_prompt
            return "工作笔记：" + str(len(text))

        engine._summarize = fake_summarize  # type: ignore[method-assign]
        m = model.model.model_copy(update={"context_window": 500})
        tiny = model.__class__(provider=model.provider, model=m, api_key=model.api_key)
        await engine._maybe_compact_worker(messages, tiny, instance_id="inst_worker")

        prune_events = [ev for ev in engine.events if ev.type is EventType.COMPACTION_PRUNE]
        assert len(prune_events) == 1
        assert prune_events[0].payload["original_chars"] >= 10000
        assert prune_events[0].payload["removed_chars"] > 0
        assert any("middle pruned" in str(msg.get("content")) for msg in messages if msg.get("role") == "tool")
        assert any(m.get("role") == "user" and "[工作笔记]" in str(m.get("content")) for m in messages)
        types = [ev.type for ev in engine.events]
        assert EventType.COMPACTION_START in types and EventType.COMPACTION_SUMMARY in types and EventType.COMPACTION_END in types
        summary_ev = next(ev for ev in engine.events if ev.type is EventType.COMPACTION_SUMMARY)
        assert summary_ev.payload["session"] == "worker" and summary_ev.payload["instance_id"] == "inst_worker"

    asyncio.run(scenario())


def test_context_snapshot_changes_and_request_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path, roles=[_role()])
        captured: list[list[dict[str, Any]]] = []

        async def fake_chat(model: object, messages: list[dict[str, Any]], tools: object = None, **kwargs: object) -> LLMReply:
            del model, tools, kwargs
            captured.append([dict(m) for m in messages])
            return LLMReply(content="", tool_calls=[])

        monkeypatch.setattr("coco.core.engine.chat", fake_chat)
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "第一个问题"}, notify=False)
        await engine.run_coco_appraisal()
        snaps1 = [ev for ev in engine.events if ev.type is EventType.CONTEXT_SNAPSHOT]
        assert len(snaps1) == 1
        h1 = snaps1[0].payload["snapshot"]["hash"]
        assert "group" in snaps1[0].payload["snapshot"]["sections"]
        assert engine.snapshot()["context_snapshot"]["hash"] == h1
        assert captured and "可用模型" in str(captured[0][0]["content"])

        await engine.set_approval_policy("never")
        await engine.set_plan_mode(True)
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "第二个问题"}, notify=False)
        await engine.run_coco_appraisal()
        snaps2 = [ev for ev in engine.events if ev.type is EventType.CONTEXT_SNAPSHOT]
        assert len(snaps2) == 2 and snaps2[0].payload["snapshot"]["hash"] == h1
        h2 = snaps2[1].payload["snapshot"]["hash"]
        assert h2 != h1
        snap2 = snaps2[1].payload["snapshot"]
        assert snap2["plan_mode"] is True and snap2["permission"]["approval_policy"] == "never"
        assert "计划模式" in str(captured[-1][0]["content"])
        assert "当前是计划模式" in str(captured[-1][0]["content"])
        requests = model_requests(engine.events)
        assert len(requests) == 2 and requests[1]["reasoning_effort"] is None
        assert "第二个问题" in json.dumps(derive_model_messages(engine.events, requests[1]["request_id"]), ensure_ascii=False)
        # No snapshot change when content is unchanged.
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "第三个问题"}, notify=False)
        await engine.run_coco_appraisal()
        snaps3 = [ev for ev in engine.events if ev.type is EventType.CONTEXT_SNAPSHOT]
        assert len(snaps3) == 2

    asyncio.run(scenario())
