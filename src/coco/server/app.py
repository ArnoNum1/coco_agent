"""Minimal FastAPI application skeleton (health check only in M0)."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from coco import __version__


def create_app() -> FastAPI:
    app = FastAPI(title="coco_agent", version=__version__)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "name": "coco_agent", "version": __version__}

    # M1: mount the built web UI, REST snapshot endpoints and the group WebSocket.
    return app


app = create_app()
