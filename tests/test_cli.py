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
    for name in ("init", "start", "run", "trace"):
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


def test_stub_commands_report_not_wired() -> None:
    assert runner.invoke(app, ["start"]).exit_code == 1
    assert runner.invoke(app, ["run", "goal"]).exit_code == 1
    assert runner.invoke(app, ["trace", "r1"]).exit_code == 1
