from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from coco.appconfig import ModelRegistry
from coco.server import app as app_module
from coco.server.app import create_app
from coco.workspace import init_workspace


def _models(tmp_path: Path) -> ModelRegistry:
    return ModelRegistry(tmp_path / "coco-home", project_root=tmp_path)


def test_models_catalog_discover_credentials_and_revision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    async def fake_discover(base_url: str, api_key: str = "", *, protocol: str = "openai-completions", timeout: float = 10.0) -> dict[str, Any]:
        calls.append({"base_url": base_url, "api_key": api_key, "protocol": protocol, "timeout": timeout})
        return {
            "ok": True,
            "status": 200,
            "models": ["m-one"],
            "meta": {"m-one": {"context_window": 128000}},
            "candidates": [{"id": "m-one", "context_window": 128000, "input_modalities": ["text", "image"]}],
            "protocol": protocol,
            "error": "",
        }

    monkeypatch.setattr(app_module, "discover_models", fake_discover)
    monkeypatch.setenv("GW_API_KEY", "sk-env-secret-1234")
    models = _models(tmp_path)
    with TestClient(create_app(demo=True, models=models)) as client:
        catalog = client.get("/api/settings/models/catalog").json()
        assert any(p["id"] == "anthropic" for p in catalog["providers"])
        assert {p["id"] for p in catalog["protocols"]} == {
            "openai-completions",
            "openai-responses",
            "anthropic-messages",
            "google-generative-ai",
        }

        payload = {
            "name": "Example",
            "protocol": "openai-responses",
            "base_url": "https://example.test/v1",
            "api_key": "sk-first-secret-4321",
            "retry_policy": {
                "mode": "normal",
                "max_retries": 3,
                "retry_codes": ["SERVER", "RATE_LIMIT"],
                "initial_delay_ms": 100,
                "max_delay_ms": 1000,
                "jitter_ratio": 0.2,
            },
            "models": [
                {
                    "id": "m-one",
                    "display_name": "M One",
                    "context_window": 128000,
                    "max_output_tokens": 4096,
                    "input_modalities": ["text", "image"],
                    "reasoning_efforts": {"off": "", "high": "high"},
                    "enabled": True,
                }
            ],
            "revision": 0,
        }
        res = client.put("/api/settings/providers/example", json=payload)
        assert res.status_code == 200, res.text
        data = res.json()
        provider = data["providers"][0]
        assert data["revision"] == 1
        assert provider["protocol"] == "openai-responses"
        assert provider["api_key_env"] == "EXAMPLE_API_KEY"
        assert provider["key_source"] == "storage"
        assert provider["models"][0]["input_modalities"] == ["text", "image"]
        assert provider["models"][0]["reasoning_efforts"] == {"off": "", "high": "high"}
        assert provider["retry_policy"]["max_retries"] == 3
        assert "sk-first-secret-4321" not in res.text

        stale = dict(payload)
        stale["name"] = "Stale"
        stale["api_key"] = None
        stale["revision"] = 0
        stale_res = client.put("/api/settings/providers/example", json=stale)
        assert stale_res.status_code == 409

        discover = client.post(
            "/api/settings/discover",
            json={"provider_id": "example", "base_url": "https://example.test/v1", "protocol": "openai-responses"},
        )
        assert discover.status_code == 200
        assert discover.json()["candidates"][0]["context_window"] == 128000
        assert calls[-1]["api_key"] == "sk-first-secret-4321"
        assert calls[-1]["protocol"] == "openai-responses"

        draft = client.post(
            "/api/settings/discover",
            json={"base_url": "https://draft.test/v1", "api_key": "sk-draft", "protocol": "anthropic-messages"},
        )
        assert draft.status_code == 200
        assert calls[-1]["base_url"] == "https://draft.test/v1" and calls[-1]["api_key"] == "sk-draft"
        assert calls[-1]["protocol"] == "anthropic-messages"
        assert client.post("/api/settings/discover", json={}).status_code == 400

        creds = client.get("/api/settings/credentials?refs=EXAMPLE_API_KEY,GW_API_KEY").json()
        assert creds["EXAMPLE_API_KEY"]["source"] == "storage"
        assert creds["EXAMPLE_API_KEY"]["configured"] is True
        assert "masked" in creds["EXAMPLE_API_KEY"]
        assert "sk-first-secret-4321" not in str(creds)
        assert creds["GW_API_KEY"]["configured"] is True and "masked" not in creds["GW_API_KEY"]
        assert client.get("/api/settings/credentials?refs=bad-ref").status_code == 400

        # Env fallback: create provider without stored key using derived env ref.
        env_res = client.put(
            "/api/settings/providers/gw",
            json={
                "name": "Env GW",
                "base_url": "https://gw.test/v1",
                "models": [{"id": "m-env", "context_window": 32000}],
                "revision": data["revision"],
            },
        )
        assert env_res.status_code == 200, env_res.text
        env_provider = next(p for p in env_res.json()["providers"] if p["id"] == "gw")
        assert env_provider["key_source"] == "env" and env_provider["has_key"] is True

        # Clearing stored key restores environment/fallback status.
        clear_payload = {
            "name": "Example",
            "protocol": "openai-responses",
            "base_url": "https://example.test/v1",
            "clear_api_key": True,
            "models": payload["models"],
            "revision": env_res.json()["revision"],
        }
        cleared = client.put("/api/settings/providers/example", json=clear_payload)
        assert cleared.status_code == 200, cleared.text
        example = next(p for p in cleared.json()["providers"] if p["id"] == "example")
        assert example["has_key"] is False and example["key_source"] == "none"
        assert example["api_key_hint"] == ""

        doc = client.get("/api/settings/document").json()
        assert doc["models_file"].endswith("models.yaml")
        assert doc["credentials_file"].endswith(".credentials.yaml")

        aux = client.put(
            "/api/settings/auxiliary/compaction",
            json={"model": "m-one", "provider": "example", "revision": cleared.json()["revision"]},
        )
        assert aux.status_code == 200, aux.text
        assert aux.json()["auxiliary"]["compaction"]["model"] == "m-one"
        stale_aux = client.put(
            "/api/settings/auxiliary/compaction",
            json={"model": "automatic", "revision": cleared.json()["revision"]},
        )
        assert stale_aux.status_code == 409


def test_group_settings_extended_and_ws_plan_permission(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    init_workspace(root, name="Proj")
    models = _models(tmp_path)
    with TestClient(create_app(workspace_root=root, models=models, debounce=0.01)) as client:
        res = client.put(
            "/api/groups/default/settings",
            json={
                "goal": "新目标",
                "coco_reasoning_effort": "high",
                "approval_policy": "never",
                "sandbox_mode": "read-only",
                "team_enabled": False,
                "todo_reminder_steps": 5,
            },
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["coco_reasoning_effort"] == "high"
        assert data["approval_policy"] == "never"
        assert data["sandbox_mode"] == "read-only"
        assert data["team_enabled"] is False
        assert data["todo_reminder_steps"] == 5
        assert client.put("/api/groups/default/settings", json={"approval_policy": "nope"}).status_code == 400
        assert client.put("/api/groups/default/settings", json={"todo_reminder_steps": 0}).status_code == 400
        snap = client.get("/api/groups/default/snapshot").json()
        assert snap["group"]["team_enabled"] is False
        assert snap["team_enabled"] is False

        with client.websocket_connect("/ws/groups/default") as ws:
            first = ws.receive_json()
            assert first["type"] == "snapshot"
            ws.send_json({"type": "set_plan_mode", "active": True, "reason": "test"})
            frame = ws.receive_json()
            assert frame["room"]["plan_mode"] is True
            ws.send_json({"type": "set_permission_preset", "preset": "danger-full-access"})
            frame2 = ws.receive_json()
            assert frame2["room"]["permission_preset"] == "danger-full-access"
            assert frame2["room"]["group"]["approval_policy"] == "never"
            ws.send_json({"type": "set_approval_policy", "policy": "ask"})
            frame3 = ws.receive_json()
            assert frame3["room"]["approval_policy"] == "ask"
            ws.send_json({"type": "set_approval_policy", "policy": "bad"})
            err = ws.receive_json()
            assert err["type"] == "error"
