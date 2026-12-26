export type PermissionMode = "approval" | "full";

export type Protocol =
  | "openai-completions"
  | "openai-responses"
  | "anthropic-messages"
  | "google-generative-ai";

export type ApprovalPolicy = "ask" | "never";
export type SandboxMode = "read-only" | "workspace-write" | "danger-full-access";

export interface RetryPolicy {
  mode: "normal" | "always";
  max_retries: number;
  retry_codes: string[];
  initial_delay_ms: number;
  max_delay_ms: number;
  jitter_ratio: number;
}

export interface CredentialInfo {
  ref: string;
  configured: boolean;
  source: "storage" | "env" | "project_env" | "home_env" | "none" | string;
  writable: boolean;
  env_var?: string;
  masked?: string;
  has_key?: boolean;
  api_key_hint?: string;
}

export interface RoleCard {
  id: string;
  name: string;
  summary: string;
  persona: string;
  instructions: string;
  model: string;
  reasoning_effort?: string | null;
  tools: string[];
  permission_mode: PermissionMode;
  approval_policy?: ApprovalPolicy | null;
  sandbox_mode?: SandboxMode | null;
  max_concurrent: number;
  markdown: string;
}

export interface GroupInfo {
  id: string;
  name: string;
  goal: string;
  role_cards: string[];
  coco_model: string;
  coco_reasoning_effort?: string | null;
  approval_policy?: ApprovalPolicy;
  sandbox_mode?: SandboxMode;
  team_enabled?: boolean;
  todo_reminder_steps?: number;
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
  outcome?: string | null;
  call_id?: string;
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

export interface PlanRequest {
  id: string;
  plan: string;
  status: string;
  feedback?: string;
  ts: string;
}

export interface TeamTask {
  id: string;
  revision: number;
  subject: string;
  description?: string;
  status: string;
  owner_id?: string | null;
  owner_name?: string | null;
  blocked_by: string[];
  write_scopes: string[];
  ready?: boolean;
  write_scope_warnings?: string[];
  created_at?: string;
  updated_at?: string;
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

export interface ContextSnapshot {
  hash?: string;
  sections?: Record<string, { hash: string; chars: number }>;
  permission?: Record<string, string>;
  plan_mode?: boolean;
  team_enabled?: boolean;
  model?: string | null;
  reasoning_effort?: string | null;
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
  team_tasks?: TeamTask[];
  team_enabled?: boolean;
  plan_mode?: boolean;
  plan_requests?: PlanRequest[];
  approval_policy?: ApprovalPolicy;
  permission_preset?: string;
  sandbox_mode?: SandboxMode;
  context_snapshot?: ContextSnapshot;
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
  input_modalities?: string[];
  reasoning_efforts?: Record<string, string>;
  enabled: boolean;
}

export interface ProviderConfig {
  id: string;
  name: string;
  type: string;
  protocol: Protocol;
  base_url: string;
  api_key_env?: string;
  api_key_env_explicit?: boolean;
  has_key: boolean;
  api_key_hint: string;
  key_source?: string;
  credential?: CredentialInfo;
  models: ModelInfo[];
  retry_policy?: RetryPolicy;
  headers?: Record<string, string>;
}

export interface AuxiliaryPref {
  model: string;
  provider?: string | null;
  reasoning_effort?: string | null;
}

export interface ModelSettings {
  providers: ProviderConfig[];
  default_model: string | null;
  default_provider?: string | null;
  configured: boolean;
  revision?: number;
  auxiliary?: Record<string, AuxiliaryPref>;
}

export interface DiscoveredModel {
  id: string;
  name?: string;
  context_window?: number;
  max_output_tokens?: number;
  input_modalities?: string[];
}

export interface TestResult {
  ok: boolean;
  status: number;
  models: string[];
  meta?: Record<string, { context_window?: number; max_output_tokens?: number; input_modalities?: string[] }>;
  candidates?: DiscoveredModel[];
  protocol?: string;
  error: string;
}

export interface ProtocolInfo {
  id: Protocol;
  label: string;
  base_url_hint?: string;
  description?: string;
}

export interface ProviderPreset {
  id: string;
  name: string;
  protocol: Protocol;
  base_url: string;
  api_key_env: string;
  description?: string;
  models?: ModelInfo[];
}

export interface AuxiliaryTaskInfo {
  id: string;
  label: string;
  description?: string;
}

export interface PermissionPresetInfo {
  id: string;
  label: string;
  description?: string;
  sandbox_mode: string;
  approval_policy: string;
}

export interface ModelCatalog {
  protocols: ProtocolInfo[];
  providers: ProviderPreset[];
  auxiliary_tasks: AuxiliaryTaskInfo[];
  retry_policy_default: RetryPolicy;
  permission_presets?: PermissionPresetInfo[];
}

export interface RoleOverrides {
  permission_mode?: string;
  approval_policy?: string;
  sandbox_mode?: string;
  reasoning_effort?: string;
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
  | { type: "resolve_plan"; request_id: string; decision: "approved" | "keep_planning"; feedback?: string }
  | { type: "set_plan_mode"; active: boolean; reason?: string }
  | { type: "set_approval_policy"; policy: ApprovalPolicy }
  | { type: "set_permission_preset"; preset: string }
  | { type: "compact" }
  | { type: "stop_instance"; instance_id: string };
