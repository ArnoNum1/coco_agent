import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { ChatPane } from "./Chat";
import { errText } from "./format";
import { ArtifactModal, NewGroupModal, RoleEditorModal, SettingsModal } from "./modals";
import { allModelItems } from "./models";
import { RightPanel } from "./RightPanel";
import { Sidebar } from "./Sidebar";
import type {
  Artifact,
  GroupSummary,
  ModelCatalog,
  ModelSettings,
  RoleCard,
  RoleOverrides,
  Snapshot,
  WorkspaceInfo,
  WSCommand,
} from "./types";

export default function App() {
  const [workspace, setWorkspace] = useState<WorkspaceInfo | null>(null);
  const [activeGroupId, setActiveGroupId] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [settings, setSettings] = useState<ModelSettings | null>(null);
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [wsState, setWsState] = useState<"connecting" | "open" | "closed">("connecting");
  const [toast, setToast] = useState<{ id: number; msg: string } | null>(null);
  const toastSeq = useRef(0);
  const wsRef = useRef<WebSocket | null>(null);
  const [tab, setTab] = useState<"run" | "info">("run");
  const [selectedInstanceId, setSelectedInstanceId] = useState<string | null>(null);
  const [roleView, setRoleView] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [showNewGroup, setShowNewGroup] = useState(false);
  const [artifact, setArtifact] = useState<Artifact | null>(null);
  const [roleEditor, setRoleEditor] = useState<{ role: RoleCard | null } | null>(null);

  const showToast = useCallback((msg: string) => {
    toastSeq.current += 1;
    setToast({ id: toastSeq.current, msg });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 2600);
    return () => window.clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    let cancelled = false;
    api.workspace()
      .then((info) => {
        if (cancelled) return;
        setWorkspace(info);
        const preferred = info.groups.find((g) => g.id === "default") || info.groups[0];
        setActiveGroupId(preferred ? preferred.id : null);
      })
      .catch((e) => {
        if (!cancelled) showToast("读取工作空间失败：" + errText(e));
      });
    api.models()
      .then((m) => { if (!cancelled) setSettings(m); })
      .catch(() => { /* settings modal retries on open */ });
    api.modelsCatalog()
      .then((c) => { if (!cancelled) setCatalog(c); })
      .catch(() => { /* catalog is optional; UI has fallbacks */ });
    return () => { cancelled = true; };
  }, [showToast]);

  useEffect(() => {
    if (!activeGroupId) {
      setSnapshot(null);
      return;
    }
    let disposed = false;
    let retryTimer: number | undefined;
    let socket: WebSocket | null = null;
    setSnapshot(null);
    setSelectedInstanceId(null);
    setRoleView(null);
    setTab("run");

    const connect = () => {
      if (disposed || !activeGroupId) return;
      setWsState("connecting");
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      const url = proto + "://" + window.location.host + "/ws/groups/" + encodeURIComponent(activeGroupId);
      socket = new WebSocket(url);
      wsRef.current = socket;
      socket.onopen = () => { if (!disposed) setWsState("open"); };
      socket.onmessage = (ev) => {
        if (disposed) return;
        try {
          const data = JSON.parse(String(ev.data)) as { type?: string; room?: Snapshot; message?: string };
          if (data.type === "snapshot" && data.room) setSnapshot(data.room);
          else if (data.type === "error" && data.message) showToast(data.message);
        } catch {
          // ignore malformed frames
        }
      };
      socket.onerror = () => {
        try { if (socket) socket.close(); } catch { /* ignore */ }
      };
      socket.onclose = () => {
        if (disposed) return;
        setWsState("closed");
        retryTimer = window.setTimeout(connect, 1200);
      };
    };
    connect();
    return () => {
      disposed = true;
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      try { if (socket) socket.close(); } catch { /* ignore */ }
      if (wsRef.current === socket) wsRef.current = null;
    };
  }, [activeGroupId, showToast]);

  useEffect(() => {
    if (!snapshot) return;
    const exists = selectedInstanceId !== null && snapshot.instances.some((i) => i.id === selectedInstanceId);
    if (exists) return;
    const pick = snapshot.instances.find((i) => i.working) || snapshot.instances[snapshot.instances.length - 1];
    setSelectedInstanceId(pick ? pick.id : null);
  }, [snapshot, selectedInstanceId]);

  const groups: GroupSummary[] = useMemo(() => {
    if (!workspace) return [];
    return workspace.groups.map((g) => {
      if (snapshot && snapshot.group.id === g.id) {
        return {
          ...g,
          name: snapshot.group.name,
          goal: snapshot.group.goal,
          role_count: snapshot.roles.length,
          working_count: snapshot.working.length,
        };
      }
      return g;
    });
  }, [workspace, snapshot]);

  const refreshSnapshot = useCallback(() => {
    if (!activeGroupId) return;
    api.snapshot(activeGroupId)
      .then((snap) => setSnapshot(snap))
      .catch((e) => showToast("刷新群状态失败：" + errText(e)));
  }, [activeGroupId, showToast]);

  const modelItems = useMemo(() => allModelItems(settings), [settings]);

  const saveGroupSettings = useCallback(async (data: {
    goal?: string;
    coco_model?: string;
    coco_reasoning_effort?: string;
    approval_policy?: string;
    sandbox_mode?: string;
    team_enabled?: boolean;
    todo_reminder_steps?: number;
  }) => {
    if (!activeGroupId) return;
    try {
      await api.saveGroupSettings(activeGroupId, data as Record<string, unknown>);
      const [info, snap] = await Promise.all([api.workspace(), api.snapshot(activeGroupId)]);
      setWorkspace(info);
      setSnapshot(snap);
      showToast("群设置已保存");
    } catch (e) {
      showToast("保存失败：" + errText(e));
    }
  }, [activeGroupId, showToast]);

  const sendCommand = useCallback((cmd: WSCommand) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      showToast("连接中，请稍后再试。");
      return false;
    }
    ws.send(JSON.stringify(cmd));
    return true;
  }, [showToast]);

  const focusPanelOnMobile = () => {
    if (window.innerWidth <= 900) {
      const el = document.querySelector(".panel");
      if (el && el.scrollIntoView) {
        try { el.scrollIntoView({ behavior: "smooth", block: "start" }); } catch { el.scrollIntoView(); }
      }
    }
  };

  const openInstance = (id: string) => {
    setSelectedInstanceId(id);
    setRoleView(null);
    setTab("run");
    focusPanelOnMobile();
  };
  const openInfo = () => {
    setRoleView(null);
    setTab("info");
    focusPanelOnMobile();
  };

  const openGroupCreated = (groupId: string) => {
    api.workspace()
      .then((info) => { setWorkspace(info); setActiveGroupId(groupId); })
      .catch((e) => showToast("刷新工作空间失败：" + errText(e)));
  };

  return (
    <div className="shell" aria-label="coco_agent 工作台">
      <Sidebar
        groups={groups}
        activeGroupId={activeGroupId}
        workspaceName={workspace ? workspace.name : "coco_agent"}
        demo={workspace ? workspace.demo : false}
        onSelect={(id) => { if (id !== activeGroupId) setActiveGroupId(id); }}
        onNewGroup={() => setShowNewGroup(true)}
        onOpenSettings={() => {
          setShowSettings(true);
          api.models().then(setSettings).catch(() => { /* keep current */ });
          api.modelsCatalog().then(setCatalog).catch(() => { /* keep current */ });
        }}
      />

      {snapshot ? (
        <>
          <ChatPane
            snapshot={snapshot}
            wsConnected={wsState === "open"}
            onSend={(text) => { sendCommand({ type: "user_message", text }); }}
            onResolveApproval={(id, decision) => { sendCommand({ type: "resolve_approval", approval_id: id, decision }); }}
            onResolveRole={(id, decision, overrides: RoleOverrides | undefined) => {
              sendCommand({ type: "resolve_role_card", request_id: id, decision, overrides });
            }}
            onResolvePlan={(id, decision, feedback) => {
              sendCommand({ type: "resolve_plan", request_id: id, decision, feedback: feedback || "" });
            }}
            onOpenInstance={openInstance}
            onOpenArtifact={(a) => setArtifact(a)}
            onOpenInfo={openInfo}
            onOpenSettings={() => setShowSettings(true)}
            onToast={showToast}
            models={modelItems}
            onTogglePlanMode={() => { sendCommand({ type: "set_plan_mode", active: !snapshot.plan_mode }); }}
            onChangeCocoModel={(value) => { saveGroupSettings({ coco_model: value, coco_reasoning_effort: "" }); }}
          />
          <RightPanel
            snapshot={snapshot}
            tab={tab}
            onTab={setTab}
            selectedInstanceId={selectedInstanceId}
            onSelectInstance={setSelectedInstanceId}
            roleView={roleView}
            onRoleView={(rid) => { setRoleView(rid); setTab("info"); }}
            onEditRole={(role) => setRoleEditor({ role })}
            onOpenArtifact={(a) => setArtifact(a)}
            onStopInstance={(id) => { sendCommand({ type: "stop_instance", instance_id: id }); }}
            models={modelItems}
            catalog={catalog}
            onSaveGroupSettings={saveGroupSettings}
          />
        </>
      ) : (
        <>
          <main className="chat" aria-label="群聊">
            <div className="empty-chat full">
              <span className="empty-mark" aria-hidden="true">
                <svg viewBox="0 0 28 28" width="30" height="30">
                  <rect x="2" y="2" width="24" height="24" rx="8" fill="#b85c38" />
                  <circle cx="11" cy="12" r="4.2" fill="#fbf6ee" />
                  <circle cx="17.4" cy="16.4" r="4.2" fill="#fbf6ee" fillOpacity=".78" stroke="#b85c38" strokeWidth="1.4" />
                </svg>
              </span>
              <div className="empty-title">
                {activeGroupId ? "正在连接群聊…" : workspace ? "还没有群" : "正在加载工作空间…"}
              </div>
              <div className="empty-sub">
                {activeGroupId
                  ? wsState === "closed" ? "连接已断开，正在重连…" : "正在读取群状态"
                  : workspace ? "点左侧 + 新建一个群。" : "读取 /api/workspace"}
              </div>
            </div>
          </main>
          <aside className="panel" aria-label="群详情">
            <div className="pbody">
              <div className="empty-panel"><div className="empty-sub">选择一个群查看运行详情与群信息。</div></div>
            </div>
          </aside>
        </>
      )}

      <datalist id="coco-model-options">
        <option value="default">跟随全局默认模型</option>
        {settings
          ? settings.providers.flatMap((p) =>
              p.models.filter((m) => m.enabled).map((m) => (
                <option key={p.id + "/" + m.id} value={m.id}>{p.name} · {m.display_name || m.id}</option>
              )),
            )
          : null}
      </datalist>

      {artifact ? <ArtifactModal artifact={artifact} onClose={() => setArtifact(null)} /> : null}
      {roleEditor && snapshot ? (
        <RoleEditorModal
          initial={roleEditor.role}
          groupId={snapshot.group.id}
          models={modelItems}
          catalog={catalog}
          onClose={() => setRoleEditor(null)}
          onSaved={() => { refreshSnapshot(); }}
          onToast={showToast}
        />
      ) : null}
      {showSettings ? (
        <SettingsModal
          settings={settings}
          demo={workspace ? workspace.demo : false}
          catalog={catalog}
          onClose={() => setShowSettings(false)}
          onChange={(next) => { setSettings(next); refreshSnapshot(); }}
          onToast={showToast}
        />
      ) : null}
      {showNewGroup ? (
        <NewGroupModal
          onClose={() => setShowNewGroup(false)}
          onCreated={openGroupCreated}
          onToast={showToast}
        />
      ) : null}

      <div className={"toast" + (toast ? " show" : "")} role="status" aria-live="polite">{toast ? toast.msg : ""}</div>
    </div>
  );
}
