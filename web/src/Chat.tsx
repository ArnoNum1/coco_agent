import { Fragment, useEffect, useRef, useState } from "react";
import type { Approval, Artifact, Message, PermissionMode, PlanRequest, RoleOverrides, RoleRequest, Snapshot } from "./types";
import {
  colorFor,
  fmtClock,
  instanceAvatarText,
  mentionNames,
  statusLabel,
  timeGapNeedsDivider,
  tokenizeMentions,
} from "./format";
import { Avatar, Icon } from "./icons";
import { MarkdownView } from "./markdown";
import { ModelPicker } from "./ModelPicker";
import type { ModelListItem } from "./models";

function RichText({ text, names }: { text: string; names: string[] }) {
  const tokens = tokenizeMentions(text, names);
  return (
    <>
      {tokens.map((t, i) => (t.mention ? <span key={i} className="mention">{t.text}</span> : <span key={i}>{t.text}</span>))}
    </>
  );
}

function ApprovalCard({
  approval,
  fallbackText,
  actorName,
  onResolve,
}: {
  approval: Approval | undefined;
  fallbackText: string;
  actorName: string;
  onResolve: (id: string, decision: "approved" | "rejected") => void;
}) {
  const status = approval ? approval.status : "pending";
  const action = approval ? approval.action : "操作";
  const detail = approval ? approval.detail : fallbackText;
  const who = approval ? approval.actor_name : actorName;
  const pending = status === "pending" && !!approval;
  const outcome = approval ? approval.outcome : null;
  const label = status === "approved" ? "已批准" : status === "rejected" ? "已拒绝" : status === "cancelled" ? "已取消" : status === "unavailable" ? "无人处理" : "待审批";
  const outcomeNote = outcome === "allowed-once" ? "单次授权" : outcome === "cancelled" ? "审批被撤回/实例停止" : outcome === "unavailable" ? "无人应答，按拒绝处理" : "";
  return (
    <div className="mcard approval">
      <div className="cardhead">
        <span className="card-ic warn"><Icon name="shield" size={15} /></span>
        <div className="card-title-wrap">
          <div className="card-title">审批请求 · <span className="mono">{action}</span></div>
          <div className="card-sub">{who} · 审批模式下的有副作用动作需要你确认</div>
        </div>
        <span className={"cstatus " + status}>{label}</span>
      </div>
      <div className="card-body">{detail}{outcomeNote ? <span className="tiny"> · {outcomeNote}</span> : null}</div>
      {pending && approval ? (
        <div className="card-actions">
          <button className="btn primary sm" type="button" onClick={() => onResolve(approval.id, "approved")}>
            <Icon name="check" size={12} />批准
          </button>
          <button className="btn ghost sm" type="button" onClick={() => onResolve(approval.id, "rejected")}>
            <Icon name="x" size={12} />拒绝
          </button>
          <span className="tiny">只有你能批/拒；结果直接给发起实例，不会叫醒 coco。</span>
        </div>
      ) : null}
    </div>
  );
}

function RoleRequestCard({
  request,
  fallbackText,
  onResolve,
  onToast,
}: {
  request: RoleRequest | undefined;
  fallbackText: string;
  onResolve: (id: string, decision: "approved" | "rejected", overrides?: RoleOverrides) => void;
  onToast: (message: string) => void;
}) {
  const draft = request ? request.draft : {};
  const status = request ? request.status : "pending";
  const pending = status === "pending" && !!request;
  const isUpdate = request?.mode === "update";
  const [name, setName] = useState(draft.name || "");
  const [permission, setPermission] = useState<PermissionMode>(draft.permission_mode === "full" ? "full" : "approval");
  const [model, setModel] = useState(draft.model || "default");
  const [reasoning, setReasoning] = useState(draft.reasoning_effort || "");
  const [maxConc, setMaxConc] = useState(String(draft.max_concurrent || 1));
  const [markdown, setMarkdown] = useState(request && typeof request.markdown === "string" ? request.markdown : "");

  const approve = () => {
    if (!request) return;
    const cleanName = name.trim();
    if (!cleanName) {
      onToast("岗位名不能为空。");
      return;
    }
    const parsed = Math.round(Number(maxConc));
    const clamped = Number.isFinite(parsed) ? Math.min(16, Math.max(1, parsed)) : 1;
    onResolve(request.id, "approved", {
      permission_mode: permission,
      approval_policy: permission === "full" ? "never" : "ask",
      sandbox_mode: permission === "full" ? "danger-full-access" : "workspace-write",
      reasoning_effort: reasoning.trim() || undefined,
      model: model.trim() || "default",
      max_concurrent: clamped,
      name: cleanName,
      markdown,
    });
  };

  const statusLabelText = status === "approved" ? (isUpdate ? "已更新" : "已创建") : status === "rejected" ? "已拒绝" : "待你确认";
  return (
    <div className="mcard rolecard">
      <div className="cardhead">
        <span className="card-ic ok"><Icon name={isUpdate ? "edit" : "plus"} size={15} /></span>
        <div className="card-title-wrap">
          <div className="card-title">{isUpdate ? "修改岗位卡确认" : "新建岗位卡确认"}</div>
          <div className="card-sub">coco 提议 · {fallbackText}</div>
        </div>
        <span className={"cstatus " + status}>{statusLabelText}</span>
      </div>
      <div className="rc-preview">
        <div className="rc-name">
          {draft.name || "（未命名岗位）"}
          <span className="mono tiny">{draft.id || ""}</span>
        </div>
        <div className="card-body">{draft.summary || "（暂无简介）"}</div>
        {draft.tools && draft.tools.length > 0 ? (
          <div className="chips rc-tools">
            {draft.tools.map((t) => <span key={t} className="tagchip">{t}</span>)}
          </div>
        ) : null}
      </div>
      {pending ? (
        <>
          <div className="rc-controls">
            <div className="rc-field">
              <label htmlFor={"rc-name-" + request.id}>岗位名</label>
              <input id={"rc-name-" + request.id} className="input" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="rc-field">
              <label htmlFor={"rc-perm-" + request.id}>权限模式</label>
              <select
                id={"rc-perm-" + request.id}
                className="input"
                value={permission}
                onChange={(e) => setPermission(e.target.value === "full" ? "full" : "approval")}
              >
                <option value="approval">审批模式（有副作用动作先问你）</option>
                <option value="full">完全权限（工具直接使用）</option>
              </select>
            </div>
            <div className="rc-field">
              <label htmlFor={"rc-model-" + request.id}>模型</label>
              <input
                id={"rc-model-" + request.id}
                className="input mono"
                list="coco-model-options"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="default"
              />
            </div>
            <div className="rc-field">
              <label htmlFor={"rc-conc-" + request.id}>并发上限</label>
              <input
                id={"rc-conc-" + request.id}
                className="input"
                type="number"
                min={1}
                max={16}
                value={maxConc}
                onChange={(e) => setMaxConc(e.target.value)}
              />
            </div>
            <div className="rc-field">
              <label htmlFor={"rc-reasoning-" + request.id}>推理等级（可选）</label>
              <input
                id={"rc-reasoning-" + request.id}
                className="input mono"
                value={reasoning}
                onChange={(e) => setReasoning(e.target.value)}
                placeholder="默认 / 模型声明的档位"
              />
            </div>
          </div>
          <div className="rc-md-field">
            <label htmlFor={"rc-md-" + request.id}>岗位职责说明（Markdown，coco 起草，可修改）</label>
            <textarea
              id={"rc-md-" + request.id}
              className="input mono"
              rows={5}
              value={markdown}
              onChange={(e) => setMarkdown(e.target.value)}
              placeholder={"# 岗位职责\n\n## 职责\n- ...\n\n## 边界\n- ..."}
            />
          </div>
          <div className="card-actions">
            <button className="btn primary sm" type="button" onClick={approve}>
              <Icon name="check" size={12} />{isUpdate ? "确认修改" : "确认创建"}
            </button>
            <button className="btn ghost sm" type="button" onClick={() => request && onResolve(request.id, "rejected")}>
              <Icon name="x" size={12} />拒绝
            </button>
            <span className="tiny">{isUpdate ? "权限模式、模型、并发上限与职责 Markdown 由你最终确认；确认后覆盖现有岗位卡设定。" : "权限模式、模型、并发上限与职责 Markdown 由你最终确认；创建后长期留在群里。"}</span>
          </div>
        </>
      ) : (
        <div className="card-actions">
          <span className="tiny">
            {status === "approved" ? (isUpdate ? "岗位卡已更新，可在「群信息 → 群成员」查看。" : "岗位卡已加入群成员，可在「群信息 → 群成员」查看或编辑。") : "已拒绝这次岗位卡提议。"}
          </span>
        </div>
      )}
    </div>
  );
}

function PlanCard({
  request,
  fallbackText,
  onResolve,
}: {
  request: PlanRequest | undefined;
  fallbackText: string;
  onResolve: (id: string, decision: "approved" | "keep_planning", feedback?: string) => void;
}) {
  const [feedback, setFeedback] = useState("");
  const status = request ? request.status : "pending";
  const pending = status === "pending" && !!request;
  const label = status === "approved" ? "已批准" : status === "keep_planning" ? "继续规划" : status === "rejected" ? "已拒绝" : "待你批准";
  return (
    <div className="mcard plancard">
      <div className="cardhead">
        <span className="card-ic ok"><Icon name="shield" size={15} /></span>
        <div className="card-title-wrap">
          <div className="card-title">执行计划确认</div>
          <div className="card-sub">coco 提交 · {fallbackText}</div>
        </div>
        <span className={"cstatus " + (status === "approved" ? "approved" : status === "pending" ? "pending" : "rejected")}>{label}</span>
      </div>
      {request ? <div className="planview"><MarkdownView text={request.plan} /></div> : null}
      {pending && request ? (
        <>
          <textarea
            className="input"
            rows={2}
            placeholder="可选：选择「继续规划」时给 coco 的修改意见"
            aria-label="计划修改意见"
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
          />
          <div className="card-actions">
            <button className="btn primary sm" type="button" onClick={() => onResolve(request.id, "approved")}>
              <Icon name="check" size={12} />批准计划
            </button>
            <button className="btn ghost sm" type="button" onClick={() => onResolve(request.id, "keep_planning", feedback.trim())}>
              <Icon name="edit" size={12} />继续规划
            </button>
            <span className="tiny">批准后退出计划模式并按计划执行；继续规划会把反馈交给 coco 修订。</span>
          </div>
        </>
      ) : (
        <div className="card-actions">
          <span className="tiny">
            {status === "approved" ? "计划已批准，coco 已退出计划模式。" : status === "keep_planning" ? "已退回 coco 继续规划" + (request && request.feedback ? "：" + request.feedback : "。") : "这条计划请求已结束。"}
          </span>
        </div>
      )}
    </div>
  );
}

function MessageStream({
  snapshot,
  names,
  onResolveApproval,
  onResolveRole,
  onResolvePlan,
  onOpenInstance,
  onOpenArtifact,
  onToast,
}: {
  snapshot: Snapshot;
  names: string[];
  onResolveApproval: (id: string, decision: "approved" | "rejected") => void;
  onResolveRole: (id: string, decision: "approved" | "rejected", overrides?: RoleOverrides) => void;
  onResolvePlan: (id: string, decision: "approved" | "keep_planning", feedback?: string) => void;
  onOpenInstance: (id: string) => void;
  onOpenArtifact: (artifact: Artifact) => void;
  onToast: (message: string) => void;
}) {
  const streamRef = useRef<HTMLDivElement | null>(null);
  const nearBottomRef = useRef(true);
  const lastGroupRef = useRef<string | null>(null);
  const instanceIds = new Set(snapshot.instances.map((i) => i.id));

  useEffect(() => {
    const el = streamRef.current;
    if (!el) return;
    const switched = lastGroupRef.current !== snapshot.group.id;
    const lastMsg = snapshot.messages[snapshot.messages.length - 1];
    const fromMe = lastMsg ? lastMsg.kind === "user" : false;
    if (switched || nearBottomRef.current || fromMe) {
      el.scrollTop = el.scrollHeight;
      nearBottomRef.current = true;
    }
    lastGroupRef.current = snapshot.group.id;
  }, [snapshot.messages.length, snapshot.group.id, snapshot]);

  const handleScroll = () => {
    const el = streamRef.current;
    if (!el) return;
    nearBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 180;
  };

  let prevTs: string | undefined;
  const items = snapshot.messages.map((msg) => {
    const divider = timeGapNeedsDivider(prevTs, msg.ts);
    prevTs = msg.ts;
    return { msg, divider };
  });

  return (
    <div className={"stream" + (snapshot.messages.length > 0 ? "" : " is-empty")} ref={streamRef} onScroll={handleScroll}>
      {items.length === 0 ? (
        <div className="empty-chat">
          <span className="empty-mark" aria-hidden="true">
            <svg viewBox="0 0 28 28" width="30" height="30">
              <rect x="2" y="2" width="24" height="24" rx="8" fill="#b85c38" />
              <circle cx="11" cy="12" r="4.2" fill="#fbf6ee" />
              <circle cx="17.4" cy="16.4" r="4.2" fill="#fbf6ee" fillOpacity=".78" stroke="#b85c38" strokeWidth="1.4" />
            </svg>
          </span>
          <div className="empty-title">这里还没有消息</div>
          <div className="empty-sub">
            给 coco 发第一条消息；coco 会根据岗位卡唤起实例，实例的汇报与提问都会出现在这里。
          </div>
        </div>
      ) : null}

      {items.map(({ msg, divider }) => (
        <Fragment key={msg.id}>
          {divider ? <div className="tsep"><span>{fmtClock(msg.ts)}</span></div> : null}
          <MessageRow
            msg={msg}
            snapshot={snapshot}
            names={names}
            instanceIds={instanceIds}
            onResolveApproval={onResolveApproval}
            onResolveRole={onResolveRole}
            onResolvePlan={onResolvePlan}
            onOpenInstance={onOpenInstance}
            onOpenArtifact={onOpenArtifact}
            onToast={onToast}
          />
        </Fragment>
      ))}
    </div>
  );
}

function MessageRow({
  msg,
  snapshot,
  names,
  instanceIds,
  onResolveApproval,
  onResolveRole,
  onResolvePlan,
  onOpenInstance,
  onOpenArtifact,
  onToast,
}: {
  msg: Message;
  snapshot: Snapshot;
  names: string[];
  instanceIds: Set<string>;
  onResolveApproval: (id: string, decision: "approved" | "rejected") => void;
  onResolveRole: (id: string, decision: "approved" | "rejected", overrides?: RoleOverrides) => void;
  onResolvePlan: (id: string, decision: "approved" | "keep_planning", feedback?: string) => void;
  onOpenInstance: (id: string) => void;
  onOpenArtifact: (artifact: Artifact) => void;
  onToast: (message: string) => void;
}) {
  if (msg.kind === "user") {
    return (
      <div className="msg me">
        <div className="mwrap">
          <div className="bubble"><RichText text={msg.text} names={names} /></div>
        </div>
        <Avatar text="你" me />
      </div>
    );
  }
  if (msg.kind === "system") {
    return <div className="sysmsg"><span>{msg.text}</span></div>;
  }
  if (msg.kind === "approval") {
    const approval = snapshot.approvals.find((a) => a.id === msg.approval_id);
    return (
      <ApprovalCard
        approval={approval}
        fallbackText={msg.text}
        actorName={msg.actor_name}
        onResolve={onResolveApproval}
      />
    );
  }
  if (msg.kind === "role_card_request") {
    const req = snapshot.role_requests.find((r) => r.id === msg.request_id);
    return <RoleRequestCard request={req} fallbackText={msg.text} onResolve={onResolveRole} onToast={onToast} />;
  }
  if (msg.kind === "plan_request") {
    const req = (snapshot.plan_requests || []).find((r) => r.id === msg.request_id);
    return <PlanCard request={req} fallbackText={msg.text} onResolve={onResolvePlan} />;
  }

  const isCoco = msg.kind === "coco";
  const isReport = msg.kind === "report";
  const isQuestion = msg.kind === "question";
  const avatarColor = isCoco ? "#b85c38" : colorFor(msg.role_name || msg.actor_name);
  const avatarText = isCoco ? "co" : instanceAvatarText(msg.actor_name);
  const artifacts = isReport
    ? snapshot.artifacts.filter((a) => a.id.indexOf(msg.actor + "-") === 0)
    : [];
  const canOpenRun = (isReport || isQuestion) && instanceIds.has(msg.actor);

  return (
    <div className="msg agent">
      <Avatar text={avatarText} color={avatarColor} />
      <div className="mwrap">
        <div className="mname">
          {msg.actor_name}
          {isCoco ? <span className="host-tag">主管</span> : null}
          {isQuestion ? <span className="mtag ask">问 coco</span> : null}
          {isReport && msg.role_name ? <span className="mtag">{msg.role_name}</span> : null}
        </div>
        <div className="bubble">
          <RichText text={msg.text} names={names} />
          {artifacts.length > 0 || canOpenRun ? (
            <div className="bubble-links">
              {artifacts.map((art) => (
                <button key={art.id} className="tlink" type="button" onClick={() => onOpenArtifact(art)}>
                  <Icon name={art.kind === "diff" ? "code" : "file"} size={12} />
                  {art.name}
                  <Icon name="chevR" size={11} />
                </button>
              ))}
              {canOpenRun ? (
                <button className="tlink" type="button" onClick={() => onOpenInstance(msg.actor)}>
                  查看运行详情
                  <Icon name="chevR" size={11} />
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function Composer({
  onSend,
  connected,
  models,
  cocoModel,
  onChangeCocoModel,
}: {
  onSend: (text: string) => void;
  connected: boolean;
  models: ModelListItem[];
  cocoModel: string;
  onChangeCocoModel?: (value: string) => void;
}) {
  const [text, setText] = useState("");
  const taRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    const el = taRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 110) + "px";
  }, [text]);

  const submit = () => {
    const value = text.trim();
    if (!value) return;
    onSend(value);
    setText("");
  };

  return (
    <div className="composer">
      <div className="composer-top">
        <ModelPicker
          compact
          value={cocoModel}
          models={models}
          allowDefault
          ariaLabel="coco 模型"
          onChange={(value) => { if (onChangeCocoModel) onChangeCocoModel(value); }}
        />
        <span className="tiny">模型切换从下一次审视生效</span>
      </div>
      <div className="inputwrap">
        <textarea
          ref={taRef}
          rows={1}
          value={text}
          placeholder={connected ? "发消息给 coco…（Enter 发送，Shift+Enter 换行）" : "连接中…"}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              if (e.nativeEvent.isComposing) return;
              e.preventDefault();
              submit();
            }
          }}
          aria-label="发消息给 coco"
        />
        <button className="sendbtn" type="button" aria-label="发送" title="发送" onClick={submit} disabled={!text.trim()}>
          <Icon name="send" size={15} />
        </button>
      </div>
    </div>
  );
}

export function ChatPane({
  snapshot,
  wsConnected,
  onSend,
  onResolveApproval,
  onResolveRole,
  onResolvePlan,
  onOpenInstance,
  onOpenArtifact,
  onOpenInfo,
  onOpenSettings,
  onToast,
  models,
  onTogglePlanMode,
  onChangeCocoModel,
}: {
  snapshot: Snapshot;
  wsConnected: boolean;
  onSend: (text: string) => void;
  onResolveApproval: (id: string, decision: "approved" | "rejected") => void;
  onResolveRole: (id: string, decision: "approved" | "rejected", overrides?: RoleOverrides) => void;
  onResolvePlan: (id: string, decision: "approved" | "keep_planning", feedback?: string) => void;
  onOpenInstance: (id: string) => void;
  onOpenArtifact: (artifact: Artifact) => void;
  onOpenInfo: () => void;
  onOpenSettings: () => void;
  onToast: (message: string) => void;
  models: ModelListItem[];
  onTogglePlanMode: () => void;
  onChangeCocoModel: (value: string) => void;
}) {
  const [noticeOpen, setNoticeOpen] = useState(false);
  const working = snapshot.instances.filter((i) => i.working);
  const names = mentionNames(snapshot.roles, snapshot.instances);
  const memberCount = snapshot.roles.length + 2;
  const goalText = snapshot.group.goal || "";

  return (
    <main className="chat" aria-label="群聊">
      <header className="chat-head">
        <div className="ch-left">
          <h1>{snapshot.group.name}</h1>
          <span className="ch-count">{memberCount} 人</span>
        </div>
        <div className="ch-working" aria-label="正在工作的实例">
          {working.map((inst) => (
            <button
              key={inst.id}
              className="wchip"
              type="button"
              title={inst.display_name + " · " + statusLabel(inst.status)}
              onClick={() => onOpenInstance(inst.id)}
            >
              <Avatar text={instanceAvatarText(inst.display_name)} color={colorFor(inst.role_id)} />
              <span>{inst.display_name}</span>
              <span className="spin" />
            </button>
          ))}
        </div>
        <button
          className={"planbtn" + (snapshot.plan_mode ? " on" : "")}
          type="button"
          onClick={onTogglePlanMode}
          title="计划模式：coco 先探索并提交计划，群主批准后再执行"
        >
          {snapshot.plan_mode ? "计划中" : "计划模式"}
        </button>
        <button className="iconbtn" type="button" aria-label="群信息" title="群信息" onClick={onOpenInfo}>
          <Icon name="info" size={17} />
        </button>
      </header>

      <div className="notice">
        <button
          className="notice-bar"
          type="button"
          aria-expanded={noticeOpen}
          onClick={() => setNoticeOpen(!noticeOpen)}
        >
          <Icon name="alert" size={13} />
          <span className="notice-tag">群公告</span>
          <span className="notice-text">{goalText || "还没有群公告，发消息让 coco 开始工作吧。"}</span>
          <span className="nchev"><Icon name="chevR" size={13} /></span>
        </button>
        {noticeOpen ? (
          <div className="notice-more">
            <b>目标：</b>{goalText || "（空）"}
            {snapshot.state_brief ? (
              <>
                <div className="brief-label">群状态简报</div>
                <div>{snapshot.state_brief}</div>
              </>
            ) : null}
            <div className="nm">
              群状态简报由 coco 维护，新实例的出生包会从这里取；完整原文可用 trace 回放。
            </div>
          </div>
        ) : null}
        {!snapshot.demo && !snapshot.model_configured ? (
          <div className="modelbanner">
            <Icon name="alert" size={13} />
            <span>还没有配置模型，coco 暂时无法工作。</span>
            <button className="linkbtn" type="button" onClick={onOpenSettings}>去配置模型</button>
          </div>
        ) : null}
      </div>

      <MessageStream
        snapshot={snapshot}
        names={names}
        onResolveApproval={onResolveApproval}
        onResolveRole={onResolveRole}
        onResolvePlan={onResolvePlan}
        onOpenInstance={onOpenInstance}
        onOpenArtifact={onOpenArtifact}
        onToast={onToast}
      />

      <Composer
        onSend={onSend}
        connected={wsConnected}
        models={models}
        cocoModel={snapshot.group.coco_model || "default"}
        onChangeCocoModel={onChangeCocoModel}
      />
    </main>
  );
}
