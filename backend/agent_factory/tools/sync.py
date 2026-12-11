"""Incremental connector sync into memory: GitHub issues/PRs, Gmail, Drive (Docs, Sheets, Slides, files), SQL tables.

`tools.sync_sources` in `.local/settings.json`:
  {"github": ["owner/repo"], "gmail": {"query": "in:inbox", "days": 30}, "drive": {"query": "", "days": 90},
   "sql": [{"db": "shop", "table": "orders", "cursor": "updated_at", "key": "id"}]}
Watermarks live in `.local/sync-state.json`. Each run takes the oldest unsynced items first, at most MAX_ITEMS per
source, so a large backlog drains over several runs. Every item is a memory document (source ending in '#'), so a
re-synced item replaces its old copy. Start `serve(store)` as a background task; `sync_all` runs one pass on demand.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from ..interfaces import MemoryStore
from . import base, github, google, sql
from .base import http, settings
from .files import INGESTABLE, extract_text

log = logging.getLogger(__name__)
MAX_ITEMS = 200
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
DRIVE = "https://www.googleapis.com/drive/v3/files"
IDENT = re.compile(r"[A-Za-z_][\w.]*")


def _state_file() -> Path:
    return base.LOCAL_DIR / "sync-state.json"


def load_state() -> dict:
    f = _state_file()
    return json.loads(f.read_text()) if f.exists() else {}


def _save_state(state: dict) -> None:
    base.LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    _state_file().write_text(json.dumps(state, indent=2, default=str))


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


async def sync_github(repo: str, since: str | None, store: MemoryStore):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError(f"bad repo {repo!r}")
    params = {"state": "all", "sort": "updated", "direction": "asc", "per_page": 100, **({"since": since} if since else {})}
    n, wm = 0, since
    for page in range(1, MAX_ITEMS // 100 + 1):
        items = (await http("GET", f"{github.API}/repos/{repo}/issues", headers=github._headers(),
                            params={**params, "page": page})).json()
        for it in items:
            kind = "Pull request" if "pull_request" in it else "Issue"
            labels = ", ".join(lb["name"] for lb in it.get("labels", []))
            text = (f"{kind} {repo}#{it['number']}: {it['title']}\nState: {it['state']} · by {it['user']['login']}"
                    f" · updated {it['updated_at']}{' · labels: ' + labels if labels else ''}\n{it['html_url']}\n\n"
                    f"{it.get('body') or ''}")
            await store.add(text, source=f"github:{repo}#{it['number']}#")
            n, wm = n + 1, it["updated_at"]  # `since` is inclusive: the last item repeats next run, harmlessly
        if len(items) < 100:
            break
    return n, wm


async def sync_gmail(cfg: dict, since: int | None, store: MemoryStore):
    after = since or int(time.time()) - int(cfg.get("days", 30)) * 86400
    q, ids, token = f"{cfg.get('query', '')} after:{after}".strip(), [], None
    # ids are cheap and come newest first; we want the oldest. shortcut: >10k unsynced mails skips the oldest, lower `days`
    while len(ids) < 10_000:
        d = (await http("GET", f"{GMAIL}/messages", headers=await google._auth(),
                        params={"q": q, "maxResults": 500, **({"pageToken": token} if token else {})})).json()
        ids += [m["id"] for m in d.get("messages", [])]
        if not (token := d.get("nextPageToken")):
            break
    n, wm = 0, since
    for mid in reversed(ids[-MAX_ITEMS:]):
        msg = (await http("GET", f"{GMAIL}/messages/{mid}", headers=await google._auth())).json()
        await store.add(google._gmail_text(msg), source=f"gmail:{mid}#")
        n, wm = n + 1, int(msg["internalDate"]) // 1000 - 1  # -1: same-second neighbours are re-read, not lost
    return n, wm


async def _drive_text(f: dict) -> str:
    mime, headers = f["mimeType"], await google._auth()
    export = {"application/vnd.google-apps.document": "text/plain",
              "application/vnd.google-apps.spreadsheet": "text/csv",  # shortcut: first sheet only, use the Sheets API for all tabs
              "application/vnd.google-apps.presentation": "text/plain"}.get(mime)
    if export:
        return (await http("GET", f"{DRIVE}/{f['id']}/export", headers=headers, params={"mimeType": export})).text
    ext = Path(f["name"]).suffix.lower()
    if ext not in INGESTABLE or int(f.get("size", 0)) > 20_000_000:
        return ""
    data = (await http("GET", f"{DRIVE}/{f['id']}", headers=headers, params={"alt": "media"})).content
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / f"file{ext}"
        p.write_bytes(data)
        return await asyncio.to_thread(extract_text, p)


async def sync_drive(cfg: dict, since: str | None, store: MemoryStore):
    since = since or _iso(time.time() - int(cfg.get("days", 90)) * 86400)
    q = f"modifiedTime > '{since}' and trashed = false and mimeType != 'application/vnd.google-apps.folder'"
    if cfg.get("query"):
        q += f" and ({cfg['query']})"
    d = (await http("GET", DRIVE, headers=await google._auth(), params={
        "q": q, "orderBy": "modifiedTime", "pageSize": min(MAX_ITEMS, 1000),
        "fields": "files(id,name,mimeType,modifiedTime,size,webViewLink)"})).json()
    n, wm = 0, since
    for f in d.get("files", []):
        if text := await _drive_text(f):
            await store.add(f"{f['name']}\n{f.get('webViewLink', '')}\n\n{text}", source=f"drive:{f['id']}#")
            n += 1
        wm = f["modifiedTime"]
    return n, wm


def _sql_rows(src: dict, since):
    db, table, cur = src["db"], src["table"], src["cursor"]
    if not (IDENT.fullmatch(table) and IDENT.fullmatch(cur) and IDENT.fullmatch(src.get("key", cur))):
        raise ValueError("table, cursor and key must be plain identifiers")
    c = sql._connect(db, readonly=True)
    try:
        ph = "?" if isinstance(c, sql.sqlite3.Connection) else "%s"
        where, args = (f" WHERE {cur} > {ph}", (since,)) if since is not None else ("", ())
        k = c.cursor()
        k.execute(f"SELECT * FROM {table}{where} ORDER BY {cur} LIMIT {MAX_ITEMS}", args)
        cols = [x[0] for x in k.description]
        return [dict(zip(cols, r)) for r in k.fetchall()]
    finally:
        c.close()


async def sync_sql(src: dict, since, store: MemoryStore):
    rows = await asyncio.to_thread(_sql_rows, src, since)
    key, name, wm = src.get("key", src["cursor"]), f"{src['db']}.{src['table']}", since
    for r in rows:
        text = f"Row of {name}\n" + "\n".join(f"{k}: {v}" for k, v in r.items() if v is not None)
        await store.add(text, source=f"sql:{name}:{r[key]}#")
        v = r[src["cursor"]]
        wm = v if isinstance(v, (int, float)) else str(v)
    return len(rows), wm


def _jobs(cfg: dict):
    for repo in cfg.get("github", []):
        yield f"github:{repo}", lambda s, st, repo=repo: sync_github(repo, s, st)
    if cfg.get("gmail") is not None:  # {} means defaults
        yield "gmail", lambda s, st: sync_gmail(cfg["gmail"] if isinstance(cfg["gmail"], dict) else {}, s, st)
    if cfg.get("drive") is not None:
        yield "drive", lambda s, st: sync_drive(cfg["drive"] if isinstance(cfg["drive"], dict) else {}, s, st)
    for src in cfg.get("sql", []):
        yield f"sql:{src['db']}.{src['table']}", lambda s, st, src=src: sync_sql(src, s, st)


async def sync_all(store: MemoryStore) -> dict[str, dict]:
    """Run every configured source once. One failing source never stops the others. Returns per-source results."""
    state, results = load_state(), {}
    for name, job in _jobs(settings().get("sync_sources", {})):
        prev = state.get(name, {})
        try:
            n, wm = await job(prev.get("watermark"), store)
            state[name] = {"watermark": wm, "last_run": _iso(time.time()), "added": n, "total": prev.get("total", 0) + n}
        except Exception as e:
            log.warning("sync %s failed: %s", name, type(e).__name__)
            state[name] = {**prev, "last_run": _iso(time.time()), "error": f"{type(e).__name__}: {e}"[:300]}
        results[name] = state[name]
        _save_state(state)
    return results


async def serve(store: MemoryStore, every_s: float = 3600) -> None:
    """Run forever: one pass on start (catches up after the PC was off), then every `every_s`."""
    while True:
        try:
            await sync_all(store)
        except Exception as e:  # e.g. a malformed sync_sources; retry next round
            log.warning("sync round failed: %s", type(e).__name__)
        await asyncio.sleep(every_s)
