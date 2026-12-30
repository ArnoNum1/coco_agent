"""Desktop launcher for the frozen coco-agent executable.

Double-clicking coco-agent.exe starts the local server using the exe directory
as the default workspace and opens a native WebView2 window (pywebview). Closing
the window stops the server. A second launch reuses an already running instance.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from coco import DISPLAY_NAME, __version__
from coco.core.winproc import hidden_process_kwargs
from coco.workspace import init_workspace

APP_NAME = "coco_agent"  # health-probe protocol identifier; kept stable across upgrades


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def executable_dir() -> Path:
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path.cwd().resolve()


def resolve_workspace(explicit: str | Path | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("COCO_WORKSPACE")
    if env:
        return Path(env).expanduser().resolve()
    return executable_dir()


def ensure_workspace(path: Path) -> Path:
    from coco.core.store import WorkspaceStore

    target = path.expanduser().resolve()
    try:
        target.mkdir(parents=True, exist_ok=True)
        store = WorkspaceStore(target)
        if not store.initialized:
            init_workspace(target, name=target.name or APP_NAME)
        return target
    except OSError:
        fallback = (Path.home() / ".coco" / "workspace").resolve()
        fallback.mkdir(parents=True, exist_ok=True)
        store = WorkspaceStore(fallback)
        if not store.initialized:
            init_workspace(fallback, name=fallback.name or APP_NAME)
        return fallback


def pick_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def runtime_file(workspace: Path) -> Path:
    return workspace / ".coco" / "desktop.json"


def log_file(workspace: Path) -> Path:
    return workspace / ".coco" / "desktop.log"


def log_line(workspace: Path, message: str) -> None:
    try:
        path = log_file(workspace)
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with path.open("a", encoding="utf-8") as fh:
            fh.write("[" + stamp + "] " + message + "\n")
    except OSError:
        pass


def probe_health(url: str, timeout: float = 0.8) -> bool:
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/health", timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8"))
            return isinstance(data, dict) and data.get("name") == APP_NAME and data.get("status") == "ok"
    except Exception:  # noqa: BLE001
        return False


def find_existing_instance(workspace: Path) -> str | None:
    path = runtime_file(workspace)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    url = str(data.get("url") or "")
    if url and probe_health(url):
        return url
    return None


def write_runtime(workspace: Path, url: str, port: int) -> None:
    path = runtime_file(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": os.getpid(),
        "url": url,
        "port": port,
        "version": __version__,
        "workspace": str(workspace),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def clear_runtime(workspace: Path) -> None:
    path = runtime_file(workspace)
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if int(data.get("pid") or 0) == os.getpid():
                path.unlink()
    except (OSError, ValueError):
        pass


class DesktopServer:
    """Run the FastAPI app with uvicorn in a background thread."""

    def __init__(self, workspace: Path, *, port: int = 0, demo: bool = False) -> None:
        self.workspace = workspace
        self.demo = demo
        self.port = port or pick_port()
        self.url = "http://127.0.0.1:" + str(self.port)
        self._server: Any = None
        self._thread: threading.Thread | None = None

    def start(self, timeout: float = 20.0) -> str:
        import uvicorn

        from coco.server.app import create_app

        app = create_app(workspace_root=self.workspace, demo=self.demo)
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=self.port,
            log_level="warning",
            access_log=False,
            log_config=None,
        )
        self._server = uvicorn.Server(config)
        self._server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        self._thread = threading.Thread(target=self._server.run, name="coco-server", daemon=True)
        self._thread.start()
        deadline = time.time() + timeout
        while time.time() < deadline:
            if probe_health(self.url, timeout=0.5):
                return self.url
            if self._thread is not None and not self._thread.is_alive():
                break
            time.sleep(0.1)
        self.stop()
        raise RuntimeError(f"{DISPLAY_NAME} 本地服务启动超时")

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        self._server = None


def _open_edge_app_window(url: str, workspace: Path) -> bool:
    """Fallback chromeless Edge/Chrome window; blocks until the window closes."""
    import shutil
    import subprocess

    pf86 = os.environ.get("PROGRAMFILES(X86)", "C:\\Program Files (x86)")
    pf = os.environ.get("PROGRAMFILES", "C:\\Program Files")
    candidates = [
        Path(pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    exe = next((p for p in candidates if p.exists()), None)
    if exe is None:
        for name in ("msedge", "chrome"):
            found = shutil.which(name)
            if found:
                exe = Path(found)
                break
    if exe is None:
        return False
    profile = workspace / ".coco" / "window-profile"
    try:
        profile.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(
            [
                str(exe),
                "--app=" + url,
                "--user-data-dir=" + str(profile),
                "--window-size=1360,880",
                "--no-first-run",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **hidden_process_kwargs(),
        )
        log_line(workspace, "已使用 Edge 应用窗口打开")
        proc.wait()
        return True
    except OSError:
        return False


def run_desktop_window(url: str, workspace: Path, title: str) -> str:
    """Open the native window; returns the strategy used: webview / edge-app / browser."""
    try:
        import webview  # type: ignore[import-not-found]

        webview.create_window(
            title,
            url,
            width=1360,
            height=880,
            min_size=(960, 640),
            confirm_close=False,
        )
        webview.start(func=lambda: log_line(workspace, "桌面窗口已显示"))
        return "webview"
    except Exception as exc:  # noqa: BLE001
        log_line(workspace, "pywebview 启动失败，回退桌面窗口：" + str(exc))
    if _open_edge_app_window(url, workspace):
        return "edge-app"
    import webbrowser

    webbrowser.open(url)
    return "browser"


def run_smoke_test(workspace: Path, out_path: Path, *, demo: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "version": __version__,
        "frozen": is_frozen(),
        "workspace": str(workspace),
    }
    server: DesktopServer | None = None
    old_home = os.environ.get("COCO_HOME")
    smoke_home = Path(tempfile.mkdtemp(prefix="coco-smoke-home-"))
    os.environ["COCO_HOME"] = str(smoke_home)
    try:
        workspace = ensure_workspace(workspace)
        result["workspace"] = str(workspace)
        result["initialized"] = (workspace / ".coco" / "workspace.yaml").exists()
        server = DesktopServer(workspace, demo=demo)
        url = server.start()
        result["url"] = url
        result["health"] = probe_health(url)
        with urllib.request.urlopen(url + "/api/workspace", timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            result["workspace_name"] = data.get("name")
            result["group_count"] = len(data.get("groups") or [])
        with urllib.request.urlopen(url + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8", errors="replace")
            result["index_ok"] = '<div id="root">' in html
            result["index_bytes"] = len(html.encode("utf-8"))
        asset_ok = False
        match = re.search(r'src="(/assets/[^"]+)"', html)
        if match:
            with urllib.request.urlopen(url + match.group(1), timeout=5) as aresp:
                blob = aresp.read()
                asset_ok = aresp.status == 200 and len(blob) > 1000
        result["asset_ok"] = asset_ok
        try:
            import webview  # type: ignore[import-not-found]  # noqa: F401

            result["pywebview"] = True
        except Exception:  # noqa: BLE001
            result["pywebview"] = False
        result["ok"] = bool(result["health"] and result["index_ok"] and result["asset_ok"])
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    finally:
        if server is not None:
            server.stop()
        if old_home is None:
            os.environ.pop("COCO_HOME", None)
        else:
            os.environ["COCO_HOME"] = old_home
        shutil.rmtree(smoke_home, ignore_errors=True)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="coco-agent", description=f"{DISPLAY_NAME} 桌面工作台")
    parser.add_argument("--workspace", "-w", default=None, help="工作空间目录（默认：exe 所在目录）")
    parser.add_argument("--port", type=int, default=0, help="本地服务端口（默认随机空闲端口）")
    parser.add_argument("--demo", action="store_true", help="演示模式")
    parser.add_argument("--smoke-test", default=None, help="自检模式：启动服务、检查前端并写结果 JSON 后退出")
    args = parser.parse_args(argv)

    if args.smoke_test:
        result = run_smoke_test(resolve_workspace(args.workspace), Path(args.smoke_test), demo=args.demo)
        return 0 if result.get("ok") else 1

    workspace = ensure_workspace(resolve_workspace(args.workspace))
    log_line(workspace, "启动 " + DISPLAY_NAME + " v" + __version__ + "（frozen=" + str(is_frozen()) + "）workspace=" + str(workspace))
    existing = find_existing_instance(workspace)
    if existing:
        log_line(workspace, "检测到已运行实例：" + existing + "，直接复用")
        run_desktop_window(existing, workspace, DISPLAY_NAME + " v" + __version__)
        return 0

    server = DesktopServer(workspace, port=args.port, demo=args.demo)
    try:
        url = server.start()
    except Exception as exc:  # noqa: BLE001
        log_line(workspace, "服务启动失败：" + str(exc))
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, DISPLAY_NAME + " 启动失败：\n" + str(exc), DISPLAY_NAME, 0x10)
        except Exception:  # noqa: BLE001
            pass
        return 1
    write_runtime(workspace, url, server.port)
    log_line(workspace, "服务已启动：" + url)
    title = DISPLAY_NAME + " v" + __version__
    try:
        strategy = run_desktop_window(url, workspace, title)
        log_line(workspace, "桌面窗口关闭（打开方式=" + strategy + "）")
    finally:
        server.stop()
        clear_runtime(workspace)
        log_line(workspace, "服务已停止")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
