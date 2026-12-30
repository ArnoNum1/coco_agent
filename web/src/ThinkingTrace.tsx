import { useEffect, useState } from "react";
import type { SupThinkingStep } from "./supervisorTypes";

function tailText(text: string, limit = 640): string {
  const clean = (text || "").trim();
  if (clean.length <= limit) return clean;
  return "…" + clean.slice(-limit);
}

export function ThinkingTrace({
  thinking,
  steps = [],
  reasoning = "",
  elapsedMs = 0,
}: {
  thinking: boolean;
  steps?: SupThinkingStep[];
  reasoning?: string;
  elapsedMs?: number;
}) {
  const [seconds, setSeconds] = useState(Math.max(0, Math.floor((elapsedMs || 0) / 1000)));

  useEffect(() => {
    if (!thinking) {
      setSeconds(Math.max(0, Math.floor((elapsedMs || 0) / 1000)));
      return;
    }
    const started = Date.now() - (elapsedMs || 0);
    const timer = window.setInterval(() => {
      setSeconds(Math.max(0, Math.floor((Date.now() - started) / 1000)));
    }, 250);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [thinking]);

  if (!thinking && steps.length === 0 && !reasoning.trim()) return null;

  const cleanReasoning = (reasoning || "").trim();
  const visibleSteps = thinking ? steps.slice(-4) : steps;

  if (!thinking) {
    return (
      <details className="sup-thought done">
        <summary className="sup-thought-summary">
          <span>思考过程</span>
          {seconds > 0 ? <span className="sup-thought-time">{seconds}s</span> : null}
        </summary>
        <div className="sup-thought-content">
          {cleanReasoning ? <div className="sup-thought-reason">{cleanReasoning}</div> : null}
          {visibleSteps.length > 0 ? (
            <ul className="sup-thought-steps">
              {visibleSteps.map((step, idx) => (
                <li key={step.id || idx} className={"sup-thought-step " + (step.kind || "")}>
                  <span className="sup-thought-dot" />
                  <span>{step.text}</span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </details>
    );
  }

  return (
    <div className="sup-thought live" role="status" aria-live="polite">
      <div className="sup-thought-head">
        <span className="spin" />
        <span className="sup-thought-title">CoCo 正在思考</span>
        <span className="sup-thought-time">{seconds}s</span>
      </div>
      {cleanReasoning ? <div className="sup-thought-reason">{tailText(cleanReasoning)}</div> : null}
      {visibleSteps.length > 0 ? (
        <ul className="sup-thought-steps">
          {visibleSteps.map((step, idx) => (
            <li key={step.id || idx} className={"sup-thought-step " + (step.kind || "")}>
              <span className="sup-thought-dot" />
              <span>{step.text}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
