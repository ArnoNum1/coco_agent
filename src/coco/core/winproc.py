"""Helpers for spawning child processes without console windows on Windows."""

from __future__ import annotations

import subprocess
import sys
from typing import Any


def hidden_process_kwargs() -> dict[str, Any]:
    """Return subprocess kwargs that suppress console windows in a GUI app on Windows."""
    if not sys.platform.startswith("win"):
        return {}
    flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0)
    if not flags:
        return {}
    return {"creationflags": flags}
