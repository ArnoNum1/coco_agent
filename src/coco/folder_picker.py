"""Native local folder picker used by the local web UI."""

from __future__ import annotations

import threading
from pathlib import Path

_PICKER_LOCK = threading.Lock()


def pick_folder(initial: str | None = None) -> str | None:
    """Open the native folder chooser and return the selected absolute path.

    Returns None when the user cancels. Raises ValueError when no native dialog
    can be opened (for example on a headless server or when another dialog is
    already open).
    """

    if not _PICKER_LOCK.acquire(blocking=False):
        raise ValueError("文件夹选择器已经打开")
    try:
        try:
            import tkinter as tk
            from tkinter import filedialog
        except Exception as exc:  # noqa: BLE001
            raise ValueError("当前环境无法打开文件夹选择器") from exc

        root = None
        try:
            root = tk.Tk()
            root.withdraw()
            try:
                root.attributes("-topmost", True)
            except tk.TclError:
                pass
            start = ""
            if initial:
                candidate = Path(str(initial)).expanduser()
                if candidate.is_dir():
                    start = str(candidate)
            selected = filedialog.askdirectory(
                parent=root,
                title="选择工作空间文件夹",
                initialdir=start or str(Path.home()),
                mustexist=True,
            )
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"无法打开文件夹选择器：{exc}") from exc
        finally:
            if root is not None:
                try:
                    root.destroy()
                except Exception:  # noqa: BLE001
                    pass

        if not selected:
            return None
        return str(Path(str(selected)).expanduser().resolve())
    finally:
        _PICKER_LOCK.release()
