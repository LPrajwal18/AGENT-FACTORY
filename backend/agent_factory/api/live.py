"""Live routes backed by the real modules (docs/UI-API.md). Each returns its session key's shape from
`mock_session.py`. A missing in-memory brief loads the last persisted fleet or trace view, or an empty live
payload, so a restart does not 404 Team/Blueprint/Build and send the UI back to the scripted mock.

Several briefs can run at once (setting `max_concurrent`, default 2; the rest queue). Routes that show one brief
take `?session=<id>` and default to the newest. Approvals wait in memory until the owner answers.
Restored views are read-only: they are not inserted into `Factory.sessions`, so approve/edit still need a live brief.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from dataclasses import asdict
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import providers
from ..budget import Governor
from ..company import Company, make_company_router
from ..evals import History, generate, judge_scorer, llm_mutator, score
from ..fleet import Fleet, make_fleet_router
from ..interfaces import TraceEvent
from ..manager import ROLES, TEMPLATES, Blueprint, Manager, plan, template
from ..manager.blueprint import hire_spec
from ..manager.roles import role_of
from ..memory import LocalMemory, local_embedder, purge_traces, redact
from ..runtime import TraceStore, hirer, record, replay
from ..scheduler import Gmail, Scheduler, make_router
from ..tools import default_registry, sync
from ..tools.connect import make_connect_router
from ..tools import base as tools_base
from ..tools.base import settings as tool_settings
from ..tools.computer import close_browser
from ..tools.ingest import INGESTABLE, ingest_folder, watch

ROOT = Path(__file__).resolve().parents[3]
log = logging.getLogger(__name__)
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
    """Provider wrapper for calls made outside an agent (planning, eval cases, judging) so they count on the budget.
    With a governor, calls stop once the session's own brief budget (run_id = session id) is spent."""

    def __init__(self, inner, emit: Callable[[TraceEvent], None], run_id: str, agent_id: str, governor=None):
        self.inner, self.emit, self.run_id, self.agent_id, self.id = inner, emit, run_id, agent_id, inner.id
        self.governor = governor

    async def chat(self, messages, **kw):
        if self.governor:
            d = self.governor.check(run_id=self.run_id, agent_id=self.agent_id, est_tokens=kw.get("max_tokens", 4096))
            if not d.allowed:
                raise RuntimeError(f"budget: {d.reason}")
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


class SettingsEmbedder:
    """Embeddings chosen in Settings: local bge-small (default) or the saved provider's embeddings API."""

    def __init__(self):
        self.local = local_embedder()

    @property
    def space(self) -> str:
        s = read_settings()
        return s.get("provider", "anthropic") if s.get("embeddings") == "provider" else ""

    async def __call__(self, texts: list[str]) -> list[list[float]]:
        if not self.space:
            return await self.local(texts)
        return await providers.from_settings()[0].embed(texts)


class CurrentManager:
    """The Manager the Company holds: rebuilt per call from the current model settings. Retrain calls are metered
    under a per-day `company-<date>` brief."""

    def __init__(self, f: "Factory"):
        self.f = f

    def run(self, brief: str, bp: Blueprint | None = None, **kw):
        return self.f.manager(*providers.from_settings()).run(brief, bp, **kw)

    def _company_rid(self) -> str:
        return "company-" + datetime.now().strftime("%Y-%m-%d")

    @property
    def provider(self) -> Metered:
        return Metered(providers.from_settings()[0], self.f.emit, self._company_rid(), "retrain", self.f.governor)

    @property
    def model(self) -> str:
        return providers.from_settings()[1]

    def close_day_meter(self) -> None:
        """Company retrain/review uses Metered without run.start/end; close so /api/runs is not stuck running."""
        self.f.emit(TraceEvent(self._company_rid(), "run.end", "retrain", now_ms(), data={}))


class LiveManager:
    """What Fleet runs: briefs staffed from the company roster, events stored and charged."""

    def __init__(self, f: "Factory"):
        self.f = f

    async def run(self, brief: str, bp: Blueprint):
        async for ev in record(self.f.company.run(brief, bp), self.f.store):
            if ev.agent_id == "manager" and ev.type == "run.end":
                await close_browser(ev.run_id)
            yield ev


class Factory:
    def __init__(self, local_dir: Path):
        local_dir.mkdir(parents=True, exist_ok=True)
        self.db = db = local_dir / "factory.db"
        self.dir, self.store, self.governor, self.history = local_dir, TraceStore(db), Governor(db), History(db)
        self.memory = LocalMemory(local_dir / "memory", SettingsEmbedder())
        self.registry = default_registry(self.memory)
        self.gmail = load_gmail(local_dir / "gmail.json")
        if self.gmail:
            self.governor.alert_hooks.append(self.gmail.alert_hook)
        self.company = Company(db, CurrentManager(self))
        self.fleet = Fleet(db, LiveManager(self))
        self.scheduler = self.fleet.scheduler = Scheduler(self.fleet.scheduler_run(self.run_brief), db)
        self.sessions: dict[str, dict[str, Any]] = {}  # insertion order: newest last
        self.slots = asyncio.Semaphore(int(read_settings().get("max_concurrent") or 2))
        self.approvals: dict[str, dict[str, Any]] = {}
        self.sleep = asyncio.sleep  # tests skip the wait for tomorrow
        self.subs: dict[str, set[asyncio.Queue]] = {}  # run_id -> SSE listeners for streamed text
        self.watcher: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()

    @property
    def session(self) -> dict[str, Any] | None:
        return next(reversed(self.sessions.values()), None)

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
        self.spawn(self.company.serve_reviews())
        self.spawn(sync.serve(self.memory))
        if self.gmail:
            self.spawn(self.gmail.poll_trigger(self.run_brief))
        self.watch(read_settings().get("watch_folder") or "")
        self.fleet.recover()

    def watch(self, folder: str) -> None:
        """Index a local folder into memory and keep it indexed (setting `watch_folder`); "" stops watching."""
        if self.watcher:
            self.watcher.cancel()
            self.watcher = None
        if folder and Path(folder).expanduser().is_dir():
            self.watcher = self.spawn(self._watch(Path(folder).expanduser()))

    async def _watch(self, folder: Path) -> None:
        try:
            await watch(folder, self.memory)
        except Exception as e:  # e.g. memory extras not installed: the app keeps running, files stay "queued"
            log.warning("watch_folder %s stopped: %s: %s", folder, type(e).__name__, e)

    def stop(self) -> None:
        for t in [*self._tasks, *self.fleet.tasks]:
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
        s = {"id": "ses_" + uuid.uuid4().hex[:8], "brief": brief, "source": source, "status": "planning",
             "started": now_ms(), "log": [], "task": None}
        self.sessions[s["id"]] = s
        self.log(s, "info", "factory", f"Brief received from {source}: {brief[:120]}")
        return s

    def from_template(self, tid: str, brief: str, source: str) -> dict:
        """A brief that starts from a ready blueprint (manager.templates) instead of planning."""
        bp = template(tid, brief)
        s = self.new_session(bp.brief, source)
        s.update(blueprint=bp, status="awaiting approval", template=tid)
        self.log(s, "ok", "manager", f"Blueprint from template {TEMPLATES[tid]['name']}: {len(bp.agents)} agents, "
                                     f"budget {bp.budget:,} tokens")
        return s

    def metered(self, s: dict, provider, agent_id: str) -> Metered:
        return Metered(provider, self.emit, s["id"], agent_id, self.governor)

    def cancel(self, s: dict) -> None:
        """Stop a planning, queued or running brief. Its Manager run gets a closing run.end so traces end cleanly."""
        if s["status"] in ("done", "failed", "cancelled"):
            return
        s["status"] = "cancelled"
        self.log(s, "warn", "factory", "Cancelled by the owner")
        self.end_trace(s)
        if s.get("task"):
            s["task"].cancel()
        if rid := s.get("run_id"):
            if not any(ev.type == "run.end" and ev.agent_id == "manager" for _, ev in self.store.events(rid)):
                self.store.append(TraceEvent(rid, "run.end", "manager", now_ms(), data={"error": "cancelled"}))
            self.spawn(close_browser(rid))
        if team := s.get("team"):
            # shortcut: Fleet.run_blueprint leaves a cancelled run open (recover() would re-run it); close it here
            with self.fleet.db:
                self.fleet.db.execute("UPDATE fleet_runs SET ended = ?, ok = 0, error = 'cancelled' "
                                      "WHERE team_id = ? AND ended IS NULL", (time.time(), team))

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

        async def go():
            await self.plan(s)
            if s["status"] == "awaiting approval":
                await self.run(s)

        s["task"] = self.spawn(go())
        try:
            await s["task"]
        except asyncio.CancelledError:
            if s["status"] != "cancelled":  # the caller itself was cancelled, not the brief
                raise
        return s

    async def plan(self, s: dict) -> None:
        while True:
            try:
                provider, model = providers.from_settings()
                self.log(s, "step", "manager", f"Planning with {provider.id} · {model}")
                bp, _ = await plan(s["brief"], self.metered(s, provider, "manager"), model)
                s.update(blueprint=bp, status="awaiting approval")
                self.log(s, "ok", "manager", f"Blueprint bp-{bp.version}: {len(bp.agents)} agents, {len(bp.edges)} "
                                             f"handoffs, {len(bp.success_criteria)} success criteria, budget {bp.budget:,} tokens")
                return
            except Exception as e:
                s.update(status="failed", error=str(e))
                self.log(s, "err", "manager", f"Planning failed: {e}")
            if not await self.wait_for_tomorrow(s):
                return self.end_trace(s)
            s["status"] = "planning"

    def end_trace(self, s: dict) -> None:
        """Planning, eval and hillclimb calls are traced under the session id; close it so it doesn't show as running."""
        if self.store.events(s["id"]):
            data = {"error": s.get("error") or s["status"]} if s["status"] in ("failed", "cancelled") else {}
            self.store.append(TraceEvent(s["id"], "run.end", "factory", now_ms(), data=data))

    async def wait_for_tomorrow(self, s: dict) -> bool:
        """A brief the daily cap refused (normal phase, after 18 Dec) is re-queued for the next day instead of failing.
        True when it should start again (not cancelled meanwhile)."""
        if s["status"] != "failed" or "daily cap" not in (s.get("error") or ""):
            return False
        now = self.governor.now()
        tomorrow = datetime.combine(now.date() + timedelta(days=1), dtime())
        s.update(status="queued", error=None, until=tomorrow.isoformat(timespec="minutes"))
        self.log(s, "warn", "budget", f"Daily token cap reached: re-queued for {tomorrow:%b %d %H:%M}")
        await self.sleep((tomorrow - now).total_seconds())
        return s["status"] == "queued"

    def manager(self, provider, model: str) -> Manager:
        hire = hirer(provider, model, tools=list(self.registry.tools.values()), budget=self.governor,
                     memory=self.memory, on_delta=self.on_delta)
        return Manager(provider, model, hire, budget=self.governor, approve=self.approve,
                       notify=self.gmail.notify if self.gmail else None,
                       scorer=judge_scorer(provider, model), workspace=str(self.dir / "runs"))  # Manager charges scorer tokens

    async def execute(self, s: dict | None, bp: Blueprint) -> tuple[str, str | None, str, int]:
        """One roster-staffed run of a blueprint (Company.run with the current settings), stored and charged.
        Returns (output, error, run_id, tokens). The session's `staffed` blueprint carries the employee ids."""
        out, err, run_id, used = "", None, "", 0
        async for ev in record(self.company.run(bp.brief, bp), self.store):
            used += ev.usage.total if ev.usage else 0
            if ev.agent_id == "manager" and ev.type == "run.start":
                run_id = ev.run_id
                if s is not None:
                    s["run_id"] = run_id
            if s is not None and ev.agent_id == "manager" and ev.type == "plan" and "blueprint" in ev.data:
                s["staffed"] = Blueprint.from_dict(ev.data["blueprint"])
            if s is not None and ev.type == "plan" and ev.name in ("hire", "fire", "replan"):
                self.log(s, "step", ev.agent_id, f"{ev.name}: {ev.data.get('name') or ev.data.get('role') or ev.data}")
            if ev.agent_id == "manager" and ev.type == "run.end":
                out, err = ev.data.get("output", ""), ev.data.get("error")
                await close_browser(ev.run_id)  # one browser per run, shared by its agents
        return out, err, run_id, used

    async def run(self, s: dict) -> None:
        """Queued until one of `max_concurrent` slots is free. Each Manager run (and each hillclimb candidate) has
        its own brief budget on the governor, and the session's planning/eval calls have theirs, so briefs that
        run at the same time never spend each other's tokens."""
        while True:
            s["status"] = "queued"
            self.log(s, "info", "factory", "Queued: waiting for a free slot" if self.slots.locked() else "Starting")
            async with self.slots:
                if s["status"] == "queued":
                    s["status"] = "running"
                    await self._run(s)
            if not await self.wait_for_tomorrow(s):
                return self.end_trace(s)

    async def _run(self, s: dict) -> None:
        bp = s["blueprint"]
        try:
            provider, model = providers.from_settings()
            judged = self.metered(s, provider, "evals")
            levels = sorted({t.spec.level for t in self.registry.tools.values()})
            self.log(s, "info", "tools", f"{len(self.registry.tools)} tools on the permission ladder (levels {levels})")
            self.log(s, "info", "memory", f"Vault {self.memory.vault.root} · recall on for every agent")
            self.log(s, "info", "email", "Gmail connected: approvals and alerts by email" if self.gmail
                     else "Gmail not connected: approvals in the UI only")
            out, err, run_id, _ = await self.execute(s, bp)
            s.update(output=out, error=err)
            self.log(s, "err" if err else "ok", "manager", f"Run {run_id} " + (f"failed: {err}" if err else "finished"))
            s["status"] = "failed" if err else "evaluating"
            cases, _ = await generate(s["brief"], bp.success_criteria, judged, model)
            sql = self.registry.tools.get("sql_query")
            ws = str(self.dir / "runs" / run_id)
            rep = await score(cases, out, workspace=ws, provider=judged, model=model, sql_tool=sql)
            s["report"] = rep
            self.log(s, "step", "evals", f"{len(cases)} eval cases · baseline score {rep.score:.2f}")
            if not err:  # a working team is deployed to the fleet and self-improves; each promotion is a version
                s["team"] = team = self.fleet.deploy(bp, name=s["brief"][:60], score=rep.score,
                                                     template_id=s.get("template", ""))
                self.log(s, "ok", "fleet", f"Deployed as team {team} v1")
                s["status"] = "improving"
                res = await self.fleet.improve(team, cases, judged, model, workspace=ws, baseline=rep, sql_tool=sql,
                                               mutate=llm_mutator(self.metered(s, provider, "hillclimb"), model))
                s.update(version=res.version, score=res.score)
                if res.config != bp.to_dict():
                    s["blueprint"] = Blueprint.from_dict(res.config)
                self.log(s, "ok", "hillclimb", f"{res.rounds} rounds, {res.spent:,} tokens, stopped on {res.stop}; "
                                               f"promoted v{res.version} at {res.score:.2f}")
            s["status"] = "failed" if err else "done"
        except Exception as e:
            s.update(status="failed", error=str(e))
            self.log(s, "err", "factory", f"Failed: {e}")
            return
        if s.get("output"):  # long-term memory: durable facts from the result, extraction charged to the budget
            self.memory.extractor, self.memory.model = self.metered(s, provider, "memory"), model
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


class _Lazy:
    """The routers need their object at import; the real one is created with the factory on first use."""

    def __init__(self, attr: str):
        self._attr = attr

    def __getattr__(self, name: str):
        return getattr(getattr(factory(), self._attr), name)


scheduler_router = make_router(_Lazy("scheduler"))
fleet_router = make_fleet_router(_Lazy("fleet"))
company_router = make_company_router(_Lazy("company"))
connect_router = make_connect_router(_Lazy("memory"))
SID = Query(None, alias="session", description="session id; default the newest brief")


def session(*keys: str, sid: str | None = None) -> dict:
    f = factory()
    s = f.sessions.get(sid) if sid else f.session
    if not s or any(s.get(k) is None for k in keys):
        raise HTTPException(404, "no live data yet")
    return s


MANAGER = {"id": "manager", "name": "Manager", "role": "CEO / Manager", "kind": "manager", "color": COLOR["manager"],
           "why": "Plans the team, merges results, owns budget and approvals.", "tools": [], "x": 420, "y": 0}
LEVELS = {0: "Read", 1: "Sandbox write", 2: "Network (allowlist)", 3: "External write", 4: "Never"}
PROMOTION = "Auto-promote when the score improves on the full suite (self-improve spends at most 15% of the brief)."


def last_persisted() -> dict[str, Any] | None:
    """Read-only view of the newest fleet team or last manager plan. Not a mutable session."""
    f = factory()
    for t in f.fleet.teams():
        try:
            version, bp = f.fleet.active(t["id"])
        except (KeyError, IndexError, ValueError):
            continue
        row = f.fleet.db.execute(
            "SELECT run_id, started, ok, error FROM fleet_runs WHERE team_id = ? ORDER BY started DESC LIMIT 1",
            (t["id"],)).fetchone()
        return {"id": t["id"], "brief": bp.brief, "status": "failed" if row and not row[2] else "done",
                "run_id": row[0] if row else None, "error": (row[3] if row and not row[2] else None),
                "version": version, "team": t["id"], "template": t.get("template") or "", "source": "fleet",
                "started": int(row[1] * 1000) if row and row[1] else None, "blueprint": bp, "log": [], "output": None}
    for run in f.store.runs(50):
        for _, ev in reversed(f.store.events(run["run_id"])):
            if ev.type != "plan" or ev.agent_id != "manager" or not isinstance(ev.data.get("blueprint"), dict):
                continue
            try:
                bp = Blueprint.from_dict(ev.data["blueprint"])
            except (ValueError, TypeError, KeyError):
                continue
            return {"id": run["run_id"], "brief": bp.brief, "status": "failed" if run["status"] == "failed" else "done",
                    "run_id": run["run_id"], "error": None, "version": bp.version, "team": None, "template": "",
                    "source": "trace", "started": run.get("started_ms"), "blueprint": bp, "log": [], "output": None}
    return None


def shown(*keys: str, sid: str | None = None) -> dict | None:
    """In-memory session when this process has briefs; otherwise the last persisted view."""
    f = factory()
    if sid or f.sessions:
        return session(*keys, sid=sid)
    s = last_persisted()
    if s and not any(s.get(k) is None for k in keys):
        return s
    return None


def blueprint_payload(bp: Blueprint) -> dict:
    names = {a.id: a.name for a in bp.agents}
    return {
        "version": f"bp-{bp.version}",
        "triggers": [{"type": t["type"], "detail": t.get("cron") or t["type"], "enabled": True} for t in bp.triggers],
        "memory": [{"layer": "Short-term", "detail": "Per-agent context, 32k target, rolling summaries", "lib": "built-in"}]
                  + [{"layer": "Long-term (per agent)", "detail": "Facts extracted after each run", "lib": "mem0 + LanceDB"}] * bp.memory.get("long_term", False)
                  + [{"layer": "Team knowledge base", "detail": "Markdown vault", "lib": "basic-memory format"}] * bp.memory.get("shared", False),
        "permissions": [{"level": lv, "name": LEVELS[lv], "desc": "",
                         "agents": [names[a] for a, m in bp.permissions.items() if m >= lv],
                         "approval": lv >= 3} for lv in range(5)],
        "success": bp.success_criteria,
        "budget": {"cap": bp.budget, "alert": 0.8, "max_steps": 20, "max_wall_minutes": 60},
    }


def empty_blueprint() -> dict:
    return {"version": "bp-0", "triggers": [], "memory": [], "success": [],
            "permissions": [{"level": lv, "name": LEVELS[lv], "desc": "", "agents": [], "approval": lv >= 3}
                            for lv in range(5)],
            "budget": {"cap": 0, "alert": 0.8, "max_steps": 20, "max_wall_minutes": 60}}


def team_payload(bp: Blueprint, run_id: str = "") -> dict:
    fired = {ev.agent_id for _, ev in factory().store.events(run_id or "")
             if ev.type == "plan" and ev.name == "fire"}
    depth: dict[str, int] = {}
    for a in bp.agents:  # longest chain of `after` edges decides the row
        depth[a.id] = 1 + max([depth.get(f, 0) for f, t in bp.edges if t == a.id] or [0])
    critic_row = max(depth.values() or [0]) + 1
    rows: dict[int, int] = {}
    agents = [dict(MANAGER)]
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
    return {"agents": agents, "edges": edges, "not_hired": [], **factory().company.team_payload()}


def empty_team() -> dict:
    return {"agents": [dict(MANAGER)], "edges": [], "not_hired": [], **factory().company.team_payload()}


def ladder_payload() -> list:
    tools = sorted(factory().registry.tools.values(), key=lambda t: (t.spec.level, t.spec.name))
    return [{"tool": t.spec.name, "level": t.spec.level, "scope": LADDER.get(t.spec.level, ""),
             "status": "blocked" if t.spec.level >= 4 else "granted",
             "approval": "per call" if t.spec.level == 3 else ("never auto" if t.spec.level >= 4 else "none")}
            for t in tools]


def output_rows(run_id: str | None, text: str | None = None) -> list:
    f, out = factory(), []
    if text:
        out.append({"kind": "doc", "title": "Final deliverable", "by": "manager", "detail": text[:160],
                    "file": "", "status": "ready", "text": text})
    if run_id:
        for _, ev in f.store.events(run_id):
            if ev.type == "run.end" and ev.agent_id != "manager" and ev.data.get("output"):
                out.append({"kind": "doc", "title": f"{ev.agent_id} result", "by": ev.agent_id,
                            "detail": ev.data["output"][:160], "file": "", "status": "ready", "text": ev.data["output"]})
            elif ev.type == "run.end" and ev.agent_id == "manager" and ev.data.get("output") and not text:
                out.append({"kind": "doc", "title": "Final deliverable", "by": "manager",
                            "detail": ev.data["output"][:160], "file": "", "status": "ready", "text": ev.data["output"]})
        ws = f.dir / "runs" / run_id
        for p in sorted(ws.rglob("*")) if ws.exists() else []:
            if p.is_file():
                out.append({"kind": "file", "title": p.name, "by": "team", "detail": f"{p.stat().st_size:,} bytes",
                            "file": str(p.relative_to(f.dir)), "status": "ready"})
    return out


def evals_payload(s: dict) -> dict:
    f = factory()
    rep = s.get("report")
    cats: dict[str, dict] = {}
    if rep:
        for r in rep.results:
            c = cats.setdefault(r.case.check, {"name": r.case.check, "cases": 0, "pass": 0})
            c["cases"] += 1
            c["pass"] += r.score >= 1
    run_id = s.get("run_id") or ""
    changes = [{"v": f"v{s.get('version', 1)}", "action": {"fire": "fired", "hire": "hired"}[ev.name], "agent": ev.agent_id,
                "reason": f"score {ev.data['score']:.2f}" if "score" in ev.data else ev.data.get("role", "")}
               for _, ev in f.store.events(run_id) if ev.type == "plan" and ev.name in ("fire", "hire")]
    return {
        "suite": f"{s['id']}@{len(rep.results)}" if rep else f"{s.get('id') or 'none'}@0",
        "categories": list(cats.values()),
        "iterations": [{"v": f"v{v['version']}", "score": round(v["score"], 3), "cost": 0.0,
                        "change": "baseline" if v["version"] == 1 else "hillclimb candidate", "kept": v["promoted"]}
                       for v in (f.history.versions(s["team"]) if s.get("team") else [])],
        "promotion": PROMOTION,
        "team_changes": changes,
        "failures": [{"id": f"f{i}", "case": r.case.description, "agent": "team", "expected": r.case.check,
                      "got": r.detail or f"score {r.score:.2f}", "trace": []}
                     for i, r in enumerate(rep.results) if r.score < 1] if rep else [],
    }


def brief_row(s: dict) -> dict:
    return {k: s.get(k) for k in ("id", "brief", "status", "run_id", "error", "version", "team", "template",
                                  "source", "started")}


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
    text: str = ""
    template: str | None = None  # a manager.templates() id: start from that blueprint; `text` replaces its brief


@router.post("/briefs")
async def start_brief(body: BriefIn) -> dict:
    """Start a brief (plans, then waits for blueprint approval). Several may run at once; extra ones queue."""
    f = factory()
    if body.template and body.template not in TEMPLATES:
        raise HTTPException(400, f"unknown template {body.template}")
    if not body.template and not body.text.strip():
        raise HTTPException(400, "empty brief")
    try:
        providers.from_settings()
    except LookupError as e:
        raise HTTPException(400, str(e))
    if body.template:
        s = f.from_template(body.template, body.text.strip(), "ui")
    else:
        s = f.new_session(body.text.strip(), "ui")
        s["task"] = f.spawn(f.plan(s))
    return {"session_id": s["id"]}


@router.get("/briefs")
async def list_briefs() -> list:
    """All briefs of this app session, newest first."""
    return [brief_row(s) for s in reversed(factory().sessions.values())]


@router.get("/briefs/current")
async def current_brief(sid: str | None = SID) -> dict:
    s = shown(sid=sid)
    if not s:
        raise HTTPException(404, "no live data yet")
    return brief_row(s)


@router.post("/briefs/{sid}/cancel")
async def cancel_brief(sid: str) -> dict:
    f = factory()
    s = session(sid=sid)
    f.cancel(s)
    return brief_row(s)


@router.post("/blueprint/approve")
async def approve_blueprint(sid: str | None = SID) -> dict:
    f, s = factory(), session("blueprint", sid=sid)
    if s["status"] == "awaiting approval":
        s["task"] = f.spawn(f.run(s))
        s["status"] = "queued"
    return {"session_id": s["id"], "status": s["status"]}


class BlueprintEdit(BaseModel):
    add_role: str | None = None  # a role or job title from the graph editor's palette
    edges: list[list[str]] | None = None  # the full set of handoffs [from_id, to_id] between teammates


@router.post("/blueprint/edit")
async def edit_blueprint(body: BlueprintEdit, sid: str | None = SID) -> dict:
    """Graph-editor changes to a blueprint that is still awaiting approval."""
    s = session("blueprint", sid=sid)
    if s["status"] != "awaiting approval":
        raise HTTPException(409, "the team can be edited until its blueprint is approved")
    bp = s["blueprint"]
    if body.add_role is not None:
        role = role_of(body.add_role)
        if role in (None, "critic", "manager"):
            raise HTTPException(400, f"cannot add a {body.add_role!r} agent")
        spec = hire_spec(role, "", len(bp.agents))
        while spec.id in {a.id for a in bp.agents}:
            spec.id += "x"
        bp.agents.insert(next((i for i, a in enumerate(bp.agents) if a.role == "critic"), len(bp.agents)), spec)
        bp.tasks[spec.id], bp.permissions[spec.id] = bp.brief, ROLES[role][2]
        for a in bp.agents:  # same split as the planner: one share each plus one for the Manager
            a.token_slice = bp.budget // (len(bp.agents) + 1)
    if body.edges is not None:
        ids = {a.id for a in bp.agents if a.role != "critic"}
        bp.edges = [[f, t] for f, t in (e[:2] for e in body.edges if len(e) >= 2) if f in ids and t in ids and f != t]
    bp.version += 1
    return await team(sid)


@router.get("/blueprint")
async def blueprint(sid: str | None = SID) -> dict:
    s = shown("blueprint", sid=sid)
    return blueprint_payload(s["blueprint"]) if s else empty_blueprint()


@router.get("/team")
async def team(sid: str | None = SID) -> dict:
    """The brief's team as staffed from the roster (employee ids once its run starts), plus the company's
    `org`, `roster` and `hiring_log`."""
    s = shown("blueprint", sid=sid)
    if not s:
        return empty_team()
    return team_payload(s.get("staffed") or s["blueprint"], s.get("run_id") or "")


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
        return f.sessions[run_id].get("run_id") if run_id in f.sessions else run_id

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
async def build(sid: str | None = SID) -> dict:
    f = factory()
    if sid or f.sessions:
        s = session(sid=sid)
        return {"log": s["log"], "ladder": ladder_payload()}
    return {"log": [], "ladder": ladder_payload()}


@router.get("/build/events")
async def build_events(request: Request, sid: str | None = SID) -> StreamingResponse:
    """SSE of build-log lines (`event: log`) for a session until it is done, failed or cancelled."""
    s = session(sid=sid)

    async def stream():
        i = 0
        while not await request.is_disconnected():
            for line in s["log"][i:]:
                yield f"event: log\ndata: {json.dumps(line)}\n\n"
            i = len(s["log"])
            if s["status"] in ("done", "failed", "cancelled"):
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
async def outputs(sid: str | None = SID) -> list:
    f = factory()
    if sid or f.sessions:
        s = session("run_id", sid=sid)
        out = output_rows(s["run_id"], s.get("output"))
        if not out:
            raise HTTPException(404, "no outputs yet")
        return out
    p = last_persisted()
    return output_rows(p.get("run_id") if p else None)


@router.get("/evals")
async def evals(sid: str | None = SID) -> dict:
    f = factory()
    if sid or f.sessions:
        return evals_payload(session("report", sid=sid))
    p = last_persisted()
    return evals_payload(p) if p else {"suite": "none@0", "categories": [], "iterations": [], "promotion": PROMOTION,
                                       "team_changes": [], "failures": []}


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
    """Files of the watched folder and of uploads (`.local/uploads`, shown as uploads/<name>)."""
    state_file = tools_base.LOCAL_DIR / "ingest-state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    watched = Path(read_settings().get("watch_folder") or "").expanduser()
    out = []
    for folder, prefix in ((watched, ""), (factory().dir / "uploads", "uploads/")):
        if str(folder) in ("", ".") or not folder.is_dir():
            continue
        files = [p for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix.lower() in INGESTABLE][:200]
        out += [{"name": prefix + str(p.relative_to(folder)), "kind": p.suffix.lstrip(".").upper(),
                 "size": f"{p.stat().st_size / 1e3:.0f} KB", "chunks": "—",
                 "state": "indexed" if state.get(str(p)) == p.stat().st_mtime else "queued"} for p in files]
    return out


MAX_UPLOAD = 25_000_000


@router.post("/data/upload")
async def upload(files: list[UploadFile] = File(...)) -> dict:
    """Save files to `.local/uploads` and index them into memory with the watched-folder pipeline."""
    folder = factory().dir / "uploads"
    folder.mkdir(exist_ok=True)
    saved = []
    for up in files:
        name = Path(up.filename or "").name
        if not name or name.startswith(".") or Path(name).suffix.lower() not in INGESTABLE:
            raise HTTPException(400, f"{name or 'file'}: unsupported type; allowed {', '.join(sorted(INGESTABLE))}")
        body = await up.read(MAX_UPLOAD + 1)
        if len(body) > MAX_UPLOAD:
            raise HTTPException(413, f"{name}: larger than {MAX_UPLOAD // 1_000_000} MB")
        (folder / name).write_bytes(body)
        saved.append(name)
    try:
        return {"saved": saved, "indexed": await ingest_folder(folder, factory().memory)}
    except Exception as e:  # memory extras missing: files stay saved and show as queued
        return {"saved": saved, "indexed": 0, "error": f"{type(e).__name__}: {e}"}


SAMPLE = "Customer: Ana Souza <ana@example.com>, +55 12 3923-5555.\nOPENAI_API_KEY=sk-proj-51Hx9abcdefghijklmnop"


@router.get("/data")
async def data() -> dict:
    f = factory()
    cfg = tool_settings()
    try:
        space = getattr(f.memory.embed, "space", "")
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
                    "embedder": f"{space} embeddings API" if space else "bge-small-en-v1.5 · local · 384 d",
                    "alt": "switch in Settings → Embeddings",
                    "tables": [{"name": f"memories-{space}" if space else "memories", "rows": rows, "updated": "—"}],
                    "p50_ms": 0, "p95_ms": 0},
        "redaction": {"engine": "memory.redact (regex PII + secrets)", "before": SAMPLE, "after": redact(SAMPLE),
                      "stats": [], "note": "Redaction runs before any text is stored in memory."},
        "retention": {"traces_days": 90, "traces_count": traces,
                      "oldest": datetime.fromtimestamp(oldest / 1000).strftime("%b %d") if oldest else "—",
                      "next_purge": "daily", "memories": "kept forever (vault + LanceDB)", "outputs": "kept"},
    }
