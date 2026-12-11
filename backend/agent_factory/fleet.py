"""Fleet: deployed teams, their versions (every auto-promoted improvement is one), rollback, health, run stats,
and recovery of runs cut off by a crash or restart. Composition layer like api/: may import any module.

api/ mounts `make_fleet_router(fleet)` and passes `fleet.scheduler_run(fallback)` as the Scheduler's run callable,
so scheduled and long-running fleet teams run their promoted blueprint instead of re-planning a brief.
"""

from __future__ import annotations

import asyncio
import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Request

from .evals import Case, History, hillclimb, llm_mutator
from .interfaces import Provider
from .manager import Blueprint, Manager, template, templates
from .scheduler import Scheduler
from .scheduler.triggers import LOCAL

PREFIX = "fleet:"  # scheduler brief that means "run this deployed team"
WEEK = 7 * 86400
UI_KIND = {"product": "pm"}


def _when(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%b %d %H:%M") if ts else "—"


class Fleet:
    def __init__(self, db_path: str | Path, manager: Manager, *, scheduler: Scheduler | None = None,
                 now: Callable[[], float] = time.time):
        self.manager, self.scheduler, self.now = manager, scheduler, now
        self.history = History(db_path)
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS fleet_teams (id TEXT PRIMARY KEY, name TEXT, cron TEXT, long_running INTEGER,
                status TEXT, template TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS fleet_runs (run_id TEXT PRIMARY KEY, team_id TEXT, version INTEGER,
                source TEXT, started REAL, ended REAL, ok INTEGER, tokens INTEGER, cost REAL, error TEXT);
            CREATE INDEX IF NOT EXISTS fleet_runs_team ON fleet_runs (team_id, started);
        """)
        self.tasks: set[asyncio.Task] = set()

    # --- deploy / versions ----------------------------------------------------
    def deploy(self, bp: Blueprint, *, name: str = "", cron: str | None = None, long_running: bool = False,
               score: float = 0.0, template_id: str = "") -> str:
        tid = uuid.uuid4().hex[:8]
        cron = cron or next((t["cron"] for t in bp.triggers if t.get("type") == "schedule" and t.get("cron")), None)
        with self.db:
            self.db.execute("INSERT INTO fleet_teams VALUES (?, ?, ?, ?, 'active', ?, ?)",
                            (tid, name or bp.brief[:60], cron, int(long_running), template_id, self.now()))
        self.history.record(tid, bp.to_dict(), score, promote=True)
        self._schedule(tid)
        return tid

    def _team(self, tid: str) -> dict[str, Any]:
        row = self.db.execute("SELECT id, name, cron, long_running, status, template, created FROM fleet_teams "
                              "WHERE id = ?", (tid,)).fetchone()
        if not row:
            raise KeyError(tid)
        return dict(zip(("id", "name", "cron", "long_running", "status", "template", "created"), row))

    def _schedule(self, tid: str) -> None:
        t = self._team(tid)
        if self.scheduler and t["status"] == "active" and (t["cron"] or t["long_running"]):
            self.scheduler.add(tid, PREFIX + tid, cron_expr=t["cron"], long_running=bool(t["long_running"]))

    def active(self, tid: str) -> tuple[int, Blueprint]:
        v = self.history.promoted(tid) or self.history.versions(tid)[-1]
        return v["version"], Blueprint.from_dict(v["config"])

    def versions(self, tid: str) -> list[dict[str, Any]]:
        out, best = [], float("-inf")
        for v in self.history.versions(tid):
            note = "deployed" if v["version"] == 1 else "auto-promoted improvement" if v["score"] > best else "candidate"
            best = max(best, v["score"])
            out.append({"v": f"v{v['version']}", "when": _when(v["ts"] / 1000), "score": round(v["score"], 3),
                        "note": note, "current": v["promoted"]})
        return out[::-1]

    def rollback(self, tid: str, version: str | int) -> dict[str, Any]:
        cur, _ = self.active(tid)
        n = int(str(version).lstrip("v"))
        if not self.history.promote(tid, n):
            raise KeyError(f"{tid} has no version {version}")
        return {"team": tid, "version": f"v{n}", "from": f"v{cur}"}

    def pause(self, tid: str) -> None:
        self._team(tid)
        with self.db:
            self.db.execute("UPDATE fleet_teams SET status = 'paused' WHERE id = ?", (tid,))
        if self.scheduler:
            self.scheduler.remove(tid)

    def resume(self, tid: str) -> None:
        self._team(tid)
        with self.db:
            self.db.execute("UPDATE fleet_teams SET status = 'active' WHERE id = ?", (tid,))
        self._schedule(tid)

    # --- runs -----------------------------------------------------------------
    async def run_blueprint(self, tid: str, bp: Blueprint, version: int, source: str) -> dict[str, Any]:
        """Run one blueprint of a team, keeping a fleet_runs row from start to end (an open row = interrupted)."""
        run_id, tokens, cost, end = "", 0, 0.0, {"error": "run did not finish"}
        try:
            async for ev in self.manager.run(bp.brief, bp):
                if not run_id:
                    run_id = ev.run_id
                    with self.db:
                        self.db.execute("INSERT INTO fleet_runs (run_id, team_id, version, source, started) "
                                        "VALUES (?, ?, ?, ?, ?)", (run_id, tid, version, source, self.now()))
                if ev.usage:
                    tokens, cost = tokens + ev.usage.total, cost + ev.usage.cost_usd
                if ev.type == "run.end" and ev.agent_id == "manager":
                    end = ev.data
        except Exception as e:
            end = {"error": f"{type(e).__name__}: {e}"}
        if run_id:
            with self.db:
                self.db.execute("UPDATE fleet_runs SET ended = ?, ok = ?, tokens = ?, cost = ?, error = ? "
                                "WHERE run_id = ?", (self.now(), int(not end.get("error")), tokens, cost,
                                                     end.get("error") or None, run_id))
        return {**end, "run_id": run_id, "version": version, "tokens": tokens}

    async def run(self, tid: str, source: str = "manual") -> dict[str, Any]:
        version, bp = self.active(tid)
        out = await self.run_blueprint(tid, bp, version, source)
        if out.get("error") and source == "long_running":
            raise RuntimeError(out["error"])  # lets Scheduler.keep_alive back off before restarting
        return out

    def scheduler_run(self, fallback: Callable[[str, str], Awaitable[Any]]) -> Callable[[str, str], Awaitable[Any]]:
        """The Scheduler's run callable: fleet teams run their promoted blueprint, other briefs go to `fallback`."""

        async def run(brief: str, source: str):
            if brief.startswith(PREFIX):
                return await self.run(brief[len(PREFIX):], source)
            return await fallback(brief, source)

        return run

    def spawn(self, coro) -> asyncio.Task:
        task = asyncio.ensure_future(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    def recover(self) -> list[str]:
        """Call once on startup: close runs a crash or restart cut off and re-run their teams once.

        Scheduled and long-running teams are restarted by Scheduler.serve() (catch-up / keep-alive), so only the
        others are re-run here.
        """
        open_runs = self.db.execute("SELECT r.run_id, r.team_id, t.cron, t.long_running, t.status FROM fleet_runs r "
                                    "JOIN fleet_teams t ON t.id = r.team_id WHERE r.ended IS NULL").fetchall()
        with self.db:
            self.db.executemany("UPDATE fleet_runs SET ended = ?, ok = 0, error = 'interrupted by crash or restart' "
                                "WHERE run_id = ?", [(self.now(), r[0]) for r in open_runs])
        rerun = sorted({tid for _, tid, cron, lr, status in open_runs
                        if status == "active" and not (self.scheduler and (cron or lr))})
        for tid in rerun:
            self.spawn(self.run(tid, "recovery"))
        return rerun

    async def improve(self, tid: str, cases: list[Case], provider: Provider, model: str, **kw):
        """Self-improve a team; every promoted candidate becomes the team's next version automatically."""
        version, bp = self.active(tid)

        async def run_cfg(cfg: dict) -> tuple[str, int]:
            out = await self.run_blueprint(tid, Blueprint.from_dict(cfg), 0, "improve")
            return out.get("output", ""), out["tokens"]

        return await hillclimb(tid, bp.to_dict(), run_cfg, cases, brief_budget=bp.budget, history=self.history,
                               mutate=kw.pop("mutate", None) or llm_mutator(provider, model), provider=provider,
                               model=model, **kw)

    # --- health and stats -------------------------------------------------------
    def stats(self, tid: str) -> dict[str, Any]:
        since = self.now() - WEEK
        n, ok, tokens, cost = self.db.execute(
            "SELECT COUNT(*), COALESCE(SUM(ok), 0), COALESCE(SUM(tokens), 0), COALESCE(SUM(cost), 0) FROM fleet_runs "
            "WHERE team_id = ? AND started >= ? AND ended IS NOT NULL", (tid, since)).fetchone()
        last = self.db.execute("SELECT started, ended, ok, error, source FROM fleet_runs WHERE team_id = ? "
                               "ORDER BY started DESC LIMIT 1", (tid,)).fetchone()
        recent = [r[0] for r in self.db.execute("SELECT ok FROM fleet_runs WHERE team_id = ? AND ended IS NOT NULL "
                                                "ORDER BY started DESC LIMIT 5", (tid,))]
        return {"runs7d": n, "success": round(ok / n, 2) if n else None, "tokens7d": tokens, "cost7d": round(cost, 4),
                "last": _when(last[0]) if last else "—", "running": bool(last and last[1] is None),
                "last_error": last[3] if last else None, "last_source": last[4] if last else None,
                "health": self._health(tid, recent)}

    def _health(self, tid: str, recent: list[int]) -> str:
        if self._team(tid)["status"] == "paused":
            return "paused"
        if not recent:
            return "idle"
        if len(recent) >= 3 and not any(recent[:3]):
            return "failing"
        return "healthy" if sum(recent) / len(recent) >= 0.8 else "degraded"

    def teams(self) -> list[dict[str, Any]]:
        rows = []
        for (tid,) in self.db.execute("SELECT id FROM fleet_teams ORDER BY created DESC").fetchall():
            t, (version, bp) = self._team(tid), self.active(tid)
            trigger = " + ".join(x["type"] for x in bp.triggers) + (" + long-running" if t["long_running"] else "")
            rows.append({"id": tid, "name": t["name"], "version": f"v{version}", "status": t["status"],
                         "agents": len([a for a in bp.agents if a.role != "critic"]), "trigger": trigger,
                         "cron": t["cron"], "template": t["template"], **self.stats(tid)})
        return rows

    def snapshot(self, tid: str | None = None) -> dict[str, Any]:
        """GET /api/fleet: teams, templates (with deploy counts) and the versions of `tid` or the newest team."""
        rows = self.teams()
        uses = dict(self.db.execute("SELECT template, COUNT(*) FROM fleet_teams GROUP BY template").fetchall())
        tpls = [{"id": t["id"], "name": t["name"], "desc": t["desc"], "trigger": t["trigger"],
                 "agents": [UI_KIND.get(r, r) for r in t["agents"]], "uses": str(uses.get(t["id"], 0))}
                for t in templates()]
        tid = tid or (rows[0]["id"] if rows else None)
        return {"agents": rows, "templates": tpls, "versions": self.versions(tid) if tid else [], "selected": tid}


def make_fleet_router(fleet: Fleet) -> APIRouter:
    """/api/fleet routes. Reads are open like the rest of the API; changes accept local requests only."""
    r = APIRouter(prefix="/api/fleet")

    def local(req: Request) -> None:
        if not (req.scope.get("af_trusted") or (req.client and req.client.host in LOCAL)):
            raise HTTPException(403, "fleet changes accept local requests only")

    def known(tid: str) -> None:
        try:
            fleet._team(tid)
        except KeyError:
            raise HTTPException(404, f"no deployed team {tid}")

    @r.get("")
    async def snapshot(team: str | None = None):
        return fleet.snapshot(team)

    @r.get("/{tid}")
    async def detail(tid: str):
        known(tid)
        _, bp = fleet.active(tid)
        return {**next(t for t in fleet.teams() if t["id"] == tid), "blueprint": bp.to_dict(),
                "versions": fleet.versions(tid)}

    @r.post("/deploy", status_code=201)
    async def deploy(req: Request, body: dict[str, Any]):
        local(req)
        try:
            bp = (template(body["template"], body.get("brief", "")) if body.get("template")
                  else Blueprint.from_dict(body["blueprint"]))
        except (KeyError, TypeError) as e:
            raise HTTPException(400, f"need a known template or a blueprint: {e}")
        tid = fleet.deploy(bp, name=body.get("name", ""), cron=body.get("cron"),
                           long_running=bool(body.get("long_running")), template_id=body.get("template", ""))
        return {"id": tid}

    @r.post("/{tid}/rollback")
    async def rollback(tid: str, req: Request, body: dict[str, Any]):
        local(req)
        known(tid)
        try:
            return fleet.rollback(tid, body["version"])
        except (KeyError, ValueError) as e:
            raise HTTPException(404, str(e))

    @r.post("/{tid}/run", status_code=202)
    async def run(tid: str, req: Request):
        local(req)
        known(tid)
        fleet.spawn(fleet.run(tid, "manual"))
        return {"accepted": True}

    @r.post("/{tid}/pause")
    async def pause(tid: str, req: Request):
        local(req)
        known(tid)
        fleet.pause(tid)
        return {"ok": True}

    @r.post("/{tid}/resume")
    async def resume(tid: str, req: Request):
        local(req)
        known(tid)
        fleet.resume(tid)
        return {"ok": True}

    return r
