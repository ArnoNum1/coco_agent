# CoCo_Agent

<div align="center">

### 一个用大白话像公司高管一样汇报、老板同意才派活的项目主管

**你用大白话说目标。CoCo 像正常 agent 一样跟你聊天、只读看项目、只把需要你拍板的事给你；你同意开工后，它才让 worker 动手，完成后用大白话向你汇报。**

纯聊天交互 · 提示词约束 · 高管式大白话 · 可见 SVG 动画 · 并行 worker · worker 细节默认收起 · 独立 git worktree · 本地优先 · 自带模型供应商

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/ArnoNum1/coco_agent?color=b4492f)](https://github.com/ArnoNum1/coco_agent/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![Tests: 160](https://img.shields.io/badge/tests-160-success.svg)](#开发与测试)

</div>

![CoCo_Agent 纯聊天与 SVG 动画](docs/assets/supervisor-chat.png)

<p align="center"><sub>真实流程：CoCo 直接自然聊天，需要时输出内联 SVG 动画。老板同意开工后它才派工，worker 完成后直接自然语言汇报；界面文案目前为中文。</sub></p>

## 为什么做这个

在 Codex 这类编码 harness 里，有两句话经常要说：

- “先别开工，先和我对齐思路。”
- “用大白话汇报，别堆术语。”

CoCo_Agent 把这两个习惯做成产品本身：给你**一个主管 agent**，它正常聊天、只读看项目，像公司高管一样只把需要你拍板的事讲清楚；你同意开工后才让 worker 动手。

- **你（老板）**：提目标、在对话里拍板，随时停止 worker 或查看干活详情。
- **主管 CoCo**：用大白话汇报、只给需要拍板的事；需要了解项目时只读查看；老板同意后可以同时安排多个 worker 并行干活（同角色也可以多实例，用 `@名字` 区分）；worker 的回报由它合并后自然转述。
- **worker**：幕后执行者，每个实例拿到工单和角色设定后在自己的 git worktree 里并行干活，用结构化 `report_work` 只向 CoCo 汇报。

“老板同意才开工”是**提示词约束**，不是 harness 硬闸门：引擎始终提供 `dispatch_worker`，只按角色卡设置并行度上限（默认 2，可在成员详情或通过 CoCo 调整）。旧版本留下的对齐卡/结果卡会在加载时自动转成历史消息，界面不再有卡片式问答窗口。

## 它是怎么工作的

```mermaid
flowchart LR
    Boss[老板] <--> CoCo[CoCo]
    CoCo -->|"老板同意后 dispatch_worker(name)"| W1["@python开发1（Python 开发者）"]
    CoCo -->|"同时派工"| W2["@python开发2（Python 开发者）"]
    W1 -->|"report_work 内部回报"| CoCo
    W2 -->|"report_work 内部回报"| CoCo
    CoCo -->|"合并后大白话汇报"| Boss
```

- worker 实例可并行运行（不同角色、同一角色多实例都可以），每个角色卡有并行度上限（默认 2，最高 8）。
- 对话状态显示「对话中 / 干活中 / 已完成」，多个 worker 时显示「2 个干活中 / 2 个 worker 干活中」；回复、方案、提醒都是普通聊天气泡。
- 每个运行中的 worker 都有自己的进度卡（`@名字`、角色、第几步、查看详情、停下）；完成后各自收起为「查看 @名字 干活详情」入口。
- 旧对齐卡/结果卡转成 `**对齐方案**` / `**结果汇报**` 历史消息，原始数据不丢。

## 界面一览

| 纯聊天 + SVG 动画 | worker 自然汇报 |
| --- | --- |
| <img src="docs/assets/supervisor-chat.png" alt="纯聊天与内联 SVG 动画" width="430" /> | <img src="docs/assets/supervisor-worker-report.png" alt="worker 完成后 CoCo 自然汇报与干活详情入口" width="430" /> |
| 成员列表只显示名字和简介，点开查看设定提示词。 | worker 完成后不弹结果卡，直接自然语言汇报。 |

<img src="docs/assets/supervisor-member-detail.png" alt="成员设定提示词与并行度上限" width="430" /> <img src="docs/assets/supervisor-details.png" alt="worker 干活详情" width="430" />

![同一角色的两个 worker 并行运行](docs/assets/supervisor-parallel-workers.png)

## 能拿它做什么

### 纯聊天与高管式汇报
- CoCo 用普通消息直接回复，不需要为了汇报调用任何工具（已移除 `submit_alignment_card` / `submit_result_card` 与卡片状态机）。
- 提示词只给核心概念：像公司高管一样用大白话汇报、只给老板需要拍板的事、老板同意后才让 worker 开工、worker 是幕后执行者；不规定回答模板或固定话术。老板偏好默认留空，仅在自定义时注入。
- 支持安全的内联 SVG 动画：清洗后渲染 `<svg>`（允许 SMIL `animate` / `animateTransform` 等；移除 `script`、事件属性、外链与危险 URL），解析失败退回纯文本。
- 同一角色可以开多个 worker 实例（如 `@python开发1`、`@python开发2`），不同角色也可以并行；CoCo 可指定名字，不传时按角色自动编号。
- 多个 worker 完成时，内部回报先入队并在同一个 CoCo 回合里合并处理，由 CoCo 直接自然语言汇报，避免刷屏。
- 默认思维链：思考时显示计时、流式 reasoning 与步骤，结束后折叠为「思考过程」。

### 提示词约束而不是硬闸门
- `dispatch_worker` 始终可用，只按角色卡的并行度上限限制并发（默认 2，范围 1-8），并校验工单、角色和实例重名；等老板同意再派工由提示词约束。
- 执行方式：**放手做**（默认）或**每一步动手都问我**（worker 的 `write/edit/run_tests` 前弹一次性允许/拒绝卡）。
- 每个对话支持内联重命名、归档（消息/卡片历史保留在 `state.json` 但隐藏）和确认删除；归档或删除当前对话后自动切到最近一个未归档对话。
- 服务重启时中断的 worker 标记停止，任务回到「对话中」，不注入固定主管话术。

### 很小很聚焦的团队模型
- 一个主管 + 多个并行 worker 实例；没有组织架构图、岗位卡管理或共享任务板界面。
- 角色卡 = 岗位定义，worker = 岗位实例；同一角色可同时跑多个不同名字的实例，各角色卡有独立并行度上限。
- 角色在对话里创建后立即出现在右侧「成员」面板（只显示头像、名字和简介；CoCo 只显示名字）；有活跃实例时显示「使用中 · N」。点成员打开资料查看/修改并行度上限与设定提示词（CoCo 系统提示词与老板偏好、自定义角色 instructions）。
- 侧栏按 **工作空间 → 对话** 分组；工作空间支持添加/改名/删除/扫描，对话支持改名/归档/删除。
- 模型配置全局共用；演示模式内置两个只读纯聊天对话。

### 模型、语音与配置
- 三步式模型配置向导：内置供应商预设（DeepSeek、OpenAI、Anthropic、Gemini、Moonshot Kimi、智谱 GLM、MiniMax M Plan）与自定义供应商、四种协议、只写凭据本地存储、测试连接与模型发现、逐模型视觉能力与思考强度档位、默认模型。
- 主管和 worker 的模型与思考强度以两个胶囊显示在输入栏底部工具栏，点开快速调整并保留模型配置入口。
- 语音输入：麦克风录音后调用 `POST /api/speech/transcribe` 回填草稿；可在「模型配置 → 语音识别模型」选择已有服务商并填写语音模型名（如 `whisper-1`），留空即关闭。
- 极简输入栏：执行方式快捷切换、模型胶囊、单一麦克风语音键和发送键（空草稿或录音中禁用）。
- 前后端通信用 REST + WebSocket（`/api/supervisor/*`、`/ws/supervisor`）；快照包含 `supervisor_prompt`、角色与工作空间对话摘要。

## 快速开始

### 从源码运行

环境要求：Python 3.11+、[uv](https://docs.astral.sh/uv/)、Node.js 20+ / npm（首次构建前端需要）。

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco init ./my-project --name "My Project"
uv run coco start --workspace ./my-project --port 8765 --no-browser
# 打开 http://127.0.0.1:8765
```

然后：

1. 点左下角齿轮打开设置，再点 **打开模型配置**，添加服务商、API Key 和默认模型并保存。可在同一页的「语音识别模型」里选择服务商并填写语音模型名，开启语音输入。
2. 回到对话，用大白话告诉 CoCo 你要做什么（比如：“登录老掉线，帮我修一下，只修掉线，别动登录页”）。CoCo 会直接回复、需要你拍板时直接问；你同意后它才让 worker 开工。
3. worker 干活时可在进度卡点「停下」，完成后点「查看 worker 干活详情」查看步骤、改动文件和汇报。

### 演示模式（不需要 API Key，只读预览）
```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco start --demo --no-browser --port 8765
```
演示模式内置两个只读纯聊天对话（一个普通对话，一个带完成的 worker 记录），不调用模型、不写项目文件。

### Windows 桌面 exe
```bash
uv sync --extra desktop
uv run python scripts/build_exe.py
# 输出：dist/vX.Y.Z/coco-agent-vX.Y.Z-windows-x64.exe
```
桌面 exe 仅支持 Windows x64 且未签名；默认工作空间是 exe 所在目录，使用 WebView2 窗口（回退 Edge 应用窗口或默认浏览器）。

## 项目状态与已知限制

- **当前版本**：v0.6.0；**最新 GitHub Release** [v0.6.0](https://github.com/ArnoNum1/coco_agent/releases/tag/v0.6.0)。
- **纯提示词约束**：等老板同意再开工依赖提示词，模型偶尔可能理解错；harness 不再强制批准闸门，也没有对齐卡/结果卡工具与界面。旧卡片加载时自动转历史消息。
- **黑窗口处理**：Windows 下的 git/pytest 子进程统一加 `CREATE_NO_WINDOW`；桌面 exe 内 `run_tests` 通过 `COCO_PYTHON`、`python`/`python3` 或 `py -3` 找真实 Python，找不到时返回明确提示。
- **并行 worker**：同一角色可同时开多个实例，受角色并行度上限约束（默认 2，最高 8）；每个 worker 独立 worktree/分支，不会自动合并同一文件的并发改动，需要 CoCo 在汇报里说明或人工合并。
- **有意做窄**：无多主管团队；worker 工具固定（读/写/改/搜索/git 查看/跑测试/汇报），没有任意 shell 或网络工具。
- **单机本地优先**：无托管多人服务端、无 macOS/Linux 桌面端、无登录鉴权；界面文案目前只有中文。
- **兼容保留**：包名 `coco-agent`、CLI 命令 `coco` 与产物文件名保留；v0.4 旧群聊引擎/接口仍在后端兼容旧测试。

## 开发与测试

```bash
uv sync
uv run ruff check .
uv run pytest

cd web && npm install && npm run build     # tsc --noEmit + vite build
cd web && npm run dev                      # 开发服务器，/api 和 /ws 代理到 127.0.0.1:8765
```

160 项 pytest 测试覆盖：纯聊天自然回复与无硬闸门派工、worker 自然汇报、同角色多 worker 并行与合并回报、角色并行度上限/自动命名/重名校验/按实例停止、ask_each 拒绝/允许、旧卡片迁移历史消息并落盘、对话改名/归档/删除、成员提示词暴露、角色创建/按角色派工、思考链与工具步骤、工作空间树/复制目录/改名/删除、重启恢复、设置与思考强度校验、流式 reasoning/工具调用增量、语音配置与转写、Windows 隐藏子进程与 frozen 下 pytest 解释器解析，以及旧模块。

## 文档

- [`docs/design.md`](docs/design.md) — 完整设计说明与实现状态。
- [`docs/assets/`](docs/assets) — README 使用的截图。

## 许可证

MIT © 2026 ArnoNum1。详见 [LICENSE](LICENSE)。

---

[English](README.md) · [简体中文](README.zh-CN.md)
