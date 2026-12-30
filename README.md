# CoCo_Agent

<div align="center">

### A plain-language project supervisor that reports like an executive and lets the worker start only after you agree.

**Tell it what you want in plain language. CoCo chats like a normal agent, reads the project read-only, and brings you only the decisions you need to make. Only after you agree does it let the worker start, then reports back in plain language.**

Pure chat · prompt-guided approval · executive plain language · visible SVG animations · parallel workers · hidden worker details · isolated git worktrees · local-first · bring your own model

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/ArnoNum1/coco_agent?color=b4492f)](https://github.com/ArnoNum1/coco_agent/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![Tests: 160](https://img.shields.io/badge/tests-160-success.svg)](#development--testing)

</div>

![CoCo_Agent pure chat with an inline SVG animation](docs/assets/supervisor-chat.png)

<p align="center"><sub>Real flow: CoCo answers as a normal chat agent and may include an inline SVG animation. The worker starts only after the boss agrees, then CoCo reports naturally in plain language. Screenshot uses a local scripted model; the UI copy is currently Chinese.</sub></p>

## Why this exists

In coding harnesses like Codex, two prompts come up again and again:

- “Don't start coding yet — talk it through with me first.”
- “Report back in plain language, not engineer-speak.”

CoCo_Agent turns those habits into the product: **one supervisor agent** that chats normally, reads the project read-only, reports like an executive (only the decisions the boss must make), and lets the worker start only after the boss agrees.

- **You (the boss)** set goals, decide in chat, stop the worker or open its details at any time.
- **CoCo (supervisor)** reports in plain language, asks only for decisions, reads the project read-only, can dispatch multiple workers in parallel after you agree (multiple instances of the same role too, distinguished by `@name`), and merges their reports naturally.
- **The worker** is a role instance: each receives a brief and role instructions, works in its own git worktree in parallel, and sends a structured `report_work` report only to CoCo.

“Wait for the boss to agree before starting” is a **prompt convention**, not a hard harness gate: `dispatch_worker` is always offered and the engine only enforces each role card's parallelism limit (default 2, editable in member details or via CoCo). Legacy alignment/result cards from older builds are converted into history messages on load; the UI no longer shows card-style Q&A windows.

## How it works

```mermaid
flowchart LR
    Boss[Boss] <--> CoCo[CoCo]
    CoCo -->|"dispatch_worker(name) after boss agrees"| W1["@python-dev1 (Python Developer)"]
    CoCo -->|"parallel dispatch"| W2["@python-dev2 (Python Developer)"]
    W1 -->|"internal report_work"| CoCo
    W2 -->|"internal report_work"| CoCo
    CoCo -->|"merged plain-language report"| Boss
```

- Worker instances run in parallel (different roles or several instances of one role); each role card has a parallelism limit (default 2, max 8).
- Conversation status shows 对话中 / 干活中 / 已完成, with count labels such as 2 个干活中 / 2 个 worker 干活中 when several workers run; replies are normal chat bubbles.
- Each running worker has its own progress card (`@name`, role, step count, details, stop); once finished it collapses to a 查看 @name 干活详情 link.
- Legacy cards/results are migrated to `**对齐方案**` / `**结果汇报**` history messages without losing data.

## See it in action

| Pure chat + inline SVG animation | Worker report in plain language |
| --- | --- |
| <img src="docs/assets/supervisor-chat.png" alt="Pure chat with an inline SVG animation" width="430" /> | <img src="docs/assets/supervisor-worker-report.png" alt="Natural worker report without result card" width="430" /> |
| Member list shows only name and summary; click to see the prompt. | No result card; CoCo just reports naturally. |

<img src="docs/assets/supervisor-member-detail.png" alt="Member prompt and parallel limit" width="430" /> <img src="docs/assets/supervisor-details.png" alt="Worker details" width="430" />

![Two parallel workers of the same role](docs/assets/supervisor-parallel-workers.png)

## What you can do with it

### Pure chat and executive-style reporting
- CoCo replies directly in normal messages; no reporting tool is required (the `submit_alignment_card` / `submit_result_card` tools and card state machine are removed).
- The prompt gives only the core concept: report like a company executive in plain language, only bring decisions the boss must make, let the worker start only after the boss agrees, the worker is behind the scenes; no templates or fixed phrasing. Boss preferences are empty by default and only injected when customised.
- Safe inline SVG animations: sanitized `<svg>` renders in chat (SMIL `animate` / `animateTransform` etc. allowed; `script`, event handlers, external links and dangerous URLs removed); malformed SVG falls back to plain text.
- A role can run several worker instances at once (`@python-dev1`, `@python-dev2`), and different roles can run in parallel; CoCo may name each instance, otherwise names are auto-numbered by role.
- When multiple workers finish, their internal reports are queued and handled in a single merged CoCo turn, then reported naturally without spamming the chat.
- Compact thinking trace: timer, streamed reasoning and tool steps while thinking; collapses to 思考过程 afterwards.

### Prompt-guided, not hard-gated
- `dispatch_worker` is always available; the engine enforces only each role card's parallelism limit (default 2, range 1-8) plus brief/role/duplicate-name validation. Waiting for the boss's agreement is guided by the prompt.
- Execution modes: **放手做** (default) or **每一步动手都问我** (one-shot allow/deny card before worker `write/edit/run_tests/run_build`).
- Each conversation supports inline rename, archive (retains messages/history in `state.json` but hides it) and delete with confirmation; archiving or deleting the active conversation switches to the latest remaining one.
- After a restart, interrupted workers are marked stopped and the task returns to 对话中 without injecting canned supervisor text.

### A small, focused team model
- One supervisor and multiple parallel worker instances; no org charts, role-management screens or shared task board.
- A role card is the job definition and a worker is an instance of it; one role can run several differently named instances at once, each role card has its own parallelism limit.
- Roles created in chat appear immediately in the right-hand 成员 panel (only avatar, name and summary; CoCo has no subtitle); roles with active instances show 使用中 · N. Click a member to view/edit its parallelism limit and prompt (CoCo's system prompt and boss preferences, or a custom role's instructions).
- The sidebar groups **workspace → conversations**; workspaces support add/rename/delete/scan, conversations support rename/archive/delete.
- Model providers stay global; demo mode seeds two read-only plain-chat conversations.

### Models, voice and configuration
- Three-step model configuration with built-in provider presets (DeepSeek, OpenAI, Anthropic, Gemini, Moonshot Kimi, Zhipu GLM, MiniMax M Plan) and custom providers, four protocols, write-only local credentials, connection test and model discovery, per-model vision and reasoning-effort levels, default model.
- Supervisor and worker model/thinking-strength pills sit in the composer's bottom toolbar with a quick editor and a shortcut to model configuration.
- Voice input: record with the microphone, post to `POST /api/speech/transcribe`, and append the transcript to the draft; configure a speech-recognition model (provider + model name, e.g. `whisper-1`) under 模型配置 → 语音识别模型; leaving both empty disables voice input.
- Minimal composer: execution-mode quick switch, model pills, one microphone voice button and one send button (disabled when the draft is empty or while recording).
- REST + WebSocket API (`/api/supervisor/*`, `/ws/supervisor`); snapshots include `supervisor_prompt`, roles and workspace conversation summaries.

## Quick start

### Run from source

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 20+ / npm.

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco init ./my-project --name "My Project"
uv run coco start --workspace ./my-project --port 8765 --no-browser
# open http://127.0.0.1:8765
```

Then:

1. Click the gear at the bottom-left, open **打开模型配置**, add a provider, API key and default model, and save. Optionally pick a provider and model name under 语音识别模型 on the same page to enable voice input.
2. Go back to the chat and tell CoCo what you want in plain language (for example: “登录老掉线，帮我修一下，只修掉线，别动登录页”). It replies directly, asks only what needs your decision, and starts the worker only after you agree.
3. While the worker runs you can stop it from the progress card; when done, open **查看 worker 干活详情** for steps, changed files and its report.

### Demo preview (no API key, read-only)
```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco start --demo --no-browser --port 8765
```
Demo mode seeds two read-only plain-chat conversations (one normal chat, one with a finished worker run). It never calls a model or writes project files.

### Windows desktop exe
```bash
uv sync --extra desktop
uv run python scripts/build_exe.py
# output: dist/vX.Y.Z/coco-agent-vX.Y.Z-windows-x64.exe
```
Windows x64 only and unsigned; opens a WebView2 window (falling back to an Edge app window or the default browser), using the exe directory as the default workspace.

## Project status & known limitations

- **Version**: v0.6.1; **latest GitHub Release**: [v0.6.1](https://github.com/ArnoNum1/coco_agent/releases/tag/v0.6.1).
- **Prompt-guided**: waiting for the boss's agreement relies on the prompt, so a model could occasionally misjudge it; there is no hard approval gate or card UI/tool anymore. Legacy cards are migrated to history messages on load.
- **Windows console windows & worker tools**: git/pytest/build child processes use `CREATE_NO_WINDOW`; `run_tests` probes for a Python interpreter that actually has pytest (`COCO_PYTHON`, project `.venv`, `sys.executable`, PATH `python`/`python3`, `py -3`), runs pytest through an entry that strips the workspace directory from `sys.path` so a fake `pytest.py` cannot hijack it, and falls back to `unittest` when pytest is unavailable. `run_build` runs workspace `build.py` / `build.bat` / `build.cmd` with a Python that has PyInstaller; stopping a worker or timing out kills the whole child process tree.
- **Parallel workers**: several instances of a role can run at once up to the role's parallelism limit (default 2, max 8); each worker has its own worktree/branch. Non-git workspaces (or repos without a commit) cannot isolate parallel workers, so a second concurrent worker is refused until `git init` + a commit; concurrent edits to the same file are not auto-merged, so CoCo should call that out or a human should merge them.
- **Retries, waiting feedback and step limits**: supervisor and worker model calls follow the provider's `retry_policy`; timeouts, HTTP 529 and transport failures produce readable messages. Workers show waiting/retry activity while a model request runs; near 40 steps they are reminded to wrap up and the final step only offers `report_work`, with unfinished workers marked 达到步数上限 instead of done.
- **Focused by design**: no multi-supervisor teams; fixed worker tool set (read/write/edit/grep/git diff/git log/run tests/run build/report), no arbitrary shell or network tools.
- **Single-machine local-first**: no hosted multi-tenant server, no macOS/Linux desktop build, no auth layer; UI copy is Chinese only.
- **Names kept for compatibility**: package `coco-agent`, CLI `coco` and artifact names; the legacy v0.4 group engine/APIs remain for compatibility.

## Development & testing

```bash
uv sync
uv run ruff check .
uv run pytest

cd web && npm install && npm run build     # tsc --noEmit + vite build
cd web && npm run dev                      # dev server with /api and /ws proxied to 127.0.0.1:8765
```

160 pytest tests cover pure-chat natural replies and dispatch without a hard gate, natural worker reporting, same-role parallel workers with merged report turns, role parallelism limits/auto naming/duplicate detection/per-instance stop, ask_each reject/allow, legacy card migration and persistence, conversation rename/archive/delete, member prompt exposure, role creation and role-based dispatch, thinking traces and tool steps, workspace tree/copy discovery/rename/delete, restart recovery, settings/reasoning validation, streaming reasoning/tool-call deltas, speech settings and transcription, hidden Windows subprocesses and frozen pytest interpreter resolution, plus the legacy modules.

## Documentation

- [`docs/design.md`](docs/design.md) — full design notes and implementation status.
- [`docs/assets/`](docs/assets) — screenshots used in this README.

## License

MIT © 2026 ArnoNum1. See [LICENSE](LICENSE).

---

[English](README.md) · [简体中文](README.zh-CN.md)
