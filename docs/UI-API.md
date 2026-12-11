# UI ↔ API contract

The UI loads `GET /api/session` (scripted mock) first, then asks each live endpoint below. Any section whose endpoint answers `2xx` JSON replaces the mock section; anything else keeps the mock. The sidebar shows a green dot on screens that are live.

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
| Roll back a version | `POST /api/fleet/{team}/rollback {"version": str}` |
| Live trace stream | `GET /api/runs/{run_id}/events` (SSE of `TraceEvent`) |

Already live: `GET /api/health`, `GET /api/providers`, `GET|POST /api/settings`.
