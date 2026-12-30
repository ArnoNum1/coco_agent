"""Built-in domain tools executed inside the workspace root.

Side-effect tools (write / edit / run_tests / run_build) are gated by the role card permission mode.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coco.core.winproc import hidden_process_kwargs, run_command_async

SKIP_DIRS = {
    ".git",
    ".coco",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".idea",
    ".vscode",
}

BUILD_SCRIPT_NAMES = ("build.py", "build.bat", "build.cmd")
BUILD_SUFFIXES = {".py", ".bat", ".cmd"}
PROBE_TIMEOUT = 8.0
RUN_TESTS_TIMEOUT = 90
RUN_BUILD_TIMEOUT = 240

# Run pytest/unittest through "-c" after removing the current directory from
# sys.path, so a workspace file named pytest.py cannot hijack the module lookup.
_PATH_GUARD = (
    "import os, sys; "
    "cwd = os.path.normcase(os.path.abspath(os.getcwd())); "
    "sys.path[:] = [p for p in sys.path if p not in ('', '.') and os.path.normcase(os.path.abspath(p)) != cwd]; "
)
_PYTEST_RUNNER = _PATH_GUARD + "import pytest; raise SystemExit(pytest.main(sys.argv[1:]))"
_UNITTEST_RUNNER = (
    _PATH_GUARD
    + "import unittest; "
    "start = 'tests' if os.path.isdir('tests') else '.'; "
    "suite = unittest.TestLoader().discover(start, top_level_dir='.'); "
    "res = unittest.TextTestRunner(verbosity=1).run(suite); "
    "raise SystemExit(0 if res.wasSuccessful() and res.testsRun > 0 else (5 if res.wasSuccessful() else 1))"
)


@dataclass(frozen=True)
class DomainTool:
    name: str
    description: str
    parameters: dict[str, Any]
    needs_approval: bool
    run: Callable[[Path, dict[str, Any]], str]
    timeout_ms: int = 30_000


def _safe_path(root: Path, rel: str) -> Path:
    rel = (rel or ".").strip()
    path = (root / rel).resolve()
    if path != root and not path.is_relative_to(root):
        raise ValueError(f"路径超出工作区：{rel}")
    return path


def _read(root: Path, args: dict[str, Any]) -> str:
    path = _safe_path(root, str(args.get("path", "")))
    if not path.exists() or path.is_dir():
        return f"无法读取：{args.get('path')} 不存在或不是文件"
    text = path.read_text(encoding="utf-8", errors="replace")
    if len(text) > 12000:
        text = text[:12000] + "\n…（已截断）"
    return text or "（空文件）"


def _write(root: Path, args: dict[str, Any]) -> str:
    path = _safe_path(root, str(args.get("path", "")))
    if path == root:
        return "无法写入：缺少文件路径"
    content = str(args.get("content", ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return f"已写入 {path.relative_to(root).as_posix()}（{len(content)} 字符）"


def _edit(root: Path, args: dict[str, Any]) -> str:
    path = _safe_path(root, str(args.get("path", "")))
    if not path.exists() or path.is_dir():
        return f"无法编辑：{args.get('path')} 不存在"
    old = str(args.get("old", ""))
    new = str(args.get("new", ""))
    if not old:
        return "无法编辑：old 不能为空"
    text = path.read_text(encoding="utf-8", errors="replace")
    if old not in text:
        return "编辑失败：文件里找不到要替换的内容"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return f"已编辑 {path.relative_to(root).as_posix()}"


def _grep(root: Path, args: dict[str, Any]) -> str:
    pattern = str(args.get("pattern", ""))
    if not pattern:
        return "grep 需要 pattern"
    base = _safe_path(root, str(args.get("path", ".")))
    try:
        regex = re.compile(pattern, re.IGNORECASE)
    except re.error:
        regex = re.compile(re.escape(pattern), re.IGNORECASE)
    hits: list[str] = []
    for path in base.rglob("*") if base.is_dir() else [base]:
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file() or path.stat().st_size > 300_000:
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for lineno, line in enumerate(lines, 1):
            if regex.search(line):
                rel = path.relative_to(root).as_posix()
                hits.append(f"{rel}:{lineno}: {line.strip()[:160]}")
                if len(hits) >= 40:
                    return "\n".join(hits) + "\n…（更多命中已截断）"
    return "\n".join(hits) if hits else "（未找到匹配）"


def _git(root: Path, argv: list[str], timeout: float = 20.0) -> str:
    try:
        proc = subprocess.run(
            ["git", *argv],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            **hidden_process_kwargs(),
        )
    except Exception as exc:  # noqa: BLE001
        return f"git 执行失败：{exc}"
    out = (proc.stdout or "") + (proc.stderr or "")
    return out.strip()[:4000] or "（无输出）"


def _git_diff(root: Path, args: dict[str, Any]) -> str:
    del args
    status = _git(root, ["status", "--short"])
    diff = _git(root, ["diff", "--stat"])
    return "status:\n" + status + "\n\ndiff --stat:\n" + diff


def _git_log(root: Path, args: dict[str, Any]) -> str:
    n = max(1, min(int(args.get("n") or 5), 20))
    return _git(root, ["log", "--oneline", "-n", str(n)])


def _candidate_key(argv: tuple[str, ...]) -> str:
    first = argv[0]
    if os.path.exists(first) or os.path.isabs(first):
        key = os.path.normcase(os.path.abspath(first))
    else:
        key = os.path.normcase(first)
    if len(argv) > 1:
        key += " " + " ".join(argv[1:])
    return key


def _python_candidates(root: Path | None) -> list[tuple[str, ...]]:
    out: list[tuple[str, ...]] = []
    seen: set[str] = set()

    def add(argv: list[str] | tuple[str, ...]) -> None:
        if not argv:
            return
        candidate = tuple(argv)
        key = _candidate_key(candidate)
        if key in seen:
            return
        seen.add(key)
        out.append(candidate)

    explicit = os.environ.get("COCO_PYTHON", "").strip()
    if explicit:
        add((explicit,))
    if root is not None:
        for folder in (".venv", "venv"):
            for parts in (("Scripts", "python.exe"), ("bin", "python")):
                candidate = root / folder / Path(*parts)
                if candidate.is_file():
                    add((str(candidate),))
    if not getattr(sys, "frozen", False) and sys.executable:
        add((sys.executable,))
    for name in ("python", "python3", "python3.12", "python3.11", "python3.10"):
        found = shutil.which(name)
        if found:
            add((found,))
    if sys.platform.startswith("win"):
        launcher = shutil.which("py")
        if launcher:
            add((launcher, "-3"))
    return out


def _probe_python(argv: tuple[str, ...], module: str) -> bool:
    try:
        proc = subprocess.run(
            [*argv, "-c", f"import {module}"],
            cwd=tempfile.gettempdir(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT,
            check=False,
            **hidden_process_kwargs(),
        )
    except Exception:  # noqa: BLE001
        return False
    return proc.returncode == 0


def _resolve_python(
    root: Path | None,
    *,
    module: str,
    env_var: str | None = None,
    allow_fallback: bool = False,
) -> tuple[str, ...] | None:
    if env_var:
        explicit = os.environ.get(env_var, "").strip()
        if explicit:
            return (explicit,)
    candidates = _python_candidates(root)
    for candidate in candidates:
        if _probe_python(candidate, module):
            return candidate
    if allow_fallback:
        for candidate in candidates:
            if _probe_python(candidate, "sys"):
                return candidate
    return None


async def _probe_python_async(argv: tuple[str, ...], module: str) -> bool:
    code, _out, timed_out = await run_command_async(
        Path(tempfile.gettempdir()), [*argv, "-c", f"import {module}"], timeout_s=PROBE_TIMEOUT
    )
    return not timed_out and code == 0


async def _resolve_python_async(
    root: Path | None,
    *,
    module: str,
    env_var: str | None = None,
    allow_fallback: bool = False,
) -> tuple[str, ...] | None:
    if env_var:
        explicit = os.environ.get(env_var, "").strip()
        if explicit:
            return (explicit,)
    candidates = _python_candidates(root)
    for candidate in candidates:
        if await _probe_python_async(candidate, module):
            return candidate
    if allow_fallback:
        for candidate in candidates:
            if await _probe_python_async(candidate, "sys"):
                return candidate
    return None


def _pytest_command(root: Path | None = None) -> list[str] | None:
    prefix = _resolve_python(root, module="pytest", env_var="COCO_PYTHON")
    if prefix is None:
        return None
    return [*prefix, "-c", _PYTEST_RUNNER, "-q"]


def _unittest_command(root: Path | None = None) -> list[str] | None:
    prefix = _resolve_python(root, module="sys", env_var="COCO_PYTHON")
    if prefix is None:
        return None
    return [*prefix, "-c", _UNITTEST_RUNNER]


async def _pytest_command_async(root: Path | None = None) -> list[str] | None:
    prefix = await _resolve_python_async(root, module="pytest", env_var="COCO_PYTHON")
    if prefix is None:
        return None
    return [*prefix, "-c", _PYTEST_RUNNER, "-q"]


async def _unittest_command_async(root: Path | None = None) -> list[str] | None:
    prefix = await _resolve_python_async(root, module="sys", env_var="COCO_PYTHON")
    if prefix is None:
        return None
    return [*prefix, "-c", _UNITTEST_RUNNER]


def _has_unittest_candidates(root: Path) -> bool:
    tests_dir = root / "tests"
    if tests_dir.is_dir() and any(p.is_file() for p in tests_dir.rglob("test*.py")):
        return True
    return any(p.is_file() for p in root.glob("test*.py"))


def _tests_command(root: Path | None) -> tuple[list[str] | None, str]:
    pytest_cmd = _pytest_command(root)
    if pytest_cmd is not None:
        return pytest_cmd, "pytest"
    if root is not None and _has_unittest_candidates(root):
        unittest_cmd = _unittest_command(root)
        if unittest_cmd is not None:
            return unittest_cmd, "unittest"
    return None, ""


async def _tests_command_async(root: Path | None) -> tuple[list[str] | None, str]:
    pytest_cmd = await _pytest_command_async(root)
    if pytest_cmd is not None:
        return pytest_cmd, "pytest"
    if root is not None and _has_unittest_candidates(root):
        unittest_cmd = await _unittest_command_async(root)
        if unittest_cmd is not None:
            return unittest_cmd, "unittest"
    return None, ""


def _no_test_interpreter_message(root: Path | None) -> str:
    candidates = _python_candidates(root)
    if not candidates:
        return "找不到可用的 Python 解释器，无法运行测试；请安装 Python 或设置 COCO_PYTHON。"
    return (
        "找不到安装了 pytest 的 Python 解释器，也没有找到 unittest 测试；"
        "请在工作区 .venv 里安装 pytest，或设置 COCO_PYTHON 指向带 pytest 的 Python。"
    )


def _run_tests(root: Path, args: dict[str, Any]) -> str:
    del args
    command, runner = _tests_command(root)
    if command is None:
        return _no_test_interpreter_message(root)
    try:
        proc = subprocess.run(
            command,
            cwd=root,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=RUN_TESTS_TIMEOUT,
            check=False,
            **hidden_process_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return f"run_tests 超时（{RUN_TESTS_TIMEOUT}s）"
    except Exception as exc:  # noqa: BLE001
        return f"run_tests 失败：{exc}"
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    prefix = "（没有找到带 pytest 的解释器，已改用 unittest）\n" if runner == "unittest" else ""
    return f"{prefix}exit={proc.returncode}\n{out[-4000:]}"


def _build_env(prefix: tuple[str, ...] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if prefix:
        exe = Path(prefix[0])
        if exe.is_file():
            extra = [str(exe.parent)]
            if sys.platform.startswith("win"):
                if exe.parent.name.lower() != "scripts":
                    extra.append(str(exe.parent / "Scripts"))
            elif exe.parent.name != "bin":
                extra.append(str(exe.parent / "bin"))
            path_key = next((key for key in env if key.upper() == "PATH"), "PATH")
            old = env.get(path_key) or ""
            env[path_key] = os.pathsep.join(extra + ([old] if old else []))
    return env


def _select_build_script(root: Path, args: dict[str, Any]) -> tuple[Path | None, str]:
    requested = str(args.get("script") or "").strip()
    if requested:
        try:
            script = _safe_path(root, requested)
        except ValueError as exc:
            return None, str(exc)
        if not script.is_file():
            return None, f"找不到构建脚本：{requested}"
        if script.suffix.lower() not in BUILD_SUFFIXES:
            return None, "run_build 只支持运行工作区内的 .py / .bat / .cmd 构建脚本。"
        return script, ""
    script = next((root / name for name in BUILD_SCRIPT_NAMES if (root / name).is_file()), None)
    if script is None:
        return None, "工作区里没有找到构建脚本（默认查找 build.py、build.bat、build.cmd，也可以用 script 指定）。"
    return script, ""


def _build_command_for(
    script: Path, prefix: tuple[str, ...] | None
) -> tuple[list[str] | None, dict[str, str] | None, str]:
    if script.suffix.lower() == ".py":
        if prefix is None:
            return None, None, "找不到可用的 Python 解释器，无法运行构建脚本；请安装 Python 或设置 COCO_BUILD_PYTHON。"
        return [*prefix, str(script)], _build_env(prefix), ""
    if not sys.platform.startswith("win"):
        return None, None, "当前系统不能直接运行 .bat/.cmd 构建脚本；请改用 build.py。"
    comspec = os.environ.get("ComSpec") or "cmd.exe"
    return [comspec, "/d", "/c", str(script)], _build_env(prefix), ""


def _prepare_build(root: Path, args: dict[str, Any]) -> tuple[list[str] | None, dict[str, str] | None, str]:
    script, error = _select_build_script(root, args)
    if script is None:
        return None, None, error
    prefix = _resolve_python(root, module="PyInstaller", env_var="COCO_BUILD_PYTHON", allow_fallback=True)
    return _build_command_for(script, prefix)


async def _prepare_build_async(
    root: Path, args: dict[str, Any]
) -> tuple[list[str] | None, dict[str, str] | None, str]:
    script, error = _select_build_script(root, args)
    if script is None:
        return None, None, error
    prefix = await _resolve_python_async(
        root, module="PyInstaller", env_var="COCO_BUILD_PYTHON", allow_fallback=True
    )
    return _build_command_for(script, prefix)


def _run_build(root: Path, args: dict[str, Any]) -> str:
    command, env, error = _prepare_build(root, args)
    if error or command is None:
        return error or "无法准备构建命令。"
    try:
        proc = subprocess.run(
            command,
            cwd=root,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=RUN_BUILD_TIMEOUT,
            check=False,
            env=env,
            **hidden_process_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return f"run_build 超时（{RUN_BUILD_TIMEOUT}s）"
    except Exception as exc:  # noqa: BLE001
        return f"run_build 失败：{exc}"
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return f"exit={proc.returncode}\n{out[-4000:]}"


async def run_tests_async(root: Path, args: dict[str, Any]) -> str:
    del args
    command, runner = await _tests_command_async(root)
    if command is None:
        return _no_test_interpreter_message(root)
    code, out, timed_out = await run_command_async(root, command, timeout_s=RUN_TESTS_TIMEOUT)
    if timed_out:
        return f"run_tests 超时（{RUN_TESTS_TIMEOUT}s）"
    if code is None:
        return f"run_tests 失败：{out}"
    prefix = "（没有找到带 pytest 的解释器，已改用 unittest）\n" if runner == "unittest" else ""
    return f"{prefix}exit={code}\n{out[-4000:]}"


async def run_build_async(root: Path, args: dict[str, Any]) -> str:
    command, env, error = await _prepare_build_async(root, args)
    if error or command is None:
        return error or "无法准备构建命令。"
    code, out, timed_out = await run_command_async(root, command, timeout_s=RUN_BUILD_TIMEOUT, env=env)
    if timed_out:
        return f"run_build 超时（{RUN_BUILD_TIMEOUT}s）"
    if code is None:
        return f"run_build 失败：{out}"
    return f"exit={code}\n{out[-4000:]}"


async def _git_async(root: Path, argv: list[str], timeout: float = 20.0) -> str:
    code, out, timed_out = await run_command_async(root, ["git", *argv], timeout_s=timeout)
    if timed_out:
        return "git 执行失败：超时"
    if code is None:
        return f"git 执行失败：{out}"
    return out.strip()[:4000] or "（无输出）"


async def _git_diff_async(root: Path, args: dict[str, Any]) -> str:
    del args
    status = await _git_async(root, ["status", "--short"])
    diff = await _git_async(root, ["diff", "--stat"])
    return "status:\n" + status + "\n\ndiff --stat:\n" + diff


async def _git_log_async(root: Path, args: dict[str, Any]) -> str:
    n = max(1, min(int(args.get("n") or 5), 20))
    return await _git_async(root, ["log", "--oneline", "-n", str(n)])


ASYNC_DOMAIN_TOOL_RUNNERS: dict[str, Callable[[Path, dict[str, Any]], Any]] = {
    "run_tests": run_tests_async,
    "run_build": run_build_async,
    "git_diff": _git_diff_async,
    "git_log": _git_log_async,
}


DOMAIN_TOOLS: dict[str, DomainTool] = {
    "read": DomainTool(
        name="read",
        description="读取工作区内的文件内容。",
        parameters={
            "type": "object",
            "properties": {"path": {"type": "string", "description": "相对工作区的文件路径"}},
            "required": ["path"],
        },
        needs_approval=False,
        run=_read,
    ),
    "write": DomainTool(
        name="write",
        description="在工作区内新建或覆盖写入一个文件。",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["path", "content"],
        },
        needs_approval=True,
        run=_write,
    ),
    "edit": DomainTool(
        name="edit",
        description="把工作区文件里的一段文本替换成新文本（只替换第一次出现）。",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old": {"type": "string"},
                "new": {"type": "string"},
            },
            "required": ["path", "old", "new"],
        },
        needs_approval=True,
        run=_edit,
    ),
    "grep": DomainTool(
        name="grep",
        description="按关键词或正则搜索工作区里的文件内容。",
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "path": {"type": "string", "description": "可选，限定目录或文件"},
            },
            "required": ["pattern"],
        },
        needs_approval=False,
        run=_grep,
    ),
    "git_diff": DomainTool(
        name="git_diff",
        description="查看当前工作区的 git diff 统计。",
        parameters={"type": "object", "properties": {}},
        needs_approval=False,
        run=_git_diff,
    ),
    "git_log": DomainTool(
        name="git_log",
        description="查看最近的 git 提交记录。",
        parameters={"type": "object", "properties": {"n": {"type": "integer"}}},
        needs_approval=False,
        run=_git_log,
    ),
    "run_tests": DomainTool(
        name="run_tests",
        description="在工作区运行 pytest 测试（自动选择安装了 pytest 的 Python 解释器；没有 pytest 时尝试用 unittest 跑 tests 目录）。",
        parameters={"type": "object", "properties": {}},
        needs_approval=True,
        run=_run_tests,
        timeout_ms=RUN_TESTS_TIMEOUT * 1000,
    ),
    "run_build": DomainTool(
        name="run_build",
        description="运行工作区里的构建/打包脚本（默认依次查找 build.py、build.bat、build.cmd，也可用 script 指定 .py/.bat/.cmd）。只运行构建脚本，不接受任意命令；不要用假 pytest.py 等方式绕过工具限制。",
        parameters={
            "type": "object",
            "properties": {
                "script": {
                    "type": "string",
                    "description": "可选：相对工作区的构建脚本路径（.py/.bat/.cmd）；不填则自动查找 build.py / build.bat / build.cmd",
                }
            },
        },
        needs_approval=True,
        run=_run_build,
        timeout_ms=RUN_BUILD_TIMEOUT * 1000,
    ),
}


def domain_tool_specs(tool_names: list[str]) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for name in tool_names:
        tool = DOMAIN_TOOLS.get(name)
        if tool is None:
            continue
        specs.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                },
            }
        )
    return specs
