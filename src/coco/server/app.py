"""FastAPI app: REST (workspace, models, roles, snapshot), group WebSocket and static web UI."""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect as StarletteWSDisconnect

from coco import DISPLAY_NAME, __version__
from coco.appconfig import ModelRegistry, SettingsConflict, discover_models, test_connection
from coco.core.config import ProviderConfig
from coco.credentials import CredentialError
from coco.folder_picker import pick_folder
from coco.server.runtime import Runtime
from coco.speech import transcribe_audio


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

    app = FastAPI(title=DISPLAY_NAME, version=__version__, lifespan=lifespan)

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

    # ---- focused supervisor flow ------------------------------------
    def _supervisor_error(exc: Exception) -> HTTPException:
        return HTTPException(status_code=400, detail=str(exc)[:400])

    def _sup(rt_: Runtime, snapshot: dict[str, Any]) -> dict[str, Any]:
        return rt_.decorate_supervisor(snapshot)

    def _require_workspace(rt_: Runtime) -> None:
        if not rt_.demo and rt_.active_workspace_id is None:
            raise _supervisor_error(ValueError("请先选择或添加工作空间"))

    @app.get("/api/supervisor/snapshot")
    def supervisor_snapshot(request: Request) -> dict[str, Any]:
        return rt(request).supervisor_snapshot()

    @app.post("/api/workspaces")
    async def add_workspace(request: Request) -> dict[str, Any]:
        body = await request.json()
        try:
            return await rt(request).add_workspace(str(body.get("path") or ""), str(body.get("name") or "") or None)
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.post("/api/workspaces/pick-folder")
    def pick_workspace_folder(request: Request, payload: dict[str, Any] | None = None) -> dict[str, str | None]:
        if rt(request).demo:
            raise _supervisor_error(ValueError("演示模式不支持选择工作空间"))
        initial = ""
        if isinstance(payload, dict) and isinstance(payload.get("initial"), str):
            initial = payload["initial"].strip()
        try:
            return {"path": pick_folder(initial or None)}
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.patch("/api/workspaces/{workspace_id}")
    async def rename_workspace(workspace_id: str, request: Request) -> dict[str, Any]:
        body = await request.json()
        try:
            return await rt(request).rename_workspace(workspace_id, str(body.get("name") or ""))
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.delete("/api/workspaces/{workspace_id}")
    async def delete_workspace(workspace_id: str, request: Request) -> dict[str, Any]:
        try:
            return await rt(request).delete_workspace(workspace_id)
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.post("/api/workspaces/scan")
    async def scan_workspaces(request: Request) -> dict[str, Any]:
        try:
            return await rt(request).scan_workspaces()
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.post("/api/workspaces/{workspace_id}/open")
    async def open_workspace(workspace_id: str, request: Request) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        try:
            raw = await request.json()
            if isinstance(raw, dict):
                payload = raw
        except Exception:  # noqa: BLE001
            payload = {}
        task_id = str(payload.get("task_id") or "").strip() or None
        try:
            return await rt(request).open_workspace(workspace_id, task_id)
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.patch("/api/workspaces/{workspace_id}/conversations/{task_id}")
    async def rename_conversation(workspace_id: str, task_id: str, request: Request) -> dict[str, Any]:
        body = await request.json()
        try:
            return await rt(request).rename_conversation(
                workspace_id, task_id, str(body.get("title") or body.get("name") or "")
            )
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.post("/api/workspaces/{workspace_id}/conversations/{task_id}/archive")
    async def archive_conversation(workspace_id: str, task_id: str, request: Request) -> dict[str, Any]:
        try:
            return await rt(request).archive_conversation(workspace_id, task_id)
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.delete("/api/workspaces/{workspace_id}/conversations/{task_id}")
    async def delete_conversation(workspace_id: str, task_id: str, request: Request) -> dict[str, Any]:
        try:
            return await rt(request).delete_conversation(workspace_id, task_id)
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.post("/api/supervisor/tasks")
    async def supervisor_create_task(request: Request) -> dict[str, Any]:
        _require_workspace(rt(request))
        try:
            return _sup(rt(request), await rt(request).supervisor.create_task())
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.post("/api/supervisor/tasks/{task_id}/activate")
    async def supervisor_activate_task(task_id: str, request: Request) -> dict[str, Any]:
        _require_workspace(rt(request))
        try:
            return _sup(rt(request), await rt(request).supervisor.activate_task(task_id))
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.post("/api/supervisor/message")
    async def supervisor_message(request: Request) -> dict[str, Any]:
        _require_workspace(rt(request))
        body = await request.json()
        text = str(body.get("text") or "")
        task_id = str(body.get("task_id") or "") or None
        try:
            return _sup(rt(request), await rt(request).supervisor.submit_boss_message(text, task_id=task_id))
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.post("/api/supervisor/stop")
    async def supervisor_stop(request: Request) -> dict[str, Any]:
        _require_workspace(rt(request))
        body = await request.json()
        task_id = str(body.get("task_id") or "") or None
        run_id = str(body.get("run_id") or body.get("worker_id") or "") or None
        try:
            return _sup(rt(request), await rt(request).supervisor.stop_worker(task_id=task_id, run_id=run_id))
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.patch("/api/supervisor/roles/{role_id}")
    async def supervisor_update_role(role_id: str, request: Request) -> dict[str, Any]:
        _require_workspace(rt(request))
        body = await request.json()
        try:
            return _sup(rt(request), await rt(request).supervisor.update_role_parallel(role_id, body.get("max_parallel")))
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.post("/api/supervisor/approval")
    async def supervisor_approval(request: Request) -> dict[str, Any]:
        _require_workspace(rt(request))
        body = await request.json()
        task_id = str(body.get("task_id") or "") or None
        try:
            snapshot = await rt(request).supervisor.resolve_approval(
                str(body.get("approval_id") or ""), str(body.get("decision") or ""), task_id=task_id
            )
            return _sup(rt(request), snapshot)
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    @app.put("/api/supervisor/settings")
    async def supervisor_settings(request: Request) -> dict[str, Any]:
        _require_workspace(rt(request))
        body = await request.json()
        try:
            return _sup(rt(request), await rt(request).supervisor.update_settings(body if isinstance(body, dict) else {}))
        except ValueError as exc:
            raise _supervisor_error(exc) from exc

    # ---- speech settings --------------------------------------------
    @app.get("/api/settings/speech")
    def get_speech_settings(request: Request) -> dict[str, Any]:
        return rt(request).models.speech_settings()

    @app.put("/api/settings/speech")
    async def set_speech_settings(request: Request) -> dict[str, Any]:
        body = await request.json()
        try:
            return rt(request).models.set_speech_settings(str(body.get("provider") or ""), str(body.get("model") or ""))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/speech/transcribe")
    async def speech_transcribe(request: Request) -> dict[str, str]:
        audio = await request.body()
        if not audio:
            raise HTTPException(status_code=400, detail="没有收到音频")
        if len(audio) > 25 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="音频太长了")
        content_type = request.headers.get("content-type") or "audio/webm"
        try:
            text = await transcribe_audio(rt(request).models, audio, content_type)
        except ValueError as exc:
            raise _supervisor_error(exc) from exc
        return {"text": text}

    # ---- model settings ---------------------------------------------
    def _revision(value: Any) -> int | None:
        if value is None or value == "":
            return None
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="revision 必须是整数") from exc

    @app.get("/api/settings/models")
    def get_models(request: Request) -> dict[str, Any]:
        return rt(request).models.masked()

    @app.get("/api/settings/models/catalog")
    def get_models_catalog(request: Request) -> dict[str, Any]:
        return rt(request).models.catalog()

    @app.get("/api/settings/document")
    def get_settings_document(request: Request) -> dict[str, Any]:
        registry = rt(request).models
        return {
            "models_file": str(registry.models_file),
            "credentials_file": str(registry.credentials.path),
            "open_supported": sys.platform.startswith("win") or sys.platform == "darwin" or bool(os.environ.get("DISPLAY")),
        }

    @app.post("/api/settings/open-document")
    def open_settings_document(request: Request) -> dict[str, Any]:
        registry = rt(request).models
        path = registry.models_file
        if not path.exists():
            registry.save()
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(path))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=f"无法打开配置文件：{exc}") from exc
        return {"ok": True, "path": str(path)}

    @app.get("/api/settings/credentials")
    def get_credentials(request: Request) -> dict[str, Any]:
        refs_raw = request.query_params.get("refs") or ""
        refs = [part.strip() for part in refs_raw.split(",") if part.strip()]
        if len(refs) > 64:
            raise HTTPException(status_code=400, detail="一次最多查询 64 个凭据引用")
        store = rt(request).models.credentials
        out: dict[str, Any] = {}
        try:
            for ref in refs:
                out[ref] = store.describe(ref)
        except CredentialError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return out

    @app.put("/api/settings/providers/{provider_id}")
    async def put_provider(provider_id: str, request: Request) -> dict[str, Any]:
        body = await request.json()
        models_raw = body.get("models") or []
        payload: dict[str, Any] = {
            "id": provider_id,
            "name": str(body.get("name") or provider_id),
            "base_url": str(body.get("base_url") or ""),
            "models": models_raw,
        }
        if body.get("protocol") is not None:
            payload["protocol"] = body.get("protocol")
        elif body.get("type") is not None:
            payload["type"] = body.get("type")
        if body.get("api_key_env") not in (None, ""):
            payload["api_key_env"] = str(body.get("api_key_env")).strip()
        if isinstance(body.get("retry_policy"), dict):
            payload["retry_policy"] = body.get("retry_policy")
        if isinstance(body.get("headers"), dict):
            payload["headers"] = {str(k): str(v) for k, v in body["headers"].items()}
        try:
            provider = ProviderConfig.model_validate(payload)
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)[:400]) from exc
        api_key = body.get("api_key")
        key: str | None = api_key.strip() if isinstance(api_key, str) and api_key.strip() else None
        registry = rt(request).models
        try:
            registry.upsert_provider(
                provider,
                key,
                clear_api_key=bool(body.get("clear_api_key")),
                expected_revision=_revision(body.get("revision")),
            )
        except SettingsConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except CredentialError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return registry.masked()

    @app.delete("/api/settings/providers/{provider_id}")
    async def delete_provider(provider_id: str, request: Request) -> dict[str, Any]:
        body: dict[str, Any] = {}
        try:
            raw = await request.body()
            if raw:
                body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        revision_raw = body.get("revision") if isinstance(body, dict) else None
        if revision_raw is None:
            revision_raw = request.query_params.get("revision")
        registry = rt(request).models
        try:
            deleted = registry.delete_provider(provider_id, expected_revision=_revision(revision_raw))
        except SettingsConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if not deleted:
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
        elif provider is not None:
            key = registry._key_for_provider(provider)
        else:
            key = registry.secrets.get(provider_id, "")
        return await test_connection(base_url, key)

    @app.post("/api/settings/discover")
    async def discover_provider_models(request: Request) -> dict[str, Any]:
        body = await request.json()
        registry = rt(request).models
        pid = str(body.get("provider_id") or "").strip()
        provider = registry.get_provider(pid) if pid else None
        base_url = str(body.get("base_url") or (provider.base_url if provider else "") or "").strip()
        if not base_url:
            raise HTTPException(status_code=400, detail="缺少 Base URL")
        protocol = str(
            body.get("protocol") or (provider.protocol.value if provider else "openai-completions")
        )
        api_key = body.get("api_key")
        if isinstance(api_key, str) and api_key.strip():
            key = api_key.strip()
        elif provider is not None:
            key = registry._key_for_provider(provider)
        elif isinstance(body.get("api_key_env"), str) and body["api_key_env"].strip():
            try:
                key = registry.credentials.resolve(body["api_key_env"].strip())
            except CredentialError:
                key = ""
        else:
            key = ""
        try:
            timeout = float(body.get("timeout") or 10.0)
        except (TypeError, ValueError):
            timeout = 10.0
        return await discover_models(base_url, key, protocol=protocol, timeout=timeout)

    @app.put("/api/settings/default-model")
    async def set_default_model(request: Request) -> dict[str, Any]:
        body = await request.json()
        model_id = body.get("model_id")
        registry = rt(request).models
        try:
            registry.set_default_model(
                str(model_id) if model_id else None,
                expected_revision=_revision(body.get("revision")),
            )
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except SettingsConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return registry.masked()

    @app.put("/api/settings/auxiliary/{task}")
    async def put_auxiliary_model(task: str, request: Request) -> dict[str, Any]:
        body = await request.json()
        registry = rt(request).models
        try:
            return registry.set_auxiliary(
                task,
                {
                    "model": str(body.get("model") or "automatic"),
                    "provider": body.get("provider") or None,
                    "reasoning_effort": body.get("reasoning_effort") or None,
                },
                expected_revision=_revision(body.get("revision")),
            )
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)[:400]) from exc
        except SettingsConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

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

    @app.websocket("/ws/supervisor")
    async def ws_supervisor(websocket: WebSocket) -> None:
        runtime: Runtime = websocket.app.state.runtime
        await websocket.accept()
        await runtime.manager.connect("__supervisor__", websocket)
        try:
            await websocket.send_json({"type": "snapshot", "state": runtime.supervisor_snapshot()})
            while True:
                await websocket.receive_text()
        except (WebSocketDisconnect, StarletteWSDisconnect, RuntimeError, ValueError):
            pass
        finally:
            await runtime.manager.disconnect("__supervisor__", websocket)

    # ---- static web UI (built by `cd web && npm run build`) ----------
    if (WEB_DIST / "index.html").exists():
        app.mount("/", StaticFiles(directory=str(WEB_DIST), html=True), name="web")

    @app.exception_handler(RuntimeError)
    async def runtime_error_handler(request: Request, exc: RuntimeError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    return app


app = None  # uvicorn factory / CLI creates via create_app(...)
