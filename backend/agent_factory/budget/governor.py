"""Token governor for the owner's 1B-token key.

Build phase (until the end of 18 Dec 2026): a 500M pool, no daily cap.
Afterwards: (1B - reserve - spent) spread evenly over the remaining days of a 90-day window, as a daily cap.
Every brief has a budget (default 5M), optionally split into per-agent slices.
Spend is kept in SQLite so restarts do not reset it.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ..interfaces import BudgetDecision, TraceEvent

CAP = 1_000_000_000
BUILD_POOL = 500_000_000
BUILD_START = datetime(2026, 12, 11)
BUILD_END = datetime(2026, 12, 19)  # exclusive: the pool lasts through 18 Dec
RESERVE = 100_000_000
DAYS = 90
BRIEF_DEFAULT = 5_000_000
CONTEXT_TARGET = 32_000
CONTEXT_HARD = 100_000  # per-call ceiling, below the key's 128k limit
THRESHOLDS = (0.5, 0.8, 0.95)
PACE_SLACK = 0.1  # downshift when spend runs this far ahead of the time elapsed

SAVING_NOTES = {
    "prompt caching": "cache hits on repeated prompt prefixes",
    "toon": "compact encoding of JSON tool output",
    "compaction": "rolling summaries of earlier agent steps",
    "llmlingua": "local LLMLingua-2 compression of long text",
    "output cap": "tool output cut to its head and tail",
}

Alert = dict[str, Any]


class Governor:
    def __init__(self, db_path: str | Path, *, now: Callable[[], datetime] = datetime.now):
        self.now = now
        self.alert_hooks: list[Callable[[Alert], None]] = []  # e.g. the email stream's sender
        self.alerts: list[Alert] = []
        self.briefs: dict[str, tuple[int, dict[str, int]]] = {}
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS budget_usage (ts REAL, day TEXT, run_id TEXT, agent_id TEXT, tokens INTEGER);
            CREATE INDEX IF NOT EXISTS budget_usage_run ON budget_usage (run_id, agent_id);
            CREATE TABLE IF NOT EXISTS budget_alerts (key TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS budget_state (key TEXT PRIMARY KEY, value INTEGER);
            CREATE TABLE IF NOT EXISTS budget_savings (how TEXT PRIMARY KEY, tokens INTEGER);
        """)

    # --- owner settings -------------------------------------------------
    def _state(self, key: str, default: int) -> int:
        row = self._db.execute("SELECT value FROM budget_state WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def configure(self, *, days: int | None = None, unlock_reserve: bool | None = None) -> None:
        with self._lock, self._db:
            for key, value in (("days", days), ("reserve_unlocked", unlock_reserve)):
                if value is not None:
                    self._db.execute("INSERT OR REPLACE INTO budget_state VALUES (?, ?)", (key, int(value)))

    # --- accounting -----------------------------------------------------
    def _spent(self, where: str = "1", *args: Any) -> int:
        return self._db.execute(f"SELECT COALESCE(SUM(tokens), 0) FROM budget_usage WHERE {where}", args).fetchone()[0]

    def _plan(self) -> dict[str, Any]:
        now = self.now()
        today = now.date().isoformat()
        spent, spent_today = self._spent(), self._spent("day = ?", today)
        if now < BUILD_END:
            elapsed = (now - BUILD_START) / (BUILD_END - BUILD_START)
            return {"phase": "build", "limit": BUILD_POOL, "spent": spent, "spent_today": spent_today, "daily": None,
                    "downshift": spent / BUILD_POOL > max(0.0, elapsed) + PACE_SLACK, "today": today}
        unlocked = bool(self._state("reserve_unlocked", 0))
        limit = CAP - (0 if unlocked else RESERVE)
        days_left = max(1, self._state("days", DAYS) - (now.date() - BUILD_END.date()).days)
        daily = max(0, limit - (spent - spent_today)) // days_left
        day_elapsed = (now - now.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds() / 86400
        return {"phase": "normal", "limit": limit, "spent": spent, "spent_today": spent_today, "daily": daily,
                "downshift": daily > 0 and spent_today / daily > day_elapsed + PACE_SLACK,
                "reserve_unlocked": unlocked, "today": today}

    def open_brief(self, run_id: str, *, tokens: int = 0, slices: dict[str, int] | None = None) -> None:
        self.briefs[run_id] = (tokens or BRIEF_DEFAULT, {a: n for a, n in (slices or {}).items() if n > 0})

    def check(self, *, run_id: str, agent_id: str, est_tokens: int) -> BudgetDecision:
        with self._lock:
            p = self._plan()
            brief, slices = self.briefs.get(run_id, (BRIEF_DEFAULT, {}))
            rooms = [("total budget exhausted" + ("; the owner can unlock the reserve" if p["phase"] == "normal" else ""),
                      p["limit"] - p["spent"]),
                     ("brief budget exhausted", brief - self._spent("run_id = ?", run_id))]
            if p["daily"] is not None:
                rooms.append(("daily cap reached; work queues until tomorrow", p["daily"] - p["spent_today"]))
            if agent_id in slices:
                rooms.append(("agent slice exhausted",
                              slices[agent_id] - self._spent("run_id = ? AND agent_id = ?", run_id, agent_id)))
        for reason, room in rooms:
            if est_tokens > room:
                return BudgetDecision(False, 0, reason, p["downshift"])
        return BudgetDecision(True, CONTEXT_TARGET // 2 if p["downshift"] else CONTEXT_TARGET, "", p["downshift"])

    def _save(self, event: TraceEvent) -> None:
        """Tokens kept out of prompts, by technique: event.data["saved"] plus prompt-cache hits."""
        saved = dict(event.data.get("saved") or {})
        if event.usage and event.usage.cached_tokens:
            saved["prompt caching"] = event.usage.cached_tokens
        with self._lock, self._db:
            for how, n in saved.items():
                if n > 0:
                    self._db.execute("INSERT INTO budget_savings VALUES (?, ?) ON CONFLICT(how) DO UPDATE "
                                     "SET tokens = tokens + excluded.tokens", (how, int(n)))

    def record(self, event: TraceEvent) -> None:
        self._save(event)
        if not event.usage or not event.usage.total:
            return
        now = self.now()
        with self._lock:
            with self._db:
                self._db.execute("INSERT INTO budget_usage VALUES (?, ?, ?, ?, ?)",
                                 (now.timestamp(), now.date().isoformat(), event.run_id, event.agent_id, event.usage.total))
            p = self._plan()
            scopes = [(f"{p['phase']}:total", p["spent"], p["limit"])]
            if p["daily"]:
                scopes.append((f"daily:{p['today']}", p["spent_today"], p["daily"]))
            fired = []
            for scope, spent, limit in scopes:
                for t in THRESHOLDS:
                    if spent >= t * limit:
                        with self._db:
                            new = self._db.execute("INSERT OR IGNORE INTO budget_alerts VALUES (?)", (f"{scope}:{t}",)).rowcount
                        if new:
                            fired.append({"scope": scope, "threshold": t, "spent": spent, "limit": limit, "phase": p["phase"]})
        for alert in fired:
            self.alerts.append(alert)
            for hook in self.alert_hooks:
                hook(alert)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            p = self._plan()
            briefs = {r: {"budget": b, "spent": self._spent("run_id = ?", r), "slices": s} for r, (b, s) in self.briefs.items()}
            savings = [{"how": h, "saved": n, "note": SAVING_NOTES.get(h, "")} for h, n in
                       self._db.execute("SELECT how, tokens FROM budget_savings ORDER BY tokens DESC")]
        return {**p, "cap": CAP, "build_pool": BUILD_POOL, "build_ends": "2026-12-18", "reserve": RESERVE,
                "remaining": p["limit"] - p["spent"], "context_target": CONTEXT_TARGET, "context_hard": CONTEXT_HARD,
                "briefs": briefs, "alerts": self.alerts[-20:], "savings": savings}
