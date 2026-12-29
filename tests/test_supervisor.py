from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from coco.appconfig import ModelRegistry
from coco.core import supervisor as sup_mod
from coco.core.config import ModelInfo, ProviderConfig
from coco.core.llm import LLMReply
from coco.core.supervisor import SupervisorEngine
from coco.server.app import create_app
from coco.workspace import init_workspace


def _models(tmp_path: Path) -> ModelRegistry:
    reg = ModelRegistry(tmp_path / "coco-home")
    reg.upsert_provider(
        ProviderConfig(
            id="fake",
            name="Fake",
            protocol="openai-completions",
            base_url="http://127.0.0.1:9/v1",
            models=[
                ModelInfo(
                    id="m1",
                    display_name="M1",
                    context_window=100000,
                    max_output_tokens=4096,
                    reasoning_efforts={
                        "low": "low",
                        "high": "high",
                    },
                )
            ],
        ),
        api_key="sk-test-123456",
    )
    reg.set_default_model("m1")
    return reg


def _workspace(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    proj.mkdir()
    init_workspace(proj, name="Test Project")
    return proj


def _call(name: str, args: dict[str, Any], call_id: str = "call_1") -> LLMReply:
    return LLMReply(content="", tool_calls=[{"id": call_id, "name": name, "arguments": args}])


class ScriptedChat:
    def __init__(self) -> None:
        self.supervisor_calls: list[dict[str, Any]] = []
        self.worker_calls: list[dict[str, Any]] = []
        self.kwargs: list[dict[str, Any]] = []
        self.on_supervisor: Callable[[list[dict[str, Any]], list[dict[str, Any]]], LLMReply] | None = None
        self.on_worker: Callable[[list[dict[str, Any]], list[dict[str, Any]]], LLMReply] | None = None

    async def __call__(
        self,
        model: Any,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> LLMReply:
        del model
        self.kwargs.append({"role": "supervisor" if "你是 CoCo" in str(messages[0].get("content") or "") else "worker", **kwargs})
        names = [str((t.get("function") or {}).get("name") or "") for t in (tools or [])]
        system = str(messages[0].get("content") or "") if messages else ""
        if "你是 CoCo" in system:
            self.supervisor_calls.append({"messages": [dict(m) for m in messages], "tools": names})
            assert self.on_supervisor is not None
            return self.on_supervisor(messages, tools or [])
        self.worker_calls.append({"messages": [dict(m) for m in messages], "tools": names})
        assert self.on_worker is not None
        return self.on_worker(messages, tools or [])


def _last_user(messages: list[dict[str, Any]]) -> str:
    for msg in reversed(messages):
        if msg.get("role") == "user":
            return str(msg.get("content") or "")
    return ""


async def _wait_for(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out waiting for state")


def test_align_approve_worker_report_accept_flow(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        if messages[-1].get("role") == "tool":
            return LLMReply(content="好，已经安排工人去做了。")
        last_user = _last_user(messages)
        if "【worker 汇报】" in last_user:
            return _call(
                "submit_result_card",
                {
                    "conclusion": "修好了，登录不再掉线。",
                    "done": "改了登录刷新逻辑，补了回归测试。",
                    "verification": "测试通过。",
                    "risks": "只在本地验证。",
                    "next_step": "可以验收。",
                },
            )
        if "老板已点了" in last_user:
            return _call("dispatch_worker", {"task": "只修登录掉线，补一条回归测试。"})
        if "只修掉线" in last_user:
            return _call(
                "submit_alignment_card",
                {
                    "understanding": "只修登录掉线问题，不动登录页。",
                    "plan": "## 方案\n1. 排查刷新逻辑\n2. 最小改动修复\n3. 补测试",
                    "risks": "只改登录相关文件。",
                    "questions": ["修完要不要跑全量测试？"],
                },
            )
        return LLMReply(content="想先确认一下：只修掉线问题，还是顺便改版登录页？")

    def on_worker(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        if not tool_msgs:
            return _call("write", {"path": "hello.txt", "content": "fixed"})
        if len(tool_msgs) == 1:
            return _call(
                "report_work",
                {"summary": "修好了登录掉线，写了 hello.txt。", "verification": "测试通过", "risks": "无"},
                call_id="call_2",
            )
        return LLMReply(content="完成")

    fake.on_supervisor = on_supervisor
    fake.on_worker = on_worker
    monkeypatch.setattr(sup_mod, "chat", fake)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)

        # 1) plain-language clarifying question, still aligning
        snap = await engine.submit_boss_message("登录老掉线，帮我修一下")
        task_view = snap["task"]
        assert task_view["status"] == "aligning"
        assert [m["sender"] for m in task_view["messages"]] == ["boss", "supervisor"]
        assert "只修掉线" in task_view["messages"][-1]["text"]
        assert task_view["card"] is None
        # dispatch tool must not even be offered during aligning
        assert "dispatch_worker" not in fake.supervisor_calls[-1]["tools"]
        assert "submit_alignment_card" in fake.supervisor_calls[-1]["tools"]

        # 2) supervisor submits an alignment card; no worker starts yet
        snap = await engine.submit_boss_message("只修掉线，别动登录页。")
        task_view = snap["task"]
        assert task_view["status"] == "awaiting_approval"
        assert task_view["card"] is not None and task_view["card"]["status"] == "pending"
        assert task_view["card"]["understanding"].startswith("只修登录掉线")
        assert task_view["worker"] is None
        assert task_view["result"] is None
        tools_offered = fake.supervisor_calls[-1]["tools"]
        assert "dispatch_worker" not in tools_offered
        # hard gate: even a direct dispatch call is rejected before approval
        async with engine._lock:
            task = engine._active_task()
            assert task is not None
            refused, stop = await engine._exec_supervisor_tool_locked(
                task, "dispatch_worker", {"task": "偷偷开工"}
            )
        assert not stop and ("还没有批准" in refused or "不能派活" in refused)
        assert task["worker_runs"] == []

        # 3) approve -> supervisor dispatches worker -> worker writes + reports -> supervisor sends result card
        snap = await engine.approve_card()
        assert snap["task"]["status"] in ("executing", "reviewing")
        await _wait_for(lambda: engine.snapshot()["task"]["status"] == "reviewing")
        task_view = engine.snapshot()["task"]
        assert task_view["card"]["status"] == "approved"
        assert task_view["worker"]["status"] == "done"
        assert task_view["worker"]["report"]["summary"].startswith("修好了登录掉线")
        assert task_view["worker"]["changed_files"] == ["hello.txt"]
        assert task_view["result"]["status"] == "pending"
        assert task_view["result"]["conclusion"] == "修好了，登录不再掉线。"
        assert (proj / "hello.txt").read_text(encoding="utf-8") == "fixed"
        # worker was offered worker tools and report_work
        assert "report_work" in fake.worker_calls[0]["tools"]
        assert "dispatch_worker" not in fake.worker_calls[0]["tools"]

        # 4) accept -> done
        snap = await engine.accept_result()
        assert snap["task"]["status"] == "done"
        assert snap["task"]["result"]["status"] == "accepted"
        assert snap["tasks"][0]["status"] == "done"
        await engine.stop()

    asyncio.run(scenario())


def test_feedback_revise_and_rework_loop(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()
    version = {"n": 0}

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        if messages[-1].get("role") == "tool":
            return LLMReply(content="好的。")
        last_user = _last_user(messages)
        if "【worker 汇报】" in last_user:
            return _call(
                "submit_result_card",
                {"conclusion": "已按新要求完成。", "done": "做了修改。", "verification": "测试通过。", "risks": "无"},
            )
        if "老板已点了" in last_user:
            return _call("dispatch_worker", {"task": "按反馈返工。"})
        if "老板要求返工" in last_user:
            return _call("dispatch_worker", {"task": "按返工要求补测试。"})
        if "老板要求再改改方案" in last_user:
            version["n"] += 1
            return _call(
                "submit_alignment_card",
                {
                    "understanding": f"第二版理解 {version['n']}",
                    "plan": "## 第二版方案\n1. 只改最小范围",
                    "risks": "无",
                    "questions": [],
                },
            )
        return _call(
            "submit_alignment_card",
            {"understanding": "第一版理解", "plan": "## 第一版方案\n1. 先这样", "risks": "无", "questions": []},
        )

    def on_worker(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del messages, tools
        return _call(
            "report_work",
            {"summary": "返工完成", "verification": "通过", "risks": "无"},
        )

    fake.on_supervisor = on_supervisor
    fake.on_worker = on_worker
    monkeypatch.setattr(sup_mod, "chat", fake)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        snap = await engine.submit_boss_message("帮我改个东西")
        assert snap["task"]["status"] == "awaiting_approval"
        first_card = snap["task"]["card"]
        assert first_card["understanding"] == "第一版理解"

        # revise keeps aligning and replaces card
        snap = await engine.submit_feedback("别动配置文件", kind="revise")
        assert snap["task"]["status"] == "awaiting_approval"
        assert snap["task"]["card"]["understanding"].startswith("第二版理解")
        assert snap["task"]["card"]["id"] != first_card["id"]

        # approve -> worker -> result
        await engine.approve_card()
        await _wait_for(lambda: engine.snapshot()["task"]["status"] == "reviewing")
        assert engine.snapshot()["task"]["result"]["conclusion"] == "已按新要求完成。"

        # rework sends new worker task and replaces result card
        snap = await engine.submit_feedback("再补一条测试", kind="rework")
        await _wait_for(lambda: engine.snapshot()["task"]["status"] == "reviewing")
        task_view = engine.snapshot()["task"]
        assert task_view["result"]["status"] == "pending"
        assert len(engine._active_task()["worker_runs"]) == 2
        await engine.stop()

    asyncio.run(scenario())


def test_hard_gates_reject_invalid_result_and_card_changes(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()
    fake.on_supervisor = lambda messages, tools: LLMReply(content="好。")
    fake.on_worker = lambda messages, tools: LLMReply(content="")
    monkeypatch.setattr(sup_mod, "chat", fake)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        async with engine._lock:
            task = engine._create_task_locked("直接测试")
            result_text, _ = await engine._exec_supervisor_tool_locked(
                task, "submit_result_card", {"conclusion": "假汇报", "done": "", "verification": "", "risks": ""}
            )
            assert "现在不是汇报结果的阶段" in result_text or "还没有worker" in result_text
            dispatch_text, _ = await engine._exec_supervisor_tool_locked(
                task, "dispatch_worker", {"task": "抢跑"}
            )
            assert "不能派活" in dispatch_text or "还没有批准" in dispatch_text
            assert task["worker_runs"] == []
        await engine.stop()

    asyncio.run(scenario())


def test_ask_each_mode_requires_approval_then_allows(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()
    card = {
        "id": "card1",
        "understanding": "写一个文件",
        "plan": "## 方案\n1. 写入 out.txt",
        "risks": "无",
        "questions": [],
        "status": "approved",
        "created_at": sup_mod._now(),
        "feedback": "",
    }

    def make_state() -> dict[str, Any]:
        return {
            "settings": {
                "boss_preferences": sup_mod.DEFAULT_BOSS_PREFERENCES,
                "execution_mode": "ask_each",
                "supervisor_model": "default",
                "worker_model": "default",
            },
            "active_task_id": "t1",
            "tasks": [
                {
                    "id": "t1",
                    "title": "写文件",
                    "status": "executing",
                    "cards": [card],
                    "active_card_id": "card1",
                    "history": [{"role": "user", "content": "老板已点了「按这个做」"}],
                }
            ],
        }

    def on_worker(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        if not tool_msgs:
            return _call("write", {"path": "out.txt", "content": "ok"})
        return _call(
            "report_work", {"summary": "写完了", "verification": "已检查", "risks": "无"}, call_id="call_2"
        )

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        if messages[-1].get("role") == "tool":
            return LLMReply(content="收到。")
        return _call(
            "submit_result_card",
            {"conclusion": "写完了", "done": "写入 out.txt", "verification": "", "risks": "无"},
        )

    fake.on_worker = on_worker
    fake.on_supervisor = on_supervisor
    monkeypatch.setattr(sup_mod, "chat", fake)

    async def scenario() -> None:
        # rejection path
        engine = SupervisorEngine(proj, models, state=make_state())
        async with engine._lock:
            task = engine._active_task()
            assert task is not None
            await engine._exec_supervisor_tool_locked(task, "dispatch_worker", {"task": "写 out.txt"})
        await _wait_for(lambda: engine.snapshot()["task"]["pending_approval"] is not None)
        approval = engine.snapshot()["task"]["pending_approval"]
        assert approval["tool"] == "write"
        await engine.resolve_approval(approval["id"], "rejected")
        await _wait_for(lambda: engine.snapshot()["task"]["status"] == "reviewing")
        assert not (proj / "out.txt").exists()
        await engine.stop()

        # approve path
        engine2 = SupervisorEngine(proj, models, state=make_state())
        async with engine2._lock:
            task = engine2._active_task()
            assert task is not None
            await engine2._exec_supervisor_tool_locked(task, "dispatch_worker", {"task": "写 out.txt"})
        await _wait_for(lambda: engine2.snapshot()["task"]["pending_approval"] is not None)
        approval = engine2.snapshot()["task"]["pending_approval"]
        await engine2.resolve_approval(approval["id"], "approved")
        await _wait_for(lambda: engine2.snapshot()["task"]["status"] == "reviewing")
        assert (proj / "out.txt").read_text(encoding="utf-8") == "ok"
        await engine2.stop()

    asyncio.run(scenario())


def test_persistence_and_interrupted_recovery(tmp_path: Path) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    state = {
        "settings": sup_mod._default_settings(),
        "active_task_id": "t1",
        "tasks": [
            {
                "id": "t1",
                "title": "被中断的任务",
                "status": "executing",
                "worker_runs": [{"id": "run1", "task": "干活", "status": "working", "steps": []}],
                "history": [],
                "messages": [],
            }
        ],
    }
    engine = SupervisorEngine(proj, models, state=state)
    engine._save()
    assert engine.store_path is not None and engine.store_path.exists()
    loaded = SupervisorEngine(proj, models)
    task_view = loaded.snapshot()["task"]
    assert task_view["status"] == "reviewing"
    assert task_view["worker"]["status"] == "stopped"
    assert "中断" in task_view["messages"][-1]["text"]


def test_supervisor_api_and_settings(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del messages, tools
        return _call(
            "submit_alignment_card",
            {"understanding": "理解", "plan": "## 方案\n1. 一步", "risks": "无", "questions": ["问题一"]},
        )

    fake.on_supervisor = on_supervisor
    monkeypatch.setattr(sup_mod, "chat", fake)

    app = create_app(workspace_root=proj, models=models)
    with TestClient(app) as client:
        snap = client.get("/api/supervisor/snapshot").json()
        assert snap["task"] is None
        assert snap["settings"]["boss_preferences"] == sup_mod.DEFAULT_BOSS_PREFERENCES

        res = client.post("/api/supervisor/message", json={"text": "请帮我做一件事"})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["task"]["status"] == "awaiting_approval"
        assert body["task"]["card"]["questions"] == ["问题一"]
        assert body["task"]["id"]

        res = client.put("/api/supervisor/settings", json={"boss_preferences": "先说结论", "execution_mode": "ask_each"})
        assert res.status_code == 200, res.text
        assert res.json()["settings"]["boss_preferences"] == "先说结论"
        assert res.json()["settings"]["execution_mode"] == "ask_each"

        assert client.put("/api/supervisor/settings", json={"execution_mode": "oops"}).status_code == 400
        assert client.post("/api/supervisor/approve", json={"task_id": "nope"}).status_code == 400

        # demo snapshot is read-only and seeded
        demo_app = create_app(demo=True, models=ModelRegistry(tmp_path / "demo-home"))
        with TestClient(demo_app) as demo_client:
            demo_snap = demo_client.get("/api/supervisor/snapshot").json()
            assert demo_snap["workspace"]["demo"] is True
            assert demo_snap["task"]["status"] == "awaiting_approval"
            assert demo_client.post("/api/supervisor/message", json={"text": "hi"}).status_code == 400
            assert demo_client.post("/api/supervisor/approve", json={}).status_code == 400


def test_settings_validation_and_preferences_in_prompt(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()
    seen: list[str] = []

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        seen.append(str(messages[0]["content"]))
        return _call(
            "submit_alignment_card",
            {"understanding": "理解", "plan": "## 方案", "risks": "无", "questions": []},
        )

    fake.on_supervisor = on_supervisor
    monkeypatch.setattr(sup_mod, "chat", fake)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        with pytest.raises(ValueError):
            await engine.update_settings({"execution_mode": "bad"})
        with pytest.raises(ValueError):
            await engine.update_settings({"supervisor_model": "missing::model"})
        snap = await engine.update_settings({"boss_preferences": "必须用大白话，先结论。", "supervisor_model": "fake::m1"})
        assert snap["settings"]["supervisor_model"] == "fake::m1"
        await engine.submit_boss_message("帮我做件事")
        assert seen and "必须用大白话，先结论。" in seen[-1]
        await engine.stop()

    asyncio.run(scenario())


def test_reasoning_effort_settings_forwarded(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        if messages[-1].get("role") == "tool":
            return LLMReply(content="好。")
        last_user = _last_user(messages)
        if "【worker 汇报】" in last_user:
            return _call(
                "submit_result_card",
                {"conclusion": "完成", "done": "做了", "verification": "通过", "risks": "无"},
            )
        if "老板已点了" in last_user:
            return _call("dispatch_worker", {"task": "干活"})
        return _call(
            "submit_alignment_card",
            {"understanding": "理解", "plan": "## 方案\\n1. 一步", "risks": "无", "questions": []},
        )

    fake.on_supervisor = on_supervisor
    fake.on_worker = lambda messages, tools: _call(
        "report_work", {"summary": "完成", "verification": "通过", "risks": "无"}
    )
    monkeypatch.setattr(sup_mod, "chat", fake)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        snap = await engine.update_settings(
            {"supervisor_reasoning_effort": "high", "worker_reasoning_effort": "low"}
        )
        assert snap["settings"]["supervisor_reasoning_effort"] == "high"
        assert snap["settings"]["worker_reasoning_effort"] == "low"
        await engine.submit_boss_message("帮我做件事")
        assert fake.kwargs[0]["role"] == "supervisor"
        assert fake.kwargs[0].get("reasoning_effort") == "high"
        await engine.approve_card()
        await _wait_for(lambda: engine.snapshot()["task"]["status"] == "reviewing")
        worker_kwargs = [k for k in fake.kwargs if k["role"] == "worker"]
        assert worker_kwargs and worker_kwargs[0].get("reasoning_effort") == "low"

        # unsupported level for the selected model is ignored instead of failing the call
        await engine.update_settings({"supervisor_reasoning_effort": "bogus"})
        await engine.submit_boss_message("再问一句")
        assert fake.kwargs[-1].get("reasoning_effort") is None
        await engine.stop()

    asyncio.run(scenario())


def test_multi_workspace_add_switch_and_isolation(tmp_path: Path, monkeypatch) -> None:
    ws1 = _workspace(tmp_path)
    ws2 = tmp_path / "proj2"
    models = _models(tmp_path)
    fake = ScriptedChat()

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        last = _last_user(messages)
        return _call(
            "submit_alignment_card",
            {"understanding": "理解：" + last[:30], "plan": "## 方案\n1. 一步", "risks": "无", "questions": []},
        )

    fake.on_supervisor = on_supervisor
    monkeypatch.setattr(sup_mod, "chat", fake)
    app = create_app(workspace_root=ws1, models=models)
    with TestClient(app) as client:
        snap = client.get("/api/supervisor/snapshot").json()
        assert len(snap["workspaces"]) == 1
        ws1_id = snap["active_workspace_id"]
        assert ws1_id and snap["workspace"]["id"] == ws1_id
        assert Path(snap["workspace"]["path"]) == ws1.resolve()
        assert snap["workspaces"][0]["active"] is True

        r1 = client.post("/api/supervisor/message", json={"text": "第一个工作空间的任务"})
        assert r1.status_code == 200, r1.text
        task1 = r1.json()["task"]["id"]
        assert r1.json()["task"]["title"] == "第一个工作空间的任务"

        bad = client.post("/api/workspaces", json={"path": "relative/folder"})
        assert bad.status_code == 400
        assert client.post("/api/workspaces/ws_missing/activate").status_code == 400

        added = client.post("/api/workspaces", json={"path": str(ws2), "name": "Second WS"})
        assert added.status_code == 200, added.text
        body = added.json()
        assert (ws2 / ".coco" / "workspace.yaml").exists()
        assert body["workspace"]["path"] == str(ws2.resolve())
        assert body["workspace"]["name"] == "Second WS"
        assert len(body["workspaces"]) == 2
        ws2_id = body["active_workspace_id"]
        assert ws2_id and ws2_id != ws1_id
        assert body["task"] is None

        r2 = client.post("/api/supervisor/message", json={"text": "第二个工作空间的任务"})
        assert r2.status_code == 200, r2.text
        task2 = r2.json()["task"]["id"]
        assert task2 != task1

        # adding the same path again just activates the existing entry
        again = client.post("/api/workspaces", json={"path": str(ws2), "name": "ignored"})
        assert again.status_code == 200
        assert len(again.json()["workspaces"]) == 2

        back = client.post("/api/workspaces/" + ws1_id + "/activate")
        assert back.status_code == 200, back.text
        back_body = back.json()
        assert back_body["workspace"]["path"] == str(ws1.resolve())
        assert back_body["task"]["id"] == task1
        assert back_body["active_workspace_id"] == ws1_id
        assert [t["id"] for t in back_body["tasks"]] == [task1]

        demo_app = create_app(demo=True, models=ModelRegistry(tmp_path / "demo-home"))
        with TestClient(demo_app) as demo_client:
            assert demo_client.post("/api/workspaces", json={"path": str(ws1)}).status_code == 400
            demo_snap = demo_client.get("/api/supervisor/snapshot").json()
            assert demo_snap["workspaces"] == [] and demo_snap["active_workspace_id"] is None
