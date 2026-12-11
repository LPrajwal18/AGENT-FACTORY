"""Data ingest into a MemoryStore: watched local folders and scheduled connector syncs.

A connector sync is a read tool call whose output is stored: `tools.sync` in `.local/settings.json` is a list of
{"name": "repo-issues", "tool": "github_read", "args": {"path": "/repos/o/r/issues"}}. The scheduler calls `run_syncs`.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from ..interfaces import MemoryStore, RunContext
from . import base
from .base import NETWORK, Registry, settings
from .files import IMAGES, TEXT, extract_text

log = logging.getLogger(__name__)
INGESTABLE = TEXT | IMAGES | {".pdf", ".docx", ".xlsx", ".xlsm"}


def chunks(text: str, size: int = 2000) -> list[str]:
    """Paragraph-packed chunks of at most ~size chars."""
    out, cur = [], ""
    for para in text.split("\n\n"):
        while len(para) > size:
            out.append(para[:size])
            para = para[size:]
        if len(cur) + len(para) > size and cur:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{para}" if cur else para
    return [c for c in out + [cur] if c.strip()]


async def ingest_folder(folder: str | Path, store: MemoryStore) -> int:
    """Index new or changed files once. Mtimes are kept in `.local/ingest-state.json`. Returns files indexed."""
    state_file = base.LOCAL_DIR / "ingest-state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    n = 0
    for p in sorted(Path(folder).rglob("*")):
        if not p.is_file() or p.suffix.lower() not in INGESTABLE or state.get(str(p)) == p.stat().st_mtime:
            continue
        try:
            text = await asyncio.to_thread(extract_text, p)
        except Exception as e:
            log.warning("ingest skipped %s: %s", p.name, type(e).__name__)
            continue
        for i, c in enumerate(chunks(text)):
            await store.add(c, source=f"{p}#{i}")
        state[str(p)] = p.stat().st_mtime
        n += 1
    base.LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(state))
    return n


async def watch(folder: str | Path, store: MemoryStore, every_s: float = 30) -> None:
    """Run forever; start as a background task. shortcut: mtime polling, switch to watchdog if folders get huge."""
    while True:
        await ingest_folder(folder, store)
        await asyncio.sleep(every_s)


async def run_syncs(registry: Registry, store: MemoryStore, ctx: RunContext) -> dict[str, int]:
    """Run every configured connector sync; only read tools (level <= 2) may be used. Returns chunks per sync."""
    done = {}
    for s in settings().get("sync", []):
        t = registry.tools.get(s["tool"])
        if t is None or t.spec.level > NETWORK:
            log.warning("sync %s skipped: %s is not a read tool", s.get("name"), s["tool"])
            continue
        out = await registry.call(s["tool"], s.get("args", {}), ctx)
        if out.startswith("error:"):
            log.warning("sync %s failed", s.get("name"))
            continue
        parts = chunks(out)
        for i, c in enumerate(parts):
            await store.add(c, source=f"sync:{s.get('name', s['tool'])}#{i}")
        done[s.get("name", s["tool"])] = len(parts)
    return done
