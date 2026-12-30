import { useState } from "react";
import { Icon } from "./icons";
import { statusLabel } from "./supervisorLabels";
import type { SupTaskSummary, SupWorkspaceEntry } from "./supervisorTypes";

function Chevron({ open }: { open: boolean }) {
  return (
    <span className={"sup-wsgroup-chev" + (open ? " open" : "")} aria-hidden="true">
      <Icon name="chevR" size={12} />
    </span>
  );
}

const convKey = (workspaceId: string, taskId: string) => workspaceId + ":" + taskId;

export function WorkspaceTree({
  workspaces,
  activeWorkspaceId,
  activeTaskId,
  demo,
  collapsed,
  onToggle,
  onOpenWorkspace,
  onOpenConversation,
  onRename,
  onDelete,
  onRenameConversation,
  onArchiveConversation,
  onDeleteConversation,
}: {
  workspaces: SupWorkspaceEntry[];
  activeWorkspaceId: string | null;
  activeTaskId: string | null;
  demo: boolean;
  collapsed: Record<string, boolean>;
  onToggle: (workspaceId: string) => void;
  onOpenWorkspace: (workspaceId: string) => void;
  onOpenConversation: (workspaceId: string, taskId: string) => void;
  onRename: (workspaceId: string, name: string) => Promise<boolean>;
  onDelete: (workspaceId: string) => Promise<boolean>;
  onRenameConversation: (workspaceId: string, taskId: string, title: string) => Promise<boolean>;
  onArchiveConversation: (workspaceId: string, taskId: string) => Promise<boolean>;
  onDeleteConversation: (workspaceId: string, taskId: string) => Promise<boolean>;
}) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftName, setDraftName] = useState("");
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [workingId, setWorkingId] = useState<string | null>(null);
  const [editingConv, setEditingConv] = useState<{ workspaceId: string; taskId: string } | null>(null);
  const [draftConvTitle, setDraftConvTitle] = useState("");
  const [confirmConv, setConfirmConv] = useState<{ workspaceId: string; taskId: string; title: string } | null>(null);
  const [workingConv, setWorkingConv] = useState<string | null>(null);

  const beginRename = (ws: SupWorkspaceEntry) => {
    setConfirmId(null);
    setConfirmConv(null);
    setEditingConv(null);
    setEditingId(ws.id);
    setDraftName(ws.name);
  };
  const finishRename = async (workspaceId: string) => {
    const clean = draftName.trim();
    if (!clean || workingId) return;
    setWorkingId(workspaceId);
    const ok = await onRename(workspaceId, clean);
    setWorkingId(null);
    if (ok) {
      setEditingId(null);
      setDraftName("");
    }
  };
  const removeWorkspace = async (workspaceId: string) => {
    if (workingId) return;
    setWorkingId(workspaceId);
    const ok = await onDelete(workspaceId);
    setWorkingId(null);
    if (ok) {
      setConfirmId(null);
      setEditingConv(null);
      setConfirmConv(null);
    }
  };

  const beginConvRename = (workspaceId: string, conv: SupTaskSummary) => {
    setConfirmId(null);
    setConfirmConv(null);
    setEditingId(null);
    setEditingConv({ workspaceId, taskId: conv.id });
    setDraftConvTitle(conv.title);
  };
  const cancelConvRename = () => {
    setEditingConv(null);
    setDraftConvTitle("");
  };
  const finishConvRename = async (workspaceId: string, taskId: string) => {
    const clean = draftConvTitle.trim();
    if (!clean || workingConv) return;
    const key = convKey(workspaceId, taskId);
    setWorkingConv(key);
    const ok = await onRenameConversation(workspaceId, taskId, clean);
    setWorkingConv(null);
    if (ok) {
      setEditingConv(null);
      setDraftConvTitle("");
    }
  };
  const archiveConversation = async (workspaceId: string, conv: SupTaskSummary) => {
    if (workingConv) return;
    const key = convKey(workspaceId, conv.id);
    setConfirmConv(null);
    setWorkingConv(key);
    const ok = await onArchiveConversation(workspaceId, conv.id);
    setWorkingConv(null);
    if (ok && editingConv && editingConv.workspaceId === workspaceId && editingConv.taskId === conv.id) {
      cancelConvRename();
    }
  };
  const removeConversation = async (workspaceId: string, taskId: string) => {
    if (workingConv) return;
    const key = convKey(workspaceId, taskId);
    setWorkingConv(key);
    const ok = await onDeleteConversation(workspaceId, taskId);
    setWorkingConv(null);
    if (ok) {
      setConfirmConv(null);
      if (editingConv && editingConv.workspaceId === workspaceId && editingConv.taskId === taskId) {
        cancelConvRename();
      }
    }
  };

  if (workspaces.length === 0) {
    return <div className="sup-wtree-empty">还没有工作空间</div>;
  }

  return (
    <div className="sup-wtree" role="tree" aria-label="工作空间与对话">
      {workspaces.map((ws) => {
        const open = !collapsed[ws.id];
        const active = ws.id === activeWorkspaceId;
        const editing = editingId === ws.id;
        const confirming = confirmId === ws.id;
        const working = workingId === ws.id;
        const conversations = ws.conversations || [];
        const running = conversations.some((c) => c.working);
        return (
          <section
            className={"sup-wsgroup" + (active ? " active" : "") + (open ? " open" : " collapsed")}
            key={ws.id}
            role="treeitem"
            aria-expanded={open}
          >
            <div className="sup-wsgroup-head">
              <button
                className="sup-wsgroup-toggle"
                type="button"
                aria-label={open ? "折叠工作空间" : "展开工作空间"}
                title={open ? "折叠" : "展开"}
                onClick={() => onToggle(ws.id)}
              >
                <Chevron open={open} />
              </button>
              {editing ? (
                <div className="sup-wsrename">
                  <input
                    className="input"
                    value={draftName}
                    autoFocus
                    disabled={working}
                    aria-label="工作空间名称"
                    onChange={(e) => setDraftName(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        void finishRename(ws.id);
                      }
                      if (e.key === "Escape") {
                        setEditingId(null);
                        setDraftName("");
                      }
                    }}
                  />
                  <button
                    className="sup-wsactbtn"
                    type="button"
                    title="保存"
                    aria-label="保存名称"
                    disabled={working || !draftName.trim()}
                    onClick={() => void finishRename(ws.id)}
                  >
                    <Icon name="check" size={13} />
                  </button>
                  <button
                    className="sup-wsactbtn"
                    type="button"
                    title="取消"
                    aria-label="取消重命名"
                    disabled={working}
                    onClick={() => {
                      setEditingId(null);
                      setDraftName("");
                    }}
                  >
                    <Icon name="x" size={13} />
                  </button>
                </div>
              ) : (
                <>
                  <button
                    className="sup-wsgroup-main"
                    type="button"
                    title={ws.path || ws.name}
                    onClick={() => onOpenWorkspace(ws.id)}
                  >
                    <span className="sup-wsgroup-icon"><Icon name="folder" size={13} /></span>
                    <span className="sup-wsgroup-name">{ws.name}</span>
                    {running ? <span className="spin sup-wsgroup-spin" aria-hidden="true" /> : null}
                  </button>
                  {!demo ? (
                    <div className="sup-wsgroup-actions">
                      <button
                        className="sup-wsactbtn"
                        type="button"
                        title="重命名工作空间"
                        aria-label={"重命名 " + ws.name}
                        onClick={() => beginRename(ws)}
                      >
                        <Icon name="edit" size={12} />
                      </button>
                      <button
                        className="sup-wsactbtn danger"
                        type="button"
                        title="删除工作空间"
                        aria-label={"删除 " + ws.name}
                        onClick={() => {
                          setEditingId(null);
                          setConfirmId(ws.id);
                          setEditingConv(null);
                          setConfirmConv(null);
                        }}
                      >
                        <Icon name="trash" size={12} />
                      </button>
                    </div>
                  ) : null}
                </>
              )}
            </div>
            {confirming && !demo ? (
              <div className="sup-wsdelete">
                <span className="sup-wsdelete-text">{active ? "停止所有 agent 并删除？" : "确认删除？"}</span>
                <div className="sup-wsdelete-actions">
                  <button
                    className="btn danger sm"
                    type="button"
                    disabled={working}
                    onClick={() => void removeWorkspace(ws.id)}
                  >
                    {working ? "删除中…" : "确认删除"}
                  </button>
                  <button
                    className="btn ghost sm"
                    type="button"
                    disabled={working}
                    onClick={() => setConfirmId(null)}
                  >
                    取消
                  </button>
                </div>
              </div>
            ) : null}
            {open ? (
              <div className="sup-convlist" role="group">
                {conversations.length === 0 ? (
                  <div className="sup-convempty">还没有对话</div>
                ) : (
                  conversations.map((conv) => {
                    const activeConv = active && activeTaskId === conv.id;
                    const key = convKey(ws.id, conv.id);
                    const workingHere = workingConv === key;
                    const isEditing = editingConv?.workspaceId === ws.id && editingConv?.taskId === conv.id;
                    const isConfirming = confirmConv?.workspaceId === ws.id && confirmConv?.taskId === conv.id;
                    return (
                      <div className="sup-convblock" key={conv.id}>
                        <div className={"sup-convrow" + (activeConv ? " active" : "")}>
                          {isEditing ? (
                            <div className="sup-wsrename sup-convrename">
                              <input
                                className="input"
                                value={draftConvTitle}
                                autoFocus
                                disabled={workingHere}
                                aria-label="对话名称"
                                onChange={(e) => setDraftConvTitle(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === "Enter") {
                                    e.preventDefault();
                                    void finishConvRename(ws.id, conv.id);
                                  }
                                  if (e.key === "Escape") cancelConvRename();
                                }}
                              />
                              <button
                                className="sup-wsactbtn"
                                type="button"
                                title="保存"
                                aria-label="保存对话名称"
                                disabled={workingHere || !draftConvTitle.trim()}
                                onClick={() => void finishConvRename(ws.id, conv.id)}
                              >
                                <Icon name="check" size={13} />
                              </button>
                              <button
                                className="sup-wsactbtn"
                                type="button"
                                title="取消"
                                aria-label="取消重命名对话"
                                disabled={workingHere}
                                onClick={cancelConvRename}
                              >
                                <Icon name="x" size={13} />
                              </button>
                            </div>
                          ) : (
                            <>
                              <button
                                className={"sup-convitem" + (activeConv ? " active" : "")}
                                type="button"
                                title={conv.title}
                                onClick={() => onOpenConversation(ws.id, conv.id)}
                              >
                                <span className={"sup-taskdot " + conv.status}>
                                  {conv.working ? <span className="spin" /> : null}
                                </span>
                                <span className="sup-convinfo">
                                  <span className="sup-convtitle">{conv.title}</span>
                                  <span className="sup-convsub">{conv.working_count && conv.working_count > 1 ? conv.working_count + " 个干活中" : statusLabel(conv.status)}</span>
                                </span>
                              </button>
                              {!demo ? (
                                <div className="sup-conv-actions">
                                  <button
                                    className="sup-wsactbtn"
                                    type="button"
                                    title="重命名对话"
                                    aria-label={"重命名 " + conv.title}
                                    disabled={workingHere}
                                    onClick={() => beginConvRename(ws.id, conv)}
                                  >
                                    <Icon name="edit" size={12} />
                                  </button>
                                  <button
                                    className="sup-wsactbtn"
                                    type="button"
                                    title="归档对话"
                                    aria-label={"归档 " + conv.title}
                                    disabled={workingHere}
                                    onClick={() => void archiveConversation(ws.id, conv)}
                                  >
                                    <Icon name="archive" size={12} />
                                  </button>
                                  <button
                                    className="sup-wsactbtn danger"
                                    type="button"
                                    title="删除对话"
                                    aria-label={"删除 " + conv.title}
                                    disabled={workingHere}
                                    onClick={() => {
                                      setEditingId(null);
                                      setEditingConv(null);
                                      setConfirmId(null);
                                      setConfirmConv({ workspaceId: ws.id, taskId: conv.id, title: conv.title });
                                    }}
                                  >
                                    <Icon name="trash" size={12} />
                                  </button>
                                </div>
                              ) : null}
                            </>
                          )}
                        </div>
                        {isConfirming && !demo ? (
                          <div className="sup-wsdelete sup-convdelete">
                            <span className="sup-wsdelete-text">删除这个对话？</span>
                            <div className="sup-wsdelete-actions">
                              <button
                                className="btn danger sm"
                                type="button"
                                disabled={workingHere}
                                onClick={() => void removeConversation(ws.id, conv.id)}
                              >
                                {workingHere ? "删除中…" : "确认删除"}
                              </button>
                              <button
                                className="btn ghost sm"
                                type="button"
                                disabled={workingHere}
                                onClick={() => setConfirmConv(null)}
                              >
                                取消
                              </button>
                            </div>
                          </div>
                        ) : null}
                      </div>
                    );
                  })
                )}
              </div>
            ) : null}
          </section>
        );
      })}
    </div>
  );
}
