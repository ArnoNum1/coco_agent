<div align="center">

# CoCo_Agent

### 像群聊一样协作的多智能体团队

**你只需要把目标丢进群里。主智能体 `coco` 会拆解任务、拉起不同岗位的队友、审阅它们的汇报、在危险操作前先征求你的同意，最后把结果交还给你。**

本地优先 · 人工审批兜底 · Markdown 岗位说明书 · 独立 git worktree 隔离 · 可回放事件日志 · 自带任意模型供应商

[English](README.md) · **简体中文**

[![CI](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/ArnoNum1/coco_agent?color=b85c38)](https://github.com/ArnoNum1/coco_agent/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![Tests: 137](https://img.shields.io/badge/tests-137-success.svg)](#开发与测试)

</div>

![CoCo_Agent 工作台](docs/assets/workbench.png)

<p align="center"><sub>真实的工作台界面：左侧是群聊，中间是岗位卡确认，右侧是带 Markdown 渲染的岗位职责文档。截图使用演示数据，界面文案目前为中文。</sub></p>

## CoCo_Agent 是什么？

`CoCo_Agent` 是一个面向软件开发的**本地多智能体工作台**，它把智能体协作组织成一场群聊，而不是藏在黑盒里的循环。

为你的项目建一个群：你是群主，**coco** 是主智能体，**岗位卡**是可复用的岗位说明书——架构师、开发、评审、安全审计，或者任何你自己定义的岗位。每张岗位卡都带有自己的模型、推理等级、工具、权限预设、并发上限，以及一份 Markdown 职责文档，写清楚这个岗位负责什么。

你发一条消息，coco 被唤醒、先读一遍群里的上下文，然后决定要做什么：直接回答你、更新计划和任务、拉起一个或多个岗位的临时**实例**，或者保持沉默。实例去干活，拿不准就问 coco，完成后把结果和产物发回群里。任务结束后实例被回收，岗位卡保留下来。

它不是又一个聊天框，而是一套给编程智能体团队用的小型操作系统：

- **对话就是控制面板。** 谁被唤醒了、任务派给了谁、每个实例查到了什么、哪一步需要你审批、最后交付了什么，都在群里看得见。
- **岗位是文件，不是提示词。** 每个岗位是一张 `.coco/roles/<id>.yaml` 岗位卡加一份 `.coco/roles/<id>.md` 职责文档，都可以由 coco 起草、由你确认。
- **并行有护栏。** 岗位级和群级并发上限、明确的审批机制、只读沙箱前置检查、独立的 git worktree，让一群智能体不会互相踩脚。
- **一切都在本地、全程可回放。** 工作空间状态、事件日志、产物和模型密钥都留在你的机器上；事件账本会记录模型请求、重试、工具调用、计划、审批、压缩和上下文快照。

## 界面一览

| 计划模式：动手前先审计划 | 共享任务板：依赖关系与写入范围提醒 |
| --- | --- |
| <img src="docs/assets/plan-mode.png" alt="群聊中的计划审批卡" width="430" /> | <img src="docs/assets/team-tasks.png" alt="群信息面板里的权限预设与共享任务板" width="430" /> |
| coco 先只读调研，再提交完整计划；你可以批准，也可以带着反馈打回。 | 任务可被认领、完成，受依赖阻塞，并在两个智能体改到重叠文件时给出提醒。 |

<img src="docs/assets/model-settings.png" alt="模型配置页" width="860" />

<p align="center"><sub>模型配置：默认模型、已配置的供应商（协议、脱敏的已保存密钥与探测到的模型），以及用于压缩和标题生成的辅助模型。</sub></p>

## 它是怎么工作的

```mermaid
flowchart LR
    You["你 · 群主"] -->|"目标 / 反馈"| Coco["coco · 主智能体"]
    Coco -->|"创建实例"| Dev["开发实例"]
    Coco -->|"创建实例"| Rev["评审实例"]
    Dev -->|"提问 / 汇报"| Coco
    Rev -->|"汇报 / 产物"| Coco
    Dev -.->|"危险工具 → 一次性审批"| You
    Coco -->|"计划 / 岗位卡确认"| You
    Coco -->|"回复 · 每次唤醒至多一条消息"| You
```

只有三种事件能唤醒 coco：**你发的消息**、**实例的最终汇报**、**实例的提问**。待办更新、工具步骤、审批、计划变更以及 coco 自己发的消息都只做记录，不会唤醒它。这样整个循环可预测，也不会出现智能体自说自话。

一次典型的使用流程长这样：

1. **为项目建群**，你可以自己添加岗位卡，也可以让 coco 提议新增或修改岗位。模型、权限预设、并发上限和 Markdown 职责文档都要你确认后才会保存。
2. **用大白话把目标发出去。** 如果想在改代码前先审计划，就打开**计划模式**（`/plan` 或顶栏开关）。
3. **coco 分派任务。** 如果工作空间是 git 仓库，实例会在各自的 git worktree 里并行工作，完成后带回 diff、笔记、测试结果等产物。
4. **控制权始终在你手里。** coco 提交计划由你审批；危险工具会等待一次性审批；只读沙箱会在询问前直接拒绝有副作用的操作。所有审批结果都是闭合的：`allowed-once`、`rejected`、`cancelled` 或 `unavailable`。
5. **审阅与回放。** 你可以追问、复用之前的 worktree 做评审、查看任务板，也可以用 `coco trace` 或回放工具查看只追加的事件日志。

## 核心概念

| 概念 | 实际含义 |
| --- | --- |
| **群（Group）** | 一个项目或一个团队房间，持有目标、岗位卡、消息、任务、产物和事件日志。 |
| **coco** | 主智能体和调度者。负责拆解目标、创建实例、回答实例提问、更新群简介和任务，并且**每次被唤醒至多发一条文字消息**。 |
| **岗位卡（Role card）** | 可复用的岗位模板：名称、简介、人设、指令、模型与推理等级、工具、权限预设、并发上限和 Markdown 职责文档（`.coco/roles/<id>.yaml` + `.md`）。 |
| **实例（Instance）** | 根据岗位卡为某个任务临时创建的工作者。有独立 worktree，可以随时问 coco，完成后提交汇报然后被回收。 |
| **计划模式（Plan mode）** | coco 只读调研后通过 `exit_plan_mode` 提交完整计划；你可以批准，也可以留在计划模式里带反馈打回。 |
| **共享任务板** | 持久化的任务 DAG：依赖关系、负责人、revision（CAS 比较并交换）、写入范围提示、重叠警告和墓碑标记。 |
| **审批与权限预设** | 权限预设把沙箱模式和审批策略打包在一起（`workspace-write` = 工作区可写 + 需审批；`danger-full-access` = 完全访问 + 不询问）。危险工具走闭合的审批结果；审计事件不会进入模型上下文。 |
| **事件日志** | 位于 `.coco/runs/<group>/events.jsonl` 的只追加 JSONL。记录用户与智能体消息、模型请求和重试、工具调用、计划、审批、任务板变更、压缩和上下文快照。 |

## 能拿它做什么

### 真正像房间一样的多智能体工作台
- 三栏本地 Web 界面：左侧群列表，中间群聊，右侧运行详情 / 群信息。
- 群顶栏显示正在工作的岗位实例，点进去能看它的执行步骤、个人待办和 worktree。
- 群聊内嵌卡片：**审批请求**、**计划确认**、**新建或修改的岗位卡**。
- 群信息里包含群公告、状态简介、可搜索的 coco 模型选择器、推理等级、权限预设、岗位名录、群待办、共享任务板和群文件。
- 输入框自带模型选择器和计划模式开关；窄屏下自动堆叠为单栏。

### 岗位卡像真实文档一样编写和审阅
- 让 coco 起草新岗位或修改已有岗位；确认卡片里可以修改名称、权限预设、模型、并发上限、推理等级和 Markdown 职责文档，改完再批准。
- coco 可以从注入的可用模型列表里为岗位挑选模型；后端会校验该模型已启用或是 `default`。
- 每个岗位的 Markdown 职责文档会渲染在岗位主页上，也会写进该岗位所有实例的系统提示词。
- `coco export-org` / `coco import-org` 可以在不同工作空间之间迁移岗位设置、Markdown 职责和汇报关系。

### 用独立 worktree 支撑并行工作
- 工作空间是 git 仓库时，每个实例都会拥有 `.coco/worktrees/<group>/<instance>` 下的独立 worktree，分支名为 `coco/<role>-<instance>`。
- 有改动的实例完成后会保留 worktree，方便你或评审实例查看和合并；干净的 worktree 会自动清理。
- 评审或后续实例可以用 `spawn_instance` 的 `worktree` 参数复用已有的 worktree。

### 面向真实接口的模型配置
- **供应商预设**：DeepSeek、OpenAI、Anthropic、Gemini、Moonshot Kimi、智谱 GLM，也可以自定义供应商。供应商 ID 永久不变，一个供应商只用一种协议。
- **四种线协议**：OpenAI Chat Completions、OpenAI Responses、Anthropic Messages 和 Gemini API。
- **只写不读的凭据**：真实密钥保存在 `$COCO_HOME/.credentials.yaml`，`models.yaml` 里只存 `DEEPSEEK_API_KEY` 这类凭据引用。解析顺序是：已保存密钥 → 进程环境变量 → 项目 `.env` → 主目录 `.env`。界面只显示脱敏预览，支持替换和清除；清除后会回退到环境凭据。
- **模型探测**：用当前表单里的值直接探测接口，不需要先保存。支持 `data` 数组、`models` 映射和 Gemini 的列表格式，并读取上下文窗口、最大输出和模态等元数据。可以在可搜索的复选列表里勾选模型，也可以用**全部添加 (N)**（自定义模型的默认上下文为 128000，已有元数据优先，已存在的模型跳过）。
- **逐模型元数据**：输入模态（文本 / 图片）、映射到 API 取值的推理等级、排序、启用开关；供应商级重试策略（常规 / 始终重试、重试次数、错误码、退避、抖动、`Retry-After`）。
- **可搜索分组模型选择器**：输入框、群信息和岗位编辑共用一套；已保存但当前不可用的模型会给出警告，而不是悄悄切到别的模型。声明了推理等级的模型可以单独选择等级。
- **辅助模型**：压缩和标题生成可以自动选一个轻量模型、跟随主模型，或固定到某个供应商 / 模型并单独设置推理等级。
- **配置安全**：模型配置带 revision，过期的写入会被 HTTP 409 拒绝。密钥永远不会回传给浏览器，`secrets.yaml` 只作为旧版兼容镜像保留。

### 工具、审批与循环保护
- coco 拥有管理工具（`send_message`、`spawn_instance`、`stop_instance`、`interrupt_agent`、`propose_role_card`、`update_group_state`、`update_group_todo`、`exit_plan_mode`、`team_task_*`）和只读工具；它自己不改代码。
- 实例拥有 `ask_coco`、`post_report`、`todo_write`、`update_task`、`send_message`、`wait_agent`、`list_agents`、`team_task_*`、共享只读工具，以及岗位卡允许的工作区工具（`read`、`grep`、`git_diff`、`git_log`、`write`、`edit`、`run_tests`）。
- 每次工具调用都会经过一条流水线：`tool.call` 记录 → 执行前检查（只读沙箱、审批）→ 单调保护 → 带工具声明超时的执行 → 执行后处理（包括重复调用提醒）→ `tool.result`。
- 同样的调用以同样的参数重复 3 / 5 / 8 次时，会注入一条循环提醒。实例的个人待办太久没更新时，会按配置的间隔注入待办提醒。
- 审批请求与结果是成对的审计事件，不会唤醒 coco，也不会进入模型对话记录。

### 团队任务与智能体协作
- `team_task_create/list/get/update` 提供共享任务板：依赖关系（`blocked_by` DAG）、负责人、revision CAS、写入范围提示、重叠警告、墓碑标记，最多 256 个任务。
- 只有 coco 能分派或重新分派任务；实例可以认领、完成、释放和重新打开自己的任务。
- 实例之间可以互相发消息并等待回复，coco 可以中断实例。群设置里可以开关共享任务板。

### 记忆、计划模式与可观测性
- coco 的群内热上下文会在模型 `context_window` 的 75% 左右自动压缩：`compaction.start → compaction.summary → compaction.end` 事件会带上锁、被遮蔽的消息序号、摘要分块和 token 估算。原始消息仍留在账本里，可以继续检索。
- 工具输出过大时按确定性规则裁剪（头部 + 标记 + 尾部）并写入 `compaction.prune` 事件；`/compact` 可以手动触发压缩。
- 每次模型请求都会被记录（`llm.request` 包含实际发送的消息、供应商、协议、模型、上下文窗口、推理等级），尝试和重试也一并记录。失败的尝试和重试不会进入模型历史；`core/replay.py` 可以重建模型当时看到的内容。
- 运行上下文由多个带哈希的分段组成（群信息、简介、模型、岗位、实例、worktree、摘要、权限与计划、任务板）；只有内容发生变化时才会写入 `context.snapshot` 事件。
- 取消或停止不会破坏账本一致性，未完成的审批会被结算为已取消。
- `coco trace` 打印事件时间线；`coco run` 可以无界面地跑一个目标并打印最终的群内容。

### 在桌面上运行
- Windows x64 单文件 exe（`coco-agent-vX.Y.Z-windows-x64.exe`，约 20 MB，不需要 Python、Node 或 uv），双击即可打开独立的 WebView2 窗口。
- 默认工作空间是 exe 所在目录，首次运行会在那里初始化 `.coco/`。单实例运行：再次启动会复用正在运行的服务，关闭最后一个窗口时服务停止。
- 没有 WebView2 时会退回 Edge 应用窗口或默认浏览器；日志写在 `.coco/desktop.log`。

## 快速开始

### 方式 A：Windows 桌面 exe（最省事）

1. 从 [GitHub Releases](https://github.com/ArnoNum1/coco_agent/releases/latest) 下载最新的 `coco-agent-vX.Y.Z-windows-x64.exe`。
2. 把它放进任意项目目录（或一个空目录），双击运行。可以改名为 `coco-agent.exe`。
3. 首次启动会在 exe 旁边创建 `.coco/` 工作空间，并打开工作台窗口。
4. 点击左下角齿轮（**设置 · 模型配置**），添加供应商、选好默认模型，就可以在群里发目标了。

> exe 目前没有代码签名，Windows SmartScreen 或杀毒软件可能会提示警告。当前只提供 Windows x64 构建。

### 方式 B：演示模式（不需要 API Key，也不需要工作空间）

需要先安装 [uv](https://docs.astral.sh/uv/)，首次构建前端还需要 Node.js 20+ / npm：

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco start --demo --no-browser --port 8765
# 打开 http://127.0.0.1:8765
```

演示模式会打开一个现成的“401 登录修复”群，里面有三个岗位卡、审批卡、待确认的岗位卡、一份计划和若干产物。模型配置只写到该进程的临时目录，不会碰你真实的 `~/.coco`。

### 方式 C：用在自己的项目上

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco init ./my-project --name "My Project"
uv run coco start --workspace ./my-project
```

然后在界面里：

1. 点击左下角齿轮图标，打开**模型配置**。
2. 选择内置供应商预设（DeepSeek / OpenAI / Anthropic / Gemini / Moonshot / 智谱），或自定义供应商：协议、Base URL、API Key 或环境变量凭据引用。
3. 点击**测试连接**，搜索或勾选探测到的模型，也可以点**一键添加全部**，然后点**保存服务商**并选择默认模型。
4. 按需配置重试策略，以及用于压缩 / 标题生成的辅助模型。
5. 回到群里告诉 coco 你想做什么。想先审计划的话，可以先输入 `/plan`。

环境要求：Python 3.11+、[uv](https://docs.astral.sh/uv/)、Node.js 20+ / npm（源码构建需要）。桌面 exe 需要 Windows 10/11 x64，并安装 WebView2（或已安装 Edge）。

## 命令行

| 命令 | 作用 |
| --- | --- |
| `coco init [PATH] [--name NAME] [--force]` | 创建一个 `.coco/` 工作空间（默认群里有你 + coco）。 |
| `coco start [--workspace PATH] [--port N] [--host H] [--demo] [--no-browser]` | 启动本地 REST + WebSocket 服务和构建好的 React 界面。 |
| `coco run "<goal>" [--workspace PATH] [--group ID] [--timeout SEC]` | 无界面地让引擎执行一个真实目标，并打印群内容。 |
| `coco trace <group> [--workspace PATH] [--limit N]` | 打印某个群的只追加事件时间线。 |
| `coco export-org <out.yaml> [--workspace PATH]` | 导出岗位卡、Markdown 职责和汇报关系。 |
| `coco import-org <org.yaml> [--workspace PATH]` | 把岗位卡导入到另一个工作空间（群、记忆和运行记录不受影响）。 |

## 数据与配置

```text
<project>/.coco/                      # 运行时工作空间（已被 git 忽略）
├─ workspace.yaml                     # 工作空间名称和版本
├─ roles/<role>.yaml                  # 岗位卡模板
├─ roles/<role>.md                    # Markdown 职责文档（coco 起草 / 可编辑）
├─ groups/<group>.yaml                # 群设置：目标、岗位列表、上限、权限预设……
├─ runs/<group>/events.jsonl          # 只追加事件账本（trace / replay）
├─ memory/<group>/coco_memory.json    # 兼容缓存；以 compaction.summary 事件为准
└─ worktrees/<group>/<instance>/      # 每个实例独立的 git worktree（仅 git 仓库）

$COCO_HOME 或 ~/.coco/                # 全局模型配置（不会随工作空间或组织配置迁移）
├─ models.yaml                        # 供应商、协议、凭据引用、重试策略、模型、辅助模型
├─ .credentials.yaml                  # 只写不读的凭据存储（带版本引用，支持热重载）
└─ secrets.yaml                       # 仅作旧版兼容镜像
```

`.coco/` 和 `$COCO_HOME` 下的一切都不应该提交到 git。模型 API Key 永远不会进入岗位卡、事件日志或浏览器的明文视图。

## 技术实现

- **后端**：Python 3.11+，FastAPI + WebSocket，Pydantic v2，只追加 JSONL 事件账本，`httpx` 发送模型请求。
- **前端**：React 19 + Vite 8 + TypeScript 5.9，构建产物输出到 `src/coco/web/dist`，由 FastAPI 托管。
- **桌面端**：PyInstaller 单文件 exe + pywebview（WebView2），`desktop` 为可选依赖。
- **引擎**：`RoomEngine` 驱动事件投影、coco 判断、岗位实例、审批、任务板、计划模式、压缩和运行上下文快照。完整设计与实现说明见 [`docs/design.md`](docs/design.md)。
- **质量保障**：137 项 pytest 测试、ruff 检查、TypeScript 类型检查与生产构建、无头浏览器端到端检查（旧版 32 项 + 新版 21 项 + 真实工作空间 6 项），以及 CI 和发布流程中的冻结 exe 冒烟测试。
- **设计借鉴**：模型配置、凭据引用、协议适配、重试策略、工具流水线、共享任务板、压缩事件和计划模式参考了 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)（dsh）。`CoCo_Agent` 是独立的 Python / FastAPI / React / pywebview 实现，不使用 Cordis、TypeScript 或 Electron。

## 项目状态与已知限制

- **状态**：v0.4.1 已经可以用于真实的本地项目。桌面端现在统一使用 **CoCo_Agent** 展示品牌（包名、`coco` 命令和 exe 文件名仍保留 `coco-agent` 标识）。发布版 exe 仅支持 Windows x64，且没有代码签名。
- **界面语言**：Web 界面文案目前只有中文；本 README 提供中英双语。英文界面尚未完成。
- **尚未实现**：向量检索（关键词检索 + 按 id 读取可用）、报告导出 / 预算控制、官方模型列表的后台自动刷新、跨进程配置热重载、会话 fork、图片多模态流水线，以及权限预设 / 只读前置检查之外的完整沙箱后端。
- **岗位汇报关系**：目前所有岗位都向 coco 汇报，还不支持配置多级汇报层级。
- **单机优先**：按设计就是本地优先；本仓库不包含托管的多租户服务端，也没有 macOS / Linux 桌面应用。

## 开发与测试

```bash
uv sync
uv run ruff check .
uv run pytest

cd web && npm install && npm run build     # tsc --noEmit + vite build
cd web && npm run dev                      # 开发服务器，/api 和 /ws 代理到 127.0.0.1:8765

# 本地构建 Windows 桌面 exe
uv sync --extra desktop
uv run python scripts/build_exe.py
# 输出：dist/vX.Y.Z/coco-agent-vX.Y.Z-windows-x64.exe
```

发布流程：更新 `pyproject.toml`、`src/coco/__init__.py` 和 `web/package.json` 里的版本号，提交后推送形如 `v0.4.1` 的 tag。GitHub Actions 的 `Release` 工作流会运行测试、构建前端、打包并冒烟测试 exe，然后把它附加到 GitHub Release。二进制文件不会提交到仓库。

## 文档

- [`docs/design.md`](docs/design.md) — 完整设计规范与实现状态 / 差异说明。
- [`docs/assets/`](docs/assets) — 本 README 使用的截图。
- [`examples/roles/`](examples/roles) — 示例岗位卡。
- [GitHub Releases](https://github.com/ArnoNum1/coco_agent/releases) — Windows exe 下载与发布说明。

## 许可证

MIT © 2026 ArnoNum1。详见 [LICENSE](LICENSE)。

---

[English](README.md) · [简体中文](README.zh-CN.md)
