import type { ModelCatalog, ModelSettings, RoleCard, Snapshot, TestResult, WorkspaceInfo } from "./types";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let message = "请求失败（" + res.status + "）";
    try {
      const data = (await res.json()) as { detail?: unknown };
      if (typeof data.detail === "string") message = data.detail;
      else if (data.detail) message = JSON.stringify(data.detail);
    } catch {
      // keep default message
    }
    throw new Error(message);
  }
  return (await res.json()) as T;
}

const jsonHeaders = { "Content-Type": "application/json" };

export const api = {
  workspace: () => request<WorkspaceInfo>("/api/workspace"),
  snapshot: (groupId: string) => request<Snapshot>("/api/groups/" + encodeURIComponent(groupId) + "/snapshot"),
  createGroup: (name: string, goal: string) =>
    request<{ id: string; name: string; goal: string }>("/api/groups", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ name, goal }),
    }),
  saveGroupSettings: (groupId: string, body: Record<string, unknown>) =>
    request<Record<string, unknown>>("/api/groups/" + encodeURIComponent(groupId) + "/settings", {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),
  models: () => request<ModelSettings>("/api/settings/models"),
  modelsCatalog: () => request<ModelCatalog>("/api/settings/models/catalog"),
  saveProvider: (id: string, body: Record<string, unknown>) =>
    request<ModelSettings>("/api/settings/providers/" + encodeURIComponent(id), {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),
  deleteProvider: (id: string, revision?: number) =>
    request<ModelSettings>(
      "/api/settings/providers/" + encodeURIComponent(id) + (revision !== undefined ? "?revision=" + encodeURIComponent(String(revision)) : ""),
      { method: "DELETE" },
    ),
  testProvider: (id: string, body: { base_url?: string; api_key?: string }) =>
    request<TestResult>("/api/settings/providers/" + encodeURIComponent(id) + "/test", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),
  discoverModels: (body: {
    provider_id?: string;
    base_url?: string;
    protocol?: string;
    api_key?: string;
    api_key_env?: string;
    timeout?: number;
  }) =>
    request<TestResult>("/api/settings/discover", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),
  credentials: (refs: string[]) =>
    request<Record<string, unknown>>("/api/settings/credentials?refs=" + encodeURIComponent(refs.join(","))),
  settingsDocument: () =>
    request<{ models_file: string; credentials_file: string; open_supported: boolean }>("/api/settings/document"),
  openSettingsDocument: () =>
    request<{ ok: boolean; path: string }>("/api/settings/open-document", { method: "POST" }),
  setDefaultModel: (modelId: string | null, revision?: number) =>
    request<ModelSettings>("/api/settings/default-model", {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify({ model_id: modelId, revision }),
    }),
  setAuxiliary: (task: string, body: { model: string; provider?: string | null; reasoning_effort?: string | null; revision?: number }) =>
    request<ModelSettings>("/api/settings/auxiliary/" + encodeURIComponent(task), {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),
  speechSettings: () => request<{ provider: string; model: string; configured: boolean }>("/api/settings/speech"),
  setSpeechSettings: (provider: string, model: string) =>
    request<{ provider: string; model: string; configured: boolean }>("/api/settings/speech", {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify({ provider, model }),
    }),
  transcribeAudio: async (audio: Blob) => {
    const res = await fetch("/api/speech/transcribe", {
      method: "POST",
      headers: { "Content-Type": audio.type || "audio/webm" },
      body: audio,
    });
    if (!res.ok) {
      let message = "语音识别失败（" + res.status + "）";
      try {
        const data = (await res.json()) as { detail?: unknown };
        if (typeof data.detail === "string") message = data.detail;
      } catch {
        /* keep default message */
      }
      throw new Error(message);
    }
    const data = (await res.json()) as { text?: string };
    return data.text || "";
  },
  saveRole: (roleId: string, body: Record<string, unknown>) =>
    request<RoleCard>("/api/roles/" + encodeURIComponent(roleId), {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),
};
