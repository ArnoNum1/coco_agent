"""Build the single-file Windows desktop executable.

Usage: uv run python scripts/build_exe.py
Requires: frontend built into src/coco/web/dist and desktop extra + pyinstaller installed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    dist = ROOT / "src" / "coco" / "web" / "dist"
    if not (dist / "index.html").exists():
        print("前端尚未构建：请先运行 cd web && npm ci && npm run build", file=sys.stderr)
        return 1
    cmd = [sys.executable, "-m", "PyInstaller", "coco-agent.spec", "--noconfirm", "--clean"]
    proc = subprocess.run(cmd, cwd=ROOT)
    if proc.returncode != 0:
        return proc.returncode
    from coco import __version__

    source = ROOT / "dist" / "coco-agent.exe"
    if not source.exists():
        print("未找到 dist/coco-agent.exe", file=sys.stderr)
        return 1
    target = ROOT / "dist" / ("coco-agent-v" + __version__ + "-windows-x64.exe")
    shutil.copy2(source, target)
    size_mb = target.stat().st_size / 1024 / 1024
    print("built: " + str(target) + " (" + format(size_mb, ".1f") + " MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
