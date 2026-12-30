from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from coco.appconfig import ModelRegistry
from coco.core import supervisor as sup_mod
from coco.core.config import ModelInfo, ProviderConfig, RetryPolicy
from coco.core.llm import LLMError, LLMReply
from coco.core.store import WorkspaceStore
from coco.core.supervisor import SupervisorEngine
from coco.server.app import create_app
from coco.server.runtime import Runtime
from coco.workspace import init_workspace


def _models(tmp_path: Path, retry_policy: RetryPolicy | None = None) -> ModelRegistry:
    reg = ModelRegistry(tmp_path / "coco-home")
    reg.upsert_provider(
        ProviderConfig(
            id="fake",
            name="Fake",
            protocol="openai-completions",
            base_url="http://127.0.0.1:9/v1",
            retry_policy=retry_policy or RetryPolicy(),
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


def _run_git(cwd: Path, *args: str) -> None:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def _git_workspace(tmp_path: Path) -> Path:
    proj = _workspace(tmp_path)
    _run_git(proj, "init", "-q")
    _run_git(proj, "config", "user.email", "test@example.com")
    _run_git(proj, "config", "user.name", "Tester")
    (proj / "README.md").write_text("seed\n", encoding="utf-8")
    _run_git(proj, "add", "README.md")
    _run_git(proj, "commit", "-q", "-m", "init")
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


def test_pure_chat_reply_and_worker_cycle_without_hard_gate(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        last = messages[-1] if messages else {}
        role = last.get("role")
        content = str(last.get("content") or "")
        if role == "tool":
            if "已派工" in content:
                return LLMReply(content="好，我让 worker 开始做了。")
            if "已创建角色" in content:
                return LLMReply(content="角色建好了。")
            return LLMReply(content="嗯。")
        last_user = _last_user(messages)
        if "【worker 的内部回报" in last_user:
            return LLMReply(content="已经修好了，测试通过，没有剩余风险。")
        if "开工吧" in last_user:
            return _call("dispatch_worker", {"task": "修复掉线问题"})
        if "创建一个开发者" in last_user:
            return _call(
                "create_role",
                {"id": "dev", "name": "开发者", "summary": "写代码", "instructions": "认真写代码。"},
            )
        return LLMReply(content="先确认一下：这次只修掉线问题，对吗？")

    def on_worker(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del messages, tools
        return _call("report_work", {"summary": "修好了", "verification": "测试通过", "risks": "无"})

    fake.on_supervisor = on_supervisor
    fake.on_worker = on_worker
    monkeypatch.setattr(sup_mod, "chat", fake)

    prompt = sup_mod.SUPERVISOR_SYSTEM_PROMPT.strip()
    assert "像公司高管一样用大白话" in prompt
    assert "只给老板他需要拍板的事情" in prompt
    assert "老板同意开工之后，才让 worker 开工" in prompt
    assert "submit_alignment_card" not in prompt
    assert "submit_result_card" not in prompt
    assert "按这个做" not in prompt
    assert "不要频繁刷长进度" in prompt
    assert "等老板回复" in prompt
    assert "不要自己替老板选" in prompt

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        snap = await engine.submit_boss_message("帮我看看登录问题")
        view = snap["task"]
        assert view["status"] == "idle"
        assert view["messages"][-1]["sender"] == "supervisor"
        assert view["messages"][-1]["text"] == "先确认一下：这次只修掉线问题，对吗？"
        assert "card" not in view and "result" not in view
        assert "card" not in snap["tasks"][0] and "result" not in snap["tasks"][0]
        first_tools = fake.supervisor_calls[0]["tools"]
        assert "dispatch_worker" in first_tools
        assert "create_role" in first_tools
        assert "submit_alignment_card" not in first_tools
        assert "submit_result_card" not in first_tools
        assert not any("系统提醒" in str(m.get("content") or "") for m in fake.supervisor_calls[0]["messages"])

        snap2 = await engine.submit_boss_message("好的，开工吧")
        assert snap2["task"]["status"] == "working"
        assert snap2["task"]["worker"]["status"] in ("working", "done")
        await _wait_for(
            lambda: any("已经修好了" in str(m.get("text") or "") for m in engine.snapshot()["task"]["messages"])
        )
        final = engine.snapshot()["task"]
        assert final["worker"]["status"] == "done"
        assert final["status"] == "idle"
        assert any(m["text"] == "已经修好了，测试通过，没有剩余风险。" for m in final["messages"])
        worker_done_tools = fake.supervisor_calls[-1]["tools"]
        assert "submit_result_card" not in worker_done_tools
        assert any("【worker 的内部回报" in str(m.get("content") or "") for m in fake.supervisor_calls[-1]["messages"])
        worker_system = fake.worker_calls[0]["messages"][0]["content"]
        assert "只对 CoCo 负责" in worker_system
        assert "已批准方案" not in worker_system
        assert "按这个做" not in worker_system
        assert "run_build" in worker_system
        assert "假 pytest.py" in worker_system
        assert "达到步数上限" in worker_system
        assert "run_tests" in fake.worker_calls[0]["tools"]
        assert "run_build" in fake.worker_calls[0]["tools"]

        snap3 = await engine.submit_boss_message("创建一个开发者")
        assert snap3["roles"][0]["name"] == "开发者"
        assert snap3["task"]["messages"][-1]["text"] == "角色建好了。"
        await engine.stop()

    asyncio.run(scenario())


def test_ask_each_mode_requires_approval_reject_and_allow(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()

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
                    "status": "idle",
                    "history": [],
                    "messages": [],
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
        if "【worker 的内部回报" in _last_user(messages):
            return LLMReply(content="处理完了。")
        return LLMReply(content="好。")

    fake.on_worker = on_worker
    fake.on_supervisor = on_supervisor
    monkeypatch.setattr(sup_mod, "chat", fake)

    async def start_and_wait(engine: SupervisorEngine) -> dict[str, Any]:
        async with engine._lock:
            task = engine._active_task()
            assert task is not None
            await engine._exec_supervisor_tool_locked(task, "dispatch_worker", {"task": "写 out.txt"})
        await _wait_for(lambda: engine.snapshot()["task"]["pending_approval"] is not None)
        approval = engine.snapshot()["task"]["pending_approval"]
        assert approval["tool"] == "write"
        return approval

    async def wait_done(engine: SupervisorEngine) -> dict[str, Any]:
        await _wait_for(
            lambda: (engine.snapshot()["task"]["worker"] or {}).get("status") == "done"
            and engine.snapshot()["task"]["status"] == "idle"
        )
        return engine.snapshot()["task"]

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models, state=make_state())
        approval = await start_and_wait(engine)
        await engine.resolve_approval(approval["id"], "rejected")
        rejected = await wait_done(engine)
        assert not (proj / "out.txt").exists()
        assert any("已拒绝，未执行" in str(s.get("result") or "") for s in rejected["worker"]["steps"])
        await engine.stop()

        engine2 = SupervisorEngine(proj, models, state=make_state())
        approval = await start_and_wait(engine2)
        await engine2.resolve_approval(approval["id"], "approved")
        await wait_done(engine2)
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
                "status": "working",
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
    assert task_view["status"] == "idle"
    assert task_view["worker"]["status"] == "stopped"
    assert "中断" in task_view["worker"]["error"]
    assert task_view["messages"] == []


def test_legacy_cards_become_history_messages_and_save(tmp_path: Path) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    state_path = proj / ".coco" / "supervisor" / "state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    legacy = {
        "version": 1,
        "active_task_id": "t1",
        "settings": sup_mod._default_settings(),
        "tasks": [
            {
                "id": "t1",
                "title": "旧对话",
                "status": "awaiting_approval",
                "created_at": "2026-01-01T00:00:01+00:00",
                "updated_at": "2026-01-01T00:00:05+00:00",
                "messages": [
                    {"id": "m1", "sender": "boss", "text": "帮我修登录", "ts": "2026-01-01T00:00:01+00:00"}
                ],
                "history": [
                    {"role": "user", "content": "帮我修登录"},
                    {"role": "assistant", "content": "【对齐卡】\n我的理解：修掉线"},
                ],
                "cards": [
                    {
                        "id": "c1",
                        "understanding": "只修掉线，不动登录页",
                        "plan": "## 方案\n1. 定位问题\n2. 最小修复",
                        "risks": "无",
                        "questions": ["要做全量测试吗？"],
                        "status": "approved",
                        "created_at": "2026-01-01T00:00:02+00:00",
                        "feedback": "",
                    }
                ],
                "active_card_id": "c1",
                "results": [
                    {
                        "id": "r1",
                        "conclusion": "修好了",
                        "done": "改了刷新逻辑",
                        "verification": "测试通过",
                        "risks": "无",
                        "next_step": "",
                        "status": "accepted",
                        "created_at": "2026-01-01T00:00:04+00:00",
                    }
                ],
                "active_result_id": "r1",
                "worker_runs": [],
                "approvals": [],
            }
        ],
    }
    state_path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    engine = SupervisorEngine(proj, models)
    snap = engine.snapshot()
    task = snap["task"]
    assert task["status"] == "idle"
    assert "card" not in task and "result" not in task
    texts = [m["text"] for m in task["messages"]]
    assert texts[0] == "帮我修登录"
    assert "**对齐方案**" in texts[1] and "只修掉线，不动登录页" in texts[1] and "要做全量测试吗？" in texts[1]
    assert "**结果汇报**" in texts[2] and "修好了" in texts[2] and "测试通过" in texts[2]
    history = engine.state["tasks"][0]["history"]
    assert history[1]["content"].startswith("（历史对齐方案）")
    assert "【对齐卡】" not in history[1]["content"]
    disk = json.loads(state_path.read_text(encoding="utf-8"))
    disk_task = disk["tasks"][0]
    assert "cards" not in disk_task and "results" not in disk_task
    assert len(disk_task["messages"]) == 3
    assert disk_task["status"] == "idle"


def test_supervisor_api_and_settings(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()
    fake.on_supervisor = lambda messages, tools: LLMReply(content="好的，我来处理。")
    monkeypatch.setattr(sup_mod, "chat", fake)

    app = create_app(workspace_root=proj, models=models)
    with TestClient(app) as client:
        snap = client.get("/api/supervisor/snapshot").json()
        assert snap["task"] is None
        assert snap["settings"]["boss_preferences"] == sup_mod.DEFAULT_BOSS_PREFERENCES
        assert snap["supervisor_prompt"] == sup_mod.SUPERVISOR_SYSTEM_PROMPT.strip()

        res = client.post("/api/supervisor/message", json={"text": "请帮我做一件事"})
        assert res.status_code == 200, res.text
        body = res.json()
        task = body["task"]
        assert task["status"] == "idle"
        assert "card" not in task and "result" not in task
        assert task["messages"][-1]["text"] == "好的，我来处理。"

        res = client.put("/api/supervisor/settings", json={"boss_preferences": "用大白话", "execution_mode": "ask_each"})
        assert res.status_code == 200, res.text
        assert res.json()["settings"]["boss_preferences"] == "用大白话"
        assert res.json()["settings"]["execution_mode"] == "ask_each"
        assert client.put("/api/supervisor/settings", json={"execution_mode": "oops"}).status_code == 400
        assert client.post("/api/supervisor/approve", json={"task_id": "nope"}).status_code in (404, 405)
        assert client.post("/api/supervisor/feedback", json={"text": "x"}).status_code in (404, 405)
        assert client.post("/api/supervisor/accept", json={}).status_code in (404, 405)

        demo_app = create_app(demo=True, models=ModelRegistry(tmp_path / "demo-home"))
        with TestClient(demo_app) as demo_client:
            demo_snap = demo_client.get("/api/supervisor/snapshot").json()
            assert demo_snap["workspace"]["demo"] is True
            assert demo_snap["task"]["status"] == "idle"
            assert "card" not in demo_snap["task"] and "result" not in demo_snap["task"]
            assert any("**对齐方案**" in str(m.get("text") or "") for m in demo_snap["task"]["messages"])
            assert demo_client.post("/api/supervisor/message", json={"text": "hi"}).status_code == 400


def test_settings_validation_and_preferences_in_prompt(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()
    seen: list[str] = []

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        seen.append(str(messages[0]["content"]))
        return LLMReply(content="明白，直接聊。")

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
        assert seen
        assert "必须用大白话，先结论。" in seen[-1]
        assert "像公司高管一样用大白话" in seen[-1]
        assert "submit_alignment_card" not in seen[-1]
        await engine.stop()

    asyncio.run(scenario())


def test_supervisor_emits_thinking_trace_and_tool_steps(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        live: dict[str, Any] = {}

        async def fake_chat(model: Any, messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any) -> LLMReply:
            del model, tools
            cb = kwargs.get("on_delta")
            if callable(cb):
                cb("reasoning", "先查看项目结构")
                cb("reasoning", "\n再整理回答")
                snapshot = engine.snapshot()
                live.update(snapshot["task"] or {})
            if messages[-1].get("role") == "tool":
                return LLMReply(content="角色已经建好了。")
            return _call("create_role", {"id": "dev", "name": "开发者", "summary": "写代码", "instructions": "认真写"})

        monkeypatch.setattr(sup_mod, "chat", fake_chat)
        snap = await engine.submit_boss_message("帮我创建开发者")
        assert live["thinking"] is True
        assert "先查看项目结构" in live["thinking_reasoning"]
        assert any(step["text"] == "思考你的问题" for step in live["thinking_steps"])
        view = snap["task"]
        assert view["thinking"] is False
        assert "再整理回答" in view["thinking_reasoning"]
        step_texts = [step["text"] for step in view["thinking_steps"]]
        assert "思考你的问题" in step_texts
        assert "保存角色「开发者」" in step_texts
        assert "整理对齐方案" not in step_texts
        assert view["thinking_elapsed_ms"] >= 0
        await engine.stop()

    asyncio.run(scenario())


def test_create_role_and_dispatch_with_role(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()
    migrated = sup_mod._normalize_state(
        {"settings": {"boss_preferences": sup_mod.LEGACY_BOSS_PREFERENCES}, "tasks": []}
    )
    assert migrated["settings"]["boss_preferences"] == ""

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        assert not any("先说结论" in str(m.get("content") or "") for m in messages[:1])
        if messages[-1].get("role") == "tool":
            content = str(messages[-1].get("content") or "")
            if "已创建角色" in content:
                return LLMReply(content="开发者角色建好了。")
            if "已更新角色" in content:
                return LLMReply(content="已经把它更新成 Python 开发者了。")
            if "已派工" in content:
                return LLMReply(content="已经交给 Python 开发者去做了。")
            return LLMReply(content="好。")
        last_user = _last_user(messages)
        if "【worker 的内部回报" in last_user:
            return LLMReply(content="脚本写好了，测试通过。")
        if "创建一个开发者" in last_user:
            return _call(
                "create_role",
                {
                    "id": "developer",
                    "name": "开发者",
                    "summary": "负责写代码",
                    "instructions": "按需求实现并验证。",
                },
            )
        if "python开发者" in last_user:
            return _call(
                "create_role",
                {
                    "id": "developer",
                    "name": "Python 开发者",
                    "summary": "专攻 Python 的开发角色",
                    "instructions": "你是资深 Python 开发者，优先写清晰可测试的代码，动手前先读现有代码。",
                },
            )
        if "写个脚本" in last_user:
            return _call("dispatch_worker", {"task": "写一个 Python 脚本", "role": "developer"})
        return LLMReply(content="好。")

    def on_worker(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del messages, tools
        return _call("report_work", {"summary": "写好了脚本。", "verification": "测试通过", "risks": "无。"})

    fake.on_supervisor = on_supervisor
    fake.on_worker = on_worker
    monkeypatch.setattr(sup_mod, "chat", fake)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        snap = await engine.submit_boss_message("创建一个开发者")
        assert snap["task"]["status"] == "idle"
        assert "card" not in snap["task"] and "result" not in snap["task"]
        assert len(snap["roles"]) == 1
        assert snap["roles"][0]["id"] == "developer"
        assert snap["roles"][0]["name"] == "开发者"
        assert snap["roles"][0]["summary"] == "负责写代码"
        assert snap["roles"][0]["instructions"] == "按需求实现并验证。"
        assert snap["task"]["messages"][-1]["text"] == "开发者角色建好了。"
        assert "create_role" in fake.supervisor_calls[0]["tools"]

        snap = await engine.submit_boss_message("python开发者")
        assert snap["roles"][0]["name"] == "Python 开发者"
        assert snap["roles"][0]["summary"] == "专攻 Python 的开发角色"
        role = engine.state["roles"][0]
        assert "资深 Python 开发者" in role["instructions"]
        assert snap["task"]["messages"][-1]["text"] == "已经把它更新成 Python 开发者了。"

        await engine.submit_boss_message("用这个角色帮我写个脚本")
        await _wait_for(
            lambda: any("脚本写好了" in str(m.get("text") or "") for m in engine.snapshot()["task"]["messages"])
        )
        view = engine.snapshot()["task"]
        assert view["worker"]["status"] == "done"
        assert view["worker"]["role_name"] == "Python 开发者"
        assert "result" not in view
        worker_system = fake.worker_calls[0]["messages"][0]["content"]
        assert "## 你的角色" in worker_system
        assert "资深 Python 开发者" in worker_system
        assert "id: developer" in worker_system
        assert "先说结论" not in worker_system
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
        if "【worker 的内部回报" in last_user:
            return LLMReply(content="搞定了。")
        if "再问一句" in last_user:
            return LLMReply(content="好的。")
        return _call("dispatch_worker", {"task": "干活"})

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
        await _wait_for(
            lambda: any("搞定了" in str(m.get("text") or "") for m in engine.snapshot()["task"]["messages"])
        )
        assert fake.kwargs[0]["role"] == "supervisor"
        assert fake.kwargs[0].get("reasoning_effort") == "high"
        worker_kwargs = [k for k in fake.kwargs if k["role"] == "worker"]
        assert worker_kwargs and worker_kwargs[0].get("reasoning_effort") == "low"

        await engine.update_settings({"supervisor_reasoning_effort": "bogus"})
        await engine.submit_boss_message("再问一句")
        assert fake.kwargs[-1].get("reasoning_effort") is None
        await engine.stop()

    asyncio.run(scenario())


def test_workspace_folder_picker_rename_delete(tmp_path: Path, monkeypatch) -> None:
    ws1 = _workspace(tmp_path)
    ws2 = tmp_path / "proj2"
    ws2.mkdir()
    models = _models(tmp_path)
    fake = ScriptedChat()

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        last = _last_user(messages)
        return LLMReply(content="收到：" + last[:24])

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

        # workspace creation is backed by a native folder picker
        monkeypatch.setattr("coco.server.app.pick_folder", lambda initial=None: str(ws2))
        picked = client.post("/api/workspaces/pick-folder", json={"initial": str(ws1)})
        assert picked.status_code == 200 and picked.json()["path"] == str(ws2.resolve())
        monkeypatch.setattr("coco.server.app.pick_folder", lambda initial=None: None)
        assert client.post("/api/workspaces/pick-folder", json={}).json() == {"path": None}

        def no_picker(initial=None):
            del initial
            raise ValueError("没有图形环境")

        monkeypatch.setattr("coco.server.app.pick_folder", no_picker)
        assert client.post("/api/workspaces/pick-folder", json={}).status_code == 400
        assert client.post("/api/workspaces/ws_missing/activate").status_code in (404, 405)

        bad = client.post("/api/workspaces", json={"path": "relative/folder"})
        assert bad.status_code == 400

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
        assert r2.json()["task"]["id"] != task1

        # adding the same folder again reopens the existing workspace without duplicating it
        again = client.post("/api/workspaces", json={"path": str(ws2), "name": "ignored"})
        assert again.status_code == 200
        assert len(again.json()["workspaces"]) == 2
        assert again.json()["active_workspace_id"] == ws2_id

        renamed = client.patch("/api/workspaces/" + ws2_id, json={"name": "Renamed WS"})
        assert renamed.status_code == 200, renamed.text
        renamed_body = renamed.json()
        assert renamed_body["workspace"]["name"] == "Renamed WS"
        assert next(w for w in renamed_body["workspaces"] if w["id"] == ws2_id)["name"] == "Renamed WS"
        assert WorkspaceStore(ws2).workspace_name() == "Renamed WS"
        assert client.patch("/api/workspaces/" + ws2_id, json={"name": "   "}).status_code == 400
        assert client.patch("/api/workspaces/ws_missing", json={"name": "x"}).status_code == 400

        renamed_other = client.patch("/api/workspaces/" + ws1_id, json={"name": "First Renamed"})
        assert renamed_other.status_code == 200
        assert next(w for w in renamed_other.json()["workspaces"] if w["id"] == ws1_id)["name"] == "First Renamed"
        assert renamed_other.json()["workspace"]["name"] == "Renamed WS"

        # deleting a non-current workspace only removes it from the list and keeps its files
        deleted_other = client.delete("/api/workspaces/" + ws1_id)
        assert deleted_other.status_code == 200, deleted_other.text
        other_body = deleted_other.json()
        assert other_body["active_workspace_id"] == ws2_id
        assert [w["id"] for w in other_body["workspaces"]] == [ws2_id]
        assert (ws1 / ".coco" / "workspace.yaml").exists()
        assert (ws1 / ".coco" / "supervisor" / "state.json").exists()

        # reopening the removed folder restores its task; deleting the current workspace opens the remaining one
        reopened = client.post("/api/workspaces", json={"path": str(ws1)})
        assert reopened.status_code == 200, reopened.text
        assert reopened.json()["task"]["id"] == task1
        assert len(reopened.json()["workspaces"]) == 2
        reopened_id = reopened.json()["active_workspace_id"]
        assert reopened_id and reopened_id != ws2_id
        deleted_current = client.delete("/api/workspaces/" + reopened_id)
        assert deleted_current.status_code == 200, deleted_current.text
        after_delete = deleted_current.json()
        assert after_delete["active_workspace_id"] == ws2_id
        assert after_delete["workspace"]["id"] == ws2_id
        assert after_delete["workspace"]["name"] == "Renamed WS"
        assert after_delete["workspace"]["path"] == str(ws2.resolve())
        assert [w["id"] for w in after_delete["workspaces"]] == [ws2_id]
        assert after_delete["workspaces"][0]["conversations"][0]["id"] == after_delete["task"]["id"]
        assert (ws1 / ".coco" / "workspace.yaml").exists()

        # deleting the last workspace leaves an empty workspace state and blocks supervisor actions
        deleted_last = client.delete("/api/workspaces/" + ws2_id)
        assert deleted_last.status_code == 200, deleted_last.text
        empty = deleted_last.json()
        assert empty["active_workspace_id"] is None
        assert empty["workspace"]["id"] is None
        assert empty["workspace"]["name"] == ""
        assert empty["workspace"]["root"] == ""
        assert empty["tasks"] == [] and empty["task"] is None
        assert empty["workspaces"] == []
        assert (ws2 / ".coco" / "workspace.yaml").exists()
        assert client.post("/api/supervisor/tasks").status_code == 400
        assert client.post("/api/supervisor/message", json={"text": "hi"}).status_code == 400

        demo_app = create_app(demo=True, models=ModelRegistry(tmp_path / "demo-home"))
        with TestClient(demo_app) as demo_client:
            assert demo_client.post("/api/workspaces", json={"path": str(ws1)}).status_code == 400
            assert demo_client.post("/api/workspaces/pick-folder", json={}).status_code == 400
            assert demo_client.post("/api/workspaces/scan").status_code == 400
            assert demo_client.patch("/api/workspaces/ws1", json={"name": "x"}).status_code == 400
            assert demo_client.delete("/api/workspaces/ws1").status_code == 400
            demo_snap = demo_client.get("/api/supervisor/snapshot").json()
            assert demo_snap["active_workspace_id"] == "demo"
            assert demo_snap["workspace"]["id"] == "demo"
            assert len(demo_snap["workspaces"]) == 1
            assert demo_snap["workspaces"][0]["name"] == "演示模式"
            assert len(demo_snap["workspaces"][0]["conversations"]) == 2
            other_id = demo_snap["tasks"][1]["id"]
            demo_open = demo_client.post("/api/workspaces/demo/open", json={"task_id": other_id})
            assert demo_open.status_code == 200, demo_open.text
            assert demo_open.json()["task"]["id"] == other_id


def test_workspace_tree_scan_copy_and_open_dialog(tmp_path: Path, monkeypatch) -> None:
    parent = tmp_path / "projects"
    parent.mkdir()
    ws1 = parent / "coco_test01"
    ws1.mkdir()
    init_workspace(ws1, name="coco_test01")
    models = _models(tmp_path)
    fake = ScriptedChat()

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        last = _last_user(messages)
        return LLMReply(content="收到：" + last[:24])

    fake.on_supervisor = on_supervisor
    monkeypatch.setattr(sup_mod, "chat", fake)
    monkeypatch.setattr("coco.server.runtime._is_system_temp_dir", lambda path: False)
    app = create_app(workspace_root=ws1, models=models)
    with TestClient(app) as client:
        snap = client.get("/api/supervisor/snapshot").json()
        assert snap["active_workspace_id"]
        ws1_id = snap["active_workspace_id"]
        created1 = client.post("/api/supervisor/tasks")
        assert created1.status_code == 200, created1.text
        assert created1.json()["task"]["title"] == "新对话"
        r1 = client.post("/api/supervisor/message", json={"text": "对话一"})
        assert r1.status_code == 200, r1.text
        t1 = r1.json()["task"]["id"]
        created2 = client.post("/api/supervisor/tasks")
        assert created2.status_code == 200, created2.text
        r2 = client.post("/api/supervisor/message", json={"text": "对话二"})
        assert r2.status_code == 200, r2.text
        t2 = r2.json()["task"]["id"]
        listed = client.get("/api/supervisor/snapshot").json()
        row = next(w for w in listed["workspaces"] if w["id"] == ws1_id)
        assert [c["title"] for c in row["conversations"]] == ["对话一", "对话二"]
        assert [c["id"] for c in row["conversations"]] == [t1, t2]

        # copying the workspace folder to a sibling and scanning discovers it under the new folder name
        ws2 = parent / "coco_test02"
        shutil.copytree(ws1, ws2)
        scanned = client.post("/api/workspaces/scan")
        assert scanned.status_code == 200, scanned.text
        scanned_body = scanned.json()
        assert scanned_body["active_workspace_id"] == ws1_id
        assert len(scanned_body["workspaces"]) == 2
        copied = next(w for w in scanned_body["workspaces"] if w["path"] == str(ws2.resolve()))
        assert copied["name"] == "coco_test02"
        assert copied["id"] != ws1_id
        assert [c["title"] for c in copied["conversations"]] == ["对话一", "对话二"]

        # opening a workspace header loads its snapshot; opening a dialog selects workspace + dialog
        opened_ws = client.post("/api/workspaces/" + copied["id"] + "/open", json={})
        assert opened_ws.status_code == 200, opened_ws.text
        assert opened_ws.json()["workspace"]["name"] == "coco_test02"
        assert opened_ws.json()["active_workspace_id"] == copied["id"]
        opened_conv = client.post("/api/workspaces/" + copied["id"] + "/open", json={"task_id": t1})
        assert opened_conv.status_code == 200, opened_conv.text
        assert opened_conv.json()["task"]["id"] == t1
        assert opened_conv.json()["task"]["title"] == "对话一"
        back = client.post("/api/workspaces/" + ws1_id + "/open", json={"task_id": t2})
        assert back.status_code == 200, back.text
        assert back.json()["task"]["id"] == t2
        assert back.json()["active_workspace_id"] == ws1_id
        assert client.post("/api/workspaces/" + ws1_id + "/open", json={"task_id": "task_missing"}).status_code == 400
        assert client.post("/api/workspaces/ws_missing/open", json={}).status_code == 400

        # a stale non-active registry entry is removed during scan
        runtime = app.state.runtime
        runtime.registry.add("Ghost", parent / "missing-ws")
        again = client.post("/api/workspaces/scan")
        assert again.status_code == 200
        assert all(w["name"] != "Ghost" for w in again.json()["workspaces"])


def test_delete_current_workspace_stops_agents_first(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    models = _models(tmp_path)

    async def scenario() -> None:
        runtime = Runtime(ws, models=models)
        try:
            active_id = runtime._active_workspace_id
            assert active_id is not None
            engine = runtime.supervisor
            started = asyncio.Event()
            cancelled = asyncio.Event()

            async def agent() -> None:
                started.set()
                try:
                    await asyncio.sleep(60)
                finally:
                    cancelled.set()

            agent_task = asyncio.create_task(agent())
            await started.wait()
            engine._worker_tasks["run_test"] = agent_task
            order: list[tuple[str, bool, bool]] = []
            original_stop = engine.stop

            async def wrapped_stop() -> None:
                order.append(("stop_start", agent_task.done(), runtime.registry.get(active_id) is not None))
                await original_stop()
                order.append(("stop_end", agent_task.done(), cancelled.is_set()))

            original_remove = runtime.registry.remove

            def wrapped_remove(workspace_id: str) -> dict[str, Any]:
                order.append(("remove", agent_task.done(), cancelled.is_set()))
                return original_remove(workspace_id)

            engine.stop = wrapped_stop  # type: ignore[method-assign]
            runtime.registry.remove = wrapped_remove  # type: ignore[method-assign]
            snap = await runtime.delete_workspace(active_id)
            assert order[0][0] == "stop_start" and order[0][2] is True
            assert order[1] == ("stop_end", True, True)
            assert order[2] == ("remove", True, True)
            assert engine._closed is True
            assert runtime.supervisor is not engine
            assert runtime._active_workspace_id is None
            assert snap["active_workspace_id"] is None
            assert snap["tasks"] == [] and snap["task"] is None
            assert snap["workspaces"] == []
            assert (ws / ".coco" / "workspace.yaml").exists()
        finally:
            await runtime.shutdown()

    asyncio.run(scenario())


def test_conversation_rename_archive_delete_and_member_prompt(tmp_path: Path, monkeypatch) -> None:
    ws1 = _workspace(tmp_path)
    ws2 = tmp_path / "proj2"
    ws2.mkdir()
    models = _models(tmp_path)
    fake = ScriptedChat()

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        last = _last_user(messages)
        return LLMReply(content="收到：" + last[:24])

    fake.on_supervisor = on_supervisor
    monkeypatch.setattr(sup_mod, "chat", fake)
    app = create_app(workspace_root=ws1, models=models)
    with TestClient(app) as client:
        snap = client.get("/api/supervisor/snapshot").json()
        ws1_id = snap["active_workspace_id"]
        assert ws1_id
        assert snap["supervisor_prompt"] == sup_mod.SUPERVISOR_SYSTEM_PROMPT.strip()
        assert "你是 CoCo" in snap["supervisor_prompt"]

        r1 = client.post("/api/supervisor/message", json={"text": "第一个对话"})
        assert r1.status_code == 200, r1.text
        task1 = r1.json()["task"]["id"]
        assert r1.json()["task"]["title"] == "第一个对话"

        r_new = client.post("/api/supervisor/tasks")
        assert r_new.status_code == 200, r_new.text
        task2 = r_new.json()["task"]["id"]
        assert r_new.json()["active_task_id"] == task2
        assert [t["id"] for t in r_new.json()["tasks"]] == [task1, task2]

        # rename a conversation (active or not) and hide nothing yet
        renamed = client.patch(
            "/api/workspaces/" + ws1_id + "/conversations/" + task1,
            json={"title": "  需求  讨论  "},
        )
        assert renamed.status_code == 200, renamed.text
        rb = renamed.json()
        assert next(t for t in rb["tasks"] if t["id"] == task1)["title"] == "需求 讨论"
        conv = next(
            c for w in rb["workspaces"] if w["id"] == ws1_id for c in w["conversations"] if c["id"] == task1
        )
        assert conv["title"] == "需求 讨论"
        assert client.patch(
            "/api/workspaces/" + ws1_id + "/conversations/" + task1, json={"title": "   "}
        ).status_code == 400
        assert client.patch(
            "/api/workspaces/" + ws1_id + "/conversations/task_missing", json={"title": "x"}
        ).status_code == 400
        assert client.patch(
            "/api/workspaces/ws_missing/conversations/" + task1, json={"title": "x"}
        ).status_code == 400

        # archive hides the conversation but keeps its content on disk
        archived = client.post("/api/workspaces/" + ws1_id + "/conversations/" + task1 + "/archive")
        assert archived.status_code == 200, archived.text
        ab = archived.json()
        assert [t["id"] for t in ab["tasks"]] == [task2]
        assert ab["active_task_id"] == task2
        conv_ids = [c["id"] for w in ab["workspaces"] if w["id"] == ws1_id for c in w["conversations"]]
        assert conv_ids == [task2]
        state_path = ws1 / ".coco" / "supervisor" / "state.json"
        disk = json.loads(state_path.read_text(encoding="utf-8"))
        archived_task = next(t for t in disk["tasks"] if t["id"] == task1)
        assert archived_task["archived"] is True
        assert archived_task["archived_at"]
        assert archived_task["title"] == "需求 讨论"
        assert archived_task["messages"][0]["text"] == "第一个对话"
        assert len(archived_task["messages"]) >= 2
        assert "cards" not in archived_task and "results" not in archived_task
        assert len(archived_task["history"]) >= 2
        assert client.post("/api/supervisor/tasks/" + task1 + "/activate").status_code == 400
        assert client.post(
            "/api/supervisor/message", json={"text": "继续", "task_id": task1}
        ).status_code == 400
        assert client.patch(
            "/api/workspaces/" + ws1_id + "/conversations/task_missing/archive"
        ).status_code in (400, 404, 405)

        # archiving the active conversation falls back to the latest remaining one
        r3 = client.post("/api/supervisor/tasks")
        task3 = r3.json()["task"]["id"]
        archived_active = client.post("/api/workspaces/" + ws1_id + "/conversations/" + task3 + "/archive")
        assert archived_active.status_code == 200, archived_active.text
        assert archived_active.json()["active_task_id"] == task2
        assert [t["id"] for t in archived_active.json()["tasks"]] == [task2]

        # delete removes the conversation; archived conversations are retained but hidden
        deleted = client.delete("/api/workspaces/" + ws1_id + "/conversations/" + task2)
        assert deleted.status_code == 200, deleted.text
        db = deleted.json()
        assert db["tasks"] == [] and db["task"] is None and db["active_task_id"] is None
        assert next(w for w in db["workspaces"] if w["id"] == ws1_id)["conversations"] == []
        disk = json.loads(state_path.read_text(encoding="utf-8"))
        assert {t["id"] for t in disk["tasks"]} == {task1, task3}
        assert all(t["archived"] for t in disk["tasks"])

        # conversation actions work across workspaces without switching the active one
        added = client.post("/api/workspaces", json={"path": str(ws2), "name": "Second"})
        assert added.status_code == 200, added.text
        ws2_id = added.json()["active_workspace_id"]
        r4 = client.post("/api/supervisor/message", json={"text": "第二个工作空间对话"})
        task4 = r4.json()["task"]["id"]
        opened = client.post("/api/workspaces/" + ws1_id + "/open", json={})
        assert opened.status_code == 200
        r5 = client.post("/api/supervisor/tasks")
        task5 = r5.json()["task"]["id"]
        ren2 = client.patch(
            "/api/workspaces/" + ws2_id + "/conversations/" + task4, json={"title": "远程改名"}
        )
        assert ren2.status_code == 200, ren2.text
        ren2_body = ren2.json()
        assert ren2_body["active_workspace_id"] == ws1_id
        assert ren2_body["task"]["id"] == task5
        ws2_row = next(w for w in ren2_body["workspaces"] if w["id"] == ws2_id)
        assert ws2_row["conversations"][0]["title"] == "远程改名"
        arch2 = client.post("/api/workspaces/" + ws2_id + "/conversations/" + task4 + "/archive")
        assert arch2.status_code == 200, arch2.text
        assert next(w for w in arch2.json()["workspaces"] if w["id"] == ws2_id)["conversations"] == []
        del5 = client.delete("/api/workspaces/" + ws1_id + "/conversations/" + task5)
        assert del5.status_code == 200 and del5.json()["task"] is None

        loaded = SupervisorEngine(ws1, models)
        loaded_snap = loaded.snapshot()
        assert loaded_snap["tasks"] == [] and loaded_snap["task"] is None
        assert {t["id"] for t in loaded.state["tasks"]} == {task1, task3}
        asyncio.run(loaded.stop())

        demo_app = create_app(demo=True, models=ModelRegistry(tmp_path / "demo-home"))
        with TestClient(demo_app) as demo_client:
            demo_snap = demo_client.get("/api/supervisor/snapshot").json()
            demo_task = demo_snap["tasks"][0]["id"]
            assert demo_snap["supervisor_prompt"]
            assert demo_client.patch(
                "/api/workspaces/demo/conversations/" + demo_task, json={"title": "x"}
            ).status_code == 400
            assert demo_client.post(
                "/api/workspaces/demo/conversations/" + demo_task + "/archive"
            ).status_code == 400
            assert demo_client.delete(
                "/api/workspaces/demo/conversations/" + demo_task
            ).status_code == 400


def test_parallel_workers_same_role_and_merged_report_turn(tmp_path: Path, monkeypatch) -> None:
    proj = _git_workspace(tmp_path)
    models = _models(tmp_path)
    state = {
        "settings": sup_mod._default_settings(),
        "roles": [
            {
                "id": "python-dev",
                "name": "Python 开发者",
                "summary": "写 Python",
                "instructions": "认真写代码",
                "max_parallel": 2,
            }
        ],
        "active_task_id": "t1",
        "tasks": [
            {
                "id": "t1",
                "title": "并行开发",
                "status": "idle",
                "messages": [],
                "history": [],
                "worker_runs": [],
                "approvals": [],
            }
        ],
    }
    worker_active = 0
    max_worker_active = 0
    both_started = asyncio.Event()
    report_turns: list[list[dict[str, Any]]] = []
    worker_names_seen: list[str] = []

    async def fake_chat(model: Any, messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any) -> LLMReply:
        nonlocal worker_active, max_worker_active
        del model, tools, kwargs
        system = str(messages[0].get("content") or "")
        if "你是 worker" in system:
            import re as _re

            match = _re.search(r"@([^\s，]+)", system)
            worker_names_seen.append(match.group(1) if match else "")
            worker_active += 1
            max_worker_active = max(max_worker_active, worker_active)
            if worker_active >= 2:
                both_started.set()
            await asyncio.wait_for(both_started.wait(), timeout=3)
            await asyncio.sleep(0.05)
            worker_active -= 1
            return _call(
                "report_work", {"summary": "完成工单", "verification": "测试通过", "risks": "无"}, call_id="call_work"
            )
        last = messages[-1] if messages else {}
        if last.get("role") == "tool":
            return LLMReply(content="已经让两个 Python 开发者并行开工了。")
        last_user = _last_user(messages)
        if "【worker 的内部回报" in last_user:
            report_turns.append([dict(m) for m in messages])
            return LLMReply(content="两个任务都做完了。")
        return LLMReply(
            content="",
            tool_calls=[
                {
                    "id": "c1",
                    "name": "dispatch_worker",
                    "arguments": {"task": "做 A", "role": "Python 开发者", "name": "python开发1"},
                },
                {
                    "id": "c2",
                    "name": "dispatch_worker",
                    "arguments": {"task": "做 B", "role": "Python 开发者", "name": "python开发2"},
                },
            ],
        )

    monkeypatch.setattr(sup_mod, "chat", fake_chat)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models, state=state)
        snap = await engine.submit_boss_message("让两个 Python 开发者并行做 A 和 B")
        workers = snap["task"]["workers"]
        assert len(workers) == 2
        assert {w["name"] for w in workers} == {"python开发1", "python开发2"}
        assert all(w["role_id"] == "python-dev" and w["role_name"] == "Python 开发者" for w in workers)
        assert snap["roles"][0]["max_parallel"] == 2
        assert snap["task"]["status"] == "working"
        await _wait_for(
            lambda: any("两个任务都做完了" in str(m.get("text") or "") for m in engine.snapshot()["task"]["messages"])
        )
        assert max_worker_active == 2
        view = engine.snapshot()["task"]
        assert view["status"] == "idle"
        assert all(w["status"] == "done" for w in view["workers"])
        assert len(report_turns) == 1
        report_text = "\n".join(str(m.get("content") or "") for m in report_turns[0])
        assert "@python开发1" in report_text and "@python开发2" in report_text
        assert "Python 开发者" in report_text
        assert set(worker_names_seen) == {"python开发1", "python开发2"}
        await engine.stop()

    asyncio.run(scenario())


def test_role_parallel_limit_auto_names_duplicate_and_stop_single(tmp_path: Path, monkeypatch) -> None:
    proj = _git_workspace(tmp_path)
    models = _models(tmp_path)
    release = asyncio.Event()

    async def fake_chat(model: Any, messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any) -> LLMReply:
        del model, tools, kwargs
        system = str(messages[0].get("content") or "")
        if "你是 worker" in system:
            await release.wait()
            return _call("report_work", {"summary": "完成了", "verification": "ok", "risks": "无"})
        return LLMReply(content="好。")

    monkeypatch.setattr(sup_mod, "chat", fake_chat)

    async def scenario() -> None:
        state = {
            "settings": sup_mod._default_settings(),
            "roles": [{"id": "dev", "name": "开发者", "summary": "写代码", "instructions": "认真", "max_parallel": 1}],
            "active_task_id": "t1",
            "tasks": [
                {
                    "id": "t1",
                    "title": "并行限制",
                    "status": "idle",
                    "messages": [],
                    "history": [],
                    "worker_runs": [],
                    "approvals": [],
                }
            ],
        }
        engine = SupervisorEngine(proj, models, state=state)
        async with engine._lock:
            task = engine._active_task()
            assert task is not None
            r1, _ = await engine._exec_supervisor_tool_locked(
                task, "dispatch_worker", {"task": "A", "role": "开发者", "name": "python开发1"}
            )
            assert "已派工给 @python开发1" in r1
            r2, _ = await engine._exec_supervisor_tool_locked(
                task, "dispatch_worker", {"task": "B", "role": "开发者", "name": "python开发2"}
            )
            assert "并行度已满" in r2 and "1/1" in r2
        await engine.update_role_parallel("dev", 2)
        async with engine._lock:
            task = engine._active_task()
            assert task is not None
            r3, _ = await engine._exec_supervisor_tool_locked(
                task, "dispatch_worker", {"task": "B", "role": "开发者", "name": "python开发2"}
            )
            assert "已派工给 @python开发2" in r3 and "2/2" in r3
            r_dup, _ = await engine._exec_supervisor_tool_locked(
                task, "dispatch_worker", {"task": "C", "role": "开发者", "name": "python开发1"}
            )
            assert "已经有叫 @python开发1" in r_dup
        await _wait_for(
            lambda: len(engine.snapshot()["task"]["workers"]) == 2
            and all(w["status"] == "working" for w in engine.snapshot()["task"]["workers"])
        )
        workers = engine.snapshot()["task"]["workers"]
        run1 = next(w for w in workers if w["name"] == "python开发1")
        snap = await engine.stop_worker(run_id=run1["id"])
        statuses = {w["name"]: w["status"] for w in snap["task"]["workers"]}
        assert statuses["python开发1"] == "stopped" and statuses["python开发2"] == "working"
        assert snap["task"]["status"] == "working"
        release.set()
        await _wait_for(
            lambda: any(
                w["name"] == "python开发2" and w["status"] == "done"
                for w in engine.snapshot()["task"]["workers"]
            )
        )
        async with engine._lock:
            task = engine._active_task()
            assert task is not None
            r_auto1, _ = await engine._exec_supervisor_tool_locked(task, "dispatch_worker", {"task": "C", "role": "开发者"})
            r_auto2, _ = await engine._exec_supervisor_tool_locked(task, "dispatch_worker", {"task": "D", "role": "开发者"})
            assert "已派工给 @开发者-1" in r_auto1
            assert "已派工给 @开发者-2" in r_auto2
        await engine.stop()

    asyncio.run(scenario())


def test_role_parallel_api_and_validation(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    fake = ScriptedChat()

    def on_supervisor(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMReply:
        del tools
        if messages[-1].get("role") == "tool":
            return LLMReply(content="创建好了。")
        return _call(
            "create_role",
            {
                "id": "dev",
                "name": "开发者",
                "summary": "写代码",
                "instructions": "认真写",
                "max_parallel": 3,
            },
        )

    fake.on_supervisor = on_supervisor
    monkeypatch.setattr(sup_mod, "chat", fake)
    app = create_app(workspace_root=proj, models=models)
    with TestClient(app) as client:
        created = client.post("/api/supervisor/message", json={"text": "创建开发者角色"})
        assert created.status_code == 200, created.text
        assert created.json()["roles"][0]["max_parallel"] == 3
        patched = client.patch("/api/supervisor/roles/dev", json={"max_parallel": 5})
        assert patched.status_code == 200, patched.text
        assert patched.json()["roles"][0]["max_parallel"] == 5
        assert client.patch("/api/supervisor/roles/dev", json={"max_parallel": 0}).status_code == 400
        assert client.patch("/api/supervisor/roles/dev", json={"max_parallel": 9}).status_code == 400
        assert client.patch("/api/supervisor/roles/missing", json={"max_parallel": 2}).status_code == 400


def test_worker_retries_timeout_and_shows_waiting_activity(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    policy = RetryPolicy(max_retries=2, initial_delay_ms=0, max_delay_ms=0, jitter_ratio=0.0)
    models = _models(tmp_path, retry_policy=policy)
    entered = asyncio.Event()
    release = asyncio.Event()
    worker_calls: list[int] = []

    async def fake_chat(model: Any, messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any) -> LLMReply:
        del model, tools, kwargs
        system = str(messages[0].get("content") or "")
        if "你是 worker" in system:
            worker_calls.append(1)
            if len(worker_calls) == 1:
                entered.set()
                await release.wait()
                raise LLMError("请求模型超时（90 秒无响应）", code="TIMEOUT")
            return _call("report_work", {"summary": "重试后完成", "verification": "ok", "risks": "无"}, call_id="r1")
        if messages[-1].get("role") == "tool":
            return LLMReply(content="已派工。")
        if "【worker 的内部回报" in _last_user(messages):
            return LLMReply(content="它重试后完成了。")
        return _call("dispatch_worker", {"task": "做点事"})

    monkeypatch.setattr(sup_mod, "chat", fake_chat)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        await engine.submit_boss_message("开工")
        await asyncio.wait_for(entered.wait(), timeout=3)
        await _wait_for(
            lambda: (engine.snapshot()["task"]["worker"] or {}).get("activity") == "等待模型响应…"
        )
        release.set()
        await _wait_for(
            lambda: any("它重试后完成了" in str(m.get("text") or "") for m in engine.snapshot()["task"]["messages"])
        )
        view = engine.snapshot()["task"]
        assert len(worker_calls) == 2
        assert view["workers"][0]["status"] == "done"
        assert view["workers"][0]["activity"] == ""
        await engine.stop()

    asyncio.run(scenario())


def test_worker_529_error_is_readable_after_retries_exhausted(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    policy = RetryPolicy(max_retries=1, initial_delay_ms=0, max_delay_ms=0, jitter_ratio=0.0)
    models = _models(tmp_path, retry_policy=policy)
    attempts: list[int] = []

    async def fake_chat(model: Any, messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any) -> LLMReply:
        del model, tools, kwargs
        system = str(messages[0].get("content") or "")
        if "你是 worker" in system:
            attempts.append(1)
            raise LLMError("模型服务繁忙（529）：overloaded", code="SERVER", status=529)
        if messages[-1].get("role") == "tool":
            return LLMReply(content="已派工。")
        if "【worker 的内部回报" in _last_user(messages):
            return LLMReply(content="worker 失败了。")
        return _call("dispatch_worker", {"task": "做点事"})

    monkeypatch.setattr(sup_mod, "chat", fake_chat)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        await engine.submit_boss_message("开工")
        await _wait_for(
            lambda: any("worker 失败了" in str(m.get("text") or "") for m in engine.snapshot()["task"]["messages"])
        )
        worker = engine.snapshot()["task"]["worker"]
        assert len(attempts) == 2
        assert worker["status"] == "failed"
        assert "worker 调用模型失败（已尝试 2 次）" in worker["error"]
        assert "529" in worker["error"] and "繁忙" in worker["error"]
        assert worker["report"]["summary"].startswith("执行失败：")
        await engine.stop()

    asyncio.run(scenario())


def test_supervisor_retries_transient_error_and_records_trace(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    policy = RetryPolicy(max_retries=2, initial_delay_ms=0, max_delay_ms=0, jitter_ratio=0.0)
    models = _models(tmp_path, retry_policy=policy)
    calls: list[int] = []

    async def fake_chat(model: Any, messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any) -> LLMReply:
        del model, messages, tools, kwargs
        calls.append(1)
        if len(calls) == 1:
            raise LLMError("请求模型超时（90 秒无响应）", code="TIMEOUT")
        return LLMReply(content="重试后回复")

    monkeypatch.setattr(sup_mod, "chat", fake_chat)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        snap = await engine.submit_boss_message("你好")
        assert len(calls) == 2
        assert snap["task"]["messages"][-1]["text"] == "重试后回复"
        steps = snap["task"].get("thinking_steps") or []
        assert any("重试" in str(step.get("text") or "") for step in steps)
        await engine.stop()

    asyncio.run(scenario())


def test_non_git_workspace_blocks_parallel_dispatch(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    release = asyncio.Event()

    async def fake_chat(model: Any, messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any) -> LLMReply:
        del model, tools, kwargs
        system = str(messages[0].get("content") or "")
        if "你是 worker" in system:
            await release.wait()
            return _call("report_work", {"summary": "完成了", "verification": "ok", "risks": "无"})
        if messages[-1].get("role") == "tool":
            return LLMReply(content="好。")
        if "【worker 的内部回报" in _last_user(messages):
            return LLMReply(content="完成了。")
        return LLMReply(content="好。")

    monkeypatch.setattr(sup_mod, "chat", fake_chat)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        async with engine._lock:
            task = engine._create_task_locked("非 git")
            r1, _ = await engine._exec_supervisor_tool_locked(task, "dispatch_worker", {"task": "A", "name": "w1"})
            assert "已派工给 @w1" in r1
            r2, _ = await engine._exec_supervisor_tool_locked(task, "dispatch_worker", {"task": "B", "name": "w2"})
            assert "不是 git" in r2 and "git init" in r2
            assert len(task["worker_runs"]) == 1
        release.set()
        await _wait_for(lambda: engine.snapshot()["task"]["worker"]["status"] == "done")
        async with engine._lock:
            task = engine._active_task()
            assert task is not None
            r3, _ = await engine._exec_supervisor_tool_locked(task, "dispatch_worker", {"task": "B", "name": "w2"})
            assert "已派工给 @w2" in r3
        await engine.stop()

    asyncio.run(scenario())


def test_worker_step_limit_forces_report_and_marks_limit(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    monkeypatch.setattr(sup_mod, "MAX_WORKER_STEPS", 3)
    supervisor_reports: list[str] = []
    offered_tools: list[list[str]] = []
    call_count = 0

    async def fake_chat(model: Any, messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any) -> LLMReply:
        nonlocal call_count
        del model, kwargs
        system = str(messages[0].get("content") or "")
        if "你是 worker" in system:
            call_count += 1
            offered_tools.append([str((t.get("function") or {}).get("name") or "") for t in (tools or [])])
            if call_count < 3:
                return _call("read", {"path": "missing.txt"}, call_id=f"c{call_count}")
            return _call("read", {"path": "should_not_run.txt"}, call_id="c_final")
        if messages[-1].get("role") == "tool":
            return LLMReply(content="好。")
        if "【worker 的内部回报" in _last_user(messages):
            supervisor_reports.append(_last_user(messages))
            return LLMReply(content="它达到步数上限了。")
        return _call("dispatch_worker", {"task": "做一个大工程"})

    monkeypatch.setattr(sup_mod, "chat", fake_chat)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        await engine.submit_boss_message("开工")
        await _wait_for(
            lambda: any("它达到步数上限了" in str(m.get("text") or "") for m in engine.snapshot()["task"]["messages"])
        )
        worker = engine.snapshot()["task"]["worker"]
        assert worker["status"] == "limit"
        assert "达到步数上限" in worker["error"]
        assert "达到步数上限" in worker["report"]["risks"]
        assert offered_tools[-1] == ["report_work"]
        assert len(worker["steps"]) == 2
        assert not any("should_not_run" in str(step.get("args") or "") for step in worker["steps"])
        report_text = supervisor_reports[-1]
        assert "状态：达到步数上限" in report_text
        assert "汇报可能不完整" in report_text
        await engine.stop()

    asyncio.run(scenario())


def test_worker_forced_final_report_marks_limit(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    monkeypatch.setattr(sup_mod, "MAX_WORKER_STEPS", 2)
    worker_calls = 0
    final_tools: list[str] = []
    final_note = ""

    async def fake_chat(model: Any, messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any) -> LLMReply:
        nonlocal worker_calls, final_note
        del model, kwargs
        system = str(messages[0].get("content") or "")
        if "你是 worker" in system:
            worker_calls += 1
            if worker_calls == 1:
                return _call("grep", {"pattern": "x"}, call_id="c1")
            final_tools.extend(str((t.get("function") or {}).get("name") or "") for t in (tools or []))
            final_note = str(messages[-1].get("content") or "")
            return _call(
                "report_work",
                {"summary": "做到一半", "verification": "未验证", "risks": "还没写完"},
                call_id="r1",
            )
        if messages[-1].get("role") == "tool":
            return LLMReply(content="好。")
        if "【worker 的内部回报" in _last_user(messages):
            return LLMReply(content="它做到一半达到上限了。")
        return _call("dispatch_worker", {"task": "做一个大工程"})

    monkeypatch.setattr(sup_mod, "chat", fake_chat)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        await engine.submit_boss_message("开工")
        await _wait_for(
            lambda: any("它做到一半达到上限了" in str(m.get("text") or "") for m in engine.snapshot()["task"]["messages"])
        )
        worker = engine.snapshot()["task"]["worker"]
        assert final_tools == ["report_work"]
        assert "已达到步数上限（2 步）" in final_note
        assert worker["status"] == "limit"
        assert worker["report"]["summary"] == "做到一半"
        assert worker["report"]["verification"] == "未验证"
        await engine.stop()

    asyncio.run(scenario())


def test_stop_worker_kills_running_build_process_tree(tmp_path: Path, monkeypatch) -> None:
    proj = _workspace(tmp_path)
    models = _models(tmp_path)
    monkeypatch.setenv("COCO_BUILD_PYTHON", sys.executable)
    build_script = """import subprocess, sys, time
from pathlib import Path
Path("started.txt").write_text("1", encoding="utf-8")
child = "import time, pathlib; time.sleep(1.5); pathlib.Path('child_done.txt').write_text('x', encoding='utf-8')"
subprocess.Popen([sys.executable, "-c", child])
time.sleep(10)
"""
    (proj / "build.py").write_text(build_script, encoding="utf-8")
    worker_calls = 0

    async def fake_chat(model: Any, messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any) -> LLMReply:
        nonlocal worker_calls
        del model, tools, kwargs
        system = str(messages[0].get("content") or "")
        if "你是 worker" in system:
            worker_calls += 1
            if worker_calls == 1:
                return _call("run_build", {})
            return _call("report_work", {"summary": "构建完成", "verification": "ok", "risks": "无"})
        if messages[-1].get("role") == "tool":
            return LLMReply(content="已派工。")
        if "【worker 的内部回报" in _last_user(messages):
            return LLMReply(content="停好了。")
        return _call("dispatch_worker", {"task": "构建一下"})

    monkeypatch.setattr(sup_mod, "chat", fake_chat)

    async def scenario() -> None:
        engine = SupervisorEngine(proj, models)
        await engine.submit_boss_message("构建吧")
        await _wait_for(lambda: (proj / "started.txt").exists(), timeout=8.0)
        assert engine.snapshot()["task"]["worker"]["status"] == "working"
        snap = await engine.stop_worker()
        assert snap["task"]["worker"]["status"] == "stopped"
        await asyncio.sleep(2.0)
        assert not (proj / "child_done.txt").exists()
        assert worker_calls == 1
        await engine.stop()

    asyncio.run(scenario())
