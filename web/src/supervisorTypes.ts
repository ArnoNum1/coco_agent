export type SupTaskStatus = "idle" | "working" | "done";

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
  name?: string;
  task: string;
  status: "working" | "done" | "failed" | "stopped" | "limit";
  activity?: string;
  started_at: string;
  finished_at: string | null;
  steps: SupStep[];
  report: SupReport | null;
  error: string;
  changed_files: string[];
  branch: string;
  worktree: string;
  waiting_approval: string | null;
  role_id?: string;
  role_name?: string;
}

export interface SupApproval {
  id: string;
  worker_run_id?: string;
  worker_name?: string;
  worker_role?: string;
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

export interface SupThinkingStep {
  id?: string;
  kind?: string;
  text: string;
}

export interface SupRole {
  id: string;
  name: string;
  summary: string;
  instructions?: string;
  max_parallel?: number;
  created_at?: string;
  updated_at?: string;
}

export interface SupTaskView {
  id: string;
  title: string;
  status: SupTaskStatus;
  created_at: string;
  updated_at: string;
  thinking: boolean;
  thinking_steps?: SupThinkingStep[];
  thinking_reasoning?: string;
  thinking_elapsed_ms?: number;
  messages: SupMessage[];
  workers?: SupWorker[];
  worker: SupWorker | null;
  pending_approval: SupApproval | null;
  pending_approvals?: SupApproval[];
}

export interface SupTaskSummary {
  id: string;
  title: string;
  status: SupTaskStatus;
  updated_at: string;
  working: boolean;
  working_count?: number;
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
  supervisor_prompt?: string;
  roles?: SupRole[];
  active_task_id: string | null;
  thinking: boolean;
  tasks: SupTaskSummary[];
  task: SupTaskView | null;
}
