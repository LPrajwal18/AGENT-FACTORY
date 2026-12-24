# UI ↔ API contract

The UI loads `GET /api/session` (scripted mock) first, then asks each live endpoint below. Any section whose endpoint answers `2xx` JSON replaces the mock section; anything else keeps the mock. The sidebar shows a green dot on screens that are live. After a restart, brief screens answer 200 with the last persisted team or an empty live payload so they do not keep the mock.

Shapes: each live endpoint returns **the same shape as that key in `/api/session`** (see `backend/agent_factory/api/mock_session.py`), or a module's native shape plus an adapter in `frontend/src/live.js` (the budget screen already adapts `BudgetGovernor.snapshot()` as is). Missing fields fall back to mock values only where an adapter says so.

| Session key | Live endpoint | Owner module | Screen |
|---|---|---|---|
| `team` | `GET /api/team` | manager | Team & graph |
| `blueprint` | `GET /api/blueprint` | manager | Blueprint |
| `build` | `GET /api/build` | manager/runtime | Build |
| `evals` | `GET /api/evals` | evals | Evaluate |
| `trace` | `GET /api/runs/latest` | runtime | Run & observe |
| `outputs` | `GET /api/outputs` | runtime | Outputs |
| `budget` | `GET /api/budget` | budget (`BudgetGovernor.snapshot()`) | Budget + budget line |
| `memory` | `GET /api/memory` | memory | Memory |
| `data` | `GET /api/data` | memory | Data |
| `schedules` | `GET /api/schedules` | scheduler | Schedules |
| `fleet` | `GET /api/fleet` | runtime/evals | Deploy & fleet |

Actions (UI calls these when they exist, otherwise shows a mock toast):

| Action | Endpoint |
|---|---|
| Start factory from a brief | `POST /api/briefs {"text": str}` → `{"session_id": str}` |
| Approve / deny a gate | `POST /api/approvals/{id} {"approved": bool}` |
| Approve blueprint | `POST /api/blueprint/approve` |
| Upload files into memory (Data, Memory) | `POST /api/data/upload` multipart `files` → `{saved, indexed, error?}` |
| Edit the team graph before approval | `POST /api/blueprint/edit {"add_role"?: str, "edges"?: [[from, to]]}` → team |
| Roll back a version | `POST /api/fleet/{team}/rollback {"version": str}` |
| Live trace stream | `GET /api/runs/{run_id}/events` (SSE of `TraceEvent`) |

Already live: `GET /api/health`, `GET /api/providers`, `GET|POST /api/settings`. Settings body: `{provider, model, api_key?, watch_folder?, embeddings?: "local"|"provider"}`. `GET /api/settings` may include `gemini_connected`; it never returns a token. `GET /api/health` is `live` when a key or Gemini Google sign-in is saved. `AGENT_FACTORY_PUBLIC_DEMO=1` lets a public demo URL start, edit, approve, and cancel briefs on the saved model key. Settings, connectors, Gemini sign-in, uploads, budget, fleet, and company changes stay local-only.

Router routes. "Local" routes answer 403 unless the request comes from this machine.

| Area | Route | Notes |
|---|---|---|
| Company (team) | `GET /api/team` | brief team, plus `org`, `roster`, `hiring_log` merged from the company |
| | `GET /api/team/org` | `{agents, edges}`: CEO plus roster by role |
| | `GET /api/team/roster[?status=active\|benched\|fired]` | employees with rank, version, score, success rate, cost per success, skills, memory scope |
| | `GET /api/team/log[?limit=100]` | hiring log, newest first: hire, promote, retrain, bench, unbench, fire, replace, each with a reason |
| | `GET /api/team/employees/{id}` | one employee with prompt versions and log |
| | `POST /api/team/review` | local; runs a performance review now, returns the decisions |
| | `POST /api/team/employees/{id}/bench\|unbench\|fire` | local; owner override, logged |
| Fleet | `GET /api/fleet[?team=]` | deployed teams with versions, health and run stats |
| | `GET /api/fleet/{id}` | one team |
| | `POST /api/fleet/deploy {"template": str, "brief"?: str} \| {"blueprint": {...}}` | local; optional `name`, `cron`, `long_running`; 201 |
| | `POST /api/fleet/{id}/rollback {"version": str}` | local |
| | `POST /api/fleet/{id}/run` | local; 202 |
| | `POST /api/fleet/{id}/pause`, `POST /api/fleet/{id}/resume` | local |
| Connectors | `GET /api/connectors` | local; `{connectors, sync_sources}` |
| | `GET /api/connectors/{id}/check` | local; live credential check |
| | `POST /api/connectors/github {"token": str}`, `POST /api/connectors/slack {"token": str}` | local; token is verified before it is saved |
| | `POST /api/connectors/google/client {"client_id", "client_secret"}` | local; returns `redirect_uri` |
| | `GET /api/connectors/google/start` → `GET /api/connectors/google/callback` | local; OAuth consent, returns to Settings |
| | `DELETE /api/connectors/{id}` | local |
| | `POST /api/connectors/sync-sources {"github"?, "gmail"?, "drive"?, "sql"?}` | local; replaces the sync sources |
| | `POST /api/connectors/sync` | local; sync now (when memory is configured) |
| Gemini login | `GET /api/gemini` | local; account, project, owner; never a token |
| | `POST /api/gemini/client {"project_id", "owner_email"?, "client_id"?, "client_secret"?}` | local; client may reuse the Connectors Google OAuth client |
| | `GET /api/gemini/start` → `GET /api/gemini/callback` | local; official Gemini API OAuth, returns to Settings |
| | `DELETE /api/gemini` | local; keeps project and OAuth client |
