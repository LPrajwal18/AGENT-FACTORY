"""Live routes backed by the real modules (docs/UI-API.md). Each returns its session key's shape from
`mock_session.py`; routes answer 404 until there is real data, so the UI keeps the mock for that screen.

Single owner: one factory session at a time. Approvals wait in memory until the owner answers.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import providers
from ..budget import Governor
from ..evals import History, generate, hillclimb, judge_scorer, llm_mutator, score
from ..interfaces import TraceEvent
from ..manager import Blueprint, Manager, plan
from ..memory import LocalMemory, purge_traces, redact
from ..runtime import TraceStore, hirer, record, replay
from ..scheduler import Gmail, Scheduler, make_router
from ..tools import default_registry
from ..tools import base as tools_base
from ..tools.base import settings as tool_settings
from ..tools.computer import close_browser
from ..tools.ingest import INGESTABLE, watch

ROOT = Path(__file__).resolve().parents[3]
KIND = {"product": "pm"}  # role -> UI agent kind where they differ
COLOR = {"manager": "#8b5cf6", "pm": "#06b6d4", "data": "#14b8a6", "research": "#22c55e", "designer": "#ec4899",
         "coding": "#f59e0b", "qa": "#ef4444", "sales": "#3b82f6", "monitor": "#64748b", "browser": "#a3a3a3",
         "critic": "#e11d48", "support": "#0ea5e9"}
SPAN = {"llm": "llm", "compact": "llm", "tool": "tool", "plan": "plan", "memory.recall": "memory", "retry": "retry",
        "error": "retry", "parallel.start": "handoff", "handoff": "handoff", "parallel.merge": "merge",
        "critic": "critic", "debate": "debate", "approval.request": "approval", "budget.downshift": "plan"}

router = APIRouter(prefix="/api")


def now_ms() -> int:
    return int(time.time() * 1000)


class Metered:
    """Provider wrapper for calls made outside an agent (planning, eval cases, judging) so they count on the budget."""

    def __init__(self, inner, emit: Callable[[TraceEvent], None], run_id: str, agent_id: str):
        self.inner, self.emit, self.run_id, self.agent_id, self.id = inner, emit, run_id, agent_id, inner.id

    async def chat(self, messages, **kw):
        t0 = now_ms()
        res = await self.inner.chat(messages, **kw)
        self.emit(TraceEvent(self.run_id, "llm", self.agent_id, now_ms(), name=self.agent_id, dur_ms=now_ms() - t0,
                             usage=res.usage))
        return res

    async def embed(self, texts, **kw):
        return await self.inner.embed(texts, **kw)


def read_settings() -> dict:
    path = providers.settings_path()
    try:
        return json.loads(path.read_text()) if path.exists() else {}
    except json.JSONDecodeError:
        return {}


def load_gmail(path: Path) -> Gmail | None:
    """Gmail is optional: without `.local/gmail.json` (or with an incomplete one) the app runs without email."""
    try:
        return Gmail(path)
    except (OSError, KeyError, ValueError):
        return None


class Factory:
    def __init__(self, local_dir: Path):
        local_dir.mkdir(parents=True, exist_ok=True)
        self.db = db = local_dir / "factory.db"
        self.dir, self.store, self.governor, self.history = local_dir, TraceStore(db), Governor(db), History(db)
        self.memory = LocalMemory(local_dir / "memory")
        self.registry = default_registry(self.memory)
        self.gmail = load_gmail(local_dir / "gmail.json")
        if self.gmail:
            self.governor.alert_hooks.append(self.gmail.alert_hook)
        self.scheduler = Scheduler(self.run_brief, db)
        self.session: dict[str, Any] | None = None
        self.approvals: dict[str, dict[str, Any]] = {}
        self.subs: dict[str, set[asyncio.Queue]] = {}  # run_id -> SSE listeners for streamed text
        self.watcher: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()

    def emit(self, ev: TraceEvent) -> None:
        self.governor.record(ev)
        self.store.append(ev)

    def spawn(self, coro) -> asyncio.Task:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def start(self) -> None:
        """Background work for the app's lifetime: schedules, daily trace purge, email triggers."""
        self.spawn(self.scheduler.serve())
        self.spawn(self.purge_daily())
        if self.gmail:
            self.spawn(self.gmail.poll_trigger(self.run_brief))
        self.watch(read_settings().get("watch_folder") or "")

    def watch(self, folder: str) -> None:
        """Index a local folder into memory and keep it indexed (setting `watch_folder`); "" stops watching."""
        if self.watcher:
            self.watcher.cancel()
            self.watcher = None
        if folder and Path(folder).expanduser().is_dir():
            self.watcher = self.spawn(watch(Path(folder).expanduser(), self.memory))

    def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()

    async def purge_daily(self) -> None:
        while True:
            await asyncio.to_thread(purge_traces, self.db, 90, screenshots_root=self.dir / "runs")
            await asyncio.sleep(86_400)

    async def approve(self, action: str, detail: dict) -> bool:
        """RunContext.approve: the first answer wins, from the UI or (when logged in) an emailed APPROVE/DENY."""
        aid = "ap_" + uuid.uuid4().hex[:8]
        fut = asyncio.get_running_loop().create_future()
        self.approvals[aid] = {"id": aid, "action": action, "detail": detail, "future": fut, "ts": now_ms()}
        def relay(t: asyncio.Task) -> None:
            if not fut.done() and not t.cancelled() and t.exception() is None:
                fut.set_result(t.result())

        mail = self.spawn(self.gmail.approve(action, detail)) if self.gmail else None
        if mail:
            mail.add_done_callback(relay)
        try:
            return bool(await fut)
        finally:
            self.approvals.pop(aid, None)
            if mail:
                mail.cancel()

    def new_session(self, brief: str, source: str) -> dict:
        self.session = {"id": "ses_" + uuid.uuid4().hex[:8], "brief": brief, "source": source, "status": "planning",
                        "started": now_ms(), "log": []}
        self.log(self.session, "info", "factory", f"Brief received from {source}: {brief[:120]}")
        return self.session

    @staticmethod
    def log(s: dict, level: str, src: str, msg: str) -> None:
        """Build log line for the Build screen (GET /api/build, streamed by /api/build/events)."""
        s["log"].append({"t": datetime.now().strftime("%H:%M:%S"), "level": level, "src": src, "msg": msg})

    def on_delta(self, run_id: str, agent_id: str, text: str) -> None:
        for q in self.subs.get(run_id, ()):
            q.put_nowait({"run_id": run_id, "agent_id": agent_id, "text": text})

    async def run_brief(self, brief: str, source: str) -> dict:
        """Scheduler/email/chat triggers: plan and run without waiting for blueprint approval (full autonomy)."""
        s = self.new_session(brief, source)
        await self.plan(s)
        if s["status"] == "awaiting approval":
            s["status"] = "running"
            await self.run(s)
        return s

    async def plan(self, s: dict) -> None:
        try:
            provider, model = providers.from_settings()
            self.log(s, "step", "manager", f"Planning with {provider.id} · {model}")
            bp, _ = await plan(s["brief"], Metered(provider, self.emit, s["id"], "manager"), model)
            s.update(blueprint=bp, status="awaiting approval")
            self.log(s, "ok", "manager", f"Blueprint bp-{bp.version}: {len(bp.agents)} agents, {len(bp.edges)} handoffs, "
                                         f"{len(bp.success_criteria)} success criteria, budget {bp.budget:,} tokens")
        except Exception as e:
            s.update(status="failed", error=str(e))
            self.log(s, "err", "manager", f"Planning failed: {e}")

    def manager(self, provider, model: str) -> Manager:
        hire = hirer(provider, model, tools=list(self.registry.tools.values()), budget=self.governor,
                     memory=self.memory, on_delta=self.on_delta)
        return Manager(provider, model, hire, budget=self.governor, approve=self.approve,
                       notify=self.gmail.notify if self.gmail else None,
                       scorer=judge_scorer(provider, model), workspace=str(self.dir / "runs"))  # Manager charges scorer tokens

    async def execute(self, s: dict | None, provider, model: str, bp: Blueprint) -> tuple[str, str | None, str, int]:
        """One Manager run of a blueprint, stored and charged. Returns (output, error, run_id, tokens)."""
        out, err, run_id, used = "", None, "", 0
        async for ev in record(self.manager(provider, model).run(bp.brief, bp), self.store):
            used += ev.usage.total if ev.usage else 0
            if ev.agent_id == "manager" and ev.type == "run.start":
                run_id = ev.run_id
                if s is not None:
                    s["run_id"] = run_id
            if s is not None and ev.type == "plan" and ev.name in ("hire", "fire", "replan"):
                self.log(s, "step", ev.agent_id, f"{ev.name}: {ev.data.get('name') or ev.data.get('role') or ev.data}")
            if ev.agent_id == "manager" and ev.type == "run.end":
                out, err = ev.data.get("output", ""), ev.data.get("error")
                await close_browser(ev.run_id)  # one browser per run, shared by its agents
        return out, err, run_id, used

    async def run(self, s: dict) -> None:
        bp = s["blueprint"]
        try:
            provider, model = providers.from_settings()
            judged = Metered(provider, self.emit, s["id"], "evals")
            levels = sorted({t.spec.level for t in self.registry.tools.values()})
            self.log(s, "info", "tools", f"{len(self.registry.tools)} tools on the permission ladder (levels {levels})")
            self.log(s, "info", "memory", f"Vault {self.memory.vault.root} · recall on for every agent")
            self.log(s, "info", "email", "Gmail connected: approvals and alerts by email" if self.gmail
                     else "Gmail not connected: approvals in the UI only")
            out, err, run_id, _ = await self.execute(s, provider, model, bp)
            s.update(output=out, error=err)
            self.log(s, "err" if err else "ok", "manager", f"Run {run_id} " + (f"failed: {err}" if err else "finished"))
            s["status"] = "failed" if err else "evaluating"
            cases, _ = await generate(s["brief"], bp.success_criteria, judged, model)
            sql = self.registry.tools.get("sql_query")
            ws = str(self.dir / "runs" / run_id)
            rep = await score(cases, out, workspace=ws, provider=judged, model=model, sql_tool=sql)
            s["report"] = rep
            self.log(s, "step", "evals", f"{len(cases)} eval cases · baseline score {rep.score:.2f}")
            if not err:
                s["status"] = "improving"

                async def rerun(cfg: dict) -> tuple[str, int]:
                    try:
                        o, e, rid, used = await self.execute(None, provider, model, Blueprint.from_dict(cfg))
                    except Exception as e:  # a mutated config that does not load scores zero, never crashes the loop
                        self.log(s, "warn", "hillclimb", f"candidate rejected: {e}")
                        return "", 0
                    self.log(s, "step", "hillclimb", f"candidate run {rid}" + (f" failed: {e}" if e else ""))
                    return o, used

                res = await hillclimb(s["id"], bp.to_dict(), rerun, cases, brief_budget=bp.budget, history=self.history,
                                      mutate=llm_mutator(Metered(provider, self.emit, s["id"], "hillclimb"), model),
                                      provider=judged, model=model, workspace=ws, baseline=rep, sql_tool=sql)
                s.update(version=res.version, score=res.score)
                if res.config != bp.to_dict():
                    s["blueprint"] = Blueprint.from_dict(res.config)
                self.log(s, "ok", "hillclimb", f"{res.rounds} rounds, {res.spent:,} tokens, stopped on {res.stop}; "
                                               f"promoted v{res.version} at {res.score:.2f}")
            else:
                s["version"] = self.history.record(s["id"], bp.to_dict(), rep.score, promote=True)
            s["status"] = "failed" if err else "done"
        except Exception as e:
            s.update(status="failed", error=str(e))
            self.log(s, "err", "factory", f"Failed: {e}")
            return
        if s.get("output"):  # long-term memory: durable facts from the result, extraction charged to the budget
            self.memory.extractor, self.memory.model = Metered(provider, self.emit, s["id"], "memory"), model
            try:
                await self.memory.add(f"Brief: {s['brief']}\n\nResult: {s['output']}", source=s["run_id"])
            except Exception as e:  # memory deps missing or embedder offline: the run itself still succeeded
                s["memory_error"] = f"{type(e).__name__}: {e}"


_factory: Factory | None = None


def factory() -> Factory:
    global _factory
    if _factory is None:
        _factory = Factory(Path(os.environ.get("AGENT_FACTORY_LOCAL_DIR", ROOT / ".local")))
    return _factory


class _LazyScheduler:
    """make_router needs a scheduler at import; the real one is created with the factory on first use."""

    def __getattr__(self, name: str):
        return getattr(factory().scheduler, name)


scheduler_router = make_router(_LazyScheduler())


def session(*keys: str) -> dict:
    s = factory().session
    if not s or any(s.get(k) is None for k in keys):
        raise HTTPException(404, "no live data yet")
    return s


# --- budget -------------------------------------------------------------

@router.get("/budget")
async def budget() -> dict:
    return factory().governor.snapshot()


class BudgetIn(BaseModel):
    days: int | None = None
    unlock_reserve: bool | None = None


@router.post("/budget/settings")
async def budget_settings(body: BudgetIn) -> dict:
    if body.days is not None and not 1 <= body.days <= 365:
        raise HTTPException(400, "days must be 1..365")
    factory().governor.configure(days=body.days, unlock_reserve=body.unlock_reserve)
    return factory().governor.snapshot()


# --- brief, blueprint, team ---------------------------------------------

class BriefIn(BaseModel):
    text: str


@router.post("/briefs")
async def start_brief(body: BriefIn) -> dict:
    f = factory()
    if not body.text.strip():
        raise HTTPException(400, "empty brief")
    if f.session and f.session["status"] in ("planning", "running", "evaluating", "improving"):
        raise HTTPException(409, "a brief is already in progress")
    try:
        providers.from_settings()
    except LookupError as e:
        raise HTTPException(400, str(e))
    s = f.new_session(body.text.strip(), "ui")
    f.spawn(f.plan(s))
    return {"session_id": s["id"]}


@router.get("/briefs/current")
async def current_brief() -> dict:
    s = session()
    return {k: s.get(k) for k in ("id", "brief", "status", "run_id", "error", "version")}


@router.post("/blueprint/approve")
async def approve_blueprint() -> dict:
    f, s = factory(), session("blueprint")
    if s["status"] == "awaiting approval":
        s["status"] = "running"
        f.spawn(f.run(s))
    return {"session_id": s["id"], "status": s["status"]}


@router.get("/blueprint")
async def blueprint() -> dict:
    s = session("blueprint")
    bp = s["blueprint"]
    names = {a.id: a.name for a in bp.agents}
    levels = {0: "Read", 1: "Sandbox write", 2: "Network (allowlist)", 3: "External write", 4: "Never"}
    return {
        "version": f"bp-{bp.version}",
        "triggers": [{"type": t["type"], "detail": t.get("cron") or t["type"], "enabled": True} for t in bp.triggers],
        "memory": [{"layer": "Short-term", "detail": "Per-agent context, 32k target, rolling summaries", "lib": "built-in"}]
                  + [{"layer": "Long-term (per agent)", "detail": "Facts extracted after each run", "lib": "mem0 + LanceDB"}] * bp.memory.get("long_term", False)
                  + [{"layer": "Team knowledge base", "detail": "Markdown vault", "lib": "basic-memory format"}] * bp.memory.get("shared", False),
        "permissions": [{"level": lv, "name": levels[lv], "desc": "",
                         "agents": [names[a] for a, m in bp.permissions.items() if m >= lv],
                         "approval": lv >= 3} for lv in range(5)],
        "success": bp.success_criteria,
        "budget": {"cap": bp.budget, "alert": 0.8, "max_steps": 20, "max_wall_minutes": 60},
    }


@router.get("/team")
async def team() -> dict:
    s = session("blueprint")
    bp = s["blueprint"]
    fired = {ev.agent_id for _, ev in factory().store.events(s.get("run_id") or "")
             if ev.type == "plan" and ev.name == "fire"}
    depth: dict[str, int] = {}
    for a in bp.agents:  # longest chain of `after` edges decides the row
        depth[a.id] = 1 + max([depth.get(f, 0) for f, t in bp.edges if t == a.id] or [0])
    critic_row = max(depth.values()) + 1
    rows: dict[int, int] = {}
    agents = [{"id": "manager", "name": "Manager", "role": "CEO / Manager", "kind": "manager", "color": COLOR["manager"],
               "why": "Plans the team, merges results, owns budget and approvals.", "tools": [], "x": 420, "y": 0}]
    for a in bp.agents:
        row = critic_row if a.role == "critic" else depth[a.id]
        col = rows[row] = rows.get(row, -1) + 1
        kind = KIND.get(a.role, a.role)
        agents.append({"id": a.id, "name": a.name, "role": a.role.title(), "kind": kind, "color": COLOR.get(kind, "#64748b"),
                       "why": bp.tasks.get(a.id, ""), "tools": a.tools, "x": 140 + col * 240, "y": row * 150,
                       **({"status": "fired", "badge": "fired"} if a.id in fired else {})})
    edges = [{"id": f"e{i}", "source": f, "target": t, "label": "handoff", "kind": "handoff"} for i, (f, t) in enumerate(bp.edges)]
    roots = [a.id for a in bp.agents if a.role != "critic" and not any(t == a.id for _, t in bp.edges)]
    edges += [{"id": f"m{i}", "source": "manager", "target": r, "label": "task", "kind": "parallel" if len(roots) > 1 else "handoff"}
              for i, r in enumerate(roots)]
    edges += [{"id": f"c{a.id}", "source": a.id, "target": "manager", "label": "review", "kind": "debate"}
              for a in bp.agents if a.role == "critic"]
    return {"agents": agents, "edges": edges, "not_hired": []}


# --- runs, traces, approvals ------------------------------------------------

def _span(seq: int, ev: TraceEvent, t0: int) -> dict:
    u = ev.usage
    name = ev.name or ev.type
    if ev.type == "tool":
        name = f"{ev.name} {json.dumps(ev.data.get('args', {}))[:80]}"
    elif ev.type in ("error", "retry"):
        name = f"{ev.type}: {ev.data.get('error', '')}"[:120]
    elif ev.type == "plan" and ev.data.get("text"):
        name = ev.data["text"][:120]
    span = {"id": f"s{seq}", "agent": ev.agent_id, "type": SPAN[ev.type], "name": name, "start": ev.ts_ms - ev.dur_ms - t0,
            "dur": ev.dur_ms, "cost": round(u.cost_usd, 4) if u else 0.0, "tokens": u.total if u else 0}
    if u:
        span["ctx"] = u.input_tokens
    if ev.type == "memory.recall":
        span["recall"] = [h["source"] for h in ev.data.get("hits", [])]
    return span


@router.get("/runs")
async def runs() -> list:
    return factory().store.runs()


@router.get("/runs/latest")
async def latest_run() -> dict:
    f = factory()
    run_id = (f.session or {}).get("run_id") or next((r["run_id"] for r in f.store.runs(1)), None)
    events = f.store.events(run_id) if run_id else []
    if not events:
        raise HTTPException(404, "no runs yet")
    t0 = events[0][1].ts_ms
    evs = [e for _, e in events]
    pending = next(iter(f.approvals.values()), None)
    return {
        "run_id": run_id,
        "started": datetime.fromtimestamp(t0 / 1000).strftime("%Y-%m-%d %H:%M:%S"),
        "totals": {"cost": round(sum(e.usage.cost_usd for e in evs if e.usage), 4),
                   "tokens": sum(e.usage.total for e in evs if e.usage),
                   "wall": f"{(evs[-1].ts_ms - t0) // 60000}m {(evs[-1].ts_ms - t0) // 1000 % 60}s",
                   "llm_calls": sum(e.type == "llm" for e in evs), "tool_calls": sum(e.type == "tool" for e in evs),
                   "handoffs": sum(e.type in ("parallel.start", "handoff") for e in evs)},
        "spans": [_span(seq, ev, t0) for seq, ev in events if ev.type in SPAN],
        "approval": pending and {"id": pending["id"], "agent": "", "action": pending["action"], "level": 3,
                                 "title": pending["action"], "repo": "", "branch": "",
                                 "diff": json.dumps(pending["detail"])[:200], "checks": "", "risk": ""},
    }


@router.get("/runs/{run_id}/events")
async def run_events(run_id: str, request: Request, speed: float = 0) -> StreamingResponse:
    """SSE: `event: trace` for each TraceEvent (stored ones first, then live, until the run's own run.end) and
    `event: delta` {run_id, agent_id, text} for model text as it streams (live only, not stored).
    A session id waits for its run to start. With speed > 0 a finished run replays at that multiple of its timing."""
    f = factory()

    def resolve() -> str | None:
        s = f.session or {}
        return s.get("run_id") if run_id == s.get("id") else run_id

    def sse(seq: int, ev: TraceEvent) -> str:
        return f"id: {seq}\nevent: trace\ndata: {json.dumps(asdict(ev), default=str)}\n\n"

    async def stream():
        if speed > 0:
            async for ev in replay(f.store, resolve() or run_id, speed):
                yield sse(0, ev)
            return
        q: asyncio.Queue = asyncio.Queue()
        rid, seq, owner = None, 0, None
        try:
            while not await request.is_disconnected():
                if rid is None and (rid := resolve()):
                    f.subs.setdefault(rid, set()).add(q)
                for seq, ev in f.store.events(rid, seq) if rid else []:
                    owner = owner or ev.agent_id
                    yield sse(seq, ev)
                    if ev.type == "run.end" and ev.agent_id == owner:
                        return
                try:
                    yield f"event: delta\ndata: {json.dumps(await asyncio.wait_for(q.get(), 0.5))}\n\n"
                    while not q.empty():
                        yield f"event: delta\ndata: {json.dumps(q.get_nowait())}\n\n"
                except asyncio.TimeoutError:
                    pass
        finally:
            if rid:
                f.subs.get(rid, set()).discard(q)

    return StreamingResponse(stream(), media_type="text/event-stream")


LADDER = {0: "read", 1: "sandbox write", 2: "network (allowlist)", 3: "external write", 4: "never"}


@router.get("/build")
async def build() -> dict:
    f, s = factory(), session()
    tools = sorted(f.registry.tools.values(), key=lambda t: (t.spec.level, t.spec.name))
    return {"log": s["log"],
            "ladder": [{"tool": t.spec.name, "level": t.spec.level, "scope": LADDER.get(t.spec.level, ""),
                        "status": "blocked" if t.spec.level >= 4 else "granted",
                        "approval": "per call" if t.spec.level == 3 else ("never auto" if t.spec.level >= 4 else "none")}
                       for t in tools]}


@router.get("/build/events")
async def build_events(request: Request) -> StreamingResponse:
    """SSE of build-log lines (`event: log`) for the current session until it is done or failed."""
    s = session()

    async def stream():
        i = 0
        while not await request.is_disconnected():
            for line in s["log"][i:]:
                yield f"event: log\ndata: {json.dumps(line)}\n\n"
            i = len(s["log"])
            if s["status"] in ("done", "failed"):
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream")


class ApprovalIn(BaseModel):
    approved: bool


@router.get("/approvals")
async def approvals() -> list:
    return [{k: v for k, v in a.items() if k != "future"} for a in factory().approvals.values()]


@router.post("/approvals/{aid}")
async def answer_approval(aid: str, body: ApprovalIn) -> dict:
    a = factory().approvals.get(aid)
    if not a:
        raise HTTPException(404, "no such pending approval")
    if not a["future"].done():
        a["future"].set_result(body.approved)
    return {"id": aid, "approved": body.approved}


# --- outputs, evals, fleet --------------------------------------------------

@router.get("/outputs")
async def outputs() -> list:
    f, s = factory(), session("run_id")
    out = []
    if s.get("output"):
        out.append({"kind": "doc", "title": "Final deliverable", "by": "manager", "detail": s["output"][:160],
                    "file": "", "status": "ready", "text": s["output"]})
    for _, ev in f.store.events(s["run_id"]):
        if ev.type == "run.end" and ev.agent_id != "manager" and ev.data.get("output"):
            out.append({"kind": "doc", "title": f"{ev.agent_id} result", "by": ev.agent_id,
                        "detail": ev.data["output"][:160], "file": "", "status": "ready", "text": ev.data["output"]})
    ws = f.dir / "runs" / s["run_id"]
    for p in sorted(ws.rglob("*")) if ws.exists() else []:
        if p.is_file():
            out.append({"kind": "file", "title": p.name, "by": "team", "detail": f"{p.stat().st_size:,} bytes",
                        "file": str(p.relative_to(f.dir)), "status": "ready"})
    if not out:
        raise HTTPException(404, "no outputs yet")
    return out


@router.get("/evals")
async def evals() -> dict:
    f, s = factory(), session("report")
    rep = s["report"]
    cats: dict[str, dict] = {}
    for r in rep.results:
        c = cats.setdefault(r.case.check, {"name": r.case.check, "cases": 0, "pass": 0})
        c["cases"] += 1
        c["pass"] += r.score >= 1
    changes = [{"v": f"v{s.get('version', 1)}", "action": {"fire": "fired", "hire": "hired"}[ev.name], "agent": ev.agent_id,
                "reason": f"score {ev.data['score']:.2f}" if "score" in ev.data else ev.data.get("role", "")}
               for _, ev in f.store.events(s["run_id"]) if ev.type == "plan" and ev.name in ("fire", "hire")]
    return {
        "suite": f"{s['id']}@{len(rep.results)}",
        "categories": list(cats.values()),
        "iterations": [{"v": f"v{v['version']}", "score": round(v["score"], 3), "cost": 0.0,
                        "change": "baseline" if v["version"] == 1 else "hillclimb candidate", "kept": v["promoted"]}
                       for v in f.history.versions(s["id"])],
        "promotion": "Auto-promote when the score improves on the full suite (self-improve spends at most 15% of the brief).",
        "team_changes": changes,
        "failures": [{"id": f"f{i}", "case": r.case.description, "agent": "team", "expected": r.case.check,
                      "got": r.detail or f"score {r.score:.2f}", "trace": []}
                     for i, r in enumerate(rep.results) if r.score < 1],
    }


def _teams(f: Factory) -> list[str]:
    # shortcut: reads the evals history table directly; move to an evals listing method if one appears
    return [r[0] for r in f.history.db.execute("SELECT brief_id FROM eval_versions GROUP BY brief_id ORDER BY MAX(ts) DESC")]


@router.get("/fleet")
async def fleet() -> dict:
    f = factory()
    teams = _teams(f)
    if not teams:
        raise HTTPException(404, "nothing deployed yet")
    rows = []
    for t in teams:
        vs = f.history.versions(t)
        cur = next((v for v in vs if v["promoted"]), vs[-1])
        cfg = cur["config"]
        rows.append({"id": t, "name": cfg.get("brief", t)[:48], "version": f"v{cur['version']}",
                     "agents": len(cfg.get("agents", [])), "trigger": " + ".join(x["type"] for x in cfg.get("triggers", [])),
                     "health": "healthy" if cur["score"] >= 0.6 else "degraded", "runs7d": len(vs),
                     "success": round(cur["score"], 2), "cost7d": 0.0,
                     "last": datetime.fromtimestamp(vs[-1]["ts"] / 1000).strftime("%b %d %H:%M")})
    vs = f.history.versions(teams[0])
    return {"agents": rows, "templates": [],
            "versions": [{"v": f"v{v['version']}", "when": datetime.fromtimestamp(v["ts"] / 1000).strftime("%b %d %H:%M"),
                          "score": round(v["score"], 3), "note": "baseline" if v["version"] == 1 else "candidate",
                          "current": v["promoted"]} for v in reversed(vs)]}


# --- memory, data -------------------------------------------------------------

def _hm(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M" if time.time() - ts < 86_400 else "%b %d")


def _size(path: Path) -> str:
    n = sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.is_dir() else (path.stat().st_size if path.exists() else 0)
    return f"{n / 1e6:.1f} MB"


@router.get("/memory")
async def memory() -> dict:
    vault = factory().memory.vault
    files = sorted(vault.root.rglob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:200]
    if not files:
        raise HTTPException(404, "vault is empty")
    notes, facts = [], []
    for p in files:
        body, name = p.read_text("utf-8", "replace"), vault.name(p)
        title = next((ln[2:].strip() for ln in body.splitlines() if ln.startswith("# ")), name)
        notes.append({"path": name + ".md", "title": title, "tags": [name.split("/")[0]] if "/" in name else [],
                      "updated": _hm(p.stat().st_mtime), "body": body[:6000]})
        if name.startswith("agents/") or name == "team/knowledge":
            for ln in body.splitlines():  # memory lines: "- fact (from source) ^id"
                if ln.startswith("- "):
                    fact, _, src = ln[2:].rsplit(" ^", 1)[0].partition(" (from ")
                    facts.append({"agent": name.split("/")[-1], "fact": fact, "source": src.rstrip(")") or "run",
                                  "score": 1.0, "recalled": 0})
    return {
        "stack": [{"layer": "Vault", "lib": "basic-memory-compatible Markdown", "path": str(vault.root),
                   "note": "Open in Obsidian. Wikilinks, backlinks, daily notes."},
                  {"layer": "Extraction + recall", "lib": "LocalMemory (LLM fact extraction)", "path": ".local/memory",
                   "note": "Facts extracted after each run, deduped, redacted."},
                  {"layer": "Vector store", "lib": "LanceDB", "path": ".local/memory/vectors", "note": "Embedded, no server."}],
        "notes": notes, "agent_memories": facts,
    }


def _watched() -> list[dict]:
    folder = Path(read_settings().get("watch_folder") or "").expanduser()
    if not str(folder) or str(folder) == "." or not folder.is_dir():
        return []
    state_file = tools_base.LOCAL_DIR / "ingest-state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    files = [p for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix.lower() in INGESTABLE][:200]
    return [{"name": str(p.relative_to(folder)), "kind": p.suffix.lstrip(".").upper(), "size": f"{p.stat().st_size / 1e3:.0f} KB",
             "chunks": "—", "state": "indexed" if state.get(str(p)) == p.stat().st_mtime else "queued"} for p in files]


SAMPLE = "Customer: Ana Souza <ana@example.com>, +55 12 3923-5555.\nOPENAI_API_KEY=sk-proj-51Hx9abcdefghijklmnop"


@router.get("/data")
async def data() -> dict:
    f = factory()
    cfg = tool_settings()
    try:
        tbl = f.memory._tbl()  # shortcut: LocalMemory has no public stats; add one if more fields are needed
        rows = tbl.count_rows() if tbl is not None else 0
    except Exception:
        rows = 0
    with f.store._lock:
        traces, oldest = f.store._db.execute("SELECT COUNT(*), MIN(ts_ms) FROM trace_events").fetchone()
    tables = f.store._db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
    sources = [{"name": n, "type": "sql", "detail": "configured database", "mode": "read-only · mirror allowed",
                "sync": "on demand", "items": "—", "status": "ok"} for n in (cfg.get("sql") or {})]
    for k in ("github", "slack", "google"):
        on = bool((cfg.get(k) or {}).get("token") or (cfg.get(k) or {}).get("refresh_token"))
        sources.append({"name": k, "type": k, "detail": "connected" if on else "not connected",
                        "mode": "read · writes need approval", "sync": "on demand", "items": "—", "status": "ok" if on else "off"})
    return {
        "store": {"engine": "SQLite", "path": str(f.db), "size": _size(f.db), "tables": tables},
        "sources": sources,
        "watched": _watched(),
        "syncs": [{"source": s.get("name", s.get("tool", "")), "cron": "scheduled", "last": "—", "next": "—",
                   "result": s.get("tool", "")} for s in cfg.get("sync", [])],
        "lancedb": {"path": str(f.memory.root / "vectors"), "size": _size(f.memory.root / "vectors"),
                    "embedder": "bge-small-en-v1.5 · local · 384 d", "alt": "switchable to provider embeddings",
                    "tables": [{"name": "memories", "rows": rows, "updated": "—"}], "p50_ms": 0, "p95_ms": 0},
        "redaction": {"engine": "memory.redact (regex PII + secrets)", "before": SAMPLE, "after": redact(SAMPLE),
                      "stats": [], "note": "Redaction runs before any text is stored in memory."},
        "retention": {"traces_days": 90, "traces_count": traces,
                      "oldest": datetime.fromtimestamp(oldest / 1000).strftime("%b %d") if oldest else "—",
                      "next_purge": "daily", "memories": "kept forever (vault + LanceDB)", "outputs": "kept"},
    }


class RollbackIn(BaseModel):
    version: str


@router.post("/fleet/{team}/rollback")
async def rollback(team: str, body: RollbackIn) -> dict:
    """Promote an older version again by re-recording it as the newest promoted version."""
    h = factory().history
    old = next((v for v in h.versions(team) if f"v{v['version']}" == body.version or str(v["version"]) == body.version), None)
    if not old:
        raise HTTPException(404, "no such team version")
    return {"team": team, "version": f"v{h.record(team, old['config'], old['score'], promote=True)}", "from": body.version}
