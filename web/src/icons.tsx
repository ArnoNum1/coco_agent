import type { CSSProperties, ReactNode } from "react";

export type IconName =
  | "plus"
  | "settings"
  | "info"
  | "send"
  | "check"
  | "clock"
  | "circle"
  | "x"
  | "chevR"
  | "chevL"
  | "file"
  | "folder"
  | "code"
  | "edit"
  | "archive"
  | "trash"
  | "refresh"
  | "alert"
  | "stop"
  | "key"
  | "shield"
  | "mic"
  | "waveform"
  | "users";

const NODES: Record<IconName, ReactNode> = {
  plus: <path d="M12 5v14M5 12h14" />,
  settings: (
    <>
      <path d="M4 6h9M17 6h3M4 12h2M10 12h10M4 18h8M16 18h4" />
      <circle cx="15" cy="6" r="2" />
      <circle cx="8" cy="12" r="2" />
      <circle cx="14" cy="18" r="2" />
    </>
  ),
  info: (
    <>
      <circle cx="5" cy="12" r="1.4" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none" />
      <circle cx="19" cy="12" r="1.4" fill="currentColor" stroke="none" />
    </>
  ),
  send: <path d="M4 12l16-8-6 16-3-6-7-2z" />,
  check: <path d="M5 12.5l4.5 4.5L19 7.5" />,
  clock: (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="M12 8v4l2.5 2.5" />
    </>
  ),
  circle: <circle cx="12" cy="12" r="7" />,
  x: <path d="M6 6l12 12M18 6L6 18" />,
  chevR: <path d="M9 6l6 6-6 6" />,
  chevL: <path d="M15 6l-6 6 6 6" />,
  file: (
    <>
      <path d="M7 3h7l4 4v14H7z" />
      <path d="M14 3v4h4" />
    </>
  ),
  folder: (
    <>
      <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
    </>
  ),
  code: <path d="M8 8l-4 4 4 4M16 8l4 4-4 4M13.5 5l-3 14" />,
  edit: (
    <>
      <path d="M4 20h4L19 9l-4-4L4 16v4z" />
      <path d="M13.5 6.5l4 4" />
    </>
  ),
  archive: (
    <>
      <rect x="3" y="4" width="18" height="4" rx="1" />
      <path d="M5 8v11a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8M10 12h4" />
    </>
  ),
  trash: <path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6" />,
  refresh: <path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5" />,
  alert: (
    <>
      <path d="M12 3l10 18H2z" />
      <path d="M12 9v5M12 17.4v.6" />
    </>
  ),
  stop: <rect x="6" y="6" width="12" height="12" rx="2" />,
  key: (
    <>
      <circle cx="8" cy="14" r="4" />
      <path d="M11 11l8-8M16 6l3 3M14 8l2 2" />
    </>
  ),
  shield: <path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z" />,
  mic: (
    <>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8" />
    </>
  ),
  waveform: <path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4" />,
  users: (
    <>
      <circle cx="9" cy="8" r="3" />
      <path d="M3 20c0-3 2.5-5 6-5s6 2 6 5" />
      <path d="M16 5.5a3 3 0 0 1 0 5.8M17 15c2.5.5 4 2.3 4 5" />
    </>
  ),
};

export function Icon({ name, size = 14 }: { name: IconName; size?: number }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {NODES[name]}
    </svg>
  );
}

export function Avatar({
  text,
  color,
  me,
  className,
}: {
  text: string;
  color?: string;
  me?: boolean;
  className?: string;
}) {
  const cls = "avatar" + (me ? " me" : "") + (className ? " " + className : "");
  const style = me || !color ? undefined : ({ ["--c"]: color } as unknown as CSSProperties);
  return (
    <span className={cls} style={style} aria-hidden="true">
      {text}
    </span>
  );
}
