import type { ModelSettings, RoleCard, Snapshot, TestResult, WorkspaceInfo } from "./types";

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
  saveGroupSettings: (groupId: string, body: { goal?: string; coco_model?: string }) =>
    request<{ id: string; name: string; goal: string; coco_model: string }>("/api/groups/" + encodeURIComponent(groupId) + "/settings", {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),
  models: () => request<ModelSettings>("/api/settings/models"),
  saveProvider: (id: string, body: Record<string, unknown>) =>
    request<ModelSettings>("/api/settings/providers/" + encodeURIComponent(id), {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),
  deleteProvider: (id: string) =>
    request<ModelSettings>("/api/settings/providers/" + encodeURIComponent(id), { method: "DELETE" }),
  testProvider: (id: string, body: { base_url?: string; api_key?: string }) =>
    request<TestResult>("/api/settings/providers/" + encodeURIComponent(id) + "/test", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),
  setDefaultModel: (modelId: string | null) =>
    request<ModelSettings>("/api/settings/default-model", {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify({ model_id: modelId }),
    }),
  saveRole: (roleId: string, body: Record<string, unknown>) =>
    request<RoleCard>("/api/roles/" + encodeURIComponent(roleId), {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),
};
