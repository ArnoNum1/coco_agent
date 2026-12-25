"""Command line entry point for coco_agent."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from coco import __version__
from coco.workspace import init_workspace

app = typer.Typer(
    name="coco",
    add_completion=False,
    no_args_is_help=True,
    help="coco_agent — 群聊式多 Agent 协作工作台（M0 骨架）",
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"coco_agent {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show version and exit.",
        ),
    ] = False,
) -> None:
    """coco_agent command line interface."""


@app.command()
def init(
    path: Annotated[
        Path,
        typer.Argument(help="Project directory to initialize (default: current directory)."),
    ] = Path("."),
    name: Annotated[str | None, typer.Option("--name", help="Workspace display name.")] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="Overwrite an existing .coco scaffold (roles/memory kept)."),
    ] = False,
) -> None:
    """Create an empty workspace scaffold with a default group and coco."""
    target = path.expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    try:
        layout = init_workspace(target, name=name, force=force)
    except FileExistsError as exc:
        typer.secho(f"x {exc}", fg=typer.colors.RED, err=True)
        typer.echo("  Use --force to re-initialize the scaffold.")
        raise typer.Exit(code=1) from exc
    typer.secho(f"ok workspace initialized: {layout.coco_dir}", fg=typer.colors.GREEN)
    typer.echo(f"  default group: {layout.groups_dir / 'default.yaml'} (owner + coco)")
    typer.echo("  next: configure models and add role cards (M1/M2)")


@app.command()
def start(
    port: Annotated[int, typer.Option("--port", help="Port to bind; 0 picks a free port.")] = 0,
    demo: Annotated[bool, typer.Option("--demo", help="Use the scripted demo event source.")] = False,
) -> None:
    """Start the local web server (wired in M1)."""
    del port, demo
    typer.secho(
        "coco start is not wired yet — lands in M1 (event demo + web UI).",
        fg=typer.colors.YELLOW,
        err=True,
    )
    raise typer.Exit(code=1)


@app.command()
def run(
    goal: Annotated[str, typer.Argument(help="Goal for the team.")],
) -> None:
    """Run the team headlessly (wired in M2)."""
    del goal
    typer.secho(
        "coco run is not wired yet — lands in M2 (real engine).",
        fg=typer.colors.YELLOW,
        err=True,
    )
    raise typer.Exit(code=1)


@app.command()
def trace(
    run_id: Annotated[str, typer.Argument(help="Run / room id to inspect.")],
) -> None:
    """Replay a group ledger (wired in M1/M3)."""
    del run_id
    typer.secho(
        "coco trace is not wired yet — lands in M1/M3.",
        fg=typer.colors.YELLOW,
        err=True,
    )
    raise typer.Exit(code=1)


def main() -> None:
    app()
