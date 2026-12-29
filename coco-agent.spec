# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the single-file Windows coco-agent desktop executable."""
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve()
DIST = ROOT / "src" / "coco" / "web" / "dist"

datas = []
if DIST.is_dir():
    datas.append((str(DIST), "coco/web/dist"))

for pkg in ("pywebview", "uvicorn", "fastapi", "starlette"):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan.on",
    "websockets",
    "websockets.legacy",
    "websockets.legacy.server",
    "httpx",
    "httpcore",
    "anyio",
    "anyio._backends._asyncio",
    "yaml",
    "pydantic",
    "pydantic_core",
    "typer",
    "fastapi",
    "starlette",
    "tkinter",
    "tkinter.filedialog",
]
hiddenimports += collect_submodules("webview")
hiddenimports += collect_submodules("clr_loader")
hiddenimports += collect_submodules("pythonnet")
datas += collect_data_files("webview", subdir="lib")
datas += collect_data_files("webview", subdir="js")

a = Analysis(
    [str(ROOT / "src" / "coco" / "desktop.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "ruff"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="coco-agent",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "packaging" / "coco-agent.ico"),
)
