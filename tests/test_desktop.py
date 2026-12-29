from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

import pytest

from coco import __version__
from coco.desktop import (
    DesktopServer,
    clear_runtime,
    ensure_workspace,
    find_existing_instance,
    pick_port,
    probe_health,
    resolve_workspace,
    run_smoke_test,
    runtime_file,
    write_runtime,
)
from coco.server.app import WEB_DIST


@pytest.fixture(autouse=True)
def _isolate_coco_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COCO_HOME", str(tmp_path / "coco-home"))


def test_pick_port_returns_free_port() -> None:
    port = pick_port()
    assert 1 <= port <= 65535


def test_resolve_workspace_explicit_env_frozen_and_cwd(tmp_path: Path, monkeypatch) -> None:
    explicit = tmp_path / "explicit"
    assert resolve_workspace(explicit) == explicit.resolve()
    monkeypatch.setenv("COCO_WORKSPACE", str(tmp_path / "envws"))
    assert resolve_workspace(None) == (tmp_path / "envws").resolve()
    monkeypatch.delenv("COCO_WORKSPACE")
    monkeypatch.setattr("coco.desktop.is_frozen", lambda: True)
    exe = tmp_path / "app" / "coco-agent.exe"
    monkeypatch.setattr("coco.desktop.sys.executable", str(exe))
    assert resolve_workspace(None) == exe.parent.resolve()
    monkeypatch.setattr("coco.desktop.is_frozen", lambda: False)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    assert resolve_workspace(None) == cwd.resolve()


def test_ensure_workspace_auto_initializes(tmp_path: Path) -> None:
    target = tmp_path / "myproj"
    ws = ensure_workspace(target)
    assert ws == target.resolve()
    assert (ws / ".coco" / "workspace.yaml").exists()
    assert (ws / ".coco" / "groups" / "default.yaml").exists()
    assert ensure_workspace(target) == ws


def test_runtime_file_and_health_probe(tmp_path: Path) -> None:
    ws = ensure_workspace(tmp_path / "ws")
    assert find_existing_instance(ws) is None
    assert probe_health("http://127.0.0.1:1", timeout=0.3) is False
    write_runtime(ws, "http://127.0.0.1:1", 1)
    assert runtime_file(ws).exists()
    assert find_existing_instance(ws) is None
    data = json.loads(runtime_file(ws).read_text(encoding="utf-8"))
    assert data["pid"] == os.getpid()
    assert data["version"] == __version__
    clear_runtime(ws)
    assert not runtime_file(ws).exists()


def test_clear_runtime_keeps_other_pid(tmp_path: Path) -> None:
    ws = ensure_workspace(tmp_path / "ws")
    write_runtime(ws, "http://127.0.0.1:1", 1)
    data = json.loads(runtime_file(ws).read_text(encoding="utf-8"))
    data["pid"] = 999999
    runtime_file(ws).write_text(json.dumps(data), encoding="utf-8")
    clear_runtime(ws)
    assert runtime_file(ws).exists()


def test_desktop_server_start_reuse_and_stop(tmp_path: Path) -> None:
    ws = ensure_workspace(tmp_path / "ws")
    server = DesktopServer(ws)
    url = server.start(timeout=20)
    try:
        assert probe_health(url)
        assert find_existing_instance(ws) is None
        write_runtime(ws, url, server.port)
        assert find_existing_instance(ws) == url
        with urllib.request.urlopen(url + "/api/workspace", timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        assert data["demo"] is False
        assert data["groups"][0]["id"] == "default"
    finally:
        server.stop()
        clear_runtime(ws)
    assert probe_health(url, timeout=0.3) is False


def test_run_smoke_test(tmp_path: Path) -> None:
    ws = tmp_path / "smoke-ws"
    out = tmp_path / "smoke.json"
    result = run_smoke_test(ws, out)
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["ok"] == result["ok"]
    assert result["health"] is True
    assert result["initialized"] is True
    assert result["frozen"] is False
    assert Path(result["workspace"]) == ws.resolve()
    assert written["version"] == __version__
    if (WEB_DIST / "index.html").exists():
        assert result["index_ok"] is True
        assert result["asset_ok"] is True
        assert result["ok"] is True
        assert written["index_bytes"] > 0
    else:
        assert result["ok"] is False
