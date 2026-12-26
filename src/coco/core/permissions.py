"""Permission presets and closed approval outcomes (dsh approval/permission-presets)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from coco.core.config import ApprovalPolicy, PermissionMode, RoleCard, SandboxMode


class ApprovalOutcome(StrEnum):
    allowed_once = "allowed-once"
    rejected = "rejected"
    cancelled = "cancelled"
    unavailable = "unavailable"


PRESET_TABLE: dict[str, dict[str, str]] = {
    "workspace-write": {
        "sandbox_mode": SandboxMode.workspace_write.value,
        "approval_policy": ApprovalPolicy.ask.value,
        "label": "工作区可写（每次询问）",
        "description": "只读放行；有副作用的动作每次向群主确认。",
    },
    "danger-full-access": {
        "sandbox_mode": SandboxMode.danger_full_access.value,
        "approval_policy": ApprovalPolicy.never.value,
        "label": "完全放开（不询问）",
        "description": "工具直接执行，不弹审批；仅适合可信任务。",
    },
}


def normalize_approval_decision(decision: str) -> tuple[ApprovalOutcome, str]:
    """Map legacy/UI decision strings to a closed outcome and legacy status."""
    raw = str(decision or "").strip().lower()
    if raw in {"approved", "approve", "allow", "allowed", "allowed-once", "allowed_once", "yes"}:
        return ApprovalOutcome.allowed_once, "approved"
    if raw in {"cancelled", "canceled", "cancel", "withdrawn"}:
        return ApprovalOutcome.cancelled, "cancelled"
    if raw in {"unavailable", "timeout", "no_answerer"}:
        return ApprovalOutcome.unavailable, "unavailable"
    return ApprovalOutcome.rejected, "rejected"


def decision_allows(decision: str) -> bool:
    outcome, _ = normalize_approval_decision(decision)
    return outcome is ApprovalOutcome.allowed_once


def preset_key_for(sandbox_mode: str, approval_policy: str) -> str:
    for key, spec in PRESET_TABLE.items():
        if spec["sandbox_mode"] == sandbox_mode and spec["approval_policy"] == approval_policy:
            return key
    return "custom"


def preset_catalog() -> list[dict[str, Any]]:
    rows = []
    for key, spec in PRESET_TABLE.items():
        rows.append({"id": key, **spec})
    rows.append(
        {
            "id": "custom",
            "sandbox_mode": "",
            "approval_policy": "",
            "label": "自定义",
            "description": "由岗位卡自身的权限模式与审批策略组合而成。",
        }
    )
    return rows


def effective_permission(
    role: RoleCard | None,
    *,
    group_sandbox: str = SandboxMode.workspace_write.value,
    group_approval: str = ApprovalPolicy.ask.value,
) -> dict[str, Any]:
    """Resolve the effective sandbox/approval knobs and derived preset key."""
    if role is None:
        sandbox = str(group_sandbox or SandboxMode.workspace_write.value)
        approval = str(group_approval or ApprovalPolicy.ask.value)
        return {
            "preset": preset_key_for(sandbox, approval),
            "sandbox_mode": sandbox,
            "approval_policy": approval,
        }
    if role.permission_mode is PermissionMode.full:
        sandbox = str(role.sandbox_mode.value) if role.sandbox_mode else SandboxMode.danger_full_access.value
        approval = str(role.approval_policy.value) if role.approval_policy else ApprovalPolicy.never.value
    else:
        sandbox = str(role.sandbox_mode.value) if role.sandbox_mode else str(group_sandbox or SandboxMode.workspace_write.value)
        approval = str(role.approval_policy.value) if role.approval_policy else str(group_approval or ApprovalPolicy.ask.value)
    return {
        "preset": preset_key_for(sandbox, approval),
        "sandbox_mode": sandbox,
        "approval_policy": approval,
    }


def apply_preset_to_role(role_data: dict[str, Any], preset: str) -> dict[str, Any]:
    """Return a copy of role data with knobs derived from a named preset."""
    spec = PRESET_TABLE.get(preset)
    if spec is None:
        return role_data
    data = dict(role_data)
    data["permission_mode"] = (
        PermissionMode.full.value if spec["approval_policy"] == ApprovalPolicy.never.value else PermissionMode.approval.value
    )
    data["sandbox_mode"] = spec["sandbox_mode"]
    data["approval_policy"] = spec["approval_policy"]
    return data
