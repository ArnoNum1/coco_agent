"""RoomEngine: ledger-backed room state, event-driven coco, worker instances, approvals, memory."""

from __future__ import annotations

import asyncio
import json
import string
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from coco.appconfig import ModelRegistry, ResolvedModel
from coco.core import archive
from coco.core.config import GroupConfig, PermissionMode, RoleCard
from coco.core.demo import build_demo_events, demo_group, demo_role_markdowns, demo_roles
from coco.core.domaintools import DOMAIN_TOOLS, domain_tool_specs
from coco.core.events import Event, EventType, wakes_coco
from coco.core.ledger import EventLedger
from coco.core.llm import LLMError, chat
from coco.core.prompts import (
    COCO_SYSTEM_PROMPT,
    SUMMARY_SYSTEM_PROMPT,
    WORKER_COMPACT_PROMPT,
    worker_system_prompt,
)
from coco.core.room import RoomState, reduce_events
from coco.core.store import WorkspaceStore
from coco.core.tooldefs import COCO_TOOL_SPECS, WORKER_COLLAB_TOOL_SPECS
from coco.core.triggers import CocoScheduler
from coco.core.worktree import WorktreeInfo, create_worktree, remove_worktree, worktree_has_changes

TERMINAL_STATUSES = frozenset({"done", "failed", "stopped"})


def _uid(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


def tokens_from_chars(chars: int) -> int:
    """Cheap token estimate (~0.7 tokens per char for mixed CJK/Latin text)."""
    return max(1, int(chars * 0.7))


class RoomEngine:
    def __init__(
        self,
        store: WorkspaceStore | None = None,
        group_id: str = "default",
        models: ModelRegistry | None = None,
        *,
        demo: bool = False,
        debounce: float = 0.6,
        ask_timeout: float = 120.0,
    ) -> None:
        self.demo = demo
        self.store = store
        self.models = models if models is not None else ModelRegistry.load()
        self.debounce = debounce
        self.ask_timeout = ask_timeout
        self.workspace_root = store.root if store is not None else Path.cwd()
        self.memory_path: Path | None = None
        self.coco_chunks: list[dict[str, Any]] = []
        self.coco_compressed_upto = 0
        self._demo_markdowns: dict[str, str] = {}
        if demo:
            self.group = demo_group()
            self.roles: dict[str, RoleCard] = demo_roles()
            self._demo_markdowns = demo_role_markdowns()
            self.events: list[Event] = build_demo_events()
            self.ledger = EventLedger(None, self.group.id)
        else:
            if store is None:
                raise ValueError("store is required when demo=False")
            group = store.get_group(group_id)
            if group is None:
                raise KeyError(f"group not found: {group_id}")
            self.group = group
            self.roles = {r.id: r for r in store.list_roles()}
            self.ledger = EventLedger(store.layout.runs_dir, group.id)
            self.events = self.ledger.load()
            self.memory_path = store.layout.memory_dir / group.id / "coco_memory.json"
            self._load_coco_memory()
        self._lock = asyncio.Lock()
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self._scheduler: CocoScheduler | None = None
        self._started = False
        self._closed = False
        self._coco_running = False
        self._coco_text_emitted = False
        self._approval_waiters: dict[str, tuple[str, asyncio.Future[bool]]] = {}
        self._answer_waiters: dict[str, asyncio.Future[str]] = {}
        self._instance_tasks: dict[str, asyncio.Task[None]] = {}
        self._bg_tasks: set[asyncio.Task[None]] = set()
        self._worktrees: dict[str, WorktreeInfo] = {}
        self._settled: set[str] = set()
        self._rebuild()
        if not self.demo:
            self._restore_worktrees()

    # ---- lifecycle ---------------------------------------------------
    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        if not self.demo:
            self._scheduler = CocoScheduler(self, debounce=self.debounce)
            self._scheduler.start()

    async def stop(self, timeout: float = 2.0) -> None:
        self._closed = True
        if self._scheduler is not None:
            await self._scheduler.stop()
        instance_tasks = list(self._instance_tasks.values())
        for task in instance_tasks:
            task.cancel()
        for task in list(self._bg_tasks):
            task.cancel()
        for _, fut in list(self._approval_waiters.values()):
            if not fut.done():
                fut.cancel()
        for fut in list(self._answer_waiters.values()):
            if not fut.done():
                fut.cancel()
        if instance_tasks:
            done, pending = await asyncio.wait(instance_tasks, timeout=timeout)
            if done:
                await asyncio.gather(*done, return_exceptions=True)
            for task in pending:
                task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)

    def add_listener(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[dict[str, Any]], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _notify(self, snapshot: dict[str, Any]) -> None:
        for callback in list(self._listeners):
            try:
                callback(snapshot)
            except Exception:  # noqa: BLE001
                pass

    def _rebuild(self) -> None:
        group_dict = {
            "id": self.group.id,
            "name": self.group.name,
            "goal": self.group.goal,
            "role_cards": list(self.group.role_cards),
            "coco_model": self.group.coco_model or "default",
        }
        self.state: RoomState = reduce_events(self.events, group_dict)

    def _restore_worktrees(self) -> None:
        for inst in self.state.instances.values():
            if not inst.worktree or not inst.branch:
                continue
            path = Path(self.workspace_root) / inst.worktree
            if path.exists():
                self._worktrees[inst.id] = WorktreeInfo(path=path, branch=inst.branch, rel_path=inst.worktree)

    def _get_role_markdown(self, role_id: str) -> str:
        if self.demo:
            return self._demo_markdowns.get(role_id, "")
        if self.store is not None:
            return self.store.read_role_markdown(role_id)
        return ""

    def set_role_markdown(self, role_id: str, markdown: str) -> None:
        if self.demo:
            self._demo_markdowns[role_id] = markdown
        elif self.store is not None:
            self.store.save_role_markdown(role_id, markdown)

    def roles_payload(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for rid in self.group.role_cards:
            card = self.roles.get(rid)
            if card is None:
                continue
            row = card.model_dump(mode="json")
            row["markdown"] = self._get_role_markdown(card.id)
            rows.append(row)
        return rows

    def snapshot(self) -> dict[str, Any]:
        snap = self.state.to_dict(self.roles_payload())
        snap["demo"] = self.demo
        snap["workspace"] = self.store.workspace_name() if self.store is not None else "coco_agent demo"
        snap["model_configured"] = self.demo or self.models.resolve(None) is not None
        snap["default_model"] = "demo" if self.demo else self.models.config.default_model
        return snap

    async def _emit(
        self,
        event_type: EventType,
        actor: str = "system",
        payload: dict[str, Any] | None = None,
        *,
        notify: bool = True,
    ) -> Event:
        async with self._lock:
            event = Event(
                seq=len(self.events) + 1,
                group_id=self.group.id,
                type=event_type,
                actor=actor,
                payload=payload or {},
            )
            self.events.append(event)
            if self.store is not None:
                self.ledger.append(event)
            self._rebuild()
            snap = self.snapshot()
        self._notify(snap)
        if notify and not self.demo and wakes_coco(event_type) and self._scheduler is not None:
            self._scheduler.notify()
        return event

    async def _refresh(self) -> None:
        async with self._lock:
            self._rebuild()
            snap = self.snapshot()
        self._notify(snap)

    # ---- owner commands ----------------------------------------------
    async def submit_user_message(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        await self._emit(EventType.USER_MESSAGE, "owner", {"text": text})
        if self.demo:
            task = asyncio.create_task(self._demo_reply())
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)

    async def _demo_reply(self) -> None:
        await asyncio.sleep(0.55)
        if self._closed:
            return
        await self._emit(
            EventType.COCO_MESSAGE,
            "coco",
            {"text": "收到，我看一下，稍后安排。（演示模式）"},
            notify=False,
        )

    async def resolve_approval(self, approval_id: str, decision: str) -> bool:
        approval = self.state.approvals.get(approval_id)
        if approval is None or approval.get("status") != "pending":
            return False
        decision = "approved" if decision == "approved" else "rejected"
        await self._emit(EventType.APPROVAL_RESOLVED, "owner", {"id": approval_id, "decision": decision})
        waiter = self._approval_waiters.pop(approval_id, None)
        if waiter is not None and not waiter[1].done():
            waiter[1].set_result(decision == "approved")
        return True

    async def resolve_role_card_request(
        self,
        request_id: str,
        decision: str,
        overrides: dict[str, Any] | None = None,
    ) -> bool:
        req = self.state.role_requests.get(request_id)
        if req is None or req.get("status") != "pending":
            return False
        if decision != "approved":
            await self._emit(EventType.ROLE_CARD_RESOLVED, "owner", {"id": request_id, "decision": "rejected"})
            return True
        draft = dict(req.get("draft") or {})
        mode = str(req.get("mode") or "create")
        markdown = str(req.get("markdown") or "")
        if overrides and isinstance(overrides.get("markdown"), str):
            markdown = str(overrides["markdown"])
        for key in ("permission_mode", "model", "max_concurrent", "name"):
            if overrides and overrides.get(key) not in (None, ""):
                draft[key] = overrides[key]
        card = RoleCard.model_validate(draft)
        existing = self.roles.get(card.id)
        if mode == "update":
            if existing is None:
                raise ValueError(f"要修改的岗位卡不存在：{card.id}")
        elif existing is not None:
            raise ValueError(f"岗位卡 id 已存在：{card.id}")
        self.roles[card.id] = card
        if self.store is not None:
            self.store.save_role(card)
        self.set_role_markdown(card.id, markdown)
        if card.id not in self.group.role_cards:
            self.group.role_cards.append(card.id)
        if self.store is not None:
            self.store.save_group(self.group)
        await self._emit(
            EventType.ROLE_CARD_RESOLVED,
            "owner",
            {"id": request_id, "decision": "approved", "role_id": card.id, "mode": mode},
        )
        return True

    async def upsert_role_card(self, card_data: dict[str, Any]) -> RoleCard:
        card = RoleCard.model_validate(card_data)
        self.roles[card.id] = card
        if self.store is not None:
            self.store.save_role(card)
        if card.id not in self.group.role_cards:
            self.group.role_cards.append(card.id)
        if self.store is not None:
            self.store.save_group(self.group)
        await self._refresh()
        return card

    async def update_group(self, *, goal: str | None = None, coco_model: str | None = None) -> GroupConfig:
        if goal is not None:
            self.group.goal = goal.strip()
        if coco_model is not None:
            self.group.coco_model = coco_model.strip() or "default"
        if self.store is not None:
            self.store.save_group(self.group)
        await self._refresh()
        return self.group

    async def stop_instance(self, instance_id: str) -> bool:
        inst = self.state.instances.get(instance_id)
        if inst is None or inst.status in TERMINAL_STATUSES:
            return False
        task = self._instance_tasks.pop(instance_id, None)
        if task is not None:
            task.cancel()
        for aid, (iid, fut) in list(self._approval_waiters.items()):
            if iid == instance_id:
                self._approval_waiters.pop(aid, None)
                if not fut.done():
                    fut.cancel()
                if self.state.approvals.get(aid, {}).get("status") == "pending":
                    await self._emit(EventType.APPROVAL_RESOLVED, "owner", {"id": aid, "decision": "rejected"})
        waiter = self._answer_waiters.pop(instance_id, None)
        if waiter is not None and not waiter.done():
            waiter.cancel()
        await self._finish_instance(instance_id, "stopped")
        return True

    # ---- scheduler / coco --------------------------------------------
    async def _on_coco_error(self, exc: Exception) -> None:
        await self._emit(
            EventType.SYSTEM_NOTICE,
            "system",
            {"text": f"coco 处理失败：{exc}"},
            notify=False,
        )

    def _load_coco_memory(self) -> None:
        if self.memory_path is not None and self.memory_path.exists():
            try:
                data = json.loads(self.memory_path.read_text(encoding="utf-8"))
                self.coco_chunks = list(data.get("chunks") or [])
                self.coco_compressed_upto = int(data.get("compressed_upto") or 0)
            except (OSError, ValueError):
                self.coco_chunks = []
                self.coco_compressed_upto = 0

    def _save_coco_memory(self) -> None:
        if self.memory_path is None:
            return
        self.memory_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"compressed_upto": self.coco_compressed_upto, "chunks": self.coco_chunks}
        self.memory_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _format_transcript(messages: list[dict[str, Any]]) -> str:
        if not messages:
            return "（无）"
        return "\n".join(f"[#{m['seq']} {m['actor']}] {m['text']}" for m in messages)

    def _coco_hot_messages(self) -> list[dict[str, Any]]:
        return [
            m
            for m in archive.visible_messages(self.events)
            if m["seq"] > self.coco_compressed_upto and m["type"] != EventType.SYSTEM_NOTICE.value
        ]

    async def _summarize(self, text: str, model: ResolvedModel, system_prompt: str) -> str:
        piece = text[:12000]
        try:
            reply = await chat(
                model,
                [{"role": "system", "content": system_prompt}, {"role": "user", "content": piece}],
                None,
            )
            out = reply.content.strip()
            if out:
                return out[:1200]
        except Exception:  # noqa: BLE001
            pass
        flat = " ".join(piece.split())
        return (flat[:600] + ("…" if len(flat) > 600 else "")) or "（无内容）"

    async def _ensure_coco_context(self, model: ResolvedModel) -> None:
        threshold = int(model.model.context_window * 0.75)
        for _ in range(4):
            hot = self._coco_hot_messages()
            transcript = self._format_transcript(hot)
            chunks_len = sum(len(str(c.get("summary", ""))) for c in self.coco_chunks)
            total = (
                len(COCO_SYSTEM_PROMPT)
                + len(self.state.state_brief)
                + len(transcript)
                + chunks_len
                + 1800
            )
            if tokens_from_chars(total) <= threshold or len(hot) <= 4:
                return
            keep = max(4, len(hot) // 2)
            chunk_msgs = hot[:-keep]
            if len(chunk_msgs) < 2:
                return
            summary = await self._summarize(
                self._format_transcript(chunk_msgs), model, SUMMARY_SYSTEM_PROMPT
            )
            chunk = {
                "id": _uid("chunk"),
                "from_seq": chunk_msgs[0]["seq"],
                "to_seq": chunk_msgs[-1]["seq"],
                "message_ids": [m["id"] for m in chunk_msgs],
                "summary": summary,
                "created_at": datetime.now(UTC).isoformat(),
            }
            self.coco_chunks.append(chunk)
            self.coco_compressed_upto = int(chunk_msgs[-1]["seq"])
            self._save_coco_memory()

    def _available_models_text(self) -> str:
        lines: list[str] = []
        default_id = self.models.config.default_model
        for provider in self.models.config.providers:
            for model in provider.models:
                if not model.enabled:
                    continue
                tag = "（默认）" if model.id == default_id else ""
                lines.append(f"- {model.id} | 上下文窗口 {model.context_window}{tag}")
        return "\n".join(lines) or "（暂无已启用模型）"

    def _build_coco_messages(self) -> list[dict[str, str]]:
        hot = self._coco_hot_messages()
        role_lines: list[str] = []
        for rid in self.group.role_cards:
            r = self.roles.get(rid)
            if r is not None:
                role_lines.append(
                    f"- {r.id} | {r.name} | 并发上限 {r.max_concurrent} | 权限 {r.permission_mode.value} | {r.summary}"
                )
        inst_lines: list[str] = []
        kept_lines: list[str] = []
        for inst in self.state.instances.values():
            if inst.working:
                line = f"- {inst.id} | {inst.display_name} | {inst.status} | 任务：{inst.task}"
                if inst.todo:
                    todo_text = "；".join(f"[{t['s']}] {t['t']}" for t in inst.todo[:8])
                    line += f" | 待办：{todo_text}"
                if inst.branch:
                    line += f" | worktree：{inst.branch}（{inst.worktree}）"
                inst_lines.append(line)
            elif inst.worktree and inst.branch:
                kept_lines.append(f"- {inst.id} | {inst.display_name} | {inst.branch} | {inst.worktree} | 任务：{inst.task}")
        chunk_lines = [
            f"[{c['id']} #{c['from_seq']}-#{c['to_seq']}] {c['summary']}" for c in self.coco_chunks
        ]
        system = "\n\n".join(
            [
                COCO_SYSTEM_PROMPT.strip(),
                f"## 群信息\n群名：{self.group.name}\n群公告/目标：{self.group.goal or '（空）'}",
                f"## 群状态简报\n{self.state.state_brief or '（空）'}",
                "## 可用模型（id | 上下文窗口 | 是否默认；岗位卡 model 可填这些 id 或 default）\n" + self._available_models_text(),
                "## 团队岗位卡（id | 岗位名 | 并发上限 | 权限 | 简介）\n" + ("\n".join(role_lines) or "（暂无）"),
                "## 正在工作的实例（id | 显示名 | 状态 | 任务 | 待办 | worktree）\n" + ("\n".join(inst_lines) or "（无）"),
                "## 已保留改动的 worktree（可让评审等新实例通过 spawn_instance 的 worktree 参数复用）\n" + ("\n".join(kept_lines) or "（无）"),
                "## 已压缩的早期群聊摘要（原文冻结在档案里，可用消息序号回查）\n" + ("\n".join(chunk_lines) or "（暂无）"),
            ]
        )
        user = (
            "群聊最新记录（未压缩部分，按时间顺序）：\n"
            + self._format_transcript(hot)
            + "\n\n请审视并决定下一步：可调用工具；也可直接输出一条群消息；如果无需动作，保持沉默（不调用工具、不输出内容）。"
        )
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    async def run_coco_appraisal(self) -> None:
        if self.demo or self._closed or self._coco_running:
            return
        self._coco_running = True
        self._coco_text_emitted = False
        try:
            model = self.models.resolve(self.group.coco_model or "default")
            if model is None:
                if (
                    self.group.coco_model
                    and self.group.coco_model != "default"
                    and self.models.resolve(None) is not None
                ):
                    hint = f"coco 指定的模型「{self.group.coco_model}」不可用：请在「群信息 → coco 模型」改回 default 或启用该模型。"
                else:
                    hint = "还没有配置模型：请点左下角「设置 → 模型配置」添加服务商和默认模型。"
                if not self.state.messages or self.state.messages[-1].get("text") != hint:
                    await self._emit(EventType.COCO_MESSAGE, "coco", {"text": hint}, notify=False)
                return
            await self._ensure_coco_context(model)
            messages: list[dict[str, Any]] = self._build_coco_messages()
            for _ in range(4):
                reply = await chat(model, messages, COCO_TOOL_SPECS)
                if not reply.tool_calls:
                    if reply.content.strip() and not self._coco_text_emitted:
                        await self._emit(EventType.COCO_MESSAGE, "coco", {"text": reply.content.strip()}, notify=False)
                        self._coco_text_emitted = True
                    break
                messages.append(
                    {
                        "role": "assistant",
                        "content": reply.content or None,
                        "tool_calls": [
                            {
                                "id": c["id"],
                                "type": "function",
                                "function": {
                                    "name": c["name"],
                                    "arguments": json.dumps(c["arguments"], ensure_ascii=False),
                                },
                            }
                            for c in reply.tool_calls
                        ],
                    }
                )
                for call in reply.tool_calls:
                    result = await self._exec_coco_tool(call["name"], call["arguments"])
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": str(result)[:4000]})
        finally:
            self._coco_running = False

    def _next_task_id(self, items: list[dict[str, Any]]) -> str:
        used = {str(t.get("id", "")) for t in items}
        n = len(items) + 1
        while f"task-{n}" in used:
            n += 1
        return f"task-{n}"

    def _exec_read_tool(self, name: str, args: dict[str, Any]) -> str | None:
        if name == "search_history":
            query = str(args.get("query", "")).strip()
            try:
                limit = max(1, min(int(args.get("limit") or 5), 10))
            except (TypeError, ValueError):
                limit = 5
            hits = archive.search_history(self.events, query, limit=limit)
            if not hits:
                return "历史档案里没有找到相关消息。"
            return "\n".join(
                f"id={h['id']} seq={h['seq']} [{h['actor']}] {h['snippet']}" for h in hits
            )
        if name == "read_history":
            message_id = args.get("message_id")
            try:
                limit = max(1, min(int(args.get("limit") or 3), 10))
            except (TypeError, ValueError):
                limit = 3
            rows = archive.read_history(
                self.events,
                message_id=str(message_id) if message_id else None,
                limit=limit,
            )
            if not rows:
                return "历史档案里没有找到这条消息。"
            return "\n".join(f"[#{r['seq']} {r['actor']}] {r['text'][:800]}" for r in rows)
        if name == "read_group_state":
            tasks = "\n".join(
                f"- {t['title']}（{t['by']} · {t['status']}）" for t in self.state.tasks()
            ) or "（无）"
            return (
                f"群名：{self.group.name}\n目标：{self.group.goal or '（空）'}\n"
                f"coco 模型：{self.group.coco_model or 'default'}\n"
                f"群状态简报：{self.state.state_brief or '（空）'}\n群待办：\n{tasks}"
            )
        if name == "read_tasks":
            rows = self.state.tasks()
            if not rows:
                return "群待办为空。"
            return "\n".join(f"- [{t['id']}] {t['title']}（{t['by']} · {t['status']}）" for t in rows)
        if name == "list_roles":
            lines: list[str] = []
            for rid in self.group.role_cards:
                r = self.roles.get(rid)
                if r is not None:
                    lines.append(
                        f"- {r.id} | {r.name} | 并发上限 {r.max_concurrent} | 权限 {r.permission_mode.value} | {r.summary}"
                    )
            return "\n".join(lines) if lines else "本群还没有岗位卡。"
        if name == "list_members":
            lines = ["- 你（owner）| 群主", "- coco | 主管（调度中枢）"]
            for rid in self.group.role_cards:
                r = self.roles.get(rid)
                if r is not None:
                    lines.append(f"- {r.id} | {r.name} | 岗位卡 | 并发上限 {r.max_concurrent} | {r.summary}")
            for inst in self.state.instances.values():
                if inst.working:
                    lines.append(f"- {inst.id} | {inst.display_name} | 实例 | {inst.status} | 任务：{inst.task}")
            return "\n".join(lines)
        if name == "list_artifacts":
            rows = self.state.artifacts
            if not rows:
                return "群文件为空。"
            return "\n".join(
                f"- {a['id']} | {a['name']} | {a['kind']} | {a['by']} | {a['desc']}" for a in rows
            )
        if name == "read_artifact":
            ref = str(args.get("artifact_id", "")).strip()
            art = next((a for a in self.state.artifacts if a["id"] == ref or a["name"] == ref), None)
            if art is None:
                return f"找不到群文件：{ref}"
            head = art["name"] + "（" + art["by"] + "）"
            if art.get("desc"):
                head += "\n" + art["desc"]
            return head + "\n\n" + str(art.get("body", ""))[:4000]
        return None

    async def _exec_coco_tool(self, name: str, args: dict[str, Any]) -> str:
        read_result = self._exec_read_tool(name, args)
        if read_result is not None:
            return read_result
        if name == "send_message":
            text = str(args.get("text", "")).strip()
            if not text:
                return "缺少 text"
            to = str(args.get("to", "")).strip()
            if self._coco_text_emitted:
                if to and to in self._answer_waiters:
                    fut = self._answer_waiters[to]
                    if not fut.done():
                        fut.set_result(text)
                return "本轮审视已经发过一条群消息，这条没有再次发送。"
            await self._emit(EventType.COCO_MESSAGE, "coco", {"text": text, "to": to}, notify=False)
            self._coco_text_emitted = True
            if to and to in self._answer_waiters:
                fut = self._answer_waiters[to]
                if not fut.done():
                    fut.set_result(text)
            return "已发送"
        if name == "spawn_instance":
            worktree_ref = str(args.get("worktree") or "").strip() or None
            iid, err = await self._spawn_instance(
                str(args.get("role_id", "")), str(args.get("task", "")), worktree=worktree_ref
            )
            return err or f"已唤起实例 {iid}，任务已派发。"
        if name == "stop_instance":
            ok = await self.stop_instance(str(args.get("instance_id", "")))
            return "已停止" if ok else "没有这个正在运行的实例"
        if name == "propose_role_card":
            raw_id = str(args.get("id", "")).strip()
            existing = self.roles.get(raw_id)
            if existing is not None:
                draft = existing.model_dump(mode="json")
                mode = "update"
            else:
                draft = {
                    "id": raw_id,
                    "name": "",
                    "summary": "",
                    "persona": "",
                    "instructions": "",
                    "model": "default",
                    "tools": ["read"],
                    "permission_mode": "approval",
                    "max_concurrent": 1,
                }
                mode = "create"
            for key in ("name", "summary", "persona", "instructions", "model", "permission_mode"):
                value = args.get(key)
                if value not in (None, ""):
                    draft[key] = str(value)
            raw_tools = args.get("tools")
            if isinstance(raw_tools, list) and raw_tools:
                draft["tools"] = [str(t) for t in raw_tools]
            if args.get("max_concurrent") not in (None, ""):
                try:
                    draft["max_concurrent"] = int(args["max_concurrent"])
                except (TypeError, ValueError):
                    return "岗位卡草稿不合法：max_concurrent 必须是 1-16 的整数"
            draft["id"] = raw_id
            try:
                card = RoleCard.model_validate(draft)
            except ValidationError as exc:
                return f"岗位卡草稿不合法：{exc.errors()[0].get('msg', 'invalid')}"
            if mode == "create" or args.get("model") not in (None, ""):
                if card.model and card.model != "default" and self.models.resolve(card.model) is None:
                    available_models = ", ".join(
                        m.id for p in self.models.config.providers for m in p.models if m.enabled
                    ) or "（暂无）"
                    return f"岗位卡模型不可用：{card.model}（可选：default 或 {available_models}）"
            raw_markdown = args.get("markdown")
            existing_markdown = self._get_role_markdown(raw_id) if existing is not None else ""
            if isinstance(raw_markdown, str):
                markdown = raw_markdown
            else:
                markdown = existing_markdown if mode == "update" else ""
            if mode == "update" and existing is not None and card == existing and markdown == existing_markdown:
                return "提案与现有岗位卡完全相同，无需修改。"
            for pending in self.state.role_requests.values():
                if pending.get("status") == "pending" and (pending.get("draft") or {}).get("id") == card.id:
                    return f"岗位卡 {card.id} 已有一条待确认的请求，请等待用户确认，不要重复发起。"
            rid = _uid("rc")
            default_reason = (
                "建议修改岗位卡设定，请确认权限与模型。"
                if mode == "update"
                else "建议新增一个岗位卡，请确认权限与模型。"
            )
            await self._emit(
                EventType.ROLE_CARD_REQUESTED,
                "coco",
                {
                    "id": rid,
                    "draft": card.model_dump(mode="json"),
                    "markdown": markdown,
                    "mode": mode,
                    "reason": str(args.get("reason") or default_reason),
                },
                notify=False,
            )
            if mode == "update":
                return "已向用户发起修改岗位卡确认，等待用户确认后再生效（不要重复发起）。"
            return "已向用户发起新建岗位卡确认，等待用户在界面上确认（不要重复发起）。"
        if name == "update_group_state":
            text = str(args.get("text", "")).strip()
            if text:
                await self._emit(EventType.GROUP_STATE_UPDATED, "coco", {"text": text}, notify=False)
            return "群状态简报已更新"
        if name == "update_group_todo":
            raw_items = args.get("items")
            if not isinstance(raw_items, list):
                return "缺少 items 列表"
            replace = bool(args.get("replace"))
            items = [] if replace else [dict(t) for t in self.state.group_todos]
            for raw in raw_items:
                if not isinstance(raw, dict):
                    continue
                title = str(raw.get("title", "")).strip()
                status = str(raw.get("status", "pending"))
                if status not in {"pending", "in_progress", "done", "blocked"}:
                    status = "pending"
                tid = str(raw.get("id", "")).strip()
                target = next((x for x in items if tid and x.get("id") == tid), None)
                if target is None and title:
                    target = next((x for x in items if x.get("title") == title), None)
                if target is not None:
                    if title:
                        target["title"] = title
                    target["status"] = status
                else:
                    if not title:
                        continue
                    items.append(
                        {
                            "id": tid or self._next_task_id(items),
                            "title": title,
                            "status": status,
                            "by": str(raw.get("by") or "coco"),
                        }
                    )
            await self._emit(EventType.TASK_UPDATED, "coco", {"items": items}, notify=False)
            return f"群待办已更新（{len(items)} 条）"
        return f"未知工具：{name}"

    # ---- instances ---------------------------------------------------
    def _next_display_name(self, role_name: str) -> str:
        count = sum(1 for inst in self.state.instances.values() if inst.role_name == role_name)
        suffix = string.ascii_uppercase[count] if count < 26 else str(count + 1)
        return f"{role_name} {suffix}"

    def _find_worktree(self, ref: str) -> tuple[str | None, WorktreeInfo | None]:
        ref = (ref or "").strip()
        if not ref:
            return None, None
        for owner_id, info in self._worktrees.items():
            if ref in {owner_id, info.branch, info.rel_path, str(info.path)}:
                return owner_id, info if info.path.exists() else None
        return None, None

    def _worktree_busy(self, info: WorktreeInfo, exclude_id: str | None = None) -> str:
        for inst in self.state.instances.values():
            if inst.id == exclude_id or not inst.working:
                continue
            other = self._worktrees.get(inst.id)
            if other is not None and other.path == info.path:
                return inst.display_name
        return ""

    async def _spawn_instance(
        self, role_id: str, task: str, *, worktree: str | None = None
    ) -> tuple[str | None, str]:
        task = (task or "").strip()
        role = self.roles.get(role_id)
        if role is None or role_id not in self.group.role_cards:
            available = ", ".join(self.group.role_cards) or "（无）"
            return None, f"没有这个岗位卡：{role_id}（本群可用：{available}）"
        if not task:
            return None, "缺少 task 任务说明"
        working = [inst for inst in self.state.instances.values() if inst.working]
        if sum(1 for inst in working if inst.role_id == role_id) >= role.max_concurrent:
            return None, f"岗位「{role.name}」已达到并发上限 {role.max_concurrent}，请稍后再唤起或先停止一个实例。"
        if len(working) >= self.group.max_running_instances:
            return None, f"本群同时运行的实例已达上限 {self.group.max_running_instances}。"
        iid = _uid("inst")
        display_name = self._next_display_name(role.name)
        info: WorktreeInfo | None = None
        if worktree:
            _, found = self._find_worktree(worktree)
            if found is None:
                return None, f"找不到可复用的 worktree：{worktree}（传已有实例 id 或分支名，或留空新建）"
            busy = self._worktree_busy(found)
            if busy:
                return None, f"worktree {found.rel_path} 正被 {busy} 使用，请等它完成或停止后再复用。"
            info = found
        elif not self.demo:
            info, wt_error = create_worktree(self.workspace_root, self.group.id, iid, role.id)
            if wt_error:
                await self._emit(
                    EventType.SYSTEM_NOTICE,
                    "system",
                    {"text": f"无法为 {display_name} 创建独立 worktree：{wt_error}；改用工作空间根目录。"},
                    notify=False,
                )
        if info is not None:
            self._worktrees[iid] = info
        await self._emit(
            EventType.INSTANCE_SPAWNED,
            "coco",
            {
                "instance_id": iid,
                "role_id": role_id,
                "role_name": role.name,
                "display_name": display_name,
                "task": task,
                "worktree": info.rel_path if info is not None else "",
                "branch": info.branch if info is not None else "",
            },
        )
        worker = asyncio.create_task(self._run_instance(iid, role, task))
        self._instance_tasks[iid] = worker
        return iid, ""

    async def _set_status(self, instance_id: str, status: str) -> None:
        inst = self.state.instances.get(instance_id)
        if inst is not None and inst.status != status and inst.status not in TERMINAL_STATUSES:
            await self._emit(
                EventType.INSTANCE_STATUS,
                instance_id,
                {"instance_id": instance_id, "status": status},
                notify=False,
            )

    async def _finish_instance(self, instance_id: str, status: str) -> None:
        inst = self.state.instances.get(instance_id)
        if inst is None or inst.status in TERMINAL_STATUSES:
            return
        await self._emit(
            EventType.INSTANCE_FINISHED,
            instance_id,
            {"instance_id": instance_id, "status": status},
            notify=False,
        )
        if instance_id not in self._settled:
            self._settled.add(instance_id)
            await self._settle_worktree(instance_id)

    async def _clear_worktree_refs(self, info: WorktreeInfo) -> None:
        shared = [iid for iid, wt in self._worktrees.items() if wt == info]
        for iid in shared:
            self._worktrees.pop(iid, None)
        for iid in shared:
            await self._emit(
                EventType.INSTANCE_WORKTREE,
                iid,
                {"instance_id": iid, "worktree": "", "branch": ""},
                notify=False,
            )

    async def _settle_worktree(self, instance_id: str) -> None:
        info = self._worktrees.get(instance_id)
        if info is None:
            return
        if not info.path.exists():
            await self._clear_worktree_refs(info)
            return
        if worktree_has_changes(info.path):
            await self._emit(
                EventType.INSTANCE_WORKTREE,
                instance_id,
                {"instance_id": instance_id, "worktree": info.rel_path, "branch": info.branch},
                notify=False,
            )
            return
        error = remove_worktree(self.workspace_root, info.path, info.branch)
        if error:
            await self._emit(
                EventType.SYSTEM_NOTICE,
                "system",
                {"text": f"清理 worktree {info.rel_path} 失败：{error}"},
                notify=False,
            )
            return
        await self._clear_worktree_refs(info)
        await self._emit(
            EventType.INSTANCE_STEP,
            instance_id,
            {"instance_id": instance_id, "s": "done", "t": "worktree 无改动，已自动清理", "m": info.rel_path},
            notify=False,
        )

    async def _post_report(
        self,
        instance_id: str,
        role: RoleCard,
        summary: str,
        artifacts: list[dict[str, Any]],
    ) -> None:
        inst = self.state.instances.get(instance_id)
        display_name = inst.display_name if inst is not None else role.name
        await self._emit(
            EventType.AGENT_REPORT,
            instance_id,
            {
                "instance_id": instance_id,
                "display_name": display_name,
                "role_name": role.name,
                "text": summary,
                "artifacts": artifacts,
            },
        )
        await self._emit(
            EventType.INSTANCE_STEP,
            instance_id,
            {"instance_id": instance_id, "s": "done", "t": "发送最终汇报", "m": summary[:60]},
            notify=False,
        )
        await self._finish_instance(instance_id, "done")

    def _birth_package(self, role: RoleCard, task: str, worktree: WorktreeInfo | None = None) -> str:
        lines = [
            f"任务（来自 coco）：\n{task}",
            f"\n群目标：{self.group.goal or '（暂无）'}",
            f"\n群状态简报：\n{self.state.state_brief or '（暂无）'}",
            "\n提示：你是本次任务的临时实例；需要更早的历史可调用 search_history / read_history 查群档案；",
            "完成后必须调用 post_report 发送最终汇报；拿不准用 ask_coco 问 coco。",
        ]
        if worktree is not None:
            lines.append(
                f"权限模式：{role.permission_mode.value}；工作目录：独立 git worktree {worktree.rel_path}（分支 {worktree.branch}）。\n"
                "所有领域工具（read/write/edit/grep/git_diff/git_log/run_tests）都在这个 worktree 里执行，不要改动主工作区。\n"
                "完成后：有改动的 worktree 会保留供验收/合并，无改动的会自动清理。"
            )
        else:
            lines.append(f"权限模式：{role.permission_mode.value}；工作目录：当前项目根目录。")
        return "\n".join(lines)

    @staticmethod
    def _serialize_messages(messages: list[dict[str, Any]]) -> str:
        parts: list[str] = []
        for msg in messages:
            role = str(msg.get("role", ""))
            content = msg.get("content") or ""
            if isinstance(content, (dict, list)):
                content = json.dumps(content, ensure_ascii=False)
            if content:
                parts.append(f"[{role}] {str(content)[:1500]}")
            for call in msg.get("tool_calls") or []:
                fn = call.get("function") or {}
                parts.append(f"[tool_call] {fn.get('name', '')}({str(fn.get('arguments', ''))[:300]})")
        return "\n".join(parts)

    async def _maybe_compact_worker(self, messages: list[dict[str, Any]], model: ResolvedModel) -> None:
        threshold = int(model.model.context_window * 0.75)
        total = tokens_from_chars(len(json.dumps(messages, ensure_ascii=False)))
        if total <= threshold or len(messages) <= 6:
            return
        start = max(2, len(messages) - 4)
        while start < len(messages) and messages[start].get("role") == "tool":
            start += 1
        if start >= len(messages):
            start = max(2, len(messages) - 2)
        older = messages[2:start]
        if not older:
            return
        summary = await self._summarize(self._serialize_messages(older), model, WORKER_COMPACT_PROMPT)
        note = {"role": "user", "content": f"[工作笔记] 之前的工作已压缩如下：{summary}"}
        messages[:] = [messages[0], messages[1], note, *messages[start:]]

    async def _request_approval(self, instance_id: str, action: str, detail: str) -> bool:
        approval_id = _uid("appr")
        fut: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._approval_waiters[approval_id] = (instance_id, fut)
        await self._emit(
            EventType.APPROVAL_REQUESTED,
            instance_id,
            {"id": approval_id, "instance_id": instance_id, "action": action, "detail": detail},
            notify=False,
        )
        await self._set_status(instance_id, "waiting_approval")
        await self._emit(
            EventType.INSTANCE_STEP,
            instance_id,
            {"instance_id": instance_id, "s": "waiting", "t": f"等待审批：{action}", "m": detail},
            notify=False,
        )
        try:
            approved = await fut
        except asyncio.CancelledError:
            self._approval_waiters.pop(approval_id, None)
            raise
        self._approval_waiters.pop(approval_id, None)
        await self._set_status(instance_id, "running")
        return approved

    @staticmethod
    def _approval_detail(name: str, args: dict[str, Any]) -> str:
        if name == "write":
            return f"写入文件：{args.get('path', '')}"
        if name == "edit":
            return f"编辑文件：{args.get('path', '')}"
        if name == "run_tests":
            return "运行测试：run_tests（pytest）"
        return f"执行工具：{name}"

    async def _exec_worker_tool(
        self,
        instance_id: str,
        role: RoleCard,
        name: str,
        args: dict[str, Any],
    ) -> str:
        if name == "ask_coco":
            question = str(args.get("question", "")).strip()
            if not question:
                return "缺少 question"
            inst = self.state.instances.get(instance_id)
            display_name = inst.display_name if inst is not None else role.name
            fut: asyncio.Future[str] = asyncio.get_running_loop().create_future()
            self._answer_waiters[instance_id] = fut
            await self._emit(
                EventType.INSTANCE_STEP,
                instance_id,
                {"instance_id": instance_id, "s": "done", "t": "询问 coco", "m": question[:80]},
                notify=False,
            )
            await self._emit(
                EventType.AGENT_QUESTION,
                instance_id,
                {
                    "instance_id": instance_id,
                    "display_name": display_name,
                    "role_name": role.name,
                    "text": question,
                },
            )
            await self._set_status(instance_id, "waiting_coco")
            try:
                answer = await asyncio.wait_for(fut, timeout=self.ask_timeout)
            except asyncio.CancelledError:
                self._answer_waiters.pop(instance_id, None)
                raise
            except TimeoutError:
                answer = "coco 暂未回复（超时）；请先做力所能及的部分，稍后再问或直接汇报进展。"
            self._answer_waiters.pop(instance_id, None)
            await self._set_status(instance_id, "running")
            return f"coco 回复：{answer}"
        if name == "post_report":
            summary = str(args.get("summary", "")).strip()
            if not summary:
                return "缺少 summary"
            artifacts = [a for a in (args.get("artifacts") or []) if isinstance(a, dict)]
            await self._post_report(instance_id, role, summary, artifacts)
            return "已发送最终汇报，任务结束。"
        if name == "todo_write":
            items: list[dict[str, str]] = []
            for raw in args.get("items") or []:
                if not isinstance(raw, dict):
                    continue
                status = str(raw.get("status", "pending"))
                if status not in {"pending", "in_progress", "done", "blocked"}:
                    status = "pending"
                items.append({"s": status, "t": str(raw.get("text", ""))[:200]})
            await self._emit(
                EventType.TODO_UPDATED,
                instance_id,
                {"instance_id": instance_id, "items": items},
                notify=False,
            )
            return f"待办已更新（{len(items)} 条）"
        read_result = self._exec_read_tool(name, args)
        if read_result is not None:
            return read_result
        if name == "update_task":
            status = str(args.get("status", "")).strip()
            if status not in {"pending", "in_progress", "done", "blocked"}:
                return "update_task 需要 status：pending / in_progress / done / blocked"
            tid = str(args.get("task_id", "")).strip()
            title = str(args.get("title", "")).strip()
            if not tid and not title:
                return "缺少 task_id 或 title"
            items = [dict(t) for t in self.state.group_todos]
            target = None
            if tid:
                target = next((x for x in items if x.get("id") == tid), None)
            if target is None and title:
                target = next((x for x in items if x.get("title") == title), None)
            if target is None and tid and not title:
                return f"找不到群待办任务：{tid}（可提供 title 新建）"
            inst = self.state.instances.get(instance_id)
            actor = inst.display_name if inst is not None else role.name
            if target is not None:
                target["status"] = status
                if title:
                    target["title"] = title
            else:
                items.append(
                    {
                        "id": tid or self._next_task_id(items),
                        "title": title,
                        "status": status,
                        "by": actor,
                    }
                )
            await self._emit(EventType.TASK_UPDATED, instance_id, {"items": items}, notify=False)
            return f"群待办已更新（{len(items)} 条）"
        tool = DOMAIN_TOOLS.get(name)
        if tool is None or name not in role.tools:
            return f"岗位卡「{role.name}」没有授权或不存在这个工具：{name}"
        info = self._worktrees.get(instance_id)
        tool_root = info.path if info is not None and info.path.exists() else self.workspace_root
        detail = self._approval_detail(name, args)
        if info is not None:
            detail = f"{detail}（worktree {info.branch}）"
        if tool.needs_approval and role.permission_mode is PermissionMode.approval:
            approved = await self._request_approval(instance_id, name, detail)
            if not approved:
                return "用户拒绝了这次操作；请不要重复尝试，换一种做法或向 coco 说明。"
        try:
            result = await asyncio.to_thread(tool.run, tool_root, args)
        except Exception as exc:  # noqa: BLE001
            result = f"工具执行失败：{exc}"
        short = " ".join(str(result).split())[:90]
        await self._emit(
            EventType.INSTANCE_STEP,
            instance_id,
            {"instance_id": instance_id, "s": "done", "t": f"工具 {name}", "m": short},
            notify=False,
        )
        return str(result)[:4000]

    async def _run_instance(self, instance_id: str, role: RoleCard, task: str) -> None:
        try:
            model = self.models.resolve(role.model)
            if model is None:
                await self._emit(
                    EventType.SYSTEM_NOTICE,
                    "system",
                    {"text": f"岗位「{role.name}」没有可用模型：请到设置 → 模型配置里配置模型，或把岗位卡模型设为 default。"},
                    notify=False,
                )
                await self._finish_instance(instance_id, "failed")
                return
            worktree = self._worktrees.get(instance_id)
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": worker_system_prompt(role, self.group.name, self._get_role_markdown(role.id))},
                {"role": "user", "content": self._birth_package(role, task, worktree)},
            ]
            tools = list(WORKER_COLLAB_TOOL_SPECS) + domain_tool_specs(role.tools)
            finished = False
            for _ in range(20):
                await self._maybe_compact_worker(messages, model)
                reply = await chat(model, messages, tools)
                if not reply.tool_calls:
                    if reply.content.strip():
                        await self._post_report(instance_id, role, reply.content.strip(), [])
                    else:
                        await self._finish_instance(instance_id, "done")
                    finished = True
                    break
                messages.append(
                    {
                        "role": "assistant",
                        "content": reply.content or None,
                        "tool_calls": [
                            {
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": json.dumps(call["arguments"], ensure_ascii=False),
                                },
                            }
                            for call in reply.tool_calls
                        ],
                    }
                )
                for call in reply.tool_calls:
                    result = await self._exec_worker_tool(instance_id, role, call["name"], call["arguments"])
                    messages.append(
                        {"role": "tool", "tool_call_id": call["id"], "content": str(result)[:4000]}
                    )
                    if call["name"] == "post_report":
                        finished = True
                if finished:
                    break
            if not finished:
                await self._emit(
                    EventType.SYSTEM_NOTICE,
                    "system",
                    {"text": f"{self.state.instance_name(instance_id)} 达到最大步数仍未发最终汇报，已停止。"},
                    notify=False,
                )
                await self._finish_instance(instance_id, "failed")
        except asyncio.CancelledError:
            try:
                await self._finish_instance(instance_id, "stopped")
            except Exception:  # noqa: BLE001
                pass
            raise
        except LLMError as exc:
            await self._emit(
                EventType.SYSTEM_NOTICE,
                "system",
                {"text": f"{role.name} 实例运行出错：{exc}"},
                notify=False,
            )
            await self._finish_instance(instance_id, "failed")
        except Exception as exc:  # noqa: BLE001
            await self._emit(
                EventType.SYSTEM_NOTICE,
                "system",
                {"text": f"{role.name} 实例运行异常：{exc}"},
                notify=False,
            )
            await self._finish_instance(instance_id, "failed")
        finally:
            self._instance_tasks.pop(instance_id, None)
            self._answer_waiters.pop(instance_id, None)

    async def wait_idle(self, timeout: float = 180.0) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            busy_coco = bool(self._scheduler and self._scheduler.busy) or self._coco_running
            working = any(inst.working for inst in self.state.instances.values())
            tasks = [t for t in self._instance_tasks.values() if not t.done()]
            bg = [t for t in self._bg_tasks if not t.done()]
            if not busy_coco and not working and not tasks and not bg:
                return True
            await asyncio.sleep(0.1)
        return False
