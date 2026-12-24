# Agent Factory

Type a brief ("every Monday, send me a digest of what our competitors shipped"). A CEO agent plans a team, staffs it
from a persistent company of agent employees, runs them in parallel with a critic that debates the result, grades the
output with real evals, improves the agents on its own, and deploys the team on a schedule, with every token, tool call
and handoff traced. Local first, single owner, your own model key.

![Brief screen](docs/img/brief.png)

## Beyond a coding agent

Claude Code and Codex are excellent single agents working in one repo for one session. Agent Factory is the layer
above: it builds and runs *teams* of agents, keeps them around, and holds them accountable.

| | Single coding agent | Agent Factory |
|---|---|---|
| Who does the work | one agent | a team hired per brief (coding, research, data, support, browser, sales, QA, monitor, product, designer) |
| Between tasks | forgets | **AI company**: a roster of employees with rank, prompt versions, skills, memory, eval score and cost per success; staffed from the roster first, hires only when needed |
| Quality | the agent's own judgement | **critic + debate** on every run, then **evals** with real checks (tests, SQL results, live links, required text, LLM judge) |
| Getting better | you edit the prompt | **self-improvement**: hillclimbs blueprints against evals (spend capped at 15% of the brief, stops after 3 non-improving tries), promotes only on a higher score, keeps every version for rollback |
| People management | — | **performance reviews** promote, retrain, bench or fire employees on scores and cost, every decision logged with its reason |
| Lifetime | one session | **long-running fleet**: deployed teams with versions, cron and long-running schedules, health, crash recovery, rollback |
| Visibility | a transcript | **observability**: one timeline of every LLM call, tool call, handoff, critic and debate step, with replay, per-agent tokens and cost, 90-day traces |
| Spend | per session | **budget governor**: per-brief caps, per-agent slices, burn-rate downshift (fewer parallel agents, skip extra critic rounds), alerts at 50/80/95% |
| Risky actions | ask per command | **permission ladder** per role (read → write → external write with owner approval); emails, posts and pushes wait for you |

| Company: org chart, roster, hiring log | Run: every step on one timeline |
|---|---|
| ![Company org chart](docs/img/company-org-chart.png) | ![Run trace](docs/img/run-trace.png) |
| **Evaluate: real checks and self-improvement** | **Deploy: fleet with versions and schedules** |
| ![Evaluate](docs/img/evaluate.png) | ![Deploy and fleet](docs/img/deploy-fleet.png) |

## Quickstart

Needs Python 3.11+ and Node 20+.

```bash
scripts/start.sh        # installs on first run, builds the UI, serves API + UI + scheduler on http://localhost:8790
```

Open **Settings**, pick a provider (Anthropic, OpenAI, Gemini, DeepSeek, Qwen, OpenRouter) and a model, and paste
your key. It is saved to `.local/settings.json` (gitignored, mode 600); the API only ever shows its last 4
characters. For Gemini you can also **Sign in with Google** on your Cloud project: that uses the official Gemini
API on that project, locked to the first Google account that signs in. A Gemini app or AI Pro / Ultra
subscription is not used. Then type a brief on the **Brief** screen.

Without a key the UI runs on scripted data, and the whole golden path runs offline:

```bash
scripts/demo.sh         # brief → blueprint → approve → run → critic/debate → eval → deploy → schedule, token/cost totals
                        # runs again on your real model (hard 200k-token cap) once a key is saved
.venv/bin/python scripts/real_smoke.py   # one small real brief end to end, never prints the key
.venv/bin/pytest -q                      # offline test suite
```

Or from Python:

```python
from agent_factory import Agent, Team, tool
```

See `examples/` (research digest, team launch, custom tool agent).

## Architecture

```mermaid
flowchart LR
    UI["React UI<br/>(Vite, React Flow)"] -->|REST + SSE| API["api/<br/>FastAPI"]
    API --> CO["company.py<br/>roster · reviews · hiring log"]
    API --> FL["fleet.py<br/>deploy · versions · rollback"]
    CO --> MG["manager/<br/>CEO: plan · staff · parallel waves<br/>critic + debate · re-plan"]
    FL --> CO
    MG --> RT["runtime/<br/>agent loop · retries · compaction<br/>traces + replay"]
    RT --> TL["tools/<br/>files · shell · web · GitHub · SQL<br/>Google · Slack · browser · desktop · MCP"]
    RT --> PR["providers/<br/>Anthropic · OpenAI-compatible"]
    RT --> ME["memory/<br/>LanceDB + Obsidian vault<br/>facts · redaction"]
    MG --> EV["evals/<br/>real checks · judge<br/>hillclimb · version history"]
    BG["budget/<br/>governor"] -. caps every call .- RT
    BG -. caps .- MG
    SC["scheduler/<br/>cron · webhooks · email<br/>approvals · alerts"] --> FL
```

Each module imports only `interfaces.py` (shared contracts: `Provider`, `Tool`, `Agent`, `TraceEvent`,
`MemoryStore`, `BudgetGovernor`) and its own files; `api/`, `company.py`, `fleet.py` and `sdk.py` compose them.
Details and the change log: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). UI ↔ API routes:
[docs/UI-API.md](docs/UI-API.md).

```
backend/agent_factory/
  interfaces.py   shared contracts          company.py  persistent agent org
  api/            FastAPI routes + SSE      fleet.py    deployed teams
  manager/        CEO, roles, templates     sdk.py      Agent / Team / @tool
  runtime/        agent loop, traces        evals/      checks, judge, hillclimb
  tools/          tools + permission ladder memory/     vector + vault memory
  providers/      model vendors             budget/     token governor
  scheduler/      cron, webhooks, email
frontend/         React + Vite UI
rules/ponytail/   coding rules loaded into every coding agent
scripts/          start, setup, demo, real smoke test
tests/            offline tests (scripted FakeProvider, no network)
```

## Open-source building blocks

| Purpose | Project | License |
|---|---|---|
| Coding rules for agents | [Ponytail](https://github.com/DietrichGebert/ponytail) (vendored `rules/ponytail/`) | MIT |
| Memory vault format | [basic-memory](https://github.com/basicmachines-co/basic-memory) (Obsidian-compatible Markdown) | AGPL-3.0 (format only; use as a separate process if adopted) |
| Memory extraction + recall | [mem0](https://github.com/mem0ai/mem0) | Apache-2.0 |
| Alternative agent memory | [Letta](https://github.com/letta-ai/letta) | Apache-2.0 |
| Temporal knowledge graph (optional) | [Graphiti](https://github.com/getzep/graphiti) | Apache-2.0 |
| Vector store | [LanceDB](https://github.com/lancedb/lancedb) | Apache-2.0 |
| Alternative vector store | [Chroma](https://github.com/chroma-core/chroma) | Apache-2.0 |
| Local embeddings | [sentence-transformers](https://github.com/UKPLab/sentence-transformers) + bge-small-en-v1.5 | Apache-2.0 / MIT |
| PII redaction | [Presidio](https://github.com/microsoft/presidio) | MIT |
| Secret detection | [detect-secrets](https://github.com/Yelp/detect-secrets) | Apache-2.0 |
| Prompt compression | [LLMLingua](https://github.com/microsoft/LLMLingua) | MIT |
| Graph editor | [React Flow](https://github.com/xyflow/xyflow) | MIT |
| API / UI | FastAPI, React, Vite | MIT |

Demo data: [Chinook sample DB](https://github.com/lerocha/chinook-database) (MIT), a fork of
[vercel/commerce](https://github.com/vercel/commerce) (MIT), public web pages.
