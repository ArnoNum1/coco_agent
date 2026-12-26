from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from coco import __version__
from coco.appconfig import ModelRegistry
from coco.server import app as app_module
from coco.server.app import WEB_DIST, create_app
from coco.server.runtime import Runtime
from coco.workspace import init_workspace


def _models(tmp_path: Path) -> ModelRegistry:
    return ModelRegistry(tmp_path / "coco-home")


def test_health(tmp_path: Path) -> None:
    with TestClient(create_app(demo=True, models=_models(tmp_path))) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "name": "coco_agent", "version": __version__}


def test_demo_runtime_uses_isolated_model_registry() -> None:
    runtime = Runtime(demo=True, models=None)
    assert runtime.models.home != (Path.home() / ".coco").resolve()
    assert "coco-demo-" in runtime.models.home.name
    assert runtime.models.config.providers == []


def test_uninitialized_workspace_raises(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        Runtime(tmp_path, models=_models(tmp_path))


def test_demo_workspace_snapshot_and_static(tmp_path: Path) -> None:
    with TestClient(create_app(demo=True, models=_models(tmp_path))) as client:
        ws = client.get("/api/workspace").json()
        assert ws["demo"] is True
        assert ws["name"] == "coco_agent demo"
        assert ws["groups"][0]["id"] == "default"
        assert ws["groups"][0]["working_count"] == 1
        assert ws["groups"][0]["role_count"] == 3

        snap = client.get("/api/groups/default/snapshot").json()
        assert snap["group"]["name"] == "登录态 401 修复"
        assert snap["group"]["coco_model"] == "default"
        assert snap["demo"] is True
        assert snap["working"] == ["inst_rev"]
        assert {r["id"] for r in snap["roles"]} == {"architect", "developer", "reviewer"}
        assert len(snap["approvals"]) == 1
        assert snap["approvals"][0]["status"] == "approved"
        assert snap["role_requests"][0]["status"] == "pending"
        assert len(snap["artifacts"]) == 3
        assert len(snap["tasks"]) == 4
        assert all(r.get("markdown") for r in snap["roles"])

        assert client.get("/api/groups/missing/snapshot").status_code == 404
        res = client.post("/api/groups", json={"name": "x"})
        assert res.status_code == 400
        assert "演示模式" in res.json()["detail"]

        if (WEB_DIST / "index.html").exists():
            page = client.get("/")
            assert page.status_code == 200
            assert '<div id="root">' in page.text


def test_websocket_flow_in_demo(tmp_path: Path) -> None:
    with TestClient(create_app(demo=True, models=_models(tmp_path), debounce=0.01)) as client:
        with client.websocket_connect("/ws/groups/default") as ws:
            first = ws.receive_json()
            assert first["type"] == "snapshot"
            assert first["room"]["group"]["id"] == "default"

            ws.send_json({"type": "bogus"})
            err = ws.receive_json()
            assert err["type"] == "error"
            assert "未知命令" in err["message"]

            ws.send_json({"type": "resolve_approval", "approval_id": "appr-demo-1", "decision": "approved"})
            err2 = ws.receive_json()
            assert err2["type"] == "error"
            assert "审批" in err2["message"]

            ws.send_json(
                {
                    "type": "resolve_role_card",
                    "request_id": "rc-demo-1",
                    "decision": "approved",
                    "overrides": {
                        "name": "安全审计员",
                        "permission_mode": "full",
                        "max_concurrent": 3,
                        "model": "default",
                    },
                }
            )
            frame = ws.receive_json()
            assert frame["type"] == "snapshot"
            roles = {r["id"]: r for r in frame["room"]["roles"]}
            assert "security-auditor" in roles
            assert roles["security-auditor"]["name"] == "安全审计员"
            assert roles["security-auditor"]["permission_mode"] == "full"
            assert roles["security-auditor"]["max_concurrent"] == 3
            req = next(r for r in frame["room"]["role_requests"] if r["id"] == "rc-demo-1")
            assert req["status"] == "approved"

            ws.send_json({"type": "user_message", "text": "补充一条消息"})
            frame2 = ws.receive_json()
            assert frame2["type"] == "snapshot"
            last = frame2["room"]["messages"][-1]
            assert last["kind"] == "user"
            assert last["text"] == "补充一条消息"


def test_model_settings_api_masks_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_test(base_url: str, api_key: str = "", timeout: float = 10.0) -> dict[str, object]:
        del api_key, timeout
        assert base_url.startswith("https://example.test")
        return {"ok": True, "status": 200, "models": ["m-one", "m-two"], "error": ""}

    monkeypatch.setattr(app_module, "test_connection", fake_test)
    models = _models(tmp_path)
    with TestClient(create_app(demo=True, models=models)) as client:
        initial = client.get("/api/settings/models").json()
        assert initial["providers"] == []
        assert initial["default_model"] is None
        assert initial["default_provider"] is None
        assert initial["configured"] is False
        assert initial["revision"] == 0
        assert initial["auxiliary"] == {}

        payload = {
            "name": "Example",
            "base_url": "https://example.test/v1",
            "api_key": "sk-super-secret-4321",
            "models": [
                {"id": "m-one", "display_name": "M One", "context_window": 128000, "max_output_tokens": 4096, "enabled": True},
                {"id": "m-two", "context_window": 32000, "enabled": False},
            ],
        }
        res = client.put("/api/settings/providers/example", json=payload)
        assert res.status_code == 200, res.text
        assert "sk-super-secret-4321" not in res.text
        data = res.json()
        provider = data["providers"][0]
        assert provider["has_key"] is True
        assert provider["api_key_hint"] == "sk-…4321"
        assert len(provider["models"]) == 2

        payload2 = dict(payload)
        payload2.pop("api_key")
        payload2["name"] = "Example 2"
        res2 = client.put("/api/settings/providers/example", json=payload2)
        assert res2.json()["providers"][0]["api_key_hint"] == "sk-…4321"
        assert models.secrets["example"] == "sk-super-secret-4321"

        t = client.post("/api/settings/providers/example/test", json={})
        assert t.json()["ok"] is True
        assert t.json()["models"] == ["m-one", "m-two"]
        t2 = client.post("/api/settings/providers/draft/test", json={"base_url": "https://example.test/v1", "api_key": "sk-x"})
        assert t2.json()["ok"] is True
        assert client.post("/api/settings/providers/nope/test", json={}).status_code == 404

        d = client.put("/api/settings/default-model", json={"model_id": "m-one"}).json()
        assert d["default_model"] == "m-one"
        assert d["configured"] is True
        assert client.put("/api/settings/default-model", json={"model_id": "nope"}).status_code == 400

        bad = client.put(
            "/api/settings/providers/bad",
            json={"name": "Bad", "base_url": "https://x", "models": [{"id": "m", "context_window": 0}]},
        )
        assert bad.status_code == 400

        deleted = client.delete("/api/settings/providers/example").json()
        assert deleted["providers"] == []
        assert deleted["default_model"] is None
        assert client.delete("/api/settings/providers/example").status_code == 404


def test_roles_groups_and_real_workspace(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    init_workspace(root, name="Proj")
    with TestClient(create_app(workspace_root=root, models=_models(tmp_path), debounce=0.01)) as client:
        ws = client.get("/api/workspace").json()
        assert ws["demo"] is False
        assert ws["name"] == "Proj"
        assert [g["id"] for g in ws["groups"]] == ["default"]
        assert ws["model_configured"] is False

        created = client.post("/api/groups", json={"name": "支付回调修复", "goal": "修回调"})
        assert created.status_code == 200, created.text
        gid = created.json()["id"]
        assert gid
        assert (root / ".coco" / "groups" / (gid + ".yaml")).exists()

        settings_res = client.put(
            "/api/groups/" + gid + "/settings", json={"goal": "新公告：修回调", "coco_model": "default"}
        )
        assert settings_res.status_code == 200, settings_res.text
        assert settings_res.json()["goal"] == "新公告：修回调"
        assert settings_res.json()["coco_model"] == "default"
        snap_goal = client.get("/api/groups/" + gid + "/snapshot").json()
        assert snap_goal["group"]["goal"] == "新公告：修回调"
        assert snap_goal["group"]["coco_model"] == "default"
        assert client.put("/api/groups/" + gid + "/settings", json={"coco_model": "nope"}).status_code == 400
        assert client.put("/api/groups/missing/settings", json={"goal": "x"}).status_code == 404
        assert client.post("/api/groups", json={"name": "  "}).status_code == 400
        assert client.get("/api/groups/missing/snapshot").status_code == 404

        snap = client.get("/api/groups/" + gid + "/snapshot").json()
        assert snap["group"]["name"] == "支付回调修复"
        assert snap["roles"] == []
        assert snap["messages"] == []

        role = {
            "group_id": gid,
            "name": "开发者",
            "summary": "写代码",
            "persona": "务实",
            "instructions": "完成 coco 指派的任务",
            "model": "default",
            "tools": ["read", "write"],
            "permission_mode": "approval",
            "max_concurrent": 2,
            "markdown": "# 开发者\n\n## 职责\n- 写代码并补测试\n",
        }
        res = client.put("/api/roles/developer", json=role)
        assert res.status_code == 200, res.text
        assert res.json()["max_concurrent"] == 2
        snap2 = client.get("/api/groups/" + gid + "/snapshot").json()
        assert [r["id"] for r in snap2["roles"]] == ["developer"]
        assert snap2["group"]["role_cards"] == ["developer"]
        assert (root / ".coco" / "roles" / "developer.yaml").exists()
        assert (root / ".coco" / "roles" / "developer.md").exists()
        assert snap2["roles"][0]["markdown"].startswith("# 开发者")

        role["max_concurrent"] = 3
        role["markdown"] = "# 开发者\n\n- 更新后的职责\n"
        res2 = client.put("/api/roles/developer", json=role)
        assert res2.status_code == 200
        assert res2.json()["max_concurrent"] == 3
        snap3 = client.get("/api/groups/" + gid + "/snapshot").json()
        assert "更新后的职责" in snap3["roles"][0]["markdown"]

        bad = client.put("/api/roles/Bad Id", json={"group_id": gid, "name": "x"})
        assert bad.status_code == 400

        with client.websocket_connect("/ws/groups/" + gid) as ws:
            frame = ws.receive_json()
            assert frame["type"] == "snapshot"
            assert frame["room"]["group"]["id"] == gid
            assert [r["id"] for r in frame["room"]["roles"]] == ["developer"]

            ws.send_json({"type": "user_message", "text": "开始吧"})
            found_hint = False
            for _ in range(6):
                frame2 = ws.receive_json()
                if frame2.get("type") != "snapshot":
                    continue
                if any("还没有配置模型" in m["text"] for m in frame2["room"]["messages"]):
                    found_hint = True
                    break
            assert found_hint
