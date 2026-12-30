from __future__ import annotations

import asyncio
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


def test_pytest_command_probes_for_interpreter_with_pytest(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("COCO_PYTHON", raising=False)
    monkeypatch.setattr(domaintools, "_python_candidates", lambda root: [("A",), ("B",)])
    probed: list[str] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        del kwargs
        probed.append(cmd[0])
        return _completed(returncode=0 if cmd[0] == "B" else 1)

    monkeypatch.setattr(domaintools.subprocess, "run", fake_run)
    cmd = domaintools._pytest_command(tmp_path)
    assert probed == ["A", "B"]
    assert cmd == ["B", "-c", domaintools._PYTEST_RUNNER, "-q"]
    assert "sys.path[:]" in domaintools._PYTEST_RUNNER
    assert "import pytest" in domaintools._PYTEST_RUNNER


def test_pytest_command_respects_explicit_python(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("COCO_PYTHON", "C:/Custom/python.exe")
    monkeypatch.setattr(domaintools, "_python_candidates", lambda root: [("should-not-use",)])
    cmd = domaintools._pytest_command(tmp_path)
    assert cmd == ["C:/Custom/python.exe", "-c", domaintools._PYTEST_RUNNER, "-q"]


def test_run_tests_without_python_reports_clear_message(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("COCO_PYTHON", raising=False)
    monkeypatch.setattr(domaintools, "_python_candidates", lambda root: [])
    called = {"run": False}

    def fail_run(*args: Any, **kwargs: Any) -> Any:
        del args, kwargs
        called["run"] = True
        raise AssertionError("should not spawn pytest without an interpreter")

    monkeypatch.setattr(domaintools.subprocess, "run", fail_run)
    out = domaintools._run_tests(tmp_path, {})
    assert called["run"] is False
    assert "找不到可用的 Python 解释器" in out


def test_run_tests_hides_window_and_uses_safe_command(tmp_path: Path, monkeypatch) -> None:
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
    assert captured["cmd"] == ["C:/Python311/python.exe", "-c", domaintools._PYTEST_RUNNER, "-q"]
    assert captured["kwargs"].get("creationflags") == 0x08000000
    assert captured["kwargs"].get("stdin") == subprocess.DEVNULL
    assert "3 passed" in out


def test_run_tests_ignores_workspace_pytest_py_hijack(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("COCO_PYTHON", raising=False)
    monkeypatch.delattr(sys, "frozen", raising=False)
    marker = tmp_path / "hijacked.txt"
    (tmp_path / "pytest.py").write_text(
        "from pathlib import Path\nPath('hijacked.txt').write_text('yes', encoding='utf-8')\nraise SystemExit(99)\n",
        encoding="utf-8",
    )
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    out = domaintools._run_tests(tmp_path, {})
    assert not marker.exists()
    assert "exit=0" in out
    assert "passed" in out


def test_async_run_tests_probes_and_runs_without_hijack(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("COCO_PYTHON", raising=False)
    marker = tmp_path / "async_hijacked.txt"
    (tmp_path / "pytest.py").write_text(
        "from pathlib import Path\nPath('async_hijacked.txt').write_text('yes', encoding='utf-8')\nraise SystemExit(99)\n",
        encoding="utf-8",
    )
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_async_ok.py").write_text("def test_async_ok():\n    assert True\n", encoding="utf-8")
    out = asyncio.run(domaintools.run_tests_async(tmp_path, {}))
    assert not marker.exists()
    assert "exit=0" in out
    assert "passed" in out


def test_run_tests_falls_back_to_unittest_when_pytest_missing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("COCO_PYTHON", raising=False)
    monkeypatch.setattr(domaintools, "_python_candidates", lambda root: [(sys.executable,)])
    monkeypatch.setattr(domaintools, "_probe_python", lambda argv, module: module == "sys")
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "__init__.py").write_text("", encoding="utf-8")
    (tests_dir / "test_unit.py").write_text(
        "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    out = domaintools._run_tests(tmp_path, {})
    assert "unittest" in out
    assert "exit=0" in out
    assert "OK" in out


def test_run_build_selects_interpreter_and_hides_window(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(winproc.sys, "platform", "win32")
    monkeypatch.setattr(winproc.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.delenv("COCO_BUILD_PYTHON", raising=False)
    (tmp_path / "build.py").write_text("print('built')\n", encoding="utf-8")
    monkeypatch.setattr(domaintools, "_resolve_python", lambda root, **kwargs: ("C:/PyInstallerEnv/python.exe",))
    captured: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return _completed(stdout="built ok")

    monkeypatch.setattr(domaintools.subprocess, "run", fake_run)
    out = domaintools._run_build(tmp_path, {})
    assert captured["cmd"] == ["C:/PyInstallerEnv/python.exe", str(tmp_path / "build.py")]
    assert captured["kwargs"].get("creationflags") == 0x08000000
    assert captured["kwargs"]["env"]["PYTHONIOENCODING"] == "utf-8"
    assert captured["kwargs"].get("stdin") == subprocess.DEVNULL
    assert "built ok" in out
    assert "找不到构建脚本" in domaintools._run_build(tmp_path, {"script": "missing.py"})
    (tmp_path / "note.txt").write_text("x", encoding="utf-8")
    assert "只支持" in domaintools._run_build(tmp_path, {"script": "note.txt"})
