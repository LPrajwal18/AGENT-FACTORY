"""SQL over Postgres, MySQL and SQLite: read-only by default, copy into a local SQLite mirror, writes need approval.

`tools.sql` in `.local/settings.json` maps a name to a URL: postgresql://…, mysql://user:pw@host/db, sqlite:///path.
The built-in name `mirror` is the local copy at `.local/mirror.sqlite`.
"""

from __future__ import annotations

import asyncio
import re
import sqlite3
from urllib.parse import unquote, urlparse

from . import base
from .base import EXTERNAL, NETWORK, SANDBOX, clip, settings, tool

READ_SQL = re.compile(r"^\s*(select|with|show|explain|describe|desc|values)\b", re.I)


def _url(db: str) -> str:
    if db == "mirror":
        return f"sqlite:///{base.LOCAL_DIR / 'mirror.sqlite'}"
    url = settings().get("sql", {}).get(db)
    if not url:
        raise PermissionError(f"unknown database {db!r}; add it under tools.sql in .local/settings.json")
    return url


def _connect(db: str, readonly: bool):
    u = urlparse(_url(db))
    if u.scheme == "sqlite":
        path = u.path[1:] if u.path.startswith("//") else u.path
        if readonly:
            return sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        return sqlite3.connect(path)
    if u.scheme.startswith("postgres"):
        import psycopg
        c = psycopg.connect(u.geturl())
        c.read_only = readonly
        return c
    if u.scheme.startswith("mysql"):
        import pymysql
        c = pymysql.connect(host=u.hostname, port=u.port or 3306, user=unquote(u.username or ""),
                            password=unquote(u.password or ""), database=u.path.lstrip("/"))
        if readonly:
            c.cursor().execute("SET SESSION TRANSACTION READ ONLY")
        return c
    raise ValueError(f"unsupported database scheme {u.scheme}")


def _single(sql: str) -> str:
    sql = sql.strip().rstrip(";")
    if ";" in sql:  # shortcut: rejects ';' inside string literals too, fine for agent-written queries
        raise PermissionError("one statement per call")
    return sql


def _run(db: str, sql: str, readonly: bool, limit: int | None):
    c = _connect(db, readonly)
    try:
        cur = c.cursor()
        cur.execute(sql)
        if cur.description is None:
            c.commit()
            return [], [], cur.rowcount
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(limit) if limit else cur.fetchall()
        return cols, rows, len(rows)
    finally:
        c.close()


def _table(cols, rows) -> str:
    """Compact tab-separated table: far fewer tokens than JSON."""
    return "\n".join(["\t".join(cols)] + ["\t".join("" if v is None else str(v) for v in r) for r in rows])


@tool("sql_query", "Run one read-only SQL query (SELECT/WITH/SHOW/EXPLAIN) on a configured database or 'mirror'.",
      {"db": {"type": "string"}, "sql": {"type": "string"}, "limit": {"type": "integer", "default": 200}},
      NETWORK, ["db", "sql"])
async def sql_query(args, ctx):
    sql = _single(args["sql"])
    if not READ_SQL.match(sql):
        raise PermissionError("read-only: use sql_write for changes")
    cols, rows, _ = await asyncio.to_thread(_run, args["db"], sql, True, int(args.get("limit", 200)))
    return clip(_table(cols, rows))


@tool("sql_mirror", "Copy a read-only query result into the local SQLite mirror as `table` (replaced). Query it with db='mirror'.",
      {"db": {"type": "string"}, "sql": {"type": "string"}, "table": {"type": "string"}}, SANDBOX)
async def sql_mirror(args, ctx):
    sql, table = _single(args["sql"]), args["table"]
    if not READ_SQL.match(sql) or not re.fullmatch(r"[A-Za-z_]\w*", table):
        raise PermissionError("mirror needs a read query and a plain table name")
    cols, rows, _ = await asyncio.to_thread(_run, args["db"], sql, True, None)
    quoted = ", ".join('"' + c.replace('"', "") + '"' for c in cols)
    base.LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(base.LOCAL_DIR / "mirror.sqlite") as m:
        m.execute(f'DROP TABLE IF EXISTS "{table}"')
        m.execute(f'CREATE TABLE "{table}" ({quoted})')
        m.executemany(f'INSERT INTO "{table}" VALUES ({",".join("?" * len(cols))})',
                      [tuple(v if isinstance(v, (int, float, str, bytes, type(None))) else str(v) for v in r) for r in rows])
    return f"mirrored {len(rows)} rows into mirror.{table}"


@tool("sql_write", "Run one INSERT/UPDATE/DELETE/DDL statement on a configured database (needs owner approval).",
      {"db": {"type": "string"}, "sql": {"type": "string"}}, EXTERNAL)
async def sql_write(args, ctx):
    _, _, n = await asyncio.to_thread(_run, args["db"], _single(args["sql"]), False, None)
    return f"ok, {n} rows affected"


TOOLS = [sql_query, sql_mirror, sql_write]
