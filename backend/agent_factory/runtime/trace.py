"""Trace storage in SQLite (`.local/factory.db`, 90-day retention) and replay of a run from its trace."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from ..interfaces import ChatResult, Message, ToolCall, ToolSpec, TraceEvent, Usage

RETENTION_DAYS = 90


def to_event(body: str) -> TraceEvent:
    d = json.loads(body)
    d["usage"] = Usage(**d["usage"]) if d.get("usage") else None
    return TraceEvent(**d)


class TraceStore:
    def __init__(self, path: str | Path, retention_days: int = RETENTION_DAYS):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS trace_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts_ms INTEGER,
                                                     type TEXT, agent_id TEXT, body TEXT);
            CREATE INDEX IF NOT EXISTS trace_events_run ON trace_events (run_id, seq);
        """)
        self.purge(retention_days)

    def purge(self, days: int = RETENTION_DAYS) -> int:
        with self._lock, self._db:
            return self._db.execute("DELETE FROM trace_events WHERE ts_ms < ?",
                                    (int((time.time() - days * 86400) * 1000),)).rowcount

    def append(self, ev: TraceEvent) -> int:
        with self._lock, self._db:
            return self._db.execute("INSERT INTO trace_events (run_id, ts_ms, type, agent_id, body) VALUES (?, ?, ?, ?, ?)",
                                    (ev.run_id, ev.ts_ms, ev.type, ev.agent_id, json.dumps(asdict(ev), default=str))).lastrowid

    def events(self, run_id: str, after: int = 0) -> list[tuple[int, TraceEvent]]:
        with self._lock:
            rows = self._db.execute("SELECT seq, body FROM trace_events WHERE run_id = ? AND seq > ? ORDER BY seq",
                                    (run_id, after)).fetchall()
        return [(seq, to_event(body)) for seq, body in rows]

    def runs(self, limit: int = 50) -> list[dict[str, Any]]:
        """Newest runs with totals: tokens, cost, latency and how the run ended."""
        with self._lock:
            rows = self._db.execute("""
                SELECT run_id, MIN(ts_ms), MAX(ts_ms), COUNT(*),
                       SUM(COALESCE(json_extract(body, '$.usage.input_tokens'), 0)
                           + COALESCE(json_extract(body, '$.usage.output_tokens'), 0)),
                       SUM(COALESCE(json_extract(body, '$.usage.cost_usd'), 0)),
                       SUM(type = 'run.end' AND json_extract(body, '$.data.error') IS NULL),
                       SUM(type = 'run.end')
                FROM trace_events GROUP BY run_id ORDER BY MIN(ts_ms) DESC LIMIT ?""", (limit,)).fetchall()
        return [{"run_id": r, "started_ms": a, "dur_ms": b - a, "events": n, "tokens": tok, "cost_usd": round(cost, 6),
                 "status": "running" if not ends else ("ok" if ok == ends else "failed")}
                for r, a, b, n, tok, cost, ok, ends in rows]


async def record(events: AsyncIterator[TraceEvent], store: TraceStore) -> AsyncIterator[TraceEvent]:
    """Store every event of a stream (a Manager run or a single agent) and pass it through."""
    async for ev in events:
        store.append(ev)
        yield ev


async def replay(store: TraceStore, run_id: str, speed: float = 0) -> AsyncIterator[TraceEvent]:
    """Re-emit a stored run; speed 1 keeps the original timing, 0 is instant."""
    last = None
    for _, ev in store.events(run_id):
        if speed and last is not None:
            await asyncio.sleep(max(0, ev.ts_ms - last) / 1000 / speed)
        last = ev.ts_ms
        yield ev


class ReplayProvider:
    """Feeds an agent the model replies recorded in a trace, so a run re-executes without model calls.
    Usage is zero: replays cost no tokens."""

    id = "replay"

    def __init__(self, store: TraceStore, run_id: str, agent_id: str | None = None):
        self.replies = [ChatResult(ev.data.get("text", ""), [ToolCall(**c) for c in ev.data.get("tool_calls", [])],
                                   Usage(), ev.data.get("model", ""))
                        for _, ev in store.events(run_id)
                        if ev.type == "llm" and (agent_id is None or ev.agent_id == agent_id) and "text" in ev.data]

    async def chat(self, messages: list[Message], *, model: str, tools: list[ToolSpec] | None = None,
                   max_tokens: int = 4096, on_text: Callable[[str], None] | None = None) -> ChatResult:
        if not self.replies:
            raise LookupError("trace has no more recorded model replies")
        return self.replies.pop(0)

    async def embed(self, texts: list[str], *, model: str | None = None) -> list[list[float]]:
        raise NotImplementedError("replay has no embeddings")
