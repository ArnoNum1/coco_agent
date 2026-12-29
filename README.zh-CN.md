<div align="center">

# CoCo_Agent

### 一个先用大白话跟你对齐、再派活的项目主管

**你用大白话说目标，它先看项目、出一张对齐卡，然后等你。只有你点了「按这个做」，它才去派工人干活，再把结果翻成大白话汇报给你。**

先对齐再动手 · 硬性审批闸门 · 大白话卡片 · 工人细节默认收起 · 独立 git worktree · 本地优先 · 自带模型供应商

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/ArnoNum1/coco_agent?color=b4492f)](https://github.com/ArnoNum1/coco_agent/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![Tests: 148](https://img.shields.io/badge/tests-146-success.svg)](#开发与测试)

</div>

![CoCo_Agent 对齐方案卡片](docs/assets/supervisor-align.png)

<p align="center"><sub>真实流程：主管先用大白话确认需求，再提交对齐卡。在老板点「按这个做」之前，不会创建工人，也不会改动任何文件。截图使用本地脚本模拟模型；界面文案目前为中文。</sub></p>

## 为什么做这个

在 Codex 这类编码 harness 里，有两句话经常要说：

- “先别开工，先和我对齐思路。”
- “用大白话汇报，别堆术语。”

CoCo_Agent 把这两个习惯直接做成产品本身。它不是又一个泛用的 agent 框架，而是给你**一个主管 agent**：它只用大白话跟你对齐，你点头之后才把真正干活的事派给身后的执行工人。

- **你（老板）**：提目标、在对齐卡上拍板、验收或打回结果。
- **主管**：只读看项目、问清关键问题、出对齐卡；你批准后才派工，并把工人的技术回报翻成大白话结果卡。
- **执行工人**：拿到清晰工单和已批准方案，在独立 git worktree 里读代码、改文件、跑测试；只向主管汇报技术细节，不直接找你。

审批闸门是做在代码里的，不只是提示词：任务处于对齐中或等你确认时，主管的工具列表里根本没有派工工具，引擎也会直接拒绝派工调用。只有你点「按这个做」，任务才会进入执行阶段。

## 它是怎么工作的

```mermaid
stateDiagram-v2
    [*] --> 对齐中
    对齐中 --> 等你确认: 主管提交对齐卡
    等你确认 --> 对齐中: 「再改改」反馈
    等你确认 --> 执行中: 老板点「按这个做」（硬闸门）
    执行中 --> 待验收: 工人完成 + 主管发结果卡
    待验收 --> 执行中: 「返工」反馈
    待验收 --> 已完成: 老板点「验收通过」
    已完成 --> [*]
```

每个任务只围绕两张卡片转：

| 卡片 | 你会看到 | 你能做什么 |
| --- | --- | --- |
| **对齐卡** | 我的理解 / 打算怎么做 / 风险与影响 / 需要你拍板 | 「按这个做」（批准）、「再改改」（写反馈重出方案）、「还有个问题」（直接在对话里问） |
| **结果卡** | 结论 / 做了什么 / 验证结果 / 剩余风险 / 下一步建议 | 「验收通过」、「返工」（带反馈打回）、「查看干活详情」（展开幕后过程） |

“说大白话”靠四层一起保证：主管提示词禁止贴代码/日志/术语；界面用固定字段卡片呈现；工人的技术回报先由主管翻译再进主对话；每个项目还有一份可编辑的**老板偏好**，固定注入主管和工人的提示词。

## 界面一览

| 大白话结果汇报 | 工人细节默认收起 |
| --- | --- |
| <img src="docs/assets/supervisor-result.png" alt="带验收和返工按钮的大白话结果卡" width="430" /> | <img src="docs/assets/supervisor-details.png" alt="包含工单、改动文件和步骤的干活详情弹窗" width="430" /> |
| 主管只汇报结论、做了什么、验证结果和剩余风险。 | 代码、改动文件、步骤和日志都收在可展开的详情里，你不问就不打扰。 |

<img src="docs/assets/supervisor-settings.png" alt="主管设置" width="860" />

<p align="center"><sub>设置：老板偏好（大白话规矩）、执行方式（默认方案批准后放手做，或每步动手都问）、主管/工人模型选择（带视觉能力标记和类似 Codex 的滑动动画思考强度滑块），以及模型配置入口（可一键返回设置页）。</sub></p>

## 能拿它做什么

### 先对齐，再让主管派活
- 硬性闸门：老板点「按这个做」之前，引擎不允许主管创建工人；对齐阶段直接调用派工也会被拒绝，并有测试覆盖。
- 对齐阶段主管只能只读看项目（`read`、`grep`、`git_diff`、`git_log`）和跟你说话，不能改文件、跑命令、派工人。
- 修订循环：点「再改改」会把旧对齐卡标记为作废、带上你的反馈，让主管重新提交对齐卡。
- 返工循环：在结果卡上点「返工」，反馈回到主管；它会直接再派工，或者先重新提交对齐卡。

### 大白话汇报，同时不丢技术过程
- 工人完成前必须调用 `report_work` 提交结构化回报（总结、验证、风险）；主管检查后通过 `submit_result_card` 生成给你的结果卡。
- 工单、改动文件、分支/worktree、工人自述和每一步工具记录都在「查看干活详情」里，不堆在主对话里。
- 老板偏好会持久保存且可编辑；默认规则已经要求先说结论、解释术语、不贴大段代码日志、一次只问一个需要拍板的问题。

### 很小很聚焦的团队模型
- 固定角色：一个主管、每个任务同一时间一个执行工人；没有组织架构图、岗位卡管理、共享任务板界面。
- 历史对话在左侧按 **工作空间 → 对话** 分组展示；每个对话的消息、卡片、工人执行记录和结果都保存在本地（`.coco/supervisor/state.json`）。
- **工作空间**：侧栏以可折叠分组展示所有工作空间及各自对话列表，点击任意对话即可定位到所属工作空间并打开。每个分组支持就地改名/删除（删除前会先停止该工作空间所有运行中的 agent，且只移出列表，不删除文件夹和 `.coco/` 数据）。新建工作空间使用本机文件夹选择器；同级目录中带 `.coco/workspace.yaml` 的复制文件夹会在启动/切回窗口/刷新时自动发现，并默认使用新文件夹名。模型服务商配置仍全局共用。
- 服务重启时，中断的工人会被标记为已停止，任务回到可审阅状态，并用大白话提示你。

### 执行方式与安全
- **方案批准后放手做（推荐）**：你批准方案后，工人直接改文件、跑测试。
- **每一步动手都问我**：工人每次 `write`、`edit`、`run_tests` 前都会暂停，弹一次性审批卡；被拒绝的操作不会执行。
- 在 git 仓库里，每个工人在独立 worktree/分支干活；没有改动的自动清理，有改动的保留并在干活详情里显示。
- 工人只有固定工具集（`read`、`grep`、`git_diff`、`git_log`、`write`、`edit`、`run_tests`、`report_work`），只能操作工作区内文件，没有任意 shell 工具。

### 模型与配置
- 三步式模型配置向导：内置供应商预设（DeepSeek、OpenAI、Anthropic、Gemini、Moonshot Kimi、智谱 GLM、MiniMax M Plan）与自定义供应商、四种协议、只写凭据本地存储、测试连接并获取模型（搜索 / 全部添加 / 手动添加）、逐模型配置视觉能力（模型列表和选择器里显示「视觉」标记）与思考强度档位、默认模型选择，以及一键返回设置页。重试策略和辅助模型保持默认值，不再堆在界面上。
- 主管和工人可以分别指定模型，也可以跟随全局默认；两者的模型与思考强度以两个标签显示在输入框上方（替代原来的右上角模型显示），点标签就能快速调整模型、查看视觉能力标记、拖动思考强度滑块，并保留模型配置入口。
- 前后端通信用 REST + WebSocket（`/api/supervisor/*`、`/ws/supervisor`）；状态保存在本地工作空间。

## 快速开始

### 从源码运行（新主管流程）

环境要求：Python 3.11+、[uv](https://docs.astral.sh/uv/)、Node.js 20+ / npm（首次构建前端需要）。

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco init ./my-project --name "My Project"
uv run coco start --workspace ./my-project --port 8765 --no-browser
# 打开 http://127.0.0.1:8765
```

然后：

1. 点左下角齿轮打开设置，再点 **打开模型配置**，添加服务商、API Key 和默认模型并保存（原有供应商预设、测试连接、模型探测和默认模型选择都在）。
2. 回到对话，用大白话告诉主管你要做什么（比如：“登录老掉线，帮我修一下，只修掉线，别动登录页”）。
3. 看 **对齐方案** 卡片：点 **按这个做** 让主管派工，或点 **再改改** 写反馈。
4. 收到 **结果汇报** 卡片后，点 **验收通过** 或 **返工**。

### 演示模式（不需要 API Key，只读预览）

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco start --demo --no-browser --port 8765
# 打开 http://127.0.0.1:8765
```

演示模式内置两个只读示例任务：一个展示待确认的对齐卡，一个展示大白话结果卡，可以点左侧切换查看界面。它不会调用模型，也不会写项目文件；配置模型后才能体验完整流程。

### Windows 桌面 exe

**v0.5.0** 已包含新的主管流程与艺术风格，可直接从 [v0.5.0 GitHub Release](https://github.com/ArnoNum1/coco_agent/releases/tag/v0.5.0) 下载 Windows x64 exe，也可以在本地从 `main` 打包：

```bash
uv sync --extra desktop
uv run python scripts/build_exe.py
# 输出：dist/vX.Y.Z/coco-agent-vX.Y.Z-windows-x64.exe
```

桌面 exe 仅支持 Windows x64 且未签名，Windows SmartScreen 或杀毒软件可能提示警告。双击后会打开独立 WebView2 窗口（不可用时回退 Edge 应用窗口或默认浏览器）；默认工作空间是 exe 所在目录。

## 项目状态与已知限制

- **当前版本**：v0.5.0 是采用 CoCo_Agent 展示品牌与新艺术风格的主管聚焦版；**最新 GitHub Release** [v0.5.0](https://github.com/ArnoNum1/coco_agent/releases/tag/v0.5.0) 已提供 Windows x64 桌面 exe。
- **有意做窄**：一个主管 + 每个任务一个执行工人；暂无并行多工人、多主管团队、岗位卡或共享任务板界面。v0.4 的旧群聊引擎/接口保留在后端用于兼容和旧测试，但默认 Web 界面只暴露主管流程。
- **工人工具固定**：读文件/写文件/改文件/搜索/看 git 改动与提交记录/跑测试/汇报。没有任意 shell 或网络工具；`run_tests` 在工作目录里运行 pytest。
- **界面语言**：Web 界面文案目前只有中文；本 README 提供中英双语。
- **单机本地优先**：没有托管的多人服务端，没有 macOS / Linux 桌面端，没有登录鉴权。
- **为兼容保留的名字**：虽然展示品牌是 CoCo_Agent，但 Python 包名 `coco-agent`、CLI 命令 `coco` 和发布产物文件名仍保留 `coco-agent` 标识。

## 开发与测试

```bash
uv sync
uv run ruff check .
uv run pytest

cd web && npm install && npm run build     # tsc --noEmit + vite build
cd web && npm run dev                      # 开发服务器，/api 和 /ws 代理到 127.0.0.1:8765
```

148 项 pytest 测试覆盖主管引擎与硬闸门（批准前派工被拒、工人完成前不能出结果卡、改方案/返工循环、每步审批拒绝/允许、重启恢复、工作空间树/打开对话/复制目录自动发现、文件夹选择/改名/删除与删除前停止 agent、接口与设置校验、思考强度透传）以及旧模块。发布构建会在 GitHub Actions 里跑测试、构建前端、打包并冒烟测试 exe。

## 文档

- [`docs/design.md`](docs/design.md) — 完整设计说明与实现状态（含主管聚焦版）。
- [`docs/assets/`](docs/assets) — 本 README 使用的截图。

## 许可证

MIT © 2026 ArnoNum1。详见 [LICENSE](LICENSE)。

---

[English](README.md) · [简体中文](README.zh-CN.md)
