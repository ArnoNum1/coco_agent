"""Scripted demo room for `coco start --demo` (no API key / workspace needed)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from coco.core.config import GroupConfig, PermissionMode, RoleCard
from coco.core.events import Event, EventType


def demo_group() -> GroupConfig:
    return GroupConfig(
        id="default",
        name="登录态 401 修复",
        goal="修复登录态在 token 过期后偶发 401，并补齐回归测试",
        role_cards=["architect", "developer", "reviewer"],
        max_running_instances=4,
    )


def demo_roles() -> dict[str, RoleCard]:
    cards = [
        RoleCard(
            id="architect",
            name="架构师",
            summary="定位根因、给出方案取舍",
            persona="先给证据再下结论，偏好最简方案",
            instructions="先读代码与调用链，给出根因、方案和取舍；不直接修改业务代码。",
            tools=["read", "grep", "git_log"],
            permission_mode=PermissionMode.approval,
            max_concurrent=1,
        ),
        RoleCard(
            id="developer",
            name="开发者",
            summary="负责实现改动、补回归测试并自测",
            persona="务实、话少，交付前先跑测试；拿不准先 @coco",
            instructions="只负责 coco 派给你的那部分任务；改完必须跑测试并把结果写进最终汇报；拿不准在群里 @coco。",
            tools=["read", "write", "edit", "run_tests", "git_diff"],
            permission_mode=PermissionMode.approval,
            max_concurrent=2,
        ),
        RoleCard(
            id="reviewer",
            name="评审",
            summary="审查 diff 与测试证据，给出 PASS / CHANGES_REQUIRED",
            persona="严谨、直接，先看证据再下结论",
            instructions="只依据 diff 与测试输出下结论；给出 PASS 或 CHANGES_REQUIRED、具体修改点与缺失的测试。",
            tools=["read", "grep", "git_diff", "run_tests"],
            permission_mode=PermissionMode.approval,
            max_concurrent=1,
        ),
    ]
    return {c.id: c for c in cards}


def demo_role_markdowns() -> dict[str, str]:
    return {
        "architect": "# 架构师\n\n## 岗位职责\n- 先读代码与调用链，给出根因证据。\n- 给出方案与取舍，偏好最简可行方案。\n\n## 边界\n- 不直接修改业务代码。\n- 交付：根因分析 + 方案建议。\n",
        "developer": "# 开发者\n\n## 岗位职责\n- 只实现 coco 派发的任务范围。\n- 改动后运行测试并补回归测试。\n- 通过 post_report 汇报改动、测试结果与风险。\n\n## 协作\n- 拿不准先在群里 @coco 提问。\n",
        "reviewer": "# 评审\n\n## 岗位职责\n- 只依据 diff 与测试证据下结论。\n- 给出 PASS / CHANGES_REQUIRED、具体修改点与缺失测试。\n\n## 边界\n- 只评审，不直接改业务代码。\n",
    }


DIFF_EXCERPT = """diff --git a/src/auth/refresh.ts b/src/auth/refresh.ts
@@ -1,12 +1,41 @@
-export async function refreshToken(): Promise<string> {
-  const res = await http.post('/auth/refresh', { refreshToken: tokenStore.getRefreshToken() });
-  tokenStore.setTokens(res.data);
-  return res.data.accessToken;
-}
+let inFlight: Promise<string> | null = null;
+// Single-flight：并发 401 共用同一个刷新请求
+export function refreshToken(): Promise<string> {
+  if (!inFlight) {
+    inFlight = doRefresh().finally(() => { inFlight = null; });
+  }
+  return inFlight;
+}
+async function doRefresh(): Promise<string> {
+  try {
+    const res = await http.post('/auth/refresh', { refreshToken: tokenStore.getRefreshToken() });
+    tokenStore.setTokens(res.data);
+    return res.data.accessToken;
+  } catch (err) {
+    tokenStore.clear(); // 刷新失败：清理本地登录态
+    throw err;
+  }
+}"""


def build_demo_events() -> list[Event]:
    events: list[Event] = []
    base = datetime.now(UTC) - timedelta(minutes=18)

    def add(ev_type: EventType, actor: str, payload: dict[str, Any], at: float) -> None:
        events.append(
            Event(
                seq=len(events) + 1,
                ts=base + timedelta(seconds=at),
                group_id="default",
                type=ev_type,
                actor=actor,
                payload=payload,
            )
        )

    arch, dev_a, dev_b, rev = "inst_arch", "inst_dev_a", "inst_dev_b", "inst_rev"

    # 1) owner goal -> coco dispatch
    add(EventType.USER_MESSAGE, "owner", {"text": "登录态偶发 401，帮忙定位并修掉，补上回归测试。别直接推 main。"}, 0)
    add(
        EventType.GROUP_STATE_UPDATED,
        "coco",
        {
            "text": "目标：修复登录态偶发 401 并补回归测试。已定：single-flight 刷新 + 最多重放一次；刷新失败清登录态；日志脱敏不做。进度：架构师 A、开发者 A/B 已交付，评审 A 正在验收。未决：评审结论。"
        },
        2,
    )
    add(EventType.INSTANCE_SPAWNED, "coco", {"instance_id": arch, "role_id": "architect", "role_name": "架构师", "display_name": "架构师 A", "task": "定位 token 过期后偶发 401 的根因"}, 3)
    add(EventType.INSTANCE_SPAWNED, "coco", {"instance_id": dev_a, "role_id": "developer", "role_name": "开发者", "display_name": "开发者 A", "task": "实现 single-flight 刷新与重放上限（worktree fix/token-refresh）"}, 4)
    add(EventType.INSTANCE_SPAWNED, "coco", {"instance_id": dev_b, "role_id": "developer", "role_name": "开发者", "display_name": "开发者 B", "task": "补回归测试：并发刷新 / 失败清理 / 重放上限"}, 5)
    add(EventType.COCO_MESSAGE, "coco", {"text": "@架构师 A 先看 refresh 链路找根因；@开发者 A 修 single-flight 刷新与重放上限；@开发者 B 补回归测试。"}, 6)
    # 2) architect reports
    add(EventType.INSTANCE_STEP, arch, {"instance_id": arch, "s": "done", "t": "读 refresh.ts、client.ts", "m": "14:04"}, 30)
    add(EventType.INSTANCE_STEP, arch, {"instance_id": arch, "s": "done", "t": "grep refresh_token 调用点", "m": "3 处命中"}, 50)
    add(EventType.INSTANCE_STEP, arch, {"instance_id": arch, "s": "done", "t": "定位并发刷新根因", "m": "14:06"}, 70)
    add(EventType.TODO_UPDATED, arch, {"instance_id": arch, "items": [{"s": "done", "t": "读 refresh 链路"}, {"s": "done", "t": "定位并发刷新根因"}, {"s": "done", "t": "发送最终汇报"}]}, 75)
    add(
        EventType.AGENT_REPORT,
        arch,
        {
            "instance_id": arch,
            "display_name": "架构师 A",
            "role_name": "架构师",
            "text": "根因：并发 401 各自触发刷新，后到的请求拿着已轮换的 refresh token 被拒。建议 single-flight 刷新 + 最多重放一次。",
            "artifacts": [
                {
                    "name": "root-cause.md",
                    "kind": "doc",
                    "desc": "根因分析",
                    "body": "根因：并发 401 各自触发刷新，后到的请求拿着已轮换的 refresh token 被拒。\n建议：single-flight 刷新 + 最多重放一次。",
                }
            ],
        },
        80,
    )
    add(EventType.INSTANCE_FINISHED, arch, {"instance_id": arch, "status": "done"}, 81)
    # 3) developer A asks coco -> coco answers + escalates to owner -> owner replies
    add(EventType.INSTANCE_STEP, dev_a, {"instance_id": dev_a, "s": "done", "t": "准备任务与 worktree", "m": "fix/token-refresh"}, 90)
    add(EventType.TODO_UPDATED, dev_a, {"instance_id": dev_a, "items": [{"s": "in_progress", "t": "实现 single-flight 刷新与重放上限"}, {"s": "pending", "t": "补 3 条回归测试并跑通"}, {"s": "pending", "t": "发送最终汇报"}]}, 91)
    add(
        EventType.AGENT_QUESTION,
        dev_a,
        {
            "instance_id": dev_a,
            "display_name": "开发者 A",
            "role_name": "开发者",
            "text": "@coco 我拿不准：刷新失败后是直接清掉本地登录态、跳登录页，还是保留 refresh token 再试一次？另外要不要顺手把日志脱敏也做了？",
        },
        150,
    )
    add(EventType.INSTANCE_STATUS, dev_a, {"instance_id": dev_a, "status": "waiting_coco"}, 151)
    add(
        EventType.COCO_MESSAGE,
        "coco",
        {
            "text": "刷新失败直接清掉，回登录页，别重试 refresh。@开发者 A 按这个做；日志脱敏超出原需求，@你 需要你拍板。",
            "to": dev_a,
        },
        162,
    )
    add(EventType.INSTANCE_STATUS, dev_a, {"instance_id": dev_a, "status": "running"}, 163)
    add(EventType.USER_MESSAGE, "owner", {"text": "先别扩范围，日志脱敏不做。"}, 178)
    add(EventType.COCO_MESSAGE, "coco", {"text": "好，按原范围来。", "to": ""}, 184)
    # 4) developer A approval + report
    add(EventType.INSTANCE_STEP, dev_a, {"instance_id": dev_a, "s": "done", "t": "实现 single-flight 刷新与重放上限", "m": "14:20"}, 200)
    add(EventType.APPROVAL_REQUESTED, dev_a, {"id": "appr-demo-1", "instance_id": dev_a, "action": "run_tests", "detail": "审批模式：运行测试 run_tests（tests/auth/）"}, 215)
    add(EventType.INSTANCE_STATUS, dev_a, {"instance_id": dev_a, "status": "waiting_approval"}, 216)
    add(EventType.APPROVAL_RESOLVED, "owner", {"id": "appr-demo-1", "decision": "approved"}, 228)
    add(EventType.INSTANCE_STATUS, dev_a, {"instance_id": dev_a, "status": "running"}, 229)
    add(EventType.INSTANCE_STEP, dev_a, {"instance_id": dev_a, "s": "done", "t": "运行测试 run_tests", "m": "20 passed"}, 236)
    add(EventType.TODO_UPDATED, dev_a, {"instance_id": dev_a, "items": [{"s": "done", "t": "实现 single-flight 刷新与重放上限"}, {"s": "done", "t": "补 3 条回归测试并跑通（20 passed）"}, {"s": "done", "t": "发送最终汇报"}]}, 238)
    add(
        EventType.AGENT_REPORT,
        dev_a,
        {
            "instance_id": dev_a,
            "display_name": "开发者 A",
            "role_name": "开发者",
            "text": "改完了：single-flight 刷新 + 重放上限 1 次；3 个文件 +102 −7；测试 20 passed。",
            "artifacts": [
                {"name": "fix/token-refresh.diff", "kind": "diff", "desc": "代码改动 · 3 个文件 +102 −7", "body": DIFF_EXCERPT}
            ],
        },
        240,
    )
    add(EventType.INSTANCE_FINISHED, dev_a, {"instance_id": dev_a, "status": "done"}, 241)
    # 5) developer B report
    add(EventType.INSTANCE_STEP, dev_b, {"instance_id": dev_b, "s": "done", "t": "读需求与现有测试", "m": "14:08"}, 250)
    add(EventType.INSTANCE_STEP, dev_b, {"instance_id": dev_b, "s": "done", "t": "补 3 条回归测试", "m": "并发刷新 / 失败清理 / 重放上限"}, 255)
    add(EventType.INSTANCE_STEP, dev_b, {"instance_id": dev_b, "s": "done", "t": "运行测试 run_tests", "m": "20 passed"}, 258)
    add(EventType.TODO_UPDATED, dev_b, {"instance_id": dev_b, "items": [{"s": "done", "t": "读需求与测试约定"}, {"s": "done", "t": "补 3 条回归测试"}, {"s": "done", "t": "跑测试 20 passed"}, {"s": "done", "t": "发送最终汇报"}]}, 259)
    add(
        EventType.AGENT_REPORT,
        dev_b,
        {
            "instance_id": dev_b,
            "display_name": "开发者 B",
            "role_name": "开发者",
            "text": "回归测试补好了：并发刷新 / 失败清理 / 重放上限 3 条，20 passed。",
            "artifacts": [
                {"name": "tests/auth/refresh.test.ts", "kind": "doc", "desc": "新增 3 条回归测试", "body": "新增测试：\n- 三个并发 401 只触发一次刷新请求\n- 刷新失败后清理本地 token\n- 401 重放最多一次，不会死循环\n\n运行结果：20 passed"}
            ],
        },
        262,
    )
    add(EventType.INSTANCE_FINISHED, dev_b, {"instance_id": dev_b, "status": "done"}, 263)
    add(
        EventType.TASK_UPDATED,
        "coco",
        {
            "items": [
                {"id": "task-1", "title": "定位 token 过期后偶发 401 的根因", "status": "done", "by": "架构师 A"},
                {"id": "task-2", "title": "实现 single-flight 刷新与重放上限（worktree fix/token-refresh）", "status": "done", "by": "开发者 A"},
                {"id": "task-3", "title": "补回归测试：并发刷新 / 失败清理 / 重放上限", "status": "done", "by": "开发者 B"},
                {"id": "task-4", "title": "评审 fix/token-refresh 并验证测试", "status": "in_progress", "by": "评审 A"},
            ]
        },
        265,
    )
    # 6) coco wakes reviewer (running)
    add(EventType.INSTANCE_SPAWNED, "coco", {"instance_id": rev, "role_id": "reviewer", "role_name": "评审", "display_name": "评审 A", "task": "评审 fix/token-refresh 并验证测试"}, 270)
    add(EventType.COCO_MESSAGE, "coco", {"text": "@评审 A 验一下开发者 A 和 B 的改动，重点看并发刷新和失败清理。"}, 271)
    add(EventType.INSTANCE_STEP, rev, {"instance_id": rev, "s": "done", "t": "接收评审任务（coco 叫醒）", "m": "14:33"}, 280)
    add(EventType.INSTANCE_STEP, rev, {"instance_id": rev, "s": "done", "t": "看过 diff", "m": "3 个文件 +102 −7 · 14:34"}, 292)
    add(EventType.INSTANCE_STEP, rev, {"instance_id": rev, "s": "active", "t": "运行测试 run_tests", "m": "tests/auth/ · 进行中 00:38"}, 300)
    add(EventType.TODO_UPDATED, rev, {"instance_id": rev, "items": [{"s": "done", "t": "接收评审任务（coco 叫醒）"}, {"s": "in_progress", "t": "看 diff 并跑测试"}, {"s": "pending", "t": "给出评审结论并发送最终汇报"}]}, 301)
    # 7) coco proposes a new role card (needs owner confirmation of permission/model)
    add(
        EventType.ROLE_CARD_REQUESTED,
        "coco",
        {
            "id": "rc-demo-1",
            "reason": "另外建议新增一个「安全审计」岗位，审查认证相关改动；权限和模型请你确认。",
            "markdown": "# 安全审计\n\n## 岗位职责\n- 审查认证、会话与权限相关改动。\n- 重点检查敏感数据泄露、越权与令牌处理风险。\n\n## 边界\n- 只出具审计意见与风险等级，不直接修改业务代码。\n- 交付：风险清单 + 修复建议。\n",
            "draft": {
                "id": "security-auditor",
                "name": "安全审计",
                "summary": "审查认证与权限相关改动，盯敏感数据与越权风险",
                "persona": "多疑、细致，先看证据再下结论",
                "instructions": "只出具审计意见与风险等级，不直接修改业务代码。",
                "model": "default",
                "tools": ["read", "grep", "git_diff"],
                "permission_mode": "approval",
                "max_concurrent": 1,
            },
        },
        310,
    )
    return events
