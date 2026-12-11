"""90-day trace retention. Memories (vault + vectors) are never purged.

Convention: every trace table in the runtime's SQLite store has a `ts_ms` column (epoch ms); rows older than the
cutoff are deleted from each of them. Run screenshots under workspaces are purged by the same age.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

DAY_MS = 86_400_000


def purge_traces(db_path: str | Path, days: int = 90, screenshots_root: str | Path | None = None) -> int:
    """Delete trace rows (and old run screenshots) older than `days`. Returns rows deleted. Call daily."""
    cutoff = int(time.time() * 1000) - days * DAY_MS
    deleted = 0
    if Path(db_path).exists():
        with sqlite3.connect(db_path) as db:
            tables = [r[0] for r in db.execute("select name from sqlite_master where type='table'")]
            for t in tables:
                if any(c[1] == "ts_ms" for c in db.execute(f'pragma table_info("{t}")')):
                    deleted += db.execute(f'delete from "{t}" where ts_ms < ?', (cutoff,)).rowcount
    if screenshots_root:
        for p in Path(screenshots_root).glob("**/screenshots/*.png"):
            if p.stat().st_mtime * 1000 < cutoff:
                p.unlink()
    return deleted
