"""OpenAI function-calling specs for coco and worker collaboration tools."""

from __future__ import annotations

from typing import Any


def _fn(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required or [],
            },
        },
    }


READ_TOOL_SPECS: list[dict[str, Any]] = [
    _fn(
        "search_history",
        "在群历史档案里按关键词搜索（返回带 id 的片段，最多 10 条）。",
        {"query": {"type": "string"}, "limit": {"type": "integer"}},
        ["query"],
    ),
    _fn(
        "read_history",
        "按消息 id 读取群历史里的原文（附带前后各一条）；不传 id 返回最近几条。",
        {"message_id": {"type": "string"}, "limit": {"type": "integer"}},
    ),
    _fn("read_group_state", "读取群公告/目标、群状态简报、coco 模型与群待办。", {}),
    _fn("read_tasks", "读取群待办列表（id、标题、负责人、状态）。", {}),
    _fn("list_roles", "查看本群岗位卡目录（id、岗位名、权限模式、并发上限、简介）。", {}),
    _fn("list_members", "查看群成员（你、coco、岗位卡与当前工作中的实例）。", {}),
    _fn("list_artifacts", "查看群文件（实例汇报时附带的产物/文档）列表。", {}),
    _fn(
        "read_artifact",
        "读取某个群文件的正文内容（传群文件 id 或名称）。",
        {"artifact_id": {"type": "string", "description": "群文件 id 或名称"}},
        ["artifact_id"],
    ),
]

COCO_TOOL_SPECS: list[dict[str, Any]] = [
    _fn(
        "send_message",
        "在群里发一条消息（回复用户、分派说明、答复等待中的实例）。",
        {
            "text": {"type": "string", "description": "消息正文"},
            "to": {
                "type": "string",
                "description": "可选：等待答复的实例 id，或 owner；留空表示发到群里",
            },
        },
        ["text"],
    ),
    _fn(
        "spawn_instance",
        "从某张岗位卡唤起一个工作实例干活（受岗位卡并发上限与群总并发上限约束）。",
        {
            "role_id": {"type": "string", "description": "岗位卡 id"},
            "task": {"type": "string", "description": "自包含的任务说明：目标、范围、验收标准、相关文件"},
            "worktree": {
                "type": "string",
                "description": "可选：复用已有实例的 worktree（传原实例 id 或分支名），用于让评审等后续实例检查同一份改动；留空则新建独立 worktree",
            },
        },
        ["role_id", "task"],
    ),
    _fn(
        "stop_instance",
        "停止一个正在运行的实例。",
        {"instance_id": {"type": "string"}},
        ["instance_id"],
    ),
    _fn(
        "propose_role_card",
        "向用户发起「新建或修改岗位卡」确认请求：id 不存在表示新建，已存在表示修改（以现有设定为底，只覆盖给出的字段）；权限模式、模型等由用户在确认卡上最终决定。",
        {
            "id": {"type": "string", "description": "小写字母/数字/短横线的岗位卡 id"},
            "name": {"type": "string", "description": "岗位名，如 安全审计（新建时必填）"},
            "summary": {"type": "string"},
            "persona": {"type": "string"},
            "instructions": {"type": "string"},
            "model": {"type": "string", "description": "模型 id 或 default"},
            "tools": {"type": "array", "items": {"type": "string"}},
            "permission_mode": {"type": "string", "enum": ["approval", "full"]},
            "max_concurrent": {"type": "integer"},
            "reason": {"type": "string", "description": "为什么建议新建或修改这个岗位"},
        },
        ["id"],
    ),
    _fn(
        "update_group_state",
        "更新群状态简报（目标、已定决定、当前任务、未决问题、关键产物），供新实例的出生包使用。",
        {"text": {"type": "string"}},
        ["text"],
    ),
    _fn(
        "update_group_todo",
        "维护群待办：replace=true 时用 items 整体替换；否则按 id/标题 upsert（没有就新增）。不会叫醒任何人。",
        {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "title": {"type": "string"},
                        "status": {"type": "string", "enum": ["pending", "in_progress", "done", "blocked"]},
                    },
                    "required": ["title", "status"],
                },
            },
            "replace": {"type": "boolean"},
        },
        ["items"],
    ),
] + READ_TOOL_SPECS

WORKER_COLLAB_TOOL_SPECS: list[dict[str, Any]] = [
    _fn(
        "ask_coco",
        "在群里 @coco 提问，等待 coco 回复（coco 决定不了时会替你上报用户）。",
        {"question": {"type": "string"}},
        ["question"],
    ),
    _fn(
        "post_report",
        "向群里发最终汇报（任务完成时调用一次），随后本实例结束。",
        {
            "summary": {"type": "string", "description": "结论 + 关键证据（改了什么、测试结果、遗留问题）"},
            "artifacts": {
                "type": "array",
                "description": "可选：产物链接卡片",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "kind": {"type": "string"},
                        "desc": {"type": "string"},
                        "body": {"type": "string"},
                    },
                },
            },
        },
        ["summary"],
    ),
    _fn(
        "todo_write",
        "更新自己的个人待办清单；不会叫醒任何人。",
        {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "status": {"type": "string", "enum": ["pending", "in_progress", "done", "blocked"]},
                    },
                    "required": ["text", "status"],
                },
            }
        },
        ["items"],
    ),
    _fn(
        "update_task",
        "更新群待办里的任务（按 task_id 或标题匹配；没有则新增一条），不会叫醒任何人。",
        {
            "task_id": {"type": "string", "description": "群待办任务 id，如 task-1"},
            "title": {"type": "string", "description": "任务标题（新建必填；按标题可匹配已有任务）"},
            "status": {"type": "string", "enum": ["pending", "in_progress", "done", "blocked"]},
        },
        ["status"],
    ),
] + READ_TOOL_SPECS
