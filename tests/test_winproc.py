from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from coco.core import domaintools, winproc, worktree
from coco.core.supervisor import SupervisorEngine


def _completed(stdout: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")


def test_hidden_process_kwargs_only_on_windows(monkeypatch) -> None:
    monkeypatch.setattr(winproc.sys, "platform", "win32")
    monkeypatch.setattr(winproc.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    assert winproc.hidden_process_kwargs() == {"creationflags": 0x08000000}
    monkeypatch.setattr(winproc.sys, "platform", "linux")
    assert winproc.hidden_process_kwargs() == {}


def test_subprocess_calls_pass_hidden_flags_on_windows(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(winproc.sys, "platform", "win32")
    monkeypatch.setattr(winproc.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    captured: list[dict[str, Any]] = []

    def fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        del args
        captured.append(dict(kwargs))
        return _completed(stdout=" M file.py\n")

    monkeypatch.setattr(domaintools.subprocess, "run", fake_run)
    monkeypatch.setattr(worktree.subprocess, "run", fake_run)
    monkeypatch.setattr("coco.core.supervisor.subprocess.run", fake_run)
    domaintools._git(tmp_path, ["status"])
    worktree._run_git(tmp_path, ["status"])
    SupervisorEngine._git_status_files(tmp_path)
    assert len(captured) == 3
    assert all(kwargs.get("creationflags") == 0x08000000 for kwargs in captured)


def test_pytest_command_resolves_real_python_in_frozen_mode(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert domaintools._pytest_command() == [sys.executable, "-m", "pytest", "-q"]

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("COCO_PYTHON", str(tmp_path / "python.exe"))
    assert domaintools._pytest_command() == [str(tmp_path / "python.exe"), "-m", "pytest", "-q"]

    monkeypatch.delenv("COCO_PYTHON", raising=False)
    monkeypatch.setattr(domaintools.shutil, "which", lambda name: "C:/Python311/python.exe" if name == "python" else None)
    assert domaintools._pytest_command() == ["C:/Python311/python.exe", "-m", "pytest", "-q"]

    monkeypatch.setattr(domaintools.shutil, "which", lambda name: None)
    monkeypatch.setattr(domaintools.sys, "platform", "linux")
    assert domaintools._pytest_command() is None
    called = {"run": False}

    def fail_run(*args: Any, **kwargs: Any) -> Any:
        del args, kwargs
        called["run"] = True
        raise AssertionError("should not spawn pytest without an interpreter")

    monkeypatch.setattr(domaintools.subprocess, "run", fail_run)
    out = domaintools._run_tests(tmp_path, {})
    assert called["run"] is False
    assert "找不到可用的 Python 解释器" in out


def test_run_tests_hides_window_and_uses_resolved_command(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(winproc.sys, "platform", "win32")
    monkeypatch.setattr(winproc.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("COCO_PYTHON", "C:/Python311/python.exe")
    captured: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return _completed(stdout="3 passed")

    monkeypatch.setattr(domaintools.subprocess, "run", fake_run)
    out = domaintools._run_tests(tmp_path, {})
    assert captured["cmd"] == ["C:/Python311/python.exe", "-m", "pytest", "-q"]
    assert captured["kwargs"].get("creationflags") == 0x08000000
    assert "3 passed" in out
