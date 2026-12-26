import { useEffect, useState } from "react";
import type { Artifact, Instance, RoleCard, Snapshot } from "./types";
import {
  colorFor,
  fmtClock,
  fmtElapsed,
  instanceAvatarText,
  roleAvatarText,
  statusLabel,
  statusTone,
  taskLabel,
} from "./format";
import { Avatar, Icon } from "./icons";
import { MarkdownView } from "./markdown";

const PERM_LABEL: Record<string, string> = { approval: "审批模式", full: "完全权限" };
const PERM_DESC: Record<string, string> = {
  approval: "只读直接放行；写文件、编辑、跑测试等有副作用动作先弹审批给你",
  full: "岗位卡里的工具直接使用，不再逐次询问",
};
const TODO_LABELS: Record<string, string> = { done: "完成", in_progress: "进行中", pending: "待办", blocked: "阻塞" };

function ModeChip({ mode }: { mode: string }) {
  const cls = mode === "full" ? "full" : "approval";
  return <span className={"modechip " + cls}>{PERM_LABEL[cls]}</span>;
}

function TodoRow({ item }: { item: { s: string; t: string } }) {
  const s = item.s === "done" || item.s === "in_progress" || item.s === "blocked" ? item.s : "pending";
  const mark =
    s === "done" ? <Icon name="check" size={10} /> : s === "in_progress" ? <Icon name="clock" size={10} /> : s === "blocked" ? <Icon name="x" size={10} /> : null;
  return (
    <div className={"trow " + s}>
      <span className="tmark">{mark}</span>
      <span className="tt">{item.t}</span>
      <span className="tstate">{TODO_LABELS[s]}</span>
    </div>
  );
}

function RunDetail({
  snapshot,
  inst,
  onSelectInstance,
  onOpenRole,
  onStopInstance,
}: {
  snapshot: Snapshot;
  inst: Instance | null;
  onSelectInstance: (id: string) => void;
  onOpenRole: (roleId: string) => void;
  onStopInstance: (id: string) => void;
}) {
  const [now, setNow] = useState(Date.now());
  const working = inst ? inst.working : false;

  useEffect(() => {
    if (!working) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [working, inst ? inst.id : ""]);

  if (snapshot.instances.length === 0) {
    return (
      <div className="empty-panel">
        <div className="empty-title">还没有实例</div>
        <div className="empty-sub">coco 唤起实例后会显示在这里；点群头部的工作中标签也能查看运行详情。</div>
      </div>
    );
  }

  return (
    <div className="run-detail">
      <div className="inst-tabs" aria-label="实例列表">
        {snapshot.instances.map((it) => (
          <button
            key={it.id}
            className={"inst-tab" + (inst && it.id === inst.id ? " active" : "")}
            type="button"
            onClick={() => onSelectInstance(it.id)}
            title={it.task}
          >
            <span className={"idot " + statusTone(it.status)} />
            {it.display_name}
          </button>
        ))}
      </div>

      {!inst ? (
        <div className="empty-panel small"><div className="empty-sub">选择上方一个实例查看运行详情。</div></div>
      ) : (
        <>
          <div className="run-head">
            <Avatar text={instanceAvatarText(inst.display_name)} color={colorFor(inst.role_id)} />
            <div className="run-id">
              <div className="run-nameline">
                <h3>{inst.display_name}</h3>
                <span className={"status " + statusTone(inst.status)}>
                  {inst.working ? (
                    <span className="spin" />
                  ) : inst.status === "done" ? (
                    <Icon name="check" size={11} />
                  ) : (
                    <Icon name="x" size={11} />
                  )}
                  {statusLabel(inst.status)}
                </span>
              </div>
              <div className="run-role">
                <button className="rolelink" type="button" onClick={() => onOpenRole(inst.role_id)}>{inst.role_name}</button>
                <span className="mono"> · {inst.role_id}</span>
              </div>
            </div>
          </div>

          <div className="run-task"><b>当前任务</b> · {inst.task}</div>
          <div className="run-elapsed">
            {inst.working ? "已用时 " : "用时 "}
            {fmtElapsed(inst.started_at, inst.finished_at, now)}
            {inst.started_at ? " · 开始于 " + fmtClock(inst.started_at) : ""}
            {inst.finished_at ? " · 结束于 " + fmtClock(inst.finished_at) : ""}
          </div>
          {inst.worktree ? (
            <div className="run-worktree" title="实例的独立 git worktree">
              <Icon name="code" size={12} />
              <span className="rw-branch mono">{inst.branch || "worktree"}</span>
              <span className="rw-path mono">{inst.worktree}</span>
            </div>
          ) : null}

          <ul className="steps">
            {inst.steps.length === 0 ? (
              <li className="rstep todo">
                <span className="sdot" />
                <div className="stext"><div className="stitle">等待实例开始工作…</div></div>
              </li>
            ) : (
              inst.steps.map((st, i) => {
                const s = st.s === "done" || st.s === "active" || st.s === "waiting" ? st.s : "todo";
                const icon =
                  s === "done" ? <Icon name="check" size={11} /> : s === "active" ? <span className="spin" /> : s === "waiting" ? <Icon name="clock" size={11} /> : null;
                return (
                  <li key={i} className={"rstep " + s}>
                    <span className="sdot">{icon}</span>
                    <div className="stext">
                      <div className="stitle">{st.t}</div>
                      {st.m ? <div className="smeta">{st.m}</div> : null}
                    </div>
                  </li>
                );
              })
            )}
          </ul>

          <div className="todo-sec">
            <div className="todo-head">
              <span className="th-l">个人待办 todo_list</span>
              <span className="th-r">本人 · 上级 coco · 你可见</span>
            </div>
            {inst.todo.length === 0 ? (
              <div className="todo-note" style={{ marginTop: 0 }}>暂无待办</div>
            ) : (
              inst.todo.map((t, i) => <TodoRow key={i} item={t} />)
            )}
            <div className="todo-note">更新走 todo_write，不会叫醒任何人；你作为群主在前端全可见。</div>
          </div>

          {inst.working ? (
            <div className="prof-actions">
              <button className="btn ghost danger" type="button" onClick={() => onStopInstance(inst.id)}>
                <Icon name="stop" size={12} />停止实例
              </button>
              <span className="tiny">停止后实例被回收，岗位卡保留。</span>
            </div>
          ) : null}

          <div className="run-note">
            {inst.status === "done"
              ? "已在群里发最终汇报" + (inst.finished_at ? " · " + fmtClock(inst.finished_at) : "")
              : inst.status === "failed"
                ? "实例运行失败，详情见群内系统消息。"
                : inst.status === "stopped"
                  ? "实例已被停止。"
                  : "完成后会在群里发最终汇报；拿不准会先问 coco。"}
          </div>
        </>
      )}
    </div>
  );
}

function GroupInfo({
  snapshot,
  onRoleView,
  onOpenArtifact,
  onOpenInstance,
  onNewRole,
  modelOptions,
  onSaveGroupSettings,
}: {
  snapshot: Snapshot;
  onRoleView: (roleId: string) => void;
  onOpenArtifact: (artifact: Artifact) => void;
  onOpenInstance: (id: string) => void;
  onNewRole: () => void;
  modelOptions: string[];
  onSaveGroupSettings: (data: { coco_model?: string; goal?: string }) => void;
}) {
  const roles = snapshot.roles;
  const [cocoModel, setCocoModel] = useState(snapshot.group.coco_model || "default");
  useEffect(() => {
    setCocoModel(snapshot.group.coco_model || "default");
  }, [snapshot.group.coco_model]);
  const workingByRole = new Map<string, number>();
  for (const inst of snapshot.instances) {
    if (inst.working) workingByRole.set(inst.role_id, (workingByRole.get(inst.role_id) || 0) + 1);
  }
  return (
    <div className="info">
      <section className="isec">
        <div className="ih"><span>群公告</span><span className="mono">GOAL</span></div>
        <div className="goal-txt">{snapshot.group.goal || "（还没有填写群公告）"}</div>
        <div className="groupmodel">
          <label htmlFor="group-coco-model">coco 模型</label>
          <select
            id="group-coco-model"
            className="input"
            value={cocoModel}
            onChange={(e) => {
              const value = e.target.value;
              setCocoModel(value);
              onSaveGroupSettings({ coco_model: value });
            }}
          >
            <option value="default">default（跟随全局默认模型）</option>
            {modelOptions.filter((m) => m !== "default").map((m) => <option key={m} value={m}>{m}</option>)}
            {cocoModel !== "default" && modelOptions.indexOf(cocoModel) < 0 ? (
              <option value={cocoModel}>{cocoModel}（当前）</option>
            ) : null}
          </select>
        </div>
        {snapshot.state_brief ? (
          <div className="brief-box">
            <div className="brief-label">群状态简报</div>
            <div>{snapshot.state_brief}</div>
          </div>
        ) : null}
      </section>

      <section className="isec">
        <div className="ih">
          <span>群成员</span>
          <span className="ih-right">
            {roles.length + 2} 人
            <button className="linkbtn" type="button" onClick={onNewRole}>
              <Icon name="plus" size={11} />新建岗位卡
            </button>
          </span>
        </div>
        <div className="mlist">
          <div className="mrow">
            <Avatar text="你" me />
            <span className="mname2">你</span>
            <span className="mrole2">群主 · 负责人</span>
            <span className="mtail"><span className="sd" />群主</span>
          </div>
          <div className="mrow">
            <Avatar text="co" color="#b85c38" />
            <span className="mname2">coco</span>
            <span className="mrole2">主管 · 调度中枢</span>
            <span className="mtail working"><span className="sd" />主管</span>
          </div>
          {roles.map((r) => {
            const w = workingByRole.get(r.id) || 0;
            return (
              <button key={r.id} className="mrow" type="button" onClick={() => onRoleView(r.id)}>
                <Avatar text={roleAvatarText(r.name)} color={colorFor(r.id)} />
                <span className="mname2">{r.name}</span>
                <span className="mrole2">{r.summary || (r.permission_mode === "full" ? "完全权限" : "审批模式")}</span>
                <span className={"mtail" + (w > 0 ? " working" : "")}>
                  {w > 0 ? <><span className="spin" />{w} 工作中</> : <><span className="sd" />上限 {r.max_concurrent}</>}
                </span>
              </button>
            );
          })}
        </div>
        {roles.length === 0 ? (
          <div className="todo-note" style={{ margin: "6px 6px 0" }}>
            还没有岗位卡。点右上角「新建岗位卡」，或让 coco 在群里发起新建确认。
          </div>
        ) : null}
        <p className="todo-note" style={{ margin: "6px 6px 0" }}>
          点岗位卡看设定卡、并发上限与历史实例；coco 唤起的是岗位卡的临时实例，用完回收。
        </p>
      </section>

      <section className="isec">
        <div className="ih"><span>群待办</span><span>{snapshot.tasks.length}</span></div>
        {snapshot.tasks.length === 0 ? (
          <div className="todo-note" style={{ marginTop: 0 }}>暂无群待办。coco 或实例可通过 update_group_todo / update_task 维护。</div>
        ) : (
          snapshot.tasks.map((t) => {
            const st = t.status;
            const cls = st === "done" ? "done" : st === "active" || st === "in_progress" ? "active" : st === "failed" || st === "blocked" ? "blocked" : "todo-i";
            const ic =
              st === "done" ? <Icon name="check" size={13} /> : st === "active" || st === "in_progress" ? <Icon name="clock" size={13} /> : st === "failed" || st === "blocked" ? <Icon name="x" size={13} /> : <Icon name="circle" size={13} />;
            const hasInst = snapshot.instances.some((i) => i.id === t.id);
            return (
              <button
                key={t.id}
                className={"todo todo-btn " + cls + (hasInst ? "" : " static")}
                type="button"
                onClick={() => { if (hasInst) onOpenInstance(t.id); }}
              >
                {ic}
                <span className="tt">{t.title}</span>
                <span className="tby">{t.by} · {taskLabel(t.status)}</span>
              </button>
            );
          })
        )}
      </section>

      <section className="isec">
        <div className="ih"><span>群文件</span><span>{snapshot.artifacts.length}</span></div>
        {snapshot.artifacts.length === 0 ? (
          <div className="todo-note" style={{ marginTop: 0 }}>暂无群文件。实例汇报时附带的产物会出现在这里。</div>
        ) : (
          snapshot.artifacts.map((a) => (
            <button key={a.id} className="frow" type="button" onClick={() => onOpenArtifact(a)}>
              <span className="fic"><Icon name={a.kind === "diff" ? "code" : "file"} size={13} /></span>
              <span className="fmain">
                <span className="fname">{a.name}</span>
                <span className="fdesc">{a.by}{a.desc ? " · " + a.desc : ""}</span>
              </span>
              <span className="fstat"><Icon name="chevR" size={12} /></span>
            </button>
          ))
        )}
      </section>
    </div>
  );
}

function RoleProfile({
  role,
  snapshot,
  onBack,
  onOpenInstance,
  onEdit,
}: {
  role: RoleCard;
  snapshot: Snapshot;
  onBack: () => void;
  onOpenInstance: (id: string) => void;
  onEdit: () => void;
}) {
  const instances = snapshot.instances.filter((i) => i.role_id === role.id);
  return (
    <div>
      <button className="backlink" type="button" onClick={onBack}>
        <Icon name="chevL" size={12} /> 群信息
      </button>
      <div className="prof-head">
        <Avatar text={roleAvatarText(role.name)} color={colorFor(role.id)} />
        <div>
          <h3>{role.name}<span className="ptag">岗位卡</span></h3>
          <p className="pquote">{role.persona ? "“" + role.persona + "”" : role.summary || "（暂无简介）"}</p>
        </div>
      </div>
      <dl className="kv">
        <dt>简介</dt><dd>{role.summary || "（空）"}</dd>
        <dt>模型</dt><dd className="mono" style={{ fontSize: 11 }}>{role.model || "default"}</dd>
        <dt>权限</dt>
        <dd>
          <div className="modewrap">
            <ModeChip mode={role.permission_mode} />
            <span className="modedesc">{PERM_DESC[role.permission_mode] || ""}</span>
          </div>
        </dd>
        <dt>并发</dt><dd>最多同时 {role.max_concurrent} 个实例</dd>
        <dt>工具</dt>
        <dd>
          {role.tools.length > 0 ? (
            <span className="chips">{role.tools.map((t) => <span key={t} className="tagchip">{t}</span>)}</span>
          ) : "（无领域工具）"}
        </dd>
        <dt>指令</dt><dd style={{ whiteSpace: "pre-wrap" }}>{role.instructions || "（空）"}</dd>
      </dl>

      <div className="todo-sec">
        <div className="todo-head">
          <span className="th-l">岗位职责说明（Markdown）</span>
          <span className="th-r mono">.coco/roles/{role.id}.md</span>
        </div>
        {(role.markdown || "").trim() ? (
          <MarkdownView text={role.markdown} />
        ) : (
          <div className="todo-note" style={{ marginTop: 0 }}>还没有职责说明，点下方「编辑岗位卡」或让 coco 补写。</div>
        )}
      </div>

      <div className="todo-sec">
        <div className="todo-head">
          <span className="th-l">实例记录</span>
          <span className="th-r">{instances.length} 个</span>
        </div>
        {instances.length === 0 ? (
          <div className="todo-note" style={{ marginTop: 0 }}>还没有唤起过实例。</div>
        ) : (
          instances.map((inst) => (
            <button key={inst.id} className="mrow" type="button" onClick={() => onOpenInstance(inst.id)}>
              <Avatar text={instanceAvatarText(inst.display_name)} color={colorFor(inst.role_id)} />
              <span className="mname2">{inst.display_name}</span>
              <span className="mrole2">{inst.task}</span>
              <span className={"mtail" + (inst.working ? " working" : "")}>
                {inst.working ? <span className="spin" /> : <span className="sd" />}
                {statusLabel(inst.status)}
              </span>
            </button>
          ))
        )}
        <div className="todo-note">实例用完回收，岗位卡长期保留在群里。</div>
      </div>

      <div className="prof-actions">
        <button className="btn primary" type="button" onClick={onEdit}>
          <Icon name="edit" size={13} />编辑岗位卡
        </button>
        <span className="tiny mono">.coco/roles/{role.id}.yaml · .md</span>
      </div>
    </div>
  );
}

export function RightPanel({
  snapshot,
  tab,
  onTab,
  selectedInstanceId,
  onSelectInstance,
  roleView,
  onRoleView,
  onEditRole,
  onOpenArtifact,
  onStopInstance,
  modelOptions,
  onSaveGroupSettings,
}: {
  snapshot: Snapshot;
  tab: "run" | "info";
  onTab: (tab: "run" | "info") => void;
  selectedInstanceId: string | null;
  onSelectInstance: (id: string) => void;
  roleView: string | null;
  onRoleView: (roleId: string | null) => void;
  onEditRole: (role: RoleCard | null) => void;
  onOpenArtifact: (artifact: Artifact) => void;
  onStopInstance: (instanceId: string) => void;
  modelOptions: string[];
  onSaveGroupSettings: (data: { coco_model?: string; goal?: string }) => void;
}) {
  const inst = snapshot.instances.find((i) => i.id === selectedInstanceId) || null;
  const role = roleView ? snapshot.roles.find((r) => r.id === roleView) || null : null;

  return (
    <aside className="panel" aria-label="群详情">
      <div className="ptabs" role="tablist">
        <button
          className={"ptab" + (tab === "run" ? " active" : "")}
          type="button"
          role="tab"
          aria-selected={tab === "run"}
          onClick={() => onTab("run")}
        >
          运行详情
        </button>
        <button
          className={"ptab" + (tab === "info" ? " active" : "")}
          type="button"
          role="tab"
          aria-selected={tab === "info"}
          onClick={() => { onRoleView(null); onTab("info"); }}
        >
          群信息
        </button>
      </div>
      <div className="pbody">
        {tab === "run" ? (
          <RunDetail
            snapshot={snapshot}
            inst={inst}
            onSelectInstance={onSelectInstance}
            onOpenRole={(rid) => { onRoleView(rid); onTab("info"); }}
            onStopInstance={onStopInstance}
          />
        ) : role ? (
          <RoleProfile
            role={role}
            snapshot={snapshot}
            onBack={() => onRoleView(null)}
            onOpenInstance={(id) => { onSelectInstance(id); onTab("run"); }}
            onEdit={() => onEditRole(role)}
          />
        ) : (
          <GroupInfo
            snapshot={snapshot}
            onRoleView={onRoleView}
            onOpenArtifact={onOpenArtifact}
            onOpenInstance={(id) => { onSelectInstance(id); onTab("run"); }}
            onNewRole={() => onEditRole(null)}
            modelOptions={modelOptions}
            onSaveGroupSettings={onSaveGroupSettings}
          />
        )}
      </div>
    </aside>
  );
}
