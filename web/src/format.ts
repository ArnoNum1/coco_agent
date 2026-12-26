import type { Instance, RoleCard } from "./types";

export function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function fmtClock(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const h = d.getHours();
  const m = d.getMinutes();
  return (h < 10 ? "0" + h : "" + h) + ":" + (m < 10 ? "0" + m : "" + m);
}

export function fmtElapsed(startIso: string, endIso: string | null, now: number): string {
  const start = new Date(startIso).getTime();
  if (Number.isNaN(start)) return "";
  const end = endIso ? new Date(endIso).getTime() : now;
  const total = Math.max(0, Math.floor((end - start) / 1000));
  const mm = Math.floor(total / 60);
  const ss = total % 60;
  if (mm >= 60) return Math.floor(mm / 60) + " 小时 " + (mm % 60) + " 分";
  const m2 = mm < 10 ? "0" + mm : "" + mm;
  const s2 = ss < 10 ? "0" + ss : "" + ss;
  return m2 + ":" + s2;
}

const STATUS_LABELS: Record<string, string> = {
  running: "运行中",
  waiting_coco: "等 coco 回复",
  waiting_approval: "等待审批",
  done: "已完成",
  failed: "失败",
  stopped: "已停止",
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] || status;
}

export function statusTone(status: string): "running" | "done" | "failed" | "stopped" {
  if (status === "running" || status === "waiting_coco" || status === "waiting_approval") return "running";
  if (status === "done") return "done";
  if (status === "failed") return "failed";
  return "stopped";
}

const TASK_LABELS: Record<string, string> = {
  active: "进行中",
  waiting: "等待中",
  done: "完成",
  failed: "失败",
  pending: "待办",
  in_progress: "进行中",
  blocked: "阻塞",
};

export function taskLabel(status: string): string {
  return TASK_LABELS[status] || status;
}

const PALETTE = ["#8f4425", "#2f6f63", "#4c6390", "#8a4f5d", "#7a5a2e", "#5b5f8a", "#3f7a5a"];

export function colorFor(id: string): string {
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
  return PALETTE[h % PALETTE.length];
}

export function roleAvatarText(name: string): string {
  const trimmed = name.trim();
  return trimmed ? trimmed.charAt(0) : "岗";
}

export function instanceAvatarText(displayName: string): string {
  const trimmed = displayName.trim();
  if (!trimmed) return "例";
  const parts = trimmed.split(/\s+/);
  const last = parts[parts.length - 1];
  return last ? last.charAt(0).toUpperCase() : trimmed.charAt(0);
}

export function fmtContext(n: number): string {
  if (n >= 1000000) return (n / 1000000).toFixed(n % 1000000 === 0 ? 0 : 1) + "M";
  if (n >= 1000) return Math.round(n / 1000) + "k";
  return String(n);
}

export interface Token {
  text: string;
  mention: boolean;
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^{}$()|[\]\\]/g, "\\$&");
}

export function tokenizeMentions(text: string, names: string[]): Token[] {
  const clean = names.map((n) => n.trim()).filter((n) => n.length > 0);
  if (!clean.length || text.indexOf("@") < 0) return [{ text, mention: false }];
  const unique = Array.from(new Set(clean)).sort((a, b) => b.length - a.length);
  const re = new RegExp("@(" + unique.map(escapeRegExp).join("|") + ")", "g");
  const out: Token[] = [];
  let last = 0;
  let m: RegExpExecArray | null = re.exec(text);
  while (m !== null) {
    if (m.index > last) out.push({ text: text.slice(last, m.index), mention: false });
    out.push({ text: m[0], mention: true });
    last = m.index + m[0].length;
    m = re.exec(text);
  }
  if (last < text.length) out.push({ text: text.slice(last), mention: false });
  return out;
}

export function mentionNames(roles: RoleCard[], instances: Instance[]): string[] {
  return ["coco", "你", "全员", ...roles.map((r) => r.name), ...instances.map((i) => i.display_name)];
}

export function timeGapNeedsDivider(prev: string | undefined, cur: string): boolean {
  if (!prev) return true;
  const a = new Date(prev).getTime();
  const b = new Date(cur).getTime();
  if (Number.isNaN(a) || Number.isNaN(b)) return false;
  return b - a >= 5 * 60 * 1000;
}
