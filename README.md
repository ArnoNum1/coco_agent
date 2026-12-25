# coco_agent

> agent help agent — 群聊式多 Agent 协作工作台

每个群默认有一个主管 **coco**：你在群里说一句，coco 看全局后决定自己回你，还是从**岗位卡**唤起一个或多个 Agent 实例干活；干完回收，最终汇报回到群里。所有消息记进本地事件流水账，模型配置在独立的设置页里完成。

当前状态：**M0 骨架已完成**（方案已对齐，应用代码从 M0 起步）。界面原型见 `docs/mockups/project-room.html`（v2，部分设定仍在向最新方案演进，见 `docs/design.md` 末尾说明）。

## 仓库结构

```text
coco_agent/
├─ pyproject.toml            # Python 3.11+ / hatchling / pytest / ruff
├─ src/coco/
│  ├─ cli.py                 # coco init / start / run / trace
│  ├─ workspace.py           # .coco/ 工作空间骨架初始化
│  ├─ core/
│  │  ├─ config.py           # RoleCard / GroupConfig / ModelsConfig 等 schema
│  │  └─ events.py           # 事件模型 + coco 三类触发规则
│  └─ server/app.py          # 最小 FastAPI 应用（/api/health）
├─ tests/                    # pytest
├─ examples/roles/           # 示例岗位卡（开发者 / 评审 / 架构师）
├─ web/                      # React + Vite + TypeScript 前端源码
├─ docs/
│  ├─ design.md              # 当前对齐后的架构与规则摘要
│  └─ mockups/project-room.html
└─ .github/workflows/ci.yml  # Python + Web CI
```

## 快速开始

前置：Python 3.11+、[uv](https://docs.astral.sh/uv/)、Node.js 20+ / npm。

```bash
uv sync                              # 安装 Python 依赖（含 dev）
uv run pytest                        # 跑测试
uv run ruff check .                  # 代码检查
uv run coco --help                   # CLI
uv run coco init ./demo-workspace    # 建一个空工作空间（.coco/）
```

前端：

```bash
cd web
npm install
npm run build       # 构建到 src/coco/web/dist
npm run dev         # 本地开发（/api、/ws 代理到 127.0.0.1:8765）
```

## CLI（M0）

| 命令 | 状态 |
|---|---|
| `coco init [PATH] [--name] [--force]` | 可用：生成 `.coco/` 骨架（workspace/models/roles/groups/runs/memory，默认群 = owner + coco） |
| `coco start` | 占位，M1 接入本地服务 + 事件演示（`--demo`） |
| `coco run "<goal>"` | 占位，M2 接入真实引擎（无头） |
| `coco trace <run_id>` | 占位，M1/M3 接入回放 |

## 里程碑

- **M0 骨架（已完成）**：`pyproject.toml`、Python 包（配置 schema、事件模型、workspace、CLI、最小 FastAPI 健康检查）、`web/` React + Vite + TS 脚手架、pytest/ruff、GitHub Actions CI、示例岗位卡与文档。
- **M1 事件演示版**：`coco start --demo`（示例事件源驱动群聊 UI / 运行详情）、岗位卡与实例、群内「工作中」、模型配置页骨架。
- **M2 真实引擎**：模型配置页（真实存储 + 测试连接）、OpenAI 兼容 provider、事件驱动 coco（只认三类触发）、岗位卡并发实例、审批 / 完全权限、工具与 worktree、todo 与汇报、`coco run`。
- **M3 打磨**：回放与报告、错误恢复、预算、文档、打包。

## 文档

- [docs/design.md](docs/design.md)：当前对齐后的架构与规则摘要
- [docs/mockups/project-room.html](docs/mockups/project-room.html)：界面原型 v2（coco 中枢版，单文件可直接打开）

## License

MIT © 2026 ArnoNum1。见 [LICENSE](LICENSE)。
