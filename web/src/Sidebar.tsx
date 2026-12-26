import type { GroupSummary } from "./types";
import { colorFor } from "./format";
import { Avatar, Icon } from "./icons";

export function Sidebar({
  groups,
  activeGroupId,
  workspaceName,
  demo,
  onSelect,
  onNewGroup,
  onOpenSettings,
}: {
  groups: GroupSummary[];
  activeGroupId: string | null;
  workspaceName: string;
  demo: boolean;
  onSelect: (id: string) => void;
  onNewGroup: () => void;
  onOpenSettings: () => void;
}) {
  return (
    <aside className="side" aria-label="群聊列表">
      <div className="side-top">
        <span className="brand">
          <svg viewBox="0 0 28 28" width="24" height="24" aria-hidden="true">
            <rect x="2" y="2" width="24" height="24" rx="8" fill="#b85c38" />
            <circle cx="11" cy="12" r="4.2" fill="#fbf6ee" />
            <circle cx="17.4" cy="16.4" r="4.2" fill="#fbf6ee" fillOpacity=".78" stroke="#b85c38" strokeWidth="1.4" />
          </svg>
          <span className="btext">coco_agent</span>
        </span>
        <button className="iconbtn" type="button" aria-label="新建群" title="新建群" onClick={onNewGroup}>
          <Icon name="plus" size={15} />
        </button>
      </div>

      <section className="side-sec">
        <div className="sec-head">
          <span>群聊</span>
          <span className="sec-count">{groups.length}</span>
        </div>
        <div className="grouplist">
          {groups.map((g) => {
            const active = g.id === activeGroupId;
            return (
              <button
                key={g.id}
                className={"group-item" + (active ? " active" : "")}
                type="button"
                onClick={() => onSelect(g.id)}
                aria-current={active ? "true" : undefined}
              >
                <span className="group-avatar" aria-hidden="true">
                  <i style={{ background: colorFor(g.id + "a") }} />
                  <i style={{ background: colorFor(g.id + "b") }} />
                  <i style={{ background: colorFor(g.id + "c") }} />
                  <i style={{ background: colorFor(g.id + "d") }} />
                </span>
                <span className="g-info">
                  <span className="g-name">{g.name}</span>
                  <span className="g-prev">{g.goal || (g.role_count > 0 ? g.role_count + " 个岗位" : "还没有岗位卡")}</span>
                </span>
                {g.working_count > 0 ? (
                  <span className="g-working" title={g.working_count + " 个实例工作中"}>
                    <span className="spin" />
                    <span>{g.working_count}</span>
                  </span>
                ) : (
                  <span className="g-time">{g.role_count > 0 ? g.role_count + " 岗" : "空"}</span>
                )}
              </button>
            );
          })}
          {groups.length === 0 ? <div className="run-empty">还没有群，点右上角 + 新建一个。</div> : null}
        </div>
      </section>

      <div className="side-foot">
        <Avatar text="你" me />
        <span className="foot-name">你 · 群主</span>
        <span className="foot-note" title={workspaceName}>
          {demo ? "演示模式" : workspaceName}
        </span>
        <button
          className="iconbtn"
          type="button"
          title="设置 · 模型配置"
          aria-label="设置 · 模型配置"
          onClick={onOpenSettings}
        >
          <Icon name="settings" size={16} />
        </button>
      </div>
    </aside>
  );
}
