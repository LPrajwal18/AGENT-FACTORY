"""Cron schedules and long-running agents. Runs only while the PC is on; missed runs catch up once on start."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable

from . import cron

Run = Callable[[str, str], Awaitable[Any]]  # (brief, source) -> runs to completion; source e.g. "schedule"
CATCH_UP_WINDOW = timedelta(days=7)  # shortcut: older misses are dropped, widen if the PC sleeps for weeks


class Scheduler:
    def __init__(self, run: Run, db_path: str | Path = ".local/factory.db", *, now: Callable[[], datetime] = datetime.now):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.run, self.now = run, now
        self.db = sqlite3.connect(db_path)
        self.db.execute("CREATE TABLE IF NOT EXISTS schedules (id TEXT PRIMARY KEY, brief TEXT, cron TEXT, "
                        "long_running INTEGER, last_run TEXT, enabled INTEGER DEFAULT 1)")
        self.tasks: set[asyncio.Task] = set()

    def add(self, id: str, brief: str, *, cron_expr: str | None = None, long_running: bool = False) -> None:
        if not cron_expr and not long_running:
            raise ValueError("a schedule needs a cron expression or long_running=True")
        if cron_expr:
            cron.parse(cron_expr)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO schedules VALUES (?, ?, ?, ?, ?, 1)",
                            (id, brief, cron_expr, int(long_running), self.now().isoformat()))

    def remove(self, id: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM schedules WHERE id = ?", (id,))

    def list(self) -> list[dict[str, Any]]:
        cols = ("id", "brief", "cron", "long_running", "last_run", "enabled")
        return [dict(zip(cols, r)) for r in self.db.execute(f"SELECT {', '.join(cols)} FROM schedules")]

    def due(self, now: datetime) -> list[dict[str, Any]]:
        """Cron schedules that fired at least once in (last_run, now]."""
        out = []
        for s in self.list():
            if not s["cron"] or not s["enabled"]:
                continue
            t = max(datetime.fromisoformat(s["last_run"]), now - CATCH_UP_WINDOW).replace(second=0, microsecond=0)
            fields = cron.parse(s["cron"])
            while (t := t + timedelta(minutes=1)) <= now:
                if cron.hit(fields, s["cron"], t):
                    out.append({**s, "missed": now - t >= timedelta(minutes=2)})
                    break
        return out

    def spawn(self, coro: Awaitable[Any]) -> asyncio.Task:
        task = asyncio.ensure_future(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    def tick(self) -> list[str]:
        now = self.now()
        fired = self.due(now)
        with self.db:
            for s in fired:
                self.db.execute("UPDATE schedules SET last_run = ? WHERE id = ?", (now.isoformat(), s["id"]))
        for s in fired:
            self.spawn(self.run(s["brief"], "schedule.catchup" if s["missed"] else "schedule"))
        return [s["id"] for s in fired]

    async def keep_alive(self, s: dict[str, Any], pause: float = 5.0) -> None:
        """A long-running agent: restart when its run ends, backing off on crashes (max 5 min)."""
        fails = 0
        while True:
            try:
                await self.run(s["brief"], "long_running")
                fails = 0
            except asyncio.CancelledError:
                raise
            except Exception:
                fails += 1
            await asyncio.sleep(pause if not fails else min(2 ** fails, 300))

    async def serve(self, every: float = 30.0) -> None:
        """Catch up missed runs, start long-running agents, then tick until cancelled."""
        for s in self.list():
            if s["long_running"] and s["enabled"]:
                self.spawn(self.keep_alive(s))
        try:
            while True:
                self.tick()
                await asyncio.sleep(every)
        finally:
            for t in list(self.tasks):
                t.cancel()
