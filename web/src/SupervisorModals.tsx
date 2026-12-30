import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from "react";
import { errText } from "./format";
import { Icon } from "./icons";
import type { ModelInfo, ModelSettings } from "./types";
import type { SupSettings, SupState, SupWorker } from "./supervisorTypes";
import { fmtClock, fmtCtx, toolLabel } from "./supervisorLabels";

function workerStatusLabel(status: string): string {
  switch (status) {
    case "working":
      return "干活中";
    case "done":
      return "已完成";
    case "failed":
      return "执行失败";
    case "stopped":
      return "已停止";
    case "limit":
      return "达到步数上限";
    default:
      return status;
  }
}

export function WorkerDetailsModal({ worker, onClose }: { worker: SupWorker; onClose: () => void }) {
  const report = worker.report;
  return (
    <div
      className="modal"
      role="dialog"
      aria-modal="true"
      aria-label="干活详情"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modalcard wide">
        <div className="modalhead">
          <div>
            <div className="modal-kicker">干活详情 · 幕后过程</div>
            <h3 className="modal-title">
              {"worker 记录" + (worker.name ? " · @" + worker.name : "") + (worker.role_name ? "（" + worker.role_name + "）" : "")}
              <span className={"sup-mini-badge " + worker.status}>{workerStatusLabel(worker.status)}</span>
            </h3>
          </div>
          <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
            <Icon name="x" size={16} />
          </button>
        </div>
        <div className="modalbody sup-details">
          <div className="sup-detail-block">
            <div className="sup-detail-label">工单</div>
            <div className="sup-detail-text">{worker.task || "（无）"}</div>
          </div>
          <div className="sup-detail-meta">
            {worker.role_name ? <span className="sup-chip">角色 {worker.role_name}</span> : null}
            {worker.branch ? <span className="sup-chip">分支 {worker.branch}</span> : null}
            {worker.worktree ? <span className="sup-chip">工作区 {worker.worktree}</span> : null}
            {worker.changed_files.length > 0 ? (
              <span className="sup-chip ok">改了 {worker.changed_files.length} 个文件</span>
            ) : (
              <span className="sup-chip">没有改动文件</span>
            )}
          </div>
          {worker.changed_files.length > 0 ? (
            <div className="sup-detail-block">
              <div className="sup-detail-label">改动文件</div>
              <div className="sup-filelist">
                {worker.changed_files.map((f) => (
                  <code key={f}>{f}</code>
                ))}
              </div>
            </div>
          ) : null}
          {worker.error ? (
            <div className="sup-detail-block">
              <div className="sup-detail-label">{worker.status === "limit" ? "停止原因" : "错误信息"}</div>
              <div className="sup-detail-text danger">{worker.error}</div>
            </div>
          ) : null}
          {report ? (
            <div className="sup-detail-grid">
              <div className="sup-detail-block">
                <div className="sup-detail-label">worker 自述 · 做了什么</div>
                <div className="sup-detail-text">{report.summary || "（无）"}</div>
              </div>
              <div className="sup-detail-block">
                <div className="sup-detail-label">验证</div>
                <div className="sup-detail-text">{report.verification || "（无）"}</div>
              </div>
              <div className="sup-detail-block">
                <div className="sup-detail-label">风险 / 未完成</div>
                <div className="sup-detail-text">{report.risks || "（无）"}</div>
              </div>
            </div>
          ) : null}
          <div className="sup-detail-block">
            <div className="sup-detail-label">干活步骤（{worker.steps.length}）</div>
            {worker.steps.length === 0 ? (
              <div className="sup-detail-text">（暂无步骤）</div>
            ) : (
              <div className="sup-steps">
                {worker.steps.map((step, idx) => (
                  <div className="sup-step" key={idx}>
                    <div className="sup-step-head">
                      <span className="sup-step-tool">{toolLabel(step.tool)}</span>
                      {step.args ? <span className="sup-step-args">{step.args}</span> : null}
                      <time>{fmtClock(step.ts)}</time>
                    </div>
                    {step.result ? <pre>{step.result}</pre> : null}
                  </div>
                ))}
              </div>
            )}
          </div>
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

export function modelOptions(models: ModelSettings | null, current: string): Array<{ value: string; label: string }> {
  const out: Array<{ value: string; label: string }> = [{ value: "default", label: "default（跟随全局默认）" }];
  if (models) {
    for (const p of models.providers) {
      for (const m of p.models) {
        if (!m.enabled) continue;
        const vision = (m.input_modalities || []).includes("image");
        out.push({
          value: p.id + "::" + m.id,
          label: p.name + " · " + (m.display_name || m.id) + (vision ? " · 支持视觉" : ""),
        });
      }
    }
  }
  if (current && current !== "default" && !out.some((o) => o.value === current)) {
    out.push({ value: current, label: current + "（当前不可用）" });
  }
  return out;
}

export function resolvedModelInfo(models: ModelSettings | null, ref: string): ModelInfo | null {
  if (!models) return null;
  let wanted = (ref || "").trim();
  if (!wanted || wanted === "default") wanted = models.default_model || "";
  if (!wanted) return null;
  if (wanted.includes("::")) {
    const parts = wanted.split("::");
    const provider = models.providers.find((p) => p.id === parts[0]);
    return provider?.models.find((m) => m.id === parts[1] && m.enabled) || null;
  }
  if (models.default_provider) {
    const provider = models.providers.find((p) => p.id === models.default_provider);
    const found = provider?.models.find((m) => m.id === wanted && m.enabled);
    if (found) return found;
  }
  for (const provider of models.providers) {
    const found = provider.models.find((m) => m.id === wanted && m.enabled);
    if (found) return found;
  }
  return null;
}

export function effortLabel(key: string): string {
  switch (key) {
    case "off":
    case "none":
      return "关闭";
    case "minimal":
      return "极低";
    case "low":
      return "低";
    case "medium":
    case "med":
      return "中";
    case "high":
      return "高";
    case "xhigh":
    case "extra-high":
      return "超高";
    case "max":
      return "最高";
    default:
      return key;
  }
}

export function effortLevels(model: ModelInfo | null): Array<{ key: string; label: string }> {
  const keys = Object.keys(model?.reasoning_efforts || {});
  if (keys.length === 0) return [];
  return [{ key: "", label: "默认" }, ...keys.map((key) => ({ key, label: effortLabel(key) }))];
}

export function normalizeEffort(model: ModelInfo | null, saved: string): string {
  if (!saved) return "";
  return model?.reasoning_efforts && saved in model.reasoning_efforts ? saved : "";
}

export function ModelCaps({ model, emptyLabel }: { model: ModelInfo | null; emptyLabel: string }) {
  if (!model) {
    return (
      <div className="sup-modelcaps">
        <span className="sup-capchip muted">{emptyLabel}</span>
      </div>
    );
  }
  const efforts = Object.keys(model.reasoning_efforts || {});
  const vision = (model.input_modalities || []).includes("image");
  return (
    <div className="sup-modelcaps">
      <span className="sup-capchip">上下文 {fmtCtx(model.context_window) || model.context_window}</span>
      {vision ? (
        <span className="sup-capchip vision" title="支持多模态图片输入">
          支持视觉（图片）
        </span>
      ) : (
        <span className="sup-capchip muted">纯文本</span>
      )}
      {efforts.length > 0 ? (
        <span className="sup-capchip">思考强度 {efforts.length} 档</span>
      ) : (
        <span className="sup-capchip muted">无思考强度档位</span>
      )}
    </div>
  );
}

export function EffortSlider({
  levels,
  value,
  onChange,
  disabled,
}: {
  levels: Array<{ key: string; label: string }>;
  value: string;
  onChange: (next: string) => void;
  disabled?: boolean;
}) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [pulsing, setPulsing] = useState(false);
  const pulseTimer = useRef<number | null>(null);
  const firstRun = useRef(true);
  const found = levels.findIndex((l) => l.key === value);
  const idx = found >= 0 ? found : 0;
  const pct = levels.length > 1 ? (idx / (levels.length - 1)) * 100 : 0;
  const active = levels[idx] || { key: "", label: "" };
  useEffect(() => {
    if (levels.length <= 1) return;
    if (firstRun.current) {
      firstRun.current = false;
      return;
    }
    setPulsing(true);
    if (pulseTimer.current !== null) window.clearTimeout(pulseTimer.current);
    pulseTimer.current = window.setTimeout(() => setPulsing(false), 900);
    return () => {
      if (pulseTimer.current !== null) window.clearTimeout(pulseTimer.current);
    };
  }, [idx, levels.length]);
  if (levels.length <= 1) return null;
  const pickAt = (clientX: number) => {
    const el = trackRef.current;
    if (!el || disabled) return;
    const rect = el.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / Math.max(1, rect.width)));
    const ni = Math.round(ratio * (levels.length - 1));
    const next = levels[ni];
    if (next && next.key !== value) onChange(next.key);
  };
  const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (disabled) return;
    setDragging(true);
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      /* ignore */
    }
    pickAt(e.clientX);
  };
  const onPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!dragging || disabled) return;
    pickAt(e.clientX);
  };
  const endDrag = (e: ReactPointerEvent<HTMLDivElement>) => {
    setDragging(false);
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      /* ignore */
    }
  };
  const onKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    if (disabled) return;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const delta = e.key === "ArrowRight" ? 1 : -1;
      const ni = Math.min(levels.length - 1, Math.max(0, idx + delta));
      if (levels[ni] && levels[ni].key !== value) onChange(levels[ni].key);
    }
  };
  return (
    <div className={"sup-effort" + (dragging ? " dragging" : "") + (pulsing ? " pulsing" : "") + (disabled ? " disabled" : "")}>
      <div className="sup-effort-head">
        <span className="sup-effort-headleft">
          <span className="sup-effort-title">思考强度</span>
          <span className={"sup-effort-meter" + (pulsing ? " pulse" : "")} aria-hidden="true">
            {[0, 1, 2, 3].map((i) => {
              const lit = idx > 0 && i < Math.ceil((idx / (levels.length - 1)) * 4);
              return (
                <i
                  key={i}
                  className={lit ? "on" : ""}
                  style={{ height: 4 + i * 2 + "px", animationDelay: i * 55 + "ms" }}
                />
              );
            })}
          </span>
        </span>
        <span className="sup-effort-value" key={active.key + "-" + idx}>
          {active.label}
          {active.key && active.label !== active.key ? " · " + active.key : ""}
        </span>
      </div>
      <div
        className="sup-effort-slider"
        ref={trackRef}
        role="slider"
        aria-label="思考强度"
        aria-valuemin={0}
        aria-valuemax={levels.length - 1}
        aria-valuenow={idx}
        aria-valuetext={active.label}
        tabIndex={disabled ? -1 : 0}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onKeyDown={onKeyDown}
      >
        <div className="sup-effort-rail" />
        <div className="sup-effort-fill" style={{ width: pct + "%" }} />
        {pulsing ? (
          <>
            <span key={"shine-" + idx} className="sup-effort-shine" style={{ width: pct + "%" }} />
            <span key={"ripple-" + idx} className="sup-effort-ripple" style={{ left: pct + "%" }} />
          </>
        ) : null}
        <div className="sup-effort-knob" style={{ left: pct + "%" }}>
          <span className="sup-effort-bubble">{active.label}</span>
        </div>
      </div>
      <div className="sup-effort-ticks">
        {levels.map((l) => (
          <button
            key={l.key || "default"}
            type="button"
            className={l.key === active.key ? "active" : ""}
            disabled={disabled}
            onClick={() => onChange(l.key)}
          >
            {l.label}
          </button>
        ))}
      </div>
    </div>
  );
}

export function SupervisorSettingsModal({
  settings,
  models,
  demo,
  saving,
  onClose,
  onSave,
  onOpenModelSettings,
}: {
  settings: SupSettings;
  models: ModelSettings | null;
  demo: boolean;
  saving: boolean;
  onClose: () => void;
  onSave: (patch: Partial<SupSettings>) => void;
  onOpenModelSettings: () => void;
}) {
  const [prefs, setPrefs] = useState(settings.boss_preferences || "");
  const [mode, setMode] = useState<"approve_plan" | "ask_each">(settings.execution_mode);
  const [supervisorModel, setSupervisorModel] = useState(settings.supervisor_model || "default");
  const [workerModel, setWorkerModel] = useState(settings.worker_model || "default");
  const [supervisorEffort, setSupervisorEffort] = useState(settings.supervisor_reasoning_effort || "");
  const [workerEffort, setWorkerEffort] = useState(settings.worker_reasoning_effort || "");
  const supOptions = modelOptions(models, supervisorModel);
  const workerOptions = modelOptions(models, workerModel);
  const supModel = resolvedModelInfo(models, supervisorModel);
  const workerModelInfo = resolvedModelInfo(models, workerModel);
  const supLevels = effortLevels(supModel);
  const workerLevels = effortLevels(workerModelInfo);
  const defaultInfo = resolvedModelInfo(models, "default");
  const defaultModel = defaultInfo ? defaultInfo.display_name || defaultInfo.id : models && models.default_model ? models.default_model : "";
  const supEffortValue = normalizeEffort(supModel, supervisorEffort);
  const workerEffortValue = normalizeEffort(workerModelInfo, workerEffort);

  return (
    <>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-label="CoCo 设置"
        onClick={(e) => {
          if (e.target === e.currentTarget) onClose();
        }}
      >
        <div className="modalcard">
          <div className="modalhead">
            <div>
              <div className="modal-kicker">设置 · 项目</div>
              <h3 className="modal-title">CoCo 与干活方式</h3>
            </div>
            <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
              <Icon name="x" size={16} />
            </button>
          </div>
          <div className="modalbody sup-settings">
            <div className="sup-field">
              <label htmlFor="sup-prefs">老板偏好（可选）</label>
              <textarea
                id="sup-prefs"
                className="input"
                rows={4}
                value={prefs}
                onChange={(e) => setPrefs(e.target.value)}
                placeholder="可选：写你希望 CoCo 遵守的偏好"
              />
            </div>

            <div className="sup-field">
              <span className="sup-field-label">执行方式</span>
              <div className="sup-modecards" role="radiogroup" aria-label="执行方式">
                <label className={"sup-modecard" + (mode === "approve_plan" ? " active" : "")}>
                  <input
                    type="radio"
                    name="sup-exec-mode"
                    value="approve_plan"
                    checked={mode === "approve_plan"}
                    onChange={() => setMode("approve_plan")}
                  />
                  <div>
                    <div className="sup-mode-title">放手做（推荐）</div>
                  </div>
                </label>
                <label className={"sup-modecard" + (mode === "ask_each" ? " active" : "")}>
                  <input
                    type="radio"
                    name="sup-exec-mode"
                    value="ask_each"
                    checked={mode === "ask_each"}
                    onChange={() => setMode("ask_each")}
                  />
                  <div>
                    <div className="sup-mode-title">每一步动手都问我</div>
                  </div>
                </label>
              </div>
            </div>

            <div className="sup-modelrow">
              <div className="sup-agentcfg">
                <div className="sup-field">
                  <label htmlFor="sup-sup-model">CoCo 模型</label>
                  <select
                    id="sup-sup-model"
                    className="input"
                    value={supervisorModel}
                    disabled={demo}
                    onChange={(e) => {
                      setSupervisorModel(e.target.value);
                      setSupervisorEffort("");
                    }}
                  >
                    {supOptions.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
                <ModelCaps model={supModel} emptyLabel="还没有可用模型" />
                {supLevels.length > 1 ? (
                  <EffortSlider levels={supLevels} value={supEffortValue} onChange={setSupervisorEffort} disabled={demo} />
                ) : null}
              </div>
              <div className="sup-agentcfg">
                <div className="sup-field">
                  <label htmlFor="sup-worker-model">worker 模型</label>
                  <select
                    id="sup-worker-model"
                    className="input"
                    value={workerModel}
                    disabled={demo}
                    onChange={(e) => {
                      setWorkerModel(e.target.value);
                      setWorkerEffort("");
                    }}
                  >
                    {workerOptions.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
                <ModelCaps model={workerModelInfo} emptyLabel="还没有可用模型" />
                {workerLevels.length > 1 ? (
                  <EffortSlider levels={workerLevels} value={workerEffortValue} onChange={setWorkerEffort} disabled={demo} />
                ) : null}
              </div>
            </div>

            <div className="sup-modelsetup">
              <div>
                <div className="sup-mode-title">模型服务商与默认模型</div>
                <div className="tiny">默认模型：{defaultModel || "未配置"}</div>
              </div>
              <button className="btn ghost sm" type="button" onClick={onOpenModelSettings}>
                打开模型配置
              </button>
            </div>
          </div>
          <div className="modal-foot">
            <button className="btn ghost" type="button" onClick={onClose}>
              取消
            </button>
            <button
              className="btn primary"
              type="button"
              disabled={saving || demo}
              onClick={() =>
                onSave({
                  boss_preferences: prefs,
                  execution_mode: mode,
                  supervisor_model: supervisorModel,
                  worker_model: workerModel,
                  supervisor_reasoning_effort: supLevels.some((l) => l.key === supEffortValue) ? supEffortValue : "",
                  worker_reasoning_effort: workerLevels.some((l) => l.key === workerEffortValue) ? workerEffortValue : "",
                })
              }
            >
              {saving ? "保存中…" : "保存设置"}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}


export function AddWorkspaceModal({
  onClose,
  onSubmit,
  onPick,
}: {
  onClose: () => void;
  onSubmit: (path: string, name: string) => Promise<void>;
  onPick: (initial?: string) => Promise<string | null>;
}) {
  const [path, setPath] = useState("");
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [picking, setPicking] = useState(false);
  const [error, setError] = useState("");
  const chooseFolder = async () => {
    if (saving || picking) return;
    setPicking(true);
    setError("");
    try {
      const picked = await onPick(path || undefined);
      if (picked) setPath(picked);
    } catch (e) {
      setError(errText(e));
    } finally {
      setPicking(false);
    }
  };
  const submit = async () => {
    const clean = path.trim();
    if (!clean) {
      setError("请选择文件夹。");
      return;
    }
    if (saving || picking) return;
    setSaving(true);
    setError("");
    try {
      await onSubmit(clean, name.trim());
    } catch (e) {
      setError(errText(e));
    } finally {
      setSaving(false);
    }
  };
  return (
    <div
      className="modal"
      role="dialog"
      aria-modal="true"
      aria-label="开启工作空间"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modalcard sup-wsmodal">
        <div className="modalhead">
          <div>
            <div className="modal-kicker">工作空间</div>
            <h3 className="modal-title">开启工作空间</h3>
          </div>
          <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
            <Icon name="x" size={16} />
          </button>
        </div>
        <div className="modalbody sup-wsmodal-body">
          <div className="sup-field">
            <label htmlFor="sup-ws-folder">文件夹</label>
            <button
              id="sup-ws-folder"
              className={"sup-folderpick" + (path ? " chosen" : "")}
              type="button"
              autoFocus
              disabled={saving || picking}
              onClick={() => void chooseFolder()}
            >
              <span className="sup-folderpick-icon"><Icon name="folder" size={15} /></span>
              <span className={"sup-folderpick-text" + (path && !picking ? " chosen" : "")} title={path || undefined}>
                {picking ? "正在打开文件夹选择器…" : path || "选择文件夹"}
              </span>
              <span className="sup-folderpick-action">{picking ? "…" : path ? "更换" : "浏览"}</span>
            </button>
          </div>
          <div className="sup-field">
            <label htmlFor="sup-ws-name">显示名称（可选）</label>
            <input
              id="sup-ws-name"
              className="input"
              value={name}
              disabled={saving}
              onChange={(e) => setName(e.target.value)}
              placeholder="留空就用文件夹名"
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void submit();
                }
              }}
            />
          </div>
          {error ? <div className="sup-pf-error">{error}</div> : null}
        </div>
        <div className="modal-foot">
          <button className="btn ghost" type="button" onClick={onClose}>
            取消
          </button>
          <button className="btn primary" type="button" disabled={saving || picking || !path.trim()} onClick={() => void submit()}>
            {saving ? "正在开启…" : "开启"}
          </button>
        </div>
      </div>
    </div>
  );
}

export function WorkspaceManageModal({
  state,
  onClose,
  onRename,
  onDelete,
  onNew,
}: {
  state: SupState;
  onClose: () => void;
  onRename: (workspaceId: string, name: string) => Promise<void>;
  onDelete: (workspaceId: string) => Promise<void>;
  onNew: () => void;
}) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftName, setDraftName] = useState("");
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [workingId, setWorkingId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const startEdit = (workspaceId: string, name: string) => {
    setError("");
    setConfirmId(null);
    setEditingId(workspaceId);
    setDraftName(name);
  };
  const cancelEdit = () => {
    setEditingId(null);
    setDraftName("");
  };
  const saveRename = async (workspaceId: string) => {
    const clean = draftName.trim();
    if (!clean) {
      setError("工作空间名称不能为空");
      return;
    }
    if (workingId) return;
    setWorkingId(workspaceId);
    setError("");
    try {
      await onRename(workspaceId, clean);
      cancelEdit();
    } catch (e) {
      setError(errText(e));
    } finally {
      setWorkingId(null);
    }
  };
  const remove = async (workspaceId: string) => {
    if (workingId) return;
    setWorkingId(workspaceId);
    setError("");
    try {
      await onDelete(workspaceId);
      setConfirmId(null);
    } catch (e) {
      setError(errText(e));
    } finally {
      setWorkingId(null);
    }
  };
  return (
    <div
      className="modal"
      role="dialog"
      aria-modal="true"
      aria-label="管理工作空间"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modalcard sup-wsmanage">
        <div className="modalhead">
          <div>
            <div className="modal-kicker">工作空间</div>
            <h3 className="modal-title">管理工作空间</h3>
          </div>
          <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
            <Icon name="x" size={16} />
          </button>
        </div>
        <div className="modalbody sup-wsmanage-body">
          {error ? <div className="sup-pf-error">{error}</div> : null}
          {state.workspaces.length === 0 ? (
            <div className="sup-added-empty">还没有工作空间</div>
          ) : (
            <div className="sup-wsm-list">
              {state.workspaces.map((w) => {
                const current = w.id === state.active_workspace_id;
                const editing = editingId === w.id;
                const confirming = confirmId === w.id;
                const working = workingId === w.id;
                return (
                  <div className={"sup-wsm-row" + (current ? " current" : "")} key={w.id}>
                    <span className="sup-wsm-icon"><Icon name="folder" size={15} /></span>
                    <div className="sup-wsm-main">
                      {editing ? (
                        <div className="sup-wsm-edit">
                          <input
                            className="input"
                            value={draftName}
                            autoFocus
                            disabled={working}
                            onChange={(e) => setDraftName(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                e.preventDefault();
                                void saveRename(w.id);
                              }
                              if (e.key === "Escape") cancelEdit();
                            }}
                          />
                          <div className="sup-wsm-edit-actions">
                            <button className="btn primary sm" type="button" disabled={working || !draftName.trim()} onClick={() => void saveRename(w.id)}>
                              {working ? "保存中…" : "保存"}
                            </button>
                            <button className="btn ghost sm" type="button" disabled={working} onClick={cancelEdit}>
                              取消
                            </button>
                          </div>
                        </div>
                      ) : (
                        <>
                          <div className="sup-wsm-nameline">
                            <span className="sup-wsm-name">{w.name}</span>
                            {current ? <span className="sup-wsm-current">当前</span> : null}
                          </div>
                          <div className="sup-wsm-path" title={w.path}>{w.path}</div>
                          {confirming ? (
                            <div className="sup-wsm-confirm">
                              <span className="sup-wsm-confirmtext">{current ? "停止所有 agent 并删除？" : "确认删除？"}</span>
                              <button className="btn danger sm" type="button" disabled={working} onClick={() => void remove(w.id)}>
                                {working ? "删除中…" : "确认删除"}
                              </button>
                              <button className="btn ghost sm" type="button" disabled={working} onClick={() => setConfirmId(null)}>
                                取消
                              </button>
                            </div>
                          ) : null}
                        </>
                      )}
                    </div>
                    {!editing && !confirming ? (
                      <div className="sup-wsm-actions">
                        <button className="sup-wsm-btn" type="button" onClick={() => startEdit(w.id, w.name)}>
                          <Icon name="edit" size={12} /> 改名
                        </button>
                        <button
                          className="sup-wsm-btn danger"
                          type="button"
                          onClick={() => {
                            setEditingId(null);
                            setError("");
                            setConfirmId(w.id);
                          }}
                        >
                          <Icon name="trash" size={12} /> 删除
                        </button>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )}
        </div>
        <div className="modal-foot">
          <button className="btn ghost sup-foot-note" type="button" onClick={onNew}>
            <Icon name="plus" size={13} /> 新建工作空间
          </button>
          <button className="btn ghost" type="button" onClick={onClose}>
            关闭
          </button>
        </div>
      </div>
    </div>
  );
}
