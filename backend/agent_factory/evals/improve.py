"""Self-improve loop: mutate prompts/tools/team, re-run, score, auto-promote a better version.

Spends at most 15% of the brief budget and stops after 3 rounds without score gain. Every version lands in the
`eval_versions` table of the factory's SQLite store.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from agent_factory.interfaces import Message, Provider, Tool

from agent_factory.manager.blueprint import Blueprint

from .checks import Case, Report, parse_json, score

IMPROVE_SHARE = 0.15
PATIENCE = 3

Runner = Callable[[dict], Awaitable[tuple[str, int]]]  # config -> (output, tokens spent)
Mutator = Callable[[dict, Report], Awaitable[tuple[dict, int]]]  # (best config, its report) -> (candidate, tokens)

MUTATE_PROMPT = """You improve an AI agent team. Given its config (JSON) and the eval failures, return the full
config with targeted changes: rewrite system prompts, add/remove tools, or add/remove/re-role agents.
Agent roles must be one of: coding, research, data, support, browser, sales, qa, monitor, product, designer, critic
(use coding not coder/engineer/developer). Keep the same top-level keys. Reply with JSON only."""


class History:
    def __init__(self, path: str | Path = ".local/factory.db"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS eval_versions (brief_id TEXT, version INTEGER, score REAL, "
                        "config TEXT, promoted INTEGER, ts INTEGER, PRIMARY KEY (brief_id, version))")

    def record(self, brief_id: str, config: dict, score: float, promote: bool) -> int:
        with self.db:
            v = self.db.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM eval_versions WHERE brief_id = ?",
                                (brief_id,)).fetchone()[0]
            if promote:
                self.db.execute("UPDATE eval_versions SET promoted = 0 WHERE brief_id = ?", (brief_id,))
            self.db.execute("INSERT INTO eval_versions VALUES (?, ?, ?, ?, ?, ?)",
                            (brief_id, v, score, json.dumps(config), int(promote), int(time.time() * 1000)))
        return v

    def versions(self, brief_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT version, score, config, promoted, ts FROM eval_versions WHERE brief_id = ? "
                               "ORDER BY version", (brief_id,)).fetchall()
        return [{"version": v, "score": s, "config": json.loads(c), "promoted": bool(p), "ts": t}
                for v, s, c, p, t in rows]

    def promote(self, brief_id: str, version: int) -> bool:
        """Make an existing version the promoted one (rollback); False if it does not exist."""
        with self.db:
            if not self.db.execute("SELECT 1 FROM eval_versions WHERE brief_id = ? AND version = ?",
                                   (brief_id, version)).fetchone():
                return False
            self.db.execute("UPDATE eval_versions SET promoted = (version = ?) WHERE brief_id = ?", (version, brief_id))
        return True

    def promoted(self, brief_id: str) -> dict[str, Any] | None:
        return next((v for v in self.versions(brief_id) if v["promoted"]), None)


@dataclass
class Outcome:
    config: dict
    score: float
    version: int
    rounds: int
    spent: int
    stop: str  # "patience" | "budget"


def llm_mutator(provider: Provider, model: str) -> Mutator:
    async def mutate(config: dict, report: Report) -> tuple[dict, int]:
        res = await provider.chat([Message("system", MUTATE_PROMPT), Message(
            "user", f"Config:\n{json.dumps(config)}\n\nScore {report.score:.2f}. Failures:\n" +
            "\n".join(f"- {f}" for f in report.failures()))], model=model, max_tokens=4000)
        cand = parse_json(res.text)
        ok = isinstance(cand, dict) and set(cand) == set(config)
        if ok:
            try:  # map coder/implementer/… and drop unknown roles before fleet/company hire
                cand = Blueprint.from_dict(cand).to_dict()
            except Exception:
                cand = config
        return (cand if ok else config), res.usage.total

    return mutate


async def hillclimb(brief_id: str, config: dict, run: Runner, cases: list[Case], *, brief_budget: int,
                    history: History, mutate: Mutator, provider: Provider | None = None, model: str = "",
                    workspace: str = ".", baseline: Report | None = None, sql_tool: Tool | None = None) -> Outcome:
    """`baseline` is the score of the run that already happened; without one the config is run once (charged)."""
    cap, spent = int(brief_budget * IMPROVE_SHARE), 0

    async def evaluate(cfg: dict) -> tuple[Report, int]:
        out, used = await run(cfg)
        rep = await score(cases, out, workspace=workspace, provider=provider, model=model, sql_tool=sql_tool)
        return rep, used + rep.usage.total

    if baseline is None:
        baseline, spent = await evaluate(config)
    best, best_rep = config, baseline
    cur = history.promoted(brief_id)
    if cur and cur["config"] == config:  # already a version (e.g. a deployed fleet team): rescore, don't duplicate
        version = cur["version"]
        with history.db:
            history.db.execute("UPDATE eval_versions SET score = ? WHERE brief_id = ? AND version = ?",
                               (baseline.score, brief_id, version))
    else:
        version = history.record(brief_id, config, baseline.score, promote=True)
    rounds = stale = 0
    last_cost = spent
    while stale < PATIENCE:
        if spent + last_cost > cap:  # next round would likely cross the 15% cap
            return Outcome(best, best_rep.score, version, rounds, spent, "budget")
        cand, used = await mutate(best, best_rep)
        rep, run_cost = await evaluate(cand)
        last_cost = used + run_cost
        spent += last_cost
        rounds += 1
        better = rep.score > best_rep.score
        v = history.record(brief_id, cand, rep.score, promote=better)
        if better:
            best, best_rep, version, stale = cand, rep, v, 0
        else:
            stale += 1
    return Outcome(best, best_rep.score, version, rounds, spent, "patience")
