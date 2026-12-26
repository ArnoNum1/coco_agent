import type { ModelCatalog, ModelInfo, ModelSettings, PermissionPresetInfo, ProviderConfig } from "./types";

export interface ModelListItem {
  ref: string;
  id: string;
  providerId: string;
  providerName: string;
  protocol: string;
  displayName: string;
  contextWindow: number;
  maxOutputTokens: number | null;
  inputModalities: string[];
  reasoningEfforts: Record<string, string>;
  isDefault: boolean;
}

export const PERMISSION_FALLBACK: PermissionPresetInfo[] = [
  {
    id: "workspace-write",
    label: "工作区可写（每次询问）",
    description: "只读放行；有副作用的动作每次向群主确认。",
    sandbox_mode: "workspace-write",
    approval_policy: "ask",
  },
  {
    id: "danger-full-access",
    label: "完全放开（不询问）",
    description: "工具直接执行，不弹审批；仅适合可信任务。",
    sandbox_mode: "danger-full-access",
    approval_policy: "never",
  },
];

export function allModelItems(settings: ModelSettings | null): ModelListItem[] {
  if (!settings) return [];
  const items: ModelListItem[] = [];
  const defaultRef = defaultModelSelectValue(settings, []);
  for (const provider of settings.providers) {
    for (const model of provider.models) {
      if (!model.enabled) continue;
      const ref = provider.id + "::" + model.id;
      items.push({
        ref,
        id: model.id,
        providerId: provider.id,
        providerName: provider.name,
        protocol: provider.protocol,
        displayName: model.display_name || model.id,
        contextWindow: model.context_window,
        maxOutputTokens: model.max_output_tokens,
        inputModalities: model.input_modalities && model.input_modalities.length > 0 ? model.input_modalities : ["text"],
        reasoningEfforts: model.reasoning_efforts || {},
        isDefault: defaultRef === ref || (settings.default_model === model.id && !settings.default_provider),
      });
    }
  }
  return items;
}

export function findModelItem(items: ModelListItem[], value: string | null | undefined): ModelListItem | null {
  const raw = (value || "").trim();
  if (!raw || raw === "default") return null;
  const byRef = items.find((m) => m.ref === raw);
  if (byRef) return byRef;
  return items.find((m) => m.id === raw) || null;
}

export function modelValueForSave(items: ModelListItem[], value: string): string {
  const raw = (value || "").trim();
  if (!raw || raw === "default") return "default";
  if (raw.indexOf("::") >= 0) return raw;
  const matches = items.filter((m) => m.id === raw);
  if (matches.length === 1) return matches[0].ref;
  return raw;
}

export function modelDisplayLabel(items: ModelListItem[], value: string | null | undefined): string {
  const raw = (value || "default").trim();
  if (!raw || raw === "default") return "default（跟随全局默认）";
  const item = findModelItem(items, raw);
  if (!item) return raw + "（当前不可用）";
  return item.providerName + " · " + item.displayName;
}

export function modelSelectValue(providerId: string, modelId: string, items: ModelListItem[]): string {
  const sameId = items.filter((m) => m.id === modelId);
  if (sameId.length <= 1) return modelId;
  return providerId + "::" + modelId;
}

export function defaultModelSelectValue(settings: ModelSettings | null, _items: ModelListItem[]): string {
  if (!settings) return "";
  const raw = settings.default_model || "";
  if (!raw) return "";
  if (raw.indexOf("::") >= 0) return raw;
  const all: Array<{ providerId: string; modelId: string }> = [];
  for (const p of settings.providers) {
    for (const m of p.models) {
      if (m.enabled) all.push({ providerId: p.id, modelId: m.id });
    }
  }
  const same = all.filter((x) => x.modelId === raw);
  if (same.length > 1 && settings.default_provider) return settings.default_provider + "::" + raw;
  return raw;
}

export function parseReasoningEfforts(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  const parts = text.split(/[\n,，;；]+/);
  for (const raw of parts) {
    const piece = raw.trim();
    if (!piece) continue;
    const eq = piece.indexOf("=");
    if (eq < 0) {
      out[piece] = piece;
    } else {
      const level = piece.slice(0, eq).trim();
      if (!level) continue;
      out[level] = piece.slice(eq + 1).trim();
    }
  }
  return out;
}

export function formatReasoningEfforts(map: Record<string, string> | undefined): string {
  if (!map) return "";
  return Object.entries(map)
    .map(([k, v]) => (v === "" ? k + "=" : k + "=" + v))
    .join(", ");
}

export function presetById(catalog: ModelCatalog | null, id: string): PermissionPresetInfo | null {
  const list = catalog && catalog.permission_presets && catalog.permission_presets.length > 0
    ? catalog.permission_presets
    : PERMISSION_FALLBACK;
  return list.find((p) => p.id === id) || null;
}

export function permissionPresets(catalog: ModelCatalog | null): PermissionPresetInfo[] {
  if (catalog && catalog.permission_presets && catalog.permission_presets.length > 0) {
    return catalog.permission_presets;
  }
  return PERMISSION_FALLBACK.concat([
    {
      id: "custom",
      label: "自定义",
      description: "由岗位卡自身的权限模式与审批策略组合而成。",
      sandbox_mode: "",
      approval_policy: "",
    },
  ]);
}

export function rolePermissionPreset(role: { permission_mode: string; approval_policy?: string | null; sandbox_mode?: string | null }): string {
  const sandbox = role.sandbox_mode || (role.permission_mode === "full" ? "danger-full-access" : "workspace-write");
  const approval = role.approval_policy || (role.permission_mode === "full" ? "never" : "ask");
  if (sandbox === "workspace-write" && approval === "ask") return "workspace-write";
  if (sandbox === "danger-full-access" && approval === "never") return "danger-full-access";
  return "custom";
}

export function providerProtocolLabel(provider: ProviderConfig, catalog: ModelCatalog | null): string {
  const found = catalog ? catalog.protocols.find((p) => p.id === provider.protocol) : undefined;
  return found ? found.label : provider.protocol;
}

export function nextDefaultApiKeyEnv(providerId: string): string {
  const stem = (providerId || "provider").replace(/[^A-Za-z0-9]+/g, "_").replace(/^_+|_+$/g, "").toUpperCase() || "PROVIDER";
  return (stem[0] >= "0" && stem[0] <= "9" ? "COCO_" + stem : stem) + "_API_KEY";
}

export function modelMetaSummary(model: ModelInfo): string {
  const bits: string[] = [];
  bits.push(model.id);
  bits.push(String(model.context_window));
  return bits.join("|");
}
