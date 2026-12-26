export type PermissionMode = "approval" | "full";

export interface RoleCard {
  id: string;
  name: string;
  summary: string;
  persona: string;
  instructions: string;
  model: string;
  tools: string[];
  permission_mode: PermissionMode;
  max_concurrent: number;
  markdown: string;
}

export interface GroupInfo {
  id: string;
  name: string;
  goal: string;
  role_cards: string[];
  coco_model: string;
}

export interface Message {
  id: string;
  seq: number;
  ts: string;
  kind: string;
  actor: string;
  actor_name: string;
  text: string;
  to?: string;
  role_name?: string;
  approval_id?: string;
  request_id?: string;
}

export interface Step {
  s: string;
  t: string;
  m: string;
  ts: string;
}

export interface TodoItem {
  s: string;
  t: string;
}

export interface Instance {
  id: string;
  role_id: string;
  role_name: string;
  display_name: string;
  task: string;
  status: string;
  working: boolean;
  steps: Step[];
  todo: TodoItem[];
  started_at: string;
  finished_at: string | null;
  worktree: string;
  branch: string;
}

export interface Approval {
  id: string;
  instance_id: string;
  actor_name: string;
  action: string;
  detail: string;
  status: string;
  ts: string;
}

export interface RoleRequest {
  id: string;
  draft: Partial<RoleCard>;
  markdown?: string;
  status: string;
  ts: string;
  role_id: string;
  mode?: string;
}

export interface Artifact {
  id: string;
  name: string;
  kind: string;
  desc: string;
  by: string;
  body: string;
}

export interface TaskRow {
  id: string;
  title: string;
  by: string;
  status: string;
  role_name: string;
}

export interface Snapshot {
  group: GroupInfo;
  messages: Message[];
  instances: Instance[];
  approvals: Approval[];
  role_requests: RoleRequest[];
  artifacts: Artifact[];
  state_brief: string;
  tasks: TaskRow[];
  working: string[];
  roles: RoleCard[];
  demo: boolean;
  workspace: string;
  model_configured: boolean;
  default_model: string | null;
}

export interface GroupSummary {
  id: string;
  name: string;
  goal: string;
  role_count: number;
  working_count: number;
}

export interface WorkspaceInfo {
  name: string;
  demo: boolean;
  groups: GroupSummary[];
  model_configured: boolean;
  default_model: string | null;
}

export interface ModelInfo {
  id: string;
  display_name: string;
  context_window: number;
  max_output_tokens: number | null;
  enabled: boolean;
}

export interface ProviderConfig {
  id: string;
  name: string;
  type: string;
  base_url: string;
  has_key: boolean;
  api_key_hint: string;
  models: ModelInfo[];
}

export interface ModelSettings {
  providers: ProviderConfig[];
  default_model: string | null;
  configured: boolean;
}

export interface TestResult {
  ok: boolean;
  status: number;
  models: string[];
  meta?: Record<string, { context_window?: number; max_output_tokens?: number }>;
  error: string;
}

export interface RoleOverrides {
  permission_mode?: string;
  model?: string;
  max_concurrent?: number;
  name?: string;
  markdown?: string;
}

export type WSCommand =
  | { type: "user_message"; text: string }
  | { type: "resolve_approval"; approval_id: string; decision: "approved" | "rejected" }
  | {
      type: "resolve_role_card";
      request_id: string;
      decision: "approved" | "rejected";
      overrides?: RoleOverrides;
    }
  | { type: "stop_instance"; instance_id: string };
