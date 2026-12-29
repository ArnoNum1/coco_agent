export type SupTaskStatus = "aligning" | "awaiting_approval" | "executing" | "reviewing" | "done";

export interface SupCard {
  id: string;
  understanding: string;
  plan: string;
  risks: string;
  questions: string[];
  status: "pending" | "approved" | "superseded";
  created_at: string;
  feedback: string;
}

export interface SupResult {
  id: string;
  conclusion: string;
  done: string;
  verification: string;
  risks: string;
  next_step: string;
  status: "pending" | "accepted" | "superseded";
  created_at: string;
}

export interface SupStep {
  tool: string;
  args: string;
  result: string;
  ts: string;
}

export interface SupReport {
  summary: string;
  changed_files: string[];
  verification: string;
  risks: string;
  branch?: string;
  worktree?: string;
}

export interface SupWorker {
  id: string;
  task: string;
  status: "working" | "done" | "failed" | "stopped";
  started_at: string;
  finished_at: string | null;
  steps: SupStep[];
  report: SupReport | null;
  error: string;
  changed_files: string[];
  branch: string;
  worktree: string;
  waiting_approval: string | null;
}

export interface SupApproval {
  id: string;
  worker_run_id?: string;
  tool: string;
  detail: string;
  status: string;
  created_at?: string;
  resolved_at?: string | null;
}

export interface SupMessage {
  id: string;
  sender: "boss" | "supervisor" | "system";
  text: string;
  ts: string;
}

export interface SupTaskView {
  id: string;
  title: string;
  status: SupTaskStatus;
  created_at: string;
  updated_at: string;
  thinking: boolean;
  messages: SupMessage[];
  card: SupCard | null;
  worker: SupWorker | null;
  result: SupResult | null;
  pending_approval: SupApproval | null;
}

export interface SupTaskSummary {
  id: string;
  title: string;
  status: SupTaskStatus;
  updated_at: string;
  working: boolean;
  card_pending: boolean;
}

export interface SupSettings {
  boss_preferences: string;
  execution_mode: "approve_plan" | "ask_each";
  supervisor_model: string;
  worker_model: string;
  supervisor_reasoning_effort: string;
  worker_reasoning_effort: string;
}

export interface SupWorkspaceEntry {
  id: string;
  name: string;
  path: string;
  active?: boolean;
  conversations: SupTaskSummary[];
}

export interface SupState {
  workspace: { id?: string | null; name: string; demo: boolean; root: string; path?: string };
  workspaces: SupWorkspaceEntry[];
  active_workspace_id: string | null;
  model_configured: boolean;
  default_model: string | null;
  settings: SupSettings;
  active_task_id: string | null;
  thinking: boolean;
  tasks: SupTaskSummary[];
  task: SupTaskView | null;
}
