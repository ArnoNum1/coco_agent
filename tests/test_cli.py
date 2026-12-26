from pathlib import Path

from typer.testing import CliRunner

from coco import __version__
from coco.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_help_lists_commands() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for name in ("init", "start", "run", "trace", "export-org", "import-org"):
        assert name in result.stdout


def test_init_command(tmp_path: Path) -> None:
    target = tmp_path / "proj"
    result = runner.invoke(app, ["init", str(target), "--name", "demo"])
    assert result.exit_code == 0, result.output
    assert (target / ".coco" / "workspace.yaml").exists()
    assert (target / ".coco" / "groups" / "default.yaml").exists()

    again = runner.invoke(app, ["init", str(target)])
    assert again.exit_code == 1
    combined = f"{again.output}{getattr(again, 'stderr', '')}"
    assert "already initialized" in combined


def test_start_run_trace_require_workspace(tmp_path: Path) -> None:
    missing = tmp_path / "empty"
    missing.mkdir()
    assert runner.invoke(app, ["start", "--workspace", str(missing), "--no-browser"]).exit_code == 1
    assert runner.invoke(app, ["run", "goal", "--workspace", str(missing)]).exit_code == 1
    assert runner.invoke(app, ["trace", "default", "--workspace", str(missing)]).exit_code == 1


def test_trace_and_run_without_model(tmp_path: Path) -> None:
    target = tmp_path / "proj"
    env = {"COCO_HOME": str(tmp_path / "coco-home")}
    assert runner.invoke(app, ["init", str(target), "--name", "demo"], env=env).exit_code == 0

    trace_res = runner.invoke(app, ["trace", "default", "--workspace", str(target)], env=env)
    assert trace_res.exit_code == 0, trace_res.output
    assert "还没有事件记录" in trace_res.output

    run_res = runner.invoke(
        app,
        ["run", "修复登录 401", "--workspace", str(target), "--timeout", "10"],
        env=env,
    )
    assert run_res.exit_code == 0, run_res.output
    assert "群聊记录" in run_res.output
    assert "还没有配置模型" in run_res.output
    assert "修复登录 401" in run_res.output

    trace_after = runner.invoke(app, ["trace", "default", "--workspace", str(target)], env=env)
    assert trace_after.exit_code == 0, trace_after.output
    assert "user.message" in trace_after.output
    assert "coco.message" in trace_after.output


def test_export_import_org_cli(tmp_path: Path) -> None:
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    backup = tmp_path / "org.yaml"
    assert runner.invoke(app, ["init", str(src)]).exit_code == 0
    (src / ".coco" / "roles" / "developer.yaml").write_text(
        "id: developer\nname: 开发者\nmax_concurrent: 2\n", encoding="utf-8"
    )
    (src / ".coco" / "roles" / "reviewer.yaml").write_text("id: reviewer\nname: 评审\n", encoding="utf-8")
    (src / ".coco" / "memory" / "private.txt").write_text("私密记忆", encoding="utf-8")

    exp = runner.invoke(app, ["export-org", str(backup), "--workspace", str(src)])
    assert exp.exit_code == 0, exp.output
    text = backup.read_text(encoding="utf-8")
    assert "developer" in text and "reviewer" in text
    assert "private.txt" not in text and "私密记忆" not in text

    assert runner.invoke(app, ["init", str(dst), "--name", "other"]).exit_code == 0
    imp = runner.invoke(app, ["import-org", str(backup), "--workspace", str(dst)])
    assert imp.exit_code == 0, imp.output
    assert (dst / ".coco" / "roles" / "developer.yaml").exists()
    assert (dst / ".coco" / "roles" / "reviewer.yaml").exists()
    assert not (dst / ".coco" / "memory" / "private.txt").exists()

    bad = tmp_path / "bad.yaml"
    bad.write_text("roles: not-a-list\n", encoding="utf-8")
    assert runner.invoke(app, ["import-org", str(bad), "--workspace", str(dst)]).exit_code == 1
    assert runner.invoke(app, ["import-org", str(tmp_path / "missing.yaml"), "--workspace", str(dst)]).exit_code == 1
