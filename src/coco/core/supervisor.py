"""Focused boss-supervisor-worker flow.

One task = aligning -> awaiting boss approval -> worker executing -> boss review -> done.
The supervisor only talks to the boss in plain language and dispatches work; the
engine hard-gates dispatch_worker so no worker can start before the boss clicks
"按这个做" (approve). Worker details stay behind the supervisor's plain summary.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from coco import DISPLAY_NAME
from coco.appconfig import ModelRegistry
from coco.core.domaintools import DOMAIN_TOOLS, domain_tool_specs
from coco.core.llm import LLMError, chat
from coco.core.worktree import WorktreeInfo, create_worktree, remove_worktree, worktree_has_changes

DEFAULT_BOSS_PREFERENCES = (
    "- 汇报一律用大白话：先说结论，再讲原因；少用术语，必须用时顺带一句解释。\n"
    "- 不要贴大段代码、日志或工具名；需要细节时给文件路径或简短摘要。\n"
    "- 一次只问我一个需要我拍板的问题。\n"
    "- 方案没经我点「按这个做」之前，不要派 worker 干活。"
)

LEGACY_BOSS_PREFERENCES = (
    "- 汇报一律用大白话：先说结论，再讲原因；少用术语，必须用时顺带一句解释。\n"
    "- 不要贴大段代码、日志或工具名；需要细节时给文件路径或简短摘要。\n"
    "- 一次只问我一个需要我拍板的问题。\n"
    "- 方案没经我点「按这个做」之前，不要派工人干活。"
)

SUPERVISOR_SYSTEM_PROMPT = """你是 CoCo，负责帮老板“对齐思路”和“派活验收”，不亲自写代码。
你的工作对象只有老板（用户）和幕后的 worker；老板看不到 worker 的细节，只看你转述的大白话。

铁律：
1. 对齐阶段绝不派活、绝不改文件：只能只读了解项目、向老板问清关键问题，或调用 submit_alignment_card 提交对齐卡。
2. 只有老板点「按这个做」后，你才能调用 dispatch_worker 派工给 worker。
3. 与老板对话一律说大白话：先说结论，少用术语，必须用时顺带解释；不要贴代码、日志或工具名。
4. 一次只问老板一个需要拍板的问题；能自己判断的小事不要烦老板。
5. worker 完成后先检查回报，再用 submit_result_card 用人话汇报：结论 / 做了什么 / 验证结果 / 剩余风险 / 下一步建议。
6. 方案要变、超出批准范围或要冒险时，先重新提交对齐卡请老板确认。"""

WORKER_SYSTEM_PROMPT = """你是 worker，只对 CoCo 负责，不直接和老板对话。
严格按工单和已批准方案干活；只在当前工作目录内操作。
拿不准、发现方案行不通或需要额外权限时，在 report_work 里说明，不要自己扩大范围。
完成后必须调用 report_work 汇报：summary（做了什么）、verification（跑了什么验证、结果如何）、risks（风险或没做完的部分）。
工作要务实：先读相关代码，再小步修改，能用测试验证就验证。"""

READ_TOOLS = ("read", "grep", "git_diff", "git_log")
WORKER_TOOLS = ("read", "grep", "git_diff", "git_log", "write", "edit", "run_tests")
MAX_SUPERVISOR_STEPS = 10
MAX_WORKER_STEPS = 40
MAX_HISTORY = 100


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _uid(prefix: str) -> str:
    return prefix + "_" + uuid4().hex[:8]


def _fn(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


ALIGNMENT_TOOL_SPEC = _fn(
    "submit_alignment_card",
    "提交对齐卡给老板确认。用大白话写清楚：我的理解、打算怎么做、风险、需要老板拍板的事。提交后停下来等老板点「按这个做」或「再改改」。",
    {
        "understanding": {"type": "string", "description": "用大白话复述你理解的目标和边界"},
        "plan": {"type": "string", "description": "打算怎么做，3-5 步，Markdown，从标题开始"},
        "risks": {"type": "string", "description": "风险、影响范围和没把握的地方"},
        "questions": {
            "type": "array",
            "items": {"type": "string"},
            "description": "需要老板拍板的问题（一次 1-2 个）；没有就传空数组",
        },
    },
    ["understanding", "plan", "risks"],
)

DISPATCH_TOOL_SPEC = _fn(
    "dispatch_worker",
    "把一项明确的工作派给 worker。只有方案已获老板批准且当前没有 worker 干活时可用；工单要写清范围、验收标准。",
    {"task": {"type": "string", "description": "给 worker 的明确工单：做什么、范围、验收标准"}},
    ["task"],
)

RESULT_TOOL_SPEC = _fn(
    "submit_result_card",
    "worker 完成后，用大白话向老板汇报：结论 / 做了什么 / 验证结果 / 剩余风险 / 下一步建议。提交后等待老板验收或要求返工。",
    {
        "conclusion": {"type": "string", "description": "一句话结论：结果怎么样"},
        "done": {"type": "string", "description": "做了什么（大白话）"},
        "verification": {"type": "string", "description": "验证结果（比如测试有没有过）"},
        "risks": {"type": "string", "description": "剩余风险或还没做的事"},
        "next_step": {"type": "string", "description": "下一步建议（可选）"},
    },
    ["conclusion", "done", "verification", "risks"],
)

REPORT_WORK_TOOL_SPEC = _fn(
    "report_work",
    "worker 完成工作后的最终汇报（必须调用）：summary / verification / risks。",
    {
        "summary": {"type": "string", "description": "做了什么、改了哪些文件"},
        "changed_files": {"type": "array", "items": {"type": "string"}, "description": "改动文件列表（可选，系统也会自动统计）"},
        "verification": {"type": "string", "description": "跑了什么验证、结果如何"},
        "risks": {"type": "string", "description": "风险、没做完的部分或需要 CoCo决定的事"},
    },
    ["summary", "verification", "risks"],
)


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "\n".join(str(x).strip() for x in value if str(x).strip())
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value).strip()


def _as_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        parts = re.split(r"[\n;；]+", text)
        out: list[str] = []
        for part in parts:
            item = re.sub(r"^\s*(?:[-*•]|\d+[.、)])\s*", "", part).strip()
            if item:
                out.append(item)
        return out
    return [str(value)]


def _make_title(text: str) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return "新对话"
    return clean[:26] + ("…" if len(clean) > 26 else "")


def _card_text(card: dict[str, Any]) -> str:
    lines = [
        "我的理解：" + (card.get("understanding") or "（无）"),
        "",
        "打算怎么做：",
        (card.get("plan") or "（无）"),
        "",
        "风险与影响：" + (card.get("risks") or "（无）"),
    ]
    questions = card.get("questions") or []
    if questions:
        lines.append("")
        lines.append("需要老板拍板：")
        lines.extend("- " + str(q) for q in questions)
    return "\n".join(lines).strip()


def _result_text(result: dict[str, Any]) -> str:
    lines = [
        "结论：" + (result.get("conclusion") or "（无）"),
        "做了什么：" + (result.get("done") or "（无）"),
        "验证结果：" + (result.get("verification") or "（无）"),
        "剩余风险：" + (result.get("risks") or "（无）"),
    ]
    if result.get("next_step"):
        lines.append("下一步建议：" + str(result["next_step"]))
    return "\n".join(lines)


def _default_settings() -> dict[str, Any]:
    return {
        "boss_preferences": DEFAULT_BOSS_PREFERENCES,
        "execution_mode": "approve_plan",
        "supervisor_model": "default",
        "worker_model": "default",
        "supervisor_reasoning_effort": "",
        "worker_reasoning_effort": "",
    }


def _new_task(title: str = "新对话") -> dict[str, Any]:
    now = _now()
    return {
        "id": _uid("task"),
        "title": title,
        "status": "aligning",
        "created_at": now,
        "updated_at": now,
        "thinking": False,
        "messages": [],
        "history": [],
        "cards": [],
        "active_card_id": None,
        "worker_runs": [],
        "results": [],
        "active_result_id": None,
        "approvals": [],
    }


def _new_run(task_brief: str) -> dict[str, Any]:
    return {
        "id": _uid("run"),
        "task": task_brief,
        "status": "working",
        "started_at": _now(),
        "finished_at": None,
        "steps": [],
        "report": None,
        "error": "",
        "changed_files": [],
        "branch": "",
        "worktree": "",
        "waiting_approval": None,
    }


def _normalize_task(raw: dict[str, Any]) -> dict[str, Any]:
    task = dict(raw)
    task.setdefault("id", _uid("task"))
    task.setdefault("title", "新对话")
    task.setdefault("status", "aligning")
    task.setdefault("created_at", _now())
    task.setdefault("updated_at", task.get("created_at") or _now())
    task["thinking"] = False
    task.setdefault("messages", [])
    task.setdefault("history", [])
    task.setdefault("cards", [])
    task.setdefault("active_card_id", None)
    task.setdefault("worker_runs", [])
    task.setdefault("results", [])
    task.setdefault("active_result_id", None)
    task.setdefault("approvals", [])
    return task


def _normalize_state(raw: dict[str, Any]) -> dict[str, Any]:
    state = dict(raw or {})
    state["version"] = 1
    settings = _default_settings()
    if isinstance(state.get("settings"), dict):
        for key, value in state["settings"].items():
            if key in settings and isinstance(value, str):
                settings[key] = value
    if settings.get("boss_preferences") == LEGACY_BOSS_PREFERENCES:
        settings["boss_preferences"] = DEFAULT_BOSS_PREFERENCES
    state["settings"] = settings
    state["tasks"] = [_normalize_task(t) for t in (state.get("tasks") or []) if isinstance(t, dict)]
    state.setdefault("active_task_id", None)
    ids = {t["id"] for t in state["tasks"]}
    if state.get("active_task_id") not in ids:
        state["active_task_id"] = state["tasks"][0]["id"] if state["tasks"] else None
    return state


def demo_supervisor_state() -> dict[str, Any]:
    """A read-only showcase state for --demo (two tasks: an alignment card and a result card)."""
    now = _now()
    plan_card = {
        "id": "card_demo_plan",
        "understanding": "登录偶发掉线，需要定位并修好；只修掉线问题，不动登录页。",
        "plan": "1. 只读排查登录态与刷新逻辑，找到掉线原因\n2. 只做最小改动修复，不动登录页\n3. 补一条回归测试并跑测试确认",
        "risks": "如果原因在服务端接口，可能只能先给出定位结论；改动只涉及登录相关文件。",
        "questions": ["修完后要不要顺手跑一遍全量测试？"],
        "status": "pending",
        "created_at": now,
        "feedback": "",
    }
    task_plan = _new_task("登录老掉线，帮我修一下")
    task_plan.update(
        {
            "id": "task_demo_plan",
            "status": "awaiting_approval",
            "created_at": now,
            "updated_at": now,
            "messages": [
                {"id": "m1", "sender": "boss", "text": "登录老掉线，帮我修一下", "ts": now},
                {
                    "id": "m2",
                    "sender": "supervisor",
                    "text": "我先看了下项目结构。想先跟你确认一下：这次只修掉线问题，还是顺便把登录页也一起改版？",
                    "ts": now,
                },
                {"id": "m3", "sender": "boss", "text": "只修掉线，别动登录页。", "ts": now},
                {"id": "m4", "sender": "supervisor", "text": "明白，方案我整理好了，你看一眼。", "ts": now},
            ],
            "history": [
                {"role": "user", "content": "登录老掉线，帮我修一下"},
                {
                    "role": "assistant",
                    "content": "我先看了下项目结构。想先跟你确认一下：这次只修掉线问题，还是顺便把登录页也一起改版？",
                },
                {"role": "user", "content": "只修掉线，别动登录页。"},
                {"role": "assistant", "content": "明白，方案我整理好了，你看一眼。"},
                {"role": "assistant", "content": "【对齐卡】\n" + _card_text(plan_card)},
            ],
            "cards": [plan_card],
            "active_card_id": "card_demo_plan",
        }
    )

    approved_card = {
        "id": "card_demo_result_plan",
        "understanding": "给导出接口加上超时重试，避免偶发超时直接失败。",
        "plan": "1. 找到导出接口实现\n2. 超时后自动重试两次，仍失败时返回明确提示\n3. 补测试并跑一遍",
        "risks": "只改导出接口，不动其他接口。",
        "questions": [],
        "status": "approved",
        "created_at": now,
        "feedback": "",
    }
    report = {
        "summary": "给导出接口加了超时重试：最多重试两次，最终失败时返回明确提示；补了一条回归测试。",
        "changed_files": ["src/export.py", "tests/test_export.py"],
        "verification": "测试通过（3 passed）",
        "risks": "没有改动其他接口；只在本地验证。",
    }
    result_card = {
        "id": "res_demo_result",
        "conclusion": "已经给导出接口加上超时重试了。原来导出超时后直接报错，现在会自动重试两次再返回明确提示。",
        "done": "改了导出接口的实现，补了一条回归测试，没有动其他接口。",
        "verification": "测试全部通过（3 passed）。",
        "risks": "只在本地验证过；如果线上超时是网络整体断了，重试也救不回来，但会给出明确提示。",
        "next_step": "你可以点「验收通过」；如果觉得哪里不对，点「返工」告诉我就行。",
        "status": "pending",
        "created_at": now,
    }
    run = {
        "id": "run_demo_result",
        "task": "给导出接口加超时重试，最多两次，补一条回归测试，不动其他接口。",
        "status": "done",
        "started_at": now,
        "finished_at": now,
        "steps": [
            {"tool": "read", "args": "src/export.py", "result": "已读取导出接口实现…", "ts": now},
            {"tool": "edit", "args": "src/export.py（+12 行）", "result": "已编辑 src/export.py", "ts": now},
            {"tool": "edit", "args": "tests/test_export.py（+8 行）", "result": "已编辑 tests/test_export.py", "ts": now},
            {"tool": "run_tests", "args": "", "result": "exit=0\n3 passed", "ts": now},
            {"tool": "report_work", "args": "完成并汇报", "result": "已收到汇报", "ts": now},
        ],
        "report": report,
        "error": "",
        "changed_files": report["changed_files"],
        "branch": "supervisor/worker-demo",
        "worktree": ".coco/worktrees/supervisor/run_demo_result",
        "waiting_approval": None,
    }
    task_result = _new_task("给导出接口补超时重试")
    task_result.update(
        {
            "id": "task_demo_result",
            "status": "reviewing",
            "created_at": now,
            "updated_at": now,
            "messages": [
                {"id": "m5", "sender": "boss", "text": "给导出接口补个超时重试，最多两次。", "ts": now},
                {
                    "id": "m6",
                    "sender": "supervisor",
                    "text": "已经给导出接口加上超时重试了。原来导出超时后直接报错，现在会自动重试两次再返回明确提示；测试全部通过，没动其他接口。",
                    "ts": now,
                },
            ],
            "history": [
                {"role": "user", "content": "给导出接口补个超时重试，最多两次。"},
                {"role": "assistant", "content": "【结果卡】\n" + _result_text(result_card)},
            ],
            "cards": [approved_card],
            "active_card_id": "card_demo_result_plan",
            "worker_runs": [run],
            "results": [result_card],
            "active_result_id": "res_demo_result",
        }
    )
    return _normalize_state(
        {
            "version": 1,
            "active_task_id": "task_demo_plan",
            "settings": _default_settings(),
            "tasks": [task_plan, task_result],
        }
    )


def _summarize_args(name: str, args: dict[str, Any]) -> str:
    if name in ("write", "edit"):
        path = str(args.get("path") or "")
        if name == "write":
            return f"{path}（写入 {len(str(args.get('content') or ''))} 字符）"
        return f"{path}（替换 {len(str(args.get('old') or ''))} 字符）"
    if name == "read":
        return str(args.get("path") or "")
    if name == "grep":
        pattern = str(args.get("pattern") or "")
        path = str(args.get("path") or ".")
        return f"{pattern} @ {path}"
    if name == "git_log":
        return f"最近 {args.get('n') or 5} 条"
    if name == "run_tests":
        return ""
    if name == "report_work":
        return "提交汇报"
    if name == "dispatch_worker":
        return str(args.get("task") or "")[:120]
    if name == "submit_alignment_card":
        return "提交对齐卡"
    if name == "submit_result_card":
        return "提交结果卡"
    try:
        return json.dumps(args, ensure_ascii=False)[:160]
    except (TypeError, ValueError):
        return str(args)[:160]


class SupervisorEngine:
    """Focused supervisor task engine with hard approval gate and one worker at a time."""

    def __init__(
        self,
        root: str | Path | None,
        models: ModelRegistry,
        *,
        demo: bool = False,
        state: dict[str, Any] | None = None,
    ) -> None:
        self.root: Path | None = Path(root).expanduser().resolve() if root is not None else None
        self.models = models
        self.demo = demo
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self._lock = asyncio.Lock()
        self._worker_tasks: dict[str, asyncio.Task[None]] = {}
        self._approval_waiters: dict[str, asyncio.Future[str]] = {}
        self._closed = False
        self._workspace_name = self._read_workspace_name()
        if state is not None:
            self.state = _normalize_state(state)
        elif demo:
            self.state = demo_supervisor_state()
        else:
            self.state = self._load()

    # ---- persistence & basics ----------------------------------------
    @property
    def store_path(self) -> Path | None:
        if self.root is None:
            return None
        return self.root / ".coco" / "supervisor" / "state.json"

    def _read_workspace_name(self) -> str:
        if self.demo or self.root is None:
            return f"{DISPLAY_NAME} demo"
        try:
            from coco.core.store import WorkspaceStore

            return WorkspaceStore(self.root).workspace_name()
        except Exception:  # noqa: BLE001
            return self.root.name or DISPLAY_NAME

    def _load(self) -> dict[str, Any]:
        path = self.store_path
        if path is None or not path.exists():
            return _normalize_state({"settings": _default_settings(), "tasks": []})
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {"settings": _default_settings(), "tasks": []}
        state = _normalize_state(raw if isinstance(raw, dict) else {})
        self._recover_interrupted(state)
        return state

    @staticmethod
    def _recover_interrupted(state: dict[str, Any]) -> None:
        changed = False
        for task in state["tasks"]:
            interrupted = False
            for run in task.get("worker_runs", []):
                if run.get("status") == "working":
                    run["status"] = "stopped"
                    run["finished_at"] = _now()
                    run["error"] = "上次运行被中断（服务重启）"
                    interrupted = True
                    changed = True
            for approval in task.get("approvals", []):
                if approval.get("status") == "pending":
                    approval["status"] = "cancelled"
                    approval["resolved_at"] = _now()
                    changed = True
            if task.get("status") == "executing":
                task["status"] = "reviewing"
                changed = True
                if interrupted:
                    msg = {"id": _uid("msg"), "sender": "supervisor", "text": "上次执行被中断了。要重新开始的话告诉我，或者点「返工」让我重新派活。", "ts": _now()}
                    task.setdefault("messages", []).append(msg)
            task["thinking"] = False
        if changed and state["tasks"]:
            state["_recovered"] = True

    def _save(self) -> None:
        path = self.store_path
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def add_listener(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._listeners.append(callback)

    def _notify(self) -> None:
        snap = self.snapshot()
        for cb in list(self._listeners):
            try:
                cb(snap)
            except Exception:  # noqa: BLE001
                pass

    def _require_not_demo(self) -> None:
        if self.demo:
            raise ValueError("演示模式仅展示界面，配置模型后可体验完整流程")

    def _tasks(self) -> list[dict[str, Any]]:
        return list(self.state.get("tasks") or [])

    def _task(self, task_id: str | None) -> dict[str, Any]:
        tid = task_id or self.state.get("active_task_id")
        for task in self._tasks():
            if task.get("id") == tid:
                return task
        raise ValueError("找不到这个对话")

    def _active_task(self) -> dict[str, Any] | None:
        tid = self.state.get("active_task_id")
        for task in self._tasks():
            if task.get("id") == tid:
                return task
        return None

    def _touch(self, task: dict[str, Any]) -> None:
        task["updated_at"] = _now()

    def _append_message(self, task: dict[str, Any], sender: str, text: str) -> dict[str, Any]:
        msg = {"id": _uid("msg"), "sender": sender, "text": text, "ts": _now()}
        task.setdefault("messages", []).append(msg)
        task["updated_at"] = msg["ts"]
        return msg

    def _append_history(self, task: dict[str, Any], role: str, content: str) -> None:
        history = task.setdefault("history", [])
        history.append({"role": role, "content": content})
        if len(history) > MAX_HISTORY:
            del history[: len(history) - MAX_HISTORY]

    def _create_task_locked(self, title: str = "新对话") -> dict[str, Any]:
        task = _new_task(title)
        self.state.setdefault("tasks", []).append(task)
        self.state["active_task_id"] = task["id"]
        return task

    # ---- helpers for cards & workers ---------------------------------
    @staticmethod
    def _card_by_id(task: dict[str, Any], card_id: str | None) -> dict[str, Any] | None:
        if not card_id:
            return None
        for card in task.get("cards", []):
            if card.get("id") == card_id:
                return card
        return None

    def _approved_card(self, task: dict[str, Any]) -> dict[str, Any] | None:
        for card in reversed(task.get("cards", [])):
            if card.get("status") == "approved":
                return card
        return None

    def _active_card(self, task: dict[str, Any]) -> dict[str, Any] | None:
        card = self._card_by_id(task, task.get("active_card_id"))
        if card is not None and card.get("status") in ("pending", "approved"):
            return card
        return None

    def _active_result(self, task: dict[str, Any]) -> dict[str, Any] | None:
        rid = task.get("active_result_id")
        if not rid:
            return None
        for result in task.get("results", []):
            if result.get("id") == rid and result.get("status") in ("pending", "accepted"):
                return result
        return None

    @staticmethod
    def _active_worker(task: dict[str, Any]) -> dict[str, Any] | None:
        for run in task.get("worker_runs", []):
            if run.get("status") == "working":
                return run
        return None

    @staticmethod
    def _last_worker(task: dict[str, Any]) -> dict[str, Any] | None:
        runs = task.get("worker_runs") or []
        return runs[-1] if runs else None

    @staticmethod
    def _latest_finished_worker(task: dict[str, Any]) -> dict[str, Any] | None:
        for run in reversed(task.get("worker_runs", [])):
            if run.get("status") in ("done", "failed"):
                return run
        return None

    @staticmethod
    def _pending_approval(task: dict[str, Any]) -> dict[str, Any] | None:
        for approval in task.get("approvals", []):
            if approval.get("status") == "pending":
                return approval
        return None

    # ---- snapshot -----------------------------------------------------
    def _workspace_payload(self) -> dict[str, Any]:
        return {"name": self._workspace_name, "demo": self.demo, "root": str(self.root or "")}

    def _settings_payload(self) -> dict[str, Any]:
        settings = self.state.get("settings", {})
        return {
            "boss_preferences": settings.get("boss_preferences", DEFAULT_BOSS_PREFERENCES),
            "execution_mode": settings.get("execution_mode", "approve_plan"),
            "supervisor_model": settings.get("supervisor_model", "default"),
            "worker_model": settings.get("worker_model", "default"),
            "supervisor_reasoning_effort": settings.get("supervisor_reasoning_effort", ""),
            "worker_reasoning_effort": settings.get("worker_reasoning_effort", ""),
        }

    @staticmethod
    def _effort_for(model: Any, effort: Any) -> str | None:
        clean = str(effort or "").strip()
        if not clean or model is None:
            return None
        levels = getattr(getattr(model, "model", None), "reasoning_efforts", None) or {}
        return clean if clean in levels else None

    def task_summaries(self) -> list[dict[str, Any]]:
        summaries = []
        for task in self._tasks():
            summaries.append(
                {
                    "id": task.get("id"),
                    "title": task.get("title") or "新对话",
                    "status": task.get("status") or "aligning",
                    "updated_at": task.get("updated_at") or task.get("created_at"),
                    "working": bool(self._active_worker(task)),
                    "card_pending": bool(
                        (card := self._active_card(task)) is not None and card.get("status") == "pending"
                    ),
                }
            )
        return summaries

    def snapshot(self) -> dict[str, Any]:
        active = self._active_task()
        summaries = self.task_summaries()
        default_model = "demo" if self.demo else self.models.config.default_model
        if isinstance(default_model, str) and "::" in default_model:
            default_model = default_model.split("::", 1)[1]
        return {
            "workspace": self._workspace_payload(),
            "model_configured": bool(self.demo or self.models.resolve(None) is not None),
            "default_model": default_model,
            "settings": self._settings_payload(),
            "active_task_id": active.get("id") if active else None,
            "thinking": bool(active.get("thinking")) if active else False,
            "tasks": summaries,
            "task": self._task_view(active) if active else None,
        }

    def _task_view(self, task: dict[str, Any]) -> dict[str, Any]:
        card = self._active_card(task)
        result = self._active_result(task)
        worker = self._last_worker(task)
        worker_view = None
        if worker is not None:
            worker_view = {
                "id": worker.get("id"),
                "task": worker.get("task"),
                "status": worker.get("status"),
                "started_at": worker.get("started_at"),
                "finished_at": worker.get("finished_at"),
                "steps": list(worker.get("steps") or [])[-60:],
                "report": worker.get("report"),
                "error": worker.get("error") or "",
                "changed_files": list(worker.get("changed_files") or []),
                "branch": worker.get("branch") or "",
                "worktree": worker.get("worktree") or "",
                "waiting_approval": worker.get("waiting_approval"),
            }
        approval = self._pending_approval(task)
        return {
            "id": task.get("id"),
            "title": task.get("title") or "新对话",
            "status": task.get("status") or "aligning",
            "created_at": task.get("created_at"),
            "updated_at": task.get("updated_at"),
            "thinking": bool(task.get("thinking")),
            "messages": list(task.get("messages") or []),
            "card": card,
            "worker": worker_view,
            "result": result,
            "pending_approval": approval,
        }

    # ---- supervisor prompt & tools -----------------------------------
    def _state_instruction(self, task: dict[str, Any], trigger: str) -> str:
        status = task.get("status")
        active_worker = self._active_worker(task)
        card = self._active_card(task)
        approved = self._approved_card(task)
        lines: list[str] = []
        if status in ("aligning", "awaiting_approval"):
            lines.append(
                "现在处于对齐阶段：只能只读了解项目、用大白话和老板确认关键问题，"
                "或调用 submit_alignment_card 提交对齐卡。绝对不要派工、不要假设老板已经同意。"
            )
            if card is not None and card.get("status") == "pending":
                lines.append("已有一张对齐卡等待老板确认；如果老板提出修改，请修订后重新提交对齐卡。")
        elif active_worker is not None:
            lines.append("worker 正在干活，你暂时看不到它的中间步骤。不要派新活；如果老板问起，简短说明进度并建议等待或停止。")
        elif approved is not None:
            lines.append(
                "方案已获老板批准，你正在执行阶段：可以调用 dispatch_worker 把工单派给 worker；"
                "worker 已完成后，用 submit_result_card 向老板汇报；若方案需调整，重新 submit_alignment_card 请老板确认。"
            )
        else:
            lines.append("当前没有已批准方案，请先和老板对齐并调用 submit_alignment_card。")
        if trigger == "approved":
            lines.append("老板刚点了「按这个做」：请立刻调用 dispatch_worker 派工给 worker，不要只回复文字。")
        elif trigger == "worker_done":
            last = self._last_worker(task)
            last_status = (last or {}).get("status")
            if last_status == "failed":
                lines.append("worker 执行失败，请查看回报，用大白话向老板说明并给出下一步建议（调用 submit_result_card），或重新派工/调整方案。")
            else:
                lines.append("worker 已完成工作，请检查回报：用 submit_result_card 用大白话向老板汇报；如还需补做可再次 dispatch_worker；如方案需变则重新提交对齐卡。")
        elif trigger == "rework":
            lines.append("老板要求返工：按老板的反馈继续派工（dispatch_worker）或先调整方案（submit_alignment_card）。")
        elif trigger == "revise":
            lines.append("老板要求继续修改方案：请根据反馈修订并重新提交对齐卡。")
        return "\n".join(lines)

    def _build_supervisor_messages(self, task: dict[str, Any], trigger: str, extra_note: str = "") -> list[dict[str, Any]]:
        settings = self._settings_payload()
        card = self._approved_card(task) or self._active_card(task)
        notice = ""
        if self._recovered_flag():
            notice = "（提示：上次服务重启过，未完成的 worker 已标记为停止。）\n"
        system_parts = [
            SUPERVISOR_SYSTEM_PROMPT.strip(),
            "## 老板偏好（必须遵守）\n" + (settings["boss_preferences"] or DEFAULT_BOSS_PREFERENCES),
            "## 当前状态\n任务："
            + (task.get("title") or "新对话")
            + "\n阶段："
            + self._status_label(str(task.get("status") or "aligning"))
            + "\n"
            + self._state_instruction(task, trigger),
            "## 当前方案" + "\n" + (_card_text(card) if card is not None else "（暂无）"),
            "## 工作目录\n" + (str(self.root) if self.root is not None else "（演示模式）") + "\n只读查看可用 read / grep / git_diff / git_log。",
        ]
        messages: list[dict[str, Any]] = [{"role": "system", "content": "\n\n".join(p for p in system_parts if p)}]
        if notice:
            messages.append({"role": "user", "content": notice})
        for entry in task.get("history", []):
            role = entry.get("role")
            content = str(entry.get("content") or "")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        if extra_note:
            messages.append({"role": "user", "content": extra_note})
        return messages

    def _recovered_flag(self) -> bool:
        flag = bool(self.state.pop("_recovered", False))
        return flag

    @staticmethod
    def _status_label(status: str) -> str:
        return {
            "aligning": "对齐中",
            "awaiting_approval": "等你确认",
            "executing": "执行中",
            "reviewing": "待验收",
            "done": "已完成",
        }.get(status, status)

    def _supervisor_tools(self, task: dict[str, Any]) -> list[dict[str, Any]]:
        read_specs = list(domain_tool_specs(list(READ_TOOLS)))
        if self._active_worker(task) is not None:
            return read_specs
        specs = read_specs + [ALIGNMENT_TOOL_SPEC]
        status = task.get("status")
        if status in ("executing", "reviewing") and self._approved_card(task) is not None:
            specs.append(DISPATCH_TOOL_SPEC)
        if status in ("executing", "reviewing") and self._latest_finished_worker(task) is not None:
            specs.append(RESULT_TOOL_SPEC)
        return specs

    # ---- supervisor tool execution (all *_locked assume lock held) ----
    async def _exec_supervisor_tool_locked(self, task: dict[str, Any], name: str, args: dict[str, Any]) -> tuple[str, bool]:
        if name in READ_TOOLS:
            tool = DOMAIN_TOOLS.get(name)
            if tool is None:
                return f"未知工具：{name}", False
            if self.root is None:
                return "演示模式不访问文件。", False
            try:
                out = await asyncio.to_thread(tool.run, self.root, args)
            except Exception as exc:  # noqa: BLE001
                out = f"工具执行失败：{exc}"
            return str(out)[:4000], False
        if name == "submit_alignment_card":
            if self._active_worker(task) is not None:
                return "worker 正在干活，现在不能改方案；等它完成或先停止 worker。", False
            understanding = _as_text(args.get("understanding"))
            plan = _as_text(args.get("plan"))
            risks = _as_text(args.get("risks"))
            questions = _as_list(args.get("questions"))
            if not plan:
                return "对齐卡缺少「打算怎么做」（plan），请写清楚后再提交。", False
            if not understanding:
                understanding = "（CoCo 没有写明理解）"
            now = _now()
            for existing in task.get("cards", []):
                if existing.get("status") in ("pending", "approved"):
                    existing["status"] = "superseded"
            for result in task.get("results", []):
                if result.get("status") == "pending":
                    result["status"] = "superseded"
            task["active_result_id"] = None
            card = {
                "id": _uid("card"),
                "understanding": understanding,
                "plan": plan,
                "risks": risks,
                "questions": questions,
                "status": "pending",
                "created_at": now,
                "feedback": "",
            }
            task.setdefault("cards", []).append(card)
            task["active_card_id"] = card["id"]
            task["status"] = "awaiting_approval"
            self._append_history(task, "assistant", "【对齐卡】\n" + _card_text(card))
            self._touch(task)
            return "对齐卡已提交，等待老板点「按这个做」或「再改改」。在老板确认前不要派工或做任何修改。", True
        if name == "dispatch_worker":
            if task.get("status") not in ("executing", "reviewing"):
                return "老板还没有批准方案，不能派活。请先提交对齐卡并等老板点「按这个做」。", False
            approved = self._approved_card(task)
            if approved is None:
                return "还没有已批准的对齐方案，不能派工。", False
            if self._active_worker(task) is not None:
                return "已经有 worker 在干活了，等它完成或先停止它。", False
            brief = _as_text(args.get("task"))
            if not brief:
                return "派工缺少 task 工单说明。", False
            for result in task.get("results", []):
                if result.get("status") == "pending":
                    result["status"] = "superseded"
            task["active_result_id"] = None
            run = _new_run(brief)
            task.setdefault("worker_runs", []).append(run)
            task["status"] = "executing"
            self._touch(task)
            self._save()
            self._notify()
            card_snapshot = dict(approved)
            worker_task = asyncio.create_task(self._run_worker(task["id"], run["id"], brief, card_snapshot))
            self._worker_tasks[run["id"]] = worker_task
            return f"已派工给 worker（工单 {run['id']}），等 worker 完成后会汇报。", False
        if name == "submit_result_card":
            if self._active_worker(task) is not None:
                return "worker 还在干活，等它完成后再向老板汇报。", False
            if task.get("status") not in ("executing", "reviewing"):
                return "现在不是汇报结果的阶段。", False
            finished = self._latest_finished_worker(task)
            if finished is None:
                return "还没有 worker 完成工作，不能生成结果卡。", False
            conclusion = _as_text(args.get("conclusion"))
            done = _as_text(args.get("done"))
            verification = _as_text(args.get("verification"))
            risks = _as_text(args.get("risks"))
            next_step = _as_text(args.get("next_step"))
            if not conclusion:
                return "结果卡缺少结论（conclusion），请用一句大白话写清结果。", False
            for existing in task.get("results", []):
                if existing.get("status") in ("pending", "accepted"):
                    existing["status"] = "superseded"
            result = {
                "id": _uid("res"),
                "conclusion": conclusion,
                "done": done,
                "verification": verification,
                "risks": risks,
                "next_step": next_step,
                "status": "pending",
                "created_at": _now(),
            }
            task.setdefault("results", []).append(result)
            task["active_result_id"] = result["id"]
            task["status"] = "reviewing"
            self._append_history(task, "assistant", "【结果卡】\n" + _result_text(result))
            self._touch(task)
            return "结果卡已发给老板，等待老板验收或要求返工。", True
        return f"未知工具：{name}", False

    # ---- supervisor model turn ---------------------------------------
    def _pending_action_needed(self, task: dict[str, Any], trigger: str) -> bool:
        if self._active_worker(task) is not None:
            return False
        status = task.get("status")
        if trigger == "worker_done" and status in ("executing", "reviewing"):
            return self._active_result(task) is None and self._latest_finished_worker(task) is not None
        if trigger == "approved" and status == "executing":
            return self._approved_card(task) is not None
        if trigger == "rework" and status in ("executing", "reviewing"):
            return True
        return False

    def _fallback_result_card_locked(self, task: dict[str, Any], text: str) -> None:
        finished = self._latest_finished_worker(task)
        if finished is None:
            return
        report = finished.get("report") or {}
        result = {
            "id": _uid("res"),
            "conclusion": (text or "").strip()[:2000] or "worker 已完成工作。",
            "done": str(report.get("summary") or ""),
            "verification": str(report.get("verification") or ""),
            "risks": str(report.get("risks") or ""),
            "next_step": "",
            "status": "pending",
            "created_at": _now(),
        }
        task.setdefault("results", []).append(result)
        task["active_result_id"] = result["id"]
        task["status"] = "reviewing"
        self._append_history(task, "assistant", "【结果卡】\n" + _result_text(result))
        self._touch(task)

    async def _run_supervisor_turn_locked(self, task_id: str, trigger: str, extra_note: str = "") -> None:
        task = self._task(task_id)
        model_ref = str(self.state["settings"].get("supervisor_model") or "default")
        model = self.models.resolve(model_ref)
        if model is None:
            self._append_message(task, "system", "还没有配置模型：请打开设置，添加服务商并选择默认模型。")
            self._touch(task)
            self._save()
            self._notify()
            return
        task["thinking"] = True
        self._touch(task)
        self._save()
        self._notify()
        messages = self._build_supervisor_messages(task, trigger, extra_note)
        nudge_used = 0
        effort = self._effort_for(model, self.state["settings"].get("supervisor_reasoning_effort"))
        try:
            for _ in range(MAX_SUPERVISOR_STEPS):
                tools = self._supervisor_tools(task)
                try:
                    reply = await chat(model, messages, tools, temperature=0.2, reasoning_effort=effort)
                except LLMError as exc:
                    self._append_message(task, "system", f"CoCo 调用模型失败：{exc}。可以直接再发一次，或检查模型配置。")
                    break
                except Exception as exc:  # noqa: BLE001
                    self._append_message(task, "system", f"CoCo 调用模型失败：{exc}")
                    break
                if not reply.tool_calls:
                    text = (reply.content or "").strip()
                    need_action = self._pending_action_needed(task, trigger)
                    if need_action and nudge_used < 1:
                        nudge_used += 1
                        if text:
                            messages.append({"role": "assistant", "content": text})
                        nudge = "（系统提醒）不要只回复文字，请按当前阶段调用合适的工具：submit_alignment_card / dispatch_worker / submit_result_card。"
                        messages.append({"role": "user", "content": nudge})
                        continue
                    if text:
                        self._append_message(task, "supervisor", text)
                        self._append_history(task, "assistant", text)
                    if need_action and trigger == "worker_done":
                        self._fallback_result_card_locked(task, text or "worker 已完成工作。")
                    break
                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": reply.content or None,
                    "tool_calls": [
                        {
                            "id": str(call.get("id") or _uid("call")),
                            "type": "function",
                            "function": {
                                "name": str(call.get("name") or ""),
                                "arguments": json.dumps(call.get("arguments") or {}, ensure_ascii=False),
                            },
                        }
                        for call in reply.tool_calls
                    ],
                }
                messages.append(assistant_msg)
                stop_turn = False
                for call in reply.tool_calls:
                    result_text, stop = await self._exec_supervisor_tool_locked(
                        task, str(call.get("name") or ""), call.get("arguments") or {}
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(call.get("id") or ""),
                            "content": result_text,
                        }
                    )
                    self._save()
                    self._notify()
                    if stop:
                        stop_turn = True
                        break
                if stop_turn:
                    break
        finally:
            task["thinking"] = False
            self._touch(task)
            self._save()
            self._notify()

    # ---- public owner actions ----------------------------------------
    async def submit_boss_message(self, text: str, task_id: str | None = None) -> dict[str, Any]:
        self._require_not_demo()
        clean = (text or "").strip()
        if not clean:
            raise ValueError("消息不能为空")
        async with self._lock:
            task: dict[str, Any] | None
            if task_id:
                task = self._task(task_id)
            else:
                task = self._active_task()
            if task is None or task.get("status") == "done":
                task = self._create_task_locked(_make_title(clean))
            elif not task.get("messages"):
                task["title"] = _make_title(clean)
            self.state["active_task_id"] = task["id"]
            self._append_message(task, "boss", clean)
            self._append_history(task, "user", clean)
            self._touch(task)
            self._save()
            self._notify()
            await self._run_supervisor_turn_locked(task["id"], "boss")
            return self.snapshot()

    async def create_task(self) -> dict[str, Any]:
        self._require_not_demo()
        async with self._lock:
            self._create_task_locked("新对话")
            self._save()
            self._notify()
            return self.snapshot()

    async def activate_task(self, task_id: str) -> dict[str, Any]:
        async with self._lock:
            task = self._task(task_id)
            self.state["active_task_id"] = task["id"]
            self._save()
            self._notify()
            return self.snapshot()

    async def approve_card(self, task_id: str | None = None) -> dict[str, Any]:
        self._require_not_demo()
        async with self._lock:
            task = self._task(task_id)
            if task.get("status") != "awaiting_approval":
                raise ValueError("当前没有待确认的对齐方案")
            card = self._active_card(task)
            if card is None or card.get("status") != "pending":
                raise ValueError("当前没有待确认的对齐方案")
            card["status"] = "approved"
            task["status"] = "executing"
            self._append_message(task, "system", "你点了「按这个做」，方案已批准。")
            self._append_history(
                task,
                "user",
                "老板已点了「按这个做」，方案批准。请按方案调用 dispatch_worker 派工给 worker。",
            )
            self._touch(task)
            self._save()
            self._notify()
            await self._run_supervisor_turn_locked(task["id"], "approved")
            return self.snapshot()

    async def submit_feedback(self, text: str, task_id: str | None = None, kind: str = "auto") -> dict[str, Any]:
        self._require_not_demo()
        clean = (text or "").strip()
        if not clean:
            raise ValueError("反馈不能为空")
        async with self._lock:
            task = self._task(task_id)
            if self._active_worker(task) is not None:
                raise ValueError("worker 正在干活，请先停止 worker再调整方案")
            if kind == "auto":
                kind = "revise" if task.get("status") in ("aligning", "awaiting_approval") else "rework"
            if kind == "revise":
                if task.get("status") not in ("aligning", "awaiting_approval"):
                    raise ValueError("当前不在对齐阶段")
                card = self._active_card(task)
                if card is not None and card.get("status") == "pending":
                    card["status"] = "superseded"
                    card["feedback"] = clean
                task["active_card_id"] = None
                self._append_message(task, "boss", clean)
                self._append_history(task, "user", "老板要求再改改方案：" + clean)
                task["status"] = "aligning"
                self._touch(task)
                self._save()
                self._notify()
                await self._run_supervisor_turn_locked(task["id"], "revise")
                return self.snapshot()
            if kind == "rework":
                if task.get("status") not in ("reviewing", "executing"):
                    raise ValueError("当前没有可返工的结果")
                result = self._active_result(task)
                if result is not None:
                    result["status"] = "superseded"
                task["active_result_id"] = None
                self._append_message(task, "boss", clean)
                self._append_history(task, "user", "老板要求返工：" + clean)
                task["status"] = "executing"
                self._touch(task)
                self._save()
                self._notify()
                await self._run_supervisor_turn_locked(task["id"], "rework")
                return self.snapshot()
            raise ValueError("未知的反馈类型")

    async def accept_result(self, task_id: str | None = None) -> dict[str, Any]:
        self._require_not_demo()
        async with self._lock:
            task = self._task(task_id)
            result = self._active_result(task)
            if task.get("status") != "reviewing" or result is None or result.get("status") != "pending":
                raise ValueError("当前没有待验收的结果")
            result["status"] = "accepted"
            task["status"] = "done"
            self._append_message(task, "system", "已验收通过，对话完成。")
            self._touch(task)
            self._save()
            self._notify()
            return self.snapshot()

    async def stop_worker(self, task_id: str | None = None) -> dict[str, Any]:
        self._require_not_demo()
        async with self._lock:
            task = self._task(task_id)
            run = self._active_worker(task)
            if run is None:
                raise ValueError("当前没有正在干活的worker")
            run["status"] = "stopped"
            run["finished_at"] = _now()
            run["error"] = "老板停止了worker"
            run["waiting_approval"] = None
            for approval in task.get("approvals", []):
                if approval.get("status") == "pending":
                    approval["status"] = "cancelled"
                    approval["resolved_at"] = _now()
                    fut = self._approval_waiters.pop(str(approval.get("id") or ""), None)
                    if fut is not None and not fut.done():
                        fut.set_result("cancelled")
            worker_task = self._worker_tasks.pop(run["id"], None)
            if worker_task is not None and not worker_task.done():
                worker_task.cancel()
            task["status"] = "reviewing"
            task["active_result_id"] = None
            self._append_message(task, "system", "你停止了worker。")
            self._append_message(task, "supervisor", "已经停下来了。要改方案还是继续，直接告诉我就行。")
            self._append_history(task, "user", "老板停止了正在干活的worker。")
            self._touch(task)
            self._save()
            self._notify()
            return self.snapshot()

    async def resolve_approval(self, approval_id: str, decision: str, task_id: str | None = None) -> dict[str, Any]:
        self._require_not_demo()
        raw = str(decision or "").strip().lower()
        if raw in ("approved", "approve", "allow", "allowed", "allowed-once", "allowed_once", "yes"):
            outcome = "approved"
        elif raw in ("cancelled", "canceled", "cancel"):
            outcome = "cancelled"
        else:
            outcome = "rejected"
        async with self._lock:
            task = self._task(task_id)
            found = None
            for approval in task.get("approvals", []):
                if approval.get("id") == approval_id and approval.get("status") == "pending":
                    found = approval
                    break
            if found is None:
                raise ValueError("这个审批已经处理过或不存在")
            found["status"] = outcome
            found["resolved_at"] = _now()
            fut = self._approval_waiters.pop(approval_id, None)
            if fut is not None and not fut.done():
                fut.set_result(outcome)
            self._touch(task)
            self._save()
            self._notify()
            return self.snapshot()

    async def update_settings(self, data: dict[str, Any]) -> dict[str, Any]:
        self._require_not_demo()
        async with self._lock:
            settings = self.state.setdefault("settings", _default_settings())
            if "boss_preferences" in data and isinstance(data.get("boss_preferences"), str):
                pref = data["boss_preferences"].strip()
                if len(pref) > 6000:
                    raise ValueError("老板偏好太长了（最多 6000 字）")
                settings["boss_preferences"] = pref
            if "execution_mode" in data:
                mode = str(data.get("execution_mode") or "").strip()
                if mode not in ("approve_plan", "ask_each"):
                    raise ValueError("execution_mode 只能是 approve_plan 或 ask_each")
                settings["execution_mode"] = mode
            for key in ("supervisor_model", "worker_model"):
                if key in data:
                    value = str(data.get(key) or "default").strip() or "default"
                    if value != "default" and self.models.find_entry(value) is None:
                        raise ValueError(f"未知模型：{value}")
                    settings[key] = value
            for key in ("supervisor_reasoning_effort", "worker_reasoning_effort"):
                if key in data:
                    value = str(data.get(key) or "").strip()
                    if len(value) > 60:
                        raise ValueError("思考强度档位太长了")
                    settings[key] = value
            self._save()
            self._notify()
            return self.snapshot()

    # ---- worker execution --------------------------------------------
    def _worker_system_prompt(self, task: dict[str, Any], card: dict[str, Any], info: WorktreeInfo | None) -> str:
        settings = self._settings_payload()
        where = str(self.root) if self.root is not None else "（演示模式）"
        if info is not None:
            where = f"独立工作区 {info.rel_path}（分支 {info.branch}）"
        parts = [
            WORKER_SYSTEM_PROMPT.strip(),
            "## 老板偏好（汇报时遵守）\n" + (settings["boss_preferences"] or DEFAULT_BOSS_PREFERENCES),
            "## 已批准方案\n" + _card_text(card),
            "## 工作目录\n" + where,
        ]
        return "\n\n".join(parts)

    @staticmethod
    def _worker_tool_specs() -> list[dict[str, Any]]:
        return list(domain_tool_specs(list(WORKER_TOOLS))) + [REPORT_WORK_TOOL_SPEC]

    async def _worker_step(self, task_id: str, run_id: str, tool: str, args_text: str, result_text: str) -> None:
        async with self._lock:
            task = self._task(task_id)
            run = next((r for r in task.get("worker_runs", []) if r.get("id") == run_id), None)
            if run is None or run.get("status") != "working":
                return
            steps = run.setdefault("steps", [])
            steps.append({"tool": tool, "args": args_text, "result": result_text[:1200], "ts": _now()})
            if len(steps) > 120:
                del steps[: len(steps) - 120]
            self._touch(task)
            self._save()
            self._notify()

    async def _request_worker_approval(
        self, task_id: str, run_id: str, tool_name: str, args: dict[str, Any]
    ) -> bool:
        approval_id = _uid("appr")
        detail = _summarize_args(tool_name, args)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[str] = loop.create_future()
        async with self._lock:
            task = self._task(task_id)
            run = next((r for r in task.get("worker_runs", []) if r.get("id") == run_id), None)
            if run is None or run.get("status") != "working":
                return False
            task.setdefault("approvals", []).append(
                {
                    "id": approval_id,
                    "worker_run_id": run_id,
                    "tool": tool_name,
                    "detail": detail,
                    "status": "pending",
                    "created_at": _now(),
                    "resolved_at": None,
                }
            )
            run["waiting_approval"] = approval_id
            self._approval_waiters[approval_id] = fut
            self._touch(task)
            self._save()
            self._notify()
        try:
            decision = await fut
            return decision == "approved"
        except asyncio.CancelledError:
            return False
        finally:
            self._approval_waiters.pop(approval_id, None)
            async with self._lock:
                task = self._task(task_id)
                run = next((r for r in task.get("worker_runs", []) if r.get("id") == run_id), None)
                if run is not None and run.get("waiting_approval") == approval_id:
                    run["waiting_approval"] = None
                for approval in task.get("approvals", []):
                    if approval.get("id") == approval_id and approval.get("status") == "pending":
                        approval["status"] = "cancelled"
                        approval["resolved_at"] = _now()
                self._save()
                self._notify()

    @staticmethod
    def _parse_report(args: dict[str, Any], fallback_summary: str = "") -> dict[str, Any]:
        summary = _as_text(args.get("summary")) or fallback_summary.strip() or "（worker 没有填写总结）"
        return {
            "summary": summary,
            "changed_files": _as_list(args.get("changed_files")),
            "verification": _as_text(args.get("verification")),
            "risks": _as_text(args.get("risks")),
        }

    @staticmethod
    def _git_status_files(root: Path) -> list[str]:
        try:
            proc = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=str(root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return []
        if proc.returncode != 0:
            return []
        files: list[str] = []
        for line in (proc.stdout or "").splitlines():
            if len(line) < 4:
                continue
            path = line[3:].strip()
            if " -> " in path:
                path = path.split(" -> ", 1)[1].strip()
            path = path.strip('"')
            if path:
                files.append(path)
        return files

    async def _run_worker(self, task_id: str, run_id: str, brief: str, card: dict[str, Any]) -> None:
        info: WorktreeInfo | None = None
        tool_root = self.root or Path.cwd()
        touched: set[str] = set()
        try:
            if self.root is not None and not self.demo:
                info, wt_error = create_worktree(self.root, "supervisor", run_id, "worker")
                if wt_error:
                    await self._worker_step(task_id, run_id, "system", "", "无法创建独立工作区：" + wt_error + "；改用项目根目录。")
                if info is not None:
                    tool_root = info.path
            model = self.models.resolve(str(self.state["settings"].get("worker_model") or "default"))
            if model is None:
                raise RuntimeError("还没有配置worker 模型")
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": self._worker_system_prompt(self._task(task_id), card, info)},
                {"role": "user", "content": "工单：\n" + brief + "\n\n完成后必须调用 report_work 汇报。"},
            ]
            tools = self._worker_tool_specs()
            report: dict[str, Any] | None = None
            last_text = ""
            settings = self._settings_payload()
            effort = self._effort_for(model, settings.get("worker_reasoning_effort"))
            for _ in range(MAX_WORKER_STEPS):
                try:
                    reply = await chat(model, messages, tools, temperature=0.2, reasoning_effort=effort)
                except LLMError as exc:
                    raise RuntimeError(f"worker 调用模型失败：{exc}") from exc
                if not reply.tool_calls:
                    last_text = (reply.content or "").strip()
                    break
                messages.append(
                    {
                        "role": "assistant",
                        "content": reply.content or None,
                        "tool_calls": [
                            {
                                "id": str(call.get("id") or _uid("call")),
                                "type": "function",
                                "function": {
                                    "name": str(call.get("name") or ""),
                                    "arguments": json.dumps(call.get("arguments") or {}, ensure_ascii=False),
                                },
                            }
                            for call in reply.tool_calls
                        ],
                    }
                )
                done_calls = False
                for call in reply.tool_calls:
                    name = str(call.get("name") or "")
                    args = call.get("arguments") or {}
                    call_id = str(call.get("id") or _uid("call"))
                    if name == "report_work":
                        report = self._parse_report(args, last_text)
                        messages.append({"role": "tool", "tool_call_id": call_id, "content": "已收到汇报，结束工作。"})
                        await self._worker_step(task_id, run_id, "report_work", "提交汇报", "已收到汇报")
                        done_calls = True
                        break
                    tool = DOMAIN_TOOLS.get(name)
                    if tool is None or name not in WORKER_TOOLS:
                        result_text = f"未知或不允许的工具：{name}"
                        messages.append({"role": "tool", "tool_call_id": call_id, "content": result_text})
                        await self._worker_step(task_id, run_id, name or "unknown", _summarize_args(name, args), result_text)
                        continue
                    if tool.needs_approval and settings["execution_mode"] == "ask_each":
                        allowed = await self._request_worker_approval(task_id, run_id, name, args)
                        if not allowed:
                            result_text = "老板没有允许这次操作，工具没有执行；请换一种做法，或在 report_work 里说明。"
                            messages.append({"role": "tool", "tool_call_id": call_id, "content": result_text})
                            await self._worker_step(task_id, run_id, name, _summarize_args(name, args), "已拒绝，未执行")
                            continue
                    timeout_s = max(1.0, min(tool.timeout_ms, 120_000) / 1000.0)
                    try:
                        result_text = await asyncio.wait_for(asyncio.to_thread(tool.run, tool_root, args), timeout=timeout_s)
                    except TimeoutError:
                        result_text = f"工具超时（{tool.timeout_ms}ms）"
                    except Exception as exc:  # noqa: BLE001
                        result_text = f"工具执行失败：{exc}"
                    if name in ("write", "edit"):
                        touched.add(str(args.get("path") or "").strip())
                    messages.append({"role": "tool", "tool_call_id": call_id, "content": result_text})
                    await self._worker_step(task_id, run_id, name, _summarize_args(name, args), str(result_text))
                if done_calls:
                    break
            if report is None:
                report = {
                    "summary": last_text or "（worker 没有提交结构化汇报）",
                    "changed_files": [],
                    "verification": "",
                    "risks": "",
                }
            if info is not None:
                changed = self._git_status_files(info.path)
                keep = worktree_has_changes(info.path)
                branch = info.branch if keep else ""
                rel = info.rel_path if keep else ""
                if not keep:
                    remove_worktree(self.root, info.path, info.branch)
            else:
                changed = self._git_status_files(tool_root) if self.root is not None else []
                branch = ""
                rel = ""
            if not changed:
                changed = [p for p in sorted(touched) if p]
            if not report.get("changed_files"):
                report["changed_files"] = changed
            else:
                for path in changed:
                    if path not in report["changed_files"]:
                        report["changed_files"].append(path)
            report["branch"] = branch
            report["worktree"] = rel
            async with self._lock:
                task = self._task(task_id)
                run = next((r for r in task.get("worker_runs", []) if r.get("id") == run_id), None)
                if run is None:
                    return
                if run.get("status") == "stopped":
                    return
                run["status"] = "done"
                run["finished_at"] = _now()
                run["report"] = report
                run["changed_files"] = changed
                run["branch"] = branch
                run["worktree"] = rel
                run["waiting_approval"] = None
                self._append_history(task, "user", self._worker_report_text(run))
                self._touch(task)
                self._save()
                self._notify()
                if not self._closed:
                    await self._run_supervisor_turn_locked(task_id, "worker_done")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            async with self._lock:
                task = self._task(task_id)
                run = next((r for r in task.get("worker_runs", []) if r.get("id") == run_id), None)
                if run is None or run.get("status") == "stopped":
                    return
                run["status"] = "failed"
                run["finished_at"] = _now()
                run["error"] = str(exc)[:500]
                run["report"] = {
                    "summary": "执行失败：" + str(exc)[:300],
                    "changed_files": [],
                    "verification": "",
                    "risks": "",
                }
                self._append_history(task, "user", self._worker_report_text(run))
                self._touch(task)
                self._save()
                self._notify()
                if not self._closed:
                    await self._run_supervisor_turn_locked(task_id, "worker_done")
        finally:
            self._worker_tasks.pop(run_id, None)

    @staticmethod
    def _worker_report_text(run: dict[str, Any]) -> str:
        report = run.get("report") or {}
        lines = [
            "【worker 汇报】",
            "工单：" + str(run.get("task") or ""),
            "状态：" + str(run.get("status") or ""),
        ]
        if run.get("error"):
            lines.append("错误：" + str(run["error"]))
        lines.extend(
            [
                "摘要：" + str(report.get("summary") or ""),
                "验证：" + str(report.get("verification") or ""),
                "风险：" + str(report.get("risks") or ""),
                "改动文件：" + (", ".join(report.get("changed_files") or []) or "（无）"),
            ]
        )
        if run.get("branch"):
            lines.append("分支：" + str(run["branch"]))
        return "\n".join(lines)

    async def stop(self) -> None:
        self._closed = True
        pending = [task for task in self._worker_tasks.values() if not task.done()]
        for task in pending:
            task.cancel()
        self._worker_tasks.clear()
        for approval_id, fut in list(self._approval_waiters.items()):
            if not fut.done():
                fut.cancel()
            self._approval_waiters.pop(approval_id, None)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
