export function statusLabel(status: string): string {
  switch (status) {
    case "aligning":
      return "对齐中";
    case "awaiting_approval":
      return "等你确认";
    case "executing":
      return "执行中";
    case "reviewing":
      return "待验收";
    case "done":
      return "已完成";
    default:
      return status;
  }
}

export function toolLabel(name: string): string {
  switch (name) {
    case "read":
      return "读文件";
    case "grep":
      return "搜索代码";
    case "git_diff":
      return "看改动";
    case "git_log":
      return "看提交记录";
    case "write":
      return "写文件";
    case "edit":
      return "改文件";
    case "run_tests":
      return "跑测试";
    case "report_work":
      return "汇报结果";
    case "system":
      return "系统提示";
    default:
      return name || "操作";
  }
}

export function fmtCtx(n: number | null | undefined): string {
  if (!n) return "";
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(n % 1_000_000 === 0 ? 0 : 1) + "M";
  if (n >= 1000) return Math.round(n / 1000) + "k";
  return String(n);
}

export function fmtClock(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return hh + ":" + mm;
}
