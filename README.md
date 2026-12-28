<div align="center">

# CoCo_Agent

### A multi-agent team that works like a group chat.

**You drop a goal into the room. `coco` — your lead agent — breaks it down, spins up role-based teammates, reviews their reports, asks you before risky actions, and reports back.**

Local-first · human-in-the-loop approvals · role cards with Markdown job descriptions · isolated git worktrees · replayable event log · bring your own model provider

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ArnoNum1/coco_agent/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/ArnoNum1/coco_agent?color=b85c38)](https://github.com/ArnoNum1/coco_agent/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![Tests: 137](https://img.shields.io/badge/tests-137-success.svg)](#development--testing)

</div>

![CoCo_Agent workbench](docs/assets/workbench.png)

<p align="center"><sub>The workbench: the group chat on the left, a role-card confirmation in the middle, and an editable role profile with rendered Markdown responsibilities on the right. Screenshots use demo data; the UI copy is currently Chinese.</sub></p>

## What is CoCo_Agent?

`CoCo_Agent` is a **local multi-agent workbench for software work**, organized like a group chat instead of a hidden agent loop.

Create a group for your project. You are the group owner, **coco** is the lead agent, and **role cards** are reusable job descriptions — Architect, Developer, Reviewer, Security Auditor, or anything you define. Each role card carries its own model, reasoning level, tools, permission preset, concurrency limit, and a Markdown document describing what the job is responsible for.

When you send a message, coco wakes up, reads the room, and decides what to do: answer you, update the plan and tasks, start one or more temporary **instances** of a role, or stay silent. Instances do the work, ask coco when they are unsure, and post their results and artifacts back into the room. When the job is done, the role instances are recycled; the role cards stay.

It is not another chat box. It is a small operating system for a team of coding agents:

- **The conversation is the control surface.** You see who was woken up, what was assigned, what each instance found, what needs your approval, and what was delivered.
- **Roles are files, not prompts.** Each role is a `.coco/roles/<id>.yaml` card plus a `.coco/roles/<id>.md` responsibilities document. Coco can draft both; you confirm them.
- **Parallel work has guardrails.** Per-role and per-group concurrency limits, explicit approvals, read-only sandbox checks, and isolated git worktrees keep a team of agents from stepping on each other.
- **Everything is local and replayable.** Workspace state, event logs, artifacts, and model keys stay on your machine; the event ledger records model requests, retries, tool calls, plans, approvals, compaction, and context snapshots.

## See it in action

| Plan mode: review before execution | Shared task board with dependencies & scope warnings |
| --- | --- |
| <img src="docs/assets/plan-mode.png" alt="Plan approval card in the group chat" width="430" /> | <img src="docs/assets/team-tasks.png" alt="Shared task board and permission preset in the group info panel" width="430" /> |
| Coco explores and submits a plan; you approve it or send it back with feedback. | Tasks can be claimed, completed, blocked by dependencies, and warn when two agents touch overlapping files. |

<img src="docs/assets/model-settings.png" alt="Model configuration page" width="860" />

<p align="center"><sub>Model configuration: the default model, a configured provider with its protocol, masked saved credential and discovered models, and auxiliary models for compaction and title generation.</sub></p>

## How it works

```mermaid
flowchart LR
    You["You · group owner"] -->|"goal / feedback"| Coco["coco · lead agent"]
    Coco -->|"spawns"| Dev["Developer instance"]
    Coco -->|"spawns"| Rev["Reviewer instance"]
    Dev -->|"question / report"| Coco
    Rev -->|"report / artifacts"| Coco
    Dev -.->|"risky tool → one-shot approval"| You
    Coco -->|"plan / role-card confirmation"| You
    Coco -->|"reply · one text per wake-up"| You
```

Only three kinds of events wake coco: **your messages**, **instance final reports**, and **instance questions**. Todo updates, tool steps, approvals, plan changes, and coco's own messages are recorded passively. That keeps the loop predictable and avoids agents talking to themselves.

A typical run looks like this:

1. **Create a group for your project** and either add role cards yourself or let coco propose new / updated roles. You confirm the model, permission preset, concurrency limit, and Markdown job description before anything is saved.
2. **Send the goal in plain language.** Turn on **Plan mode** (`/plan` or the header toggle) if you want a plan approved before code is touched.
3. **Coco assigns the work.** Instances work in parallel in their own git worktrees when the workspace is a git repository, and report back with artifacts such as diffs, notes, or test results.
4. **You stay in control.** Coco proposes a plan; risky tools wait for a one-shot approval; read-only sandboxes reject side effects before asking. Every approval result is fail-closed: `allowed-once`, `rejected`, `cancelled`, or `unavailable`.
5. **Review and replay.** Ask questions, reuse a previous worktree for review, inspect the task board, or run `coco trace` / replay helpers on the append-only event log.

## Core concepts

| Concept | What it means in practice |
| --- | --- |
| **Group** | One project or team room. Holds the goal, role cards, messages, tasks, artifacts, and event log. |
| **coco** | The lead agent and dispatcher. It decomposes goals, spawns instances, answers questions, updates the group brief and tasks, and sends **at most one text message per wake-up**. |
| **Role card** | A reusable job template: name, summary, persona, instructions, model + reasoning effort, tools, permission preset, concurrency cap, and Markdown responsibilities (`.coco/roles/<id>.yaml` + `.md`). |
| **Instance** | A temporary worker created from a role card for one task. It gets an isolated worktree, can ask coco, posts a final report, then is recycled. |
| **Plan mode** | Coco explores read-only and submits a complete plan through `exit_plan_mode`. You approve it, or send it back with feedback while staying in planning mode. |
| **Shared task board** | A persistent DAG of tasks with dependencies, owners, revisions (compare-and-swap), write-scope hints, overlap warnings, and tombstones. |
| **Approval & permission presets** | Presets bundle sandbox mode and approval policy (`workspace-write` = workspace-write + ask; `danger-full-access` = full access + never). Risky tools use closed approval outcomes; audit events never enter model context. |
| **Event log** | Append-only JSONL under `.coco/runs/<group>/events.jsonl`. Records user/agent messages, model requests and retries, tool calls, plans, approvals, task board changes, compaction, and context snapshots. |

## What you can do with it

### A real room for multi-agent work
- A three-pane local Web UI: groups on the left, the group chat in the middle, run details / group info on the right.
- Group header shows which role instances are working; open one to inspect steps, its personal todo list, and its worktree.
- Inline cards for **approval requests**, **plan confirmation**, and **new / updated role cards**.
- Group info includes the announcement, state brief, searchable coco model picker, reasoning effort, permission preset, role roster, group todo list, shared task board, and group files.
- Composer includes a model picker and a Plan-mode toggle; narrow screens stack into a single column.

### Role cards, written and reviewed like real docs
- Let coco draft a new role or propose changes to an existing one. The confirmation card lets you edit name, permission preset, model, concurrency, reasoning effort, and the Markdown job description before approving.
- Coco can choose the model for a role from the injected list of available models; the backend validates that the model is enabled or `default`.
- Each role's Markdown responsibilities document is rendered on its profile page and included in the system prompt of every instance born from that role.
- `coco export-org` / `coco import-org` carry role settings, Markdown responsibilities, and reporting relations between workspaces.

### Parallel work with isolated worktrees
- When the workspace is a git repository, every instance gets its own worktree under `.coco/worktrees/<group>/<instance>` and branch `coco/<role>-<instance>`.
- Instances with changes keep their worktree after finishing so you or a reviewer can inspect/merge it; clean worktrees are removed automatically.
- A reviewer or follow-up instance can reuse an existing worktree via the `worktree` argument of `spawn_instance`.

### Model configuration built for real endpoints
- **Provider presets**: DeepSeek, OpenAI, Anthropic, Gemini, Moonshot Kimi, Zhipu GLM — or define a custom provider. Provider IDs are permanent; one provider uses one protocol.
- **Four wire protocols**: OpenAI Chat Completions, OpenAI Responses, Anthropic Messages, and Gemini API.
- **Write-only credentials**: real keys live in `$COCO_HOME/.credentials.yaml`; `models.yaml` only stores a credential reference such as `DEEPSEEK_API_KEY`. Resolution order: saved key → process environment → project `.env` → home `.env`. The UI shows masked previews and supports replace / clear; clearing falls back to environment credentials.
- **Model discovery**: probe the endpoint using the current form values, without saving first. Supports `data` arrays, `models` maps, and Gemini listings, with context window, max output, and modality metadata. Pick models in a searchable checkbox list, or use **Add all (N)** (custom default context 128000, metadata wins, existing models skipped).
- **Per-model metadata**: input modalities (text / image), reasoning effort levels mapped to API values, ordering, enable flag; provider-level retry policy (normal / always, retry count, error codes, backoff, jitter, `Retry-After`).
- **Searchable, grouped model picker**: shared by the composer, group info, and role editor; unavailable saved models show a warning instead of silently switching. Reasoning effort is selectable where declared.
- **Auxiliary models**: compaction and title generation can use an automatic lightweight model, follow the primary model, or be pinned to a specific provider/model with its own reasoning effort.
- **Settings safety**: model settings carry a revision; stale writes are rejected with HTTP 409. Secrets never round-trip to the browser, and `secrets.yaml` is kept only as a legacy-compatible mirror.

### Tools, approvals, and loop safety
- Coco has management tools (`send_message`, `spawn_instance`, `stop_instance`, `interrupt_agent`, `propose_role_card`, `update_group_state`, `update_group_todo`, `exit_plan_mode`, `team_task_*`) and read-only tools; it never edits code itself.
- Instances get `ask_coco`, `post_report`, `todo_write`, `update_task`, `send_message`, `wait_agent`, `list_agents`, `team_task_*`, shared read-only tools, and the workspace tools allowed by their role card (`read`, `grep`, `git_diff`, `git_log`, `write`, `edit`, `run_tests`).
- Every tool call flows through a pipeline: `tool.call` log → pre-execute checks (read-only sandbox, approval) → monotonic guards → execution with tool-declared timeout → post-execute (including repeated-call reminders) → `tool.result`.
- Repeating the same call with the same arguments 3 / 5 / 8 times injects a helpful loop reminder. If an instance's personal todo list goes stale, a todo reminder is injected at the configured interval.
- Approval requests/results are paired audit events and do not wake coco or enter the model transcript.

### Team tasks and agent collaboration
- `team_task_create/list/get/update` provide a shared task board: dependencies (`blocked_by` DAG), owner, revision CAS, write-scope hints, overlap warnings, tombstones, and a 256-task cap.
- Only coco can assign or reassign tasks; instances can claim, complete, release, and reopen their own tasks.
- Instances can message each other and wait for replies; coco can interrupt an instance. Group settings can toggle the shared task board.

### Memory, plan mode, and observability
- Coco's hot room context compacts around 75% of the model's `context_window`: `compaction.start → compaction.summary → compaction.end` events carry a lock, shadowed message sequence numbers, a summary chunk, and token estimates. Original messages stay in the ledger and remain searchable.
- Oversized tool output is pruned deterministically on overflow (head + marker + tail) with a `compaction.prune` event; `/compact` triggers manual compaction.
- Every model request is recorded (`llm.request` with the exact messages, provider, protocol, model, context window, reasoning effort), along with attempts and retries. Failed attempts and retries never enter model history; `core/replay.py` can reconstruct what the model saw.
- Runtime context is built from hashed sections (group info, brief, models, roles, instances, worktrees, summaries, permissions/plan, task board); a `context.snapshot` event is written only when it changes.
- Cancel/stop keeps the ledger consistent; unfinished approvals are settled as cancelled.
- `coco trace` prints the event timeline; `coco run` runs a headless goal and prints the final room.

### Runs on your desktop
- Windows x64 single-file exe (`coco-agent-vX.Y.Z-windows-x64.exe`, ~20 MB, no Python/Node/uv required) — double-click to open an independent WebView2 window.
- Default workspace is the folder containing the exe; first run initializes `.coco/` there. Single instance: a second launch reuses the running service; closing the last window stops it.
- Falls back to an Edge app window / default browser when WebView2 is unavailable; logs go to `.coco/desktop.log`.

## Quick start

### Option A — Windows desktop exe (easiest)

1. Download the latest `coco-agent-vX.Y.Z-windows-x64.exe` from [GitHub Releases](https://github.com/ArnoNum1/coco_agent/releases/latest).
2. Put it in any project folder (or an empty folder) and double-click it. You can rename it to `coco-agent.exe`.
3. The first launch creates a `.coco/` workspace beside the exe and opens the workbench window.
4. Click the gear icon at the bottom-left (**Settings · Model configuration**), add a provider, pick a default model, then send a goal in the chat.

> The exe is currently unsigned, so Windows SmartScreen or antivirus software may show a warning. Builds are Windows x64 only.

### Option B — Demo mode (no API key, no workspace)

Requires [uv](https://docs.astral.sh/uv/) and Node.js 20+ / npm for the first frontend build:

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco start --demo --no-browser --port 8765
# open http://127.0.0.1:8765
```

Demo mode opens a ready-made “401 login fix” room with three role cards, approval cards, a pending role-card confirmation, a plan, and artifacts. Model settings are written only to a temporary directory for that process, never to your real `~/.coco`.

### Option C — Use it on your own project

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run coco init ./my-project --name "My Project"
uv run coco start --workspace ./my-project
```

Then in the UI:

1. Click the gear icon at the bottom-left to open **Model configuration**.
2. Choose a built-in provider preset (DeepSeek / OpenAI / Anthropic / Gemini / Moonshot / Zhipu) or define a custom provider: protocol, Base URL, API key or environment credential reference.
3. Click **Test connection**; search or check the discovered models, or use **Add all (N)**, then click **Save provider** and choose a default model.
4. Optionally configure retry policy and auxiliary models for compaction / title generation.
5. Return to the chat and tell coco what you want. Try `/plan` first if you want to review a plan before execution.

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 20+ / npm (source builds). For the desktop exe: Windows 10/11 x64 with WebView2 (or Edge installed).

## CLI

| Command | What it does |
| --- | --- |
| `coco init [PATH] [--name NAME] [--force]` | Create a `.coco/` workspace (default group contains you + coco). |
| `coco start [--workspace PATH] [--port N] [--host H] [--demo] [--no-browser]` | Start the local REST + WebSocket server and built React UI. |
| `coco run "<goal>" [--workspace PATH] [--group ID] [--timeout SEC]` | Run one real goal headlessly against the engine and print the room. |
| `coco trace <group> [--workspace PATH] [--limit N]` | Print the append-only event timeline for a group. |
| `coco export-org <out.yaml> [--workspace PATH]` | Export role cards, Markdown responsibilities, and reporting relations. |
| `coco import-org <org.yaml> [--workspace PATH]` | Import role cards into another workspace (groups/memory/runs untouched). |

## Data & configuration

```text
<project>/.coco/                      # runtime workspace (ignored by git)
├─ workspace.yaml                     # workspace name & version
├─ roles/<role>.yaml                  # role card template
├─ roles/<role>.md                    # Markdown responsibilities (drafted by coco / editable)
├─ groups/<group>.yaml                # group settings: goal, role list, limits, permission preset…
├─ runs/<group>/events.jsonl          # append-only event ledger (trace / replay)
├─ memory/<group>/coco_memory.json    # compatibility cache; compaction.summary events are authoritative
└─ worktrees/<group>/<instance>/      # isolated git worktree per instance (only in git repos)

$COCO_HOME or ~/.coco/                # global model config (not copied with workspaces/orgs)
├─ models.yaml                        # providers, protocols, credential refs, retry policies, models, auxiliary models
├─ .credentials.yaml                  # write-only credential store (versioned refs, hot reload)
└─ secrets.yaml                       # legacy-compatible mirror only
```

Nothing under `.coco/` or `$COCO_HOME` should be committed. Model API keys never enter role cards, event logs, or the browser's plaintext view.

## Under the hood

- **Backend**: Python 3.11+, FastAPI + WebSocket, Pydantic v2, append-only JSONL event ledger, `httpx` model calls.
- **Frontend**: React 19 + Vite 8 + TypeScript 5.9, built into `src/coco/web/dist` and served by FastAPI.
- **Desktop**: PyInstaller single-file exe + pywebview (WebView2), optional `desktop` dependency.
- **Engine**: `RoomEngine` drives event projection, coco appraisals, role instances, approvals, task board, plan mode, compaction, and runtime context snapshots. See [`docs/design.md`](docs/design.md) for the full design and implementation notes.
- **Quality**: 137 pytest tests, ruff lint, TypeScript typecheck + production build, headless-browser end-to-end checks (legacy 32 + new 21 + real-workspace 6), and frozen-exe smoke tests in CI and releases.
- **Design ideas**: model configuration, credential references, protocol adapters, retry policy, tool pipeline, shared task board, compaction events, and plan mode are inspired by [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) (dsh). `CoCo_Agent` is an independent Python / FastAPI / React / pywebview implementation and does not use Cordis, TypeScript, or Electron.

## Project status & known limitations

- **Status**: v0.4.1 is usable for real local projects. The desktop app now uses the **CoCo_Agent** display brand (package, `coco` command, and exe filenames keep the `coco-agent` identifier). The release exe is for Windows x64 only and is not code-signed.
- **UI language**: the web UI copy is currently Chinese only; this README is bilingual. An English UI is not done yet.
- **Not yet implemented**: vector search (keyword search + read-by-id works), report export / budget controls, background auto-refresh of official model lists, cross-process config hot reload, session forks, image multimodal pipelines, and a full sandbox backend beyond presets / read-only pre-checks.
- **Role relationships**: every role currently reports to coco; multi-level reporting hierarchies are not configurable yet.
- **Single-machine focus**: local-first by design; there is no hosted multi-tenant server or desktop app for macOS/Linux in this repository.

## Development & testing

```bash
uv sync
uv run ruff check .
uv run pytest

cd web && npm install && npm run build     # tsc --noEmit + vite build
cd web && npm run dev                      # dev server with /api and /ws proxied to 127.0.0.1:8765

# Build the Windows desktop exe locally
uv sync --extra desktop
uv run python scripts/build_exe.py
# output: dist/vX.Y.Z/coco-agent-vX.Y.Z-windows-x64.exe
```

Releases: bump versions in `pyproject.toml`, `src/coco/__init__.py`, and `web/package.json`, commit, then push a tag like `v0.4.1`. The GitHub Actions `Release` workflow runs tests, builds the frontend, packages and smoke-tests the exe, and attaches it to the GitHub Release. Binaries are never committed.

## Documentation

- [`docs/design.md`](docs/design.md) — full design specification and implementation status / differences.
- [`docs/assets/`](docs/assets) — screenshots used in this README.
- [`examples/roles/`](examples/roles) — example role cards.
- [GitHub Releases](https://github.com/ArnoNum1/coco_agent/releases) — Windows exe downloads and release notes.

## License

MIT © 2026 ArnoNum1. See [LICENSE](LICENSE).

---

[English](README.md) · [简体中文](README.zh-CN.md)
