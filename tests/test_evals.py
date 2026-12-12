import asyncio
import http.server
import sqlite3
import sys
import threading

from agent_factory.evals import Case, History, generate, hillclimb, judge_scorer, score
from agent_factory.evals.checks import Report
from agent_factory.interfaces import ChatResult, Usage


class Judge:
    id = "fake"

    async def chat(self, messages, *, model, tools=None, max_tokens=4096, on_text=None):
        sys_ = messages[0].content
        if "eval cases" in sys_:
            return ChatResult('[{"check": "contains", "description": "says hi", "args": {"text": ["hi"]}},'
                              ' {"check": "rm -rf", "description": "bad"}]', usage=Usage(10, 10))
        return ChatResult('{"score": 7, "reason": "ok"}', usage=Usage(10, 5))

    async def embed(self, texts, *, model=None):
        return []


def test_generate_and_real_checks(tmp_path):
    cases, _ = asyncio.run(generate("say hi", ["greets"], Judge(), "m"))
    assert [c.check for c in cases] == ["contains", "judge"]

    db = tmp_path / "d.db"
    con = sqlite3.connect(db)
    con.execute("create table t (n int)")
    con.execute("insert into t values (3)")
    con.commit()
    con.close()
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    try:
        rep = asyncio.run(score([
            Case("tests", "pytest passes", {"cmd": f"{sys.executable} -m pytest -q -p no:cacheprovider"}),
            Case("tests", "no shells", {"cmd": "rm -rf /"}),
            Case("sql", "count", {"db": "d.db", "query": "select n from t", "expected": [[3]]}),
            Case("links", "links", {"urls": [f"{base}/", f"{base}/missing"]}),
            Case("judge", "good"),
        ], "hi", workspace=str(tmp_path), provider=Judge(), model="m"))
    finally:
        srv.shutdown()
    assert [r.score for r in rep.results] == [1.0, 0.0, 1.0, 0.5, 0.7]
    assert "refused" in rep.results[1].detail and rep.usage.total == 15
    s, usage = asyncio.run(judge_scorer(Judge(), "m")("t", "o", ["c"]))
    assert s == 0.7 and usage.total == 15


class FakeSqlTool:
    """Stands in for the registry's sql_query on a configured Postgres/MySQL database."""

    def __init__(self):
        self.calls = []

    async def run(self, args, ctx):
        self.calls.append(args)
        return "n\tname\n3\t\n4\tbob"


def test_sql_on_configured_database(tmp_path):
    tool = FakeSqlTool()
    cases = [Case("sql", "rows", {"db": "warehouse", "query": "select n, name from t", "expected": [[3, None], [4, "bob"]]}),
             Case("sql", "wrong", {"db": "warehouse", "query": "select 1", "expected": [[5, "x"]]})]
    rep = asyncio.run(score(cases, "", workspace=str(tmp_path), sql_tool=tool))
    assert [r.score for r in rep.results] == [1.0, 0.0] and tool.calls[0]["db"] == "warehouse"
    no_tool = asyncio.run(score(cases[:1], "", workspace=str(tmp_path)))
    assert no_tool.score == 0 and "no sql_query tool" in no_tool.results[0].detail


def test_hillclimb_promotes_and_stops(tmp_path):
    hist = History(tmp_path / "f.db")
    cases = [Case("contains", "words", {"text": ["a", "b", "c", "d"]})]
    async def run(cfg):
        return ("a" if cfg["n"] == 0 else "a b"), 100

    async def mutate(cfg, rep):
        return {"n": cfg["n"] + 1 if cfg["n"] < 1 else 2 + len(hist.versions("b"))}, 10

    out = asyncio.run(hillclimb("b", {"n": 0}, run, cases, brief_budget=1_000_000, history=hist, mutate=mutate))
    assert out.stop == "patience" and out.config == {"n": 1} and out.score == 0.5 and out.rounds == 4
    assert [v["promoted"] for v in hist.versions("b")] == [False, True, False, False, False]
    assert hist.promoted("b")["config"] == {"n": 1}

    capped = asyncio.run(hillclimb("c", {"n": 0}, run, cases, brief_budget=2000, history=hist, mutate=mutate,
                                   baseline=Report(0.25, [])))
    assert capped.stop == "budget" and capped.spent == 220 and capped.rounds == 2


def test_judge_reads_a_reply_cut_off_after_the_score():
    from agent_factory.evals.checks import judge

    class Cut:
        async def chat(self, messages, *, model, max_tokens=4096, **kw):
            assert max_tokens >= 600
            return ChatResult('{"score": 8, "reason": "Table has three rows, cells conc', usage=Usage(10, 200))

    s, reason, _ = asyncio.run(judge("table is small", "out", Cut(), "m"))
    assert s == 0.8 and reason.startswith('{"score"')


def test_contains_unescapes_fixture_newlines():
    import asyncio
    from agent_factory.evals.checks import Case, score

    needle = 'P1DT2H30M\\n90000'
    output = 'example P1DT2H30M\n90000 seconds'
    rep = asyncio.run(score([Case('contains', 'iso', {'text': [needle]})], output))
    assert rep.score == 1.0
