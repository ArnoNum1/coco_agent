import { useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./icons";
import type { SupRole, SupState } from "./supervisorTypes";

interface MemberProfile {
  id: string;
  name: string;
  summary: string;
  prompt: string;
  kind: "coco" | "role";
  activeCount?: number;
  preferences?: string;
  maxParallel?: number;
}

function MemberDetailModal({
  member,
  onClose,
  onSaveParallel,
}: {
  member: MemberProfile;
  onClose: () => void;
  onSaveParallel?: (value: number) => Promise<boolean>;
}) {
  const [limit, setLimit] = useState<number>(member.maxParallel ?? 2);
  const [saving, setSaving] = useState(false);
  const saveParallel = async () => {
    if (!onSaveParallel || saving) return;
    const value = Math.floor(Number(limit));
    if (!Number.isFinite(value) || value < 1 || value > 8) return;
    setSaving(true);
    try {
      await onSaveParallel(value);
    } finally {
      setSaving(false);
    }
  };
  return (
    <div
      className="modal"
      role="dialog"
      aria-modal="true"
      aria-label={"成员资料 · " + member.name}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modalcard sup-membercard">
        <div className="modalhead">
          <div className="sup-membermodal-head">
            <span className={"sup-roleavatar" + (member.kind === "coco" ? " coco" : "")}>
              {member.kind === "coco" ? "C" : (member.name || "?").slice(0, 1)}
            </span>
            <div className="sup-membermodal-titles">
              <div className="modal-kicker">成员资料</div>
              <h3 className="modal-title">
                {member.name}
                {member.activeCount && member.activeCount > 0 ? (
                  <span className="sup-role-live">使用中 · {member.activeCount}</span>
                ) : null}
              </h3>
              {member.summary ? <div className="sup-membermodal-sub">{member.summary}</div> : null}
            </div>
          </div>
          <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
            <Icon name="x" size={16} />
          </button>
        </div>
        <div className="modalbody sup-membermodal-body">
          {member.kind === "role" ? (
            <div className="sup-member-parallel">
              <div className="sup-member-section-label">并行度上限（可同时运行的 worker 数）</div>
              <div className="sup-member-parallel-row">
                <input
                  className="input"
                  type="number"
                  min={1}
                  max={8}
                  value={limit}
                  disabled={!onSaveParallel || saving}
                  aria-label="并行度上限"
                  onChange={(e) => setLimit(Number(e.target.value))}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      void saveParallel();
                    }
                  }}
                />
                <button
                  className="btn ghost sm"
                  type="button"
                  disabled={!onSaveParallel || saving}
                  onClick={() => void saveParallel()}
                >
                  {saving ? "保存中…" : "保存"}
                </button>
              </div>
            </div>
          ) : null}
          <div className="sup-member-section-label">设定提示词</div>
          {member.prompt ? (
            <pre className="sup-member-prompt">{member.prompt}</pre>
          ) : (
            <div className="sup-member-empty">（还没有设定提示词）</div>
          )}
          {member.kind === "coco" && member.preferences ? (
            <>
              <div className="sup-member-section-label">老板偏好</div>
              <pre className="sup-member-prompt">{member.preferences}</pre>
            </>
          ) : null}
        </div>
        <div className="modal-foot">
          <button className="btn ghost" type="button" onClick={onClose}>
            关闭
          </button>
        </div>
      </div>
    </div>
  );
}

export function RolePanel({
  state,
  open,
  onSetRoleParallel,
}: {
  state: SupState;
  open?: boolean;
  onSetRoleParallel?: (roleId: string, maxParallel: number) => Promise<boolean>;
}) {
  const roles = state.roles || [];
  const workers = state.task?.workers || (state.task?.worker ? [state.task.worker] : []);
  const activeCountFor = (role: SupRole) =>
    workers.filter(
      (w) =>
        w.status === "working" &&
        ((w.role_id && w.role_id === role.id) || (!w.role_id && w.role_name && w.role_name === role.name)),
    ).length;
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const cocoPreferences = (state.settings.boss_preferences || "").trim();
  const selectedRole = selectedId && selectedId !== "__coco__" ? roles.find((r) => r.id === selectedId) || null : null;
  let profile: MemberProfile | null = null;
  if (selectedId === "__coco__") {
    profile = {
      id: "__coco__",
      name: "CoCo",
      summary: "",
      prompt: state.supervisor_prompt || "",
      kind: "coco",
      preferences: cocoPreferences,
    };
  } else if (selectedRole) {
    profile = {
      id: selectedRole.id,
      name: selectedRole.name,
      summary: selectedRole.summary || "",
      prompt: selectedRole.instructions || "",
      kind: "role",
      activeCount: activeCountFor(selectedRole),
      maxParallel: selectedRole.max_parallel ?? 2,
    };
  }
  return (
    <>
      <aside className={"sup-right" + (open ? " open" : "")} aria-label="当前对话成员">
        <div className="sup-right-head">
          <span className="sup-right-title">成员</span>
          <span className="sup-right-count">{roles.length + 1}</span>
        </div>
        <div className="sup-right-body sup-memberlist">
          <button
            className="sup-memberrow"
            type="button"
            aria-label="查看 CoCo 设定"
            onClick={() => setSelectedId("__coco__")}
          >
            <span className="sup-roleavatar coco">C</span>
            <span className="sup-rolecard-titles">
              <span className="sup-role-name">CoCo</span>
            </span>
            <span className="sup-member-chev">
              <Icon name="chevR" size={11} />
            </span>
          </button>
          {roles.map((role) => {
            const count = activeCountFor(role);
            const inUse = count > 0;
            return (
              <button
                className={"sup-memberrow" + (inUse ? " active" : "")}
                key={role.id}
                type="button"
                aria-label={"查看 " + role.name + " 设定"}
                onClick={() => setSelectedId(role.id)}
              >
                <span className="sup-roleavatar">{(role.name || "?").slice(0, 1)}</span>
                <span className="sup-rolecard-titles">
                  <span className="sup-role-name">{role.name}</span>
                  {role.summary ? <span className="sup-role-kind">{role.summary}</span> : null}
                </span>
                {inUse ? <span className="sup-role-live">使用中 · {count}</span> : null}
                <span className="sup-member-chev">
                  <Icon name="chevR" size={11} />
                </span>
              </button>
            );
          })}
        </div>
      </aside>
      {profile
        ? createPortal(
            <MemberDetailModal
              key={profile.id}
              member={profile}
              onClose={() => setSelectedId(null)}
              onSaveParallel={
                selectedRole && onSetRoleParallel
                  ? (value: number) => onSetRoleParallel(selectedRole.id, value)
                  : undefined
              }
            />,
            document.body,
          )
        : null}
    </>
  );
}
