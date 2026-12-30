"""Server runtime: workspace store, room engines, WebSocket broadcast."""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from starlette.websockets import WebSocket

from coco import DISPLAY_NAME
from coco.appconfig import ModelRegistry
from coco.core.config import GroupConfig, RoleCard
from coco.core.demo import demo_group
from coco.core.engine import RoomEngine
from coco.core.store import WorkspaceStore
from coco.core.supervisor import SupervisorEngine
from coco.workspace import init_workspace
from coco.workspace_registry import WorkspaceRegistry

Snapshot = dict[str, Any]


def _is_system_temp_dir(path: Path) -> bool:
    try:
        root = Path(tempfile.gettempdir()).resolve()
        target = Path(path).expanduser().resolve()
        return target == root or target.is_relative_to(root)
    except OSError:
        return False


class ConnectionManager:
    def __init__(self) -> None:
        self._conns: dict[str, set[WebSocket]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def connect(self, group_id: str, ws: WebSocket) -> None:
        self._conns.setdefault(group_id, set()).add(ws)
        self._locks.setdefault(group_id, asyncio.Lock())

    async def disconnect(self, group_id: str, ws: WebSocket) -> None:
        self._conns.get(group_id, set()).discard(ws)

    @staticmethod
    async def send(ws: WebSocket, payload: dict[str, Any]) -> None:
        try:
            await ws.send_json(payload)
        except Exception:  # noqa: BLE001
            pass

    async def broadcast(self, group_id: str, payload: dict[str, Any]) -> None:
        lock = self._locks.setdefault(group_id, asyncio.Lock())
        async with lock:
            for ws in list(self._conns.get(group_id, set())):
                try:
                    await ws.send_json(payload)
                except Exception:  # noqa: BLE001
                    self._conns.get(group_id, set()).discard(ws)


class Runtime:
    def __init__(
        self,
        workspace_root: str | Path | None = None,
        *,
        demo: bool = False,
        models: ModelRegistry | None = None,
        debounce: float = 0.6,
    ) -> None:
        self.demo = demo
        self.debounce = debounce
        self.store: WorkspaceStore | None = None
        root: Path | None = None
        if not demo:
            root = Path(workspace_root or Path.cwd()).expanduser().resolve()
            self.store = WorkspaceStore(root)
            if not self.store.initialized:
                raise RuntimeError(
                    f"工作空间未初始化：{self.store.layout.coco_dir}（先在项目目录运行 `coco init`）"
                )
        if models is not None:
            self.models = models
        elif demo:
            # Demo mode never reads or writes the user's real ~/.coco settings.
            self.models = ModelRegistry(Path(tempfile.mkdtemp(prefix="coco-demo-")))
        else:
            self.models = ModelRegistry.load(project_root=root)
        self.engines: dict[str, RoomEngine] = {}
        self.manager = ConnectionManager()
        self._models_injected = models is not None
        self._supervisors: dict[str, SupervisorEngine] = {}
        self._active_workspace_id: str | None = None
        self.registry = WorkspaceRegistry(self.models.home)
        if demo:
            self.supervisor = SupervisorEngine(None, self.models, demo=True)
            self.supervisor.add_listener(self._make_supervisor_listener(self.supervisor))
        else:
            assert root is not None
            store = self.store or WorkspaceStore(root)
            entry = self.registry.find_by_path(root)
            if entry is None:
                entry = self.registry.add(store.workspace_name(), root)
            self.registry.set_active(entry["id"])
            self._active_workspace_id = entry["id"]
            self.supervisor = self._supervisor_for(root)
            self.scan_sibling_workspaces()

    @property
    def active_workspace_id(self) -> str | None:
        return self._active_workspace_id

    def _groups(self) -> list[GroupConfig]:
        if self.demo:
            return [demo_group()]
        if self.store is None:
            return []
        return self.store.list_groups()

    def group_list(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for group in self._groups():
            working = 0
            engine = self.engines.get(group.id)
            if engine is None and self.demo:
                engine = self.get_engine(group.id)
            if engine is not None:
                working = sum(1 for inst in engine.state.instances.values() if inst.working)
            rows.append(
                {
                    "id": group.id,
                    "name": group.name,
                    "goal": group.goal,
                    "role_count": len(group.role_cards),
                    "working_count": working,
                }
            )
        return rows

    def workspace_info(self) -> dict[str, Any]:
        name = f"{DISPLAY_NAME} demo" if self.demo else (self.store.workspace_name() if self.store else "")
        return {
            "name": name,
            "demo": self.demo,
            "groups": self.group_list(),
            "model_configured": self.demo or self.models.resolve(None) is not None,
            "default_model": "demo" if self.demo else self.models.config.default_model,
        }

    def get_engine(self, group_id: str) -> RoomEngine | None:
        if group_id in self.engines:
            return self.engines[group_id]
        if self.demo:
            if group_id != "default":
                return None
            engine = RoomEngine(None, "default", self.models, demo=True, debounce=self.debounce)
        else:
            if self.store is None or self.store.get_group(group_id) is None:
                return None
            engine = RoomEngine(self.store, group_id, self.models, debounce=self.debounce)
        engine.add_listener(self._make_listener(group_id))
        self.engines[group_id] = engine
        return engine

    def _make_listener(self, group_id: str):
        def _on_snapshot(snapshot: Snapshot) -> None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(self.manager.broadcast(group_id, {"type": "snapshot", "room": snapshot}))

        return _on_snapshot

    def _make_supervisor_listener(self, engine: SupervisorEngine):
        def _on_snapshot(snapshot: dict[str, Any]) -> None:
            if self.supervisor is not engine:
                return
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            payload = {"type": "snapshot", "state": self.decorate_supervisor(snapshot)}
            loop.create_task(self.manager.broadcast("__supervisor__", payload))

        return _on_snapshot

    @staticmethod
    def _path_key(root: Path) -> str:
        try:
            return os.path.normcase(str(root.expanduser().resolve()))
        except OSError:
            return os.path.normcase(str(root))

    def _supervisor_for(self, root: Path) -> SupervisorEngine:
        key = self._path_key(root)
        engine = self._supervisors.get(key)
        if engine is None:
            engine = SupervisorEngine(root, self.models, demo=False)
            engine.add_listener(self._make_supervisor_listener(engine))
            self._supervisors[key] = engine
        return engine

    def workspaces_payload(self) -> list[dict[str, Any]]:
        if self.demo:
            return []
        active = self._active_workspace_id
        rows: list[dict[str, Any]] = []
        for row in self.registry.list():
            root = Path(str(row.get("path") or "")).expanduser()
            conversations: list[dict[str, Any]] = []
            if root.is_dir():
                engine = self._supervisor_for(root)
                conversations = engine.task_summaries()
            rows.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "path": row["path"],
                    "active": row["id"] == active,
                    "conversations": conversations,
                }
            )
        return rows

    def decorate_supervisor(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        out = dict(snapshot)
        workspace = dict(out.get("workspace") or {})
        if self.demo:
            workspace["id"] = "demo"
            workspace["path"] = ""
            out["workspaces"] = [
                {
                    "id": "demo",
                    "name": "演示模式",
                    "path": "",
                    "active": True,
                    "conversations": list(out.get("tasks") or []),
                }
            ]
            out["active_workspace_id"] = "demo"
        else:
            active = self._active_workspace_id
            if active is None:
                workspace = {"id": None, "name": "", "demo": False, "root": "", "path": ""}
            else:
                entry = self.registry.get(active) or {}
                workspace["id"] = active
                workspace["demo"] = False
                workspace["root"] = str(entry.get("path") or workspace.get("root") or "")
                workspace["path"] = workspace["root"]
                if entry.get("name"):
                    workspace["name"] = entry["name"]
            out["workspaces"] = self.workspaces_payload()
            out["active_workspace_id"] = active
        out["workspace"] = workspace
        return out

    def supervisor_snapshot(self) -> dict[str, Any]:
        return self.decorate_supervisor(self.supervisor.snapshot())

    def _reload_models(self, root: Path) -> None:
        if self._models_injected:
            return
        self.models = ModelRegistry.load(project_root=root)
        for engine in self._supervisors.values():
            engine.models = self.models

    def _broadcast_supervisor(self, snap: dict[str, Any]) -> None:
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.manager.broadcast("__supervisor__", {"type": "snapshot", "state": snap}))
        except RuntimeError:
            pass

    def _blank_supervisor(self) -> SupervisorEngine:
        engine = SupervisorEngine(None, self.models, demo=False)
        engine.add_listener(self._make_supervisor_listener(engine))
        return engine

    async def _activate_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        root = Path(entry["path"]).expanduser().resolve()
        store = WorkspaceStore(root)
        if not store.initialized:
            raise ValueError(f"工作空间未初始化：{store.layout.coco_dir}（请先运行 coco init）")
        self._reload_models(root)
        self.registry.set_active(entry["id"])
        self._active_workspace_id = entry["id"]
        self.store = store
        self.engines = {}
        self.supervisor = self._supervisor_for(root)
        snap = self.supervisor_snapshot()
        self._broadcast_supervisor(snap)
        return snap

    async def add_workspace(self, path: str, name: str | None = None) -> dict[str, Any]:
        if self.demo:
            raise ValueError("演示模式不支持新增工作空间")
        raw = str(path or "").strip()
        if not raw:
            raise ValueError("请填写工作空间文件夹路径")
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            raise ValueError("请填写完整路径（例如 D:\\projects\\my-project）")
        root = candidate.resolve()
        if root.exists() and not root.is_dir():
            raise ValueError("这个路径是文件，不是文件夹")
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValueError(f"无法创建文件夹：{exc}") from exc
        store = WorkspaceStore(root)
        explicit = (name or "").strip()
        if not store.initialized:
            try:
                init_workspace(root, name=explicit or root.name)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"初始化工作空间失败：{exc}") from exc
            store = WorkspaceStore(root)
        display = store.workspace_name() if store.initialized else (explicit or root.name)
        entry = self.registry.find_by_path(root)
        if entry is None:
            entry = self.registry.add(display or explicit or root.name, root)
        return await self._activate_entry(entry)

    async def rename_workspace(self, workspace_id: str, name: str) -> dict[str, Any]:
        if self.demo:
            raise ValueError("演示模式不支持重命名工作空间")
        entry = self.registry.get(workspace_id)
        if entry is None:
            raise ValueError("找不到这个工作空间")
        clean = (name or "").strip()
        if not clean:
            raise ValueError("工作空间名称不能为空")
        try:
            updated = self.registry.rename(workspace_id, clean)
        except KeyError as exc:
            raise ValueError("找不到这个工作空间") from exc
        root = Path(str(entry.get("path") or "")).expanduser()
        store = WorkspaceStore(root)
        if store.initialized:
            try:
                store.set_workspace_name(updated["name"])
            except OSError as exc:
                raise ValueError(f"保存工作空间名称失败：{exc}") from exc
        snap = self.supervisor_snapshot()
        self._broadcast_supervisor(snap)
        return snap

    async def open_workspace(self, workspace_id: str, task_id: str | None = None) -> dict[str, Any]:
        if self.demo:
            if workspace_id != "demo":
                raise ValueError("演示模式不支持切换工作空间")
            if task_id:
                await self.supervisor.activate_task(task_id)
            snap = self.supervisor_snapshot()
            self._broadcast_supervisor(snap)
            return snap
        entry = self.registry.get(workspace_id)
        if entry is None:
            raise ValueError("找不到这个工作空间")
        root = Path(str(entry.get("path") or "")).expanduser().resolve()
        if not root.is_dir():
            raise ValueError("工作空间目录不存在")
        if workspace_id != self._active_workspace_id:
            await self._activate_entry(entry)
        if task_id:
            await self.supervisor.activate_task(task_id)
        snap = self.supervisor_snapshot()
        self._broadcast_supervisor(snap)
        return snap

    def scan_sibling_workspaces(self) -> bool:
        if self.demo:
            return False
        changed = False
        for row in list(self.registry.list()):
            if row["id"] == self._active_workspace_id:
                continue
            try:
                exists = Path(str(row.get("path") or "")).expanduser().is_dir()
            except OSError:
                exists = False
            if not exists:
                try:
                    self.registry.remove(row["id"])
                    changed = True
                except KeyError:
                    pass
        parents: set[Path] = set()
        for row in self.registry.list():
            root = Path(str(row.get("path") or "")).expanduser()
            try:
                root = root.resolve()
            except OSError:
                continue
            if not root.is_dir() or not (root / ".coco" / "workspace.yaml").is_file():
                continue
            parent = root.parent
            if _is_system_temp_dir(parent):
                continue
            parents.add(parent)
        for parent in sorted(parents):
            try:
                children = sorted(parent.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue
            for child in children:
                if child.name.startswith(".") or child.is_symlink():
                    continue
                try:
                    if not child.is_dir():
                        continue
                    if self.registry.find_by_path(child) is not None:
                        continue
                    if not (child / ".coco" / "workspace.yaml").is_file():
                        continue
                except OSError:
                    continue
                self.registry.add(child.name, child)
                changed = True
        return changed

    def _engine_for_workspace_id(self, workspace_id: str) -> SupervisorEngine:
        if self.demo:
            if workspace_id != "demo":
                raise ValueError("找不到这个工作空间")
            return self.supervisor
        entry = self.registry.get(workspace_id)
        if entry is None:
            raise ValueError("找不到这个工作空间")
        root = Path(str(entry.get("path") or "")).expanduser()
        if not root.is_dir():
            raise ValueError("工作空间目录不存在")
        return self._supervisor_for(root)

    async def rename_conversation(self, workspace_id: str, task_id: str, title: str) -> dict[str, Any]:
        engine = self._engine_for_workspace_id(workspace_id)
        await engine.rename_task(task_id, title)
        snap = self.supervisor_snapshot()
        self._broadcast_supervisor(snap)
        return snap

    async def archive_conversation(self, workspace_id: str, task_id: str) -> dict[str, Any]:
        engine = self._engine_for_workspace_id(workspace_id)
        await engine.archive_task(task_id)
        snap = self.supervisor_snapshot()
        self._broadcast_supervisor(snap)
        return snap

    async def delete_conversation(self, workspace_id: str, task_id: str) -> dict[str, Any]:
        engine = self._engine_for_workspace_id(workspace_id)
        await engine.delete_task(task_id)
        snap = self.supervisor_snapshot()
        self._broadcast_supervisor(snap)
        return snap

    async def scan_workspaces(self) -> dict[str, Any]:
        if self.demo:
            raise ValueError("演示模式不支持扫描工作空间")
        changed = self.scan_sibling_workspaces()
        snap = self.supervisor_snapshot()
        if changed:
            self._broadcast_supervisor(snap)
        return snap

    async def delete_workspace(self, workspace_id: str) -> dict[str, Any]:
        if self.demo:
            raise ValueError("演示模式不支持删除工作空间")
        entry = self.registry.get(workspace_id)
        if entry is None:
            raise ValueError("找不到这个工作空间")
        root = Path(str(entry.get("path") or "")).expanduser()
        is_active = workspace_id == self._active_workspace_id
        target = self._supervisors.pop(self._path_key(root), None)
        if target is not None:
            await target.stop()
        elif is_active and self.supervisor is not None:
            await self.supervisor.stop()
        if is_active:
            for engine in list(self.engines.values()):
                await engine.stop()
            self.engines = {}
        try:
            self.registry.remove(workspace_id)
        except KeyError as exc:
            raise ValueError("找不到这个工作空间") from exc
        if is_active:
            self._active_workspace_id = None
            self.store = None
            self.supervisor = self._blank_supervisor()
            for remaining in self.registry.list():
                try:
                    return await self._activate_entry(remaining)
                except ValueError:
                    continue
        snap = self.supervisor_snapshot()
        self._broadcast_supervisor(snap)
        return snap

    async def start_engine(self, group_id: str) -> RoomEngine | None:
        engine = self.get_engine(group_id)
        if engine is not None:
            await engine.start()
        return engine

    async def start_all(self) -> None:
        for group in self._groups():
            await self.start_engine(group.id)

    async def shutdown(self) -> None:
        seen: set[int] = set()
        for engine in [self.supervisor, *self._supervisors.values()]:
            if id(engine) in seen:
                continue
            seen.add(id(engine))
            await engine.stop()
        for engine in list(self.engines.values()):
            await engine.stop()

    async def create_group(self, name: str, goal: str = "") -> GroupConfig:
        if self.demo or self.store is None:
            raise ValueError("演示模式不支持新建群")
        return self.store.create_group(name=name, goal=goal)

    async def update_group_settings(self, group_id: str, data: dict[str, Any]) -> dict[str, Any]:
        engine = self.get_engine(group_id)
        if engine is None:
            raise KeyError(f"group not found: {group_id}")
        goal = data.get("goal") if isinstance(data.get("goal"), str) else None
        coco_model = data.get("coco_model") if isinstance(data.get("coco_model"), str) else None
        if coco_model is not None:
            coco_model = coco_model.strip() or "default"
            if coco_model != "default" and self.models.find_entry(coco_model) is None:
                raise ValueError(f"未知模型：{coco_model}")
        kwargs: dict[str, Any] = {"goal": goal, "coco_model": coco_model}
        if "coco_reasoning_effort" in data and isinstance(data.get("coco_reasoning_effort"), str):
            kwargs["coco_reasoning_effort"] = data["coco_reasoning_effort"]
        if "approval_policy" in data and isinstance(data.get("approval_policy"), str):
            kwargs["approval_policy"] = data["approval_policy"]
        if "sandbox_mode" in data and isinstance(data.get("sandbox_mode"), str):
            kwargs["sandbox_mode"] = data["sandbox_mode"]
        if "team_enabled" in data and isinstance(data.get("team_enabled"), bool):
            kwargs["team_enabled"] = data["team_enabled"]
        if "todo_reminder_steps" in data and data.get("todo_reminder_steps") is not None:
            try:
                kwargs["todo_reminder_steps"] = int(data["todo_reminder_steps"])
            except (TypeError, ValueError) as exc:
                raise ValueError("todo_reminder_steps 必须是整数") from exc
        await engine.update_group(**kwargs)
        return {
            "id": engine.group.id,
            "name": engine.group.name,
            "goal": engine.group.goal,
            "coco_model": engine.group.coco_model,
            "coco_reasoning_effort": engine.group.coco_reasoning_effort,
            "approval_policy": engine.group.approval_policy.value,
            "sandbox_mode": engine.group.sandbox_mode.value,
            "team_enabled": engine.group.team_enabled,
            "todo_reminder_steps": engine.group.todo_reminder_steps,
        }

    async def upsert_role(self, role_id: str, data: dict[str, Any], group_id: str) -> RoleCard:
        engine = self.get_engine(group_id)
        if engine is None:
            raise KeyError(f"group not found: {group_id}")
        payload = dict(data)
        payload.pop("group_id", None)
        markdown = payload.pop("markdown", None)
        payload["id"] = role_id
        card = RoleCard.model_validate(payload)
        if self.store is not None:
            self.store.save_role(card)
        if isinstance(markdown, str):
            engine.set_role_markdown(card.id, markdown)
        engine.roles[card.id] = card
        if card.id not in engine.group.role_cards:
            engine.group.role_cards.append(card.id)
        if self.store is not None:
            self.store.save_group(engine.group)
        await engine._refresh()
        return card

    async def handle_ws_command(self, engine: RoomEngine, ws: WebSocket, data: dict[str, Any]) -> None:
        cmd = str(data.get("type", ""))
        try:
            if cmd == "user_message":
                await engine.submit_user_message(str(data.get("text", "")))
            elif cmd == "resolve_approval":
                ok = await engine.resolve_approval(
                    str(data.get("approval_id", "")), str(data.get("decision", ""))
                )
                if not ok:
                    await self.manager.send(ws, {"type": "error", "message": "这个审批已经处理过或不存在。"})
            elif cmd == "resolve_role_card":
                overrides = data.get("overrides") if isinstance(data.get("overrides"), dict) else None
                ok = await engine.resolve_role_card_request(
                    str(data.get("request_id", "")), str(data.get("decision", "")), overrides
                )
                if not ok:
                    await self.manager.send(ws, {"type": "error", "message": "这条岗位卡确认已经处理过或不存在。"})
            elif cmd == "stop_instance":
                ok = await engine.stop_instance(str(data.get("instance_id", "")))
                if not ok:
                    await self.manager.send(ws, {"type": "error", "message": "这个实例不在运行中。"})
            elif cmd == "resolve_plan":
                ok = await engine.resolve_plan(
                    str(data.get("request_id", "")),
                    str(data.get("decision", "")),
                    str(data.get("feedback", "")),
                )
                if not ok:
                    await self.manager.send(ws, {"type": "error", "message": "这条计划审批已经处理过或不存在。"})
            elif cmd == "set_plan_mode":
                await engine.set_plan_mode(bool(data.get("active")), str(data.get("reason", "")))
            elif cmd == "set_approval_policy":
                await engine.set_approval_policy(str(data.get("policy", "")))
            elif cmd == "set_permission_preset":
                await engine.set_permission_preset(str(data.get("preset", "")))
            elif cmd == "compact":
                await engine.submit_user_message("/compact")
            else:
                await self.manager.send(ws, {"type": "error", "message": f"未知命令：{cmd}"})
        except (ValidationError, ValueError, KeyError) as exc:
            await self.manager.send(ws, {"type": "error", "message": str(exc)[:300]})

