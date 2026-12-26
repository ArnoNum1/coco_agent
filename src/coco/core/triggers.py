"""Coco trigger scheduler: debounce + per-group serial appraisal.

Only the three event types in COCO_TRIGGER_EVENTS call notify(); everything else
(approvals, tasks, todo updates, coco messages, internal steps) stays silent.
"""

from __future__ import annotations

import asyncio
from typing import Any


class CocoScheduler:
    def __init__(self, engine: Any, debounce: float = 0.6) -> None:
        self.engine = engine
        self.debounce = debounce
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._closed = False
        self._running = False

    @property
    def busy(self) -> bool:
        return self._running or self._wake.is_set()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._closed = False
            self._task = asyncio.create_task(self._loop())

    def notify(self) -> None:
        if not self._closed:
            self._wake.set()

    async def _loop(self) -> None:
        while not self._closed:
            await self._wake.wait()
            if self._closed:
                break
            await asyncio.sleep(self.debounce)
            self._wake.clear()
            self._running = True
            try:
                await self.engine.run_coco_appraisal()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                await self.engine._on_coco_error(exc)
            finally:
                self._running = False

    async def stop(self) -> None:
        self._closed = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None
