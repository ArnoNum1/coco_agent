"""Built-in domain tools executed inside the workspace root.

Side-effect tools (write / edit / run_tests) are gated by the role card permission mode.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coco.core.winproc import hidden_process_kwargs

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


def _pytest_command() -> list[str] | None:
    if not getattr(sys, "frozen", False):
        return [sys.executable, "-m", "pytest", "-q"]
    env = os.environ.get("COCO_PYTHON", "").strip()
    if env:
        return [env, "-m", "pytest", "-q"]
    for name in ("python", "python3"):
        found = shutil.which(name)
        if found:
            return [found, "-m", "pytest", "-q"]
    if sys.platform.startswith("win"):
        launcher = shutil.which("py")
        if launcher:
            return [launcher, "-3", "-m", "pytest", "-q"]
    return None


def _run_tests(root: Path, args: dict[str, Any]) -> str:
    del args
    command = _pytest_command()
    if command is None:
        return "当前桌面 exe 找不到可用的 Python 解释器，无法运行 pytest；请安装 Python 或设置 COCO_PYTHON。"
    try:
        proc = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            check=False,
            **hidden_process_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return "run_tests 超时（90s）"
    except Exception as exc:  # noqa: BLE001
        return f"run_tests 失败：{exc}"
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return f"exit={proc.returncode}\n{out[-4000:]}"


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
        description="在工作区运行 pytest 测试。",
        parameters={"type": "object", "properties": {}},
        needs_approval=True,
        run=_run_tests,
        timeout_ms=90_000,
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
