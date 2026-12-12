"""Eval cases and the real checks behind them: tests pass, SQL result matches, links work, text present, LLM judge."""

from __future__ import annotations

import asyncio
import os
import sys
import json
import re
import shlex
import sqlite3
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_factory.interfaces import Message, Provider, RunContext, Tool, Usage

CHECKS = ("judge", "contains", "tests", "sql", "links")


def _unescape_text(s: str) -> str:
    """Eval fixtures sometimes store needles with literal \\n / \\t sequences from JSON dumps."""
    if not isinstance(s, str):
        return ""
    if "\\n" in s or "\\t" in s or "\\r" in s:
        return s.replace("\\n", "\n").replace("\\t", "\t").replace("\\r", "\r")
    return s


TEST_RUNNERS = {"pytest", "npm", "pnpm", "yarn", "node", "go", "cargo"}

CASE_PROMPT = """Write eval cases for the deliverable of this brief. Prefer real checks over judgement.
Check types:
- "tests": {"cmd": "pytest -q"} run in the workspace, passes on exit code 0 (runners: pytest, npm, node, go, cargo)
- "sql": {"db": "<sqlite path or configured database name>", "query": "<select>", "expected": [[row values]]}
- "links": {"urls": [...]} (empty list = every link in the output) must answer HTTP < 400
- "contains": {"text": ["must appear", ...]}
- "judge": {} an LLM grades the output against the description
Do not invent numeric answers you have not verified (compute carefully, or check for a function name / pytest instead).
Reply with JSON only: [{"check": "<type>", "description": "<what is checked>", "args": {...}}]. At most 8 cases."""


@dataclass
class Case:
    check: str
    description: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class Result:
    case: Case
    score: float  # 0..1
    detail: str = ""


@dataclass
class Report:
    score: float
    results: list[Result]
    usage: Usage = field(default_factory=Usage)

    def failures(self) -> list[str]:
        return [f"{r.case.check}: {r.case.description} ({r.detail})" for r in self.results if r.score < 1]


def parse_json(text: str) -> Any:
    """Largest JSON object/array in an LLM reply (same as manager.blueprint.parse_json; modules don't share code)."""
    best, size, dec = None, 0, json.JSONDecoder()
    for m in re.finditer(r"[\[{]", text):
        try:
            v, end = dec.raw_decode(text, m.start())
        except json.JSONDecodeError:
            continue
        if end - m.start() > size:
            best, size = v, end - m.start()
    return best


def add(u: Usage, v: Usage) -> None:
    u.input_tokens += v.input_tokens
    u.output_tokens += v.output_tokens
    u.cached_tokens += v.cached_tokens
    u.cost_usd += v.cost_usd


async def generate(brief: str, criteria: list[str], provider: Provider, model: str) -> tuple[list[Case], Usage]:
    """Cases from the brief and success criteria; every criterion also gets a judge case so none goes unchecked."""
    res = await provider.chat([Message("system", CASE_PROMPT), Message(
        "user", f"Brief: {brief}\nSuccess criteria:\n" + "\n".join(f"- {c}" for c in criteria))],
        model=model, max_tokens=1500)
    raw = parse_json(res.text)
    cases = [Case(c["check"], str(c.get("description", "")), c.get("args") if isinstance(c.get("args"), dict) else {})
             for c in (raw if isinstance(raw, list) else []) if isinstance(c, dict) and c.get("check") in CHECKS]
    return cases[:8] + [Case("judge", c) for c in criteria], res.usage


def _runner_ok(argv: list[str]) -> bool:
    if not argv:
        return False
    exe = Path(argv[0]).name
    return exe in TEST_RUNNERS or (exe.startswith("python") and argv[1:3] in (["-m", "pytest"], ["-m", "unittest"]))


async def check_tests(args: dict, workspace: str) -> tuple[float, str]:
    argv = shlex.split(str(args.get("cmd", "pytest -q")))
    if not _runner_ok(argv):  # cases come from an LLM: only known test runners, never an arbitrary shell
        return 0.0, f"refused command {argv[:1]}"
    # API process PATH is often bare; run pytest via this interpreter and put its bin first
    if Path(argv[0]).name == "pytest":
        argv = [sys.executable, "-m", "pytest", *argv[1:]]
    env = os.environ.copy()
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    p = await asyncio.create_subprocess_exec(*argv, cwd=workspace, env=env, stdout=asyncio.subprocess.PIPE,
                                             stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), timeout=float(args.get("timeout", 600)))
    except asyncio.TimeoutError:
        p.kill()
        return 0.0, "timed out"
    return float(p.returncode == 0), out.decode(errors="replace")[-400:]


def _cells(rows) -> list[list[str]]:
    """Compare as text: the sql_query tool returns a tab-separated table, SQLite returns typed values."""
    return [["" if v is None else str(v) for v in r] for r in rows or []]


def _sqlite_rows(path: Path, query: str) -> list:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return con.execute(query).fetchall()
    finally:
        con.close()


async def check_sql(args: dict, workspace: str, sql_tool: Tool | None) -> tuple[float, str]:
    """`db` is a SQLite file path, or a database name configured for the sql_query tool (Postgres, MySQL, mirror)."""
    db = str(args["db"])
    path = Path(db) if Path(db).is_absolute() else Path(workspace, db)
    if path.is_file():
        rows = _cells(await asyncio.to_thread(_sqlite_rows, path, args["query"]))
    elif sql_tool is None:
        return 0.0, f"{db} is not a file and no sql_query tool was given"
    else:
        table = await sql_tool.run({"db": db, "sql": args["query"], "limit": 1000},
                                   RunContext("evals", "evals", workspace))
        rows = [line.split("\t") for line in table.splitlines()[1:]]  # first line is the header
    return float(rows == _cells(args.get("expected"))), f"got {rows[:5]}"


def _url_ok(url: str) -> bool:
    for method in ("HEAD", "GET"):  # some servers reject HEAD
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method=method,
                                                               headers={"User-Agent": "agent-factory-evals"}),
                                        timeout=10) as r:
                return r.status < 400
        except Exception:
            continue
    return False


async def check_links(args: dict, output: str) -> tuple[float, str]:
    urls = [u for u in (args.get("urls") or re.findall(r"https?://[^\s)\]>\"']+", output)) if u.startswith("http")]
    if not urls:
        return 0.0, "no links"
    ok = await asyncio.gather(*(asyncio.to_thread(_url_ok, u) for u in urls))
    return sum(ok) / len(urls), "broken: " + ", ".join(u for u, g in zip(urls, ok) if not g)


async def judge(description: str, output: str, provider: Provider, model: str) -> tuple[float, str, Usage]:
    res = await provider.chat([Message("system", "Grade the output against the criterion. Reply with JSON only: "
                                       '{"score": <0-10>, "reason": "<one line>"}'),
                               Message("user", f"Criterion: {description}\n\nOutput:\n{output[-20000:]}")],
                              model=model, max_tokens=600)  # headroom: some models spend output on reasoning
    v = parse_json(res.text)
    score = v.get("score") if isinstance(v, dict) else None
    if not isinstance(score, (int, float)) and (m := re.search(r'"score"\s*:\s*"?(\d+(?:\.\d+)?)', res.text)):
        score, v = float(m.group(1)), {"reason": res.text}  # reply cut off after the score
    if not isinstance(score, (int, float)):
        return 0.0, "unparseable judge reply", res.usage
    return max(0.0, min(1.0, score / 10)), str(v.get("reason", "")), res.usage


async def score(cases: list[Case], output: str, *, workspace: str = ".", provider: Provider | None = None,
                model: str = "", sql_tool: Tool | None = None) -> Report:
    """`sql_tool` is the registry's sql_query tool, needed for SQL cases on configured (non-file) databases."""
    usage = Usage()

    async def one(c: Case) -> Result:
        try:
            if c.check == "tests":
                return Result(c, *await check_tests(c.args, workspace))
            if c.check == "sql":
                return Result(c, *await check_sql(c.args, workspace, sql_tool))
            if c.check == "links":
                return Result(c, *await check_links(c.args, output))
            if c.check == "contains":
                want = [_unescape_text(t) for t in c.args.get("text") or [] if t]
                hay = _unescape_text(output).lower()
                found = [t for t in want if t.lower() in hay]
                return Result(c, len(found) / len(want) if want else 0.0, f"missing {set(want) - set(found)}")
            if provider is None:
                return Result(c, 0.0, "no judge provider")
            s, why, u = await judge(c.description, output, provider, model)
            add(usage, u)
            return Result(c, s, why)
        except Exception as e:
            return Result(c, 0.0, f"{type(e).__name__}: {e}")

    results = list(await asyncio.gather(*(one(c) for c in cases)))
    return Report(sum(r.score for r in results) / len(results) if results else 0.0, results, usage)


def judge_scorer(provider: Provider, model: str):
    """Adapter for Manager(scorer=...): grades one agent's output against the brief's success criteria."""

    async def scorer(task: str, output: str, criteria: list[str]) -> tuple[float, Usage]:
        rep = await score([Case("judge", f"{task}\nCriteria: {'; '.join(criteria)}")], output,
                          provider=provider, model=model)
        return rep.score, rep.usage

    return scorer
