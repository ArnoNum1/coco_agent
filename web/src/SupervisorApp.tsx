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
                  发给主管
                </button>
                <button className="btn ghost sm" type="button" onClick={() => setOpen(false)}>
                  先不改
                </button>
              </div>
            </div>
          ) : null}
        </>
      ) : (
        <div className="sup-card-note">主管会按这个方案派活；干完了会先用大白话向你汇报。</div>
      )}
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
                  让主管返工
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
      ? "执行工人正在干活"
      : worker.status === "stopped"
        ? "执行工人已停止"
        : worker.status === "failed"
          ? "执行工人执行失败"
          : "工人已经干完了";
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
            "工人刚开始，正在读代码…"
          )}
        </div>
      ) : null}
      {worker.status === "stopped" ? <div className="sup-worker-line">老板叫停了；要改方案或继续，直接告诉主管就行。</div> : null}
      {worker.status === "failed" ? <div className="sup-worker-line danger">出错了：{worker.error || "未知错误"}</div> : null}
      {worker.status === "done" ? <div className="sup-worker-line">主管正在把结果翻成大白话…</div> : null}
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
          <div className="sup-card-kicker">工人申请动手 · 等你点头</div>
          <div className="sup-card-title">工人想执行一步操作</div>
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
      <div className="sup-card-note">只允许这一次；拒绝后工人会换一种做法，或者把情况汇报给主管。</div>
    </div>
  );
}

function Welcome() {
  return (
    <div className="sup-welcome">
      <div className="sup-welcome-avatar">
        <Avatar text="管" color="#b85c38" />
      </div>
      <h2>我是你的项目主管</h2>
      <p>你只管用大白话说要做什么。我先跟你把事对齐，你点「按这个做」之后，我再去派活；干完用人话向你汇报。</p>
      <div className="sup-welcome-steps">
        <span>① 你说目标</span>
        <Icon name="chevR" size={11} />
        <span>② 我出对齐卡</span>
        <Icon name="chevR" size={11} />
        <span>③ 你点“按这个做”</span>
        <Icon name="chevR" size={11} />
        <span>④ 我派活并汇报</span>
      </div>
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
  const [workspaceMenuOpen, setWorkspaceMenuOpen] = useState(false);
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

  const switchWorkspace = (workspaceId: string) => {
    setWorkspaceMenuOpen(false);
    if (!state || workspaceId === state.active_workspace_id) return;
    void run(
      "workspace",
      async () => {
        const next = await supApi.activateWorkspace(workspaceId);
        setDraft("");
        setDetailsOpen(false);
        setSettingsOpen(false);
        setModelSettingsOpen(false);
        api.models().then(setModels).catch(() => {});
        return next;
      },
      "已切换工作空间",
    );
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
      setWorkspaceMenuOpen(false);
      setAddWorkspaceOpen(false);
      api.models().then(setModels).catch(() => {});
      showToast("已添加工作空间「" + next.workspace.name + "」");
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
      ? "工人正在干活… 等它完成，或点上面的「停下」。"
      : thinking
        ? "主管正在想…"
        : task?.status === "done"
          ? "这个任务完成了；直接输入新目标就会开一个新任务。"
          : !task || task.status === "aligning"
            ? "跟主管说你想做什么……（Enter 发送，Shift+Enter 换行）"
            : task.status === "awaiting_approval"
              ? "还有要改的？直接告诉主管……"
              : "还有别的要求？直接告诉主管……";

  return (
    <div className="sup-page">
      <aside className="sup-side">
        <div className="sup-brand">
          <span className="sup-logo" aria-hidden="true">
            <svg viewBox="0 0 28 28" width="26" height="26">
              <rect x="2" y="2" width="24" height="24" rx="8" fill="#b85c38" />
              <circle cx="11" cy="12" r="4.2" fill="#fbf6ee" />
              <circle cx="17.4" cy="16.4" r="4.2" fill="#fbf6ee" fillOpacity=".78" stroke="#b85c38" strokeWidth="1.4" />
            </svg>
          </span>
          <div>
            <div className="sup-brand-name">CoCo_Agent</div>
            <div className="sup-brand-sub">主管式协作</div>
          </div>
        </div>
        <div className="sup-wsbar">
          <button
            className="sup-wspicker"
            type="button"
            disabled={demo}
            aria-haspopup="menu"
            aria-expanded={workspaceMenuOpen}
            onClick={() => setWorkspaceMenuOpen((v) => !v)}
            title={demo ? "演示模式" : state.workspace.root || state.workspace.name}
          >
            <span className="sup-wsicon"><Icon name="folder" size={15} /></span>
            <span className="sup-wsinfo">
              <span className="sup-wskicker">工作空间</span>
              <span className="sup-ws-name">{demo ? "演示模式" : state.workspace.name}</span>
            </span>
            {!demo ? (
              <span className={"sup-wschev" + (workspaceMenuOpen ? " open" : "")}>
                <Icon name="chevR" size={12} />
              </span>
            ) : null}
          </button>
          {!demo ? (
            <button
              className="sup-iconbtn sup-wsadd"
              type="button"
              aria-label="新增工作空间"
              title="新增工作空间"
              onClick={() => {
                setWorkspaceMenuOpen(false);
                setAddWorkspaceOpen(true);
              }}
            >
              <Icon name="plus" size={15} />
            </button>
          ) : null}
          {workspaceMenuOpen && !demo ? (
            <>
              <div className="sup-wsbackdrop" onClick={() => setWorkspaceMenuOpen(false)} />
              <div className="sup-wsmenu" role="menu" aria-label="切换工作空间">
                <div className="sup-wsmenu-head">切换工作空间</div>
                {(state.workspaces || []).map((w) => (
                  <button
                    key={w.id}
                    className={"sup-wsitem" + (w.id === state.active_workspace_id ? " active" : "")}
                    type="button"
                    role="menuitemradio"
                    aria-checked={w.id === state.active_workspace_id}
                    onClick={() => switchWorkspace(w.id)}
                  >
                    <span className="sup-wsitem-check">
                      {w.id === state.active_workspace_id ? <Icon name="check" size={12} /> : null}
                    </span>
                    <span className="sup-wsitem-text">
                      <span className="sup-wsitem-name">{w.name}</span>
                      <span className="sup-wsitem-path" title={w.path}>{w.path}</span>
                    </span>
                  </button>
                ))}
                <button
                  className="sup-wsitem add"
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setWorkspaceMenuOpen(false);
                    setAddWorkspaceOpen(true);
                  }}
                >
                  <span className="sup-wsitem-check"><Icon name="plus" size={12} /></span>
                  <span className="sup-wsitem-text"><span className="sup-wsitem-name">新增工作空间…</span></span>
                </button>
              </div>
            </>
          ) : null}
        </div>
        <button className="sup-newbtn" type="button" disabled={demo || busy !== null || thinking} onClick={() => void run("new", () => supApi.newTask())}>
          <Icon name="plus" size={14} /> 新任务
        </button>
        <div className="sup-tasklist" aria-label="历史任务">
          {state.tasks.map((t) => (
            <button
              key={t.id}
              className={"sup-taskitem" + (task && t.id === task.id ? " active" : "")}
              type="button"
              disabled={busy !== null && busy !== "switch"}
              onClick={() => {
                if (task && t.id === task.id) return;
                void run("switch", () => supApi.activate(t.id));
              }}
            >
              <span className={"sup-taskdot " + t.status}>{t.working ? <span className="spin" /> : null}</span>
              <span className="sup-taskinfo">
                <span className="sup-tasktitle">{t.title}</span>
                <span className="sup-tasksub">{statusLabel(t.status)}</span>
              </span>
            </button>
          ))}
          {state.tasks.length === 0 ? <div className="sup-notasks">还没有任务。在右边跟主管说点什么吧。</div> : null}
        </div>
        <div className="sup-sidefoot">
          <span className="sup-wsname" title={state.workspace.root || state.workspace.name}>
            {demo ? "演示模式" : state.workspace.root || state.workspace.name}
          </span>
          <button className="sup-iconbtn" type="button" aria-label="设置" title="主管设置" onClick={openSettings}>
            <Icon name="settings" size={16} />
          </button>
        </div>
      </aside>

      <main className="sup-main">
        <header className="sup-top">
          <div className="sup-top-main">
            <h1>{task ? task.title : "新任务"}</h1>
            {task ? <StatusPill status={task.status} /> : null}
            {state.thinking ? (
              <span className="sup-thinking">
                <span className="spin" /> 主管思考中
              </span>
            ) : null}
            {workerWorking ? (
              <span className="sup-thinking">
                <span className="spin" /> 工人干活中
              </span>
            ) : null}
          </div>
        </header>

        {demo ? (
          <div className="sup-banner demo">
            <Icon name="info" size={14} />
            <span>演示模式：只展示界面示例，不会调用模型或改文件；配置模型后可体验完整流程。</span>
          </div>
        ) : null}
        {!demo && !state.model_configured ? (
          <div className="sup-banner warn">
            <Icon name="alert" size={14} />
            <span>还没有配置模型，主管暂时没法说话。</span>
            <button className="sup-linkbtn" type="button" onClick={openModelSettings}>
              去配置模型
            </button>
          </div>
        ) : null}

        <section className="sup-chat" ref={chatRef} aria-label="老板与主管对话">
          {!task ? (
            <Welcome />
          ) : (
            <>
              {task.messages.length === 0 && !task.thinking ? (
                <div className="sup-empty-task">跟主管说说你想做什么吧。</div>
              ) : null}
              {task.messages.map((m) =>
                m.sender === "system" ? (
                  <div className="sup-sysline" key={m.id}>
                    {m.text}
                  </div>
                ) : (
                  <div className={"sup-msg " + m.sender} key={m.id}>
                    {m.sender === "supervisor" ? <Avatar text="管" color="#b85c38" /> : null}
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
                    void run("stop", () => supApi.stop(task.id), "已停止执行工人");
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
                  <Avatar text="管" color="#b85c38" />
                  <div className="sup-bubble sup-thinking-bubble">
                    <span className="spin" /> {worker && worker.status === "done" && !result && !card ? "主管正在整理结果…" : "主管正在想…"}
                  </div>
                </div>
              ) : null}
            </>
          )}
        </section>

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
          <div className="sup-foot-hint">Enter 发送 · Shift+Enter 换行 · 你点头之前主管不会派活</div>
        </footer>
      </main>

      {detailsOpen && worker ? <WorkerDetailsModal worker={worker} onClose={() => setDetailsOpen(false)} /> : null}
      {settingsOpen ? (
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
        <AddWorkspaceModal onClose={() => setAddWorkspaceOpen(false)} onSubmit={createWorkspace} />
      ) : null}
      {toast ? (
        <div className="toast" key={toast.id}>
          {toast.msg}
        </div>
      ) : null}
    </div>
  );
}
