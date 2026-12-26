import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api } from "./api";
import { errText, fmtContext } from "./format";
import { Icon } from "./icons";
import { ModelPicker } from "./ModelPicker";
import type { ModelListItem } from "./models";
import {
  allModelItems,
  defaultModelSelectValue,
  findModelItem,
  formatReasoningEfforts,
  modelSelectValue,
  modelValueForSave,
  nextDefaultApiKeyEnv,
  parseReasoningEfforts,
  permissionPresets,
  providerProtocolLabel,
  rolePermissionPreset,
} from "./models";
import type {
  ApprovalPolicy,
  Artifact,
  DiscoveredModel,
  ModelCatalog,
  ModelInfo,
  ModelSettings,
  ProviderConfig,
  RetryPolicy,
  RoleCard,
  SandboxMode,
  TestResult,
} from "./types";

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

const SANDBOX_OPTIONS: Array<{ value: SandboxMode; label: string }> = [
  { value: "read-only", label: "只读" },
  { value: "workspace-write", label: "工作区可写" },
  { value: "danger-full-access", label: "完全放开" },
];

export function RoleEditorModal({
  initial,
  groupId,
  onClose,
  onSaved,
  onToast,
  models = [],
  catalog = null,
}: {
  initial: RoleCard | null;
  groupId: string;
  onClose: () => void;
  onSaved: () => void;
  onToast: (message: string) => void;
  models?: ModelListItem[];
  catalog?: ModelCatalog | null;
}) {
  const isNew = initial === null;
  const [id, setId] = useState(initial ? initial.id : "");
  const [name, setName] = useState(initial ? initial.name : "");
  const [summary, setSummary] = useState(initial ? initial.summary : "");
  const [persona, setPersona] = useState(initial ? initial.persona : "");
  const [instructions, setInstructions] = useState(initial ? initial.instructions : "");
  const [markdown, setMarkdown] = useState(initial ? (initial.markdown || "") : "");
  const [model, setModel] = useState(initial ? initial.model : "default");
  const [reasoning, setReasoning] = useState(initial && initial.reasoning_effort ? initial.reasoning_effort : "");
  const [preset, setPreset] = useState(() =>
    initial
      ? rolePermissionPreset(initial)
      : "workspace-write",
  );
  const [permission, setPermission] = useState<"approval" | "full">(initial ? initial.permission_mode : "approval");
  const [approval, setApproval] = useState<ApprovalPolicy>(
    initial ? (initial.approval_policy || (initial.permission_mode === "full" ? "never" : "ask")) : "ask",
  );
  const [sandbox, setSandbox] = useState<SandboxMode>(
    initial ? (initial.sandbox_mode || (initial.permission_mode === "full" ? "danger-full-access" : "workspace-write")) : "workspace-write",
  );
  const [maxConc, setMaxConc] = useState(String(initial ? initial.max_concurrent : 1));
  const [tools, setTools] = useState<string[]>(initial ? initial.tools : ["read"]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const presetList = permissionPresets(catalog);
  const selectedModel = findModelItem(models, model);
  const effortMap = selectedModel ? selectedModel.reasoningEfforts : {};
  const effortKeys = Array.from(new Set([...Object.keys(effortMap), ...(reasoning ? [reasoning] : [])]));
  const allTools = Array.from(new Set([...KNOWN_TOOLS.map((t) => t.id), ...tools]));
  const toggleTool = (tid: string) => {
    setTools((prev) => (prev.indexOf(tid) >= 0 ? prev.filter((x) => x !== tid) : [...prev, tid]));
  };

  const applyPreset = (value: string) => {
    setPreset(value);
    if (value === "custom") return;
    const spec = presetList.find((p) => p.id === value);
    if (!spec) return;
    const nextApproval: ApprovalPolicy = spec.approval_policy === "never" ? "never" : "ask";
    setApproval(nextApproval);
    setSandbox(spec.sandbox_mode as SandboxMode);
    setPermission(nextApproval === "never" ? "full" : "approval");
  };

  const changeModel = (value: string) => {
    setModel(value);
    const item = findModelItem(models, value);
    if (reasoning && item && !(reasoning in item.reasoningEfforts)) setReasoning("");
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
        model: modelValueForSave(models, model.trim() || "default"),
        reasoning_effort: reasoning || null,
        tools,
        permission_mode: permission,
        approval_policy: approval,
        sandbox_mode: sandbox,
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
              <ModelPicker
                id="role-model"
                value={model}
                onChange={changeModel}
                models={models}
                allowDefault
                ariaLabel="岗位模型"
              />
              <div className="hint">default 跟随全局默认模型；不可用模型会显示提醒而不是静默替换。</div>
            </div>
            <div className="field">
              <label htmlFor="role-reasoning">推理等级</label>
              <select
                id="role-reasoning"
                className="input"
                value={reasoning}
                disabled={effortKeys.length === 0}
                onChange={(e) => setReasoning(e.target.value)}
              >
                <option value="">{effortKeys.length === 0 ? "模型未声明推理等级" : "默认（模型默认）"}</option>
                {effortKeys.map((k) => <option key={k} value={k}>{k}</option>)}
              </select>
              <div className="hint">仅支持模型目录里声明的档位；下一次请求生效。</div>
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
            <label htmlFor="role-preset">权限预设</label>
            <select id="role-preset" className="input" value={preset} onChange={(e) => applyPreset(e.target.value)}>
              {presetList.map((p) => (
                <option key={p.id} value={p.id}>{p.label || p.id}</option>
              ))}
            </select>
            <div className="hint">
              {preset === "custom"
                ? "自定义组合：审批策略与沙箱模式分别设置。"
                : (presetList.find((p) => p.id === preset)?.description || "")}
            </div>
            {preset === "custom" ? (
              <div className="form-grid" style={{ marginTop: 8 }}>
                <div className="field">
                  <label htmlFor="role-approval">审批策略</label>
                  <select
                    id="role-approval"
                    className="input"
                    value={approval}
                    onChange={(e) => {
                      const next = e.target.value === "never" ? "never" : "ask";
                      setApproval(next);
                      setPermission(next === "never" ? "full" : "approval");
                    }}
                  >
                    <option value="ask">ask（需要时询问群主）</option>
                    <option value="never">never（不询问；需审批动作直接拒绝）</option>
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="role-sandbox">沙箱模式</label>
                  <select
                    id="role-sandbox"
                    className="input"
                    value={sandbox}
                    onChange={(e) => setSandbox(e.target.value as SandboxMode)}
                  >
                    {SANDBOX_OPTIONS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                  </select>
                </div>
              </div>
            ) : (
              <div className="tiny" style={{ marginTop: 4 }}>
                当前：{permission === "full" ? "工具直接使用" : "有副作用动作先弹审批给群主"} · 沙箱 {sandbox} · 审批 {approval}
              </div>
            )}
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
  input_modalities: string[];
  reasoning_text: string;
  enabled: boolean;
}

const FALLBACK_RETRY: RetryPolicy = {
  mode: "normal",
  max_retries: 5,
  retry_codes: ["EMPTY_RESPONSE", "INVALID_TOOL_ARGUMENTS", "RATE_LIMIT", "SERVER", "TIMEOUT", "TRANSPORT"],
  initial_delay_ms: 500,
  max_delay_ms: 10000,
  jitter_ratio: 0.1,
};

const FALLBACK_PROTOCOLS = [
  { id: "openai-completions" as const, label: "OpenAI Chat Completions", base_url_hint: "https://api.openai.com/v1", description: "" },
  { id: "openai-responses" as const, label: "OpenAI Responses", base_url_hint: "https://api.openai.com/v1", description: "" },
  { id: "anthropic-messages" as const, label: "Anthropic Messages", base_url_hint: "https://api.anthropic.com", description: "" },
  { id: "google-generative-ai" as const, label: "Gemini API", base_url_hint: "https://generativelanguage.googleapis.com/v1beta", description: "" },
];

function draftFromModel(m: ModelInfo): DraftModel {
  return {
    key: 0,
    id: m.id,
    display_name: m.display_name || "",
    context_window: String(m.context_window),
    max_output_tokens: m.max_output_tokens ? String(m.max_output_tokens) : "",
    input_modalities: m.input_modalities && m.input_modalities.length > 0 ? [...m.input_modalities] : ["text"],
    reasoning_text: formatReasoningEfforts(m.reasoning_efforts),
    enabled: m.enabled,
  };
}

function blankDraft(key: number): DraftModel {
  return {
    key,
    id: "",
    display_name: "",
    context_window: "128000",
    max_output_tokens: "",
    input_modalities: ["text"],
    reasoning_text: "",
    enabled: true,
  };
}

function candidateRows(testResult: TestResult | null): DiscoveredModel[] {
  if (!testResult || !testResult.ok) return [];
  if (testResult.candidates && testResult.candidates.length > 0) return testResult.candidates;
  const meta = testResult.meta || {};
  return testResult.models.map((mid) => {
    const m = meta[mid] || {};
    return {
      id: mid,
      name: mid,
      context_window: m.context_window,
      max_output_tokens: m.max_output_tokens,
      input_modalities: m.input_modalities,
    };
  });
}

function ProviderForm({
  provider,
  catalog,
  revision,
  onCancel,
  onSaved,
  onToast,
}: {
  provider: ProviderConfig | null;
  catalog: ModelCatalog | null;
  revision?: number;
  onCancel: () => void;
  onSaved: (settings: ModelSettings) => void;
  onToast: (message: string) => void;
}) {
  const [id, setId] = useState(provider ? provider.id : "");
  const [name, setName] = useState(provider ? provider.name : "");
  const [protocol, setProtocol] = useState<string>(provider ? provider.protocol : "openai-completions");
  const [baseUrl, setBaseUrl] = useState(provider ? provider.base_url : "");
  const [apiKey, setApiKey] = useState("");
  const [apiKeyEnv, setApiKeyEnv] = useState(provider && provider.api_key_env_explicit ? (provider.api_key_env || "") : "");
  const [showKey, setShowKey] = useState(false);
  const [replaceKey, setReplaceKey] = useState(false);
  const [clearKey, setClearKey] = useState(false);
  const [defaultContext, setDefaultContext] = useState("128000");
  const [presetId, setPresetId] = useState("");
  const [retry, setRetry] = useState<RetryPolicy>(() => provider?.retry_policy || catalog?.retry_policy_default || FALLBACK_RETRY);
  const [retryCodesText, setRetryCodesText] = useState((provider?.retry_policy || catalog?.retry_policy_default || FALLBACK_RETRY).retry_codes.join(", "));
  const keyRef = useRef(1);
  const [models, setModels] = useState<DraftModel[]>(() => {
    if (provider && provider.models.length > 0) {
      return provider.models.map((m) => ({ ...draftFromModel(m), key: keyRef.current++ }));
    }
    return [blankDraft(keyRef.current++)];
  });
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [picked, setPicked] = useState<Record<string, boolean>>({});
  const [candidateQuery, setCandidateQuery] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const protocols = catalog && catalog.protocols.length > 0 ? catalog.protocols : FALLBACK_PROTOCOLS;
  const presets = catalog ? catalog.providers : [];
  const savedStoredKey = !!provider && provider.key_source === "storage" && provider.has_key;
  const envSource = provider && ["env", "project_env", "home_env"].includes(provider.key_source || "");
  const effectiveEnv = apiKeyEnv.trim() || nextDefaultApiKeyEnv(id.trim() || provider?.id || "provider");
  const cs = candidateRows(testResult);
  const metaMap = testResult?.meta || {};
  const candidateMap: Record<string, DiscoveredModel> = {};
  for (const c of cs) candidateMap[c.id] = c;
  const allIds = cs.length > 0 ? cs.map((c) => c.id) : (testResult?.ok ? testResult.models : []);
  const missingModelIds = testResult && testResult.ok
    ? allIds.filter((mid) => !models.some((m) => m.id.trim() === mid))
    : [];

  const updateModel = (idx: number, patch: Partial<DraftModel>) => {
    setModels((prev) => prev.map((m, i) => (i === idx ? { ...m, ...patch } : m)));
  };
  const removeModel = (idx: number) => {
    setModels((prev) => prev.filter((_, i) => i !== idx));
  };
  const moveModel = (idx: number, delta: number) => {
    setModels((prev) => {
      const target = idx + delta;
      if (target < 0 || target >= prev.length) return prev;
      const copy = [...prev];
      const [item] = copy.splice(idx, 1);
      copy.splice(target, 0, item);
      return copy;
    });
  };
  const addRow = () => {
    setModels((prev) => [...prev, blankDraft(keyRef.current++)]);
  };
  const toggleModality = (idx: number, mode: string) => {
    setModels((prev) => prev.map((m, i) => {
      if (i !== idx) return m;
      const has = m.input_modalities.indexOf(mode) >= 0;
      const next = has ? m.input_modalities.filter((x) => x !== mode) : [...m.input_modalities, mode];
      return { ...m, input_modalities: next.length > 0 ? next : ["text"] };
    }));
  };
  const draftFromCandidate = (mid: string, cand?: DiscoveredModel, meta?: { context_window?: number; max_output_tokens?: number; input_modalities?: string[] }): DraftModel => {
    const ctx = cand?.context_window || (meta && meta.context_window) || (defaultContext.trim() || "128000");
    const out = cand?.max_output_tokens || (meta && meta.max_output_tokens);
    const modalities = cand?.input_modalities || (meta && meta.input_modalities) || ["text"];
    return {
      key: keyRef.current++,
      id: mid,
      display_name: cand && cand.name && cand.name !== mid ? cand.name : mid,
      context_window: String(ctx),
      max_output_tokens: out && out > 0 ? String(out) : "",
      input_modalities: modalities.length > 0 ? [...modalities] : ["text"],
      reasoning_text: "",
      enabled: true,
    };
  };
  const addCandidate = (mid: string, cand?: DiscoveredModel, meta?: { context_window?: number; max_output_tokens?: number; input_modalities?: string[] }) => {
    if (!mid) return;
    setModels((prev) => {
      if (prev.some((m) => m.id.trim() === mid)) return prev;
      const fresh = draftFromCandidate(mid, cand, meta);
      const emptyIdx = prev.findIndex((m) => !m.id.trim());
      if (emptyIdx >= 0) {
        const copy = [...prev];
        copy[emptyIdx] = fresh;
        return copy;
      }
      return [...prev, fresh];
    });
  };
  const addAllModels = () => {
    if (!testResult || !testResult.ok) return;
    let count = 0;
    setModels((prev) => {
      const next = [...prev];
      for (const mid of allIds) {
        if (next.some((m) => m.id.trim() === mid)) continue;
        const fresh = draftFromCandidate(mid, candidateMap[mid], metaMap[mid]);
        const emptyIdx = next.findIndex((m) => !m.id.trim());
        if (emptyIdx >= 0) next[emptyIdx] = fresh;
        else next.push(fresh);
        count += 1;
      }
      return next;
    });
    onToast("已添加 " + missingModelIds.length + " 个模型，检查后点「保存服务商」生效");
  };
  const applyPicked = () => {
    if (cs.length === 0) return;
    const selected = cs.filter((c) => picked[c.id]);
    setModels((prev) => {
      const candidateIds = new Set(cs.map((c) => c.id));
      const kept = prev.filter((m) => {
        const mid = m.id.trim();
        if (!mid) return false;
        if (candidateIds.has(mid)) return !!picked[mid];
        return true;
      });
      const existingIds = new Set(kept.map((m) => m.id.trim()));
      const next = [...kept];
      for (const cand of cs) {
        if (!picked[cand.id] || existingIds.has(cand.id)) continue;
        next.push(draftFromCandidate(cand.id, cand, metaMap[cand.id]));
      }
      return next.length > 0 ? next : [blankDraft(keyRef.current++)];
    });
    onToast("已更新模型列表（已选 " + selected.length + " 个），检查后点「保存服务商」生效");
  };

  const runTest = async () => {
    setTesting(true);
    setTestResult(null);
    setCandidateQuery("");
    try {
      const body: { provider_id?: string; base_url?: string; protocol?: string; api_key?: string; api_key_env?: string; timeout?: number } = {
        base_url: baseUrl.trim(),
        protocol,
        timeout: 10,
      };
      if (provider) body.provider_id = provider.id;
      if (apiKey.trim()) body.api_key = apiKey.trim();
      if (apiKeyEnv.trim()) body.api_key_env = apiKeyEnv.trim();
      const res = await api.discoverModels(body);
      setTestResult(res);
      const rows = candidateRows(res);
      const existingIds = new Set(models.map((m) => m.id.trim()).filter(Boolean));
      const nextPicked: Record<string, boolean> = {};
      for (const c of rows) nextPicked[c.id] = existingIds.size === 0 || existingIds.has(c.id);
      setPicked(nextPicked);
      if (res.ok) onToast("连接成功" + (res.models.length > 0 ? "，返回 " + res.models.length + " 个模型" : ""));
      else onToast("连接失败：" + (res.error || "HTTP " + res.status));
    } catch (e) {
      const res: TestResult = { ok: false, status: 0, models: [], candidates: [], error: errText(e) };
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
    const validRows = models.filter((m) => m.id.trim());
    if (validRows.length === 0) {
      setError("至少填一个模型 ID。");
      return;
    }
    const seen = new Set<string>();
    for (const m of validRows) {
      const mid = m.id.trim();
      if (seen.has(mid)) {
        setError("模型 ID 重复：" + mid);
        return;
      }
      seen.add(mid);
    }
    const cleanModels = validRows.map((m) => ({
      id: m.id.trim(),
      display_name: m.display_name.trim() || m.id.trim(),
      context_window: Number(m.context_window),
      max_output_tokens: m.max_output_tokens.trim() ? Number(m.max_output_tokens) : null,
      input_modalities: m.input_modalities.length > 0 ? m.input_modalities : ["text"],
      reasoning_efforts: parseReasoningEfforts(m.reasoning_text),
      enabled: m.enabled,
    }));
    if (cleanModels.some((m) => !Number.isFinite(m.context_window) || m.context_window <= 0)) {
      setError("上下文窗口必须是正整数。");
      return;
    }
    if (cleanModels.some((m) => m.max_output_tokens !== null && (!Number.isFinite(m.max_output_tokens) || m.max_output_tokens <= 0))) {
      setError("最大输出必须是正整数，或留空。");
      return;
    }
    const retryPolicy: RetryPolicy = {
      mode: retry.mode === "always" ? "always" : "normal",
      max_retries: Number(retry.max_retries),
      retry_codes: retryCodesText.split(/[,\s]+/).map((x) => x.trim().toUpperCase()).filter(Boolean),
      initial_delay_ms: Number(retry.initial_delay_ms),
      max_delay_ms: Number(retry.max_delay_ms),
      jitter_ratio: Number(retry.jitter_ratio),
    };
    if (!Number.isFinite(retryPolicy.max_retries) || retryPolicy.max_retries < 0 || retryPolicy.max_retries > 100) {
      setError("重试次数必须是 0–100 的整数。");
      return;
    }
    if (!Number.isFinite(retryPolicy.initial_delay_ms) || !Number.isFinite(retryPolicy.max_delay_ms) || retryPolicy.max_delay_ms < retryPolicy.initial_delay_ms) {
      setError("退避上限必须不小于初始延迟。");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const body: Record<string, unknown> = {
        name: cleanName,
        protocol,
        base_url: baseUrl.trim(),
        models: cleanModels,
        retry_policy: retryPolicy,
      };
      if (apiKey.trim()) body.api_key = apiKey.trim();
      if (clearKey) body.clear_api_key = true;
      if (apiKeyEnv.trim()) body.api_key_env = apiKeyEnv.trim();
      if (revision !== undefined) body.revision = revision;
      const res = await api.saveProvider(cleanId, body);
      onSaved(res);
      onToast("已保存服务商「" + cleanName + "」");
      onCancel();
    } catch (e) {
      setError(errText(e));
    } finally {
      setSaving(false);
    }
  };

  const filteredCandidates = cs.filter((c) => {
    const q = candidateQuery.trim().toLowerCase();
    if (!q) return true;
    return (c.id + " " + (c.name || "")).toLowerCase().indexOf(q) >= 0;
  });
  const pickedCount = cs.filter((c) => picked[c.id]).length;

  return (
    <div className="providerform">
      <div className="formhead">
        <span className="formtitle">{provider ? "编辑服务商 · " + provider.name : "添加服务商"}</span>
        <span className="tiny">{provider ? "Provider ID 永久不可变；显示名/协议/地址/密钥可改" : "一个服务商对应一种协议；可从内置目录选或自定义"}</span>
      </div>
      {!provider && presets.length > 0 ? (
        <div className="form-grid">
          <div className="field">
            <label htmlFor="prov-preset">内置服务商目录（可选）</label>
            <select
              id="prov-preset"
              className="input"
              value={presetId}
              onChange={(e) => {
                const pid = e.target.value;
                setPresetId(pid);
                const preset = presets.find((p) => p.id === pid);
                if (!preset) return;
                setId(preset.id);
                setName(preset.name);
                setProtocol(preset.protocol);
                setBaseUrl(preset.base_url);
                setApiKeyEnv(preset.api_key_env);
              }}
            >
              <option value="">自定义（手动填写）</option>
              {presets.map((p) => <option key={p.id} value={p.id}>{p.name}（{p.id} · {p.protocol}）</option>)}
            </select>
            <div className="hint">选择后自动填入端点、协议与环境变量引用，仍可修改。</div>
          </div>
        </div>
      ) : null}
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
          <label htmlFor="prov-protocol">API 协议</label>
          <select id="prov-protocol" className="input" value={protocol} onChange={(e) => setProtocol(e.target.value)}>
            {protocols.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
          </select>
          <div className="hint">{protocols.find((p) => p.id === protocol)?.description || ""}</div>
        </div>
      </div>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="prov-key-env">凭据引用（环境变量名）</label>
          <input
            id="prov-key-env"
            className="input mono"
            value={apiKeyEnv}
            onChange={(e) => setApiKeyEnv(e.target.value)}
            placeholder={nextDefaultApiKeyEnv(id.trim() || provider?.id || "provider")}
          />
          <div className="hint">
            配置里只保存这个引用，不保存明文密钥；留空时使用 {effectiveEnv}。解析优先级：已保存密钥 &gt; 环境变量 &gt; 项目 .env &gt; 主目录 .env。
          </div>
        </div>
        <div className="field">
          <label htmlFor="prov-key">API Key</label>
          {savedStoredKey && !replaceKey && !clearKey ? (
            <div className="savedkey">
              <span className="mono">Key 已保存：{provider?.api_key_hint || "••••"}</span>
              <button className="linkbtn" type="button" onClick={() => { setReplaceKey(true); setApiKey(""); }}>更换 API 密钥</button>
              <button className="linkbtn danger" type="button" onClick={() => { setClearKey(true); setApiKey(""); }}>清除 API 密钥</button>
            </div>
          ) : (
            <>
              <div className="apikeyrow">
                <input
                  id="prov-key"
                  className="input mono"
                  type={showKey ? "text" : "password"}
                  autoComplete="new-password"
                  value={apiKey}
                  onChange={(e) => { setApiKey(e.target.value); setShowKey(false); }}
                  onBlur={() => setShowKey(false)}
                  placeholder={clearKey ? "保存后清除已保存密钥，回退到环境变量" : envSource ? "已检测到环境变量 " + (provider?.api_key_env || effectiveEnv) + "，留空保持" : "输入 API Key（只保存在本机后端）"}
                  disabled={clearKey}
                />
                {!clearKey && apiKey ? (
                  <button className="iconbtn eye" type="button" aria-label={showKey ? "隐藏密钥" : "显示密钥"} title={showKey ? "隐藏密钥" : "显示密钥"} onClick={() => setShowKey((v) => !v)}>
                    <Icon name={showKey ? "x" : "key"} size={14} />
                  </button>
                ) : null}
              </div>
              {clearKey ? (
                <div className="clearkey-note">
                  保存后将清除已保存密钥，回退到环境变量 {effectiveEnv}（若已配置）。
                  <button className="linkbtn" type="button" onClick={() => { setClearKey(false); setReplaceKey(false); }}>撤销清除</button>
                </div>
              ) : null}
              {savedStoredKey && replaceKey && !clearKey ? (
                <div className="hint"><button className="linkbtn" type="button" onClick={() => { setReplaceKey(false); setApiKey(""); setShowKey(false); }}>取消更换（保留原密钥）</button></div>
              ) : null}
              {envSource && !clearKey && !replaceKey ? (
                <div className="keyhint ok"><Icon name="check" size={12} />已检测到环境变量凭证：{provider?.api_key_env || effectiveEnv}</div>
              ) : null}
            </>
          )}
          <div className="hint">Key 不会回传界面明文，也不会写进岗位卡；显示/更换只对本次草稿生效。</div>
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
          <span className="tiny">获取模型时使用；服务商返回了上下文信息则优先用返回值。</span>
        </div>
        <div className="mrows">
          {models.map((m, idx) => (
            <div key={m.key} className="mrowblock">
              <div className="mrowedit">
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
              <div className="mrowmeta">
                <span className="tiny">输入类型</span>
                <label className="check tiny">
                  <input type="checkbox" checked={m.input_modalities.indexOf("text") >= 0} onChange={() => toggleModality(idx, "text")} />文本
                </label>
                <label className="check tiny">
                  <input type="checkbox" checked={m.input_modalities.indexOf("image") >= 0} onChange={() => toggleModality(idx, "image")} />图片
                </label>
                <input
                  className="input tiny-input mono"
                  aria-label="推理等级"
                  placeholder="推理等级（如 low=low, high=high, off=）"
                  value={m.reasoning_text}
                  onChange={(e) => updateModel(idx, { reasoning_text: e.target.value })}
                />
                <span className="mroworder">
                  <button className="iconbtn" type="button" aria-label="上移模型" title="上移" disabled={idx === 0} onClick={() => moveModel(idx, -1)}>↑</button>
                  <button className="iconbtn" type="button" aria-label="下移模型" title="下移" disabled={idx === models.length - 1} onClick={() => moveModel(idx, 1)}>↓</button>
                </span>
              </div>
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
      <details className="advbox">
        <summary>高级设置 · 重试策略</summary>
        <div className="form-grid three" style={{ marginTop: 10 }}>
          <div className="field">
            <label htmlFor="retry-mode">重试模式</label>
            <select id="retry-mode" className="input" value={retry.mode} onChange={(e) => setRetry((r) => ({ ...r, mode: e.target.value === "always" ? "always" : "normal" }))}>
              <option value="normal">normal（有界重试指定错误码）</option>
              <option value="always">always（持续重试直到成功/取消）</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="retry-max">最大重试次数（normal）</label>
            <input id="retry-max" className="input" type="number" min={0} max={100} value={retry.max_retries} onChange={(e) => setRetry((r) => ({ ...r, max_retries: Number(e.target.value) }))} />
          </div>
          <div className="field">
            <label htmlFor="retry-jitter">抖动比例（0–1）</label>
            <input id="retry-jitter" className="input" type="number" min={0} max={1} step={0.05} value={retry.jitter_ratio} onChange={(e) => setRetry((r) => ({ ...r, jitter_ratio: Number(e.target.value) }))} />
          </div>
          <div className="field">
            <label htmlFor="retry-initial">初始退避（ms）</label>
            <input id="retry-initial" className="input" type="number" min={0} value={retry.initial_delay_ms} onChange={(e) => setRetry((r) => ({ ...r, initial_delay_ms: Number(e.target.value) }))} />
          </div>
          <div className="field">
            <label htmlFor="retry-max-delay">退避上限（ms）</label>
            <input id="retry-max-delay" className="input" type="number" min={0} value={retry.max_delay_ms} onChange={(e) => setRetry((r) => ({ ...r, max_delay_ms: Number(e.target.value) }))} />
          </div>
          <div className="field">
            <label htmlFor="retry-codes">计入重试的错误码（逗号分隔）</label>
            <input id="retry-codes" className="input mono" value={retryCodesText} onChange={(e) => setRetryCodesText(e.target.value)} />
          </div>
        </div>
      </details>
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
            <>
              <div className="testchips">
                {testResult.models.slice(0, 24).map((mid) => (
                  <button
                    key={mid}
                    className="testchip"
                    type="button"
                    onClick={() => addCandidate(mid, candidateMap[mid], metaMap[mid])}
                    title="点击添加到模型列表"
                  >
                    <Icon name="plus" size={10} /><span className="mono">{mid}</span>
                  </button>
                ))}
              </div>
              <div className="bulkadd">
                <button className="btn primary sm" type="button" onClick={addAllModels} disabled={missingModelIds.length === 0}>
                  <Icon name="plus" size={12} />
                  {missingModelIds.length > 0 ? "一键添加全部（" + missingModelIds.length + " 个）" : "全部模型已在列表中"}
                </button>
                <span className="tiny">点单个模型名可单独添加；上下文窗口默认用上方批量值，服务商返回了上下文信息则优先用返回值（含图片/推理等级元数据）。</span>
              </div>
              {cs.length > 0 ? (
                <div className="probe-picker">
                  <div className="probe-head">
                    <input
                      className="input"
                      placeholder="搜索可用模型…"
                      aria-label="搜索可用模型"
                      value={candidateQuery}
                      onChange={(e) => setCandidateQuery(e.target.value)}
                    />
                    <button className="btn ghost sm" type="button" onClick={applyPicked} disabled={cs.length === 0}>
                      更新列表（已选 {pickedCount} 个）
                    </button>
                  </div>
                  <div className="probe-list">
                    {filteredCandidates.map((c) => (
                      <label key={c.id} className={"probe-row" + (picked[c.id] ? " on" : "")}>
                        <input
                          type="checkbox"
                          checked={!!picked[c.id]}
                          onChange={(e) => setPicked((prev) => ({ ...prev, [c.id]: e.target.checked }))}
                        />
                        <span className="mono">{c.id}</span>
                        {c.name && c.name !== c.id ? <span className="tiny">{c.name}</span> : null}
                        {c.context_window ? <span className="tiny">{fmtContext(c.context_window)}</span> : null}
                        {c.input_modalities && c.input_modalities.indexOf("image") >= 0 ? <span className="tiny">图片</span> : null}
                      </label>
                    ))}
                    {filteredCandidates.length === 0 ? <div className="tiny">没有匹配的模型。</div> : null}
                  </div>
                  <div className="tiny">列表中已有的模型默认勾选；取消勾选会移除该模型；端点未列出的已有模型保持不变。未保存前不会写盘。</div>
                </div>
              ) : null}
            </>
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
  catalog,
  onClose,
  onChange,
  onToast,
}: {
  settings: ModelSettings | null;
  demo: boolean;
  catalog: ModelCatalog | null;
  onClose: () => void;
  onChange: (settings: ModelSettings) => void;
  onToast: (message: string) => void;
}) {
  const [editing, setEditing] = useState<{ provider: ProviderConfig | null } | null>(null);
  const [testMap, setTestMap] = useState<Record<string, TestResult | "loading">>({});
  const [docInfo, setDocInfo] = useState<{ models_file: string; credentials_file: string; open_supported: boolean } | null>(null);

  useEffect(() => {
    api.settingsDocument().then(setDocInfo).catch(() => { /* ignore */ });
  }, []);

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

  const items = allModelItems(settings);
  const defaultVal = defaultModelSelectValue(settings, items);
  const tasks = catalog && catalog.auxiliary_tasks.length > 0
    ? catalog.auxiliary_tasks
    : [{ id: "compaction", label: "压缩摘要", description: "群聊/实例记忆压缩使用的模型。" }, { id: "session-title", label: "标题生成", description: "为群或会话生成简短标题时使用。" }];

  const changeDefault = async (value: string) => {
    try {
      const res = await api.setDefaultModel(value || null, settings.revision);
      onChange(res);
      onToast(value ? "默认模型已设为 " + value : "已清除默认模型");
    } catch (e) {
      onToast("保存失败：" + errText(e));
    }
  };

  const testProvider = async (p: ProviderConfig) => {
    setTestMap((prev) => ({ ...prev, [p.id]: "loading" }));
    try {
      const res = await api.discoverModels({ provider_id: p.id, base_url: p.base_url, protocol: p.protocol });
      setTestMap((prev) => ({ ...prev, [p.id]: res }));
      onToast(res.ok ? "「" + p.name + "」连接成功" : "「" + p.name + "」连接失败：" + (res.error || "HTTP " + res.status));
    } catch (e) {
      const res: TestResult = { ok: false, status: 0, models: [], candidates: [], error: errText(e) };
      setTestMap((prev) => ({ ...prev, [p.id]: res }));
      onToast("测试失败：" + errText(e));
    }
  };

  const addAllMissing = async (p: ProviderConfig, t: TestResult) => {
    const existing = new Set(p.models.map((m) => m.id));
    const cs = candidateRows(t);
    const metaMap = t.meta || {};
    const missingIds = (cs.length > 0 ? cs.map((c) => c.id) : t.models).filter((mid) => !existing.has(mid));
    if (missingIds.length === 0) {
      onToast("这些模型已经全部在服务商里了");
      return;
    }
    const candMap: Record<string, DiscoveredModel> = {};
    for (const c of cs) candMap[c.id] = c;
    const added: ModelInfo[] = missingIds.map((mid) => {
      const cand = candMap[mid];
      const meta = metaMap[mid] || {};
      const ctx = (cand && cand.context_window) || meta.context_window || 128000;
      const out = (cand && cand.max_output_tokens) || meta.max_output_tokens || null;
      const modalities = (cand && cand.input_modalities) || meta.input_modalities || ["text"];
      return {
        id: mid,
        display_name: cand && cand.name && cand.name !== mid ? cand.name : mid,
        context_window: ctx,
        max_output_tokens: out,
        input_modalities: modalities.length > 0 ? modalities : ["text"],
        reasoning_efforts: {},
        enabled: true,
      };
    });
    try {
      const body: Record<string, unknown> = {
        name: p.name,
        protocol: p.protocol,
        base_url: p.base_url,
        retry_policy: p.retry_policy,
        models: [
          ...p.models.map((m) => ({
            id: m.id,
            display_name: m.display_name || m.id,
            context_window: m.context_window,
            max_output_tokens: m.max_output_tokens,
            input_modalities: m.input_modalities && m.input_modalities.length > 0 ? m.input_modalities : ["text"],
            reasoning_efforts: m.reasoning_efforts || {},
            enabled: m.enabled,
          })),
          ...added,
        ],
      };
      if (p.api_key_env_explicit && p.api_key_env) body.api_key_env = p.api_key_env;
      if (settings.revision !== undefined) body.revision = settings.revision;
      const res = await api.saveProvider(p.id, body);
      onChange(res);
      onToast("已添加 " + added.length + " 个模型到「" + p.name + "」");
    } catch (e) {
      onToast("添加失败：" + errText(e));
    }
  };

  const removeProvider = async (p: ProviderConfig) => {
    if (!window.confirm("删除服务商「" + p.name + "」？它的本地 API Key 也会一并移除。")) return;
    try {
      const res = await api.deleteProvider(p.id, settings.revision);
      onChange(res);
      onToast("已删除服务商「" + p.name + "」");
    } catch (e) {
      onToast("删除失败：" + errText(e));
    }
  };

  const openDoc = async () => {
    try {
      await api.openSettingsDocument();
      onToast("已打开模型配置文件");
    } catch (e) {
      onToast("打开失败：" + errText(e));
    }
  };

  const changeAuxiliary = async (taskId: string, value: string, effort?: string | null) => {
    const body: { model: string; provider?: string | null; reasoning_effort?: string | null; revision?: number } = {
      model: value,
      provider: null,
      reasoning_effort: effort === undefined ? null : effort,
    };
    if (value.indexOf("::") >= 0) {
      const parts = value.split("::");
      body.provider = parts[0];
      body.model = parts.slice(1).join("::");
    }
    if (settings.revision !== undefined) body.revision = settings.revision;
    try {
      const res = await api.setAuxiliary(taskId, body);
      onChange(res);
      onToast("辅助模型已更新");
    } catch (e) {
      onToast("保存失败：" + errText(e));
    }
  };

  const openDocUnavailable = docInfo && !docInfo.open_supported;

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
              value={defaultVal}
              onChange={(e) => changeDefault(e.target.value)}
            >
              <option value="">未设置</option>
              {settings.providers.flatMap((p) => p.models.filter((m) => m.enabled).map((m) => {
                const value = modelSelectValue(p.id, m.id, items);
                return (
                  <option key={p.id + "/" + m.id} value={value}>
                    {m.id}（{p.name}{m.display_name && m.display_name !== m.id ? " · " + m.display_name : ""}）
                  </option>
                );
              }))}
              {defaultVal && defaultVal !== "" && !settings.providers.some((p) => p.models.some((m) => m.enabled && modelSelectValue(p.id, m.id, items) === defaultVal)) ? (
                <option value={defaultVal}>{defaultVal}（当前不可用）</option>
              ) : null}
            </select>
          </div>
          <span className={"cstatus " + (settings.configured ? "approved" : "pending")}>
            {settings.configured ? "已就绪" : "未就绪"}
          </span>
        </div>
        <div className="docrow">
          <span className="tiny mono" title={docInfo ? docInfo.models_file : ""}>配置文件：{docInfo ? docInfo.models_file : "models.yaml"}</span>
          <button className="linkbtn" type="button" onClick={openDoc} disabled={!!openDocUnavailable} title={openDocUnavailable ? "当前环境不支持自动打开，可手动编辑上面的文件" : "在本机文本编辑器打开配置文件"}>
            打开配置文件
          </button>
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
            const cs = t && t !== "loading" && t.ok ? candidateRows(t) : [];
            const modelIds = cs.length > 0 ? cs.map((c) => c.id) : (t && t !== "loading" && t.ok ? t.models : []);
            const willAdd = modelIds.filter((mid) => !p.models.some((m) => m.id === mid)).length;
            const keyLabel = !p.has_key
              ? "未配置 API Key"
              : p.key_source === "storage"
                ? "Key 已保存：" + (p.api_key_hint || "••••")
                : "Key 来自环境变量：" + (p.api_key_env || "");
            return (
              <div key={p.id} className="provcard">
                <div className="provhead">
                  <div>
                    <div className="provname">
                      {p.name}<span className="mono tiny"> {p.id}</span>
                      <span className="protochip">{providerProtocolLabel(p, catalog)}</span>
                    </div>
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
                  <span className={"keysrc " + (p.has_key ? (p.key_source === "storage" ? "storage" : "env") : "none")}>{keyLabel}</span>
                  {p.key_source !== "storage" && p.api_key_env ? <span className="tiny">（{p.api_key_env}）</span> : null}
                </div>
                <div className="provmodels">
                  {p.models.length === 0 ? (
                    <span className="tiny">还没有登记模型</span>
                  ) : (
                    p.models.map((m: ModelInfo) => (
                      <span key={m.id} className={"modelchip" + (m.enabled ? "" : " off")} title={m.display_name || m.id}>
                        <span className="mono">{m.id}</span>
                        <span className="ctx">{fmtContext(m.context_window)}</span>
                        {m.input_modalities && m.input_modalities.indexOf("image") >= 0 ? <span className="ctx">图片</span> : null}
                        {m.reasoning_efforts && Object.keys(m.reasoning_efforts).length > 0 ? <span className="ctx">推理 {Object.keys(m.reasoning_efforts).length}</span> : null}
                        {!m.enabled ? <span className="ctx">停用</span> : null}
                        {settings.default_model === m.id || defaultVal === p.id + "::" + m.id ? <span className="def">默认</span> : null}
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
                        <span className="tiny">直接保存到服务商（已存在的模型不重复加；返回带上下文/图片信息时优先采用，否则默认 128000，可点编辑改）。</span>
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>

        <div className="auxsec">
          <div className="provhead-row">
            <span className="ih-l">辅助模型（后台任务）</span>
            <span className="tiny">默认 automatic 优先选择轻量模型（flash/mini/lite/haiku/small），否则回退主模型</span>
          </div>
          <div className="auxlist">
            {tasks.map((task) => {
              const pref = settings.auxiliary ? settings.auxiliary[task.id] : undefined;
              const rawModel = pref ? pref.model : "automatic";
              const isSpecial = rawModel === "automatic" || rawModel === "primary" || rawModel === "auxiliary";
              const currentRef = pref && pref.provider && !isSpecial ? pref.provider + "::" + pref.model : rawModel;
              const item = findModelItem(items, currentRef);
              const effortKeys = item ? Object.keys(item.reasoningEfforts) : [];
              const knownValue = isSpecial || items.some((m) => m.ref === currentRef);
              const effortValue = pref && pref.reasoning_effort ? pref.reasoning_effort : "";
              return (
                <div key={task.id} className="auxrow">
                  <div className="auxlabel">
                    <span>{task.label}</span>
                    <span className="tiny mono">{task.id}</span>
                    {task.description ? <span className="tiny">{task.description}</span> : null}
                  </div>
                  <div className="auxcontrols">
                    <select
                      className="input"
                      aria-label={task.label + "模型"}
                      value={currentRef || "automatic"}
                      onChange={(e) => changeAuxiliary(task.id, e.target.value, null)}
                    >
                      <option value="automatic">automatic（自动选择轻量模型/回退主模型）</option>
                      <option value="primary">primary（跟随主模型）</option>
                      {settings.providers.map((p) => (
                        <optgroup key={p.id} label={p.name}>
                          {items.filter((m) => m.providerId === p.id).map((m) => (
                            <option key={m.ref} value={m.ref}>{m.displayName}（{m.id}）</option>
                          ))}
                        </optgroup>
                      ))}
                      {!knownValue ? <option value={currentRef}>{currentRef}（当前不可用）</option> : null}
                    </select>
                    {effortKeys.length > 0 ? (
                      <select
                        className="input aux-effort"
                        aria-label={task.label + "推理等级"}
                        value={effortValue}
                        onChange={(e) => changeAuxiliary(task.id, currentRef || "automatic", e.target.value || null)}
                      >
                        <option value="">默认等级</option>
                        {effortKeys.map((k) => <option key={k} value={k}>{k}</option>)}
                      </select>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {editing ? (
          <ProviderForm
            key={editing.provider ? editing.provider.id : "new"}
            provider={editing.provider}
            catalog={catalog}
            revision={settings.revision}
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
