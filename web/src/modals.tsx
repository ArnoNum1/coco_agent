import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api } from "./api";
import { errText, fmtContext } from "./format";
import { Icon } from "./icons";
import type { Artifact, ModelInfo, ModelSettings, ProviderConfig, RoleCard, TestResult } from "./types";

function ModalShell({
  onClose,
  children,
  wide,
  label,
}: {
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
  label: string;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div
      className="modal"
      role="dialog"
      aria-modal="true"
      aria-label={label}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className={"modalcard" + (wide ? " wide" : "")}>{children}</div>
    </div>
  );
}

function diffClass(line: string): string {
  if (
    line.indexOf("diff --git") === 0 ||
    line.indexOf("---") === 0 ||
    line.indexOf("+++") === 0 ||
    line.indexOf("new file") === 0 ||
    line.indexOf("index ") === 0
  ) {
    return "meta";
  }
  if (line.indexOf("@@") === 0) return "hunk";
  if (line.charAt(0) === "+") return "add";
  if (line.charAt(0) === "-") return "del";
  return "";
}

function DiffView({ text }: { text: string }) {
  return (
    <pre className="diff">
      {text.split("\n").map((line, i) => (
        <span key={i} className={"ln " + diffClass(line)}>{line === "" ? " " : line}</span>
      ))}
    </pre>
  );
}

function DocView({ text }: { text: string }) {
  return (
    <div className="docview">
      {text.split("\n").map((raw, i) => {
        const line = raw.trimEnd();
        if (!line) return <div key={i} style={{ height: 6 }} />;
        if (line.indexOf("## ") === 0) return <div key={i} className="h2">{line.slice(3)}</div>;
        if (line.indexOf("# ") === 0) return <h4 key={i}>{line.slice(2)}</h4>;
        if (line.indexOf("- ") === 0 || line.indexOf("• ") === 0) return <div key={i} className="dli">{line.slice(2)}</div>;
        return <p key={i} className="dp">{line}</p>;
      })}
    </div>
  );
}

export function ArtifactModal({ artifact, onClose }: { artifact: Artifact; onClose: () => void }) {
  return (
    <ModalShell onClose={onClose} label={artifact.name}>
      <div className="modalhead">
        <div>
          <div className="modal-kicker">群文件 · {artifact.by}</div>
          <h3 className="modal-title">{artifact.name}</h3>
          {artifact.desc ? <div className="tiny">{artifact.desc}</div> : null}
        </div>
        <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
          <Icon name="x" size={16} />
        </button>
      </div>
      <div className="modalbody">
        {artifact.kind === "diff" || artifact.body.indexOf("diff --git") === 0 ? (
          <DiffView text={artifact.body} />
        ) : (
          <DocView text={artifact.body} />
        )}
      </div>
    </ModalShell>
  );
}

const KNOWN_TOOLS: Array<{ id: string; label: string; hint: string }> = [
  { id: "read", label: "读取文件", hint: "只读" },
  { id: "grep", label: "搜索内容", hint: "只读" },
  { id: "git_diff", label: "改动统计", hint: "只读" },
  { id: "git_log", label: "提交记录", hint: "只读" },
  { id: "write", label: "写入文件", hint: "需审批" },
  { id: "edit", label: "编辑文件", hint: "需审批" },
  { id: "run_tests", label: "运行测试", hint: "需审批" },
];

export function RoleEditorModal({
  initial,
  groupId,
  onClose,
  onSaved,
  onToast,
}: {
  initial: RoleCard | null;
  groupId: string;
  onClose: () => void;
  onSaved: () => void;
  onToast: (message: string) => void;
}) {
  const isNew = initial === null;
  const [id, setId] = useState(initial ? initial.id : "");
  const [name, setName] = useState(initial ? initial.name : "");
  const [summary, setSummary] = useState(initial ? initial.summary : "");
  const [persona, setPersona] = useState(initial ? initial.persona : "");
  const [instructions, setInstructions] = useState(initial ? initial.instructions : "");
  const [markdown, setMarkdown] = useState(initial ? (initial.markdown || "") : "");
  const [model, setModel] = useState(initial ? initial.model : "default");
  const [permission, setPermission] = useState<"approval" | "full">(initial ? initial.permission_mode : "approval");
  const [maxConc, setMaxConc] = useState(String(initial ? initial.max_concurrent : 1));
  const [tools, setTools] = useState<string[]>(initial ? initial.tools : ["read"]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const allTools = Array.from(new Set([...KNOWN_TOOLS.map((t) => t.id), ...tools]));
  const toggleTool = (tid: string) => {
    setTools((prev) => (prev.indexOf(tid) >= 0 ? prev.filter((x) => x !== tid) : [...prev, tid]));
  };

  const submit = async () => {
    const cleanId = id.trim();
    const cleanName = name.trim();
    if (!/^[a-z0-9][a-z0-9_-]{0,59}$/.test(cleanId)) {
      setError("岗位卡 ID 只能用小写字母、数字、短横线和下划线，且以字母或数字开头。");
      return;
    }
    if (!cleanName) {
      setError("岗位名不能为空。");
      return;
    }
    const parsed = Math.round(Number(maxConc));
    const clamped = Number.isFinite(parsed) ? Math.min(16, Math.max(1, parsed)) : 1;
    setSaving(true);
    setError("");
    try {
      const card = await api.saveRole(cleanId, {
        group_id: groupId,
        name: cleanName,
        summary: summary.trim(),
        persona: persona.trim(),
        instructions: instructions.trim(),
        markdown,
        model: model.trim() || "default",
        tools,
        permission_mode: permission,
        max_concurrent: clamped,
      });
      onSaved();
      onToast("已保存岗位卡「" + card.name + "」");
      onClose();
    } catch (e) {
      setError(errText(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <ModalShell onClose={onClose} label="岗位卡">
      <div className="modalhead">
        <div>
          <div className="modal-kicker">岗位卡</div>
          <h3 className="modal-title">{isNew ? "新建岗位卡" : "编辑岗位卡 · " + (initial ? initial.name : "")}</h3>
          <div className="tiny">岗位卡是抽象岗位模板，不绑人名；coco 唤起的是它的临时实例，用完回收、岗位卡保留。</div>
        </div>
        <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
          <Icon name="x" size={16} />
        </button>
      </div>
      <div className="modalbody">
        <div className="form">
          <div className="form-grid">
            <div className="field">
              <label htmlFor="role-id">岗位卡 ID</label>
              <input
                id="role-id"
                className="input mono"
                value={id}
                disabled={!isNew}
                onChange={(e) => setId(e.target.value)}
                placeholder="如 security-auditor"
              />
              <div className="hint">小写字母 / 数字 / 短横线，创建后不可改。</div>
            </div>
            <div className="field">
              <label htmlFor="role-name">岗位名</label>
              <input
                id="role-name"
                className="input"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="如 安全审计"
              />
            </div>
          </div>
          <div className="field">
            <label htmlFor="role-summary">简介</label>
            <input
              id="role-summary"
              className="input"
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              placeholder="一句话说明这个岗位负责什么"
            />
          </div>
          <div className="field">
            <label htmlFor="role-persona">人设</label>
            <input
              id="role-persona"
              className="input"
              value={persona}
              onChange={(e) => setPersona(e.target.value)}
              placeholder="工作风格，如：先看证据再下结论"
            />
          </div>
          <div className="field">
            <label htmlFor="role-inst">岗位指令</label>
            <textarea
              id="role-inst"
              className="input"
              rows={4}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="职责边界、交付要求、什么时候问 coco…"
            />
          </div>
          <div className="field">
            <label htmlFor="role-md">岗位职责说明（Markdown）</label>
            <textarea
              id="role-md"
              className="input mono"
              rows={6}
              value={markdown}
              onChange={(e) => setMarkdown(e.target.value)}
              placeholder={"# 岗位职责\n\n## 职责\n- ...\n\n## 边界\n- ..."}
            />
            <div className="hint">保存在 .coco/roles/&lt;岗位卡 ID&gt;.md；coco 与实例都会看到这份职责说明。</div>
          </div>
          <div className="form-grid three">
            <div className="field">
              <label htmlFor="role-model">模型</label>
              <input
                id="role-model"
                className="input mono"
                list="coco-model-options"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="default"
              />
              <div className="hint">default 跟随全局默认模型。</div>
            </div>
            <div className="field">
              <label htmlFor="role-perm">权限模式</label>
              <select
                id="role-perm"
                className="input"
                value={permission}
                onChange={(e) => setPermission(e.target.value === "full" ? "full" : "approval")}
              >
                <option value="approval">审批模式</option>
                <option value="full">完全权限</option>
              </select>
              <div className="hint">{permission === "full" ? "工具直接使用，不逐次询问。" : "有副作用动作先弹审批给群主。"}</div>
            </div>
            <div className="field">
              <label htmlFor="role-conc">并发上限</label>
              <input
                id="role-conc"
                className="input"
                type="number"
                min={1}
                max={16}
                value={maxConc}
                onChange={(e) => setMaxConc(e.target.value)}
              />
              <div className="hint">同岗位最多同时运行的实例数（1–16）。</div>
            </div>
          </div>
          <div className="field">
            <label>领域工具</label>
            <div className="toolchecks">
              {allTools.map((tid) => {
                const meta = KNOWN_TOOLS.find((t) => t.id === tid);
                const on = tools.indexOf(tid) >= 0;
                return (
                  <label key={tid} className={"toolcheck" + (on ? " on" : "")}>
                    <input type="checkbox" checked={on} onChange={() => toggleTool(tid)} />
                    <span className="mono">{tid}</span>
                    {meta ? <span className="tiny">{meta.label} · {meta.hint}</span> : <span className="tiny">自定义</span>}
                  </label>
                );
              })}
            </div>
            <div className="hint">coco 不经手权限审批；审批模式只拦有副作用的领域工具。</div>
          </div>
          {error ? <div className="formerr"><Icon name="alert" size={13} />{error}</div> : null}
        </div>
      </div>
      <div className="modal-foot">
        <button className="btn ghost" type="button" onClick={onClose}>取消</button>
        <button className="btn primary" type="button" disabled={saving} onClick={submit}>
          {saving ? "保存中…" : "保存岗位卡"}
        </button>
      </div>
    </ModalShell>
  );
}

interface DraftModel {
  key: number;
  id: string;
  display_name: string;
  context_window: string;
  max_output_tokens: string;
  enabled: boolean;
}

function ProviderForm({
  provider,
  onCancel,
  onSaved,
  onToast,
}: {
  provider: ProviderConfig | null;
  onCancel: () => void;
  onSaved: (settings: ModelSettings) => void;
  onToast: (message: string) => void;
}) {
  const [id, setId] = useState(provider ? provider.id : "");
  const [name, setName] = useState(provider ? provider.name : "");
  const [baseUrl, setBaseUrl] = useState(provider ? provider.base_url : "");
  const [apiKey, setApiKey] = useState("");
  const [defaultContext, setDefaultContext] = useState("128000");
  const keyRef = useRef(1);
  const [models, setModels] = useState<DraftModel[]>(() => {
    if (provider && provider.models.length > 0) {
      return provider.models.map((m) => ({
        key: keyRef.current++,
        id: m.id,
        display_name: m.display_name,
        context_window: String(m.context_window),
        max_output_tokens: m.max_output_tokens ? String(m.max_output_tokens) : "",
        enabled: m.enabled,
      }));
    }
    return [{ key: keyRef.current++, id: "", display_name: "", context_window: "128000", max_output_tokens: "", enabled: true }];
  });
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const updateModel = (idx: number, patch: Partial<DraftModel>) => {
    setModels((prev) => prev.map((m, i) => (i === idx ? { ...m, ...patch } : m)));
  };
  const removeModel = (idx: number) => {
    setModels((prev) => prev.filter((_, i) => i !== idx));
  };
  const addRow = () => {
    setModels((prev) => [
      ...prev,
      { key: keyRef.current++, id: "", display_name: "", context_window: "128000", max_output_tokens: "", enabled: true },
    ]);
  };
  const addModelId = (mid: string, meta?: { context_window?: number; max_output_tokens?: number }) => {
    setModels((prev) => {
      if (prev.some((m) => m.id.trim() === mid)) return prev;
      const ctx = meta && meta.context_window && meta.context_window > 0 ? String(meta.context_window) : (defaultContext.trim() || "128000");
      const fresh: DraftModel = {
        key: keyRef.current++,
        id: mid,
        display_name: mid,
        context_window: ctx,
        max_output_tokens: meta && meta.max_output_tokens && meta.max_output_tokens > 0 ? String(meta.max_output_tokens) : "",
        enabled: true,
      };
      const emptyIdx = prev.findIndex((m) => !m.id.trim());
      if (emptyIdx >= 0) {
        const copy = [...prev];
        copy[emptyIdx] = fresh;
        return copy;
      }
      return [...prev, fresh];
    });
  };

  const missingModelIds = testResult && testResult.ok
    ? testResult.models.filter((mid) => !models.some((m) => m.id.trim() === mid))
    : [];

  const addAllModels = () => {
    if (!testResult || !testResult.ok || testResult.models.length === 0) return;
    const list = testResult.models;
    const metaMap = testResult.meta || {};
    setModels((prev) => {
      const next = [...prev];
      for (const mid of list) {
        if (next.some((m) => m.id.trim() === mid)) continue;
        const meta = metaMap[mid];
        const ctx = meta && meta.context_window && meta.context_window > 0 ? String(meta.context_window) : (defaultContext.trim() || "128000");
        const fresh: DraftModel = {
          key: keyRef.current++,
          id: mid,
          display_name: mid,
          context_window: ctx,
          max_output_tokens: meta && meta.max_output_tokens && meta.max_output_tokens > 0 ? String(meta.max_output_tokens) : "",
          enabled: true,
        };
        const emptyIdx = next.findIndex((m) => !m.id.trim());
        if (emptyIdx >= 0) next[emptyIdx] = fresh;
        else next.push(fresh);
      }
      return next;
    });
    onToast("已添加 " + missingModelIds.length + " 个模型，检查后点「保存服务商」生效");
  };

  const runTest = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const body: { base_url?: string; api_key?: string } = { base_url: baseUrl.trim() };
      if (apiKey.trim()) body.api_key = apiKey.trim();
      const res = await api.testProvider(id.trim() || "draft", body);
      setTestResult(res);
      if (res.ok) onToast("连接成功" + (res.models.length > 0 ? "，返回 " + res.models.length + " 个模型" : ""));
      else onToast("连接失败：" + (res.error || "HTTP " + res.status));
    } catch (e) {
      const res: TestResult = { ok: false, status: 0, models: [], error: errText(e) };
      setTestResult(res);
      onToast("测试失败：" + errText(e));
    } finally {
      setTesting(false);
    }
  };

  const save = async () => {
    const cleanId = provider ? provider.id : id.trim();
    const cleanName = name.trim() || cleanId;
    if (!cleanId) {
      setError("请填写服务商 ID（小写字母 / 数字 / 短横线）。");
      return;
    }
    if (!/^[a-z0-9][a-z0-9_-]{0,59}$/.test(cleanId)) {
      setError("服务商 ID 只能用小写字母、数字、短横线和下划线，且以字母或数字开头。");
      return;
    }
    if (!baseUrl.trim()) {
      setError("请填写 Base URL。");
      return;
    }
    const cleanModels = models.map((m) => ({
      id: m.id.trim(),
      display_name: m.display_name.trim() || m.id.trim(),
      context_window: Number(m.context_window),
      max_output_tokens: m.max_output_tokens.trim() ? Number(m.max_output_tokens) : null,
      enabled: m.enabled,
    }));
    if (cleanModels.length === 0 || cleanModels.some((m) => !m.id)) {
      setError("至少填一个模型 ID。");
      return;
    }
    if (cleanModels.some((m) => !Number.isFinite(m.context_window) || m.context_window <= 0)) {
      setError("上下文窗口必须是正整数。");
      return;
    }
    if (cleanModels.some((m) => m.max_output_tokens !== null && (!Number.isFinite(m.max_output_tokens) || m.max_output_tokens <= 0))) {
      setError("最大输出必须是正整数，或留空。");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const res = await api.saveProvider(cleanId, {
        name: cleanName,
        type: provider ? provider.type : "openai_compatible",
        base_url: baseUrl.trim(),
        api_key: apiKey.trim() || undefined,
        models: cleanModels,
      });
      onSaved(res);
      onToast("已保存服务商「" + cleanName + "」");
      onCancel();
    } catch (e) {
      setError(errText(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="providerform">
      <div className="formhead">
        <span className="formtitle">{provider ? "编辑服务商 · " + provider.name : "添加服务商"}</span>
        <span className="tiny">OpenAI 兼容接口（/chat/completions）</span>
      </div>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="prov-id">服务商 ID</label>
          <input
            id="prov-id"
            className="input mono"
            value={provider ? provider.id : id}
            disabled={!!provider}
            onChange={(e) => setId(e.target.value)}
            placeholder="如 deepseek"
          />
        </div>
        <div className="field">
          <label htmlFor="prov-name">名称</label>
          <input id="prov-name" className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="如 DeepSeek" />
        </div>
      </div>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="prov-url">Base URL</label>
          <input
            id="prov-url"
            className="input mono"
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            placeholder="https://api.deepseek.com/v1"
          />
        </div>
        <div className="field">
          <label htmlFor="prov-key">API Key</label>
          <input
            id="prov-key"
            className="input mono"
            type="password"
            autoComplete="off"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder={provider && provider.has_key ? "已保存（" + provider.api_key_hint + "），留空保持不变" : "输入 API Key（只保存在本机后端）"}
          />
          <div className="hint">Key 不会回传界面明文，也不会写进岗位卡。</div>
        </div>
      </div>
      <div className="field">
        <label>模型列表</label>
        <div className="bulkrow">
          <label htmlFor="bulk-context">批量默认上下文窗口</label>
          <input
            id="bulk-context"
            className="input"
            type="number"
            min={1}
            value={defaultContext}
            onChange={(e) => setDefaultContext(e.target.value)}
            style={{ width: 130 }}
          />
          <span className="tiny">一键添加全部时使用；服务商返回了上下文信息则优先用返回值。</span>
        </div>
        <div className="mrows">
          {models.map((m, idx) => (
            <div key={m.key} className="mrowedit">
              <input
                className="input mono"
                aria-label="模型 ID"
                placeholder="模型 ID，如 deepseek-chat"
                value={m.id}
                onChange={(e) => updateModel(idx, { id: e.target.value })}
              />
              <input
                className="input"
                aria-label="显示名"
                placeholder="显示名（可选）"
                value={m.display_name}
                onChange={(e) => updateModel(idx, { display_name: e.target.value })}
              />
              <input
                className="input"
                aria-label="上下文窗口"
                type="number"
                min={1}
                value={m.context_window}
                onChange={(e) => updateModel(idx, { context_window: e.target.value })}
              />
              <input
                className="input"
                aria-label="最大输出"
                type="number"
                min={1}
                placeholder="最大输出"
                value={m.max_output_tokens}
                onChange={(e) => updateModel(idx, { max_output_tokens: e.target.value })}
              />
              <label className="check">
                <input type="checkbox" checked={m.enabled} onChange={(e) => updateModel(idx, { enabled: e.target.checked })} />启用
              </label>
              <button className="iconbtn" type="button" aria-label="移除模型" title="移除这个模型" onClick={() => removeModel(idx)}>
                <Icon name="trash" size={14} />
              </button>
            </div>
          ))}
        </div>
        <div className="mrowfoot">
          <span className="tiny">列依次为：模型 ID、显示名、上下文窗口、最大输出（后两项单位 tokens，最大输出可留空）。</span>
          <button className="linkbtn" type="button" onClick={addRow}>
            <Icon name="plus" size={11} />添加模型
          </button>
        </div>
      </div>
      {testResult ? (
        <div className={"testbox " + (testResult.ok ? "ok" : "bad")}>
          <div className="testline">
            {testResult.ok ? (
              <><Icon name="check" size={13} />连接成功（HTTP {testResult.status}），返回 {testResult.models.length} 个模型</>
            ) : (
              <><Icon name="alert" size={13} />连接失败{testResult.status ? "（HTTP " + testResult.status + "）" : ""}：{testResult.error || "未知错误"}</>
            )}
          </div>
          {testResult.ok && testResult.models.length > 0 ? (
            <div className="testchips">
              {testResult.models.slice(0, 24).map((mid) => (
                <button
                  key={mid}
                  className="testchip"
                  type="button"
                  onClick={() => addModelId(mid, testResult.meta ? testResult.meta[mid] : undefined)}
                  title="点击添加到模型列表"
                >
                  <Icon name="plus" size={10} /><span className="mono">{mid}</span>
                </button>
              ))}
            </div>
          ) : null}
          {testResult.ok && testResult.models.length > 0 ? (
            <div className="bulkadd">
              <button className="btn primary sm" type="button" onClick={addAllModels} disabled={missingModelIds.length === 0}>
                <Icon name="plus" size={12} />
                {missingModelIds.length > 0 ? "一键添加全部（" + missingModelIds.length + " 个）" : "全部模型已在列表中"}
              </button>
              <span className="tiny">点单个模型名可单独添加；上下文窗口默认用上方批量值，服务商返回了上下文信息则优先用返回值。</span>
            </div>
          ) : null}
        </div>
      ) : null}
      {error ? <div className="formerr"><Icon name="alert" size={13} />{error}</div> : null}
      <div className="form-actions">
        <button className="btn ghost" type="button" onClick={runTest} disabled={testing || !baseUrl.trim()}>
          {testing ? "测试中…" : "测试连接"}
        </button>
        <span style={{ flex: 1 }} />
        <button className="btn ghost" type="button" onClick={onCancel}>取消</button>
        <button className="btn primary" type="button" onClick={save} disabled={saving}>
          {saving ? "保存中…" : "保存服务商"}
        </button>
      </div>
    </div>
  );
}

export function SettingsModal({
  settings,
  demo,
  onClose,
  onChange,
  onToast,
}: {
  settings: ModelSettings | null;
  demo: boolean;
  onClose: () => void;
  onChange: (settings: ModelSettings) => void;
  onToast: (message: string) => void;
}) {
  const [editing, setEditing] = useState<{ provider: ProviderConfig | null } | null>(null);
  const [testMap, setTestMap] = useState<Record<string, TestResult | "loading">>({});

  if (!settings) {
    return (
      <ModalShell onClose={onClose} wide label="模型配置">
        <div className="modalhead">
          <div>
            <div className="modal-kicker">设置</div>
            <h3 className="modal-title">模型配置</h3>
          </div>
          <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
            <Icon name="x" size={16} />
          </button>
        </div>
        <div className="modalbody">
          <div className="empty-panel"><div className="empty-sub">正在读取模型配置…</div></div>
        </div>
      </ModalShell>
    );
  }

  const allModels = settings.providers.flatMap((p) =>
    p.models.filter((m) => m.enabled).map((m) => ({ provider: p, model: m })),
  );
  const defaultOptionIds = allModels.map((x) => x.model.id);
  const hasDefaultInOptions = settings.default_model ? defaultOptionIds.indexOf(settings.default_model) >= 0 : true;

  const changeDefault = async (value: string) => {
    try {
      const res = await api.setDefaultModel(value || null);
      onChange(res);
      onToast(value ? "默认模型已设为 " + value : "已清除默认模型");
    } catch (e) {
      onToast("保存失败：" + errText(e));
    }
  };

  const testProvider = async (p: ProviderConfig) => {
    setTestMap((prev) => ({ ...prev, [p.id]: "loading" }));
    try {
      const res = await api.testProvider(p.id, { base_url: p.base_url });
      setTestMap((prev) => ({ ...prev, [p.id]: res }));
      onToast(res.ok ? "「" + p.name + "」连接成功" : "「" + p.name + "」连接失败：" + (res.error || "HTTP " + res.status));
    } catch (e) {
      const res: TestResult = { ok: false, status: 0, models: [], error: errText(e) };
      setTestMap((prev) => ({ ...prev, [p.id]: res }));
      onToast("测试失败：" + errText(e));
    }
  };

  const addAllMissing = async (p: ProviderConfig, t: TestResult) => {
    const existing = new Set(p.models.map((m) => m.id));
    const missing = t.models.filter((mid) => !existing.has(mid));
    if (missing.length === 0) {
      onToast("这些模型已经全部在服务商里了");
      return;
    }
    const metaMap = t.meta || {};
    const added = missing.map((mid) => {
      const meta = metaMap[mid];
      const ctx = meta && meta.context_window && meta.context_window > 0 ? meta.context_window : 128000;
      const out = meta && meta.max_output_tokens && meta.max_output_tokens > 0 ? meta.max_output_tokens : null;
      return { id: mid, display_name: mid, context_window: ctx, max_output_tokens: out, enabled: true };
    });
    try {
      const res = await api.saveProvider(p.id, {
        name: p.name,
        type: p.type,
        base_url: p.base_url,
        models: [
          ...p.models.map((m) => ({
            id: m.id,
            display_name: m.display_name,
            context_window: m.context_window,
            max_output_tokens: m.max_output_tokens,
            enabled: m.enabled,
          })),
          ...added,
        ],
      });
      onChange(res);
      onToast("已添加 " + added.length + " 个模型到「" + p.name + "」");
    } catch (e) {
      onToast("添加失败：" + errText(e));
    }
  };

  const removeProvider = async (p: ProviderConfig) => {
    if (!window.confirm("删除服务商「" + p.name + "」？它的本地 API Key 也会一并移除。")) return;
    try {
      const res = await api.deleteProvider(p.id);
      onChange(res);
      onToast("已删除服务商「" + p.name + "」");
    } catch (e) {
      onToast("删除失败：" + errText(e));
    }
  };

  return (
    <ModalShell onClose={onClose} wide label="模型配置">
      <div className="modalhead">
        <div>
          <div className="modal-kicker">设置 · 全局</div>
          <h3 className="modal-title">模型配置</h3>
          <div className="tiny">服务商与 Key 全局共用（COCO_HOME / ~/.coco），不随工作空间或组织架构复制，也不写进岗位卡。</div>
        </div>
        <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
          <Icon name="x" size={16} />
        </button>
      </div>
      <div className="modalbody">
        {demo ? (
          <div className="demotip">
            <Icon name="info" size={13} />
            <span>演示模式：这里保存的配置只在本次演示进程中生效，不会写入你的本机配置。</span>
          </div>
        ) : null}
        <div className="setbar">
          <div className="defaultrow">
            <label htmlFor="default-model">默认模型</label>
            <select
              id="default-model"
              className="input"
              value={settings.default_model || ""}
              onChange={(e) => changeDefault(e.target.value)}
            >
              <option value="">未设置</option>
              {allModels.map((x) => (
                <option key={x.provider.id + "/" + x.model.id} value={x.model.id}>
                  {x.model.id}（{x.provider.name}{x.model.display_name && x.model.display_name !== x.model.id ? " · " + x.model.display_name : ""}）
                </option>
              ))}
              {!hasDefaultInOptions && settings.default_model ? (
                <option value={settings.default_model}>{settings.default_model}（当前不可用）</option>
              ) : null}
            </select>
          </div>
          <span className={"cstatus " + (settings.configured ? "approved" : "pending")}>
            {settings.configured ? "已就绪" : "未就绪"}
          </span>
        </div>

        <div className="provhead-row">
          <span className="ih-l">服务商</span>
          {editing ? null : (
            <button className="btn primary sm" type="button" onClick={() => setEditing({ provider: null })}>
              <Icon name="plus" size={12} />添加服务商
            </button>
          )}
        </div>

        <div className="provlist">
          {settings.providers.length === 0 ? (
            <div className="empty-panel small">
              <div className="empty-sub">还没有配置服务商。添加一个 OpenAI 兼容服务商并填好模型后，coco 和实例就能开始工作。</div>
            </div>
          ) : null}
          {settings.providers.map((p) => {
            const t = testMap[p.id];
            const willAdd = t && t !== "loading" && t.ok
              ? t.models.filter((mid) => !p.models.some((m) => m.id === mid)).length
              : 0;
            return (
              <div key={p.id} className="provcard">
                <div className="provhead">
                  <div>
                    <div className="provname">{p.name}<span className="mono tiny"> {p.id}</span></div>
                    <div className="provmeta mono">{p.base_url || "（未填 Base URL）"}</div>
                  </div>
                  <div className="provactions">
                    <button className="btn ghost sm" type="button" onClick={() => setEditing({ provider: p })}>
                      <Icon name="edit" size={12} />编辑
                    </button>
                    <button className="btn ghost sm" type="button" onClick={() => testProvider(p)} disabled={t === "loading"}>
                      <Icon name="refresh" size={12} />{t === "loading" ? "测试中…" : "测试连接"}
                    </button>
                    <button className="btn ghost sm danger" type="button" onClick={() => removeProvider(p)}>
                      <Icon name="trash" size={12} />删除
                    </button>
                  </div>
                </div>
                <div className="provkey">
                  <Icon name="key" size={12} />
                  {p.has_key ? "Key 已保存：" + p.api_key_hint : "未设置 API Key"}
                </div>
                <div className="provmodels">
                  {p.models.length === 0 ? (
                    <span className="tiny">还没有登记模型</span>
                  ) : (
                    p.models.map((m: ModelInfo) => (
                      <span key={m.id} className={"modelchip" + (m.enabled ? "" : " off")} title={m.display_name || m.id}>
                        <span className="mono">{m.id}</span>
                        <span className="ctx">{fmtContext(m.context_window)}</span>
                        {!m.enabled ? <span className="ctx">停用</span> : null}
                        {settings.default_model === m.id ? <span className="def">默认</span> : null}
                      </span>
                    ))
                  )}
                </div>
                {t && t !== "loading" ? (
                  <div className={"testbox " + (t.ok ? "ok" : "bad")}>
                    <div className="testline">
                      {t.ok ? (
                        <><Icon name="check" size={13} />连接成功（HTTP {t.status}），返回 {t.models.length} 个模型</>
                      ) : (
                        <><Icon name="alert" size={13} />连接失败{t.status ? "（HTTP " + t.status + "）" : ""}：{t.error || "未知错误"}</>
                      )}
                    </div>
                    {t.ok && t.models.length > 0 ? (
                      <div className="testchips">
                        {t.models.slice(0, 16).map((mid) => (
                          <span key={mid} className="testchip static mono">{mid}</span>
                        ))}
                        {t.models.length > 16 ? <span className="tiny">…共 {t.models.length} 个</span> : null}
                      </div>
                    ) : null}
                    {t.ok && t.models.length > 0 ? (
                      <div className="bulkadd">
                        <button className="btn primary sm" type="button" onClick={() => addAllMissing(p, t)} disabled={willAdd === 0}>
                          <Icon name="plus" size={12} />{willAdd > 0 ? "一键添加全部（" + willAdd + " 个）" : "全部模型已添加"}
                        </button>
                        <span className="tiny">直接保存到服务商（已存在的模型不重复加；返回带上下文信息时优先采用，否则默认 128000，可点编辑改）。</span>
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>

        {editing ? (
          <ProviderForm
            key={editing.provider ? editing.provider.id : "new"}
            provider={editing.provider}
            onCancel={() => setEditing(null)}
            onSaved={onChange}
            onToast={onToast}
          />
        ) : null}
      </div>
    </ModalShell>
  );
}

export function NewGroupModal({
  onClose,
  onCreated,
  onToast,
}: {
  onClose: () => void;
  onCreated: (groupId: string) => void;
  onToast: (message: string) => void;
}) {
  const [name, setName] = useState("");
  const [goal, setGoal] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    if (!name.trim()) {
      setError("群名不能为空。");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const g = await api.createGroup(name.trim(), goal.trim());
      onCreated(g.id);
      onToast("已新建群「" + g.name + "」");
      onClose();
    } catch (e) {
      setError(errText(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <ModalShell onClose={onClose} label="新建群">
      <div className="modalhead">
        <div>
          <div className="modal-kicker">工作空间</div>
          <h3 className="modal-title">新建群</h3>
          <div className="tiny">每个群默认有你和主管 coco；岗位卡可以在群信息里添加，或让 coco 发起新建确认。</div>
        </div>
        <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
          <Icon name="x" size={16} />
        </button>
      </div>
      <div className="modalbody">
        <div className="form">
          <div className="field">
            <label htmlFor="group-name">群名</label>
            <input
              id="group-name"
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="如 支付回调修复"
            />
          </div>
          <div className="field">
            <label htmlFor="group-goal">群公告 / 目标</label>
            <textarea
              id="group-goal"
              className="input"
              rows={3}
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              placeholder="这个群要完成什么？"
            />
          </div>
          {error ? <div className="formerr"><Icon name="alert" size={13} />{error}</div> : null}
        </div>
      </div>
      <div className="modal-foot">
        <button className="btn ghost" type="button" onClick={onClose}>取消</button>
        <button className="btn primary" type="button" onClick={submit} disabled={saving}>
          {saving ? "创建中…" : "创建群"}
        </button>
      </div>
    </ModalShell>
  );
}
