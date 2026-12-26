"""FastAPI app: REST (workspace, models, roles, snapshot), group WebSocket and static web UI."""

from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect as StarletteWSDisconnect

from coco import __version__
from coco.appconfig import ModelRegistry, test_connection
from coco.core.config import ProviderConfig
from coco.server.runtime import Runtime


def _resolve_web_dist() -> Path:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "coco" / "web" / "dist")
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "coco" / "web" / "dist")
    candidates.append(Path(__file__).resolve().parents[1] / "web" / "dist")
    for candidate in candidates:
        if (candidate / "index.html").exists():
            return candidate
    return candidates[-1]


WEB_DIST = _resolve_web_dist()


def create_app(
    *,
    workspace_root: str | Path | None = None,
    demo: bool = False,
    models: ModelRegistry | None = None,
    debounce: float = 0.6,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runtime = Runtime(workspace_root, demo=demo, models=models, debounce=debounce)
        app.state.runtime = runtime
        await runtime.start_all()
        try:
            yield
        finally:
            await runtime.shutdown()

    app = FastAPI(title="coco_agent", version=__version__, lifespan=lifespan)

    def rt(request: Request) -> Runtime:
        return request.app.state.runtime

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "name": "coco_agent", "version": __version__}

    # ---- workspace / groups -----------------------------------------
    @app.get("/api/workspace")
    def workspace(request: Request) -> dict[str, Any]:
        return rt(request).workspace_info()

    @app.post("/api/groups")
    async def create_group(request: Request) -> dict[str, Any]:
        body = await request.json()
        name = str(body.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="群名不能为空")
        try:
            group = await rt(request).create_group(name, str(body.get("goal") or ""))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": group.id, "name": group.name, "goal": group.goal}

    @app.get("/api/groups/{group_id}/snapshot")
    async def snapshot(group_id: str, request: Request) -> dict[str, Any]:
        engine = await rt(request).start_engine(group_id)
        if engine is None:
            raise HTTPException(status_code=404, detail="group not found")
        return engine.snapshot()

    # ---- model settings ---------------------------------------------
    @app.get("/api/settings/models")
    def get_models(request: Request) -> dict[str, Any]:
        return rt(request).models.masked()

    @app.put("/api/settings/providers/{provider_id}")
    async def put_provider(provider_id: str, request: Request) -> dict[str, Any]:
        body = await request.json()
        models_raw = body.get("models") or []
        try:
            provider = ProviderConfig.model_validate(
                {
                    "id": provider_id,
                    "name": str(body.get("name") or provider_id),
                    "type": str(body.get("type") or "openai_compatible"),
                    "base_url": str(body.get("base_url") or ""),
                    "models": models_raw,
                }
            )
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)[:400]) from exc
        api_key = body.get("api_key")
        if isinstance(api_key, str) and api_key.strip():
            key: str | None = api_key.strip()
        else:
            key = None
        registry = rt(request).models
        registry.upsert_provider(provider, key)
        if registry.config.default_model and registry.find_any_model(registry.config.default_model) is None:
            registry.set_default_model(None)
        return registry.masked()

    @app.delete("/api/settings/providers/{provider_id}")
    def delete_provider(provider_id: str, request: Request) -> dict[str, Any]:
        registry = rt(request).models
        if not registry.delete_provider(provider_id):
            raise HTTPException(status_code=404, detail="provider not found")
        return registry.masked()

    @app.post("/api/settings/providers/{provider_id}/test")
    async def test_provider(provider_id: str, request: Request) -> dict[str, Any]:
        registry = rt(request).models
        body: dict[str, Any] = {}
        try:
            raw = await request.body()
            if raw:
                body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        provider = registry.get_provider(provider_id)
        base_url = str(body.get("base_url") or (provider.base_url if provider else "") or "").strip()
        if provider is None and not base_url:
            raise HTTPException(status_code=404, detail="provider not found")
        api_key = body.get("api_key")
        if isinstance(api_key, str) and api_key.strip():
            key = api_key.strip()
        else:
            key = registry.secrets.get(provider_id, "")
        return await test_connection(base_url, key)

    @app.put("/api/settings/default-model")
    async def set_default_model(request: Request) -> dict[str, Any]:
        body = await request.json()
        model_id = body.get("model_id")
        registry = rt(request).models
        try:
            registry.set_default_model(str(model_id) if model_id else None)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return registry.masked()

    # ---- group settings ----------------------------------------------
    @app.put("/api/groups/{group_id}/settings")
    async def put_group_settings(group_id: str, request: Request) -> dict[str, Any]:
        body = await request.json()
        try:
            return await rt(request).update_group_settings(group_id, body)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ---- role cards --------------------------------------------------
    @app.put("/api/roles/{role_id}")
    async def put_role(role_id: str, request: Request) -> dict[str, Any]:
        body = await request.json()
        try:
            card = await rt(request).upsert_role(role_id, body, str(body.get("group_id") or "default"))
        except (ValidationError, KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)[:400]) from exc
        return card.model_dump(mode="json")

    # ---- WebSocket ---------------------------------------------------
    @app.websocket("/ws/groups/{group_id}")
    async def ws_group(websocket: WebSocket, group_id: str) -> None:
        runtime: Runtime = websocket.app.state.runtime
        engine = await runtime.start_engine(group_id)
        if engine is None:
            await websocket.close(code=4404)
            return
        await websocket.accept()
        await runtime.manager.connect(group_id, websocket)
        try:
            await websocket.send_json({"type": "snapshot", "room": engine.snapshot()})
            while True:
                data = await websocket.receive_json()
                if isinstance(data, dict):
                    await runtime.handle_ws_command(engine, websocket, data)
        except (WebSocketDisconnect, StarletteWSDisconnect, RuntimeError, ValueError):
            pass
        finally:
            await runtime.manager.disconnect(group_id, websocket)

    # ---- static web UI (built by `cd web && npm run build`) ----------
    if (WEB_DIST / "index.html").exists():
        app.mount("/", StaticFiles(directory=str(WEB_DIST), html=True), name="web")

    @app.exception_handler(RuntimeError)
    async def runtime_error_handler(request: Request, exc: RuntimeError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    return app


app = None  # uvicorn factory / CLI creates via create_app(...)
