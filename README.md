<div align="center">

# CoCo_Agent

### A plain-language project supervisor that aligns first, then dispatches the work.

**Tell it what you want in plain language. It checks the project, writes an alignment card, and waits. Only after you click “按这个做” does it dispatch a worker, then turns the result back into plain language.**

Alignment first · hard approval gate · plain-language cards · hidden worker details · isolated git worktrees · local-first · bring your own model

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/ArnoNum1/coco_agent?color=b4492f)](https://github.com/ArnoNum1/coco_agent/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![Tests: 148](https://img.shields.io/badge/tests-146-success.svg)](#development--testing)

</div>

![CoCo_Agent supervisor alignment card](docs/assets/supervisor-align.png)

<p align="center"><sub>The flow: the supervisor clarifies in plain language, then submits an alignment card. No worker is created and no file is touched until the boss clicks <b>按这个做</b>. Screenshot uses a local scripted model; the UI copy is currently Chinese.</sub></p>

## Why this exists

In coding harnesses like Codex, two prompts come up again and again:

- “Don't start coding yet — align with me first.”
- “Report back in plain language, not engineer-speak.”

CoCo_Agent turns those two habits into the product itself. Instead of giving you another general-purpose agent framework, it gives you **one supervisor agent** whose only job is to talk to you in plain language, align before any work starts, and dispatch the actual work to a worker behind the scenes.

- **You (the boss)** set goals, approve alignment cards, and accept or send back results.
- **The supervisor** reads the project read-only, asks clarifying questions, writes an alignment card, dispatches work only after you approve, and translates worker output into plain-language result cards.
- **The worker** receives a clear task brief and the approved plan, reads/edits files and runs tests in an isolated git worktree, and reports technical details back to the supervisor only — never directly to you.

The approval gate is enforced in code, not just in a prompt: while a task is aligning or waiting for approval, the dispatch tool is not offered and the engine rejects direct dispatch calls. Only your **按这个做** click moves a task into execution.

## How it works

```mermaid
stateDiagram-v2
    [*] --> Aligning
    Aligning --> AwaitingApproval: supervisor submits an alignment card
    AwaitingApproval --> Aligning: "再改改" feedback
    AwaitingApproval --> Executing: boss clicks "按这个做" (hard gate)
    Executing --> Reviewing: worker finishes + supervisor sends a result card
    Reviewing --> Executing: "返工" feedback
    Reviewing --> Done: boss clicks "验收通过"
    Done --> [*]
```

Every task moves through two simple cards:

| Card | What you see | What you can do |
| --- | --- | --- |
| **Alignment card** | 我的理解 / 打算怎么做 / 风险与影响 / 需要你拍板 | **按这个做** (approve), **再改改** (feedback and re-plan), **还有个问题** (ask in chat) |
| **Result card** | 结论 / 做了什么 / 验证结果 / 剩余风险 / 下一步建议 | **验收通过** (accept), **返工** (send back with feedback), **查看干活详情** (open the worker log) |

Plain language is enforced four ways at once: the supervisor prompt forbids code/log dumps and jargon, the UI renders fixed card fields, the worker's technical report is translated before it reaches the chat, and a per-project **老板偏好** (boss preferences) block is injected into both prompts and can be edited in settings.

## See it in action

| Result in plain language | Worker details stay behind the scenes |
| --- | --- |
| <img src="docs/assets/supervisor-result.png" alt="Plain-language result card with accept and rework buttons" width="430" /> | <img src="docs/assets/supervisor-details.png" alt="Worker details modal with task, changed files and steps" width="430" /> |
| The supervisor reports the conclusion, what changed, verification, and remaining risks. | Code, files, steps, and logs are hidden in an expandable detail view unless you ask for them. |

<img src="docs/assets/supervisor-settings.png" alt="Supervisor settings" width="860" />

<p align="center"><sub>Settings: boss preferences (plain-language rules), execution mode (hands-off after approval by default, or ask before every side-effect), supervisor/worker model selection with vision badges and a Codex-style animated thinking-strength slider, and a shortcut to model configuration (which can return here with one click).</sub></p>

## What you can do with it

### Align first, then let the supervisor dispatch
- Hard-gated execution: the engine never lets the supervisor create a worker before the boss clicks **按这个做**; direct dispatch calls during alignment are rejected and covered by tests.
- The supervisor can read the project (`read`, `grep`, `git_diff`, `git_log`) and ask questions, but cannot edit files, run commands, or dispatch workers during alignment.
- Revision loop: **再改改** marks the old card superseded, sends your feedback, and makes the supervisor submit a revised card.
- Rework loop: **返工** on a result card sends your feedback back to the supervisor, which can dispatch another worker or re-align the plan first.

### Plain-language reporting without losing the technical trail
- The worker must finish with a structured `report_work` report (summary, verification, risks); the supervisor checks it and produces the user-facing result card via `submit_result_card`.
- Technical details — task brief, changed files, branch/worktree, worker report, every tool step — live in **查看干活详情** and never clutter the main conversation.
- Boss preferences are persistent and editable; default rules already require conclusion-first, jargon explained, no code/log dumps, and one decision question at a time.

### A small, focused team model
- Fixed roles: one supervisor, one active worker per task; no org charts, role-card management, or shared task-board UI.
- Conversation history lives in the sidebar grouped as **workspace → conversations**; each conversation keeps its own messages, cards, worker runs, and results on disk (`.coco/supervisor/state.json`).
- **Workspaces**: all workspaces appear as collapsible groups with their own conversation lists; click any conversation to open its workspace and conversation directly. Each group supports inline rename/delete (deleting stops that workspace's running agents first and only removes the entry, never touching the folder or `.coco/` data). New workspaces use a native folder picker, copied sibling folders with `.coco/workspace.yaml` are auto-discovered on startup/focus/refresh, and copied folders such as `coco_test02` keep their folder name as the default display name. Model provider configuration stays global.
- If the service restarts mid-task, interrupted workers are marked stopped and the task returns to a reviewable state with a plain-language notice.

### Execution modes and safety
- **方案批准后放手做（推荐）**: once you approve the plan, the worker performs file edits and test runs directly.
- **每一步动手都问我**: before every `write`, `edit`, or `run_tests`, the worker pauses and asks for a one-shot approval card; denied operations never run.
- In a git repository, each worker runs in its own worktree/branch; clean worktrees are cleaned up and changed ones are kept and shown in the worker details.
- Workers only get a fixed tool set (`read`, `grep`, `git_diff`, `git_log`, `write`, `edit`, `run_tests`, `report_work`) inside the workspace; there is no arbitrary shell tool.

### Models and configuration
- Guided 3-step model configuration: built-in provider presets (DeepSeek, OpenAI, Anthropic, Gemini, Moonshot Kimi, Zhipu GLM, MiniMax M Plan) and custom providers, four protocols, write-only credentials stored locally, model discovery with search / add all / manual add, per-model vision capability (shown as a badge in model lists and pickers) and per-model thinking-strength levels, default model selection, and a one-click return to settings. Retry policies and auxiliary models keep their defaults without cluttering the UI.
- The supervisor and the worker can each be pinned to a specific model, or follow the global default; their model and thinking-strength settings are shown as two pills in the chat composer (replacing the old header model display) and each pill opens a quick editor with vision capability badges and the thinking-strength slider, plus a shortcut to model configuration.
- REST + WebSocket API drives the focused UI (`/api/supervisor/*`, `/ws/supervisor`); the state is local and persisted in the workspace.

## Quick start

### Run from source (new supervisor flow)

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 20+ / npm (for the first frontend build).

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco init ./my-project --name "My Project"
uv run coco start --workspace ./my-project --port 8765 --no-browser
# open http://127.0.0.1:8765
```

Then:

1. Click the gear icon at the bottom-left, open **打开模型配置** (model configuration), add a provider, API key, and default model, and save. The existing provider presets, connection test, model discovery, and default model picker are all there.
2. Go back to the chat and tell the supervisor what you want in plain language (for example: “登录老掉线，帮我修一下，只修掉线，别动登录页”).
3. Review the **对齐方案** card. Click **按这个做** to let the supervisor dispatch a worker, or **再改改** to send feedback.
4. When the **结果汇报** card arrives, click **验收通过** or **返工**.

### Demo preview (no API key, read-only)

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco start --demo --no-browser --port 8765
# open http://127.0.0.1:8765
```

Demo mode shows two seeded read-only tasks — one with a pending alignment card and one with a plain-language result card — so you can click through the interface. It never calls a model or writes project files. Configure a model to try the full loop.

### Windows desktop exe

**v0.5.0** packages the focused supervisor flow and the new art direction. Download the Windows x64 exe from the [v0.5.0 GitHub Release](https://github.com/ArnoNum1/coco_agent/releases/tag/v0.5.0), or build it locally from `main`:

```bash
uv sync --extra desktop
uv run python scripts/build_exe.py
# output: dist/vX.Y.Z/coco-agent-vX.Y.Z-windows-x64.exe
```

The desktop exe is Windows x64 only and unsigned, so SmartScreen or antivirus software may show a warning. Double-click it to open an independent WebView2 window (falls back to an Edge app window or the default browser); the default workspace is the folder containing the exe.

## Project status & known limitations

- **Version**: v0.5.0 is the focused supervisor flow with the CoCo_Agent display brand and new art direction. **Latest GitHub Release**: [v0.5.0](https://github.com/ArnoNum1/coco_agent/releases/tag/v0.5.0) ships the Windows x64 desktop exe.
- **Focused by design**: one supervisor and one active worker per task; no parallel workers, no multi-supervisor teams, no role-card or shared task-board UI. The legacy v0.4 group engine/APIs remain in the backend for compatibility and old tests, but the default web UI only exposes the supervisor flow.
- **Fixed worker tool set**: read/write/edit/grep/git diff/git log/run tests/report. No arbitrary shell or network tools; `run_tests` runs pytest in the worker directory.
- **UI language**: the web UI copy is currently Chinese only; this README is bilingual.
- **Single-machine local-first**: no hosted multi-tenant server, no macOS/Linux desktop build, no auth layer.
- **Names kept for compatibility**: package name `coco-agent`, CLI command `coco`, and release artifact filenames keep the `coco-agent` identifier even though the display brand is CoCo_Agent.

## Development & testing

```bash
uv sync
uv run ruff check .
uv run pytest

cd web && npm install && npm run build     # tsc --noEmit + vite build
cd web && npm run dev                      # dev server with /api and /ws proxied to 127.0.0.1:8765
```

148 pytest tests cover the supervisor engine and hard gates (dispatch rejected before approval, result card gated on a finished worker, revise/rework loops, per-step approval reject/allow, restart recovery, workspace tree/open-dialog/copy auto-discovery, folder picker/rename/delete and stop-agents-before-delete, API/settings validation, reasoning-effort forwarding) alongside the legacy modules. Release builds run tests, build the frontend, package and smoke-test the exe in GitHub Actions.

## Documentation

- [`docs/design.md`](docs/design.md) — full design notes and implementation status, including the focused supervisor flow.
- [`docs/assets/`](docs/assets) — screenshots used in this README.

## License

MIT © 2026 ArnoNum1. See [LICENSE](LICENSE).

---

[English](README.md) · [简体中文](README.zh-CN.md)
