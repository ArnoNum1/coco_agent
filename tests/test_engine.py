from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from coco.appconfig import ModelRegistry
from coco.core.config import ModelInfo, PermissionMode, ProviderConfig, RoleCard
from coco.core.engine import RoomEngine
from coco.core.events import COCO_TRIGGER_EVENTS, EventType
from coco.core.llm import LLMReply
from coco.core.store import WorkspaceStore
from coco.core.triggers import CocoScheduler
from coco.workspace import init_workspace


def _models(tmp_path: Path, *, configured: bool = False, context_window: int = 128000) -> ModelRegistry:
    reg = ModelRegistry(tmp_path / "coco-home")
    if configured:
        reg.upsert_provider(
            ProviderConfig(
                id="gw",
                name="Gateway",
                base_url="http://127.0.0.1:1/v1",
                models=[ModelInfo(id="m-one", context_window=context_window, max_output_tokens=2048)],
            ),
            api_key="sk-test",
        )
        reg.set_default_model("m-one")
    return reg


def _role(role_id: str = "developer", **overrides: object) -> RoleCard:
    data: dict[str, object] = {
        "id": role_id,
        "name": "开发者",
        "summary": "写代码",
        "persona": "务实",
        "instructions": "完成 coco 指派的任务",
        "tools": ["read", "write", "edit", "run_tests"],
        "permission_mode": "approval",
        "max_concurrent": 1,
    }
    data.update(overrides)
    return RoleCard.model_validate(data)


def _engine(
    tmp_path: Path,
    *,
    configured: bool = False,
    roles: list[RoleCard] | None = None,
    max_running: int = 4,
    context_window: int = 128000,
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
    group.max_running_instances = max_running
    store.save_group(group)
    return RoomEngine(store, "default", _models(tmp_path, configured=configured, context_window=context_window))


class _CountingScheduler:
    busy = False

    def __init__(self) -> None:
        self.calls = 0

    def notify(self) -> None:
        self.calls += 1


class _BlockingAppraisalEngine:
    def __init__(self) -> None:
        self.runs = 0
        self.gate = asyncio.Event()

    async def run_coco_appraisal(self) -> None:
        self.runs += 1
        await self.gate.wait()


# ---- demo mode -----------------------------------------------------------


def test_demo_resolve_approval_and_role_card(tmp_path: Path) -> None:
    async def scenario() -> None:
        engine = RoomEngine(None, "default", _models(tmp_path), demo=True)
        await engine.start()
        snap = engine.snapshot()
        assert snap["demo"] is True
        assert snap["group"]["id"] == "default"
        assert len(snap["roles"]) == 3

        # already resolved in demo script
        assert await engine.resolve_approval("appr-demo-1", "rejected") is False

        ok = await engine.resolve_role_card_request(
            "rc-demo-1",
            "approved",
            {"name": "安全审计员", "permission_mode": "full", "model": "m-one", "max_concurrent": 2},
        )
        assert ok is True
        card = engine.roles["security-auditor"]
        assert card.name == "安全审计员"
        assert card.permission_mode is PermissionMode.full
        assert card.model == "m-one"
        assert card.max_concurrent == 2
        assert "security-auditor" in engine.group.role_cards
        assert engine.state.role_requests["rc-demo-1"]["status"] == "approved"
        assert "security-auditor" in {r["id"] for r in engine.snapshot()["roles"]}
        assert await engine.resolve_role_card_request("rc-demo-1", "approved") is False

        await engine.submit_user_message("你好")
        await asyncio.sleep(0.7)
        last = engine.state.messages[-1]
        assert last["kind"] == "coco"
        assert "演示模式" in last["text"]
        await engine.stop()

    asyncio.run(scenario())


def test_demo_reject_role_card_request(tmp_path: Path) -> None:
    async def scenario() -> None:
        engine = RoomEngine(None, "default", _models(tmp_path), demo=True)
        assert await engine.resolve_role_card_request("rc-demo-1", "rejected") is True
        assert engine.state.role_requests["rc-demo-1"]["status"] == "rejected"
        assert "security-auditor" not in engine.roles
        assert await engine.resolve_role_card_request("missing", "approved") is False

    asyncio.run(scenario())


# ---- trigger gating & scheduler ------------------------------------------


def test_only_trigger_events_notify_scheduler(tmp_path: Path) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path)
        fake = _CountingScheduler()
        engine._scheduler = fake  # type: ignore[assignment]

        for et in EventType:
            if et in COCO_TRIGGER_EVENTS:
                continue
            await engine._emit(et, "system", {"text": "x", "instance_id": "i1", "status": "running"})
        assert fake.calls == 0

        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "hi"})
        await engine._emit(EventType.AGENT_REPORT, "inst_a", {"instance_id": "inst_a", "text": "done"})
        await engine._emit(EventType.AGENT_QUESTION, "inst_a", {"instance_id": "inst_a", "text": "?"})
        assert fake.calls == 3

    asyncio.run(scenario())


def test_scheduler_debounces_and_serializes() -> None:
    async def scenario() -> None:
        fake = _BlockingAppraisalEngine()
        sched = CocoScheduler(fake, debounce=0.02)
        sched.start()
        try:
            sched.notify()
            sched.notify()
            sched.notify()
            await asyncio.sleep(0.3)
            assert fake.runs == 1
            assert sched.busy

            sched.notify()
            await asyncio.sleep(0.15)
            assert fake.runs == 1  # still blocked on the first appraisal

            fake.gate.set()
            await asyncio.sleep(0.45)
            assert fake.runs == 2
        finally:
            await sched.stop()

    asyncio.run(scenario())


def test_coco_appraisal_without_model_emits_single_hint(tmp_path: Path) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path)
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "你好"})
        await engine.run_coco_appraisal()
        msgs = engine.state.messages
        assert msgs[-1]["kind"] == "coco"
        assert "还没有配置模型" in msgs[-1]["text"]
        await engine.run_coco_appraisal()
        hints = [m for m in engine.state.messages if "还没有配置模型" in m["text"]]
        assert len(hints) == 1

    asyncio.run(scenario())


def test_resolve_approval_does_not_wake_coco(tmp_path: Path) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path)
        fake = _CountingScheduler()
        engine._scheduler = fake  # type: ignore[assignment]
        await engine._emit(
            EventType.INSTANCE_SPAWNED,
            "coco",
            {
                "instance_id": "inst_a",
                "role_id": "developer",
                "role_name": "开发者",
                "display_name": "开发者 A",
                "task": "t",
            },
        )
        await engine._emit(
            EventType.APPROVAL_REQUESTED,
            "inst_a",
            {"id": "appr-1", "instance_id": "inst_a", "action": "run_tests", "detail": "运行测试"},
            notify=False,
        )
        assert engine.state.approvals["appr-1"]["status"] == "pending"
        assert await engine.resolve_approval("appr-1", "approved") is True
        assert engine.state.approvals["appr-1"]["status"] == "approved"
        assert fake.calls == 0
        assert await engine.resolve_approval("appr-1", "rejected") is False

    asyncio.run(scenario())


# ---- concurrency & role card persistence ---------------------------------


def test_spawn_limits_and_stop(tmp_path: Path) -> None:
    async def scenario() -> None:
        roles = [
            _role("developer", name="开发者", max_concurrent=1),
            _role("reviewer", name="评审", max_concurrent=1, tools=["read"]),
            _role("tester", name="测试", max_concurrent=2, tools=["read"]),
        ]
        engine = _engine(tmp_path, roles=roles, max_running=2)

        async def slow(iid: str, role: RoleCard, task: str) -> None:
            await asyncio.sleep(10)

        engine._run_instance = slow  # type: ignore[method-assign]

        iid1, err1 = await engine._spawn_instance("developer", "任务一")
        assert iid1 is not None and err1 == ""
        assert engine.state.instances[iid1].display_name == "开发者 A"

        iid2, err2 = await engine._spawn_instance("developer", "任务二")
        assert iid2 is None
        assert "并发上限 1" in err2

        iid3, err3 = await engine._spawn_instance("reviewer", "评审一")
        assert iid3 is not None and err3 == ""
        assert engine.state.instances[iid3].display_name == "评审 A"

        iid4, err4 = await engine._spawn_instance("tester", "测试一")
        assert iid4 is None
        assert "上限 2" in err4

        assert await engine.stop_instance(iid1) is True
        assert engine.state.instances[iid1].status == "stopped"
        assert not engine.state.instances[iid1].working
        assert await engine.stop_instance(iid1) is False

        iid5, err5 = await engine._spawn_instance("developer", "任务三")
        assert iid5 is not None and err5 == ""
        assert engine.state.instances[iid5].display_name == "开发者 B"

        missing, err6 = await engine._spawn_instance("nope", "x")
        assert missing is None and "没有这个岗位卡" in err6
        empty, err7 = await engine._spawn_instance("developer", "   ")
        assert empty is None and "缺少 task" in err7

        pending = list(engine._instance_tasks.values())
        await engine.stop()
        await asyncio.gather(*pending, return_exceptions=True)

    asyncio.run(scenario())


def test_stop_is_bounded_when_task_ignores_cancel(tmp_path: Path) -> None:
    async def scenario() -> float:
        engine = _engine(tmp_path)
        started = asyncio.Event()

        async def stubborn() -> None:
            started.set()
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                await asyncio.sleep(1.0)
                raise

        task = asyncio.create_task(stubborn())
        await started.wait()
        engine._instance_tasks["inst-stuck"] = task
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        await engine.stop(timeout=0.2)
        elapsed = loop.time() - t0
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return elapsed

    elapsed = asyncio.run(scenario())
    assert elapsed < 0.8


def test_role_card_request_approval_persists_to_workspace(tmp_path: Path) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path)
        draft = {
            "id": "security-auditor",
            "name": "安全审计",
            "summary": "审认证改动",
            "persona": "多疑",
            "instructions": "只出审计意见",
            "model": "default",
            "tools": ["read", "grep"],
            "permission_mode": "approval",
            "max_concurrent": 1,
        }
        await engine._emit(
            EventType.ROLE_CARD_REQUESTED,
            "coco",
            {"id": "rc-1", "reason": "建议新增安全审计", "draft": draft},
            notify=False,
        )
        ok = await engine.resolve_role_card_request(
            "rc-1", "approved", {"permission_mode": "full", "max_concurrent": 2}
        )
        assert ok is True
        assert engine.roles["security-auditor"].permission_mode is PermissionMode.full
        assert engine.roles["security-auditor"].max_concurrent == 2
        assert engine.group.role_cards == ["security-auditor"]

        reloaded = WorkspaceStore(engine.workspace_root)
        card = reloaded.get_role("security-auditor")
        assert card is not None
        assert card.max_concurrent == 2
        group = reloaded.get_group("default")
        assert group is not None
        assert "security-auditor" in group.role_cards
        assert (Path(engine.workspace_root) / ".coco" / "roles" / "security-auditor.yaml").exists()

        await engine._emit(
            EventType.ROLE_CARD_REQUESTED,
            "coco",
            {"id": "rc-2", "reason": "重复", "draft": draft},
            notify=False,
        )
        with pytest.raises(ValueError):
            await engine.resolve_role_card_request("rc-2", "approved")

    asyncio.run(scenario())


# ---- memory compaction & archive -----------------------------------------


def test_coco_context_compaction_freezes_archive(tmp_path: Path) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path, configured=True, context_window=400)

        async def fake_summarize(text: str, model: object, system_prompt: str) -> str:
            del model, system_prompt
            return "阶段摘要：" + str(len(text))

        engine._summarize = fake_summarize  # type: ignore[method-assign]
        for i in range(10):
            await engine._emit(
                EventType.USER_MESSAGE,
                "owner",
                {"text": "第 " + str(i) + " 条很长的群聊消息 " + "背景细节" * 40},
                notify=False,
            )

        model = engine.models.resolve(None)
        assert model is not None
        await engine._ensure_coco_context(model)

        assert len(engine.coco_chunks) == 1
        chunk = engine.coco_chunks[0]
        assert chunk["summary"].startswith("阶段摘要：")
        assert chunk["from_seq"] == 1
        assert chunk["to_seq"] == 5
        assert len(chunk["message_ids"]) == 5
        assert engine.coco_compressed_upto == 5

        hot = engine._coco_hot_messages()
        assert len(hot) == 5
        assert all(m["seq"] > engine.coco_compressed_upto for m in hot)

        memory_file = Path(engine.workspace_root) / ".coco" / "memory" / "default" / "coco_memory.json"
        saved = json.loads(memory_file.read_text(encoding="utf-8"))
        assert saved["compressed_upto"] == 5
        assert saved["chunks"][0]["summary"].startswith("阶段摘要：")
        assert saved["chunks"][0]["message_ids"] == chunk["message_ids"]

        # originals are never lost: still in the ledger and searchable
        assert len(engine.events) == 13
        event_types = [ev.type.value for ev in engine.events]
        assert event_types.count("compaction.start") == 1
        assert event_types.count("compaction.summary") == 1
        assert event_types.count("compaction.end") == 1
        summary_ev = next(ev for ev in engine.events if ev.type.value == "compaction.summary")
        assert summary_ev.payload["shadowed_seqs"] == [1, 2, 3, 4, 5]
        assert summary_ev.payload["lock_id"]
        from coco.core.archive import search_history

        hits = search_history(engine.events, "第 0 条")
        assert hits and hits[0]["id"]
        assert "第 0 条" in hits[0]["snippet"]

        # memory survives restart (derived from compaction.summary events)
        reloaded = RoomEngine(engine.store, "default", engine.models)
        assert reloaded.coco_compressed_upto == 5
        assert len(reloaded.coco_chunks) == 1
        assert len(reloaded.events) == 13

    asyncio.run(scenario())


# ---- worker tools, permissions, report loop ------------------------------


def test_worker_tool_permissions_and_todo(tmp_path: Path) -> None:
    async def scenario() -> None:
        approval_role = _role("developer", tools=["write", "read"], permission_mode="approval")
        full_role = _role("developer-full", name="全权开发", tools=["write"], permission_mode="full")
        engine = _engine(tmp_path, roles=[approval_role, full_role])
        fake = _CountingScheduler()
        engine._scheduler = fake  # type: ignore[assignment]

        await engine._emit(
            EventType.INSTANCE_SPAWNED,
            "coco",
            {
                "instance_id": "inst_a",
                "role_id": "developer",
                "role_name": "开发者",
                "display_name": "开发者 A",
                "task": "写文件",
            },
        )
        await engine._emit(
            EventType.INSTANCE_SPAWNED,
            "coco",
            {
                "instance_id": "inst_b",
                "role_id": "developer-full",
                "role_name": "全权开发",
                "display_name": "全权开发 A",
                "task": "写文件",
            },
        )

        result = await engine._exec_worker_tool(
            "inst_a", approval_role, "todo_write", {"items": [{"text": "写 a.txt", "status": "in_progress"}]}
        )
        assert "待办已更新" in result
        assert engine.state.instances["inst_a"].todo == [{"s": "in_progress", "t": "写 a.txt"}]
        assert fake.calls == 0

        denied = await engine._exec_worker_tool("inst_a", approval_role, "run_tests", {})
        assert "没有授权" in denied

        roles_list = await engine._exec_worker_tool("inst_a", approval_role, "list_roles", {})
        assert "developer" in roles_list and "开发者" in roles_list
        assert "developer-full" in roles_list

        assert await engine._exec_worker_tool("inst_a", approval_role, "list_artifacts", {}) == "群文件为空。"
        await engine._emit(
            EventType.AGENT_REPORT,
            "inst_other",
            {
                "instance_id": "inst_other",
                "text": "完成",
                "artifacts": [{"name": "diff.txt", "kind": "doc", "desc": "改动", "body": "BODY-CONTENT"}],
            },
            notify=False,
        )
        arts = await engine._exec_worker_tool("inst_a", approval_role, "list_artifacts", {})
        assert "diff.txt" in arts and "inst_other" in arts
        art_body = await engine._exec_worker_tool("inst_a", approval_role, "read_artifact", {"artifact_id": "diff.txt"})
        assert "BODY-CONTENT" in art_body and "改动" in art_body
        assert "找不到群文件" in await engine._exec_worker_tool("inst_a", approval_role, "read_artifact", {"artifact_id": "nope"})

        upd = await engine._exec_worker_tool(
            "inst_a", approval_role, "update_task", {"title": "补测试", "status": "in_progress"}
        )
        assert "群待办已更新（1 条）" in upd
        tasks_now = engine.state.tasks()
        assert len(tasks_now) == 1
        assert tasks_now[0]["title"] == "补测试"
        assert tasks_now[0]["by"] == "开发者 A"
        assert tasks_now[0]["status"] == "in_progress"
        upd2 = await engine._exec_worker_tool(
            "inst_a", approval_role, "update_task", {"task_id": tasks_now[0]["id"], "status": "done"}
        )
        assert "群待办已更新" in upd2
        assert engine.state.tasks()[0]["status"] == "done"
        assert "补测试" in await engine._exec_worker_tool("inst_a", approval_role, "read_tasks", {})
        assert fake.calls == 0

        task = asyncio.create_task(
            engine._exec_worker_tool("inst_a", approval_role, "write", {"path": "notes/a.txt", "content": "hello"})
        )
        await asyncio.sleep(0.05)
        pending = [a for a in engine.state.approvals.values() if a["status"] == "pending"]
        assert len(pending) == 1
        assert pending[0]["action"] == "write"
        target = Path(engine.workspace_root) / "notes" / "a.txt"
        assert not target.exists()
        assert engine.state.instances["inst_a"].status == "waiting_approval"
        assert await engine.resolve_approval(pending[0]["id"], "approved") is True
        written = await asyncio.wait_for(task, timeout=2)
        assert "已写入" in written
        assert target.read_text(encoding="utf-8") == "hello"

        task2 = asyncio.create_task(
            engine._exec_worker_tool("inst_a", approval_role, "write", {"path": "notes/b.txt", "content": "no"})
        )
        await asyncio.sleep(0.05)
        pending2 = [a for a in engine.state.approvals.values() if a["status"] == "pending"]
        assert len(pending2) == 1
        assert await engine.resolve_approval(pending2[0]["id"], "rejected") is True
        rejected = await asyncio.wait_for(task2, timeout=2)
        assert "拒绝" in rejected
        assert not (Path(engine.workspace_root) / "notes" / "b.txt").exists()

        before = len(engine.state.approvals)
        result3 = await engine._exec_worker_tool(
            "inst_b", full_role, "write", {"path": "notes/c.txt", "content": "full"}
        )
        assert "已写入" in result3
        assert len(engine.state.approvals) == before
        assert (Path(engine.workspace_root) / "notes" / "c.txt").read_text(encoding="utf-8") == "full"
        assert fake.calls == 0

    asyncio.run(scenario())


def test_instance_run_loop_reports_and_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        role = _role("developer", tools=["read"], permission_mode="approval")
        engine = _engine(tmp_path, configured=True, roles=[role])
        script = [
            LLMReply(
                content="",
                tool_calls=[
                    {"id": "c1", "name": "todo_write", "arguments": {"items": [{"text": "实现", "status": "in_progress"}]}}
                ],
            ),
            LLMReply(
                content="",
                tool_calls=[
                    {
                        "id": "c2",
                        "name": "post_report",
                        "arguments": {
                            "summary": "做完啦",
                            "artifacts": [{"name": "r.md", "kind": "doc", "desc": "报告", "body": "内容"}],
                        },
                    }
                ],
            ),
        ]

        async def fake_chat(model: object, messages: object, tools: object = None, **kwargs: object) -> LLMReply:
            del model, messages, kwargs
            assert tools is not None
            names = [t["function"]["name"] for t in tools]  # type: ignore[index]
            assert "post_report" in names
            return script.pop(0)

        monkeypatch.setattr("coco.core.engine.chat", fake_chat)
        iid, err = await engine._spawn_instance("developer", "实现功能")
        assert iid is not None and err == ""
        worker = engine._instance_tasks[iid]
        await asyncio.wait_for(worker, timeout=3)

        snap = engine.snapshot()
        inst = engine.state.instances[iid]
        assert inst.status == "done"
        assert inst.todo == [{"s": "in_progress", "t": "实现"}]
        assert any(m["kind"] == "report" and m["text"] == "做完啦" for m in snap["messages"])
        assert any(a["name"] == "r.md" and a["body"] == "内容" for a in snap["artifacts"])
        assert snap["working"] == []
        assert not script

    asyncio.run(scenario())


def test_coco_read_tools_group_todo_and_role_update(tmp_path: Path) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path, roles=[_role("developer", name="开发者", max_concurrent=1)])
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "archive hello"}, notify=False)
        await engine._emit(
            EventType.AGENT_REPORT,
            "inst_x",
            {
                "instance_id": "inst_x",
                "display_name": "开发者 X",
                "role_name": "开发者",
                "text": "done",
                "artifacts": [{"name": "a.md", "kind": "doc", "desc": "说明", "body": "ARTIFACT-BODY"}],
            },
            notify=False,
        )
        assert "已更新" in await engine._exec_coco_tool("update_group_state", {"text": "目标已定"})
        res = await engine._exec_coco_tool(
            "update_group_todo",
            {"items": [{"title": "实现", "status": "in_progress"}, {"title": "评审", "status": "pending"}]},
        )
        assert "群待办已更新（2 条）" in res
        tasks = engine.state.tasks()
        assert [t["title"] for t in tasks] == ["实现", "评审"]
        assert tasks[0]["status"] == "in_progress"
        assert tasks[1]["id"] == "task-2"
        res = await engine._exec_coco_tool(
            "update_group_todo", {"items": [{"id": "task-1", "title": "实现", "status": "done"}]}
        )
        assert "群待办已更新（2 条）" in res
        assert engine.state.tasks()[0]["status"] == "done"

        state_text = await engine._exec_coco_tool("read_group_state", {})
        assert "目标已定" in state_text
        assert "coco 模型：default" in state_text
        tasks_text = await engine._exec_coco_tool("read_tasks", {})
        assert "[task-1]" in tasks_text and "实现" in tasks_text and "done" in tasks_text
        members = await engine._exec_coco_tool("list_members", {})
        assert "你（owner）" in members and "coco" in members and "developer" in members and "开发者" in members
        assert "developer" in await engine._exec_coco_tool("list_roles", {})
        assert "a.md" in await engine._exec_coco_tool("list_artifacts", {})
        assert "ARTIFACT-BODY" in await engine._exec_coco_tool("read_artifact", {"artifact_id": "a.md"})
        assert "archive" in await engine._exec_coco_tool("search_history", {"query": "archive"})
        assert "done" in await engine._exec_coco_tool("read_history", {"limit": 2})

        before_roles = len(engine.group.role_cards)
        res = await engine._exec_coco_tool(
            "propose_role_card",
            {"id": "developer", "permission_mode": "full", "max_concurrent": 2, "reason": "升级为全权开发"},
        )
        assert "修改岗位卡确认" in res
        pending = [r for r in engine.state.role_requests.values() if r["status"] == "pending"]
        assert len(pending) == 1
        req = pending[0]
        assert req["mode"] == "update"
        assert req["draft"]["name"] == "开发者"
        assert req["draft"]["permission_mode"] == "full"
        assert req["draft"]["max_concurrent"] == 2
        dup = await engine._exec_coco_tool("propose_role_card", {"id": "developer", "max_concurrent": 3})
        assert "待确认" in dup
        assert await engine.resolve_role_card_request(req["id"], "rejected") is True
        assert engine.roles["developer"].permission_mode is PermissionMode.approval

        await engine._exec_coco_tool(
            "propose_role_card", {"id": "developer", "permission_mode": "full", "max_concurrent": 2}
        )
        req2 = next(r for r in engine.state.role_requests.values() if r["status"] == "pending")
        assert await engine.resolve_role_card_request(
            req2["id"], "approved", {"max_concurrent": 3, "name": "开发者 Pro"}
        ) is True
        card = engine.roles["developer"]
        assert card.permission_mode is PermissionMode.full
        assert card.max_concurrent == 3
        assert card.name == "开发者 Pro"
        assert len(engine.group.role_cards) == before_roles
        saved = WorkspaceStore(engine.workspace_root).get_role("developer")
        assert saved is not None
        assert saved.permission_mode is PermissionMode.full
        assert saved.max_concurrent == 3
        same = await engine._exec_coco_tool(
            "propose_role_card",
            {"id": "developer", "permission_mode": "full", "max_concurrent": 3, "name": "开发者 Pro"},
        )
        assert "完全相同" in same

    asyncio.run(scenario())


def test_coco_model_override_and_group_update(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path, configured=True)
        provider = engine.models.get_provider("gw")
        assert provider is not None
        provider.models.append(ModelInfo(id="m-two", context_window=128000))
        engine.models.upsert_provider(provider, None)
        await engine.update_group(coco_model="m-two")
        assert engine.group.coco_model == "m-two"
        assert engine.snapshot()["group"]["coco_model"] == "m-two"
        reloaded = WorkspaceStore(engine.workspace_root).get_group("default")
        assert reloaded is not None and reloaded.coco_model == "m-two"

        captured: list[str] = []

        async def fake_chat(model: object, messages: object, tools: object = None, **kwargs: object) -> LLMReply:
            del messages, tools, kwargs
            captured.append(str(model.model.id))
            return LLMReply(content="")

        monkeypatch.setattr("coco.core.engine.chat", fake_chat)
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "hi"}, notify=False)
        await engine.run_coco_appraisal()
        assert captured == ["m-two"]

        await engine.update_group(coco_model="missing-model")
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "again"}, notify=False)
        await engine.run_coco_appraisal()
        assert "coco 指定的模型「missing-model」不可用" in engine.state.messages[-1]["text"]
        await engine.update_group(coco_model="default")
        assert engine.models.resolve(engine.group.coco_model) is not None

    asyncio.run(scenario())


def test_coco_appraisal_uses_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        role = _role("developer", tools=["read"], permission_mode="approval")
        engine = _engine(tmp_path, configured=True, roles=[role])

        async def slow(iid: str, role: RoleCard, task: str) -> None:
            await asyncio.sleep(10)

        engine._run_instance = slow  # type: ignore[method-assign]
        calls: list[list[dict[str, object]]] = []
        script = [
            LLMReply(
                content="",
                tool_calls=[
                    {"id": "c1", "name": "spawn_instance", "arguments": {"role_id": "developer", "task": "修 401"}},
                    {"id": "c2", "name": "send_message", "arguments": {"text": "已安排开发者处理。"}},
                ],
            ),
            LLMReply(content="", tool_calls=[]),
        ]

        async def fake_chat(
            model: object, messages: list[dict[str, object]], tools: object = None, **kwargs: object
        ) -> LLMReply:
            del model, kwargs
            assert tools is not None
            names = [t["function"]["name"] for t in tools]  # type: ignore[index]
            assert "spawn_instance" in names
            calls.append(messages)
            return script.pop(0)

        monkeypatch.setattr("coco.core.engine.chat", fake_chat)
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "修一下 401"}, notify=False)
        await engine.run_coco_appraisal()

        snap = engine.snapshot()
        assert any(m["kind"] == "coco" and "已安排" in m["text"] for m in snap["messages"])
        assert len(snap["instances"]) == 1
        assert snap["instances"][0]["task"] == "修 401"
        assert len(calls) == 2
        system_prompt = str(calls[0][0]["content"])
        assert "群信息" in system_prompt
        assert "developer" in system_prompt

        pending = list(engine._instance_tasks.values())
        await engine.stop()
        await asyncio.gather(*pending, return_exceptions=True)

    asyncio.run(scenario())


def test_coco_single_text_message_per_appraisal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path, configured=True)
        script = [
            LLMReply(
                content="",
                tool_calls=[
                    {"id": "c1", "name": "send_message", "arguments": {"text": "第一条说明"}},
                    {"id": "c2", "name": "send_message", "arguments": {"text": "第二条不应发出"}},
                ],
            ),
            LLMReply(content="总结复述不应发出", tool_calls=[]),
        ]

        async def fake_chat(model: object, messages: object, tools: object = None, **kwargs: object) -> LLMReply:
            del model, messages, tools, kwargs
            return script.pop(0)

        monkeypatch.setattr("coco.core.engine.chat", fake_chat)
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "hi"}, notify=False)
        await engine.run_coco_appraisal()
        coco_msgs = [m["text"] for m in engine.state.messages if m["kind"] == "coco"]
        assert coco_msgs == ["第一条说明"]

        script.append(LLMReply(content="下一次审视的新回复", tool_calls=[]))
        await engine._emit(EventType.USER_MESSAGE, "owner", {"text": "again"}, notify=False)
        await engine.run_coco_appraisal()
        coco_msgs = [m["text"] for m in engine.state.messages if m["kind"] == "coco"]
        assert coco_msgs == ["第一条说明", "下一次审视的新回复"]

    asyncio.run(scenario())


def test_coco_role_model_validation_and_markdown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        engine = _engine(tmp_path, configured=True)
        system = engine._build_coco_messages()[0]["content"]
        assert "## 可用模型" in system and "m-one" in system

        bad = await engine._exec_coco_tool(
            "propose_role_card", {"id": "analyst", "name": "分析师", "model": "nope"}
        )
        assert "模型不可用" in bad and "m-one" in bad

        md = "# 分析师\n\n## 职责\n- 分析需求并给出证据\n"
        res = await engine._exec_coco_tool(
            "propose_role_card",
            {
                "id": "analyst",
                "name": "分析师",
                "summary": "分析",
                "model": "m-one",
                "markdown": md,
                "reason": "需要分析",
            },
        )
        assert "新建岗位卡确认" in res
        req = next(r for r in engine.state.role_requests.values() if r["status"] == "pending")
        assert req["draft"]["model"] == "m-one"
        assert req["markdown"] == md
        assert (
            await engine.resolve_role_card_request(
                req["id"], "approved", {"markdown": "# 分析师\n\n- 用户确认后的职责\n"}
            )
            is True
        )
        assert engine.roles["analyst"].model == "m-one"
        saved_md = WorkspaceStore(engine.workspace_root).read_role_markdown("analyst")
        assert "用户确认后的职责" in saved_md
        snap_role = next(r for r in engine.snapshot()["roles"] if r["id"] == "analyst")
        assert "用户确认后的职责" in snap_role["markdown"]

        upd = await engine._exec_coco_tool("propose_role_card", {"id": "analyst", "max_concurrent": 2})
        assert "修改岗位卡确认" in upd
        req2 = next(r for r in engine.state.role_requests.values() if r["status"] == "pending")
        assert req2["markdown"] == saved_md
        assert await engine.resolve_role_card_request(req2["id"], "approved") is True
        stored = WorkspaceStore(engine.workspace_root)
        stored_role = stored.get_role("analyst")
        assert stored_role is not None and stored_role.max_concurrent == 2
        assert "用户确认后的职责" in stored.read_role_markdown("analyst")

        captured_system: list[str] = []

        async def fake_chat(
            model: object, messages: list[dict[str, object]], tools: object = None, **kwargs: object
        ) -> LLMReply:
            del model, tools, kwargs
            captured_system.append(str(messages[0]["content"]))
            return LLMReply(
                content="",
                tool_calls=[{"id": "r1", "name": "post_report", "arguments": {"summary": "done"}}],
            )

        monkeypatch.setattr("coco.core.engine.chat", fake_chat)
        iid, err = await engine._spawn_instance("analyst", "分析一下")
        assert iid is not None and err == ""
        worker = engine._instance_tasks[iid]
        await asyncio.wait_for(worker, timeout=3)
        assert captured_system
        assert "## 岗位职责说明（Markdown）" in captured_system[0]
        assert "用户确认后的职责" in captured_system[0]

    asyncio.run(scenario())
