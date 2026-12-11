# Agent Factory

Type any brief ("build me X"). A manager agent hires a team, drafts a blueprint, builds the agents, evaluates and improves them, runs them with full traces, and deploys them on schedules. Local first, single owner.

Status: **golden-path clickable mock** (scripted data, no model calls) plus the module skeleton for the real build. Deadline Dec 18.

## Run

```bash
scripts/setup.sh        # venv + npm install + UI build (Node 20+, Python 3.11+)
scripts/run.sh          # http://localhost:8790
.venv/bin/pytest        # smoke tests
```

UI dev with hot reload: `cd frontend && npm run dev` (proxies `/api` to :8790).

## Layout

```
backend/agent_factory/
  interfaces.py   shared contracts (Provider, Tool, Agent, TraceEvent, MemoryStore, BudgetGovernor)
  api/            FastAPI + mock session        providers/  model vendors
  runtime/        runs, handoffs, traces         tools/      tools + permission ladder
  memory/         vault, mem0, LanceDB           manager/    CEO agent, hiring, critic
  evals/          evals, hillclimb, promotion    budget/     token governor
  scheduler/      cron, webhooks, email triggers
frontend/         React + Vite UI (React Flow graph editor)
rules/ponytail/   Ponytail ruleset loaded into every coding agent
tests/            smoke tests
docs/ARCHITECTURE.md  module boundaries and how modules talk
```

Module boundaries: each module imports only `interfaces.py` and its own files. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Secrets

Model API keys are entered only in the Settings screen and saved to `.local/settings.json` (gitignored, mode 600). The API returns only the last 4 characters.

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

Demo data: [Chinook sample DB](https://github.com/lerocha/chinook-database) (MIT), a fork of [vercel/commerce](https://github.com/vercel/commerce) (MIT), public web pages.
