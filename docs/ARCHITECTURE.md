# Architecture

Single owner, local first (WSL), plain local processes, no Docker yet. Python 3.11+ backend (FastAPI), React + Vite frontend, served together on `0.0.0.0:8790`.

## Modules and boundaries

All cross-module types live in `backend/agent_factory/interfaces.py`. A module may import `interfaces` and its own files only; it talks to other modules through those types. Changing `interfaces.py` needs a line in this file's changelog below.

| Module | Owns | Exposes (via `interfaces`) | Consumes |
|---|---|---|---|
| `providers/` | Anthropic, OpenAI, Gemini, DeepSeek, Qwen, OpenRouter clients; prompt caching flags; key loading from `.local/settings.json` | `Provider` | — |
| `runtime/` | Executing `AgentSpec`s as local processes/asyncio tasks, handoffs, parallel branches + merge, retries, trace storage (SQLite `.local/factory.db`, 90-day purge), per-call context ceiling and compaction | `Agent`, `TraceEvent`, `RunContext` | `Provider`, `Tool`, `MemoryStore`, `BudgetGovernor` |
| `tools/` | Tool registry and permission ladder (L0 read, L1 sandbox write, L2 network allowlist, L3 external write with approval, L4 never); MCP, GitHub, web/browser, desktop control, SQL (read-only + mirror), Gmail, Slack, files | `Tool`, `ToolSpec` | — |
| `memory/` | Obsidian-compatible Markdown vault, mem0 extraction, LanceDB vectors (local bge-small embeddings by default), ingest (watched folder, connector sync), redaction (Presidio + detect-secrets) | `MemoryStore`, `MemoryHit` | `Provider` (optional embeddings) |
| `manager/` | Brief → blueprint, hiring/firing by eval score, task split, merge of parallel work, critic/debate step, approvals by email | `AgentSpec` lists (blueprints) | `Provider`, evals results |
| `evals/` | Case generation from the brief, real checks (tests, SQL ground truth, links), hillclimb, auto-promotion | scores per version | `TraceEvent`, runtime |
| `budget/` | 1B-token governor: build-phase pool (500M, no daily cap, ends Dec 18), then normal governor (reserve, daily allowance, per-brief and per-agent slices, thresholds, downshifts) | `BudgetGovernor`, `BudgetDecision` | `TraceEvent` usage |
| `scheduler/` | Cron schedules (run while the PC is on, catch up on start), local webhooks, inbound email, chat triggers | starts runs | runtime |
| `api/` | FastAPI routes, SSE stream of `TraceEvent`s, settings, serving `frontend/dist` | HTTP | all of the above |
| `frontend/` | React UI (dark + light), agent graph editor (React Flow) | — | `api/` only |

## How a run flows

1. `api` receives a brief (chat, webhook, email or schedule via `scheduler`).
2. `manager` turns it into a blueprint (`AgentSpec[]` + edges + triggers + success criteria) and asks the owner to approve.
3. `evals` generates cases from the success criteria.
4. `runtime` executes the team. Before every LLM call it asks `budget.check(...)`; it recalls from `memory`, calls tools through the permission ladder, and emits `TraceEvent`s.
5. `budget.record` and `evals` consume the events; `manager` hires/fires and `evals` auto-promotes better versions.
6. `api` streams events to the UI; approvals and alerts go to the owner by email.

## Rules every module follows

- Ponytail (`rules/ponytail/AGENTS.md`, MIT) for all code, by humans and by the factory's coding agents.
- Secrets only in `.local/` (gitignored). Never log keys, prompts with secrets, or personal data.
- Each module ships one smoke test in `tests/`.

## Interface changelog

- 2026-12-11: initial contracts (Provider, Tool, Agent, TraceEvent, MemoryStore, BudgetGovernor).
- 2026-12-11 (core): all additive with defaults. `Message.tool_calls` (assistant turns that requested tools, needed to replay history to vendors); `Usage.cost_usd` (filled by providers); `Provider.chat(..., on_text=)` streaming callback; `BudgetDecision.downshift`; `BudgetGovernor.open_brief(run_id, tokens=0, slices=None)` (manager sets a brief's budget and per-agent slices; run_id is the brief's run); event type `compact`.
- 2026-12-11 (manager): conventions, no type changes. An `Agent.run` stream ends with one `run.end` event carrying `data["output"]` (str) on success or `data["error"]` on failure; the Manager treats a missing `run.end` as a failure. The Manager gets runnable agents through an injected `hire(AgentSpec) -> Agent` callable (runtime provides it) and calls `open_brief` once per brief. Whoever emits an event with `usage` calls `budget.record` on it: runtime for agent events, manager for its own plan/merge/debate calls. Agents re-hired mid-run (ids ending `r`, or `<id>.<sub-id>` after a re-plan) are not in the `open_brief` slices.
- 2026-12-11 (scheduler/evals): wiring for api/, no type changes. `Scheduler(run)` takes `run(brief, source) -> Awaitable` that runs a brief to completion (source: `chat`, `schedule`, `schedule.catchup`, `long_running`, `webhook:<name>`, `email`); call `asyncio.create_task(scheduler.serve())` on startup. `app.include_router(make_router(scheduler))` adds local-only `POST /api/triggers/chat`, `POST /api/hooks/{name}`, `GET/POST /api/schedules`, `DELETE /api/schedules/{id}`. `Gmail()` (creds in `.local/gmail.json`, `python -m agent_factory.scheduler.gmail login`) gives `notify` for `Manager(notify=)`, `approve` for `RunContext.approve`, `alert_hook` for the budget governor's `alert_hooks`, and `poll_trigger(run)` for `[agent]` emails from the owner. `evals.judge_scorer(provider, model)` is the `Manager(scorer=)`; `evals.hillclimb` uses `Blueprint.to_dict()` configs.
