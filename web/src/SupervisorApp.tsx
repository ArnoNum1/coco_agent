import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { ComposerModelBar } from "./ComposerModelBar";
import { errText } from "./format";
import { Avatar, Icon } from "./icons";
import { MarkdownView } from "./markdown";
import { ModelSetupModal } from "./ModelSetupModal";
import { supApi } from "./supervisorApi";
import { fmtClock, toolLabel } from "./supervisorLabels";
import type {
  SupApproval,
  SupSettings,
  SupState,
  SupTaskView,
  SupWorker,
} from "./supervisorTypes";
import type { ModelCatalog, ModelSettings } from "./types";
import { RolePanel } from "./RolePanel";
import { AddWorkspaceModal, SupervisorSettingsModal, WorkerDetailsModal } from "./SupervisorModals";
import { ThinkingTrace } from "./ThinkingTrace";
import { WorkspaceTree } from "./WorkspaceTree";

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
  const attention = worker.status === "failed" || worker.status === "limit";
  const activity = (worker.activity || "").trim();
  const handle = worker.name ? "@" + worker.name : "worker";
  const title =
    worker.status === "working"
      ? handle + " 正在干活"
      : worker.status === "stopped"
        ? handle + " 已停止"
        : worker.status === "failed"
          ? handle + " 执行失败"
          : worker.status === "limit"
            ? handle + " 达到步数上限"
            : handle + " 已经干完了";
  return (
    <div className={"sup-worker-card " + worker.status} data-worker-name={worker.name || ""}>
      <div className="sup-worker-head">
        <div className="sup-worker-title">
          {working ? <span className="spin" /> : <Icon name={attention ? "alert" : "check"} size={13} />}
          <span>{title}</span>
          {worker.role_name ? <span className="sup-worker-role">{worker.role_name}</span> : null}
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
          {activity ? (
            <>{activity}</>
          ) : latest ? (
            <>
              最近动作：{toolLabel(latest.tool)} {latest.args ? "· " + latest.args : ""}
            </>
          ) : (
            handle + " 刚开始，正在读代码…"
          )}
        </div>
      ) : null}
      {worker.status === "failed" ? <div className="sup-worker-line danger">出错了：{worker.error || "未知错误"}</div> : null}
      {worker.status === "limit" ? (
        <div className="sup-worker-line danger">{worker.error || "达到步数上限，工作可能没做完"}</div>
      ) : null}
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
  const handle = approval.worker_name ? "@" + approval.worker_name : "worker";
  const rolePart = approval.worker_role ? "（" + approval.worker_role + "）" : "";
  return (
    <div className="sup-card approval-card" data-worker-name={approval.worker_name || ""}>
      <div className="sup-card-head">
        <div>
          <div className="sup-card-kicker">{handle + rolePart + " 申请动手 · 等你点头"}</div>
          <div className="sup-card-title">{handle + " 想执行一步操作"}</div>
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
      <p>你只管用大白话说要做什么。我先跟你聊清楚，你同意开工之后，我再去派活；干完用人话向你汇报。</p>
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
  const [detailsWorkerId, setDetailsWorkerId] = useState<string | null>(null);
  const [collapsedWorkspaces, setCollapsedWorkspaces] = useState<Record<string, boolean>>({});
  const [addWorkspaceOpen, setAddWorkspaceOpen] = useState(false);
  const [rolesOpen, setRolesOpen] = useState(false);
  const [modeOpen, setModeOpen] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [savingSettings, setSavingSettings] = useState(false);
  const pendingRef = useRef(false);
  const chatRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const voiceAliveRef = useRef(true);

  useEffect(() => {
    voiceAliveRef.current = true;
    return () => {
      voiceAliveRef.current = false;
      const rec = recorderRef.current;
      if (rec && rec.state !== "inactive") {
        try {
          rec.stop();
        } catch {
          /* ignore */
        }
      }
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    };
  }, []);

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
  const thinking = Boolean(state?.thinking) || busy === "message";
  const workers = task?.workers ?? (task?.worker ? [task.worker] : []);
  const workingWorkers = workers.filter((w) => w.status === "working");
  const workingCount = workingWorkers.length;
  const workerWorking = workingCount > 0;
  const blocked = demo || busy !== null || Boolean(state?.thinking);
  const composerBlocked = demo || thinking || busy !== null;

  useEffect(() => {
    const el = chatRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [
    task?.id,
    task?.messages.length,
    task?.workers?.map((w) => w.id + ":" + w.status + ":" + w.steps.length).join(","),
    task?.thinking,
    task?.thinking_reasoning?.length,
    task?.thinking_steps?.length,
    task?.pending_approvals?.length,
  ]);

  useEffect(() => {
    setDetailsWorkerId(null);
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
    if (!text || composerBlocked || recording || transcribing) return;
    setDraft("");
    await run("message", () => supApi.message(text, task?.id));
  };

  const changeExecutionMode = async (mode: "approve_plan" | "ask_each") => {
    setModeOpen(false);
    if (demo || !state || state.settings.execution_mode === mode) return;
    if (pendingRef.current) {
      showToast("正在处理中，请稍候再试");
      return;
    }
    pendingRef.current = true;
    setBusy("mode");
    try {
      const next = await supApi.saveSettings({ execution_mode: mode });
      setState(next);
    } catch (e) {
      showToast(errText(e));
    } finally {
      pendingRef.current = false;
      setBusy(null);
    }
  };

  const startRecording = async () => {
    if (composerBlocked || transcribing || recording) return;
    if (typeof MediaRecorder === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      showToast("当前环境不支持语音输入");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const mime = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "";
      const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        if (streamRef.current === stream) streamRef.current = null;
        recorderRef.current = null;
        setRecording(false);
        if (!voiceAliveRef.current) return;
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        chunksRef.current = [];
        if (blob.size < 200) {
          showToast("录音太短");
          return;
        }
        setTranscribing(true);
        api
          .transcribeAudio(blob)
          .then((text) => {
            if (!voiceAliveRef.current) return;
            const clean = (text || "").trim();
            if (!clean) {
              showToast("没有识别到语音内容");
              return;
            }
            setDraft((prev) => (prev.trim() ? prev.trimEnd() + " " : "") + clean);
            composerRef.current?.focus();
          })
          .catch((e) => {
            if (voiceAliveRef.current) showToast(errText(e));
          })
          .finally(() => {
            if (voiceAliveRef.current) setTranscribing(false);
          });
      };
      recorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch (e) {
      const err = e as { name?: string };
      showToast(err?.name === "NotAllowedError" ? "没有麦克风权限" : "无法打开麦克风");
    }
  };

  const stopRecording = () => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      try {
        recorder.stop();
      } catch {
        setRecording(false);
      }
    } else {
      setRecording(false);
    }
  };

  const toggleRecording = () => {
    if (recording) stopRecording();
    else void startRecording();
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
      setDetailsWorkerId(null);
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
      setDetailsWorkerId(null);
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
      setDetailsWorkerId(null);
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
      setDetailsWorkerId(null);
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

  const renameConversation = async (workspaceId: string, taskId: string, title: string): Promise<boolean> => {
    if (demo) {
      showToast("演示模式不支持重命名对话");
      return false;
    }
    if (pendingRef.current) {
      showToast("正在处理中，请稍候再试");
      return false;
    }
    if (state?.thinking && state.active_workspace_id === workspaceId && task?.id === taskId) {
      showToast("CoCo 正在思考，请稍候再试");
      return false;
    }
    pendingRef.current = true;
    setBusy("conversation");
    try {
      const next = await supApi.renameConversation(workspaceId, taskId, title);
      setState(next);
      showToast("已重命名对话");
      return true;
    } catch (e) {
      showToast(errText(e));
      return false;
    } finally {
      pendingRef.current = false;
      setBusy(null);
    }
  };

  const archiveConversation = async (workspaceId: string, taskId: string): Promise<boolean> => {
    if (demo) {
      showToast("演示模式不支持归档对话");
      return false;
    }
    if (pendingRef.current) {
      showToast("正在处理中，请稍候再试");
      return false;
    }
    const wasCurrent = state?.active_workspace_id === workspaceId && task?.id === taskId;
    if (wasCurrent && state?.thinking) {
      showToast("CoCo 正在思考，请稍候再试");
      return false;
    }
    pendingRef.current = true;
    setBusy("conversation");
    try {
      const next = await supApi.archiveConversation(workspaceId, taskId);
      setState(next);
      if (wasCurrent) {
        setDraft("");
        setDetailsWorkerId(null);
        setSettingsOpen(false);
        setModelSettingsOpen(false);
        if (next.active_workspace_id) expandWorkspace(next.active_workspace_id);
      }
      showToast("对话已归档");
      return true;
    } catch (e) {
      showToast(errText(e));
      return false;
    } finally {
      pendingRef.current = false;
      setBusy(null);
    }
  };

  const deleteConversation = async (workspaceId: string, taskId: string): Promise<boolean> => {
    if (demo) {
      showToast("演示模式不支持删除对话");
      return false;
    }
    if (pendingRef.current) {
      showToast("正在处理中，请稍候再试");
      return false;
    }
    const wasCurrent = state?.active_workspace_id === workspaceId && task?.id === taskId;
    if (wasCurrent && state?.thinking) {
      showToast("CoCo 正在思考，请稍候再试");
      return false;
    }
    pendingRef.current = true;
    setBusy("conversation");
    try {
      const next = await supApi.deleteConversation(workspaceId, taskId);
      setState(next);
      if (wasCurrent) {
        setDraft("");
        setDetailsWorkerId(null);
        setSettingsOpen(false);
        setModelSettingsOpen(false);
        if (next.active_workspace_id) expandWorkspace(next.active_workspace_id);
      }
      showToast("已删除对话");
      return true;
    } catch (e) {
      showToast(errText(e));
      return false;
    } finally {
      pendingRef.current = false;
      setBusy(null);
    }
  };

  const setRoleParallel = async (roleId: string, maxParallel: number): Promise<boolean> => {
    if (demo) {
      showToast("演示模式不支持修改角色");
      return false;
    }
    if (pendingRef.current) {
      showToast("正在处理中，请稍候再试");
      return false;
    }
    pendingRef.current = true;
    setBusy("role");
    try {
      const next = await supApi.setRoleParallel(roleId, maxParallel);
      setState(next);
      showToast("并行度上限已更新");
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
        setDetailsWorkerId(null);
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

  const activeWorkerCards = workers.filter(
    (w) => w.status === "working" || w.status === "failed" || w.status === "limit",
  );
  const finishedWorkers = workers.filter(
    (w) => w.status !== "working" && w.status !== "failed" && w.status !== "limit",
  );
  const pendingApprovals = task?.pending_approvals ?? (task?.pending_approval ? [task.pending_approval] : []);
  const detailsWorker = detailsWorkerId ? workers.find((w) => w.id === detailsWorkerId) ?? null : null;
  const placeholder = demo
    ? "演示模式仅展示界面；配置模型后可体验完整对话。"
    : thinking
      ? "CoCo 正在想…"
      : task?.status === "done"
        ? "输入新目标开启新对话…"
        : workingCount > 1
          ? workingCount + " 个 worker 正在干活，也可以继续跟 CoCo 说……"
          : workerWorking
            ? "worker 正在干活，也可以继续跟 CoCo 说……"
            : "跟 CoCo 说你想做什么……";

  return (
    <div className={"sup-page" + (hasWorkspace ? "" : " sup-no-workspace")}>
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
          onRenameConversation={renameConversation}
          onArchiveConversation={archiveConversation}
          onDeleteConversation={deleteConversation}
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
            <h1>
              <span className="sup-top-title">{!hasWorkspace ? "选择工作空间" : task ? task.title : "新对话"}</span>
            </h1>
            {hasWorkspace && state.thinking ? (
              <span className="sup-thinking">
                <span className="spin" /> CoCo 思考中
              </span>
            ) : null}
            {workerWorking ? (
              <span className="sup-thinking">
                <span className="spin" /> {workingCount > 1 ? workingCount + " 个 worker 干活中" : "worker 干活中"}
              </span>
            ) : null}
          </div>
          {hasWorkspace ? (
            <button className="sup-rolebtn" type="button" aria-label="显示成员" onClick={() => setRolesOpen((v) => !v)}>
              <Icon name="users" size={14} />
              <span>成员</span>
              <span className="sup-rolebtn-count">{(state.roles?.length || 0) + 1}</span>
            </button>
          ) : null}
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

              {activeWorkerCards.map((w) => (
                <WorkerCard
                  key={w.id}
                  worker={w}
                  demo={demo}
                  blocked={blocked}
                  onStop={() => {
                    if (!task) return;
                    void run("stop", () => supApi.stop(task.id, w.id), "已停止 @" + (w.name || "worker"));
                  }}
                  onDetails={() => setDetailsWorkerId(w.id)}
                />
              ))}

              {pendingApprovals.map((approval) => (
                <ApprovalCard
                  key={approval.id}
                  approval={approval}
                  demo={demo}
                  blocked={blocked}
                  onDecision={(decision) => {
                    if (!task) return;
                    void run(
                      "approval",
                      () => supApi.approval(task.id, approval.id, decision),
                      decision === "approved" ? "已允许这一步" : "已拒绝这一步",
                    );
                  }}
                />
              ))}

              {finishedWorkers.length > 0 ? (
                <div className="sup-workerlinks">
                  {finishedWorkers.map((w) => (
                    <button
                      className="sup-workerlink"
                      key={w.id}
                      type="button"
                      onClick={() => setDetailsWorkerId(w.id)}
                    >
                      <Icon name="code" size={13} />
                      <span>{"查看 @" + (w.name || "worker") + " 干活详情"}</span>
                    </button>
                  ))}
                </div>
              ) : null}

              <ThinkingTrace
                thinking={Boolean(thinking)}
                steps={task.thinking || !thinking ? task.thinking_steps || [] : []}
                reasoning={task.thinking || !thinking ? task.thinking_reasoning || "" : ""}
                elapsedMs={task.thinking || !thinking ? task.thinking_elapsed_ms || 0 : 0}
              />
            </>
          )}
        </section>

        {hasWorkspace ? (
          <footer className="sup-composer">
            <div className={"sup-inputwrap" + (recording ? " recording" : "")}>
              <textarea
                ref={composerRef}
                value={draft}
                disabled={composerBlocked || transcribing}
                rows={1}
                placeholder={recording ? "正在录音…" : transcribing ? "正在识别语音…" : placeholder}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void send();
                  }
                }}
              />
              <div className="sup-inputbar">
                <div className="sup-mode-wrap">
                  <button
                    className="sup-modebtn"
                    type="button"
                    disabled={demo || busy !== null}
                    title="执行方式"
                    aria-haspopup="menu"
                    aria-expanded={modeOpen}
                    onClick={() => setModeOpen((v) => !v)}
                  >
                    <Icon name="shield" size={13} />
                    <span>{state.settings.execution_mode === "ask_each" ? "每步问我" : "放手做"}</span>
                    <Icon name="chevR" size={9} />
                  </button>
                  {modeOpen ? (
                    <>
                      <div className="sup-mode-backdrop" onClick={() => setModeOpen(false)} />
                      <div className="sup-modepop" role="menu" aria-label="执行方式">
                        <button
                          className={"sup-modepop-item" + (state.settings.execution_mode === "approve_plan" ? " active" : "")}
                          type="button"
                          role="menuitemradio"
                          aria-checked={state.settings.execution_mode === "approve_plan"}
                          onClick={() => void changeExecutionMode("approve_plan")}
                        >
                          <Icon name={state.settings.execution_mode === "approve_plan" ? "check" : "circle"} size={12} />
                          <span>放手做（推荐）</span>
                        </button>
                        <button
                          className={"sup-modepop-item" + (state.settings.execution_mode === "ask_each" ? " active" : "")}
                          type="button"
                          role="menuitemradio"
                          aria-checked={state.settings.execution_mode === "ask_each"}
                          onClick={() => void changeExecutionMode("ask_each")}
                        >
                          <Icon name={state.settings.execution_mode === "ask_each" ? "check" : "circle"} size={12} />
                          <span>每一步动手都问我</span>
                        </button>
                      </div>
                    </>
                  ) : null}
                </div>
                <ComposerModelBar
                  state={state}
                  models={models}
                  demo={demo}
                  onSave={saveAgentSettings}
                  onOpenSettings={openSettings}
                  onOpenModelSettings={openModelSettings}
                />
                <button
                  className={"sup-micbtn" + (recording ? " recording" : "")}
                  type="button"
                  aria-label={recording ? "停止录音" : "语音输入"}
                  title={recording ? "停止录音" : "语音输入"}
                  disabled={composerBlocked || transcribing}
                  onClick={toggleRecording}
                >
                  {transcribing ? <span className="spin" /> : <Icon name={recording ? "stop" : "mic"} size={16} />}
                </button>
                <button
                  className="sup-send"
                  type="button"
                  aria-label="发送"
                  title="发送"
                  disabled={composerBlocked || recording || transcribing || !draft.trim()}
                  onClick={() => void send()}
                >
                  <Icon name="send" size={16} />
                </button>
              </div>
            </div>
          </footer>
        ) : null}
      </main>

      {hasWorkspace ? (
        <>
          {rolesOpen ? <div className="sup-right-backdrop" onClick={() => setRolesOpen(false)} /> : null}
          <RolePanel state={state} open={rolesOpen} onSetRoleParallel={setRoleParallel} />
        </>
      ) : null}

      {detailsWorker ? <WorkerDetailsModal worker={detailsWorker} onClose={() => setDetailsWorkerId(null)} /> : null}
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
