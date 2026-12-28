"""Command line entry point for CoCo_Agent."""

from __future__ import annotations

import asyncio
import socket
import threading
import webbrowser
from pathlib import Path
from typing import Annotated

import typer
import yaml

from coco import DISPLAY_NAME, __version__
from coco.appconfig import ModelRegistry
from coco.core.engine import RoomEngine
from coco.core.ledger import EventLedger
from coco.core.store import WorkspaceStore
from coco.workspace import init_workspace

app = typer.Typer(
    name="coco",
    add_completion=False,
    no_args_is_help=True,
    help=f"{DISPLAY_NAME} — 群聊式多 Agent 协作工作台",
)


def _pick_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def _require_workspace(path: Path) -> WorkspaceStore:
    store = WorkspaceStore(path)
    if not store.initialized:
        typer.secho(
            f"工作空间未初始化：{store.layout.coco_dir}（先运行 `coco init`）",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1)
    return store


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"{DISPLAY_NAME} {__version__}")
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
    """CoCo_Agent command line interface."""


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
    typer.echo("  next: `coco start` → 设置 → 模型配置；岗位卡可让 coco 创建或放 .coco/roles/")


@app.command()
def start(
    workspace: Annotated[Path, typer.Option("--workspace", "-w", help="项目目录（默认当前目录）")] = Path("."),
    port: Annotated[int, typer.Option("--port", help="端口；0 表示随机空闲端口")] = 0,
    host: Annotated[str, typer.Option("--host", help="监听地址（默认仅本机 127.0.0.1）")] = "127.0.0.1",
    demo: Annotated[bool, typer.Option("--demo", help="事件演示模式：不需要 API key / 工作空间")] = False,
    no_browser: Annotated[bool, typer.Option("--no-browser", help="不要自动打开浏览器")] = False,
) -> None:
    """Start the local web server (FastAPI + WebSocket + built React UI)."""
    if not demo:
        _require_workspace(workspace)
    actual_port = port or _pick_port(host)
    import uvicorn

    from coco.server.app import create_app

    try:
        fastapi_app = create_app(workspace_root=workspace, demo=demo)
    except RuntimeError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    url = f"http://{host}:{actual_port}"
    if not no_browser:
        threading.Timer(0.9, lambda: webbrowser.open(url)).start()
    typer.secho(f"{DISPLAY_NAME} → {url}  (Ctrl+C to stop)", fg=typer.colors.GREEN)
    uvicorn.run(fastapi_app, host=host, port=actual_port, log_level="warning")


@app.command()
def run(
    goal: Annotated[str, typer.Argument(help="Goal for the team.")],
    workspace: Annotated[Path, typer.Option("--workspace", "-w", help="项目目录（默认当前目录）")] = Path("."),
    group: Annotated[str, typer.Option("--group", "-g", help="群 id")] = "default",
    timeout: Annotated[float, typer.Option("--timeout", help="等待团队停下来的秒数")] = 180.0,
) -> None:
    """Run the team headlessly against the real engine and print the final room."""
    store = _require_workspace(workspace)

    async def _run() -> tuple[RoomEngine, bool]:
        engine = RoomEngine(store, group, ModelRegistry.load())
        await engine.start()
        try:
            await engine.submit_user_message(goal)
            idle = await engine.wait_idle(timeout=timeout)
        finally:
            await engine.stop()
        return engine, idle

    try:
        engine, idle = asyncio.run(_run())
    except KeyError as exc:
        typer.secho(f"找不到群：{exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    typer.echo("\n=== 群聊记录 ===")
    for msg in engine.state.messages:
        typer.echo(f"[{msg['kind']}] {msg['actor_name']}: {msg['text']}")
    typer.echo("\n=== 实例 ===")
    for inst in engine.state.instances.values():
        typer.echo(f"{inst.display_name} ({inst.status}) — {inst.task}")
    if not idle:
        typer.secho(f"\n未在 {timeout:.0f}s 内结束（可能有审批等待或模型较慢）。", fg=typer.colors.YELLOW, err=True)
        raise typer.Exit(code=2)


@app.command()
def trace(
    group: Annotated[str, typer.Argument(help="群 id（对应 .coco/runs/<群>/events.jsonl）")],
    workspace: Annotated[Path, typer.Option("--workspace", "-w", help="项目目录（默认当前目录）")] = Path("."),
    limit: Annotated[int, typer.Option("--limit", help="最多显示多少条")] = 80,
) -> None:
    """Replay a group ledger (events.jsonl) as a readable timeline."""
    store = _require_workspace(workspace)
    events = EventLedger(store.layout.runs_dir, group).load()
    if not events:
        typer.secho(f"群 {group} 还没有事件记录。", fg=typer.colors.YELLOW)
        return
    for ev in events[-max(1, limit):]:
        text = str(ev.payload.get("text") or ev.payload.get("detail") or ev.payload.get("task") or "")
        typer.echo(f"#{ev.seq:<3} {ev.ts.strftime('%H:%M:%S')} {ev.type.value:<22} {ev.actor:<12} {text[:120]}")


@app.command("export-org")
def export_org(
    out: Annotated[Path, typer.Argument(help="导出的组织架构 YAML 文件路径")],
    workspace: Annotated[Path, typer.Option("--workspace", "-w", help="项目目录（默认当前目录）")] = Path("."),
) -> None:
    """Export role cards + reporting relations (no groups, memory, chat or runs)."""
    store = _require_workspace(workspace)
    doc = store.export_org()
    out_path = out.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    typer.secho(f"ok 已导出 {len(doc['roles'])} 张岗位卡 → {out_path}", fg=typer.colors.GREEN)
    typer.echo("  只包含岗位卡设定与汇报关系；不包含群、记忆、todo、聊天、运行记录或产物。")


@app.command("import-org")
def import_org(
    src: Annotated[Path, typer.Argument(help="组织架构 YAML 文件路径")],
    workspace: Annotated[Path, typer.Option("--workspace", "-w", help="项目目录（默认当前目录）")] = Path("."),
) -> None:
    """Import role cards from an org export into a workspace (without touching memory/groups)."""
    store = _require_workspace(workspace)
    src_path = src.expanduser().resolve()
    if not src_path.exists():
        typer.secho(f"x 找不到文件：{src_path}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
    try:
        doc = yaml.safe_load(src_path.read_text(encoding="utf-8")) or {}
        cards = store.import_org(doc)
    except Exception as exc:  # noqa: BLE001
        typer.secho(f"x 导入失败：{exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    typer.secho(f"ok 已导入 {len(cards)} 张岗位卡到 {store.layout.roles_dir}", fg=typer.colors.GREEN)
    typer.echo("  群、记忆与运行记录未改动；可在界面里编辑岗位卡并加入群。")


def main() -> None:
    app()
