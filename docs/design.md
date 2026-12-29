# CoCo_Agent 设计摘要（当前对齐版）

> 状态：与最近一轮方案对齐同步。`docs/mockups/project-room.html` 是 v2 原型（coco 中枢版），尚未完全反映本文的岗位卡、群内工作中、模型配置页与记忆模块。
> 实现状态：§1–§8 为对齐规范（未改写）；v0.2.0 的落地情况、与原文的差异和尚未做的部分见文末 §9。

## 1. 定位

一个像电脑版微信的**多 Agent 协作工作台**：本地 Web UI 为主，`coco run` 无头 CLI 复用同一内核；没有预设团队、角色或流程，唯一的默认是**每个群有一个主管 coco**。

## 2. 核心概念

| 概念 | 说明 |
|---|---|
| 工作空间（项目空间） | 一个项目容器：一套岗位卡（组织架构）+ 多个群 + 记忆/记录。组织架构可复制到另一个空间（只带设定和关系，不带记忆、todo、聊天、运行记录、产物、群）。 |
| 群 | 一个长期团队：常驻成员 = 你（群主）+ coco + **岗位卡**。群有自己的公告/目标、群待办、群文件、冻结档案。 |
| 岗位卡 RoleCard | 抽象岗位模板（开发者、评审、架构师、安全审计…），不绑人名，长期留在群里当成员：岗位名、简介、persona、instructions、模型、领域工具、权限模式（approval / full）、并发上限 `max_concurrent`。 |
| 工作实例 AgentInstance | coco 按任务从岗位卡唤起的临时实例（如 开发者 A、开发者 B），受并发上限约束；有自己的任务、上下文、todo_list、运行详情、最终汇报；干完回收归档，岗位卡继续留在群里。 |
| coco | 每群默认主管：只有基础读写 + 管理工具；上下文是群聊上下文（你的消息、它的分派/回复、Agent 的汇报/提问）；只在三类群状态变化时被叫醒。 |
| 冷冻档案 | 群内可见内容的全量原文 + 索引 + 分段摘要；coco 压缩上下文时把旧段原文冻结进档案，永不改写。 |

## 3. 运行流程与触发

- 你的每条消息都先到 coco；`@岗位名` = 强指令唤起该岗位实例，`@实例` = 转给它，`@coco` = 自己处理。
- **coco 只认三类触发**（核心代码见 `src/coco/core/events.py`）：`user.message`、`agent.report`、`agent.question`。审批结果、任务/todo 变化、文件/成员变动、Agent 内部步骤、coco 自己的消息都不触发。
- 同群串行：coco 正在审视时新变化排队；短时间多条变化合并成一次；coco 可以选择沉默、回你、唤起实例、更新群待办/状态、@你 请示。
- 实例拿不准先问 coco（群里纯文本 @coco，不用选项卡）；coco 定不了再上报你；你的答复优先级最高。
- 实例最终汇报发到群里（全员可见）；除 coco 外没有其他 Agent 会被叫醒。

## 4. 权限与审批

- 群消息全员可见；只有 coco 能唤起实例。
- 非 coco 岗位卡的权限模式：`approval`（只读直接放行；写文件、跑命令、联网等先弹审批给你）或 `full`（工具直接使用，不逐次问）；coco 不经手权限审批。
- 新建/修改岗位卡时，权限模式、模型等关键项由 coco 先问你确认；切换到「完全权限」只有你本人可以。
- 审批卡出现在群里，只有你能批/拒；结果直接给发起实例，不叫醒 coco。
- 个人 todo_list：仅本人 + 直接上级（coco）+ 前端你可见；`todo_write` 更新不唤醒任何人。群待办/群文件全员可读、不唤醒。

## 5. 上下文与记忆

- **coco 管群聊上下文**：像传统 harness 一样在上下文快满（默认约 75%，按模型 context_window 计算）时压缩。压缩时：旧段 → 摘要（留在上下文，带消息 id/时间范围）；原始消息全部写入冷冻档案并建索引（关键词 + 过滤；向量检索以后）。压缩只换视图，不丢、不改原文。
- **出生包**：coco 唤起的实例开局只拿 岗位卡 + 任务 brief + 群状态简报（+ 可查历史的工具提示），不灌聊天记录；想要细节自己 `search_history` / `read_history`。
- **实例运行中**：上下文快满就直接压成工作笔记，不建冻结档案；回收时上下文丢弃，只留最终汇报。
- 群状态简报（目标、已定决定、当前任务、未决问题、产物链接，约几百字到 1k tokens）由 coco 维护，出生包从这里取。
- 可见范围：冷冻档案只收群内可见内容；私有 todo、私有记忆、原始工具日志不进公共档案。

## 6. 工具与模型配置

- **coco**：读群状态/档案/群待办/岗位卡/成员；写群消息、唤起/停止实例、创建/修改岗位卡、维护群待办、更新群状态简报、向你请示。不碰业务工具。
- **实例**：协作工具（`ask_coco`、`post_report`、`todo_write`、`search_history`、`read_history`、`read_group_state`、`read_tasks`、`update_task`、看岗位卡目录）+ 岗位卡里的领域工具；权限模式只拦有副作用的领域工具。
- **模型配置页**（正式功能）：独立设置页；服务商首版支持 OpenAI 兼容（Base URL、API Key、测试连接）；模型记录上下文窗口大小、最大输出、启用开关；默认模型全局，coco / 岗位卡可覆盖；Key 只存后端、界面掩码，不进设定卡、不给 Agent、日志脱敏、不随组织复制。

## 7. 界面（目标形态）

- 电脑版微信式三栏：左 = 群列表（不再有全局「运行中」）；中 = 群聊（你的话、coco 分派/回复、实例最终汇报、纯文本 @coco 提问、审批卡）+ 群公告条 + 输入框；右 = 运行详情 / 群信息（公告、岗位卡名册、群待办、群文件）。
- 正在工作的实例挂在**群头部**（小标签 + 转圈），点实例看运行详情与 todo；点岗位卡看设定卡与历史实例。
- 岗位卡与模型配置放在设置/工作空间页面；输入框发消息由 coco 接。

## 8. 技术架构与开发阶段

- 后端：Python 3.11+、FastAPI + WebSocket、Pydantic 配置 schema、事件流水账（追加写 + 索引）。
- 前端：React + Vite + TypeScript，构建产物输出到 `src/coco/web/dist`。
- 数据（运行时工作空间）：`.coco/` 下 `workspace.yaml`、`models.yaml`、`roles/`、`groups/`、`runs/`、`memory/`（已加入 .gitignore，不提交）。
- M0：仓库骨架、配置与事件模型、CLI、CI（本次完成）。
- M1：`coco start --demo` 事件演示版 + 群聊 UI + 岗位卡/实例 + 群内工作中 + 模型配置页骨架。
- M2：真实引擎（模型配置页 + provider、事件驱动 coco、岗位卡并发实例、权限模式、工具/worktree、todo 与汇报、`coco run`）。
- M3：回放/报告、错误恢复、预算、文档、打包。

## 9. 当前实现状态与差异说明（v0.4.1）

> 本节只追加实现状态，不改写上面的规范；§1–§8 仍是对齐要求，原文标为「以后 / M3」的部分继续作为后续项。

### 9.1 已按上文落地的能力

- **§3 三类触发与流程**：`core/events.py` 的 `COCO_TRIGGER_EVENTS` 仅含 `user.message / agent.report / agent.question`；`core/triggers.py` 同群串行 + 防抖合并；`@岗位名 / @实例 / @coco` 规则写入 coco 提示词（`core/prompts.py`）并有测试（`tests/test_prompts.py`）。
- **§4 权限与审批**：岗位卡 `approval / full`；审批卡只有群主能批/拒且不叫醒 coco；新建与修改岗位卡都通过 `propose_role_card` 发确认卡由用户最终确认（修改时以现有设定为底，只覆盖给出的字段；确认后才生效，切到完全权限必须用户确认）；个人 todo 仅本人 / coco（上下文中可见）/ 前端群主可见；群待办与群文件全员可读（`read_group_state / read_tasks / list_artifacts / read_artifact`），`update_group_todo / update_task` 发 `task.updated`，不触发 coco；`todo_write` 同理。
- **§5 上下文与记忆**：按模型 `context_window` 约 75% 压缩；摘要块带消息序号范围（`from_seq–to_seq`），持久化在 `.coco/memory/<group>/coco_memory.json`；原文全量留在账本，`search_history / read_history` 可查（关键词 + 过滤）；出生包只含岗位卡 + 任务 brief + 群状态简报 + 工具提示；实例运行中压成工作笔记、不归档。
- **§6 工具与模型配置**：
  - coco 工具（`tooldefs.py: COCO_TOOL_SPECS`）：`send_message`、`spawn_instance`（可带 `worktree` 复用）、`stop_instance`、`propose_role_card`（新建 / 修改）、`update_group_state`、`update_group_todo`，以及只读工具 `search_history / read_history / read_group_state / read_tasks / list_roles / list_members / list_artifacts / read_artifact`；coco 不碰业务工具。
  - 实例协作工具（`tooldefs.py: WORKER_COLLAB_TOOL_SPECS`）：`ask_coco`、`post_report`、`todo_write`、`update_task`、`search_history / read_history / read_group_state / read_tasks / list_roles / list_artifacts / read_artifact` + 岗位卡授权的领域工具（`read / grep / git_diff / git_log / write / edit / run_tests`）；权限模式只拦有副作用的领域工具。
  - 模型配置页：全局 OpenAI 兼容服务商（Base URL、API Key、测试连接）、模型 `context_window / max_output_tokens / enabled`、默认模型全局；**coco 模型可按群覆盖**（`GroupConfig.coco_model`，群信息里可改，REST `PUT /api/groups/{id}/settings`），岗位卡 `model` 可覆盖；Key 只存后端、界面掩码、不进岗位卡/账本、不随组织复制。
  - 实例 worktree 隔离（M2 的 worktree 项）：工作空间为 git 仓库根目录时，实例在 `.coco/worktrees/<group>/<instance>`（分支 `coco/<role>-<instance>`）中执行领域工具；有改动的 worktree 结束后保留并在运行详情显示分支/路径，无改动的自动清理；评审/返工可通过 `spawn_instance(worktree=原实例 id 或分支名)` 复用；非 git 仓库回退到工作空间根目录。
- **v0.3.0 增量**：模型配置页测试连接后可「一键添加全部」服务商模型（优先使用 `/models` 返回的上下文元数据，否则用可改的批量默认上下文 128000；已存在模型跳过）；coco 系统上下文注入「可用模型」清单，`propose_role_card` 选择的 model 会校验（仅允许 default 或已启用模型），确认卡可改；每张岗位卡有独立职责 Markdown 文档 `.coco/roles/<role_id>.md`，coco 通过 `propose_role_card` 的 `markdown` 参数起草，确认卡可编辑，确认/更新/手动保存均落盘，岗位卡资料页渲染展示、实例系统提示包含该文档，组织导出/导入通过 `markdowns` 一并带走；同一次 coco 审视（一次被叫醒）最多发一条群文本消息——已通过 `send_message` 发过则丢弃后续总结文本与重复消息，只有没发过时才输出最终文本；本地 exe 构建产物按版本文件夹归档在 `dist/v<version>/coco-agent-v<version>-windows-x64.exe`（只放 exe），Release workflow 从对应版本目录上传。
- **v0.4.0 增量（对齐 dsh `reference/deepseek-harness`）**：
  - 模型配置：只写凭据存储 `$COCO_HOME/.credentials.yaml`（refs + 环境/项目 .env/主目录 .env 兜底 + `describe` 脱敏描述，`models.yaml` 只存凭据引用）；Provider 内置目录与显式四协议（`openai-completions / openai-responses / anthropic-messages / google-generative-ai`）；`discover_models` 支持 `data` 数组、`models` 映射与 Gemini 列表、多字段元数据别名、输入模态/推理等级；表单可搜索勾选探测列表 + 一键添加全部；服务商重试策略（normal/always、错误码、指数退避+抖动、Retry-After）；设置 revision 冲突 409；辅助模型（automatic/primary/指定模型 + 推理等级）；可搜索分组模型选择器（群信息、输入框、岗位卡编辑）与「当前不可用」提示；模型排序与「打开配置文件」。
  - LLM 调用：`core/llm.py` 拆为 `prepare_call`（调用前校验输出上限/推理等级并冻结控制项）+ 多协议适配器 + 单次调用（失败/取消统一 `LLMError`，带 code/status/retry_after）；引擎在持久步骤边界重试，先写 `llm.retry` 再等待，再写 `llm.retry_started`，失败尝试写 `llm.attempt` 且不进入模型历史；每次请求写 `llm.request`（完整消息、路由/模型/上下文窗口/推理等级）。
  - 会话日志与回放：事件 `schema_version=2`；新增 LLM/工具/任务板/计划/压缩/上下文/权限事件；`reduce_events` 投影出团队任务板、计划请求与模式、权限预设、审批 outcome、上下文快照；`core/replay.py` 可从 `llm.request` 重建模型可见消息并汇总重试/尝试/工具/压缩；旧账本缺省字段自动迁移，拒绝未来版本。
  - 工具流水线与审批：`core/toolpipe.py` 提供 pre-execute（含只读沙箱前置拒绝）、审批门（闭合结果 fail-closed）、单调 guards、执行超时（工具声明 `timeout_ms`）、post-execute（重复调用提醒 3/5/8 次，排除/重置规则同 dsh）与内容 finalize；工具调用/结果/提醒均写日志。审批策略 `ask/never`、权限预设 `workspace-write`/`danger-full-access`/`custom`，岗位卡与群信息可选。
  - 团队与协作：`core/team.py` 共享任务板（blockedBy 无环 DAG、revision CAS、owner、writeScopes 前缀与重叠警告、墓碑、256 上限）；coco/实例工具 `team_task_create/list/get/update`；实例间 `list_agents/send_message/wait_agent` 与 coco `interrupt_agent`；群设置可开关任务板。
  - 压缩/计划/提醒/上下文：`compaction.start/summary/end` 事件带锁、`shadowed_seqs` 与摘要块（`coco_memory.json` 保留兼容缓存）；溢出先确定性裁剪超大工具输出并记 `compaction.prune`；`/compact` 手动压缩；`/plan` 与 `exit_plan_mode` + 计划审批卡（批准退出计划模式 / 继续规划带反馈）；实例 todo 过时提醒；每次 coco/实例审视按来源分节生成运行时上下文哈希快照（`context.snapshot`），变化才写。
  - 前端：模型配置页新增内置目录、协议、凭据引用、只写密钥更换/清除/显示切换、模型输入模态/推理等级/排序、重试策略高级设置、可搜索勾选探测列表、辅助模型区与配置文件入口；可搜索分组 `ModelPicker` 接入输入框/群信息/岗位卡；聊天新增计划模式开关与计划确认卡、审批闭合结果显示；右栏新增共享任务板、权限预设、推理等级与任务板开关/待办提醒间隔。
- **v0.4.1 增量**：项目展示名统一为 `CoCo_Agent`（新增 `coco.DISPLAY_NAME`）：两份 README 标题与说明、Web 页面标题/侧栏品牌/无障碍标签、桌面窗口标题与报错弹窗、CLI 帮助/版本/启动横幅、FastAPI 标题与演示工作空间显示名（`CoCo_Agent demo`）；内部包名 `coco-agent`、CLI 命令 `coco`、exe 文件名与 `/api/health` 探测标识保持兼容不变；README 截图按新品牌重截。
- **§7 界面**：三栏 Web UI、群头部工作中实例、运行详情 / 群信息（公告、群状态简报、coco 模型选择、岗位卡名册、群待办、群文件）、岗位卡资料与编辑、审批卡、计划确认卡、新建/修改岗位卡确认卡、全局模型配置页、移动端堆叠；`docs/mockups/project-room.html` 保留为 v2 历史原型，实际界面在 `web/`。
- **§8 技术**：Python 3.11+ / FastAPI + WebSocket / Pydantic / 追加式事件账本；React + Vite + TS 构建到 `src/coco/web/dist`（作为当前源码打包输入，不按版本堆积）；运行时依赖包含 `httpx` 与 `websockets`（`uv export --no-dev` 已核对，纯运行环境可导入）；`WorkspaceStore` / `ModelRegistry` 使用可重入锁 + 临时文件原子替换写入，避免 HTTP 并发读写看到半截 YAML。
- **Windows 桌面 exe（v0.2.0 新增交付形态，不改写上文规范）**：`src/coco/desktop.py` 为双击入口——独立 WebView2 窗口（pywebview，失败回退 Edge 应用窗口/默认浏览器）；默认工作空间为 **exe 所在目录**（首次自动 `init_workspace`，不可写时回退 `~/.coco/workspace`）；单实例（`.coco/desktop.json` + 健康探测，第二次双击复用已有服务）；关闭最后一个窗口自动停服务；`--smoke-test` 自检内置前端与资源。`server/app.py` 兼容 PyInstaller 冻结资源路径；`coco-agent.spec` + `scripts/build_exe.py` + `.github/workflows/release.yml` 在推送 `v*` tag 时自动测试、构建前端、打包并自检 exe，再发布到对应 GitHub Release（较大版本升级发版；仓库不提交二进制）。无头 CLI 仍通过 `uv run coco`，不再单独出 CLI exe。

### 9.2 与原文的落地差异

- **数据目录**：模型服务商配置为**全局**存放在 `$COCO_HOME`（默认 `~/.coco`）的 `models.yaml` + `.credentials.yaml`（凭据引用，`secrets.yaml` 仅作旧版兼容镜像），不再放 `.coco/models.yaml`；工作空间 `.coco/` 下为 `workspace.yaml / roles/ / groups/ / runs/ / memory/ / worktrees/`。
- **dsh 对齐边界**：借鉴其成熟设计、契约、交互与测试方法，不迁移到 Cordis/TypeScript/Electron；官方模型列表后台自动刷新、跨进程配置热加载、会话 fork、图片多模态/omit 链与插件市场暂未移植。
- **群待办来源**：有显式维护（`update_group_todo / update_task` → `task.updated`）时以显式条目为准；尚未维护时回退展示由实例任务派生的列表。
- **组织架构复制**：`coco export-org / import-org` 带岗位卡设定、职责 Markdown（`markdowns`）与汇报关系（统一向 coco 汇报），不带群、记忆、todo、聊天、运行记录、产物。

### 9.3 尚未做 / 后续项（原文明确为后续或未覆盖）

- 向量检索（原文 §5 写明「向量检索以后」）；当前为关键词搜索 + 过滤 + 按 id 回读。
- M3 打磨项：报告导出、错误恢复策略、预算（`coco trace` 已提供基础时间线回放；Windows exe 打包已在 §9.1 落地）。
- 岗位卡汇报关系固定向 coco 汇报，尚无多级汇报层级配置。
- 桌面 exe 仅支持 Windows x64，未做代码签名（SmartScreen/杀毒软件可能提示）；macOS/Linux 桌面包未做。

## 10. 主管聚焦版（v0.5.0，已发布 GitHub Release）

> 起因：用户只想要“像老板一样管 agent”——一个只用大白话和自己对齐、批准后再派活的主管；不做泛用框架。v0.4.x 的群聊/岗位卡/任务板引擎与接口保留在后端兼容旧测试，但默认 Web UI 切换为主管聚焦流程。

### 10.1 角色与硬闸门

- 固定三角色：老板（群主）、主管（Supervisor）、执行工人（Worker）；新增 `src/coco/core/supervisor.py` 的 `SupervisorEngine`，任务状态机 `aligning → awaiting_approval → executing → reviewing → done`。
- 硬闸门做在代码里：对齐/待确认阶段工具列表不提供 `dispatch_worker`，`_exec_supervisor_tool_locked` 仍拒绝直接调用；只有老板调用 `approve_card`（`POST /api/supervisor/approve`）才进入 `executing` 并派工；`submit_result_card` 需要已有完成/失败的工人且没有运行中的工人。
- 单任务同一时间一个工人；默认「方案批准后放手做」，可选「每一步动手都问我」（`ask_each`）：工人每次 `write/edit/run_tests` 前挂起审批，UI 弹出一次性允许/拒绝卡，`POST /api/supervisor/approval` 结算。
- 修订/返工：`submit_feedback` 的 `revise` 作废旧对齐卡回到 `aligning`，`rework` 作废旧结果回到 `executing`；老板可直接停止工人（`POST /api/supervisor/stop`）。

### 10.2 大白话与数据

- 对齐卡固定字段：我的理解 / 打算怎么做 / 风险与影响 / 需要你拍板；结果卡固定字段：结论 / 做了什么 / 验证结果 / 剩余风险 / 下一步建议。
- 大白话四层保证：主管系统提示词 + 可配置老板偏好（默认要求结论先行、解释术语、不贴代码日志、一次只问一个拍板问题）+ 固定卡片渲染 + 工人结构化 `report_work` 经主管 `submit_result_card` 翻译；工人步骤、改动文件、分支/自述收在「查看干活详情」弹窗。
- 状态落盘 `.coco/supervisor/state.json`（settings / tasks / messages / model history / cards / worker_runs / results / approvals）；重启恢复时 `working` 工人标记 `stopped`、`executing` 任务回到 `reviewing` 并提示老板。
- 演示模式 seed 两个只读任务（待确认对齐卡 + 待验收结果卡）；演示模式下除切换任务外不允许修改。

### 10.3 接口与前端

- REST：`GET /api/supervisor/snapshot`、`POST /api/supervisor/tasks`、`POST /api/supervisor/tasks/{id}/activate`、`POST /api/supervisor/message|approve|feedback|accept|stop|approval`、`PUT /api/supervisor/settings`；工作空间：`POST /api/workspaces`、`POST /api/workspaces/pick-folder`、`POST /api/workspaces/scan`、`POST /api/workspaces/{id}/open`（可带 `task_id` 打开指定对话）、`PATCH /api/workspaces/{id}`、`DELETE /api/workspaces/{id}`；WebSocket `/ws/supervisor` 推送 snapshot。
- 前端 `web/src/SupervisorApp.tsx` 替换默认根入口：极简侧栏（历史任务/设置）+ 主管对话 + 对齐卡/工人进度/结果卡 + 详情弹窗 + 主管设置（老板偏好/执行方式/主管与工人模型）+ 新的三步式 `ModelSetupModal` 模型配置（服务商预设含 MiniMax M Plan / 自定义、接口地址与 API Key、测试连接并获取模型/全部添加/搜索勾选/手动添加、逐模型「调整」面板：显示名/上下文窗口/多模态视觉勾选/思考强度档位（`档位=接口值`）、默认模型与删除确认、一键「返回设置」且不丢失主管设置草稿）；主管设置新增「思考强度」滑块（`supervisor_reasoning_effort` / `worker_reasoning_effort`，`SupervisorEngine` 校验模型声明档位后透传给 `chat(reasoning_effort=...)`，不支持的档位自动忽略；滑块带弹簧过渡、拖拽放大光晕与气泡动画，支持点击档位/键盘方向键，遵循 `prefers-reduced-motion`），并在模型选择器和能力标签中显示「支持视觉（图片）」与思考强度档位数；旧 `SettingsModal` 不再由新界面加载。
- 工作空间与对话树：`WorkspaceRegistry`（`$COCO_HOME/workspaces.yaml`）保存已知工作空间，`Runtime` 缓存各工作空间的 `SupervisorEngine`，快照由 `Runtime.decorate_supervisor` 附带 `workspaces`（每项含 `conversations` 摘要）/ `active_workspace_id` / `workspace.id|path`；演示模式也生成一个合成工作空间分组。`POST /api/workspaces` 按选择器返回的文件夹初始化（已存在则复用）并直接打开；`POST /api/workspaces/pick-folder` 调用本机原生文件夹选择器（`src/coco/folder_picker.py`，exe 打包包含 tkinter）；`POST /api/workspaces/scan` 扫描已知工作空间同级目录中含 `.coco/workspace.yaml` 的文件夹并自动登记（复制出的 `coco_test02` 默认用文件夹名作为显示名，同时清理已不存在的非活动条目；系统临时目录跳过扫描）；`POST /api/workspaces/{id}/open` 打开工作空间或指定对话（点击跨工作空间对话即调用它）；`PATCH /api/workspaces/{id}` 改名并同步 `workspace.yaml` 与列表；`DELETE /api/workspaces/{id}` 先停止该工作空间的 supervisor/worker 任务及旧房间引擎，再仅从列表移除（不删除项目文件与 `.coco` 数据）；删除活动工作空间后自动打开剩余工作空间，没有剩余时进入未选择工作空间状态。已移除“切换工作空间”菜单与 `/api/workspaces/{id}/activate` 接口。前端 `WorkspaceTree` 以可折叠的“工作空间 → 对话”分组呈现，组头内联改名/删除，侧栏底部“添加工作空间”走文件夹选择器并提供刷新按钮，窗口重新聚焦时静默扫描；顶部“＋ 新对话”在当前选中工作空间下新建对话（界面文案由“任务”改为“对话”）。测试/桌面冒烟使用隔离的 `COCO_HOME`，避免再向真实注册表写入临时工作空间。
- 旧群聊 React 组件保留未删，仅不再由根入口加载；旧群聊 REST/WebSocket 与 `RoomEngine` 保持兼容。

### 10.4 测试与验证

- 新增 `tests/test_supervisor.py` 11 项：完整对齐→批准→工人→结果→验收、修订/返工循环、硬闸门拒绝、逐步审批拒绝/允许、重启恢复、API/设置校验、老板偏好注入、思考强度透传与不支持档位忽略、工作空间文件夹选择/改名/删除、工作空间树/复制目录扫描/打开对话、删除当前工作空间前停止 agent；测试总数 148。
- 无头 Edge + 本地脚本假模型全链路：欢迎页 → 两轮对话 → 对齐卡 → 按这个做 → 工人写文件并汇报 → 结果卡 → 详情弹窗 → 验收通过；390px 手机宽度无横向溢出；截图见 `docs/assets/supervisor-*.png`。
- 未做/限制：单工人串行；无并行多工人/多主管；工人固定工具集无 shell；新流程尚无独立 trace 子命令（旧 `coco trace` 只读群账本）；Windows x64 桌面 exe 已随 v0.5.0 GitHub Release 发布。

## 11. 界面艺术风格（v0.5.0）

参考三张设定图（`docs/assets/coco-kv-hero.jpg`、`docs/assets/coco-kv-gate.jpg`、`docs/assets/coco-kv-result.jpg`）重构整套界面视觉：

- **纸感底色与卡片**：颗粒纸底（`--grain` 叠层）、象牙白大圆角卡片（`--surface`）与柔和投影，替代重边框和渐变背景；正文用咖啡深墨色，强调少而清楚。
- **三色体系**：陶土红 `#b4492f` 作为主行动色、浅腮红 `#f5e7e0` 作选中/提示底，鼠尾草绿 `#5c8267` 表示完成、通过和 worker 角色，咖啡深墨 `#2a1912` 用作正文和老板气泡。
- **几何语言**：细锈线与方形端点、实心陶土圆与空心叠圆、象牙卡片里的占位色条，以及由陶土红大 C 与深墨小 C 交叠组成的双 C CoCo 品牌 Logo 与 favicon；欢迎页插画直接复现设定图 hero 的构图。标题前的小方点、卡片眉题色条、圆形发送按钮与状态徽标都沿用这套元素。
- **样式落地**：`web/src/styles.css` 追加主题变量与共享组件（按钮、输入框、弹窗、Markdown、toast、滚动条）覆盖层；`web/src/supervisor.css` 全量重写，覆盖侧栏、消息、对齐/结果/审批/worker 卡片、工作空间菜单、输入框模型栏与弹层、思考强度滑块动效、模型配置三步向导、设置与详情弹窗；移动端模型栏保持单行且弹窗边距收紧。README 四张界面截图已同步更新。
