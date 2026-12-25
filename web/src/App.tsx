type MilestoneState = "done" | "next" | "later";

const milestones: Array<{ id: string; title: string; detail: string; state: MilestoneState }> = [
  {
    id: "M0",
    title: "骨架",
    detail: "仓库结构、配置与事件模型、CLI、CI",
    state: "done",
  },
  {
    id: "M1",
    title: "事件演示版",
    detail: "coco start --demo · 群聊 UI · 岗位卡与实例 · 模型配置页骨架",
    state: "next",
  },
  {
    id: "M2",
    title: "真实引擎",
    detail: "模型接入 · 事件驱动 coco · 实例并发 · 权限模式 · 工具",
    state: "later",
  },
  {
    id: "M3",
    title: "打磨",
    detail: "回放与报告 · 错误恢复 · 预算 · 打包",
    state: "later",
  },
];

const stateLabel: Record<MilestoneState, string> = {
  done: "已完成",
  next: "下一步",
  later: "计划中",
};

export default function App() {
  return (
    <div className="page">
      <header className="top">
        <span className="mark" aria-hidden="true">
          <span />
          <span />
        </span>
        <span className="brand">coco_agent</span>
        <span className="chip">M0 骨架</span>
      </header>

      <main className="hero">
        <p className="eyebrow">群聊式多 Agent 协作工作台</p>
        <h1>一个群，一个主管 coco，一支按岗位卡协作的团队。</h1>
        <p className="lead">
          M0 地基已经就绪：Python 包、配置 schema、事件模型、CLI 与 CI；
          下一站 M1 会把群聊界面和 <code>coco start --demo</code> 事件演示跑起来。
        </p>
      </main>

      <section className="grid" aria-label="里程碑">
        {milestones.map((m) => (
          <article key={m.id} className={"milestone " + m.state}>
            <div className="mhead">
              <span className="mid">{m.id}</span>
              <span className="mstate">{stateLabel[m.state]}</span>
            </div>
            <h2>{m.title}</h2>
            <p>{m.detail}</p>
          </article>
        ))}
      </section>

      <footer className="foot">
        <span>本地 Web UI · Python 3.11+ · React + Vite + TS</span>
        <span>MIT License</span>
      </footer>
    </div>
  );
}
