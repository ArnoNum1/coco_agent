import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { ComposerModelBar } from "./ComposerModelBar";
import { errText } from "./format";
import { Avatar, Icon } from "./icons";
import { MarkdownView } from "./markdown";
import { ModelSetupModal } from "./ModelSetupModal";
import { supApi } from "./supervisorApi";
import { fmtClock, statusLabel, toolLabel } from "./supervisorLabels";
import type {
  SupApproval,
  SupCard,
  SupResult,
  SupSettings,
  SupState,
  SupTaskStatus,
  SupTaskView,
  SupWorker,
} from "./supervisorTypes";
import type { ModelCatalog, ModelSettings } from "./types";
import { AddWorkspaceModal, SupervisorSettingsModal, WorkerDetailsModal } from "./SupervisorModals";
import { WorkspaceTree } from "./WorkspaceTree";

function StatusPill({ status }: { status: SupTaskStatus }) {
  return <span className={"sup-status " + status}>{statusLabel(status)}</span>;
}

function AlignmentCard({
  card,
  demo,
  blocked,
  onApprove,
  onFeedback,
  onAsk,
}: {
  card: SupCard;
  demo: boolean;
  blocked: boolean;
  onApprove: () => void;
  onFeedback: (text: string, kind: "revise" | "rework") => void | Promise<void>;
  onAsk: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const pending = card.status === "pending";
  const disabled = demo || blocked;
  const submit = async () => {
    const clean = text.trim();
    if (!clean || disabled) return;
    await onFeedback(clean, "revise");
    setOpen(false);
    setText("");
  };
  return (
    <div className={"sup-card align-card" + (pending ? "" : " approved")}>
      <div className="sup-card-head">
        <div>
          <div className="sup-card-kicker">对齐方案 · {pending ? "等你拍板" : "已批准"}</div>
          <div className="sup-card-title">{pending ? "先跟你对一下" : "方案已批准"}</div>
        </div>
        <span className={"sup-badge " + (pending ? "pending" : "ok")}>{pending ? "待你确认" : "已批准"}</span>
      </div>
      <div className="sup-card-section">
        <div className="sup-section-label">我的理解</div>
        <div className="sup-section-text">{card.understanding || "（无）"}</div>
      </div>
      <div className="sup-card-section">
        <div className="sup-section-label">打算怎么做</div>
        <div className="sup-plan-box">
          <MarkdownView text={card.plan || "（无）"} />
        </div>
      </div>
      <div className="sup-card-section">
        <div className="sup-section-label">风险与影响</div>
        <div className="sup-section-text">{card.risks || "（无）"}</div>
      </div>
      {card.questions && card.questions.length > 0 ? (
        <div className="sup-card-section">
          <div className="sup-section-label">需要你拍板</div>
          <ul className="sup-questions">
            {card.questions.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {pending ? (
        <>
          <div className="sup-card-actions">
            <button className="btn primary" type="button" disabled={disabled} onClick={onApprove} title={demo ? "演示模式仅展示界面" : undefined}>
              按这个做
            </button>
            <button className={"btn ghost" + (open ? " active" : "")} type="button" disabled={disabled} onClick={() => setOpen((v) => !v)}>
              再改改
            </button>
            <button className="sup-linkbtn" type="button" disabled={demo} onClick={onAsk}>
              还有个问题
            </button>
          </div>
          {open ? (
            <div className="sup-feedback">
              <textarea
                className="input"
                rows={2}
                value={text}
                disabled={disabled}
                onChange={(e) => setText(e.target.value)}
                placeholder="哪里不对？用大白话告诉我，比如：别动登录页，只修掉线。"
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void submit();
                  }
                }}
              />
              <div className="sup-feedback-actions">
                <button className="btn primary sm" type="button" disabled={disabled || !text.trim()} onClick={() => void submit()}>
                  发给 CoCo
                </button>
                <button className="btn ghost sm" type="button" onClick={() => setOpen(false)}>
                  先不改
                </button>
              </div>
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function ResultCard({
  result,
  demo,
  blocked,
  hasWorker,
  onAccept,
  onFeedback,
  onDetails,
}: {
  result: SupResult;
  demo: boolean;
  blocked: boolean;
  hasWorker: boolean;
  onAccept: () => void;
  onFeedback: (text: string, kind: "revise" | "rework") => void | Promise<void>;
  onDetails: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const pending = result.status === "pending";
  const disabled = demo || blocked;
  const submit = async () => {
    const clean = text.trim();
    if (!clean || disabled) return;
    await onFeedback(clean, "rework");
    setOpen(false);
    setText("");
  };
  return (
    <div className={"sup-card result-card" + (pending ? "" : " accepted")}>
      <div className="sup-card-head">
        <div>
          <div className="sup-card-kicker">结果汇报 · {pending ? "等你验收" : "已验收"}</div>
          <div className="sup-card-title">{result.conclusion || "（没有结论）"}</div>
        </div>
        <span className={"sup-badge " + (pending ? "pending" : "ok")}>{pending ? "待验收" : "已验收"}</span>
      </div>
      <div className="sup-result-grid">
        <div className="sup-card-section">
          <div className="sup-section-label">做了什么</div>
          <div className="sup-section-text">{result.done || "（无）"}</div>
        </div>
        <div className="sup-card-section">
          <div className="sup-section-label">验证结果</div>
          <div className="sup-section-text">{result.verification || "（无）"}</div>
        </div>
        <div className="sup-card-section">
          <div className="sup-section-label">剩余风险</div>
          <div className="sup-section-text">{result.risks || "（无）"}</div>
        </div>
        {result.next_step ? (
          <div className="sup-card-section">
            <div className="sup-section-label">下一步建议</div>
            <div className="sup-section-text">{result.next_step}</div>
          </div>
        ) : null}
      </div>
      {pending ? (
        <>
          <div className="sup-card-actions">
            <button className="btn primary" type="button" disabled={disabled} onClick={onAccept} title={demo ? "演示模式仅展示界面" : undefined}>
              验收通过
            </button>
            <button className={"btn ghost" + (open ? " active" : "")} type="button" disabled={disabled} onClick={() => setOpen((v) => !v)}>
              返工
            </button>
            {hasWorker ? (
              <button className="sup-linkbtn" type="button" onClick={onDetails}>
                查看干活详情
              </button>
            ) : null}
          </div>
          {open ? (
            <div className="sup-feedback">
              <textarea
                className="input"
                rows={2}
                value={text}
                disabled={disabled}
                onChange={(e) => setText(e.target.value)}
                placeholder="哪里不满意？告诉我怎么返工，比如：再加一条测试，别动缓存。"
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void submit();
                  }
                }}
              />
              <div className="sup-feedback-actions">
                <button className="btn primary sm" type="button" disabled={disabled || !text.trim()} onClick={() => void submit()}>
                  让 CoCo 返工
                </button>
                <button className="btn ghost sm" type="button" onClick={() => setOpen(false)}>
                  先不返工
                </button>
              </div>
            </div>
          ) : null}
        </>
      ) : (
        <div className="sup-card-actions">
          {hasWorker ? (
            <button className="sup-linkbtn" type="button" onClick={onDetails}>
              查看干活详情
            </button>
          ) : null}
        </div>
      )}
    </div>
  );
}

function WorkerCard({
  worker,
  demo,
  blocked,
  onStop,
  onDetails,
}: {
  worker: SupWorker;
  demo: boolean;
  blocked: boolean;
  onStop: () => void;
  onDetails: () => void;
}) {
  const latest = worker.steps.length > 0 ? worker.steps[worker.steps.length - 1] : null;
  const working = worker.status === "working";
  const title =
    worker.status === "working"
      ? "worker 正在干活"
      : worker.status === "stopped"
        ? "worker 已停止"
        : worker.status === "failed"
          ? "worker 执行失败"
          : "worker 已经干完了";
  return (
    <div className={"sup-worker-card " + worker.status}>
      <div className="sup-worker-head">
        <div className="sup-worker-title">
          {working ? <span className="spin" /> : <Icon name={worker.status === "failed" ? "alert" : "check"} size={13} />}
          <span>{title}</span>
          {working ? <span className="sup-worker-count">第 {worker.steps.length} 步</span> : null}
        </div>
        <div className="sup-worker-actions">
          <button className="btn ghost sm" type="button" onClick={onDetails}>
            查看详情
          </button>
          {working ? (
            <button className="btn danger sm" type="button" disabled={demo || blocked} onClick={onStop}>
              停下
            </button>
          ) : null}
        </div>
      </div>
      {working ? (
        <div className="sup-worker-line">
          {latest ? (
            <>
              最近动作：{toolLabel(latest.tool)} {latest.args ? "· " + latest.args : ""}
            </>
          ) : (
            "worker 刚开始，正在读代码…"
          )}
        </div>
      ) : null}
      {worker.status === "failed" ? <div className="sup-worker-line danger">出错了：{worker.error || "未知错误"}</div> : null}
      {worker.status === "done" ? <div className="sup-worker-line">CoCo 正在把结果翻成大白话…</div> : null}
    </div>
  );
}

function ApprovalCard({
  approval,
  demo,
  blocked,
  onDecision,
}: {
  approval: SupApproval;
  demo: boolean;
  blocked: boolean;
  onDecision: (decision: "approved" | "rejected") => void;
}) {
  const tool = approval.tool || "";
  const detail = approval.detail || "";
  return (
    <div className="sup-card approval-card">
      <div className="sup-card-head">
        <div>
          <div className="sup-card-kicker">worker 申请动手 · 等你点头</div>
          <div className="sup-card-title">worker 想执行一步操作</div>
        </div>
        <span className="sup-badge pending">待你批准</span>
      </div>
      <div className="sup-card-section">
        <div className="sup-section-text">
          {tool ? toolLabel(tool) : "操作"}：{detail || "（无详情）"}
        </div>
      </div>
      <div className="sup-card-actions">
        <button className="btn primary" type="button" disabled={demo || blocked} onClick={() => onDecision("approved")}>
          允许一次
        </button>
        <button className="btn danger" type="button" disabled={demo || blocked} onClick={() => onDecision("rejected")}>
          拒绝
        </button>
      </div>
    </div>
  );
}

function WelcomeArt() {
  return (
      <div className="sup-welcome-art" aria-hidden="true">
        <svg viewBox="0 0 480 190" role="presentation">
          <defs>
            <filter id="sup-art-shadow" x="-20%" y="-20%" width="140%" height="160%">
              <feDropShadow dx="0" dy="10" stdDeviation="10" floodColor="#2a1912" floodOpacity="0.16" />
            </filter>
            <clipPath id="sup-art-lens">
              <circle cx="128" cy="102" r="54" />
            </clipPath>
          </defs>
          <line x1="24" y1="102" x2="465" y2="102" stroke="#b4492f" strokeWidth="1.5" />
          <rect x="15" y="97.5" width="9" height="9" rx="1" fill="#b4492f" />
          <rect x="456" y="97.5" width="9" height="9" rx="1" fill="#b4492f" />
          <circle cx="128" cy="102" r="54" fill="#b4492f" />
          <circle cx="184" cy="102" r="54" fill="#e9c9bb" fillOpacity="0.86" clipPath="url(#sup-art-lens)" />
          <circle cx="184" cy="102" r="54" fill="none" stroke="#b4492f" strokeWidth="1.6" />
          <circle cx="72" cy="48" r="7.5" fill="#5c8267" />
          <g filter="url(#sup-art-shadow)">
            <rect x="306" y="34" width="128" height="126" rx="24" fill="#fbf9f2" />
          </g>
          <rect x="326" y="58" width="66" height="8" rx="4" fill="#2a1912" />
          <rect x="326" y="78" width="88" height="8" rx="4" fill="#e4dacb" />
          <rect x="326" y="96" width="76" height="8" rx="4" fill="#e4dacb" />
          <rect x="326" y="114" width="50" height="8" rx="4" fill="#e4dacb" />
          <rect x="326" y="132" width="46" height="14" rx="7" fill="#b4492f" />
          <circle cx="412" cy="62" r="4.5" fill="#5c8267" />
          <circle cx="412" cy="78" r="4.5" fill="#2a1912" />
        </svg>
      </div>
  );
}

function Welcome() {
  return (
    <div className="sup-welcome">
      <WelcomeArt />
      <h2>我是 CoCo</h2>
      <p>你只管用大白话说要做什么。我先跟你把事对齐，你点「按这个做」之后，我再去派活；干完用人话向你汇报。</p>
    </div>
  );
}

function NoWorkspaceWelcome({ onPick }: { onPick: () => void }) {
  return (
    <div className="sup-welcome">
      <WelcomeArt />
      <h2>选择工作空间</h2>
      <button className="btn primary sup-ws-cta" type="button" onClick={onPick}>
        <Icon name="folder" size={15} /> 选择文件夹
      </button>
    </div>
  );
}

export default function SupervisorApp() {
  const [state, setState] = useState<SupState | null>(null);
  const [loadError, setLoadError] = useState("");
  const [models, setModels] = useState<ModelSettings | null>(null);
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<{ id: number; msg: string } | null>(null);
  const toastSeq = useRef(0);
  const [draft, setDraft] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [modelSettingsOpen, setModelSettingsOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [collapsedWorkspaces, setCollapsedWorkspaces] = useState<Record<string, boolean>>({});
  const [addWorkspaceOpen, setAddWorkspaceOpen] = useState(false);
  const [savingSettings, setSavingSettings] = useState(false);
  const pendingRef = useRef(false);
  const chatRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);

  const showToast = useCallback((msg: string) => {
    toastSeq.current += 1;
    setToast({ id: toastSeq.current, msg });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 2800);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const loadSnapshot = useCallback(() => {
    supApi
      .snapshot()
      .then((s) => {
        setState(s);
        setLoadError("");
      })
      .catch((e) => {
        setLoadError(errText(e));
      });
  }, []);

  useEffect(() => {
    loadSnapshot();
    api.models().then(setModels).catch(() => {});
    api.modelsCatalog().then(setCatalog).catch(() => {});
  }, [loadSnapshot]);

  useEffect(() => {
    let stopped = false;
    let ws: WebSocket | null = null;
    let timer = 0;
    let retry = 0;
    const connect = () => {
      if (stopped) return;
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(proto + "://" + window.location.host + "/ws/supervisor");
      ws.onopen = () => {
        if (!stopped) retry = 0;
      };
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(String(ev.data)) as { type?: string; state?: SupState };
          if (msg.type === "snapshot" && msg.state) setState(msg.state);
        } catch {
          /* ignore malformed frames */
        }
      };
      ws.onclose = () => {
        if (stopped) return;
        retry += 1;
        timer = window.setTimeout(connect, Math.min(5000, 700 * retry));
      };
      ws.onerror = () => {
        try {
          ws?.close();
        } catch {
          /* ignore */
        }
      };
    };
    connect();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      try {
        ws?.close();
      } catch {
        /* ignore */
      }
    };
  }, []);

  const task: SupTaskView | null = state?.task ?? null;
  const demo = Boolean(state?.workspace.demo);
  const hasWorkspace = demo || Boolean(state?.workspace.id);
  const thinking = Boolean(state?.thinking) || busy === "message" || busy === "approve" || busy === "feedback";
  const workerWorking = task?.worker?.status === "working";
  const blocked = demo || busy !== null || Boolean(state?.thinking);
  const composerBlocked = demo || thinking || busy !== null || workerWorking;

  useEffect(() => {
    const el = chatRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [
    task?.id,
    task?.messages.length,
    task?.card?.id,
    task?.card?.status,
    task?.worker?.status,
    task?.worker?.steps.length,
    task?.result?.id,
    task?.result?.status,
    task?.thinking,
    task?.pending_approval?.id,
  ]);

  useEffect(() => {
    setDetailsOpen(false);
  }, [task?.id]);

  useEffect(() => {
    if (demo) return;
    let timer = 0;
    const onFocus = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        if (pendingRef.current) return;
        supApi
          .scanWorkspaces()
          .then((next) => setState(next))
          .catch(() => {});
      }, 250);
    };
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [demo]);

  const run = useCallback(
    async (key: string, fn: () => Promise<SupState>, okMessage?: string) => {
      if (pendingRef.current) return;
      pendingRef.current = true;
      setBusy(key);
      try {
        const next = await fn();
        setState(next);
        if (okMessage) showToast(okMessage);
      } catch (e) {
        showToast(errText(e));
        try {
          setState(await supApi.snapshot());
        } catch {
          /* keep current view */
        }
      } finally {
        pendingRef.current = false;
        setBusy(null);
      }
    },
    [showToast],
  );

  const send = async () => {
    const text = draft.trim();
    if (!text || composerBlocked) return;
    setDraft("");
    await run("message", () => supApi.message(text, task?.id));
  };

  const openSettings = () => {
    api.models().then(setModels).catch(() => {});
    setSettingsOpen(true);
  };

  const openModelSettings = () => {
    api.models().then(setModels).catch(() => {});
    api.modelsCatalog().then(setCatalog).catch(() => {});
    setModelSettingsOpen(true);
  };

  const closeModelSettings = () => {
    setModelSettingsOpen(false);
    loadSnapshot();
    api.models().then(setModels).catch(() => {});
  };

  const backToSettings = () => {
    setModelSettingsOpen(false);
    loadSnapshot();
    api.models().then(setModels).catch(() => {});
    api.modelsCatalog().then(setCatalog).catch(() => {});
    setSettingsOpen(true);
  };

  const saveSettings = async (patch: Partial<SupSettings>) => {
    setSavingSettings(true);
    try {
      const next = await supApi.saveSettings(patch);
      setState(next);
      setSettingsOpen(false);
      showToast("设置已保存");
    } catch (e) {
      showToast(errText(e));
    } finally {
      setSavingSettings(false);
    }
  };

  const saveAgentSettings = async (patch: Partial<SupSettings>) => {
    if (pendingRef.current) throw new Error("正在处理中，请稍候再试");
    pendingRef.current = true;
    setBusy("agentcfg");
    try {
      const next = await supApi.saveSettings(patch);
      setState(next);
      showToast("模型与思考强度已更新");
    } finally {
      pendingRef.current = false;
      setBusy(null);
    }
  };

  const expandWorkspace = (workspaceId: string) => {
    setCollapsedWorkspaces((prev) => (prev[workspaceId] ? { ...prev, [workspaceId]: false } : prev));
  };

  const toggleWorkspace = (workspaceId: string) => {
    setCollapsedWorkspaces((prev) => ({ ...prev, [workspaceId]: !prev[workspaceId] }));
  };

  const createWorkspace = async (path: string, name: string) => {
    if (demo) throw new Error("演示模式不支持新增工作空间");
    if (pendingRef.current) throw new Error("正在处理中，请稍候再试");
    pendingRef.current = true;
    setBusy("workspace");
    try {
      const next = await supApi.addWorkspace(path, name);
      setState(next);
      setDraft("");
      setDetailsOpen(false);
      setSettingsOpen(false);
      setModelSettingsOpen(false);
      setAddWorkspaceOpen(false);
      if (next.active_workspace_id) expandWorkspace(next.active_workspace_id);
      api.models().then(setModels).catch(() => {});
      showToast("已添加工作空间「" + next.workspace.name + "」");
    } finally {
      pendingRef.current = false;
      setBusy(null);
    }
  };

  const openWorkspace = (workspaceId: string) => {
    expandWorkspace(workspaceId);
    if (!state || pendingRef.current || state.active_workspace_id === workspaceId) return;
    void run("workspace", async () => {
      const next = await supApi.openWorkspace(workspaceId);
      setDraft("");
      setDetailsOpen(false);
      setSettingsOpen(false);
      setModelSettingsOpen(false);
      return next;
    });
  };

  const openConversation = (workspaceId: string, taskId: string) => {
    expandWorkspace(workspaceId);
    if (!state || pendingRef.current) return;
    if (state.active_workspace_id === workspaceId && task?.id === taskId) return;
    void run("workspace", async () => {
      const next = await supApi.openWorkspace(workspaceId, taskId);
      setDraft("");
      setDetailsOpen(false);
      setSettingsOpen(false);
      setModelSettingsOpen(false);
      return next;
    });
  };

  const createConversation = async () => {
    if (demo || !state?.active_workspace_id || busy !== null || pendingRef.current) return;
    pendingRef.current = true;
    setBusy("newtask");
    try {
      const next = await supApi.newTask();
      setState(next);
      setDraft("");
      setDetailsOpen(false);
      if (next.active_workspace_id) expandWorkspace(next.active_workspace_id);
    } catch (e) {
      showToast(errText(e));
      try {
        setState(await supApi.snapshot());
      } catch {
        /* ignore */
      }
    } finally {
      pendingRef.current = false;
      setBusy(null);
    }
  };

  const refreshWorkspaces = async (announce = false) => {
    if (demo || busy !== null || pendingRef.current) return;
    const prevCount = state?.workspaces.length ?? 0;
    pendingRef.current = true;
    setBusy("scan");
    try {
      const next = await supApi.scanWorkspaces();
      setState(next);
      if (announce) {
        const added = next.workspaces.length - prevCount;
        showToast(added > 0 ? "发现 " + added + " 个新工作空间" : "工作空间已刷新");
      }
    } catch (e) {
      if (announce) showToast(errText(e));
    } finally {
      pendingRef.current = false;
      setBusy(null);
    }
  };

  const renameWorkspace = async (workspaceId: string, name: string): Promise<boolean> => {
    if (demo) {
      showToast("演示模式不支持重命名工作空间");
      return false;
    }
    if (pendingRef.current) {
      showToast("正在处理中，请稍候再试");
      return false;
    }
    pendingRef.current = true;
    setBusy("workspace");
    try {
      const next = await supApi.renameWorkspace(workspaceId, name);
      setState(next);
      showToast("已重命名工作空间");
      return true;
    } catch (e) {
      showToast(errText(e));
      return false;
    } finally {
      pendingRef.current = false;
      setBusy(null);
    }
  };

  const deleteWorkspace = async (workspaceId: string): Promise<boolean> => {
    if (demo) {
      showToast("演示模式不支持删除工作空间");
      return false;
    }
    if (pendingRef.current) {
      showToast("正在处理中，请稍候再试");
      return false;
    }
    const wasCurrent = state?.active_workspace_id === workspaceId;
    pendingRef.current = true;
    setBusy("workspace");
    try {
      const next = await supApi.deleteWorkspace(workspaceId);
      setState(next);
      if (wasCurrent) {
        setDraft("");
        setDetailsOpen(false);
        setSettingsOpen(false);
        setModelSettingsOpen(false);
        api.models().then(setModels).catch(() => {});
        if (next.active_workspace_id) expandWorkspace(next.active_workspace_id);
      }
      showToast("已删除工作空间");
      return true;
    } catch (e) {
      showToast(errText(e));
      return false;
    } finally {
      pendingRef.current = false;
      setBusy(null);
    }
  };

  if (!state) {
    return (
      <div className="sup-page sup-loading">
        {loadError ? (
          <>
            <div className="sup-loading-msg">读取工作台失败：{loadError}</div>
            <button className="btn primary" type="button" onClick={loadSnapshot}>
              重试
            </button>
          </>
        ) : (
          <>
            <span className="spin" />
            <span>正在打开工作台…</span>
          </>
        )}
      </div>
    );
  }

  const card = task?.card ?? null;
  const result = task?.result ?? null;
  const worker = task?.worker ?? null;
  const pendingApproval = task?.pending_approval ?? null;
  const showWorkerCard = Boolean(worker && (worker.status !== "done" || !result));
  const placeholder = demo
    ? "演示模式仅展示界面；配置模型后可体验完整对话。"
    : workerWorking
      ? "worker 正在干活…"
      : thinking
        ? "CoCo 正在想…"
        : task?.status === "done"
          ? "输入新目标开启新对话…"
          : !task || task.status === "aligning"
            ? "跟 CoCo 说你想做什么……"
            : task.status === "awaiting_approval"
              ? "还有要改的？直接告诉 CoCo……"
              : "还有别的要求？直接告诉 CoCo……";

  return (
    <div className="sup-page">
      <aside className="sup-side">
        <div className="sup-brand">
          <span className="sup-logo" aria-hidden="true">
            <svg viewBox="0 0 32 32" width="32" height="32">
              <rect width="32" height="32" rx="9" fill="#fbf9f2" />
              <path d="M17.96 11.5A7 7 0 1 0 17.96 20.5" fill="none" stroke="#b4492f" strokeWidth="3.2" strokeLinecap="round" />
              <path d="M24.77 12.79A4.8 4.8 0 1 0 24.77 19.21" fill="none" stroke="#2a1912" strokeWidth="2.6" strokeLinecap="round" />
            </svg>
          </span>
          <div className="sup-brand-name">CoCo_Agent</div>
        </div>
        <button
          className="sup-newbtn"
          type="button"
          disabled={demo || busy !== null || !hasWorkspace}
          title={!hasWorkspace ? "先添加工作空间" : "开启新对话"}
          onClick={() => void createConversation()}
        >
          <Icon name="plus" size={14} /> 新对话
        </button>
        <WorkspaceTree
          workspaces={state.workspaces || []}
          activeWorkspaceId={state.active_workspace_id}
          activeTaskId={task?.id ?? null}
          demo={demo}
          collapsed={collapsedWorkspaces}
          onToggle={toggleWorkspace}
          onOpenWorkspace={openWorkspace}
          onOpenConversation={openConversation}
          onRename={renameWorkspace}
          onDelete={deleteWorkspace}
        />
        <div className="sup-sidefoot">
          {!demo ? (
            <button className="sup-wsaddbtn" type="button" disabled={busy !== null} onClick={() => setAddWorkspaceOpen(true)}>
              <Icon name="plus" size={13} /> 添加工作空间
            </button>
          ) : null}
          {!demo ? (
            <button
              className="sup-iconbtn"
              type="button"
              aria-label="刷新工作空间"
              title="刷新工作空间"
              disabled={busy !== null}
              onClick={() => void refreshWorkspaces(true)}
            >
              <Icon name="refresh" size={14} />
            </button>
          ) : null}
          <button className="sup-iconbtn" type="button" aria-label="设置" title="CoCo 设置" disabled={!hasWorkspace} onClick={openSettings}>
            <Icon name="settings" size={16} />
          </button>
        </div>
      </aside>

      <main className="sup-main">
        <header className="sup-top">
          <div className="sup-top-main">
            <h1>{!hasWorkspace ? "选择工作空间" : task ? task.title : "新对话"}</h1>
            {task && hasWorkspace ? <StatusPill status={task.status} /> : null}
            {hasWorkspace && state.thinking ? (
              <span className="sup-thinking">
                <span className="spin" /> CoCo 思考中
              </span>
            ) : null}
            {workerWorking ? (
              <span className="sup-thinking">
                <span className="spin" /> worker 干活中
              </span>
            ) : null}
          </div>
        </header>

        {demo ? (
          <div className="sup-banner demo">
            <Icon name="info" size={14} />
            <span>演示模式：仅展示界面，不会调用模型或改文件。</span>
          </div>
        ) : null}
        {!demo && hasWorkspace && !state.model_configured ? (
          <div className="sup-banner warn">
            <Icon name="alert" size={14} />
            <span>还没有配置模型</span>
            <button className="sup-linkbtn" type="button" onClick={openModelSettings}>
              去配置模型
            </button>
          </div>
        ) : null}

        <section className="sup-chat" ref={chatRef} aria-label="老板与 CoCo 对话">
          {!hasWorkspace ? (
            <NoWorkspaceWelcome onPick={() => setAddWorkspaceOpen(true)} />
          ) : !task ? (
            <Welcome />
          ) : (
            <>
              {task.messages.map((m) =>
                m.sender === "system" ? (
                  <div className="sup-sysline" key={m.id}>
                    {m.text}
                  </div>
                ) : (
                  <div className={"sup-msg " + m.sender} key={m.id}>
                    {m.sender === "supervisor" ? <Avatar text="C" color="#b4492f" /> : null}
                    <div className="sup-bubble">
                      {m.sender === "supervisor" ? <MarkdownView text={m.text} /> : <span className="sup-boss-text">{m.text}</span>}
                      <span className="sup-msg-time">{fmtClock(m.ts)}</span>
                    </div>
                    {m.sender === "boss" ? <Avatar text="你" me /> : null}
                  </div>
                ),
              )}

              {card && (card.status === "pending" || (!result && task.status !== "aligning")) ? (
                <AlignmentCard
                  key={card.id}
                  card={card}
                  demo={demo}
                  blocked={blocked}
                  onApprove={() => {
                    if (!task) return;
                    void run("approve", () => supApi.approve(task.id));
                  }}
                  onFeedback={(text, kind) => {
                    if (!task) return;
                    return run("feedback", () => supApi.feedback(text, task.id, kind));
                  }}
                  onAsk={() => composerRef.current?.focus()}
                />
              ) : null}

              {worker && showWorkerCard ? (
                <WorkerCard
                  worker={worker}
                  demo={demo}
                  blocked={blocked}
                  onStop={() => {
                    if (!task) return;
                    void run("stop", () => supApi.stop(task.id), "已停止 worker");
                  }}
                  onDetails={() => setDetailsOpen(true)}
                />
              ) : null}

              {pendingApproval ? (
                <ApprovalCard
                  approval={pendingApproval}
                  demo={demo}
                  blocked={blocked}
                  onDecision={(decision) => {
                    if (!task) return;
                    void run("approval", () => supApi.approval(task.id, pendingApproval.id, decision), decision === "approved" ? "已允许这一步" : "已拒绝这一步");
                  }}
                />
              ) : null}

              {result ? (
                <ResultCard
                  key={result.id}
                  result={result}
                  demo={demo}
                  blocked={blocked}
                  hasWorker={Boolean(worker)}
                  onAccept={() => {
                    if (!task) return;
                    void run("accept", () => supApi.accept(task.id), "已验收通过");
                  }}
                  onFeedback={(text, kind) => {
                    if (!task) return;
                    return run("feedback", () => supApi.feedback(text, task.id, kind));
                  }}
                  onDetails={() => setDetailsOpen(true)}
                />
              ) : null}

              {state.thinking || (thinking && busy !== null) ? (
                <div className="sup-msg supervisor">
                  <Avatar text="C" color="#b4492f" />
                  <div className="sup-bubble sup-thinking-bubble">
                    <span className="spin" /> {worker && worker.status === "done" && !result && !card ? "CoCo 正在整理结果…" : "CoCo 正在想…"}
                  </div>
                </div>
              ) : null}
            </>
          )}
        </section>

        {hasWorkspace ? (
          <footer className="sup-composer">
            <ComposerModelBar
            state={state}
            models={models}
            demo={demo}
            onSave={saveAgentSettings}
            onOpenSettings={openSettings}
            onOpenModelSettings={openModelSettings}
          />
          <div className="sup-inputwrap">
            <textarea
              ref={composerRef}
              value={draft}
              disabled={composerBlocked}
              rows={1}
              placeholder={placeholder}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void send();
                }
              }}
            />
              <button
                className="sup-send"
                type="button"
                aria-label="发送"
                disabled={composerBlocked || !draft.trim()}
                onClick={() => void send()}
              >
                {busy === "message" ? <span className="spin" /> : <Icon name="send" size={17} />}
              </button>
            </div>
          </footer>
        ) : null}
      </main>

      {detailsOpen && worker ? <WorkerDetailsModal worker={worker} onClose={() => setDetailsOpen(false)} /> : null}
      {settingsOpen && hasWorkspace ? (
        <SupervisorSettingsModal
          settings={state.settings}
          models={models}
          demo={demo}
          saving={savingSettings}
          onClose={() => setSettingsOpen(false)}
          onSave={(patch) => void saveSettings(patch)}
          onOpenModelSettings={openModelSettings}
        />
      ) : null}
      {modelSettingsOpen ? (
        <ModelSetupModal
          settings={models}
          demo={demo}
          catalog={catalog}
          onClose={closeModelSettings}
          onBackToSettings={backToSettings}
          onSettingsChange={(next) => setModels(next)}
          onToast={showToast}
        />
      ) : null}
      {addWorkspaceOpen ? (
        <AddWorkspaceModal
          onClose={() => setAddWorkspaceOpen(false)}
          onSubmit={createWorkspace}
          onPick={async (initial) => (await supApi.pickWorkspaceFolder(initial)).path}
        />
      ) : null}
      {toast ? (
        <div className="toast" key={toast.id}>
          {toast.msg}
        </div>
      ) : null}
    </div>
  );
}
