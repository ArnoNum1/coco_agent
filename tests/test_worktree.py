from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from coco.appconfig import ModelRegistry
from coco.core.config import RoleCard
from coco.core.engine import RoomEngine
from coco.core.store import WorkspaceStore
from coco.core.worktree import (
    create_worktree,
    create_worktree_async,
    is_git_workspace,
    is_git_workspace_async,
    remove_worktree,
    remove_worktree_async,
    worktree_has_changes,
    worktree_has_changes_async,
)
from coco.workspace import init_workspace

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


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


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Tester")
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    _git(root, "add", "README.md")
    _git(root, "commit", "-q", "-m", "init")
    return root


def test_non_git_workspace_falls_back(tmp_path: Path) -> None:
    root = tmp_path / "plain"
    root.mkdir()
    assert is_git_workspace(root) is False
    info, error = create_worktree(root, "default", "inst-12345678", "developer")
    assert info is None
    assert error == ""


def test_worktree_lifecycle_isolates_changes(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    assert is_git_workspace(root) is True
    info, error = create_worktree(root, "default", "inst-abcdef12", "developer")
    assert error == ""
    assert info is not None
    assert info.branch == "coco/developer-inst-abcdef12"
    assert info.path.is_dir()
    assert info.rel_path == ".coco/worktrees/default/inst-abcdef12"
    assert (info.path / "README.md").read_text(encoding="utf-8") == "hello\n"
    assert worktree_has_changes(info.path) is False

    (info.path / "notes.txt").write_text("from worktree\n", encoding="utf-8")
    assert worktree_has_changes(info.path) is True
    assert not (root / "notes.txt").exists()

    branches = _git(root, "branch", "--list").stdout
    assert info.branch in branches

    assert remove_worktree(root, info.path, info.branch) == ""
    assert not info.path.exists()
    assert info.branch not in _git(root, "branch", "--list").stdout
    assert (root / "README.md").read_text(encoding="utf-8") == "hello\n"


def test_async_worktree_lifecycle_isolates_changes(tmp_path: Path) -> None:
    root = _repo(tmp_path)

    async def scenario() -> None:
        assert await is_git_workspace_async(root) is True
        info, error = await create_worktree_async(root, "default", "inst-async1", "developer")
        assert error == ""
        assert info is not None
        assert (info.path / "README.md").read_text(encoding="utf-8") == "hello\n"
        assert await worktree_has_changes_async(info.path) is False
        (info.path / "notes.txt").write_text("from async worktree\n", encoding="utf-8")
        assert await worktree_has_changes_async(info.path) is True
        assert not (root / "notes.txt").exists()
        assert await remove_worktree_async(root, info.path, info.branch) == ""
        assert not info.path.exists()
        assert info.branch not in _git(root, "branch", "--list").stdout

    asyncio.run(scenario())


def test_git_repo_without_commit_reports_error(tmp_path: Path) -> None:
    root = tmp_path / "empty-repo"
    root.mkdir()
    _git(root, "init", "-q")
    assert is_git_workspace(root) is True
    info, error = create_worktree(root, "default", "inst-12345678", "developer")
    assert info is None
    assert "提交" in error


def test_engine_worktree_isolation_cleanup_and_reuse(tmp_path: Path) -> None:
    async def scenario() -> None:
        root = _repo(tmp_path)
        init_workspace(root, name="GitProj")
        store = WorkspaceStore(root)
        dev = RoleCard(
            id="developer",
            name="开发者",
            tools=["write", "read"],
            permission_mode="full",
            max_concurrent=2,
        )
        rev = RoleCard(
            id="reviewer",
            name="评审",
            tools=["read", "git_diff"],
            permission_mode="full",
            max_concurrent=1,
        )
        for card in (dev, rev):
            store.save_role(card)
        group = store.get_group("default")
        assert group is not None
        group.role_cards = ["developer", "reviewer"]
        store.save_group(group)
        engine = RoomEngine(store, "default", ModelRegistry(tmp_path / "coco-home"), debounce=0.01)

        async def slow(iid: str, role: RoleCard, task: str) -> None:
            await asyncio.sleep(10)

        engine._run_instance = slow  # type: ignore[method-assign]

        iid1, err1 = await engine._spawn_instance("developer", "实现功能")
        assert iid1 is not None and err1 == ""
        inst1 = engine.state.instances[iid1]
        assert inst1.worktree == ".coco/worktrees/default/" + iid1
        assert inst1.branch == "coco/developer-" + iid1
        info1 = engine._worktrees[iid1]
        assert info1.path.is_dir()

        res = await engine._exec_worker_tool(iid1, dev, "write", {"path": "feature.txt", "content": "v1"})
        assert "已写入" in res
        assert (info1.path / "feature.txt").read_text(encoding="utf-8") == "v1"
        assert not (Path(engine.workspace_root) / "feature.txt").exists()
        snap = engine.snapshot()
        inst_snap = next(i for i in snap["instances"] if i["id"] == iid1)
        assert inst_snap["worktree"] == inst1.worktree
        assert inst_snap["branch"] == inst1.branch

        bad, err_bad = await engine._spawn_instance("reviewer", "提前评审", worktree=iid1)
        assert bad is None
        assert "正被" in err_bad

        task1 = engine._instance_tasks.pop(iid1)
        task1.cancel()
        await asyncio.gather(task1, return_exceptions=True)
        await engine._finish_instance(iid1, "done")
        assert info1.path.is_dir()
        assert engine.state.instances[iid1].worktree == inst1.worktree
        assert engine.state.instances[iid1].finished_at

        iid2, err2 = await engine._spawn_instance("reviewer", "评审 feature.txt", worktree=iid1)
        assert iid2 is not None and err2 == ""
        inst2 = engine.state.instances[iid2]
        assert inst2.worktree == inst1.worktree
        assert inst2.branch == inst1.branch
        assert await engine._exec_worker_tool(iid2, rev, "read", {"path": "feature.txt"}) == "v1"
        diff_res = await engine._exec_worker_tool(iid2, rev, "git_diff", {})
        assert "feature.txt" in diff_res

        task2 = engine._instance_tasks.pop(iid2)
        task2.cancel()
        await asyncio.gather(task2, return_exceptions=True)
        await engine._finish_instance(iid2, "done")
        assert info1.path.is_dir()

        missing, err_missing = await engine._spawn_instance("developer", "x", worktree="inst-missing")
        assert missing is None
        assert "找不到" in err_missing

        iid3, err3 = await engine._spawn_instance("developer", "只读不改")
        assert iid3 is not None and err3 == ""
        info3 = engine._worktrees[iid3]
        assert info3.path.is_dir()
        task3 = engine._instance_tasks.pop(iid3)
        task3.cancel()
        await asyncio.gather(task3, return_exceptions=True)
        await engine._finish_instance(iid3, "done")
        assert not info3.path.exists()
        assert engine.state.instances[iid3].worktree == ""
        assert engine.state.instances[iid3].branch == ""
        assert iid3 not in engine._worktrees
        assert info3.branch not in _git(root, "branch", "--list").stdout

        assert remove_worktree(root, info1.path, info1.branch) == ""
        await engine.stop()

    asyncio.run(scenario())


def test_reused_worktree_clean_cleanup_clears_all_instances(tmp_path: Path) -> None:
    async def scenario() -> None:
        root = _repo(tmp_path)
        init_workspace(root, name="GitProj")
        store = WorkspaceStore(root)
        dev = RoleCard(id="developer", name="开发者", tools=["write"], permission_mode="full", max_concurrent=1)
        rev = RoleCard(id="reviewer", name="评审", tools=["git_diff"], permission_mode="full", max_concurrent=1)
        for card in (dev, rev):
            store.save_role(card)
        group = store.get_group("default")
        assert group is not None
        group.role_cards = ["developer", "reviewer"]
        store.save_group(group)
        engine = RoomEngine(store, "default", ModelRegistry(tmp_path / "coco-home"), debounce=0.01)

        async def slow(iid: str, role: RoleCard, task: str) -> None:
            await asyncio.sleep(10)

        engine._run_instance = slow  # type: ignore[method-assign]
        iid1, err1 = await engine._spawn_instance("developer", "实现")
        assert iid1 is not None and err1 == ""
        info = engine._worktrees[iid1]
        assert await engine._exec_worker_tool(iid1, dev, "write", {"path": "feature.txt", "content": "v1"})
        task1 = engine._instance_tasks.pop(iid1)
        task1.cancel()
        await asyncio.gather(task1, return_exceptions=True)
        await engine._finish_instance(iid1, "done")
        assert engine.state.instances[iid1].worktree == info.rel_path

        iid2, err2 = await engine._spawn_instance("reviewer", "评审", worktree=iid1)
        assert iid2 is not None and err2 == ""
        # 改动已在 worktree 里提交/被外部清理，worktree 变干净
        _git(info.path, "add", "-A")
        _git(info.path, "commit", "-q", "-m", "landed")
        assert worktree_has_changes(info.path) is False
        task2 = engine._instance_tasks.pop(iid2)
        task2.cancel()
        await asyncio.gather(task2, return_exceptions=True)
        await engine._finish_instance(iid2, "done")

        assert not info.path.exists()
        assert iid1 not in engine._worktrees
        assert iid2 not in engine._worktrees
        assert engine.state.instances[iid1].worktree == ""
        assert engine.state.instances[iid1].branch == ""
        assert engine.state.instances[iid2].worktree == ""
        assert engine.state.instances[iid2].branch == ""
        assert info.branch not in _git(root, "branch", "--list").stdout
        await engine.stop()

    asyncio.run(scenario())
