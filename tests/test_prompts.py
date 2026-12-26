from coco.core.config import RoleCard
from coco.core.prompts import (
    COCO_SYSTEM_PROMPT,
    SUMMARY_SYSTEM_PROMPT,
    WORKER_COMPACT_PROMPT,
    worker_system_prompt,
)


def test_coco_prompt_encodes_alignment_rules() -> None:
    for token in (
        "@岗位名",
        "@实例",
        "@coco",
        "spawn_instance",
        "propose_role_card",
        "update_group_state",
        "保持沉默",
        "不要复述整段历史",
        "worktree",
        "update_group_todo",
        "read_group_state",
        "list_members",
        "propose_role_card",
        "同一次审视最多在群里发一条文本消息",
        "markdown 参数",
        "可用模型",
    ):
        assert token in COCO_SYSTEM_PROMPT, token


def test_worker_prompt_mentions_collab_tools_and_permission() -> None:
    role = RoleCard(id="developer", name="开发者", summary="写代码", tools=["read", "write"], permission_mode="approval")
    prompt = worker_system_prompt(role, "测试群")
    for token in (
        "开发者",
        "测试群",
        "post_report",
        "ask_coco",
        "todo_write",
        "search_history",
        "read_history",
        "list_roles",
        "list_artifacts",
        "read_artifact",
        "update_task",
        "审批模式",
    ):
        assert token in prompt, token
    full_role = RoleCard(id="dev2", name="开发者二", permission_mode="full")
    full_prompt = worker_system_prompt(full_role, "测试群")
    assert "完全权限" in full_prompt
    assert "审批模式" not in full_prompt
    with_md = worker_system_prompt(role, "测试群", "# 开发职责\n\n- 负责实现与测试")
    assert "## 岗位职责说明（Markdown）" in with_md
    assert "负责实现与测试" in with_md
    assert "岗位职责说明" not in prompt
    assert "摘要" in SUMMARY_SYSTEM_PROMPT
    assert "工作笔记" in WORKER_COMPACT_PROMPT
