"""Helpers for spawning child processes without console windows on Windows."""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any


def hidden_process_kwargs() -> dict[str, Any]:
    """Return subprocess kwargs that suppress console windows in a GUI app on Windows."""
    if not sys.platform.startswith("win"):
        return {}
    flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0)
    if not flags:
        return {}
    return {"creationflags": flags}


async def _terminate_process(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    pid = proc.pid
    if sys.platform.startswith("win"):
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/PID",
                str(pid),
                "/T",
                "/F",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                **hidden_process_kwargs(),
            )
            await asyncio.wait_for(killer.wait(), timeout=5)
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except Exception:  # noqa: BLE001
            pass
    try:
        proc.kill()
    except ProcessLookupError:
        pass
    except Exception:  # noqa: BLE001
        pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=3)
    except Exception:  # noqa: BLE001
        pass


async def run_command_async(
    cwd: str | Path | None,
    argv: list[str],
    *,
    timeout_s: float,
    env: dict[str, str] | None = None,
) -> tuple[int | None, str, bool]:
    """Run a child process hidden; kill the whole tree on timeout or cancellation.

    Returns (returncode, combined output, timed_out). returncode is None on launch
    failure or timeout.
    """
    kwargs: dict[str, Any] = {}
    if sys.platform.startswith("win"):
        kwargs.update(hidden_process_kwargs())
    else:
        kwargs["start_new_session"] = True
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd) if cwd is not None else None,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            **kwargs,
        )
    except Exception as exc:  # noqa: BLE001
        return None, f"启动失败：{exc}", False
    try:
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except TimeoutError:
        await _terminate_process(proc)
        return None, "", True
    except asyncio.CancelledError:
        await _terminate_process(proc)
        raise
    out = (out_b or b"").decode("utf-8", errors="replace")
    err = (err_b or b"").decode("utf-8", errors="replace")
    return proc.returncode, (out + err).strip(), False
