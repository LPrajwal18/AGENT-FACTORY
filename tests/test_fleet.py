import asyncio

import httpx
from fastapi import FastAPI

from agent_factory.budget.governor import Governor
from agent_factory.evals import Case
from agent_factory.fleet import PREFIX, Fleet, make_fleet_router
from agent_factory.interfaces import TraceEvent, Usage
from agent_factory.manager import Manager, template
from agent_factory.providers import FakeProvider
from agent_factory.runtime import hirer
from agent_factory.scheduler import Scheduler


class Stub:
    """Manager stand-in: each run succeeds, fails, or hangs (to simulate a crash mid-run)."""

    def __init__(self, mode="ok"):
        self.mode, self.n = mode, 0

    async def run(self, brief, bp):
        self.n += 1
        rid = f"r{self.n}-{id(self)}"
        yield TraceEvent(rid, "run.start", "manager", 0)
        if self.mode == "hang":
            await asyncio.Event().wait()
        yield TraceEvent(rid, "llm", "manager", 0, usage=Usage(100, 20, cost_usd=0.01))
        data = {"output": f"{brief} done"} if self.mode == "ok" else {"output": "", "error": "boom"}
        yield TraceEvent(rid, "run.end", "manager", 0, data=data)


def test_deploy_run_versions_rollback_health(tmp_path):
    fleet = Fleet(tmp_path / "f.db", Stub())
    tid = fleet.deploy(template("sql-analyst"), name="Analyst", template_id="sql-analyst")
    assert fleet.stats(tid)["health"] == "idle"
    out = asyncio.run(fleet.run(tid))
    assert out["output"].endswith("done") and out["version"] == 1 and out["tokens"] == 120
    s = fleet.stats(tid)
    assert (s["runs7d"], s["success"], s["health"], s["cost7d"]) == (1, 1.0, "healthy", 0.01)

    _, bp = fleet.active(tid)
    bp.agents[0].system_prompt += " Always show the SQL."
    fleet.history.record(tid, bp.to_dict(), 0.9, promote=True)  # what an auto-promotion writes
    assert fleet.active(tid)[0] == 2
    assert [(v["v"], v["note"], v["current"]) for v in fleet.versions(tid)] == [
        ("v2", "auto-promoted improvement", True), ("v1", "deployed", False)]
    assert fleet.rollback(tid, "v1") == {"team": tid, "version": "v1", "from": "v2"}
    assert fleet.active(tid)[0] == 1

    fleet.manager = Stub("fail")
    for _ in range(3):
        asyncio.run(fleet.run(tid))
    assert fleet.stats(tid)["health"] == "failing" and fleet.stats(tid)["last_error"] == "boom"
    row = fleet.teams()[0]
    assert row["agents"] == 1 and row["trigger"] == "chat" and row["version"] == "v1"


def test_recovery_after_crash_and_restart(tmp_path):
    db = tmp_path / "f.db"
    fleet = Fleet(db, Stub("hang"))
    tid = fleet.deploy(template("sql-analyst"))

    async def crash():
        task = asyncio.create_task(fleet.run(tid))
        await asyncio.sleep(0.05)
        task.cancel()  # the process dies mid-run: the run row stays open

    asyncio.run(crash())
    assert fleet.stats(tid)["running"]

    async def restart():
        again = Fleet(db, Stub("ok"))
        rerun = again.recover()
        await asyncio.gather(*again.tasks)
        return again, rerun

    again, rerun = asyncio.run(restart())
    assert rerun == [tid]
    errors = [r[0] for r in again.db.execute("SELECT error FROM fleet_runs ORDER BY started")]
    assert errors == ["interrupted by crash or restart", None] and again.stats(tid)["last_source"] == "recovery"


def test_scheduler_integration_long_running_and_pause(tmp_path):
    db = tmp_path / "f.db"
    fallback_calls = []

    async def fallback(brief, source):
        fallback_calls.append(brief)

    holder = {}
    sched = Scheduler(lambda b, s: holder["run"](b, s), db)
    fleet = Fleet(db, Stub(), scheduler=sched)
    holder["run"] = fleet.scheduler_run(fallback)

    watcher = fleet.deploy(template("uptime-monitor"), long_running=True)
    s = {x["id"]: x for x in sched.list()}[watcher]
    assert s["brief"] == PREFIX + watcher and s["cron"] == "*/15 * * * *" and s["long_running"] == 1

    asyncio.run(holder["run"](PREFIX + watcher, "schedule"))
    asyncio.run(holder["run"]("plain brief", "chat"))
    assert fleet.stats(watcher)["runs7d"] == 1 and fallback_calls == ["plain brief"]

    fleet.manager = Stub("fail")
    try:
        asyncio.run(fleet.run(watcher, "long_running"))
        raise AssertionError("long-running failure must raise so keep_alive backs off")
    except RuntimeError:
        pass

    fleet.db.execute("INSERT INTO fleet_runs (run_id, team_id, version, source, started) "
                     "VALUES ('x', ?, 1, 'long_running', 0)", (watcher,))
    fleet.db.commit()
    assert fleet.recover() == []  # the scheduler restarts long-running teams itself

    fleet.pause(watcher)
    assert watcher not in {x["id"] for x in sched.list()} and fleet.stats(watcher)["health"] == "paused"
    fleet.resume(watcher)
    assert watcher in {x["id"] for x in sched.list()}


def test_improve_records_promotions_as_versions(tmp_path):
    fleet = Fleet(tmp_path / "f.db", Stub())
    tid = fleet.deploy(template("sql-analyst"))

    async def mutate(cfg, rep):
        return {**cfg, "brief": cfg["brief"] + " ok"}, 10

    cases = [Case("contains", "says ok", {"text": ["ok"]})]
    out = asyncio.run(fleet.improve(tid, cases, provider=None, model="", mutate=mutate))
    vs = fleet.history.versions(tid)
    assert out.version == 2 and vs[0]["score"] == 0.0 and vs[1]["promoted"] and len(vs) == 2 + 3
    assert fleet.active(tid)[0] == 2


def test_real_stack_runs_a_template(tmp_path):
    provider, gov = FakeProvider(), Governor(tmp_path / "f.db")
    m = Manager(provider, "m", hirer(provider, "m", budget=gov), budget=gov, workspace=str(tmp_path))
    fleet = Fleet(tmp_path / "f.db", m)
    tid = fleet.deploy(template("ai-product-team"))
    out = asyncio.run(fleet.run(tid))
    assert out["output"] and not out.get("error") and fleet.stats(tid)["health"] == "healthy"


def test_router(tmp_path):
    fleet = Fleet(tmp_path / "f.db", Stub())
    app = FastAPI()
    app.include_router(make_fleet_router(fleet))

    def client(host):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app, client=(host, 1)), base_url="http://t")

    async def main():
        async with client("127.0.0.1") as c, client("10.0.0.5") as lan:
            empty = (await c.get("/api/fleet")).json()
            assert empty["agents"] == [] and len(empty["templates"]) == 8
            assert (await lan.post("/api/fleet/deploy", json={"template": "sql-analyst"})).status_code == 403
            assert (await c.post("/api/fleet/deploy", json={"template": "nope"})).status_code == 400
            tid = (await c.post("/api/fleet/deploy", json={"template": "ai-product-team"})).json()["id"]
            assert (await c.post(f"/api/fleet/{tid}/run")).status_code == 202
            await asyncio.gather(*fleet.tasks)
            snap = (await c.get("/api/fleet")).json()
            assert snap["agents"][0]["runs7d"] == 1 and snap["versions"][0]["current"]
            assert next(t for t in snap["templates"] if t["id"] == "ai-product-team")["uses"] == "1"
            assert "pm" in snap["templates"][-1]["agents"]
            assert (await c.post(f"/api/fleet/{tid}/rollback", json={"version": "v9"})).status_code == 404
            assert (await c.post(f"/api/fleet/{tid}/rollback", json={"version": "v1"})).json()["version"] == "v1"
            assert (await c.get(f"/api/fleet/{tid}")).json()["blueprint"]["brief"]
            assert (await c.get("/api/fleet/missing")).status_code == 404

    asyncio.run(main())
