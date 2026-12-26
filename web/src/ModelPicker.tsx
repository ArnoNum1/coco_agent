import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { ModelListItem } from "./models";
import { fmtContext } from "./format";
import { Icon } from "./icons";

interface PickerOption {
  value: string;
  label: string;
  provider: string;
  hint: string;
  item: ModelListItem | null;
  order: number;
}

function normalizeSearch(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9\u4e00-\u9fff]+/g, "");
}

function optionScore(opt: PickerOption, query: string): { ok: boolean; prefix: boolean; score: number } | null {
  let best: { ok: boolean; prefix: boolean; score: number } | null = null;
  for (const field of [opt.provider, opt.label, opt.value]) {
    const got = matchScore(field, query);
    if (!got.ok) continue;
    if (!best || (got.prefix && !best.prefix) || (got.prefix === best.prefix && got.score > best.score)) best = got;
  }
  return best;
}

function matchScore(text: string, query: string): { ok: boolean; prefix: boolean; score: number } {
  const hay = normalizeSearch(text);
  const needle = normalizeSearch(query);
  if (!needle) return { ok: true, prefix: true, score: 0 };
  if (hay.startsWith(needle)) return { ok: true, prefix: true, score: 1000 };
  let pos = 0;
  let score = 0;
  let last = -1;
  for (const ch of needle) {
    const found = hay.indexOf(ch, pos);
    if (found < 0) return { ok: false, prefix: false, score: 0 };
    score += found === last + 1 ? 5 : 1;
    last = found;
    pos = found + 1;
  }
  return { ok: true, prefix: false, score };
}

export function ModelPicker({
  id,
  value,
  onChange,
  models,
  allowDefault,
  defaultLabel = "default（跟随全局默认模型）",
  placeholder = "请选择模型",
  disabled,
  compact,
  ariaLabel = "选择模型",
}: {
  id?: string;
  value: string;
  onChange: (value: string) => void;
  models: ModelListItem[];
  allowDefault?: boolean;
  defaultLabel?: string;
  placeholder?: string;
  disabled?: boolean;
  compact?: boolean;
  ariaLabel?: string;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const selected = useMemo(() => {
    const raw = (value || "").trim();
    if (!raw || raw === "default") return null;
    return models.find((m) => m.ref === raw) || models.find((m) => m.id === raw) || null;
  }, [models, value]);

  const options = useMemo<PickerOption[]>(() => {
    const list: PickerOption[] = [];
    if (allowDefault) {
      list.push({ value: "default", label: defaultLabel, provider: "默认", hint: "新会话/未单独指定时使用全局默认模型", item: null, order: -1 });
    }
    models.forEach((m, idx) => {
      list.push({
        value: m.ref,
        label: m.displayName,
        provider: m.providerName,
        hint: fmtContext(m.contextWindow) + (m.inputModalities.indexOf("image") >= 0 ? " · 图片" : "") + (Object.keys(m.reasoningEfforts).length > 0 ? " · 推理档位" : ""),
        item: m,
        order: idx,
      });
    });
    return list;
  }, [models, allowDefault, defaultLabel]);

  const filtered = useMemo(() => {
    const groups = new Map<string, PickerOption[]>();
    const order: string[] = [];
    for (const opt of options) {
      const matched = optionScore(opt, query);
      if (!matched) continue;
      if (!groups.has(opt.provider)) {
        groups.set(opt.provider, []);
        order.push(opt.provider);
      }
      groups.get(opt.provider)!.push(opt);
    }
    const flat: PickerOption[] = [];
    for (const provider of order) {
      const rows = groups.get(provider)!;
      rows.sort((a, b) => {
        const sa = optionScore(a, query) || { ok: true, prefix: false, score: 0 };
        const sb = optionScore(b, query) || { ok: true, prefix: false, score: 0 };
        if (sa.prefix !== sb.prefix) return sa.prefix ? -1 : 1;
        if (sa.score !== sb.score) return sb.score - sa.score;
        return a.order - b.order;
      });
      flat.push(...rows);
    }
    return flat;
  }, [options, query]);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActive(0);
    const timer = window.setTimeout(() => {
      try { inputRef.current?.focus(); } catch { /* ignore */ }
    }, 0);
    return () => window.clearTimeout(timer);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    if (active >= filtered.length) setActive(filtered.length > 0 ? filtered.length - 1 : 0);
  }, [filtered.length, active, open]);

  const choose = (next: string) => {
    onChange(next);
    setOpen(false);
  };

  const label = (() => {
    const raw = (value || "").trim();
    if (!raw || raw === "default") return allowDefault ? defaultLabel : placeholder;
    if (selected) return selected.providerName + " · " + selected.displayName;
    return raw + "（当前不可用）";
  })();

  const isMissing = value && value !== "default" && !selected;

  return (
    <div className={"mpicker" + (compact ? " compact" : "") + (open ? " open" : "")} ref={wrapRef}>
      <button
        id={id}
        type="button"
        className={"input mpicker-btn" + (isMissing ? " missing" : "")}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="mpicker-label">{label}</span>
        <span className="mpicker-caret" aria-hidden="true"><Icon name="chevR" size={11} /></span>
      </button>
      {open ? (
        <div className="mpicker-panel" role="listbox" aria-label={ariaLabel}>
          <input
            ref={inputRef}
            className="input mpicker-search"
            value={query}
            placeholder="搜索模型或服务商…"
            aria-label="搜索模型"
            onChange={(e) => { setQuery(e.target.value); setActive(0); }}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                setOpen(false);
                return;
              }
              if (e.key === "ArrowDown") {
                e.preventDefault();
                if (filtered.length > 0) setActive((active + 1) % filtered.length);
                return;
              }
              if (e.key === "ArrowUp") {
                e.preventDefault();
                if (filtered.length > 0) setActive((active - 1 + filtered.length) % filtered.length);
                return;
              }
              if (e.key === "Enter" || e.key === "Tab") {
                if (filtered.length > 0 && filtered[active]) {
                  e.preventDefault();
                  choose(filtered[active].value);
                }
              }
            }}
          />
          <div className="mpicker-list">
            {filtered.length === 0 ? (
              <div className="mpicker-empty">{models.length === 0 && !allowDefault ? "暂无可用模型" : "没有匹配的模型"}</div>
            ) : (
              (() => {
                const rows: ReactNode[] = [];
                let lastProvider = "";
                filtered.forEach((opt, idx) => {
                  if (opt.provider !== lastProvider) {
                    rows.push(<div key={"g-" + opt.provider} className="mpicker-group">{opt.provider}</div>);
                    lastProvider = opt.provider;
                  }
                  const isSelected = opt.value === value || (opt.item && selected && opt.item.ref === selected.ref);
                  rows.push(
                    <button
                      key={opt.value}
                      type="button"
                      role="option"
                      aria-selected={!!isSelected}
                      data-idx={idx}
                      className={"mpicker-item" + (idx === active ? " active" : "") + (isSelected ? " selected" : "")}
                      onMouseEnter={() => setActive(idx)}
                      onClick={() => choose(opt.value)}
                    >
                      <span className="mpicker-check" aria-hidden="true">{isSelected ? <Icon name="check" size={12} /> : null}</span>
                      <span className="mpicker-name">
                        <span className="mpicker-title">{opt.label}</span>
                        <span className="mpicker-hint">{opt.item ? (opt.item.id !== opt.label ? opt.item.id + " · " : "") + opt.hint : opt.hint}</span>
                      </span>
                    </button>,
                  );
                });
                return rows;
              })()
            )}
          </div>
          {isMissing ? <div className="mpicker-foot">当前保存的模型不在目录里；请重新选择，或在设置 → 模型配置中恢复该模型。</div> : null}
        </div>
      ) : null}
    </div>
  );
}
