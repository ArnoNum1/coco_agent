import { useState } from "react";
import { errText } from "./format";
import { Icon } from "./icons";
import type { ModelInfo, ModelSettings } from "./types";
import type { SupSettings, SupState } from "./supervisorTypes";
import {
  EffortSlider,
  ModelCaps,
  effortLabel,
  effortLevels,
  modelOptions,
  normalizeEffort,
  resolvedModelInfo,
} from "./SupervisorModals";

type Role = "supervisor" | "worker";

function shortModelName(model: ModelInfo | null, configured: boolean): string {
  if (model) return model.display_name || model.id;
  return configured ? "跟随默认" : "未配置模型";
}

function agentEffortLabel(model: ModelInfo | null, saved: string): string {
  const keys = Object.keys(model?.reasoning_efforts || {});
  if (keys.length === 0) return "默认";
  const value = normalizeEffort(model, saved);
  return value ? effortLabel(value) : "默认";
}

function AgentConfigPopover({
  role,
  state,
  models,
  demo,
  onSave,
  onClose,
  onOpenSettings,
  onOpenModelSettings,
}: {
  role: Role;
  state: SupState;
  models: ModelSettings | null;
  demo: boolean;
  onSave: (patch: Partial<SupSettings>) => Promise<void>;
  onClose: () => void;
  onOpenSettings: () => void;
  onOpenModelSettings: () => void;
}) {
  const initialModel =
    role === "supervisor" ? state.settings.supervisor_model || "default" : state.settings.worker_model || "default";
  const initialEffort =
    role === "supervisor"
      ? state.settings.supervisor_reasoning_effort || ""
      : state.settings.worker_reasoning_effort || "";
  const [model, setModel] = useState(initialModel);
  const [effort, setEffort] = useState(initialEffort);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const info = resolvedModelInfo(models, model);
  const levels = effortLevels(info);
  const effortValue = normalizeEffort(info, effort);
  const options = modelOptions(models, model);
  const title = role === "supervisor" ? "CoCo 模型" : "worker 模型";

  const apply = async () => {
    if (demo || saving) return;
    setSaving(true);
    setError("");
    const effective = levels.some((l) => l.key === effortValue) ? effortValue : "";
    const patch: Partial<SupSettings> =
      role === "supervisor"
        ? { supervisor_model: model, supervisor_reasoning_effort: effective }
        : { worker_model: model, worker_reasoning_effort: effective };
    try {
      await onSave(patch);
      onClose();
    } catch (e) {
      setError(errText(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="sup-agentpop" role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}>
      <div className="sup-agentpop-head">
        <div>
          <div className="sup-card-kicker">当前工作空间</div>
          <div className="sup-agentpop-title">{title}</div>
        </div>
        <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
          <Icon name="x" size={14} />
        </button>
      </div>
      <div className="sup-agentpop-body">
        <div className="sup-field">
          <label htmlFor={"sup-quick-model-" + role}>模型</label>
          <select
            id={"sup-quick-model-" + role}
            className="input"
            value={model}
            disabled={demo || saving}
            onChange={(e) => {
              setModel(e.target.value);
              setEffort("");
            }}
          >
            {options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
        <ModelCaps
          model={info}
          emptyLabel={state.model_configured ? "默认模型当前不可用" : "还没有配置模型"}
        />
        {levels.length > 1 ? (
          <EffortSlider levels={levels} value={effortValue} onChange={setEffort} disabled={demo || saving} />
        ) : (
          <div className="sup-effort-empty">
            当前模型没有声明思考强度档位；可在「模型配置 → 调整」里给它添加档位。
          </div>
        )}
        {error ? <div className="sup-pf-error">{error}</div> : null}
      </div>
      <div className="sup-agentpop-foot">
        <button
          className="sup-linkbtn"
          type="button"
          onClick={() => {
            onOpenModelSettings();
            onClose();
          }}
        >
          模型配置
        </button>
        <button
          className="sup-linkbtn"
          type="button"
          onClick={() => {
            onOpenSettings();
            onClose();
          }}
        >
          完整设置
        </button>
        <span className="sup-agentpop-space" />
        <button className="btn ghost sm" type="button" onClick={onClose}>
          取消
        </button>
        <button className="btn primary sm" type="button" disabled={demo || saving} onClick={() => void apply()}>
          {saving ? "保存中…" : "应用"}
        </button>
      </div>
      {demo ? <div className="sup-pf-hint">演示模式只展示界面，不能保存配置。</div> : null}
    </div>
  );
}

export function ComposerModelBar({
  state,
  models,
  demo,
  onSave,
  onOpenSettings,
  onOpenModelSettings,
}: {
  state: SupState;
  models: ModelSettings | null;
  demo: boolean;
  onSave: (patch: Partial<SupSettings>) => Promise<void>;
  onOpenSettings: () => void;
  onOpenModelSettings: () => void;
}) {
  const [openRole, setOpenRole] = useState<Role | null>(null);
  const supInfo = resolvedModelInfo(models, state.settings.supervisor_model || "default");
  const workerInfo = resolvedModelInfo(models, state.settings.worker_model || "default");
  const supName = shortModelName(supInfo, state.model_configured);
  const workerName = shortModelName(workerInfo, state.model_configured);
  const supEffort = agentEffortLabel(supInfo, state.settings.supervisor_reasoning_effort || "");
  const workerEffort = agentEffortLabel(workerInfo, state.settings.worker_reasoning_effort || "");

  return (
    <div className="sup-composer-bar">
      <button
        className={"sup-agentpill" + (openRole === "supervisor" ? " open" : "")}
        type="button"
        onClick={() => setOpenRole(openRole === "supervisor" ? null : "supervisor")}
        title="调整 CoCo 模型与思考强度"
        aria-expanded={openRole === "supervisor"}
      >
        <span className="sup-agentpill-role">CoCo</span>
        <span className="sup-agentpill-model">{supName}</span>
        <span className="sup-agentpill-effort">{supEffort}</span>
        <span className={"sup-agentpill-chev" + (openRole === "supervisor" ? " open" : "")}>
          <Icon name="chevR" size={10} />
        </span>
      </button>
      <button
        className={"sup-agentpill" + (openRole === "worker" ? " open" : "")}
        type="button"
        onClick={() => setOpenRole(openRole === "worker" ? null : "worker")}
        title="调整 worker 模型与思考强度"
        aria-expanded={openRole === "worker"}
      >
        <span className="sup-agentpill-role worker">worker</span>
        <span className="sup-agentpill-model">{workerName}</span>
        <span className="sup-agentpill-effort">{workerEffort}</span>
        <span className={"sup-agentpill-chev" + (openRole === "worker" ? " open" : "")}>
          <Icon name="chevR" size={10} />
        </span>
      </button>
      <span className="sup-composer-bar-space" />
      <button className="sup-bar-link" type="button" onClick={onOpenModelSettings} title="模型配置">
        <Icon name="key" size={12} />
        <span>模型配置</span>
      </button>
      {openRole ? (
        <>
          <div className="sup-agentpop-backdrop" onClick={() => setOpenRole(null)} />
          <AgentConfigPopover
            key={openRole}
            role={openRole}
            state={state}
            models={models}
            demo={demo}
            onSave={onSave}
            onClose={() => setOpenRole(null)}
            onOpenSettings={onOpenSettings}
            onOpenModelSettings={onOpenModelSettings}
          />
        </>
      ) : null}
    </div>
  );
}
