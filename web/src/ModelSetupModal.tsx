import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { errText } from "./format";
import { Icon } from "./icons";
import { parseReasoningEfforts } from "./models";
import { fmtCtx } from "./supervisorLabels";
import type {
  DiscoveredModel,
  ModelCatalog,
  ModelInfo,
  ModelSettings,
  ProviderConfig,
  RetryPolicy,
  TestResult,
} from "./types";

const FALLBACK_PROTOCOL_LABEL: Record<string, string> = {
  "openai-completions": "OpenAI 兼容（Chat Completions）",
  "openai-responses": "OpenAI Responses",
  "anthropic-messages": "Anthropic Messages",
  "google-generative-ai": "Gemini API",
};

const FALLBACK_RETRY: RetryPolicy = {
  mode: "normal",
  max_retries: 5,
  retry_codes: ["EMPTY_RESPONSE", "INVALID_TOOL_ARGUMENTS", "RATE_LIMIT", "SERVER", "TIMEOUT", "TRANSPORT"],
  initial_delay_ms: 500,
  max_delay_ms: 10000,
  jitter_ratio: 0.1,
};

interface DraftModel {
  key: number;
  id: string;
  display_name: string;
  context_window: number;
  max_output_tokens: number | null;
  input_modalities: string[];
  reasoning_efforts: Record<string, string>;
  reasoning_text: string;
  enabled: boolean;
}

function formatReasoningEfforts(map: Record<string, string> | undefined): string {
  const entries = Object.entries(map || {});
  if (entries.length === 0) return "";
  return entries.map(([level, value]) => level + "=" + value).join(", ");
}

function candidateRows(res: TestResult | null): DiscoveredModel[] {
  if (!res || !res.ok) return [];
  const meta = res.meta || {};
  if (res.candidates && res.candidates.length > 0) {
    return res.candidates.map((c) => {
      const m = meta[c.id] || {};
      return {
        ...c,
        context_window: c.context_window || m.context_window,
        max_output_tokens: c.max_output_tokens || m.max_output_tokens,
        input_modalities: c.input_modalities || m.input_modalities,
      };
    });
  }
  return (res.models || []).map((id) => ({
    id,
    context_window: meta[id]?.context_window,
    max_output_tokens: meta[id]?.max_output_tokens,
    input_modalities: meta[id]?.input_modalities,
  }));
}

function slugify(text: string): string {
  const slug = text
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40);
  return slug || "custom";
}

function protocolLabel(catalog: ModelCatalog | null, protocol: string): string {
  const found = catalog?.protocols.find((p) => p.id === protocol);
  return found ? found.label : FALLBACK_PROTOCOL_LABEL[protocol] || protocol;
}

function currentDefaultValue(settings: ModelSettings): string {
  const raw = settings.default_model || "";
  if (!raw) return "";
  if (raw.includes("::")) return raw;
  const matches: string[] = [];
  for (const p of settings.providers) {
    for (const m of p.models) {
      if (m.enabled && m.id === raw) matches.push(p.id + "::" + m.id);
    }
  }
  if (matches.length === 1) return matches[0];
  if (settings.default_provider) return settings.default_provider + "::" + raw;
  return raw;
}

function ProviderCard({
  provider,
  catalog,
  settings,
  demo,
  deleting,
  busy,
  onEdit,
  onDelete,
}: {
  provider: ProviderConfig;
  catalog: ModelCatalog | null;
  settings: ModelSettings;
  demo: boolean;
  deleting: boolean;
  busy: boolean;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const keyText =
    provider.key_source === "storage" && provider.has_key
      ? "Key 已保存：" + (provider.api_key_hint || "••••")
      : provider.key_source && ["env", "project_env", "home_env"].includes(provider.key_source)
        ? "使用环境变量" + (provider.api_key_env ? " " + provider.api_key_env : "")
        : provider.has_key
          ? "Key 已配置"
          : "未填 Key";
  const enabledModels = provider.models.filter((m) => m.enabled);
  const defaultHere =
    settings.default_model &&
    enabledModels.some((m) => m.id === settings.default_model || provider.id + "::" + m.id === settings.default_model);
  return (
    <div className="sup-provcard">
      <div className="sup-provhead">
        <div className="sup-provtitle">
          <span className="sup-provname">{provider.name}</span>
          <span className="sup-proto">{protocolLabel(catalog, provider.protocol)}</span>
          {defaultHere ? <span className="sup-mini-badge done">默认模型来源</span> : null}
        </div>
        <div className="sup-prov-actions">
          <button className="btn ghost sm" type="button" disabled={demo} onClick={onEdit}>
            编辑 / 重新获取模型
          </button>
          <button
            className={"btn sm " + (deleting ? "danger" : "ghost")}
            type="button"
            disabled={demo || busy}
            onClick={onDelete}
          >
            {deleting ? "确认删除？" : "删除"}
          </button>
        </div>
      </div>
      <div className="sup-provmeta">
        <span className="mono">{provider.base_url || "（未填写 Base URL）"}</span>
        <span className="sup-provkeys">{keyText}</span>
      </div>
      <div className="sup-provmodels">
        {enabledModels.length === 0 ? (
          <span className="tiny">还没有模型</span>
        ) : (
          enabledModels.map((m) => (
            <span className="sup-modelchip" key={m.id}>
              {m.display_name || m.id}
              <em>{fmtCtx(m.context_window)}</em>
              {(m.input_modalities || []).includes("image") ? <i title="支持多模态视觉（图片输入）">视觉</i> : null}
              {Object.keys(m.reasoning_efforts || {}).length > 0 ? <i title="可在 CoCo / worker 设置里调节思考强度">思考强度 {Object.keys(m.reasoning_efforts || {}).length} 档</i> : null}
            </span>
          ))
        )}
      </div>
    </div>
  );
}

function ProviderForm({
  provider,
  settings,
  catalog,
  demo,
  existingIds,
  onSettingsChange,
  onToast,
  onDone,
  onCancel,
}: {
  provider: ProviderConfig | null;
  settings: ModelSettings;
  catalog: ModelCatalog | null;
  demo: boolean;
  existingIds: string[];
  onSettingsChange: (next: ModelSettings) => void;
  onToast: (message: string) => void;
  onDone: () => void;
  onCancel: () => void;
}) {
  const presets = catalog?.providers || [];
  const protocols = catalog?.protocols || [];
  const keyRef = useRef(0);
  const initialPreset = provider ? presets.find((p) => p.id === provider.id) || null : null;
  const [presetId, setPresetId] = useState<string>(provider ? (initialPreset ? initialPreset.id : "custom") : "");
  const [customName, setCustomName] = useState<string>(provider && !initialPreset ? provider.name : "");
  const [protocol, setProtocol] = useState<string>(provider ? provider.protocol : "openai-completions");
  const [baseUrl, setBaseUrl] = useState<string>(provider ? provider.base_url : "");
  const [envRef, setEnvRef] = useState<string>(provider?.api_key_env || "");
  const [apiKey, setApiKey] = useState("");
  const [replaceKey, setReplaceKey] = useState(false);
  const [clearKey, setClearKey] = useState(false);
  const [draft, setDraft] = useState<DraftModel[]>(() =>
    (provider?.models || []).map((m) => ({
      key: keyRef.current++,
      id: m.id,
      display_name: m.display_name || m.id,
      context_window: m.context_window,
      max_output_tokens: m.max_output_tokens,
      input_modalities: m.input_modalities && m.input_modalities.length > 0 ? m.input_modalities : ["text"],
      reasoning_efforts: m.reasoning_efforts || {},
      reasoning_text: formatReasoningEfforts(m.reasoning_efforts || {}),
      enabled: m.enabled,
    })),
  );
  const [editingModelKey, setEditingModelKey] = useState<number | null>(null);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [discoverError, setDiscoverError] = useState("");
  const [picked, setPicked] = useState<Record<string, boolean>>({});
  const [candQuery, setCandQuery] = useState("");
  const [manualOpen, setManualOpen] = useState(false);
  const [manualId, setManualId] = useState("");
  const [manualCtx, setManualCtx] = useState("128000");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const discoverRef = useRef<HTMLDivElement | null>(null);
  const addedRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (testResult && discoverRef.current) {
      discoverRef.current.scrollIntoView({ block: "nearest" });
    }
  }, [testResult]);

  const activePreset = presetId && presetId !== "custom" ? presets.find((p) => p.id === presetId) || null : null;
  const isCustom = !activePreset;
  const editingPresetName = provider && initialPreset ? provider.name : "";
  const providerName = provider
    ? (isCustom ? customName.trim() || provider.name : editingPresetName || provider.name)
    : activePreset
      ? activePreset.name
      : customName.trim();
  const savedStored = Boolean(provider && provider.key_source === "storage" && provider.has_key);

  const choosePreset = (presetIdValue: string) => {
    setPresetId(presetIdValue);
    setFormError("");
    setDiscoverError("");
    setTestResult(null);
    setPicked({});
    setDraft([]);
    setManualOpen(false);
    const preset = presets.find((p) => p.id === presetIdValue);
    if (preset) {
      setProtocol(preset.protocol);
      setBaseUrl(preset.base_url);
      setEnvRef(preset.api_key_env || "");
      setCustomName("");
    } else {
      setProtocol("openai-completions");
      setBaseUrl("");
      setEnvRef("");
    }
  };

  const runDiscover = async () => {
    const url = baseUrl.trim();
    if (!url) {
      setFormError("请先填写接口地址（Base URL）。");
      return;
    }
    if (!/^https?:\/\//i.test(url)) {
      setFormError("接口地址需要以 http:// 或 https:// 开头。");
      return;
    }
    setFormError("");
    setDiscoverError("");
    setTesting(true);
    setTestResult(null);
    setPicked({});
    setCandQuery("");
    try {
      const res = await api.discoverModels({
        provider_id: provider?.id,
        base_url: url,
        protocol,
        api_key: apiKey.trim() || undefined,
        api_key_env: envRef.trim() || undefined,
        timeout: 10,
      });
      setTestResult(res);
      if (res.ok) {
        const rows = candidateRows(res);
        const existing = new Set(draft.map((m) => m.id.trim()));
        const next: Record<string, boolean> = {};
        for (const c of rows) {
          if (!existing.has(c.id)) next[c.id] = true;
        }
        setPicked(next);
        if (rows.length === 0) {
          setDiscoverError("接口没有返回模型列表。可以直接在下面「手动添加模型」。");
        }
      } else {
        setDiscoverError(res.error || "HTTP " + res.status);
      }
    } catch (e) {
      setTestResult(null);
      setDiscoverError(errText(e));
    } finally {
      setTesting(false);
    }
  };

  const rows = useMemo(() => candidateRows(testResult), [testResult]);
  const availableRows = rows.filter((c) => !draft.some((m) => m.id === c.id));
  const query = candQuery.trim().toLowerCase();
  const visibleRows = rows.filter((c) => !query || (c.id + " " + (c.name || "")).toLowerCase().includes(query));
  const selectedRows = availableRows.filter((c) => picked[c.id]);
  const allSelected = availableRows.length > 0 && availableRows.every((c) => picked[c.id]);

  const draftFromCandidate = (c: DiscoveredModel, res: TestResult | null): DraftModel => {
    const meta = res?.meta?.[c.id] || {};
    const ctx = c.context_window || meta.context_window || 128000;
    const out = c.max_output_tokens || meta.max_output_tokens || null;
    const mods = c.input_modalities || meta.input_modalities || ["text"];
    return {
      key: keyRef.current++,
      id: c.id,
      display_name: c.name && c.name !== c.id ? c.name : c.id,
      context_window: ctx,
      max_output_tokens: out,
      input_modalities: mods.length > 0 ? [...mods] : ["text"],
      reasoning_efforts: {},
      reasoning_text: "",
      enabled: true,
    };
  };

  const addSelected = () => {
    const chosen = selectedRows;
    if (chosen.length === 0) return;
    setDraft((prev) => [...prev, ...chosen.map((c) => draftFromCandidate(c, testResult))]);
    onToast("已添加 " + chosen.length + " 个模型，确认后点「保存服务商」");
    setTestResult(null);
    setPicked({});
    setCandQuery("");
    setDiscoverError("");
    setFormError("");
    window.setTimeout(() => addedRef.current?.scrollIntoView({ block: "nearest" }), 40);
  };

  const toggleAll = () => {
    const next: Record<string, boolean> = { ...picked };
    for (const c of availableRows) next[c.id] = !allSelected;
    setPicked(next);
  };

  const removeDraft = (idx: number) => {
    setDraft((prev) => prev.filter((_, i) => i !== idx));
    setEditingModelKey((key) => (key === draft[idx]?.key ? null : key));
  };

  const updateDraft = (idx: number, patch: Partial<DraftModel>) => {
    setDraft((prev) => prev.map((m, i) => (i === idx ? { ...m, ...patch } : m)));
  };

  const toggleVision = (idx: number) => {
    setDraft((prev) =>
      prev.map((m, i) => {
        if (i !== idx) return m;
        const hasImage = m.input_modalities.includes("image");
        return { ...m, input_modalities: hasImage ? ["text"] : ["text", "image"] };
      }),
    );
  };

  const addManual = () => {
    const id = manualId.trim();
    if (!id) {
      setFormError("请输入模型 ID，比如 MiniMax-M4。");
      return;
    }
    if (draft.some((m) => m.id === id)) {
      setFormError("这个模型已经在列表里了：" + id);
      return;
    }
    const ctx = Number(manualCtx);
    if (!Number.isFinite(ctx) || ctx <= 0) {
      setFormError("上下文窗口要填正整数，比如 128000。");
      return;
    }
    setDraft((prev) => [
      ...prev,
      {
        key: keyRef.current++,
        id,
        display_name: id,
        context_window: ctx,
        max_output_tokens: null,
        input_modalities: ["text"],
        reasoning_efforts: {},
        reasoning_text: "",
        enabled: true,
      },
    ]);
    setManualId("");
    setManualCtx("128000");
    setManualOpen(false);
    setFormError("");
  };

  const save = async () => {
    setFormError("");
    const cleanBase = baseUrl.trim();
    const effectiveName = providerName;
    let pid = provider
      ? provider.id
      : activePreset
        ? activePreset.id
        : slugify(customName.trim() || cleanBase.replace(/^https?:\/\//i, ""));
    if (!provider && existingIds.includes(pid)) {
      if (activePreset) {
        setFormError("这个服务商已经配置过了，请直接编辑上面的卡片。");
        return;
      }
      let n = 2;
      while (existingIds.includes(pid + "-" + n)) n += 1;
      pid = pid + "-" + n;
    }
    if (!effectiveName) {
      setFormError("请填写服务商名称。");
      return;
    }
    if (!cleanBase || !/^https?:\/\//i.test(cleanBase)) {
      setFormError("请填写正确的接口地址（以 http:// 或 https:// 开头）。");
      return;
    }
    if (draft.length === 0) {
      setFormError("还一个模型都没有：先「测试连接并获取模型」，或手动添加一个模型 ID。");
      return;
    }
    if (draft.some((m) => !m.id.trim())) {
      setFormError("模型 ID 不能为空。");
      return;
    }
    if (draft.some((m) => !Number.isFinite(m.context_window) || m.context_window <= 0)) {
      setFormError("上下文窗口要填正整数，比如 128000。");
      return;
    }
    const seenIds = new Set<string>();
    for (const m of draft) {
      const mid = m.id.trim();
      if (seenIds.has(mid)) {
        setFormError("模型 ID 重复：" + mid);
        return;
      }
      seenIds.add(mid);
    }
    const cleanModels: ModelInfo[] = draft.map((m) => ({
      id: m.id.trim(),
      display_name: m.display_name.trim() || m.id.trim(),
      context_window: m.context_window,
      max_output_tokens: m.max_output_tokens,
      input_modalities: m.input_modalities.length > 0 ? m.input_modalities : ["text"],
      reasoning_efforts: parseReasoningEfforts(m.reasoning_text || ""),
      enabled: m.enabled,
    }));
    const body: Record<string, unknown> = {
      name: effectiveName,
      protocol,
      base_url: cleanBase,
      models: cleanModels,
      retry_policy: provider?.retry_policy || catalog?.retry_policy_default || FALLBACK_RETRY,
    };
    if (apiKey.trim()) body.api_key = apiKey.trim();
    if (clearKey) body.clear_api_key = true;
    if (envRef.trim()) body.api_key_env = envRef.trim();
    if (settings.revision !== undefined) body.revision = settings.revision;
    setSaving(true);
    try {
      let next = await api.saveProvider(pid, body);
      let autoDefault = false;
      if (!next.default_model && !provider && cleanModels.length > 0) {
        const first = cleanModels.find((m) => m.enabled) || cleanModels[0];
        try {
          next = await api.setDefaultModel(pid + "::" + first.id, next.revision);
          autoDefault = true;
        } catch {
          /* saved provider; the user can pick a default model manually */
        }
      }
      onSettingsChange(next);
      onToast(autoDefault ? "已保存「" + effectiveName + "」，并自动设为默认模型" : "已保存「" + effectiveName + "」");
      onDone();
    } catch (e) {
      setFormError(errText(e));
    } finally {
      setSaving(false);
    }
  };

  const disabled = demo || saving;
  return (
    <div className="sup-pf">
      <div className="sup-pf-head">
        <div>
          <div className="sup-card-kicker">{provider ? "编辑服务商" : "添加服务商"}</div>
          <div className="sup-pf-title">{provider ? provider.name : "配置服务商"}</div>
        </div>
        <button className="btn ghost sm" type="button" onClick={onCancel}>
          收起
        </button>
      </div>

      {!provider ? (
        <div className="sup-pf-step">
          <div className="sup-pf-steptitle"><span>1</span> 选服务商</div>
          <div className="sup-presetgrid">
            {presets.map((p) => {
              const configured = existingIds.includes(p.id);
              return (
                <button
                  key={p.id}
                  type="button"
                  className={"sup-presetbtn" + (presetId === p.id ? " active" : "")}
                  disabled={configured}
                  title={configured ? "已经配置过，请在已配置列表里编辑" : p.description}
                  onClick={() => choosePreset(p.id)}
                >
                  <span className="sup-presetname">{p.name}</span>
                  {configured ? <span className="sup-presetdesc">已配置</span> : null}
                </button>
              );
            })}
            <button
              type="button"
              className={"sup-presetbtn" + (presetId === "custom" ? " active" : "")}
              onClick={() => choosePreset("custom")}
            >
              <span className="sup-presetname">自定义 / 其他</span>
            </button>
          </div>
        </div>
      ) : null}

      <div className="sup-pf-step">
        <div className="sup-pf-steptitle"><span>{provider ? "1" : "2"}</span> 接口和密钥</div>
        <div className="sup-pf-grid">
          {isCustom ? (
            <div className="sup-pf-field">
              <label htmlFor="sup-pf-name">服务商名称</label>
              <input
                id="sup-pf-name"
                className="input"
                value={customName}
                disabled={Boolean(provider) && !isCustom}
                onChange={(e) => setCustomName(e.target.value)}
                placeholder="给这个服务商起个名字，比如 Fake Gateway"
              />
            </div>
          ) : null}
          <div className={"sup-pf-field" + (isCustom ? "" : " wide")}>
            <label htmlFor="sup-pf-url">接口地址（Base URL）</label>
            <input
              id="sup-pf-url"
              className="input mono"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://api.minimax.cn/v1"
            />
          </div>
          {isCustom ? (
            <div className="sup-pf-field">
              <label htmlFor="sup-pf-protocol">接口格式</label>
              <select
                id="sup-pf-protocol"
                className="input"
                value={protocol}
                onChange={(e) => setProtocol(e.target.value)}
              >
                {(protocols.length > 0
                  ? protocols
                  : Object.keys(FALLBACK_PROTOCOL_LABEL).map((id) => ({ id, label: FALLBACK_PROTOCOL_LABEL[id] }))
                ).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <div className="sup-pf-field wide">
            <label htmlFor="sup-pf-key">API Key</label>
            {savedStored && !replaceKey && !clearKey ? (
              <div className="sup-pf-keysaved">
                <span className="mono">已保存：{provider?.api_key_hint || "••••"}</span>
                <button className="sup-linkbtn" type="button" disabled={disabled} onClick={() => setReplaceKey(true)}>
                  更换 API Key
                </button>
                <button
                  className="sup-linkbtn danger"
                  type="button"
                  disabled={disabled}
                  onClick={() => {
                    setClearKey(true);
                    setReplaceKey(false);
                    setApiKey("");
                  }}
                >
                  清除
                </button>
              </div>
            ) : (
              <>
                <input
                  id="sup-pf-key"
                  className="input mono"
                  type="password"
                  autoComplete="new-password"
                  value={apiKey}
                  disabled={disabled || clearKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  placeholder={
                    clearKey
                      ? "保存后会清除已保存的密钥"
                      : savedStored
                        ? "输入新的 API Key"
                        : "粘贴 API Key"
                  }
                />
                {clearKey ? (
                  <div className="sup-pf-hint warn">
                    <button
                      className="sup-linkbtn"
                      type="button"
                      onClick={() => {
                        setClearKey(false);
                        setReplaceKey(false);
                      }}
                    >
                      撤销清除
                    </button>
                  </div>
                ) : null}
                {savedStored && replaceKey && !clearKey ? (
                  <div className="sup-pf-hint">
                    <button
                      className="sup-linkbtn"
                      type="button"
                      onClick={() => {
                        setReplaceKey(false);
                        setApiKey("");
                      }}
                    >
                      不换了，保留原密钥
                    </button>
                  </div>
                ) : null}
              </>
            )}
          </div>
        </div>
        <details className="sup-mcfg-adv">
          <summary>高级选项</summary>
          <div className="sup-pf-grid">
            <div className="sup-pf-field">
              <label htmlFor="sup-pf-env">环境变量名</label>
              <input
                id="sup-pf-env"
                className="input mono"
                value={envRef}
                onChange={(e) => setEnvRef(e.target.value)}
                placeholder="例如 DEEPSEEK_API_KEY"
              />
            </div>
            {!isCustom && provider ? (
              <div className="sup-pf-field">
                <label>接口格式</label>
                <div className="sup-pf-static">{protocolLabel(catalog, protocol)}</div>
              </div>
            ) : null}
          </div>
        </details>
      </div>

      <div className="sup-pf-step">
        <div className="sup-pf-steptitle"><span>{provider ? "2" : "3"}</span> 获取并选择模型</div>
        <div className="sup-fetchrow">
          <button className="btn ghost" type="button" disabled={disabled || testing} onClick={() => void runDiscover()}>
            {testing ? "正在连接…" : "测试连接并获取模型"}
          </button>
        </div>
        {discoverError ? (
          <div className="sup-pf-error">
            {discoverError}
          </div>
        ) : null}
        {testResult && testResult.ok && rows.length > 0 ? (
          <div className="sup-discover" ref={discoverRef}>
            <div className="sup-discover-head">
              <span className="sup-discover-count">
                找到 {rows.length} 个模型{availableRows.length < rows.length ? "，其中 " + (rows.length - availableRows.length) + " 个已添加" : ""}
              </span>
              <div className="sup-discover-tools">
                {rows.length > 6 ? (
                  <input
                    className="input sup-discover-search"
                    placeholder="搜索模型…"
                    value={candQuery}
                    onChange={(e) => setCandQuery(e.target.value)}
                  />
                ) : null}
                {availableRows.length > 0 ? (
                  <button className="sup-linkbtn" type="button" onClick={toggleAll}>
                    {allSelected ? "取消全选" : "全选"}
                  </button>
                ) : null}
              </div>
            </div>
            <div className="sup-discover-list">
              {visibleRows.map((c) => {
                const added = draft.some((m) => m.id === c.id);
                const meta = testResult.meta?.[c.id] || {};
                const ctx = c.context_window || meta.context_window;
                const mods = c.input_modalities || meta.input_modalities || [];
                return (
                  <label key={c.id} className={"sup-cand-row" + (added ? " added" : "") + (!added && picked[c.id] ? " on" : "")}>
                    <input
                      type="checkbox"
                      disabled={added}
                      checked={added || Boolean(picked[c.id])}
                      onChange={(e) => setPicked((prev) => ({ ...prev, [c.id]: e.target.checked }))}
                    />
                    <span className="sup-cand-id">{c.id}</span>
                    {c.name && c.name !== c.id ? <span className="sup-cand-name">{c.name}</span> : null}
                    <span className="sup-cand-meta">
                      {ctx ? <em>{fmtCtx(ctx)}</em> : null}
                      {mods.includes("image") ? <em>视觉</em> : null}
                      {added ? <em>已添加</em> : null}
                    </span>
                  </label>
                );
              })}
            </div>
            <div className="sup-discover-actions">
              <button
                className="btn primary sm"
                type="button"
                disabled={disabled || selectedRows.length === 0}
                onClick={addSelected}
              >
                {availableRows.length === 0
                  ? "全部模型已添加"
                  : selectedRows.length === availableRows.length
                    ? "全部添加（" + selectedRows.length + " 个）"
                    : "添加所选（" + selectedRows.length + " 个）"}
              </button>
            </div>
          </div>
        ) : null}

        <div className="sup-added-head" ref={addedRef}>
          <span className="sup-mcfg-label">已添加的模型（{draft.length}）</span>
          <button className="sup-linkbtn" type="button" disabled={disabled} onClick={() => setManualOpen((v) => !v)}>
            {manualOpen ? "收起手动添加" : "手动添加模型 ID"}
          </button>
        </div>
        {manualOpen ? (
          <div className="sup-manualrow">
            <input
              className="input mono"
              value={manualId}
              placeholder="模型 ID，例如 MiniMax-M4"
              onChange={(e) => setManualId(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addManual();
                }
              }}
            />
            <input
              className="input"
              type="number"
              min={1}
              value={manualCtx}
              onChange={(e) => setManualCtx(e.target.value)}
              aria-label="上下文窗口"
              placeholder="上下文窗口"
            />
            <button className="btn ghost sm" type="button" disabled={disabled} onClick={addManual}>
              添加
            </button>
          </div>
        ) : null}
        {draft.length === 0 ? (
          <div className="sup-added-empty">还没有模型</div>
        ) : (
          <div className="sup-added-list">
            {draft.map((m, idx) => {
              const hasImage = m.input_modalities.includes("image");
              const effortCount = Object.keys(parseReasoningEfforts(m.reasoning_text || "")).length;
              const open = editingModelKey === m.key;
              return (
                <div className="sup-added-block" key={m.key}>
                  <div className="sup-added-item">
                    <div className="sup-added-main">
                      <span className="mono sup-added-id">{m.id}</span>
                      <span className="sup-added-meta">
                        {fmtCtx(m.context_window) || m.context_window}
                        {m.display_name && m.display_name !== m.id ? " · " + m.display_name : ""}
                      </span>
                      <span className="sup-added-tags">
                        {hasImage ? <span className="sup-tag vision">视觉</span> : <span className="sup-tag muted">纯文本</span>}
                        {effortCount > 0 ? (
                          <span className="sup-tag">思考强度 {effortCount} 档</span>
                        ) : (
                          <span className="sup-tag muted">未设思考强度</span>
                        )}
                      </span>
                    </div>
                    <div className="sup-added-actions">
                      <button
                        className={"sup-modeledit-btn" + (open ? " active" : "")}
                        type="button"
                        disabled={disabled}
                        onClick={() => setEditingModelKey(open ? null : m.key)}
                      >
                        <Icon name="edit" size={12} /> {open ? "收起" : "调整"}
                      </button>
                      <button
                        className="iconbtn"
                        type="button"
                        aria-label="移除模型"
                        title="移除这个模型"
                        disabled={disabled}
                        onClick={() => removeDraft(idx)}
                      >
                        <Icon name="trash" size={13} />
                      </button>
                    </div>
                  </div>
                  {open ? (
                    <div className="sup-modeledit">
                      <div className="sup-pf-grid">
                        <div className="sup-pf-field">
                          <label htmlFor={"sup-model-name-" + m.key}>显示名（可选）</label>
                          <input
                            id={"sup-model-name-" + m.key}
                            className="input"
                            value={m.display_name}
                            placeholder={m.id}
                            disabled={disabled}
                            onChange={(e) => updateDraft(idx, { display_name: e.target.value })}
                          />
                        </div>
                        <div className="sup-pf-field">
                          <label htmlFor={"sup-model-ctx-" + m.key}>上下文窗口</label>
                          <input
                            id={"sup-model-ctx-" + m.key}
                            className="input"
                            type="number"
                            min={1}
                            value={m.context_window}
                            disabled={disabled}
                            onChange={(e) => updateDraft(idx, { context_window: Math.max(0, Number(e.target.value) || 0) })}
                          />
                        </div>
                        <div className="sup-pf-field wide">
                          <label className="sup-check">
                            <input type="checkbox" checked={hasImage} disabled={disabled} onChange={() => toggleVision(idx)} />
                            支持多模态视觉（图片输入）
                          </label>
                        </div>
                        <div className="sup-pf-field wide">
                          <label htmlFor={"sup-model-effort-" + m.key}>思考强度档位（可选）</label>
                          <input
                            id={"sup-model-effort-" + m.key}
                            className="input mono"
                            value={m.reasoning_text}
                            disabled={disabled}
                            placeholder="low=low, medium=medium, high=high"
                            onChange={(e) => updateDraft(idx, { reasoning_text: e.target.value })}
                          />
                          <div className="sup-pf-hint">
                            <button
                              className="sup-linkbtn"
                              type="button"
                              disabled={disabled}
                              onClick={() => updateDraft(idx, { reasoning_text: "low=low, medium=medium, high=high" })}
                            >
                              填入常见档位
                            </button>
                          </div>
                        </div>
                      </div>
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {formError ? <div className="sup-pf-error">{formError}</div> : null}

      <div className="sup-pf-actions">
        <button className="btn ghost" type="button" onClick={onCancel}>
          取消
        </button>
        <button className="btn primary" type="button" disabled={disabled} onClick={() => void save()}>
          {saving ? "保存中…" : "保存服务商"}
        </button>
      </div>
    </div>
  );
}

export function ModelSetupModal({
  settings,
  catalog,
  demo,
  onClose,
  onBackToSettings,
  onSettingsChange,
  onToast,
}: {
  settings: ModelSettings | null;
  catalog: ModelCatalog | null;
  demo: boolean;
  onClose: () => void;
  onBackToSettings?: () => void;
  onSettingsChange: (next: ModelSettings) => void;
  onToast: (message: string) => void;
}) {
  const [editing, setEditing] = useState<{ provider: ProviderConfig | null; key: number } | null>(null);
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [speechProvider, setSpeechProvider] = useState("");
  const [speechModel, setSpeechModel] = useState("");
  const [speechConfigured, setSpeechConfigured] = useState(false);
  const [speechSaving, setSpeechSaving] = useState(false);
  const initedRef = useRef(false);
  const keySeq = useRef(0);

  useEffect(() => {
    if (settings && !initedRef.current) {
      initedRef.current = true;
      if (settings.providers.length === 0) {
        keySeq.current += 1;
        setEditing({ provider: null, key: keySeq.current });
      }
    }
  }, [settings]);

  useEffect(() => {
    let alive = true;
    api
      .speechSettings()
      .then((s) => {
        if (!alive) return;
        setSpeechProvider(s.provider);
        setSpeechModel(s.model);
        setSpeechConfigured(s.configured);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  if (!settings) {
    return (
      <div className="modal" role="dialog" aria-modal="true" aria-label="模型配置">
        <div className="modalcard sup-modelcard">
          <div className="modalhead">
            <div>
              <div className="sup-mcfg-kickerrow">
                <div className="modal-kicker">设置 · 模型</div>
                {onBackToSettings ? (
                  <button className="sup-backbtn" type="button" onClick={onBackToSettings}>
                    <Icon name="chevL" size={12} /> 返回设置
                  </button>
                ) : null}
              </div>
              <h3 className="modal-title">模型配置</h3>
            </div>
            <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
              <Icon name="x" size={16} />
            </button>
          </div>
          <div className="modalbody">
            <div className="empty-panel"><div className="empty-sub">正在读取模型配置…</div></div>
          </div>
        </div>
      </div>
    );
  }

  const enabledModels: Array<{ value: string; label: string }> = [];
  for (const p of settings.providers) {
    for (const m of p.models) {
      if (!m.enabled) continue;
      const vision = (m.input_modalities || []).includes("image");
      enabledModels.push({
        value: p.id + "::" + m.id,
        label: p.name + " · " + (m.display_name || m.id) + (vision ? " · 支持视觉" : ""),
      });
    }
  }
  const defaultVal = currentDefaultValue(settings);
  const defaultKnown = defaultVal === "" || enabledModels.some((m) => m.value === defaultVal);

  const changeDefault = async (value: string) => {
    if (demo || busy) return;
    setBusy("default");
    try {
      const next = await api.setDefaultModel(value || null, settings.revision);
      onSettingsChange(next);
      onToast(value ? "默认模型已更新" : "已清除默认模型");
    } catch (e) {
      onToast("保存失败：" + errText(e));
    } finally {
      setBusy(null);
    }
  };

  const removeProvider = async (provider: ProviderConfig) => {
    if (deleteId !== provider.id) {
      setDeleteId(provider.id);
      return;
    }
    setDeleteId(null);
    setBusy("delete-" + provider.id);
    try {
      const next = await api.deleteProvider(provider.id, settings.revision);
      onSettingsChange(next);
      if (editing && editing.provider && editing.provider.id === provider.id) setEditing(null);
      onToast("已删除服务商「" + provider.name + "」");
      api
        .speechSettings()
        .then((s) => {
          setSpeechProvider(s.provider);
          setSpeechModel(s.model);
          setSpeechConfigured(s.configured);
        })
        .catch(() => {});
    } catch (e) {
      onToast("删除失败：" + errText(e));
    } finally {
      setBusy(null);
    }
  };

  const saveSpeechSettings = async () => {
    if (demo || speechSaving) return;
    setSpeechSaving(true);
    try {
      const next = await api.setSpeechSettings(speechProvider.trim(), speechModel.trim());
      setSpeechProvider(next.provider);
      setSpeechModel(next.model);
      setSpeechConfigured(next.configured);
      onToast(next.configured ? "语音识别模型已保存" : "语音识别已关闭");
    } catch (e) {
      onToast("保存失败：" + errText(e));
    } finally {
      setSpeechSaving(false);
    }
  };

  const existingIds = settings.providers.map((p) => p.id);
  return (
    <div
      className="modal"
      role="dialog"
      aria-modal="true"
      aria-label="模型配置"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modalcard sup-modelcard">
        <div className="modalhead">
          <div>
            <div className="sup-mcfg-kickerrow">
              <div className="modal-kicker">设置 · 模型</div>
              {onBackToSettings ? (
                <button className="sup-backbtn" type="button" onClick={onBackToSettings}>
                  <Icon name="chevL" size={12} /> 返回设置
                </button>
              ) : null}
            </div>
            <h3 className="modal-title">模型配置</h3>
          </div>
          <button className="iconbtn" type="button" aria-label="关闭" onClick={onClose}>
            <Icon name="x" size={16} />
          </button>
        </div>
        <div className="modalbody sup-mcfg">
          {demo ? (
            <div className="sup-banner demo sup-model-demo">
              <Icon name="info" size={14} />
              <span>演示模式：仅展示界面，不会保存。</span>
            </div>
          ) : null}

          <section className="sup-mcfg-top">
            <div className="sup-mcfg-topmain">
              <label className="sup-mcfg-label" htmlFor="sup-default-model">默认模型</label>
              {enabledModels.length > 0 ? (
                <select
                  id="sup-default-model"
                  className="input sup-default-select"
                  value={defaultVal}
                  disabled={demo || busy !== null}
                  onChange={(e) => void changeDefault(e.target.value)}
                >
                  <option value="">请选择默认模型</option>
                  {!defaultKnown && defaultVal ? <option value={defaultVal}>{defaultVal}（当前不可用）</option> : null}
                  {enabledModels.map((m) => (
                    <option key={m.value} value={m.value}>{m.label}</option>
                  ))}
                </select>
              ) : (
                <div className="sup-mcfg-emptytext">还没有模型</div>
              )}
            </div>
            {!editing ? (
              <button
                className="btn primary sm"
                type="button"
                disabled={demo}
                onClick={() => {
                  keySeq.current += 1;
                  setEditing({ provider: null, key: keySeq.current });
                }}
              >
                <Icon name="plus" size={12} /> 添加服务商
              </button>
            ) : null}
          </section>

          {settings.providers.length > 0 ? (
            <section className="sup-providers">
              <div className="sup-mcfg-sectitle">已配置的服务商</div>
              {settings.providers.map((p) => (
                <ProviderCard
                  key={p.id}
                  provider={p}
                  catalog={catalog}
                  settings={settings}
                  demo={demo}
                  busy={busy === "delete-" + p.id}
                  deleting={deleteId === p.id}
                  onEdit={() => {
                    keySeq.current += 1;
                    setEditing({ provider: p, key: keySeq.current });
                    setDeleteId(null);
                  }}
                  onDelete={() => void removeProvider(p)}
                />
              ))}
            </section>
          ) : null}

          <section className="sup-mcfg-top sup-speechcfg">
            <div className="sup-mcfg-topmain">
              <div className="sup-mcfg-label">语音识别模型</div>
              <div className="sup-speechrow">
                <select
                  className="input"
                  aria-label="语音识别服务商"
                  value={speechProvider}
                  disabled={demo || speechSaving}
                  onChange={(e) => setSpeechProvider(e.target.value)}
                >
                  <option value="">不启用</option>
                  {settings.providers.map((p) => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                </select>
                <input
                  className="input"
                  aria-label="语音识别模型"
                  value={speechModel}
                  disabled={demo || speechSaving}
                  placeholder="例如 whisper-1"
                  onChange={(e) => setSpeechModel(e.target.value)}
                />
              </div>
            </div>
            <button
              className="btn ghost sm"
              type="button"
              disabled={demo || speechSaving}
              onClick={() => void saveSpeechSettings()}
            >
              {speechSaving ? "保存中…" : speechConfigured ? "已启用 · 保存" : "保存"}
            </button>
          </section>

          {editing ? (
            <ProviderForm
              key={editing.key}
              provider={editing.provider}
              settings={settings}
              catalog={catalog}
              demo={demo}
              existingIds={existingIds}
              onSettingsChange={onSettingsChange}
              onToast={onToast}
              onDone={() => setEditing(null)}
              onCancel={() => setEditing(null)}
            />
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
