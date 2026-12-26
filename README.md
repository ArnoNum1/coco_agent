# coco_agent

> 群聊式多 Agent 协作工作台：每个群默认一个主管 **coco**，按**岗位卡**唤起临时实例干活；本地 Web UI 为主，无头 CLI 复用同一内核。

当前状态：**v0.4.0 可用**。Windows 桌面版 `coco-agent.exe` 已可双击打开独立工作台窗口（WebView2）；演示模式（`coco start --demo`）与真实引擎（事件驱动 coco、岗位卡并发实例与职责 Markdown、dsh 风格全局模型配置/多协议适配/凭据引用与重试/辅助模型、可搜索模型选择器、权限预设与闭合审批、工具执行流水线/超时/循环提醒、共享任务 DAG 任务板、计划模式、事件日志压缩与输出裁剪、运行时上下文快照与回放、实例 git worktree 隔离、`coco run/trace`、组织架构导出导入）已落地，后端带着 137 项 pytest 测试，界面经过无头浏览器端到端验证（含旧版 32 项回归 + 新版 26 项检查），exe 经冻结自检、真实窗口与单实例关窗验证。

## 已经能做什么

- **群聊式本地 Web UI**（React 19 + Vite + TypeScript，构建后由 FastAPI 静态托管）：
  - PC 微信式三栏：左 = 群列表；中 = 群聊（你的消息、coco 分派/回复、实例最终汇报、`@coco` 提问、审批卡、计划确认卡、新建/修改岗位卡确认卡）+ 群公告条 + 输入框（带 coco 模型选择器与计划模式开关）；右 = 运行详情 / 群信息（公告与群状态简报、可搜索分组 coco 模型选择器与推理等级、权限预设、共享任务板、岗位卡名册、群待办、群文件）。
  - 正在工作的实例挂在**群头部**（小标签 + 转圈）；点开看运行步骤、个人 todo_list，可停止实例；点岗位卡看设定卡、渲染后的职责 Markdown、历史实例，可直接编辑岗位卡（名称、简介、人设、指令、职责 Markdown、模型与推理等级、权限预设/审批策略/沙箱模式、并发上限、领域工具）。
  - 窄屏自动堆叠为单列（顶部群栏 → 聊天 → 运行详情/群信息）。
- **事件驱动引擎**：所有事件追加写入 `.coco/runs/<group>/events.jsonl`；**只有三类事件叫醒 coco**：`user.message`、`agent.report`、`agent.question`（同群串行、短时防抖合并、可沉默）。审批结果、`todo` 更新、内部步骤、coco 自己的消息都不会触发。
- **岗位卡与临时实例**：coco 从岗位卡唤起实例（可并行多个），受岗位卡 `max_concurrent` 与群 `max_running_instances` 双重限制；实例用完回收，岗位卡长期保留。新建或修改岗位卡都由 coco 发起确认卡（修改以现有设定为底），**权限模式、模型、并发上限与职责 Markdown 由你最终确认**；coco 的上下文带可用模型清单，可以按职责指定岗位卡模型（后端校验必须是已启用模型或 default）。每张岗位卡配一份独立职责 Markdown（`.coco/roles/<role_id>.md`），由 coco 在确认卡里起草、你确认或修改后保存，资料页渲染展示，实例出生时也会看到，组织导出导入一并带走。
- **权限与审批（dsh 对齐）**：权限预设把沙箱模式与审批策略打包（`workspace-write` = 工作区可写 + `ask`；`danger-full-access` = 完全放开 + `never`；`custom` 派生），岗位卡与群信息均可选；只读沙箱会在审批前直接拒绝有副作用工具。审批结果是闭合集合 `allowed-once / rejected / cancelled / unavailable`，除 `allowed-once` 外一律按拒绝处理；`approval_policy=never` 不询问直接拒绝；审批请求/结果成对写审计日志但不进入模型上下文。审批卡只有群主能批/拒，结果直接给实例，不叫醒 coco。coco 每次被叫醒（一次审视）最多发一条群文本消息：已经用 `send_message` 说明过就不再补发总结，避免重复。群待办与群文件全员可读，更新走 `update_group_todo / update_task` 或共享任务板 `team_task_*`，不唤醒任何人。
- **记忆、压缩与上下文（dsh 对齐）**：coco 群聊上下文在约 75% `context_window` 时压缩，写 `compaction.start → compaction.summary → compaction.end` 事件（带锁、被遮蔽消息序号、摘要块与 token 估算；崩溃遗留锁下次自动清理），摘要从事件日志投影，原文始终保留并可 `search_history / read_history`；`.coco/memory/<group>/coco_memory.json` 仅作兼容缓存。实例运行中溢出先按固定头尾预算裁剪超大工具结果（`compaction.prune`，原文仍在日志），再压成工作笔记。每次模型请求写 `llm.request`（完整 messages、模型/协议/上下文窗口/推理等级）与 `llm.attempt`，失败重试先持久化 `llm.retry` 再等待，失败分片/重试不进入模型历史；`core/replay.py` 可从日志重建模型可见消息。运行时上下文按来源分节哈希快照（群信息、简报、模型、岗位、实例、worktree、压缩摘要、权限/计划、任务板），变化才写 `context.snapshot`。支持 `/plan` 计划模式（`exit_plan_mode` 提交计划，群主批准或继续规划）与 `/compact` 手动压缩。
- **工具与执行流水线（dsh 对齐）**：coco 有管理工具（`send_message / spawn_instance / stop_instance / interrupt_agent / propose_role_card / update_group_state / update_group_todo / exit_plan_mode / team_task_*`）与只读工具（`search_history / read_history / read_group_state / read_tasks / list_agents / list_roles / list_members / team_task_list / team_task_get / list_artifacts / read_artifact`），不碰业务工具；实例有 `ask_coco / post_report / todo_write / update_task / send_message / wait_agent / list_agents / interrupt_agent / team_task_*` + 同一组只读工具 + 岗位卡授权的领域工具（`read / grep / git_diff / git_log / write / edit / run_tests`）。工具调用统一经过 `tool.call → pre-execute（含只读沙箱与审批）→ 单调守卫 → 执行（工具声明超时）→ post-execute（含重复调用提醒）→ tool.result` 流水线；相同参数连续调用 3/5/8 次注入建议性循环提醒，实例 todo 超过设定步数未更新会注入待办提醒。
- **实例 worktree 隔离**：工作空间是 git 仓库根目录时，每个实例自动获得独立 worktree（`.coco/worktrees/<群>/<实例>`）和分支（`coco/<岗位>-<实例 id>`），领域工具全部在 worktree 内执行；有改动的 worktree 在实例结束后保留供验收/合并（运行详情显示分支与路径），无改动的自动清理；评审等后续实例可用 `spawn_instance(worktree=原实例 id 或分支名)` 复用同一 worktree。非 git 仓库自动回退到工作空间根目录。
- **全局模型配置（dsh 对齐）**：
  - 写只凭据：真密钥存 `$COCO_HOME/.credentials.yaml`（版本化 `refs`，可热重载），`models.yaml` 只存凭据引用（如 `DEEPSEEK_API_KEY`）；解析顺序「已保存密钥 > 启动环境 > 项目 .env > 主目录 .env」；界面只显示脱敏预览，支持更换/清除（清除后自动回退环境变量）。
  - 服务商目录与多协议：内置 DeepSeek/OpenAI/Anthropic/Gemini/Moonshot/Zhipu 预设可一键填充，也可自定义；显式协议 `openai-completions / openai-responses / anthropic-messages / google-generative-ai`，一个服务商一种协议；Provider ID 永久不可变。
  - 模型探测：用表单当前地址/协议/密钥探测（未保存不落盘）；支持 `data` 数组、`models` 映射、Gemini 列表与多种元数据别名，解析上下文、最大输出、输入模态；结果先展示可搜索、可勾选的探测列表（已有模型默认勾选，未列出的已有模型保持不变），同时保留「一键添加全部（N 个）」（批量默认上下文 128000 可改，元数据优先，已存在跳过）。
  - 模型元数据：输入类型（text/image）、推理等级映射（档位→API 值）、模型排序（上移/下移）、启用状态；服务商级重试策略（normal/always、重试次数、错误码、初始/上限退避、抖动、尊重 Retry-After）。
  - 模型选择与辅助模型：按服务商分组、可搜索的模型选择器（群信息与输入框共用，Escape/方向键/Enter 可用），模型不可用时显示提醒而非静默替换；群与岗位卡可设模型与推理等级，下一请求生效；压缩摘要/标题生成可单独配置辅助模型（automatic 自动挑轻量模型、primary 跟随主模型或指定 provider::model，可选推理等级）。
  - 设置契约：模型配置带 revision，过期写入返回 409；支持模型目录/凭据查询接口与「打开配置文件」。全局配置位于 `COCO_HOME`（默认 `~/.coco`）的 `models.yaml` + `.credentials.yaml`（保留 `secrets.yaml` 兼容镜像），不随工作空间或组织复制，不写进岗位卡；界面与接口不回传明文密钥。
- **共享任务板与实例协作（dsh 对齐）**：`team_task_create / list / get / update` 提供带依赖（`blocked_by` DAG）、负责人、写入范围提示、revision CAS 防覆盖、墓碑删除与 256 任务上限的共享任务板；写入范围重叠会给出警告但不阻塞；仅 coco 可分配/重分配，实例可认领/完成/释放/重开自己的任务；实例之间可用 `list_agents / send_message / wait_agent` 通信，coco 可用 `interrupt_agent` 中断。
- **组织架构复制**：`coco export-org` / `coco import-org` 带走岗位卡设定、职责 Markdown 与汇报关系（全部岗位向 coco 汇报），不带群、记忆、todo、聊天、运行记录或产物。
- **CLI**：`init / start / run / trace / export-org / import-org`。

## 快速开始

前置：Python 3.11+、[uv](https://docs.astral.sh/uv/)、Node.js 20+ / npm。

~~~bash
uv sync
cd web && npm install && npm run build && cd ..
~~~

### 桌面版 exe（Windows，双击即用）

每个较大版本升级会在 GitHub Releases 附带一个 Windows x64 单文件 exe（命名 `coco-agent-vX.Y.Z-windows-x64.exe`，约 20MB，不依赖本机 Python / Node / uv）；本地构建产物按版本归档在 `dist/vX.Y.Z/` 文件夹（只放 exe）：

1. 从 GitHub Releases 下载 exe，放到任意项目文件夹（也可单独放一个空文件夹）；
2. 双击 `coco-agent.exe` 即可打开独立桌面窗口（WebView2）；首次会自动在 **exe 所在目录**初始化 `.coco/` 工作空间；
3. 再次双击同一个 exe 只会复用已运行的服务并打开新窗口；关闭最后一个窗口时本地服务自动停止；运行日志在 `.coco/desktop.log`；
4. 找不到 WebView2 时会自动回退到 Edge 应用窗口 / 默认浏览器；若 exe 所在目录不可写，会回退到 `~/.coco/workspace`。

可选参数（右键快捷方式里加）：`--workspace PATH` 指定其他工作空间、`--port N`、`--demo` 演示模式；自检：`coco-agent.exe --smoke-test out.json`。

本地构建 exe：

~~~bash
uv sync --extra desktop          # 安装 pywebview + 构建依赖
cd web && npm ci && npm run build && cd ..
uv run python scripts/build_exe.py
# 产物：dist/v0.4.0/coco-agent-v0.4.0-windows-x64.exe
~~~

发布新版本 exe（较大版本升级）：更新 `pyproject.toml / src/coco/__init__.py / web/package.json` 版本号并提交，然后推送 tag，GitHub Actions 工作流 `Release` 会自动跑测试、构建前端、打包并自检 exe，再把它挂到该版本的 GitHub Release：

~~~bash
git tag vX.Y.Z
git push origin vX.Y.Z
~~~

### 演示模式（不需要 API Key / 工作空间）

~~~bash
uv run coco start --demo --no-browser --port 8765
# 打开 http://127.0.0.1:8765
~~~

不带 `--port` 时会自动挑一个空闲端口并默认打开浏览器；如果 8765 被占用请换端口。演示模式内置「登录态 401 修复」群、3 张岗位卡、审批卡、待确认岗位卡与 3 个产物；模型配置只写入本次进程的临时目录，不会动你的 `~/.coco`。

### 真实模式

~~~bash
uv run coco init ./my-project --name "我的项目"
uv run coco start --workspace ./my-project
~~~

打开页面后：左下角齿轮 → **模型配置** → 添加服务商（可从内置目录选 DeepSeek/OpenAI/Anthropic/Gemini 等，也可自定义地址与协议；填 API Key 或环境变量引用；测试连接后搜索/勾选或一键添加模型；按需配重试策略与辅助模型）→ 保存 → 设默认模型 → 回群聊发消息。Coco 会按三类触发被叫醒；没配模型时它会在群里提示去配置。

无头运行与时间线：

~~~bash
uv run coco run "修复登录态偶发 401，并补回归测试" --workspace ./my-project --timeout 180
uv run coco trace default --workspace ./my-project
~~~

组织架构复制：

~~~bash
uv run coco export-org org.yaml --workspace ./a
uv run coco init ./b
uv run coco import-org org.yaml --workspace ./b
~~~

## CLI

| 命令 | 说明 |
|---|---|
| `coco init [PATH] [--name] [--force]` | 生成 `.coco/` 骨架（workspace / roles / groups / runs / memory；默认群只有你 + coco） |
| `coco start [--workspace PATH] [--port N] [--host H] [--demo] [--no-browser]` | 启动本地服务：REST + WebSocket + 已构建前端 |
| `coco run "<goal>" [--workspace PATH] [--group ID] [--timeout SEC]` | 真实引擎无头跑一轮，结束后打印群聊记录与实例；超时退出码 2 |
| `coco trace <group> [--workspace PATH] [--limit N]` | 回放该群事件账本时间线 |
| `coco export-org <out.yaml> [--workspace PATH]` | 导出岗位卡设定、职责 Markdown 与汇报关系 |
| `coco import-org <org.yaml> [--workspace PATH]` | 导入岗位卡到另一个工作空间（不动群/记忆/记录） |

## 数据与配置位置

~~~text
<project>/.coco/                 # 运行时工作空间（已在 .coco/.gitignore 忽略）
├─ workspace.yaml                # 工作空间名与版本
├─ roles/<role>.yaml             # 岗位卡
├─ roles/<role>.md               # 岗位职责说明（Markdown，coco 起草 / 可编辑）
├─ groups/<group>.yaml           # 群配置（名称、公告、岗位卡列表、并发/权限预设/任务板/提醒等设置）
├─ runs/<group>/events.jsonl     # 追加式事件账本（version=2；LLM 请求/尝试/重试、工具调用/结果、
│                                #   审批、任务板、计划、压缩、上下文快照等，可 trace / 回放）
├─ memory/<group>/coco_memory.json  # 兼容缓存（压缩摘要已以 compaction.summary 事件为准）
└─ worktrees/<group>/<instance>/ # 实例独立 git worktree（仅 git 仓库；有改动时保留）

$COCO_HOME 或 ~/.coco/            # 全局模型配置（不随工作空间走）
├─ models.yaml                   # 服务商/协议/凭据引用/重试策略/模型/默认模型/辅助模型/revision
├─ .credentials.yaml             # 只写凭据存储（版本化 refs，支持热重载/更换/清除）
└─ secrets.yaml                  # 兼容旧版的镜像（新逻辑以 .credentials.yaml 为准）
~~~

## 仓库结构

~~~text
coco_agent/
├─ pyproject.toml                # Python 3.11+ / hatchling / pytest / ruff
├─ coco-agent.spec               # PyInstaller 单文件 exe 配置（内嵌前端 dist 与 pywebview）
├─ scripts/build_exe.py          # 本地/CI 构建 exe 脚本
├─ packaging/coco-agent.ico      # exe 图标
├─ src/coco/
│  ├─ cli.py                     # init / start / run / trace / export-org / import-org
│  ├─ desktop.py                 # 桌面 exe 入口：独立窗口、默认工作空间=exe目录、单实例、关窗停服务
│  ├─ appconfig.py               # 全局 ModelRegistry（models.yaml + 凭据引用）、目录、模型探测、revision
│  ├─ credentials.py             # 只写凭据存储 .credentials.yaml + 环境/.env 兜底 + 脱敏描述
│  ├─ provider_catalog.py        # 内置服务商/协议/辅助任务目录
│  ├─ workspace.py               # .coco/ 工作空间骨架
│  ├─ core/
│  │  ├─ config.py               # RoleCard / GroupConfig / ProviderConfig / ModelInfo / RetryPolicy 等 schema
│  │  ├─ events.py               # EventType（含 LLM/工具/任务板/计划/压缩事件）+ 三类触发规则
│  │  ├─ store.py                # WorkspaceStore：群/岗位卡读写、组织架构导出导入
│  │  ├─ ledger.py               # 事件账本 JSONL（schema 版本校验/旧格式兼容）
│  │  ├─ room.py                 # 事件归约成快照（审批、岗位卡、任务板、计划、上下文、产物）
│  │  ├─ archive.py              # 群可见消息视图、search_history / read_history
│  │  ├─ llm.py                  # 多协议 LLM 适配器（OpenAI Chat/Responses/Anthropic/Gemini）、prepare_call、重试算法
│  │  ├─ permissions.py          # 权限预设、闭合审批结果（allowed-once/rejected/cancelled/unavailable）
│  │  ├─ toolpipe.py             # 工具执行流水线（pre/guards/timeout/post）+ 重复调用提醒守卫
│  │  ├─ team.py                 # 共享任务板 DAG / revision CAS / writeScopes / 墓碑
│  │  ├─ compaction.py           # token 估算与超大工具输出确定性裁剪
│  │  ├─ context.py              # 运行时上下文分节哈希快照
│  │  ├─ replay.py               # 从事件日志重建模型请求/消息与回放摘要
│  │  ├─ prompts.py              # coco / 实例 / 计划模式 / 摘要 / 工作笔记压缩提示词
│  │  ├─ domaintools.py          # 领域工具（read/grep/git/write/edit/run_tests，声明超时预算）
│  │  ├─ worktree.py             # 实例独立 git worktree 创建 / 清理 / 改动检测
│  │  ├─ tooldefs.py             # coco / 实例工具定义（任务板、计划、实例协作、岗位卡确认）
│  │  ├─ triggers.py             # CocoScheduler：防抖 + 同群串行
│  │  ├─ engine.py               # RoomEngine：账本、coco 审视、实例循环、审批、任务板、计划、压缩、demo
│  │  └─ demo.py                 # 演示群脚本（登录态 401 修复）
│  ├─ server/
│  │  ├─ runtime.py              # 多群引擎 + WebSocket 广播 + REST 业务操作
│  │  └─ app.py                  # FastAPI：REST、/ws/groups/{id}、静态前端
│  └─ web/dist/                  # 前端构建产物（gitignored，由 FastAPI 托管）
├─ dist/vX.Y.Z/                  # 本地 exe 构建产物（gitignored，按版本文件夹归档，只放 exe）
├─ web/                          # React 19 + Vite 8 + TypeScript 5.9（模型选择器、模型配置页、计划卡、任务板）
├─ reference/deepseek-harness/    # 本地参考的 dsh 源码（仅本机 git exclude，不提交）
├─ tests/                        # pytest：配置/事件/存储/状态机/引擎/档案/LLM/服务端/CLI
├─ examples/roles/               # 示例岗位卡（架构师 / 开发者 / 评审）
├─ docs/
│  ├─ design.md                  # 当前对齐版规范（§1–§8）+ 实现状态与差异（§9）
│  └─ mockups/project-room.html  # 界面原型 v2（历史静态原型，实际界面以 web/ 为准）
└─ .github/workflows/
   ├─ ci.yml                     # Python（ruff + pytest）+ Web（build）CI
   └─ release.yml                # 推送 v* tag：测试 + 构建前端 + 打包/自检 exe + GitHub Release
~~~

## 开发与测试

~~~bash
uv sync
uv run ruff check .
uv run pytest
cd web && npm run build        # tsc --noEmit + vite build
cd web && npm run dev          # 本地开发：/api 与 /ws 代理到 127.0.0.1:8765

# 构建 Windows 桌面 exe（需额外安装 desktop 可选依赖）
uv sync --extra desktop
uv run python scripts/build_exe.py
~~~

## 已知未做（如实说明）

- 记忆检索目前是关键词搜索 + 按消息 id 回读，向量检索未做（原设计标注为「以后」）。
- 未引入 dsh 的 Cordis/TypeScript 插件框架、Electron 桌面壳、官方账号登录与图片多模态链路；保留 Python/FastAPI/pywebview。
- dsh 的官方模型列表后台自动刷新、跨进程配置热加载、会话 fork 与插件市场尚未移植。
- 报告导出、预算控制等其他打磨项尚未开始。
- 桌面 exe 目前仅 Windows x64，且未做代码签名（SmartScreen/杀毒软件可能提示）；macOS/Linux 桌面包未做。
- 岗位卡汇报关系当前固定为向 coco 汇报（组织导出里的 `relations` 为自描述字段）。

## 文档

- [docs/design.md](docs/design.md)：当前对齐版规范（§1–§8）与 v0.4.0 实现状态（§9）
- [docs/mockups/project-room.html](docs/mockups/project-room.html)：界面原型 v2（历史静态原型）

## License

MIT © 2026 ArnoNum1。见 [LICENSE](LICENSE)。
