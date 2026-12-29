import { useState } from "react";
import { Icon } from "./icons";
import type { ModelSettings } from "./types";
import type { SupSettings, SupWorker } from "./supervisorTypes";
import { fmtClock, toolLabel } from "./supervisorLabels";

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
              执行工人记录
              <span className={"sup-mini-badge " + worker.status}>{workerStatusLabel(worker.status)}</span>
            </h3>
            <div className="tiny">这些是幕后细节，平时收起来不打扰老板；主管会在群里用大白话汇报。</div>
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
              <div className="sup-detail-label">错误信息</div>
              <div className="sup-detail-text danger">{worker.error}</div>
            </div>
          ) : null}
          {report ? (
            <div className="sup-detail-grid">
              <div className="sup-detail-block">
                <div className="sup-detail-label">工人自述 · 做了什么</div>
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

function modelOptions(models: ModelSettings | null, current: string): Array<{ value: string; label: string }> {
  const out: Array<{ value: string; label: string }> = [{ value: "default", label: "default（跟随全局默认）" }];
  if (models) {
    for (const p of models.providers) {
      for (const m of p.models) {
        if (!m.enabled) continue;
        out.push({ value: p.id + "::" + m.id, label: p.name + " · " + (m.display_name || m.id) });
      }
    }
  }
  if (current && current !== "default" && !out.some((o) => o.value === current)) {
    out.push({ value: current, label: current + "（当前不可用）" });
  }
  return out;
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
  const supOptions = modelOptions(models, supervisorModel);
  const workerOptions = modelOptions(models, workerModel);
  const defaultModel = models && models.default_model ? models.default_model : "";

  return (
    <>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-label="主管设置"
        onClick={(e) => {
          if (e.target === e.currentTarget) onClose();
        }}
      >
        <div className="modalcard">
          <div className="modalhead">
            <div>
              <div className="modal-kicker">设置 · 项目</div>
              <h3 className="modal-title">主管与干活方式</h3>
              <div className="tiny">这些设置只影响当前工作空间，会固定注入主管和工人的提示词。</div>
            </div>
            <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
              <Icon name="x" size={16} />
            </button>
          </div>
          <div className="modalbody sup-settings">
            <div className="sup-field">
              <label htmlFor="sup-prefs">老板偏好（大白话规矩）</label>
              <textarea
                id="sup-prefs"
                className="input"
                rows={5}
                value={prefs}
                onChange={(e) => setPrefs(e.target.value)}
                placeholder="比如：先说结论，少用术语；一次只问我一个问题。"
              />
              <div className="tiny">每次对话都会带上这段要求；留空会用默认的大白话规则。</div>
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
                    <div className="sup-mode-title">方案批准后放手做（推荐）</div>
                    <div className="tiny">你点「按这个做」后工人直接干活；方案要变或危险操作才回来问你。</div>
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
                    <div className="tiny">工人每次写文件、改文件、跑测试前，都要你点「允许一次」。</div>
                  </div>
                </label>
              </div>
            </div>

            <div className="sup-modelrow">
              <div className="sup-field">
                <label htmlFor="sup-sup-model">主管模型</label>
                <select
                  id="sup-sup-model"
                  className="input"
                  value={supervisorModel}
                  onChange={(e) => setSupervisorModel(e.target.value)}
                >
                  {supOptions.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="sup-field">
                <label htmlFor="sup-worker-model">工人模型</label>
                <select
                  id="sup-worker-model"
                  className="input"
                  value={workerModel}
                  onChange={(e) => setWorkerModel(e.target.value)}
                >
                  {workerOptions.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="sup-modelsetup">
              <div>
                <div className="sup-mode-title">模型服务商与默认模型</div>
                <div className="tiny">
                  当前默认模型：{defaultModel || "未配置"}（服务商、API Key、模型探测在模型配置里）
                </div>
              </div>
              <button className="btn ghost sm" type="button" onClick={onOpenModelSettings}>
                打开模型配置
              </button>
            </div>
          </div>
          <div className="modal-foot">
            {demo ? <span className="tiny sup-foot-note">演示模式仅展示界面，保存不可用。</span> : null}
            <button className="btn ghost" type="button" onClick={onClose}>
              取消
            </button>
            <button
              className="btn primary"
              type="button"
              disabled={saving || demo}
              onClick={() => onSave({ boss_preferences: prefs, execution_mode: mode, supervisor_model: supervisorModel, worker_model: workerModel })}
            >
              {saving ? "保存中…" : "保存设置"}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}
