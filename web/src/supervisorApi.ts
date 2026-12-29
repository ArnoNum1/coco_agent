import type { SupSettings, SupState } from "./supervisorTypes";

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

export const supApi = {
  snapshot: () => request<SupState>("/api/supervisor/snapshot"),
  addWorkspace: (path: string, name: string) =>
    request<SupState>("/api/workspaces", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ path, name }),
    }),
  pickWorkspaceFolder: (initial?: string) =>
    request<{ path: string | null }>("/api/workspaces/pick-folder", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ initial: initial || "" }),
    }),
  renameWorkspace: (workspaceId: string, name: string) =>
    request<SupState>("/api/workspaces/" + encodeURIComponent(workspaceId), {
      method: "PATCH",
      headers: jsonHeaders,
      body: JSON.stringify({ name }),
    }),
  deleteWorkspace: (workspaceId: string) =>
    request<SupState>("/api/workspaces/" + encodeURIComponent(workspaceId), { method: "DELETE" }),
  scanWorkspaces: () => request<SupState>("/api/workspaces/scan", { method: "POST" }),
  openWorkspace: (workspaceId: string, taskId?: string) =>
    request<SupState>("/api/workspaces/" + encodeURIComponent(workspaceId) + "/open", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(taskId ? { task_id: taskId } : {}),
    }),
  newTask: () => request<SupState>("/api/supervisor/tasks", { method: "POST" }),
  message: (text: string, taskId?: string) =>
    request<SupState>("/api/supervisor/message", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ text, task_id: taskId }),
    }),
  approve: (taskId: string) =>
    request<SupState>("/api/supervisor/approve", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ task_id: taskId }),
    }),
  feedback: (text: string, taskId: string, kind: "revise" | "rework") =>
    request<SupState>("/api/supervisor/feedback", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ text, task_id: taskId, kind }),
    }),
  accept: (taskId: string) =>
    request<SupState>("/api/supervisor/accept", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ task_id: taskId }),
    }),
  stop: (taskId: string) =>
    request<SupState>("/api/supervisor/stop", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ task_id: taskId }),
    }),
  approval: (taskId: string, approvalId: string, decision: "approved" | "rejected") =>
    request<SupState>("/api/supervisor/approval", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ task_id: taskId, approval_id: approvalId, decision }),
    }),
  saveSettings: (patch: Partial<SupSettings>) =>
    request<SupState>("/api/supervisor/settings", {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify(patch),
    }),
};
