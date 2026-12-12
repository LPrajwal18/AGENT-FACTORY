"""The AI company: a persistent org of agent employees across briefs. Composition layer like api/ and fleet.

The CEO (Manager) staffs each brief from the roster first (active, then a retrained benched employee) and hires only
when no one is free. Every run updates each employee's performance (eval scores and run outcomes), tokens and cost.
Periodic reviews promote, retrain (self-improve the prompt), bench or fire, and every decision is logged with its
reason. An employee keeps its id across briefs, so its agent-scoped memory accumulates with it.

`Company.run(brief, bp)` has the same shape as `Manager.run`, so `Fleet(db, company)` deploys roster-staffed teams.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import statistics
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Request

from .interfaces import Message, TraceEvent
from .manager import ROLES, Blueprint, Manager
from .manager.roles import PONYTAIL, role_of, skill_paths
from .scheduler.triggers import LOCAL

RANKS = ("junior", "mid", "senior", "lead")
NAMES = ("Atlas", "Mira", "Dex", "Scout", "Iris", "Vera", "Hal", "Nova", "Remy", "Sage", "Juno", "Otto", "Lena", "Kai",
         "Tess", "Bram", "Cleo", "Finn", "Gus", "Ivy")
MIN_REVIEW_RUNS = 3  # runs since the last decision before an employee is reviewed again
PROMOTE_AT, RETRAIN_BELOW, BENCH_BELOW, FIRE_BELOW = 0.85, 0.7, 0.5, 0.3
COST_OUTLIER = 3.0  # x the role's median cost per success
BENCH_DAYS = 7
EVAL_ALPHA = 0.3  # weight of the newest eval score in the moving average
UI_KIND = {"product": "pm"}

Retrain = Callable[[dict], Awaitable[str]]  # employee -> improved system prompt

COLS = ("id", "name", "role", "rank", "version", "prompt", "tools", "skills", "notes", "status", "hired", "status_since",
        "runs", "successes", "tokens", "cost", "eval_score", "eval_n", "decided_runs")
JSON_COLS = ("tools", "skills", "notes")
SELECT = f"SELECT {', '.join(COLS)} FROM employees"


class Company:
    def __init__(self, db_path: str | Path, manager: Manager, *, retrain: Retrain | None = None,
                 now: Callable[[], float] = time.time):
        self.manager, self.now = manager, now
        self.retrain_fn = retrain or self._llm_retrain
        self.busy: set[str] = set()
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS employees (id TEXT PRIMARY KEY, name TEXT, role TEXT, rank INTEGER,
                version INTEGER, prompt TEXT, tools TEXT, skills TEXT, notes TEXT, status TEXT, hired REAL,
                status_since REAL, runs INTEGER, successes INTEGER, tokens INTEGER, cost REAL, eval_score REAL,
                eval_n INTEGER, decided_runs INTEGER);
            CREATE TABLE IF NOT EXISTS employee_versions (employee_id TEXT, version INTEGER, prompt TEXT,
                reason TEXT, ts REAL);
            CREATE TABLE IF NOT EXISTS hiring_log (ts REAL, employee_id TEXT, name TEXT, role TEXT, action TEXT,
                reason TEXT, brief TEXT);
        """)

    # --- roster ---------------------------------------------------------------
    @staticmethod
    def _decode(row) -> dict[str, Any]:
        e = dict(zip(COLS, row))
        for c in JSON_COLS:
            e[c] = json.loads(e[c])
        return e

    def employee(self, eid: str) -> dict[str, Any]:
        row = self.db.execute(f"{SELECT} WHERE id = ?", (eid,)).fetchone()
        if not row:
            raise KeyError(eid)
        return self._decode(row)

    def _all(self, where: str = "1", *args) -> list[dict[str, Any]]:
        return [self._decode(r) for r in self.db.execute(f"{SELECT} WHERE {where} ORDER BY hired", args)]

    @staticmethod
    def performance(e: dict) -> float | None:
        """Blend of the eval-score moving average and the run success rate; None before any run."""
        if not e["runs"]:
            return None
        rate = e["successes"] / e["runs"]
        return round(0.6 * e["eval_score"] + 0.4 * rate if e["eval_n"] else rate, 3)

    @staticmethod
    def cost_per_success(e: dict) -> float | None:
        return round(e["cost"] / e["successes"], 4) if e["successes"] else None

    def roster(self, status: str | None = None) -> list[dict[str, Any]]:
        return [{k: e[k] for k in ("id", "name", "role", "version", "status", "skills", "runs", "successes", "tokens")}
                | {"rank": RANKS[e["rank"]], "score": self.performance(e), "eval_score": round(e["eval_score"], 3),
                   "success_rate": round(e["successes"] / e["runs"], 3) if e["runs"] else None,
                   "cost": round(e["cost"], 4), "cost_per_success": self.cost_per_success(e),
                   "tokens_per_success": e["tokens"] // e["successes"] if e["successes"] else None,
                   "memory_scope": e["id"], "busy": e["id"] in self.busy}
                for e in (self._all("status = ?", status) if status else self._all())]

    def log(self, e: dict, action: str, reason: str, brief: str = "") -> None:
        with self.db:
            self.db.execute("INSERT INTO hiring_log VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (self.now(), e["id"], e["name"], e["role"], action, reason, brief[:200]))

    def hiring_log(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT ts, employee_id, name, role, action, reason, brief FROM hiring_log "
                               "ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
        return [dict(zip(("ts", "employee_id", "name", "role", "action", "reason", "brief"), r)) for r in rows]

    def _set(self, eid: str, **fields) -> None:
        fields = {k: json.dumps(v) if k in JSON_COLS else v for k, v in fields.items()}
        with self.db:
            self.db.execute(f"UPDATE employees SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?",
                            (*fields.values(), eid))

    def hire(self, role: str, reason: str, brief: str = "") -> dict[str, Any]:
        role = role_of(role) or role
        if role not in ROLES:
            raise ValueError(f"unknown role {role}")
        n = self.db.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
        name = NAMES[n % len(NAMES)] + (str(n // len(NAMES) + 1) if n >= len(NAMES) else "")
        eid = re.sub(r"\W", "", name.lower())
        prompt, tools, _ = ROLES[role]
        skills = skill_paths(role) + ([PONYTAIL] if role == "coding" else [])
        now = self.now()
        with self.db:
            self.db.execute(f"INSERT INTO employees ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})",
                            (eid, name, role, 0, 1, prompt, json.dumps(tools), json.dumps(skills), "[]", "active", now, now,
                             0, 0, 0, 0.0, 0.0, 0, 0))
            self.db.execute("INSERT INTO employee_versions VALUES (?, 1, ?, 'hired', ?)", (eid, prompt, now))
        e = self.employee(eid)
        self.log(e, "hire", reason, brief)
        return e

    def set_status(self, eid: str, status: str, reason: str, action: str = "", brief: str = "") -> dict[str, Any]:
        e = self.employee(eid)
        self._set(eid, status=status, status_since=self.now(), decided_runs=e["runs"])
        self.log(e, action or status, reason, brief)
        return self.employee(eid)

    # --- staffing -------------------------------------------------------------
    def staff(self, bp: Blueprint) -> Blueprint:
        """Replace each blueprint agent with a roster employee of that role: free active ones first (best rank and
        score), then a benched one (retrained when benched), and hire only when no one is free."""
        taken: set[str] = set()
        ids: dict[str, str] = {}
        agents = []
        for spec in bp.agents:
            role = role_of(spec.role) or spec.role
            if role != spec.role:
                spec = replace(spec, role=role)
            e = self._pick(spec.role, taken, bp.brief)
            taken.add(e["id"])
            ids[spec.id] = e["id"]
            custom = spec.system_prompt != ROLES[spec.role][0]  # SDK/planner overrides beat the employee's prompt
            rules = list(e.get("skills") or []) or (
                ([PONYTAIL] if spec.role == "coding" else []) + skill_paths(spec.role)
            )
            agents.append(replace(spec, id=e["id"], name=e["name"],
                                  system_prompt=spec.system_prompt if custom else e["prompt"],
                                  rules=rules or spec.rules))
        return replace(bp, agents=agents, tasks={ids.get(k, k): v for k, v in bp.tasks.items()},
                       edges=[[ids.get(f, f), ids.get(t, t)] for f, t in bp.edges],
                       permissions={ids.get(k, k): v for k, v in bp.permissions.items()})

    def _pick(self, role: str, taken: set[str], brief: str) -> dict[str, Any]:
        pool = [e for e in self._all("role = ? AND status IN ('active', 'benched')", role)
                if e["id"] not in taken and e["id"] not in self.busy]
        active = sorted((e for e in pool if e["status"] == "active"),
                        key=lambda e: (e["rank"], self.performance(e) or 0.5), reverse=True)
        if active:
            return active[0]
        benched = sorted((e for e in pool if e["status"] == "benched"), key=lambda e: e["version"], reverse=True)
        if benched:
            b = benched[0]
            return self.set_status(b["id"], "active", f"needed for a {role} task and retrained (v{b['version']}) "
                                   "since benching; cheaper than a new hire", "unbench", brief)
        busy = len(self._all("role = ? AND status = 'active'", role))
        why = (f"all {busy} active {role} employees are busy or already on this brief" if busy
               else f"no {role} employee on the roster")
        return self.hire(role, why, brief)

    # --- running --------------------------------------------------------------
    async def run(self, brief: str, bp: Blueprint | None = None) -> AsyncIterator[TraceEvent]:
        """Staff from the roster, run through the Manager, and book every employee's outcome."""
        staffed: list[Blueprint] = []
        roster_ids: set[str] = set()
        book: dict[str, dict[str, Any]] = {}

        def staff(plan: Blueprint) -> Blueprint:  # inside the run, so planning is charged and a planner crash ends it
            staffed.append(self.staff(plan))
            roster_ids.update(a.id for a in staffed[0].agents)
            self.busy |= roster_ids
            return staffed[0]

        try:
            async for ev in self.manager.run(brief, bp, staff=staff):
                if staffed:
                    self._observe(ev, roster_ids, book, staffed[0])
                yield ev
        finally:
            self.busy -= roster_ids
            if staffed:
                self._settle(book, staffed[0])

    @staticmethod
    def _base(agent_id: str, roster_ids: set[str]) -> str | None:
        """Mid-run re-hires (`<id>r`) and re-plan sub-agents (`<id>.<sub>`) count for the original employee."""
        base = agent_id.split(".")[0]
        base = base[:-1] if base not in roster_ids and base.endswith("r") else base
        return base if base in roster_ids else None

    def _observe(self, ev: TraceEvent, roster_ids: set[str], book: dict, bp: Blueprint) -> None:
        eid = self._base(ev.agent_id, roster_ids)
        if ev.name == "score" and ev.agent_id == "manager":
            eid = self._base(ev.data.get("agent", ""), roster_ids)
        if not eid:
            return
        b = book.setdefault(eid, {"ok": None, "tokens": 0, "cost": 0.0, "scores": [], "notes": []})
        if ev.usage and ev.agent_id != "manager":
            b["tokens"] += ev.usage.total
            b["cost"] += ev.usage.cost_usd
        if ev.type == "run.end":
            err = ev.data.get("error")
            b["ok"] = bool(b["ok"]) or not err  # a successful retry or re-hire still counts as a success
            if err:
                b["notes"].append(f"failed: {str(err)[:160]}")
        elif ev.type == "plan" and ev.name == "score" and "score" in ev.data:
            b["scores"].append(float(ev.data["score"]))
        elif ev.type == "plan" and ev.name == "fire":
            score = ev.data.get("score", 0)
            b["notes"].append(f"replaced mid-run by the Manager (score {score:.2f})")
            self.log(self.employee(eid), "replace", f"scored {score:.2f} on this task; the Manager re-ran it with a "
                     "coached copy (roster status unchanged until review)", bp.brief)

    def _settle(self, book: dict, bp: Blueprint) -> None:
        for eid, b in book.items():
            if b["ok"] is None:
                continue
            e = self.employee(eid)
            ema, n = e["eval_score"], e["eval_n"]
            for s in b["scores"] or ([] if b["ok"] else [0.0]):  # a failed, unscored run grades as 0
                ema, n = (s if n == 0 else EVAL_ALPHA * s + (1 - EVAL_ALPHA) * ema), n + 1
            task = " ".join(bp.tasks.get(eid, bp.brief).split()[:8])
            self._set(eid, runs=e["runs"] + 1, successes=e["successes"] + int(b["ok"]),
                      tokens=e["tokens"] + b["tokens"], cost=e["cost"] + b["cost"], eval_score=ema, eval_n=n,
                      skills=([task] + [s for s in e["skills"] if s != task])[:10],
                      notes=(b["notes"] + e["notes"])[:10])

    # --- performance reviews ----------------------------------------------------
    async def review(self) -> list[dict[str, Any]]:
        """Promote, retrain, bench or fire on performance and cost per success; returns the decisions."""
        decisions = []
        everyone = self._all("status != 'fired'")
        medians = {}
        for role in {e["role"] for e in everyone}:
            costs = [c for e in everyone if e["role"] == role and (c := self.cost_per_success(e))]
            medians[role] = statistics.median(costs) if len(costs) >= 2 else None
        for e in everyone:
            if e["id"] in self.busy:
                continue
            if e["status"] == "benched":
                if self.now() - e["status_since"] >= BENCH_DAYS * 86400:
                    decisions.append(self._decide(e, "fired", "fire",
                                                  f"benched {BENCH_DAYS}+ days without being needed again"))
                continue
            if e["runs"] - e["decided_runs"] < MIN_REVIEW_RUNS:
                continue
            perf, cps, med = self.performance(e), self.cost_per_success(e), medians.get(e["role"])
            stats = f"score {perf:.2f} over {e['runs']} runs, {e['successes']} successes"
            if perf < FIRE_BELOW:
                decisions.append(self._decide(e, "fired", "fire", f"{stats}: below {FIRE_BELOW}"))
            elif perf < BENCH_BELOW:
                await self._retrain(e, f"benched at {stats}")
                decisions.append(self._decide(e, "benched", "bench",
                                              f"{stats}: below {BENCH_BELOW}; retrained while benched"))
            elif med and cps and cps > COST_OUTLIER * med:
                decisions.append(self._decide(e, "benched", "bench", f"cost per success ${cps} is over "
                                              f"{COST_OUTLIER:.0f}x the {e['role']} median ${med}"))
            elif perf < RETRAIN_BELOW and self._last_decision(e["id"]) == "retrain":
                decisions.append(self._decide(e, "benched", "bench", f"{stats}: still below {RETRAIN_BELOW} after "
                                              f"retraining to v{e['version']}"))
            elif perf < RETRAIN_BELOW:
                await self._retrain(e, stats)
                self._set(e["id"], decided_runs=e["runs"])
                decisions.append({"employee": e["id"], "action": "retrain", "reason": f"{stats}: below {RETRAIN_BELOW}"})
            elif perf >= PROMOTE_AT and e["rank"] < len(RANKS) - 1 and e["runs"] >= 5:
                self._set(e["id"], rank=e["rank"] + 1, decided_runs=e["runs"])
                reason = f"{stats}: promoted to {RANKS[e['rank'] + 1]}"
                self.log(e, "promote", reason)
                decisions.append({"employee": e["id"], "action": "promote", "reason": reason})
        close = getattr(self.manager, "close_day_meter", None)
        if callable(close):
            close()
        return decisions

    def _last_decision(self, eid: str) -> str | None:
        """Latest logged action about the employee, ignoring the Manager's mid-run replacements."""
        row = self.db.execute("SELECT action FROM hiring_log WHERE employee_id = ? AND action != 'replace' "
                              "ORDER BY rowid DESC LIMIT 1", (eid,)).fetchone()
        return row[0] if row else None

    def _decide(self, e: dict, status: str, action: str, reason: str) -> dict[str, Any]:
        self.set_status(e["id"], status, reason, action)
        return {"employee": e["id"], "action": action, "reason": reason}

    async def _retrain(self, e: dict, why: str) -> None:
        prompt = (await self.retrain_fn(e)).strip() or e["prompt"]
        v = e["version"] + 1
        self._set(e["id"], prompt=prompt, version=v)
        with self.db:
            self.db.execute("INSERT INTO employee_versions VALUES (?, ?, ?, ?, ?)", (e["id"], v, prompt, why, self.now()))
        self.log(e, "retrain", f"{why}; prompt v{e['version']} -> v{v}")

    async def _llm_retrain(self, e: dict) -> str:
        problems = "\n".join(f"- {n}" for n in e["notes"][:8]) or "- low eval scores"
        res = await self.manager.provider.chat([
            Message("system", "Improve this AI agent's system prompt so it stops making the listed mistakes. Keep its "
                              "role and tools. Reply with the new prompt only."),
            Message("user", f"Role: {e['role']}\nPrompt:\n{e['prompt']}\n\nRecent problems:\n{problems}")],
            model=self.manager.model, max_tokens=800)
        return res.text

    def versions(self, eid: str) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT version, prompt, reason, ts FROM employee_versions WHERE employee_id = ? "
                               "ORDER BY version", (eid,)).fetchall()
        return [dict(zip(("version", "prompt", "reason", "ts"), r)) for r in rows]

    async def serve_reviews(self, every: float = 86400.0) -> None:
        while True:
            await asyncio.sleep(every)
            await self.review()

    # --- org chart --------------------------------------------------------------
    def org(self) -> dict[str, Any]:
        """CEO on top, one column per role, employees stacked by rank; fired employees stay in the roster only."""
        people = [e for e in self.roster() if e["status"] != "fired"]
        roles = sorted({e["role"] for e in people}, key=list(ROLES).index)
        nodes = [{"id": "manager", "name": "CEO", "role": "CEO / Manager", "kind": "manager",
                  "x": 120 * max(len(roles) - 1, 0), "y": 0, "status": "active"}]
        for col, role in enumerate(roles):
            staff = sorted((e for e in people if e["role"] == role), key=lambda e: RANKS.index(e["rank"]), reverse=True)
            for row, e in enumerate(staff):
                nodes.append({"id": e["id"], "name": e["name"], "role": f"{e['rank'].title()} {role}",
                              "kind": UI_KIND.get(role, role), "x": col * 240, "y": 150 + row * 110,
                              "status": e["status"], "score": e["score"], "version": e["version"]})
        edges = [{"id": f"r-{n['id']}", "source": "manager", "target": n["id"], "label": "reports to",
                  "kind": "handoff"} for n in nodes[1:]]
        return {"agents": nodes, "edges": edges}

    def team_payload(self) -> dict[str, Any]:
        """Fields api/ can merge into its GET /api/team response."""
        return {"org": self.org(), "roster": self.roster(), "hiring_log": self.hiring_log(50)}


def make_company_router(company: Company) -> APIRouter:
    """/api/team/org|roster|log|employees|review and owner overrides. Reads are open; changes are local only."""
    r = APIRouter(prefix="/api/team")

    def local(req: Request) -> None:
        if not (req.scope.get("af_trusted") or (req.client and req.client.host in LOCAL)):
            raise HTTPException(403, "team changes accept local requests only")

    def known(eid: str) -> None:
        try:
            company.employee(eid)
        except KeyError:
            raise HTTPException(404, f"no employee {eid}")

    @r.get("/org")
    async def org():
        return company.org()

    @r.get("/roster")
    async def roster(status: str | None = None):
        return company.roster(status)

    @r.get("/log")
    async def log(limit: int = 100):
        return company.hiring_log(min(limit, 1000))

    @r.get("/employees/{eid}")
    async def employee(eid: str):
        known(eid)
        return {**next(e for e in company.roster() if e["id"] == eid), "versions": company.versions(eid),
                "log": [x for x in company.hiring_log(1000) if x["employee_id"] == eid]}

    @r.post("/review")
    async def review(req: Request):
        local(req)
        return await company.review()

    @r.post("/employees/{eid}/{action}")
    async def override(eid: str, action: str, req: Request):
        local(req)
        known(eid)
        status = {"bench": "benched", "unbench": "active", "fire": "fired"}.get(action)
        if not status:
            raise HTTPException(400, "action must be bench, unbench or fire")
        return company.set_status(eid, status, "owner decision", action)

    return r
