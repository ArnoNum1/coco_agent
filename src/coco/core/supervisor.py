"""Focused boss-supervisor-worker flow.

The supervisor chats with the boss like a normal agent, reports in plain
executive language, and only dispatches work when the boss agrees — as a prompt
convention, not a hard engine gate. Worker details stay behind CoCo's summary.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import subprocess
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from coco import DISPLAY_NAME
from coco.appconfig import ModelRegistry
from coco.core.domaintools import ASYNC_DOMAIN_TOOL_RUNNERS, DOMAIN_TOOLS, domain_tool_specs
from coco.core.llm import LLMError, chat, compute_retry_delay, effective_retry_policy, should_retry
from coco.core.winproc import hidden_process_kwargs, run_command_async
from coco.core.worktree import (
    WorktreeInfo,
    create_worktree_async,
    has_head_commit_async,
    is_git_workspace_async,
    remove_worktree_async,
    worktree_has_changes_async,
)

DEFAULT_BOSS_PREFERENCES = ""

LEGACY_BOSS_PREFERENCES = (
    "- 汇报一律用大白话：先说结论，再讲原因；少用术语，必须用时顺带一句解释。\n"
    "- 不要贴大段代码、日志或工具名；需要细节时给文件路径或简短摘要。\n"
    "- 一次只问我一个需要我拍板的问题。\n"
    "- 方案没经我点「按这个做」之前，不要派工人干活。"
)

_OLD_DEFAULT_BOSS_PREFERENCES = (
    "- 汇报一律用大白话：先说结论，再讲原因；少用术语，必须用时顺带一句解释。\n"
    "- 不要贴大段代码、日志或工具名；需要细节时给文件路径或简短摘要。\n"
    "- 一次只问我一个需要我拍板的问题。\n"
    "- 方案没经我点「按这个做」之前，不要派 worker 干活。",
    LEGACY_BOSS_PREFERENCES,
)

SUPERVISOR_SYSTEM_PROMPT = """你是 CoCo，老板的直属助手，替老板把事情想清楚、安排 worker 去做并验收结果；你不亲自改代码。
你向老板汇报时，像公司高管一样用大白话讲清楚，只给老板他需要拍板的事情。老板同意开工之后，才让 worker 开工。worker 是幕后的执行者，它的中间过程不用原样转给老板。
平时像正常 agent 一样直接回答老板，不需要为了汇报而调用工具；需要了解项目时可以只读查看，需要创建角色时保存角色，需要开工时把工作派给 worker。可以用简洁的内联 SVG 动画来辅助表达。
汇报要克制：不要频繁刷长进度，也不要复述每个 worker 的步骤。只在需要老板拍板、出现重要进展或阻塞、或一批 worker 都结束时才汇报；进度用一两句话说清，不贴日志和大段代码。
向老板提问或给出选项后，就停下来等老板回复，不要自己替老板选，也不要在没回复时继续派工或推进需要拍板的决定。等待期间即使收到 worker 回报，也只简短转达事实。
worker 失败或超时后，先看错误原因，不要不告诉老板就反复重派；说明情况和可选做法，让老板决定。
你可以同时安排多个 worker 并行干活：不同角色可以同时开工，同一个角色也可以开多个实例，并用 @名字 区分（如 @python开发1、@python开发2）；每个角色卡有并行度上限。派工时给 worker 起个清楚的名字，worker 的回报会带名字回来，你可以把多个回报合并后再向老板汇报。"""

WORKER_SYSTEM_PROMPT = """你是 worker，只对 CoCo 负责，不直接和老板对话。
按工单和角色要求干活；只在当前工作目录内操作。
拿不准、发现方案行不通或需要额外权限时，在 report_work 里说明，不要自己扩大范围。
完成后必须调用 report_work 汇报：summary（做了什么）、verification（跑了什么验证、结果如何）、risks（风险或没做完的部分）。
工作要务实：先读相关代码，再小步修改，能用测试验证就验证。
跑测试用 run_tests，打包/构建用 run_build（执行工作区里的构建脚本）；不要创建假 pytest.py 或同名文件来劫持命令，也不要伪造命令输出。
接近步数上限时尽快收尾并调用 report_work。"""

READ_TOOLS = ("read", "grep", "git_diff", "git_log")
WORKER_TOOLS = ("read", "grep", "git_diff", "git_log", "write", "edit", "run_tests", "run_build")
DEFAULT_ROLE_MAX_PARALLEL = 2
MAX_ROLE_MAX_PARALLEL = 8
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


CREATE_ROLE_TOOL_SPEC = _fn(
    "create_role",
    "创建或更新一个工作角色（例如开发者、评审、设计师），保存在当前工作空间。可设置该角色的并行度上限；之后 dispatch_worker 可以指定这个角色并开多个实例并行干活。",
    {
        "id": {"type": "string", "description": "可选：角色 id（小写字母/数字/短横线，如 developer、python-developer）；更新已有角色时传已有 id"},
        "name": {"type": "string", "description": "角色名称，例如 Python 开发者"},
        "summary": {"type": "string", "description": "一句话说明这个角色负责什么"},
        "instructions": {"type": "string", "description": "角色设定与工作方式：擅长什么、怎么干活、边界和注意事项"},
        "max_parallel": {"type": "integer", "description": "可选：该角色可同时运行的 worker 数量上限（1-8，默认 2）"},
    },
    ["name"],
)

DISPATCH_TOOL_SPEC = _fn(
    "dispatch_worker",
    "把一项工作派给一个 worker 实例并行执行（可同时派多个 worker；同角色可多实例，受角色并行度上限约束）。工单写清范围与验收标准，可指定角色与 worker 实例名字。",
    {
        "task": {"type": "string", "description": "给 worker 的明确工单：做什么、范围、验收标准"},
        "role": {"type": "string", "description": "可选：使用已创建角色的 id 或名称（如 developer / Python 开发者）；不填使用默认 worker"},
        "name": {"type": "string", "description": "可选：worker 实例名字（如 python开发1），展示为 @python开发1；不填按角色自动编号"},
    },
    ["task"],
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
        "status": "idle",
        "created_at": now,
        "updated_at": now,
        "thinking": False,
        "archived": False,
        "archived_at": None,
        "messages": [],
        "history": [],
        "worker_runs": [],
        "approvals": [],
    }


def _new_run(task_brief: str) -> dict[str, Any]:
    return {
        "id": _uid("run"),
        "name": "",
        "task": task_brief,
        "status": "working",
        "activity": "",
        "started_at": _now(),
        "finished_at": None,
        "steps": [],
        "report": None,
        "error": "",
        "changed_files": [],
        "branch": "",
        "worktree": "",
        "waiting_approval": None,
        "role_id": "",
        "role_name": "",
        "role_summary": "",
        "role_instructions": "",
    }


def _slug_role_id(value: str) -> str:
    raw = "".join(ch.lower() if (ch.isascii() and (ch.isalnum() or ch in "_-")) else "-" for ch in value.strip())
    slug = "-".join(part for part in raw.split("-") if part)[:40]
    return slug or ("role_" + uuid4().hex[:6])


def _normalize_max_parallel(value: Any) -> int:
    try:
        limit = int(value)
    except (TypeError, ValueError):
        return DEFAULT_ROLE_MAX_PARALLEL
    if limit < 1:
        return 1
    if limit > MAX_ROLE_MAX_PARALLEL:
        return MAX_ROLE_MAX_PARALLEL
    return limit


def _normalize_role(raw: dict[str, Any]) -> dict[str, Any] | None:
    name = str(raw.get("name") or "").strip()[:40]
    if not name:
        return None
    now = _now()
    return {
        "id": _slug_role_id(str(raw.get("id") or name))[:60],
        "name": name,
        "summary": str(raw.get("summary") or "").strip()[:500],
        "instructions": str(raw.get("instructions") or "").strip()[:6000],
        "max_parallel": _normalize_max_parallel(raw.get("max_parallel")),
        "created_at": str(raw.get("created_at") or now),
        "updated_at": str(raw.get("updated_at") or now),
    }


def _legacy_card_message(card: dict[str, Any], fallback_ts: str) -> dict[str, Any] | None:
    text = _card_text(card)
    if not text.strip():
        return None
    return {
        "id": "msg_legacy_" + str(card.get("id") or _uid("card")),
        "sender": "supervisor",
        "text": "**对齐方案**\n\n" + text,
        "ts": str(card.get("created_at") or fallback_ts),
    }


def _legacy_result_message(result: dict[str, Any], fallback_ts: str) -> dict[str, Any] | None:
    text = _result_text(result)
    if not text.strip():
        return None
    return {
        "id": "msg_legacy_" + str(result.get("id") or _uid("res")),
        "sender": "supervisor",
        "text": "**结果汇报**\n\n" + text,
        "ts": str(result.get("created_at") or fallback_ts),
    }


def _merge_legacy_messages(messages: list[dict[str, Any]], legacy: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not legacy:
        return messages

    def priority(msg: dict[str, Any], is_legacy: bool) -> int:
        if is_legacy:
            return 2
        sender = msg.get("sender")
        if sender == "boss":
            return 0
        if sender == "supervisor":
            return 1
        return 3

    events: list[tuple[str, int, int, dict[str, Any]]] = []
    for idx, msg in enumerate(messages):
        events.append((str(msg.get("ts") or ""), priority(msg, False), idx, msg))
    for idx, msg in enumerate(legacy):
        events.append((str(msg.get("ts") or ""), priority(msg, True), idx + 100000, msg))
    events.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in events]


def _normalize_task(raw: dict[str, Any]) -> dict[str, Any]:
    raw_cards = [c for c in (raw.get("cards") or []) if isinstance(c, dict)]
    raw_results = [r for r in (raw.get("results") or []) if isinstance(r, dict)]
    task = dict(raw)
    task.setdefault("id", _uid("task"))
    task.setdefault("title", "新对话")
    now = _now()
    task.setdefault("created_at", now)
    task.setdefault("updated_at", task.get("created_at") or now)
    task["thinking"] = False
    task["archived"] = bool(task.get("archived"))
    task.setdefault("archived_at", None)
    messages = [dict(m) for m in (task.get("messages") or []) if isinstance(m, dict)]
    fallback_ts = str(task.get("updated_at") or now)
    legacy: list[dict[str, Any]] = []
    for card in raw_cards:
        msg = _legacy_card_message(card, fallback_ts)
        if msg is not None:
            legacy.append(msg)
    for result in raw_results:
        msg = _legacy_result_message(result, fallback_ts)
        if msg is not None:
            legacy.append(msg)
    existing_ids = {m.get("id") for m in messages}
    legacy = [m for m in legacy if m.get("id") not in existing_ids]
    task["messages"] = _merge_legacy_messages(messages, legacy)
    history: list[dict[str, Any]] = []
    for entry in task.get("history") or []:
        if not isinstance(entry, dict):
            continue
        item = dict(entry)
        content = str(item.get("content") or "")
        if content.startswith("【对齐卡】\n"):
            item["content"] = "（历史对齐方案）\n" + content[len("【对齐卡】\n") :]
        elif content.startswith("【结果卡】\n"):
            item["content"] = "（历史结果汇报）\n" + content[len("【结果卡】\n") :]
        elif content.startswith("老板已点了「按这个做」"):
            item["content"] = "（历史记录：老板当时同意了方案）"
        history.append(item)
    task["history"] = history
    runs = [r for r in (task.get("worker_runs") or []) if isinstance(r, dict)]
    seen_names: set[str] = set()
    counters: dict[str, int] = {}
    for run in runs:
        base = str(run.get("role_name") or "worker").strip() or "worker"
        raw_name = str(run.get("name") or "").strip().lstrip("@")[:30]
        if raw_name and raw_name.lower() not in seen_names:
            name = raw_name
        else:
            idx = counters.get(base, 0) + 1
            while f"{base}-{idx}".lower() in seen_names:
                idx += 1
            name = f"{base}-{idx}"[:30]
            counters[base] = idx
        run["name"] = name
        run["activity"] = ""
        seen_names.add(name.lower())
    task["worker_runs"] = runs
    task["approvals"] = [a for a in (task.get("approvals") or []) if isinstance(a, dict)]
    for key in ("cards", "active_card_id", "results", "active_result_id"):
        task.pop(key, None)
    old_status = str(task.get("status") or "")
    if any(run.get("status") == "working" for run in runs):
        task["status"] = "working"
    elif old_status == "done":
        task["status"] = "done"
    else:
        task["status"] = "idle"
    return task


def _normalize_state(raw: dict[str, Any]) -> dict[str, Any]:
    state = dict(raw or {})
    state["version"] = 1
    settings = _default_settings()
    if isinstance(state.get("settings"), dict):
        for key, value in state["settings"].items():
            if key in settings and isinstance(value, str):
                settings[key] = value
    old_templates = {p.strip() for p in _OLD_DEFAULT_BOSS_PREFERENCES}
    if str(settings.get("boss_preferences") or "").strip() in old_templates:
        settings["boss_preferences"] = DEFAULT_BOSS_PREFERENCES
    state["settings"] = settings
    roles: list[dict[str, Any]] = []
    seen_roles: set[str] = set()
    for item in state.get("roles") or []:
        if not isinstance(item, dict):
            continue
        role = _normalize_role(item)
        if role is None or role["id"] in seen_roles:
            continue
        seen_roles.add(role["id"])
        roles.append(role)
    state["roles"] = roles
    had_legacy_cards = any(
        isinstance(t, dict) and (t.get("cards") or t.get("results")) for t in (state.get("tasks") or [])
    )
    state["tasks"] = [_normalize_task(t) for t in (state.get("tasks") or []) if isinstance(t, dict)]
    if had_legacy_cards:
        state["_migrated_cards"] = True
    state.setdefault("active_task_id", None)
    visible = [t for t in state["tasks"] if not t.get("archived")]
    ids = {t["id"] for t in visible}
    if state.get("active_task_id") not in ids:
        state["active_task_id"] = visible[-1]["id"] if visible else None
    return state


def demo_supervisor_state() -> dict[str, Any]:
    """A read-only showcase state for --demo (two plain-chat conversations)."""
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
    if name == "run_build":
        return str(args.get("script") or "build.py / build.bat / build.cmd")
    if name == "report_work":
        return "提交汇报"
    if name == "dispatch_worker":
        return str(args.get("task") or "")[:120]
    if name == "create_role":
        return str(args.get("name") or "保存角色")[:60]
    try:
        return json.dumps(args, ensure_ascii=False)[:160]
    except (TypeError, ValueError):
        return str(args)[:160]


class SupervisorEngine:
    """Focused supervisor chat engine with parallel role-based worker instances."""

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
        self._pending_report_notes: dict[str, list[str]] = {}
        self._report_schedulers: dict[str, asyncio.Task[None]] = {}
        self._closed = False
        self._trace_task_id: str | None = None
        self._trace_reasoning = ""
        self._trace_steps: list[dict[str, Any]] = []
        self._trace_started_at = 0.0
        self._trace_elapsed_ms = 0
        self._trace_last_notify = 0.0
        self._workspace_name = self._read_workspace_name()
        if state is not None:
            self.state = _normalize_state(state)
        elif demo:
            self.state = demo_supervisor_state()
        else:
            self.state = self._load()
        if self.state.pop("_migrated_cards", False):
            recovered = self.state.pop("_recovered", None)
            self._save()
            if recovered is not None:
                self.state["_recovered"] = recovered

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
            for run in task.get("worker_runs", []):
                if run.get("status") == "working":
                    run["status"] = "stopped"
                    run["finished_at"] = _now()
                    run["error"] = "上次运行被中断（服务重启）"
                    run["activity"] = ""
                    changed = True
            for approval in task.get("approvals", []):
                if approval.get("status") == "pending":
                    approval["status"] = "cancelled"
                    approval["resolved_at"] = _now()
                    changed = True
            if task.get("status") not in ("idle", "done"):
                task["status"] = "idle"
                changed = True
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

    def _find_role(self, ref: str) -> dict[str, Any] | None:
        clean = (ref or "").strip().lower()
        if not clean:
            return None
        for role in self.state.get("roles") or []:
            if clean in {str(role.get("id") or "").lower(), str(role.get("name") or "").lower()}:
                return role
        return None

    def _reset_trace(self, task_id: str) -> None:
        self._trace_task_id = task_id
        self._trace_reasoning = ""
        self._trace_steps = []
        self._trace_started_at = time.monotonic()
        self._trace_elapsed_ms = 0
        self._trace_last_notify = 0.0

    def _push_trace_step(self, kind: str, text: str) -> None:
        clean = (text or "").strip()
        if not clean:
            return
        if self._trace_steps and self._trace_steps[-1].get("text") == clean:
            return
        self._trace_steps.append({"id": _uid("step"), "kind": kind, "text": clean})
        if len(self._trace_steps) > 8:
            self._trace_steps = self._trace_steps[-8:]
        try:
            self._notify()
        except Exception:  # noqa: BLE001
            pass

    def _on_model_delta(self, task_id: str, kind: str, text: str) -> None:
        if self._trace_task_id != task_id or not text:
            return
        if kind == "reasoning":
            self._trace_reasoning = (self._trace_reasoning + text)[-6000:]
            now = time.monotonic()
            if "\n" in text or now - self._trace_last_notify >= 0.18:
                self._trace_last_notify = now
                try:
                    self._notify()
                except Exception:  # noqa: BLE001
                    pass
        elif kind == "content":
            if not any(step.get("kind") == "writing" for step in self._trace_steps):
                self._push_trace_step("writing", "正在组织回复")

    def _thinking_trace_for(self, task: dict[str, Any]) -> dict[str, Any]:
        if self._trace_task_id != task.get("id"):
            return {"steps": [], "reasoning": "", "elapsed_ms": 0}
        if task.get("thinking") and self._trace_started_at:
            elapsed = int((time.monotonic() - self._trace_started_at) * 1000)
        else:
            elapsed = self._trace_elapsed_ms
        return {
            "steps": [dict(step) for step in self._trace_steps],
            "reasoning": self._trace_reasoning[-4000:],
            "elapsed_ms": max(0, elapsed),
        }

    @staticmethod
    def _tool_progress_label(name: str, args: dict[str, Any]) -> str:
        if name == "read":
            path = _as_text(args.get("path") or args.get("file_path"))
            return f"查看文件 {path[:60]}" if path else "查看项目文件"
        if name == "grep":
            pattern = _as_text(args.get("pattern") or args.get("query"))
            return f"搜索 {pattern[:40]}" if pattern else "搜索项目"
        if name == "git_diff":
            return "查看改动差异"
        if name == "git_log":
            return "查看提交记录"
        if name == "create_role":
            role_name = _as_text(args.get("name"))
            return f"保存角色「{role_name[:30]}」" if role_name else "保存角色"
        if name == "dispatch_worker":
            worker_name = _as_text(args.get("name"))
            if worker_name:
                return f"安排 @{worker_name[:30]} 干活"
            role = _as_text(args.get("role") or args.get("role_id"))
            return f"安排 {role[:30]} 干活" if role else "安排 worker 干活"
        return ""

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
            if task.get("id") == tid and not task.get("archived"):
                return task
        return None

    def _next_visible_task_id_locked(self, exclude: str | None = None) -> str | None:
        for task in reversed(self._tasks()):
            if task.get("id") == exclude:
                continue
            if not task.get("archived"):
                return str(task.get("id"))
        return None

    def _cancel_task_execution_locked(self, task: dict[str, Any], reason: str) -> None:
        task["status"] = "idle"
        task_id = str(task.get("id") or "")
        self._pending_report_notes.pop(task_id, None)
        scheduler = self._report_schedulers.pop(task_id, None)
        if scheduler is not None and not scheduler.done():
            scheduler.cancel()
        for run in task.get("worker_runs", []):
            if run.get("status") != "working":
                continue
            run["status"] = "stopped"
            run["finished_at"] = _now()
            run["error"] = reason
            run["activity"] = ""
            run["waiting_approval"] = None
            worker_task = self._worker_tasks.pop(str(run.get("id") or ""), None)
            if worker_task is not None and not worker_task.done():
                worker_task.cancel()
        for approval in task.get("approvals", []):
            if approval.get("status") != "pending":
                continue
            approval["status"] = "cancelled"
            approval["resolved_at"] = _now()
            fut = self._approval_waiters.pop(str(approval.get("id") or ""), None)
            if fut is not None and not fut.done():
                fut.set_result("cancelled")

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

    # ---- helpers for workers -----------------------------------------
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
    def _pending_approval(task: dict[str, Any]) -> dict[str, Any] | None:
        for approval in task.get("approvals", []):
            if approval.get("status") == "pending":
                return approval
        return None

    @staticmethod
    def _running_for_role(task: dict[str, Any], role: dict[str, Any] | None) -> list[dict[str, Any]]:
        runs = [r for r in (task.get("worker_runs") or []) if r.get("status") == "working"]
        if role is None:
            return [r for r in runs if not str(r.get("role_id") or "").strip() and not str(r.get("role_name") or "").strip()]
        rid = str(role.get("id") or "")
        rname = str(role.get("name") or "")
        return [
            r
            for r in runs
            if (rid and str(r.get("role_id") or "") == rid) or (rname and str(r.get("role_name") or "") == rname)
        ]

    def _has_active_workers(self) -> bool:
        for task in self._tasks():
            for run in task.get("worker_runs") or []:
                if run.get("status") == "working":
                    return True
        return False

    async def _workspace_can_isolate(self) -> bool:
        if self.root is None or self.demo:
            return False
        try:
            return await is_git_workspace_async(self.root) and await has_head_commit_async(self.root)
        except Exception:  # noqa: BLE001
            return False

    def _schedule_report_turn(self, task_id: str) -> None:
        existing = self._report_schedulers.get(task_id)
        if existing is not None and not existing.done():
            return
        self._report_schedulers[task_id] = asyncio.create_task(self._report_turn_runner(task_id))

    async def _report_turn_runner(self, task_id: str) -> None:
        try:
            await asyncio.sleep(0.15)
            async with self._lock:
                if self._closed:
                    return
                notes = self._pending_report_notes.pop(task_id, [])
                task = next((t for t in self._tasks() if t.get("id") == task_id), None)
                if not notes or task is None or task.get("archived"):
                    return
                await self._run_supervisor_turn_locked(task_id, "worker_done")
        except asyncio.CancelledError:
            raise
        finally:
            current = asyncio.current_task()
            if self._report_schedulers.get(task_id) is current:
                self._report_schedulers.pop(task_id, None)
            if self._pending_report_notes.get(task_id) and not self._closed:
                self._schedule_report_turn(task_id)

    @staticmethod
    def _claim_worker_name(task: dict[str, Any], requested: str, role: dict[str, Any] | None) -> tuple[str, str]:
        clean = re.sub(r"\s+", " ", (requested or "").strip().lstrip("@")).strip()[:30]
        used = {str(r.get("name") or "").lower() for r in (task.get("worker_runs") or [])}
        if clean:
            if clean.lower() in used:
                return "", f"已经有叫 @{clean} 的 worker 了，请换一个名字。"
            return clean, ""
        base = str((role or {}).get("name") or "worker").strip()[:24] or "worker"
        idx = 1
        while f"{base}-{idx}".lower() in used:
            idx += 1
        return f"{base}-{idx}", ""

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
            if task.get("archived"):
                continue
            working_count = sum(1 for run in (task.get("worker_runs") or []) if run.get("status") == "working")
            summaries.append(
                {
                    "id": task.get("id"),
                    "title": task.get("title") or "新对话",
                    "status": task.get("status") or "idle",
                    "updated_at": task.get("updated_at") or task.get("created_at"),
                    "working": working_count > 0,
                    "working_count": working_count,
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
            "supervisor_prompt": SUPERVISOR_SYSTEM_PROMPT.strip(),
            "roles": [
                {
                    "id": r.get("id"),
                    "name": r.get("name"),
                    "summary": r.get("summary"),
                    "instructions": r.get("instructions"),
                    "max_parallel": int(r.get("max_parallel") or DEFAULT_ROLE_MAX_PARALLEL),
                    "created_at": r.get("created_at"),
                    "updated_at": r.get("updated_at"),
                }
                for r in (self.state.get("roles") or [])
            ],
            "active_task_id": active.get("id") if active else None,
            "thinking": bool(active.get("thinking")) if active else False,
            "tasks": summaries,
            "task": self._task_view(active) if active else None,
        }

    @staticmethod
    def _worker_view(worker: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": worker.get("id"),
            "name": str(worker.get("name") or ""),
            "task": worker.get("task"),
            "status": worker.get("status"),
            "activity": str(worker.get("activity") or ""),
            "started_at": worker.get("started_at"),
            "finished_at": worker.get("finished_at"),
            "steps": list(worker.get("steps") or [])[-60:],
            "report": worker.get("report"),
            "error": worker.get("error") or "",
            "changed_files": list(worker.get("changed_files") or []),
            "branch": worker.get("branch") or "",
            "worktree": worker.get("worktree") or "",
            "waiting_approval": worker.get("waiting_approval"),
            "role_id": worker.get("role_id") or "",
            "role_name": worker.get("role_name") or "",
        }

    @staticmethod
    def _approval_view(task: dict[str, Any], approval: dict[str, Any]) -> dict[str, Any]:
        out = dict(approval)
        run = next((r for r in (task.get("worker_runs") or []) if r.get("id") == approval.get("worker_run_id")), None)
        if run is not None:
            out["worker_name"] = str(run.get("name") or "")
            out["worker_role"] = str(run.get("role_name") or "")
        return out

    def _task_view(self, task: dict[str, Any]) -> dict[str, Any]:
        workers = [self._worker_view(run) for run in (task.get("worker_runs") or [])]
        worker_view = workers[-1] if workers else None
        approvals = [
            self._approval_view(task, approval)
            for approval in (task.get("approvals") or [])
            if approval.get("status") == "pending"
        ]
        approval = approvals[0] if approvals else None
        trace = self._thinking_trace_for(task)
        return {
            "id": task.get("id"),
            "title": task.get("title") or "新对话",
            "status": task.get("status") or "idle",
            "created_at": task.get("created_at"),
            "updated_at": task.get("updated_at"),
            "thinking": bool(task.get("thinking")),
            "thinking_steps": trace["steps"],
            "thinking_reasoning": trace["reasoning"],
            "thinking_elapsed_ms": trace["elapsed_ms"],
            "messages": list(task.get("messages") or []),
            "workers": workers,
            "worker": worker_view,
            "pending_approval": approval,
            "pending_approvals": approvals,
        }

    # ---- supervisor prompt & tools -----------------------------------
    def _build_supervisor_messages(self, task: dict[str, Any], trigger: str, extra_note: str = "") -> list[dict[str, Any]]:
        del trigger
        settings = self._settings_payload()
        notice = ""
        if self._recovered_flag():
            notice = "（提示：上次服务重启过，未完成的 worker 已标记为停止。）"
        roles = self.state.get("roles") or []
        system_parts = [SUPERVISOR_SYSTEM_PROMPT.strip()]
        prefs = str(settings.get("boss_preferences") or "").strip()
        if prefs:
            system_parts.append("## 老板偏好\n" + prefs)
        if roles:
            role_lines = "\n".join(
                f"- {r.get('name')}（id: {r.get('id')}，并行度上限 {int(r.get('max_parallel') or DEFAULT_ROLE_MAX_PARALLEL)}）：{r.get('summary') or '（无简介）'}"
                for r in roles
            )
            system_parts.append("## 已创建的角色\n" + role_lines)
        runs = task.get("worker_runs") or []
        if runs:
            status_names = {
                "working": "干活中",
                "done": "已完成",
                "failed": "失败",
                "stopped": "已停止",
                "limit": "达到步数上限",
            }
            worker_lines = []
            for run in runs[-12:]:
                label = "@" + str(run.get("name") or "worker")
                role_name = str(run.get("role_name") or "")
                if role_name:
                    label += f"（{role_name}）"
                worker_lines.append(
                    f"- {label}：{status_names.get(str(run.get('status') or ''), str(run.get('status') or ''))}"
                )
            system_parts.append("## worker 实例\n" + "\n".join(worker_lines))
        system_parts.append(
            "## 工作目录\n"
            + (str(self.root) if self.root is not None else "（演示模式）")
            + "\n查看项目可用 read / grep / git_diff / git_log。"
        )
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

    def _supervisor_tools(self, task: dict[str, Any]) -> list[dict[str, Any]]:
        del task
        read_specs = list(domain_tool_specs(list(READ_TOOLS)))
        return read_specs + [CREATE_ROLE_TOOL_SPEC, DISPATCH_TOOL_SPEC]

    # ---- supervisor tool execution (all *_locked assume lock held) ----
    async def _exec_supervisor_tool_locked(self, task: dict[str, Any], name: str, args: dict[str, Any]) -> tuple[str, bool]:
        if self._trace_task_id == task.get("id") and task.get("thinking"):
            step_label = self._tool_progress_label(name, args)
            if step_label:
                self._push_trace_step("tool", step_label)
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
        if name == "create_role":
            if self.demo:
                return "演示模式不支持创建角色。", False
            role_name = _as_text(args.get("name"))[:40]
            if not role_name:
                return "创建角色缺少 name。", False
            max_parallel: int | None = None
            raw_parallel = args.get("max_parallel")
            if raw_parallel is not None and raw_parallel != "":
                try:
                    max_parallel = int(raw_parallel)
                except (TypeError, ValueError):
                    return f"max_parallel 必须是 1-{MAX_ROLE_MAX_PARALLEL} 的整数。", False
                if max_parallel < 1 or max_parallel > MAX_ROLE_MAX_PARALLEL:
                    return f"max_parallel 需在 1-{MAX_ROLE_MAX_PARALLEL} 之间。", False
            role_id = _slug_role_id(_as_text(args.get("id")) or role_name)
            roles = self.state.setdefault("roles", [])
            existing: dict[str, Any] | None = None
            for role in roles:
                if str(role.get("id") or "").lower() == role_id.lower():
                    existing = role
                    break
            if existing is None:
                existing = self._find_role(role_name)
            summary = _as_text(args.get("summary"))[:500]
            instructions = _as_text(args.get("instructions"))[:6000]
            now = _now()
            if existing is None:
                if any(str(r.get("id")) == role_id for r in roles):
                    role_id = _slug_role_id(role_id + "-" + uuid4().hex[:4])
                role = {
                    "id": role_id,
                    "name": role_name,
                    "summary": summary,
                    "instructions": instructions,
                    "max_parallel": max_parallel if max_parallel is not None else DEFAULT_ROLE_MAX_PARALLEL,
                    "created_at": now,
                    "updated_at": now,
                }
                roles.append(role)
                action = "创建"
            else:
                existing["name"] = role_name
                if summary:
                    existing["summary"] = summary
                if instructions:
                    existing["instructions"] = instructions
                if max_parallel is not None:
                    existing["max_parallel"] = max_parallel
                existing["max_parallel"] = _normalize_max_parallel(existing.get("max_parallel"))
                existing["updated_at"] = now
                role = existing
                action = "更新"
            self._touch(task)
            self._save()
            self._notify()
            return (
                f"已{action}角色「{role['name']}」（id: {role['id']}，并行度上限 {role['max_parallel']}）。"
                "直接回复老板即可；之后派工时可以在 dispatch_worker 的 role 参数里填这个 id 或角色名，并用 name 参数给 worker 起名。"
            ), False
        if name == "dispatch_worker":
            brief = _as_text(args.get("task"))
            if not brief:
                return "派工缺少 task 工单说明。", False
            role_ref = _as_text(args.get("role") or args.get("role_id"))
            role = self._find_role(role_ref) if role_ref else None
            if role_ref and role is None:
                available = "、".join(
                    f"{r.get('name')}({r.get('id')})" for r in (self.state.get("roles") or [])
                ) or "（暂无）"
                return f"找不到角色「{role_ref}」。当前角色：{available}。可以先用 create_role 创建，或省略 role 使用默认 worker。", False
            worker_name, name_error = self._claim_worker_name(task, _as_text(args.get("name")), role)
            if name_error:
                return name_error, False
            limit = int(role.get("max_parallel") or DEFAULT_ROLE_MAX_PARALLEL) if role is not None else DEFAULT_ROLE_MAX_PARALLEL
            running_for_role = self._running_for_role(task, role)
            if len(running_for_role) >= limit:
                role_desc = f"角色「{role['name']}」" if role is not None else "默认 worker"
                return f"{role_desc}并行度已满（{len(running_for_role)}/{limit}），可以等已有 worker 完成，或调整该角色并行度上限。", False
            if self._has_active_workers() and not await self._workspace_can_isolate():
                return (
                    "当前工作区不是 git 仓库（或还没有提交），多个 worker 并行会共用同一个目录、互相覆盖文件；"
                    "请等现有 worker 完成后再派，或先在工作区执行 git init 并提交一次，再开启并行。"
                ), False
            run = _new_run(brief)
            run["name"] = worker_name
            if role is not None:
                run["role_id"] = str(role.get("id") or "")
                run["role_name"] = str(role.get("name") or "")
                run["role_summary"] = str(role.get("summary") or "")
                run["role_instructions"] = str(role.get("instructions") or "")
            task.setdefault("worker_runs", []).append(run)
            task["status"] = "working"
            self._touch(task)
            self._save()
            self._notify()
            worker_task = asyncio.create_task(self._run_worker(task["id"], run["id"], brief, role, worker_name))
            self._worker_tasks[run["id"]] = worker_task
            role_desc = f"角色「{role['name']}」" if role is not None else "默认 worker"
            return (
                f"已派工给 @{worker_name}（{role_desc}，工单 {run['id']}，当前并行 {len(running_for_role) + 1}/{limit}）。"
                "它会和其他 worker 并行干活，完成后会回报。"
            ), False
        return f"未知工具：{name}", False

    @staticmethod
    def _short_error(exc: Exception, limit: int = 80) -> str:
        text = " ".join(str(exc).split())
        if not text:
            text = type(exc).__name__
        return text if len(text) <= limit else text[:limit] + "…"

    @staticmethod
    def _attempts_suffix(exc: LLMError) -> str:
        attempts = int(getattr(exc, "attempts", 1) or 1)
        return f"（已尝试 {attempts} 次）" if attempts > 1 else ""

    async def _chat_with_retry(
        self,
        model: Any,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        temperature: float = 0.2,
        reasoning_effort: str | None = None,
        on_delta: Callable[[str, str], None] | None = None,
        on_retry: Callable[[int, LLMError, float], Any] | None = None,
    ) -> Any:
        policy = effective_retry_policy(model)
        failures = 0
        kwargs: dict[str, Any] = {"temperature": temperature, "reasoning_effort": reasoning_effort}
        if on_delta is not None:
            kwargs["on_delta"] = on_delta
        while True:
            try:
                return await chat(model, messages, tools, **kwargs)
            except asyncio.CancelledError:
                raise
            except LLMError as exc:
                failures += 1
                if not should_retry(policy, exc, failures):
                    try:
                        exc.attempts = failures  # type: ignore[attr-defined]
                    except Exception:  # noqa: BLE001
                        pass
                    raise
                delay = compute_retry_delay(policy, failures, retry_after=exc.retry_after)
                if on_retry is not None:
                    try:
                        outcome = on_retry(failures, exc, delay)
                        if inspect.isawaitable(outcome):
                            await outcome
                    except Exception:  # noqa: BLE001
                        pass
                await asyncio.sleep(delay)

    # ---- supervisor model turn ---------------------------------------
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
        self._reset_trace(task["id"])
        initial_step = {
            "boss": "思考你的问题",
            "worker_done": "查看 worker 回报",
        }.get(trigger, "思考下一步")
        self._trace_steps.append({"id": _uid("step"), "kind": "phase", "text": initial_step})
        task["thinking"] = True
        self._touch(task)
        self._save()
        self._notify()
        messages = self._build_supervisor_messages(task, trigger, extra_note)
        effort = self._effort_for(model, self.state["settings"].get("supervisor_reasoning_effort"))
        try:
            for _ in range(MAX_SUPERVISOR_STEPS):
                tools = self._supervisor_tools(task)

                def on_retry(failures: int, exc: LLMError, delay: float) -> None:
                    self._trace_reasoning = ""
                    self._push_trace_step(
                        "phase",
                        f"模型请求失败（{self._short_error(exc)}），{delay:.1f} 秒后重试（第 {failures} 次）",
                    )

                try:
                    reply = await self._chat_with_retry(
                        model,
                        messages,
                        tools,
                        temperature=0.2,
                        reasoning_effort=effort,
                        on_delta=lambda kind, text: self._on_model_delta(task["id"], kind, text),
                        on_retry=on_retry,
                    )
                except LLMError as exc:
                    self._append_message(
                        task,
                        "system",
                        f"CoCo 调用模型失败{self._attempts_suffix(exc)}：{exc}。可以直接再发一次，或检查模型配置。",
                    )
                    break
                except Exception as exc:  # noqa: BLE001
                    self._append_message(task, "system", f"CoCo 调用模型失败：{self._short_error(exc)}")
                    break
                if reply.reasoning and not self._trace_reasoning:
                    self._trace_reasoning = reply.reasoning[-6000:]
                    try:
                        self._notify()
                    except Exception:  # noqa: BLE001
                        pass
                if not reply.tool_calls:
                    text = (reply.content or "").strip()
                    if text:
                        self._append_message(task, "supervisor", text)
                        self._append_history(task, "assistant", text)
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
            if self._trace_task_id == task.get("id") and self._trace_started_at:
                self._trace_elapsed_ms = int((time.monotonic() - self._trace_started_at) * 1000)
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
                if task.get("archived"):
                    raise ValueError("这个对话已归档，无法继续发送消息")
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
            if task.get("archived"):
                raise ValueError("这个对话已归档")
            self.state["active_task_id"] = task["id"]
            self._save()
            self._notify()
            return self.snapshot()

    async def rename_task(self, task_id: str, title: str) -> dict[str, Any]:
        self._require_not_demo()
        clean = " ".join((title or "").strip().split())
        if not clean:
            raise ValueError("对话名称不能为空")
        clean = clean[:60].rstrip()
        async with self._lock:
            task = self._task(task_id)
            task["title"] = clean or "新对话"
            self._touch(task)
            self._save()
            self._notify()
            return self.snapshot()

    async def archive_task(self, task_id: str) -> dict[str, Any]:
        self._require_not_demo()
        async with self._lock:
            task = self._task(task_id)
            if not task.get("archived"):
                self._cancel_task_execution_locked(task, "对话已归档")
                task["archived"] = True
                task["archived_at"] = _now()
                task["thinking"] = False
                self._touch(task)
                if self.state.get("active_task_id") == task.get("id"):
                    self.state["active_task_id"] = self._next_visible_task_id_locked(exclude=task.get("id"))
                self._save()
                self._notify()
            return self.snapshot()

    async def delete_task(self, task_id: str) -> dict[str, Any]:
        self._require_not_demo()
        async with self._lock:
            task = self._task(task_id)
            self._cancel_task_execution_locked(task, "对话已删除")
            was_active = self.state.get("active_task_id") == task.get("id")
            self.state["tasks"] = [t for t in self._tasks() if t.get("id") != task_id]
            visible_ids = {t.get("id") for t in self.state["tasks"] if not t.get("archived")}
            if was_active or self.state.get("active_task_id") not in visible_ids:
                self.state["active_task_id"] = self._next_visible_task_id_locked()
            self._save()
            self._notify()
            return self.snapshot()

    async def stop_worker(self, task_id: str | None = None, run_id: str | None = None) -> dict[str, Any]:
        self._require_not_demo()
        async with self._lock:
            task = self._task(task_id)
            runs = task.get("worker_runs") or []
            if run_id:
                target = next((r for r in runs if r.get("id") == run_id), None)
                if target is None:
                    raise ValueError("找不到这个 worker")
                if target.get("status") != "working":
                    raise ValueError("这个 worker 已经不在干活了")
                targets = [target]
            else:
                targets = [r for r in runs if r.get("status") == "working"]
                if not targets:
                    raise ValueError("当前没有正在干活的worker")
            for run in targets:
                rid = str(run.get("id") or "")
                worker_name = str(run.get("name") or "worker")
                run["status"] = "stopped"
                run["finished_at"] = _now()
                run["error"] = "老板停止了 worker"
                run["activity"] = ""
                run["waiting_approval"] = None
                for approval in task.get("approvals", []):
                    if approval.get("status") == "pending" and approval.get("worker_run_id") == rid:
                        approval["status"] = "cancelled"
                        approval["resolved_at"] = _now()
                        fut = self._approval_waiters.pop(str(approval.get("id") or ""), None)
                        if fut is not None and not fut.done():
                            fut.set_result("cancelled")
                worker_task = self._worker_tasks.pop(rid, None)
                if worker_task is not None and not worker_task.done():
                    worker_task.cancel()
                self._append_message(task, "system", f"worker @{worker_name} 已停止。")
                self._append_history(task, "user", f"（老板停止了正在干活的 worker @{worker_name}。）")
            remaining = any(r.get("status") == "working" for r in runs)
            task["status"] = "working" if remaining else "idle"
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

    async def update_role_parallel(self, role_id: str, max_parallel: Any) -> dict[str, Any]:
        self._require_not_demo()
        try:
            limit = int(max_parallel)
        except (TypeError, ValueError) as exc:
            raise ValueError("并行度上限必须是整数") from exc
        if limit < 1 or limit > MAX_ROLE_MAX_PARALLEL:
            raise ValueError(f"并行度上限需在 1-{MAX_ROLE_MAX_PARALLEL} 之间")
        async with self._lock:
            role = self._find_role(role_id)
            if role is None:
                role = next((r for r in (self.state.get("roles") or []) if str(r.get("id") or "") == role_id), None)
            if role is None:
                raise ValueError("找不到这个角色")
            role["max_parallel"] = limit
            role["updated_at"] = _now()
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
    def _worker_system_prompt(
        self,
        task: dict[str, Any],
        info: WorktreeInfo | None,
        role: dict[str, Any] | None = None,
        worker_name: str = "",
    ) -> str:
        del task
        settings = self._settings_payload()
        where = str(self.root) if self.root is not None else "（演示模式）"
        if info is not None:
            where = f"独立工作区 {info.rel_path}（分支 {info.branch}）"
        parts = [WORKER_SYSTEM_PROMPT.strip()]
        identity = "## 你的身份\n你是 worker 实例 @" + (worker_name or "worker")
        if role:
            identity += f"，角色：{role.get('name')}（id: {role.get('id')}）"
        parts.append(identity)
        if role:
            lines = [f"角色：{role.get('name')}（id: {role.get('id')}）"]
            if role.get("summary"):
                lines.append("简介：" + str(role["summary"]))
            if role.get("instructions"):
                lines.append("角色设定与工作方式：\n" + str(role["instructions"]))
            parts.append("## 你的角色\n" + "\n".join(lines))
        prefs = str(settings.get("boss_preferences") or "").strip()
        if prefs:
            parts.append("## 老板偏好\n" + prefs)
        parts.append(
            "## 工具与步数上限\n"
            "- 跑测试用 run_tests；打包/构建用 run_build（只运行工作区里的 build.py / build.bat / build.cmd）。\n"
            "- 不要创建假 pytest.py 或其他同名文件来劫持命令。\n"
            f"- 你最多有 {MAX_WORKER_STEPS} 步；最后一步会被要求只用 report_work 收尾，仍没完成会标记为「达到步数上限」。"
        )
        parts.append("## 工作目录\n" + where)
        return "\n\n".join(parts)

    @staticmethod
    def _worker_tool_specs() -> list[dict[str, Any]]:
        return list(domain_tool_specs(list(WORKER_TOOLS))) + [REPORT_WORK_TOOL_SPEC]

    async def _set_worker_activity(self, task_id: str, run_id: str, text: str) -> None:
        async with self._lock:
            task = self._task(task_id)
            run = next((r for r in task.get("worker_runs", []) if r.get("id") == run_id), None)
            if run is None or run.get("status") != "working":
                return
            if str(run.get("activity") or "") == text:
                return
            run["activity"] = text
            self._touch(task)
            self._save()
            self._notify()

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
    def _parse_status_files(output: str) -> list[str]:
        files: list[str] = []
        for line in (output or "").splitlines():
            if len(line) < 4:
                continue
            path = line[3:].strip()
            if " -> " in path:
                path = path.split(" -> ", 1)[1].strip()
            path = path.strip('"')
            if path:
                files.append(path)
        return files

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
                **hidden_process_kwargs(),
            )
        except (OSError, subprocess.SubprocessError):
            return []
        if proc.returncode != 0:
            return []
        return SupervisorEngine._parse_status_files(proc.stdout or "")

    @staticmethod
    async def _git_status_files_async(root: Path) -> list[str]:
        try:
            code, out, _timed_out = await run_command_async(
                root, ["git", "status", "--porcelain"], timeout_s=20
            )
        except Exception:  # noqa: BLE001
            return []
        if code != 0:
            return []
        return SupervisorEngine._parse_status_files(out)

    async def _run_worker(
        self,
        task_id: str,
        run_id: str,
        brief: str,
        role: dict[str, Any] | None = None,
        worker_name: str = "",
    ) -> None:
        info: WorktreeInfo | None = None
        tool_root = self.root or Path.cwd()
        touched: set[str] = set()
        try:
            if self.root is not None and not self.demo:
                info, wt_error = await create_worktree_async(self.root, "supervisor", run_id, "worker")
                if wt_error:
                    await self._worker_step(task_id, run_id, "system", "", "无法创建独立工作区：" + wt_error + "；改用项目根目录。")
                if info is not None:
                    tool_root = info.path
            model = self.models.resolve(str(self.state["settings"].get("worker_model") or "default"))
            if model is None:
                raise RuntimeError("还没有配置worker 模型")
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": self._worker_system_prompt(self._task(task_id), info, role, worker_name)},
                {"role": "user", "content": "工单：\n" + brief + "\n\n完成后必须调用 report_work 汇报。"},
            ]
            tools = self._worker_tool_specs()
            report: dict[str, Any] | None = None
            last_text = ""
            limit_reached = False
            settings = self._settings_payload()
            effort = self._effort_for(model, settings.get("worker_reasoning_effort"))

            async def on_retry(failures: int, exc: LLMError, delay: float) -> None:
                await self._set_worker_activity(
                    task_id,
                    run_id,
                    f"模型请求失败（{self._short_error(exc)}），{delay:.1f} 秒后重试（第 {failures} 次）",
                )

            for step_idx in range(MAX_WORKER_STEPS):
                final_step = step_idx == MAX_WORKER_STEPS - 1
                await self._set_worker_activity(task_id, run_id, "等待模型响应…")
                call_tools = tools
                call_messages = messages
                if final_step:
                    call_tools = [REPORT_WORK_TOOL_SPEC]
                    call_messages = [
                        *messages,
                        {
                            "role": "user",
                            "content": (
                                f"已达到步数上限（{MAX_WORKER_STEPS} 步）：不能再调用其他工具，"
                                "请立即调用 report_work 汇报目前完成的内容、验证结果和未完成的风险。"
                            ),
                        },
                    ]
                elif step_idx >= MAX_WORKER_STEPS - 4:
                    remaining_steps = MAX_WORKER_STEPS - 1 - step_idx
                    call_messages = [
                        *messages,
                        {
                            "role": "user",
                            "content": f"提醒：已接近步数上限（还剩 {remaining_steps} 步），请尽快收尾并调用 report_work 汇报。",
                        },
                    ]
                try:
                    reply = await self._chat_with_retry(
                        model,
                        call_messages,
                        call_tools,
                        temperature=0.2,
                        reasoning_effort=effort,
                        on_retry=on_retry,
                    )
                except LLMError as exc:
                    raise RuntimeError(f"worker 调用模型失败{self._attempts_suffix(exc)}：{exc}") from exc
                if final_step:
                    limit_reached = True
                    report_call = next(
                        (c for c in (reply.tool_calls or []) if str(c.get("name") or "") == "report_work"),
                        None,
                    )
                    if report_call is not None:
                        report = self._parse_report(report_call.get("arguments") or {}, last_text)
                        await self._worker_step(task_id, run_id, "report_work", "提交汇报（达到步数上限）", "已收到汇报")
                    elif reply.content:
                        last_text = reply.content.strip()
                    break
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
                    runner = ASYNC_DOMAIN_TOOL_RUNNERS.get(name)
                    if runner is not None:
                        await self._set_worker_activity(
                            task_id,
                            run_id,
                            "正在运行测试…" if name == "run_tests" else "正在运行构建…",
                        )
                        try:
                            result_text = await runner(tool_root, args)
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:  # noqa: BLE001
                            result_text = f"工具执行失败：{exc}"
                    else:
                        timeout_s = max(1.0, min(tool.timeout_ms, 120_000) / 1000.0)
                        try:
                            result_text = await asyncio.wait_for(
                                asyncio.to_thread(tool.run, tool_root, args), timeout=timeout_s
                            )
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
                if limit_reached:
                    report = {
                        "summary": last_text or f"（达到步数上限 {MAX_WORKER_STEPS} 步，worker 未提交结构化汇报）",
                        "changed_files": [],
                        "verification": "",
                        "risks": f"达到步数上限（{MAX_WORKER_STEPS} 步），工作可能没有做完，需要老板决定是否继续。",
                    }
                else:
                    report = {
                        "summary": last_text or "（worker 没有提交结构化汇报）",
                        "changed_files": [],
                        "verification": "",
                        "risks": "",
                    }
            if info is not None and self.root is not None:
                changed = await self._git_status_files_async(info.path)
                keep = await worktree_has_changes_async(info.path)
                branch = info.branch if keep else ""
                rel = info.rel_path if keep else ""
                if not keep:
                    await remove_worktree_async(self.root, info.path, info.branch)
            else:
                changed = await self._git_status_files_async(tool_root) if self.root is not None else []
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
                run["status"] = "limit" if limit_reached else "done"
                run["finished_at"] = _now()
                run["error"] = f"达到步数上限（{MAX_WORKER_STEPS} 步），工作可能未完成" if limit_reached else ""
                run["activity"] = ""
                run["report"] = report
                run["changed_files"] = changed
                run["branch"] = branch
                run["worktree"] = rel
                run["waiting_approval"] = None
                remaining = any(r.get("status") == "working" for r in task.get("worker_runs", []))
                task["status"] = "working" if remaining else "idle"
                self._append_history(task, "user", self._worker_report_text(run))
                note = "达到步数上限" if limit_reached else "完成"
                self._pending_report_notes.setdefault(task_id, []).append(f"@{run.get('name') or 'worker'} {note}")
                self._touch(task)
                self._save()
                self._notify()
                if not self._closed:
                    self._schedule_report_turn(task_id)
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
                run["activity"] = ""
                run["report"] = {
                    "summary": "执行失败：" + str(exc)[:300],
                    "changed_files": [],
                    "verification": "",
                    "risks": "",
                }
                remaining = any(r.get("status") == "working" for r in task.get("worker_runs", []))
                task["status"] = "working" if remaining else "idle"
                self._append_history(task, "user", self._worker_report_text(run))
                self._pending_report_notes.setdefault(task_id, []).append(f"@{run.get('name') or 'worker'} 失败")
                self._touch(task)
                self._save()
                self._notify()
                if not self._closed:
                    self._schedule_report_turn(task_id)
        finally:
            self._worker_tasks.pop(run_id, None)

    @staticmethod
    def _worker_report_text(run: dict[str, Any]) -> str:
        report = run.get("report") or {}
        role_name = str(run.get("role_name") or "")
        worker_label = "@" + str(run.get("name") or "worker") + (f"（{role_name}）" if role_name else "")
        status = str(run.get("status") or "")
        status_labels = {
            "working": "干活中",
            "done": "已完成",
            "failed": "执行失败",
            "stopped": "已停止",
            "limit": "达到步数上限",
        }
        lines = [
            "【worker 的内部回报（不是老板说的话，仅供你向老板说明情况）】",
            "worker：" + worker_label,
            "工单：" + str(run.get("task") or ""),
            "状态：" + status_labels.get(status, status),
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
        if status == "limit":
            lines.append("说明：该 worker 达到步数上限，汇报可能不完整，请如实向老板说明未完成的部分。")
        if run.get("branch"):
            lines.append("分支：" + str(run["branch"]))
        return "\n".join(lines)

    async def stop(self) -> None:
        self._closed = True
        pending = [task for task in self._worker_tasks.values() if not task.done()]
        for task in pending:
            task.cancel()
        self._worker_tasks.clear()
        schedulers = [task for task in self._report_schedulers.values() if not task.done()]
        for task in schedulers:
            task.cancel()
        self._report_schedulers.clear()
        self._pending_report_notes.clear()
        for approval_id, fut in list(self._approval_waiters.items()):
            if not fut.done():
                fut.cancel()
            self._approval_waiters.pop(approval_id, None)
        if pending or schedulers:
            await asyncio.gather(*pending, *schedulers, return_exceptions=True)
