"""Per-instance git worktree isolation for domain tools.

When the workspace is the root of a git repository, every spawned instance gets
its own worktree and branch under .coco/worktrees/<group>/<instance> so
parallel instances never overwrite each other's files. Worktrees with changes
are kept for review/merge; clean worktrees are removed when the instance
finishes. Non-git workspaces silently fall back to the workspace root.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from coco.core.winproc import hidden_process_kwargs


@dataclass(frozen=True)
class WorktreeInfo:
    path: Path
    branch: str
    rel_path: str


def _run_git(cwd: Path, argv: list[str], timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *argv],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        **hidden_process_kwargs(),
    )


def _same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def is_git_workspace(root: Path) -> bool:
    """True when root is the top level of a git working tree."""
    try:
        proc = _run_git(root, ["rev-parse", "--show-toplevel"])
    except (OSError, subprocess.SubprocessError):
        return False
    if proc.returncode != 0:
        return False
    top = (proc.stdout or "").strip()
    if not top:
        return False
    try:
        return _same_path(Path(top), root)
    except OSError:
        return False


def has_head_commit(root: Path) -> bool:
    try:
        proc = _run_git(root, ["rev-parse", "--verify", "HEAD"])
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def create_worktree(
    root: Path,
    group_id: str,
    instance_id: str,
    role_id: str,
) -> tuple[WorktreeInfo | None, str]:
    """Create an isolated worktree + branch for one instance.

    Returns (None, "") when the workspace is not a git repository (silent
    fallback). Returns (None, error) when it is a git repo but the worktree
    could not be created (e.g. no commits yet).
    """
    root = root.resolve()
    if not is_git_workspace(root):
        return None, ""
    if not has_head_commit(root):
        return None, "仓库还没有任何提交，无法创建 worktree"
    path = root / ".coco" / "worktrees" / group_id / instance_id
    branch = "coco/" + role_id + "-" + instance_id
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        proc = _run_git(root, ["worktree", "add", "-b", branch, str(path), "HEAD"])
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)[:200]
    if proc.returncode != 0:
        error = ((proc.stderr or "") + (proc.stdout or "")).strip() or "git worktree add 失败"
        return None, error[:200]
    rel = path.relative_to(root).as_posix()
    return WorktreeInfo(path=path, branch=branch, rel_path=rel), ""


def worktree_has_changes(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        proc = _run_git(path, ["status", "--porcelain"])
    except (OSError, subprocess.SubprocessError):
        return False
    if proc.returncode != 0:
        return False
    return bool((proc.stdout or "").strip())


def remove_worktree(root: Path, path: Path, branch: str = "") -> str:
    """Remove a worktree and delete its branch; returns an error string or ''."""
    root = root.resolve()
    if path.exists():
        try:
            proc = _run_git(root, ["worktree", "remove", "--force", str(path)])
        except (OSError, subprocess.SubprocessError) as exc:
            return str(exc)[:200]
        if proc.returncode != 0:
            error = ((proc.stderr or "") + (proc.stdout or "")).strip()[:200] or "git worktree remove 失败"
            if path.exists():
                return error
    try:
        _run_git(root, ["worktree", "prune"])
    except (OSError, subprocess.SubprocessError):
        pass
    if branch:
        try:
            _run_git(root, ["branch", "-D", branch])
        except (OSError, subprocess.SubprocessError):
            pass
    return ""
