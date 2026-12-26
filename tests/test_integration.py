from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from coco.appconfig import ModelRegistry
from coco.core.config import ModelInfo, ProviderConfig, RoleCard
from coco.core.engine import RoomEngine
from coco.core.store import WorkspaceStore
from coco.workspace import init_workspace


def _make_handler(state: dict[str, int], log: list[dict[str, Any]]) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            return

        def _send(self, payload: dict[str, Any], status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(length) or b"{}")
            names = [t["function"]["name"] for t in (data.get("tools") or [])]
            log.append(
                {
                    "path": self.path,
                    "auth": self.headers.get("Authorization"),
                    "model": data.get("model"),
                    "tools": names,
                }
            )
            if "spawn_instance" in names:
                state["coco"] += 1
                if state["coco"] == 1:
                    message: dict[str, Any] = {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "c1",
                                "type": "function",
                                "function": {
                                    "name": "spawn_instance",
                                    "arguments": json.dumps(
                                        {"role_id": "developer", "task": "修复 401"}, ensure_ascii=False
                                    ),
                                },
                            }
                        ],
                    }
                elif state["coco"] == 2:
                    message = {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "c2",
                                "type": "function",
                                "function": {
                                    "name": "send_message",
                                    "arguments": json.dumps({"text": "已安排开发者处理。"}, ensure_ascii=False),
                                },
                            }
                        ],
                    }
                else:
                    message = {"role": "assistant", "content": ""}
            elif "post_report" in names:
                message = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "c3",
                            "type": "function",
                            "function": {
                                "name": "post_report",
                                "arguments": json.dumps(
                                    {
                                        "summary": "已完成修复并补充测试",
                                        "artifacts": [
                                            {"name": "result.md", "kind": "doc", "desc": "结果", "body": "ok"}
                                        ],
                                    },
                                    ensure_ascii=False,
                                ),
                            },
                        }
                    ],
                }
            else:
                message = {"role": "assistant", "content": "ok"}
            self._send({"choices": [{"message": message}]})

    return Handler


def test_real_http_model_round_trip_and_tools(tmp_path: Path) -> None:
    state = {"coco": 0}
    log: list[dict[str, Any]] = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state, log))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        root = tmp_path / "proj"
        init_workspace(root, name="Integration")
        store = WorkspaceStore(root)
        store.save_role(RoleCard(id="developer", name="开发者", tools=["read"], max_concurrent=1))
        group = store.get_group("default")
        assert group is not None
        group.role_cards = ["developer"]
        store.save_group(group)

        registry = ModelRegistry(tmp_path / "coco-home")
        registry.upsert_provider(
            ProviderConfig(
                id="fake",
                name="Fake",
                base_url="http://127.0.0.1:" + str(port) + "/v1",
                models=[ModelInfo(id="fake-model", context_window=128000)],
            ),
            api_key="sk-fake-key",
        )
        registry.set_default_model("fake-model")
        engine = RoomEngine(store, "default", registry, debounce=0.01)

        async def scenario() -> bool:
            await engine.start()
            try:
                await engine.submit_user_message("修复登录 401")
                return await engine.wait_idle(timeout=15)
            finally:
                await engine.stop()

        idle = asyncio.run(scenario())
        assert idle is True

        snap = engine.snapshot()
        assert any(m["kind"] == "report" and m["text"] == "已完成修复并补充测试" for m in snap["messages"])
        assert any(a["name"] == "result.md" for a in snap["artifacts"])
        assert any(m["kind"] == "coco" and m["text"] == "已安排开发者处理。" for m in snap["messages"])
        developer_instances = [i for i in snap["instances"] if i["role_id"] == "developer"]
        assert len(developer_instances) == 1
        assert developer_instances[0]["status"] == "done"

        assert len(log) >= 4
        assert all(entry["model"] == "fake-model" for entry in log)
        assert all(entry["auth"] == "Bearer sk-fake-key" for entry in log)
        assert any("spawn_instance" in entry["tools"] for entry in log)
        assert any("post_report" in entry["tools"] and "read" in entry["tools"] for entry in log)
        types = [e.type.value for e in engine.events]
        assert "agent.report" in types
        assert "system.notice" not in types
    finally:
        server.shutdown()
        server.server_close()


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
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
    return proc


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_worktree_reuse_through_real_http_models(tmp_path: Path) -> None:
    state: dict[str, Any] = {
        "dev_spawned": False,
        "msg_sent": False,
        "reviewer_spawned": False,
        "final_sent": False,
        "dev": 0,
        "rev": 0,
    }
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            return

        def _send(self, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(length) or b"{}")
            names = [t["function"]["name"] for t in (data.get("tools") or [])]
            messages = data.get("messages") or []

            def call(cid: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
                return {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": cid,
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
                        }
                    ],
                }

            with lock:
                if "spawn_instance" in names:
                    system_prompt = str(messages[0].get("content", "")) if messages else ""
                    kept = system_prompt.split("已保留改动的 worktree")[-1]
                    match = re.search(r"inst-[0-9a-f]{8}", kept)
                    if not state["dev_spawned"]:
                        state["dev_spawned"] = True
                        message = call("c1", "spawn_instance", {"role_id": "developer", "task": "实现 feature.txt"})
                    elif not state["msg_sent"]:
                        state["msg_sent"] = True
                        message = call("c2", "send_message", {"text": "已安排开发者实现 feature.txt。"})
                    elif not state["reviewer_spawned"] and match:
                        state["reviewer_spawned"] = True
                        message = call(
                            "c3",
                            "spawn_instance",
                            {"role_id": "reviewer", "task": "评审 feature.txt", "worktree": match.group(0)},
                        )
                    elif state["reviewer_spawned"] and not state["final_sent"]:
                        state["final_sent"] = True
                        message = {"role": "assistant", "content": "团队已完成实现与评审。"}
                    else:
                        message = {"role": "assistant", "content": ""}
                elif "write" in names:
                    state["dev"] = int(state["dev"]) + 1
                    if state["dev"] == 1:
                        message = call("d1", "write", {"path": "feature.txt", "content": "v1"})
                    else:
                        message = call("d2", "post_report", {"summary": "已实现 feature.txt"})
                elif "git_diff" in names:
                    state["rev"] = int(state["rev"]) + 1
                    if state["rev"] == 1:
                        message = call("r1", "git_diff", {})
                    else:
                        message = call("r2", "post_report", {"summary": "评审通过：feature.txt 存在"})
                else:
                    message = {"role": "assistant", "content": ""}
            self._send({"choices": [{"message": message}]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        root = tmp_path / "repo"
        root.mkdir()
        _git(root, "init", "-q")
        _git(root, "config", "user.email", "test@example.com")
        _git(root, "config", "user.name", "Tester")
        (root / "README.md").write_text("hello\n", encoding="utf-8")
        _git(root, "add", "README.md")
        _git(root, "commit", "-q", "-m", "init")

        init_workspace(root, name="WorktreeIntegration")
        store = WorkspaceStore(root)
        store.save_role(RoleCard(id="developer", name="开发者", tools=["write"], permission_mode="full", max_concurrent=1))
        store.save_role(
            RoleCard(id="reviewer", name="评审", tools=["read", "git_diff"], permission_mode="full", max_concurrent=1)
        )
        group = store.get_group("default")
        assert group is not None
        group.role_cards = ["developer", "reviewer"]
        store.save_group(group)
        registry = ModelRegistry(tmp_path / "coco-home")
        registry.upsert_provider(
            ProviderConfig(
                id="fake",
                name="Fake",
                base_url="http://127.0.0.1:" + str(port) + "/v1",
                models=[ModelInfo(id="fake-model", context_window=128000)],
            ),
            api_key="sk-fake",
        )
        registry.set_default_model("fake-model")
        engine = RoomEngine(store, "default", registry, debounce=0.05)

        async def scenario() -> bool:
            await engine.start()
            try:
                await engine.submit_user_message("实现并评审 feature.txt")
                return await engine.wait_idle(timeout=20)
            finally:
                await engine.stop()

        assert asyncio.run(scenario()) is True
        events = engine.events
        spawned = [e.payload for e in events if e.type.value == "instance.spawned"]
        assert len(spawned) == 2
        assert spawned[0]["branch"].startswith("coco/developer-")
        assert spawned[1]["worktree"] == spawned[0]["worktree"]
        assert spawned[1]["branch"] == spawned[0]["branch"]
        reports = [e.payload.get("text") for e in events if e.type.value == "agent.report"]
        assert sorted(reports) == sorted(["评审通过：feature.txt 存在", "已实现 feature.txt"])
        assert any(e.type.value == "instance.worktree" and e.payload.get("worktree") for e in events)
        assert "system.notice" not in [e.type.value for e in events]

        wt_path = root / str(spawned[0]["worktree"])
        assert (wt_path / "feature.txt").read_text(encoding="utf-8") == "v1"
        assert not (root / "feature.txt").exists()
        assert _git(root, "status", "--porcelain").stdout.strip() == ""
    finally:
        server.shutdown()
        server.server_close()
