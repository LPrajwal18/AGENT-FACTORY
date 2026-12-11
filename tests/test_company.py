import asyncio
import re

import httpx
from fastapi import FastAPI

from agent_factory.company import BENCH_DAYS, Company, make_company_router
from agent_factory.fleet import Fleet
from agent_factory.interfaces import TraceEvent, Usage
from agent_factory.manager import Manager, build, template
from agent_factory.providers import FakeProvider

BEHAVIOR: dict[str, dict] = {}  # employee id -> {"ok": bool, "q": eval quality, "cost": usd per run}


class ScriptAgent:
    def __init__(self, spec):
        self.spec = spec

    async def run(self, task, ctx):
        base = self.spec.id.split(".")[0].rstrip("r") if self.spec.id not in BEHAVIOR else self.spec.id
        b = {"ok": True, "q": 0.9, "cost": 0.01, **BEHAVIOR.get(base, {})}
        await asyncio.sleep(0.01)
        yield TraceEvent(ctx.run_id, "llm", self.spec.id, 0, usage=Usage(100, 50, cost_usd=b["cost"]))
        if self.spec.role == "critic":
            yield TraceEvent(ctx.run_id, "run.end", self.spec.id, 0, data={"output": '{"approve": true, "issues": []}'})
        elif b["ok"]:
            yield TraceEvent(ctx.run_id, "run.end", self.spec.id, 0, data={"output": f"q={b['q']}"})
        else:
            yield TraceEvent(ctx.run_id, "run.end", self.spec.id, 0, data={"error": "tool crashed"})


async def scorer(task, out, criteria):
    m = re.search(r"q=([\d.]+)", out)
    return (float(m[1]) if m else 0.5), Usage(10, 2)


def company(tmp_path, clock=None, fire_below=0.0):
    m = Manager(FakeProvider(), "m", ScriptAgent, scorer=scorer, workspace=str(tmp_path), retries=0,
                fire_below=fire_below)

    async def retrain(e):
        return e["prompt"] + " Double-check every answer."

    kw = {"now": clock} if clock else {}
    return Company(tmp_path / "f.db", m, retrain=retrain, **kw)


def plan(*roles):
    return build("brief", {"team": [{"role": r, "task": f"{r} task"} for r in roles]})


def run(c, bp, brief="brief"):
    async def go():
        return [e async for e in c.run(brief, bp)]
    return asyncio.run(go())


def test_staffs_from_roster_and_hires_only_when_needed(tmp_path):
    BEHAVIOR.clear()
    c = company(tmp_path)
    evs = run(c, plan("research", "coding"), "first brief")
    assert evs[-1].type == "run.end" and not evs[-1].data.get("error")
    hires = [(x["role"], x["reason"]) for x in c.hiring_log() if x["action"] == "hire"]
    assert sorted(r for r, _ in hires) == ["coding", "critic", "research"]
    assert all("no " in why and "on the roster" in why for _, why in hires)

    run(c, plan("research"), "second brief")
    assert len([x for x in c.hiring_log() if x["action"] == "hire"]) == 3  # nobody new
    scout = next(e for e in c.roster() if e["role"] == "research")
    assert scout["runs"] == 2 and scout["successes"] == 2 and scout["skills"][0] == "research task"
    assert scout["eval_score"] == 0.9 and scout["cost_per_success"] == 0.01 and scout["memory_scope"] == scout["id"]


def test_parallel_briefs_hire_when_everyone_is_busy(tmp_path):
    BEHAVIOR.clear()
    c = company(tmp_path)
    run(c, plan("data"))

    async def both():
        async def one():
            return [e async for e in c.run("b", plan("data"))]
        await asyncio.gather(one(), one())

    asyncio.run(both())
    data_hires = [x for x in c.hiring_log() if x["action"] == "hire" and x["role"] == "data"]
    assert len(data_hires) == 2 and "busy" in data_hires[0]["reason"]
    assert not c.busy


def test_reviews_fire_bench_retrain_promote_and_log_reasons(tmp_path):
    BEHAVIOR.clear()
    c = company(tmp_path)
    run(c, plan("research", "data", "support", "sales"))
    ids = {e["role"]: e["id"] for e in c.roster()}
    BEHAVIOR.update({ids["research"]: {"ok": False}, ids["data"]: {"q": 0.0}, ids["support"]: {"q": 0.3},
                     ids["sales"]: {"q": 1.0}})
    for _ in range(5):
        run(c, plan("research"))  # a failing teammate sinks its whole brief, so it works alone here
        run(c, plan("data", "support", "sales"))

    decisions = {d["employee"]: d for d in asyncio.run(c.review())}
    assert decisions[ids["research"]]["action"] == "fire" and "below 0.3" in decisions[ids["research"]]["reason"]
    assert decisions[ids["data"]]["action"] == "bench"
    assert decisions[ids["support"]]["action"] == "retrain"
    assert decisions[ids["sales"]]["action"] == "promote"
    status = {e["id"]: e for e in c.roster()}
    assert status[ids["research"]]["status"] == "fired" and status[ids["data"]]["status"] == "benched"
    assert status[ids["support"]]["version"] == 2 and status[ids["data"]]["version"] == 2  # benched ones retrain too
    assert status[ids["sales"]]["rank"] == "mid"
    assert c.versions(ids["support"])[-1]["prompt"].endswith("Double-check every answer.")
    assert asyncio.run(c.review()) == []  # nothing new until 3 more runs since each decision
    for _ in range(3):
        run(c, plan("support"))
    again = {d["employee"]: d for d in asyncio.run(c.review())}
    assert again[ids["support"]]["action"] == "bench"  # retrained once, still weak
    assert "after retraining to v2" in again[ids["support"]]["reason"]

    run(c, plan("research", "data"), "third brief")
    log = c.hiring_log()
    assert any(x["action"] == "unbench" and x["employee_id"] == ids["data"] for x in log)
    new_research = [x for x in log if x["action"] == "hire" and x["role"] == "research"]
    assert len(new_research) == 2 and new_research[0]["employee_id"] != ids["research"]
    assert {x["action"] for x in log} >= {"hire", "fire", "bench", "retrain", "promote", "unbench"}
    assert all(x["reason"] for x in log)


def test_cost_outlier_and_bench_timeout(tmp_path):
    BEHAVIOR.clear()
    clock = [1_000_000.0]
    c = company(tmp_path, clock=lambda: clock[0])
    a, b = c.hire("monitor", "test"), c.hire("monitor", "test")
    c._set(a["id"], runs=3, successes=3, cost=0.03, eval_score=0.9, eval_n=3)
    c._set(b["id"], runs=3, successes=3, cost=3.0, eval_score=0.9, eval_n=3)
    c3 = c.hire("monitor", "test")
    c._set(c3["id"], runs=3, successes=3, cost=0.06, eval_score=0.9, eval_n=3)
    decisions = asyncio.run(c.review())
    assert [(d["employee"], d["action"]) for d in decisions] == [(b["id"], "bench")]
    assert "median" in decisions[0]["reason"]
    clock[0] += BENCH_DAYS * 86400
    assert [(d["employee"], d["action"]) for d in asyncio.run(c.review())] == [(b["id"], "fire")]


def test_mid_run_replacement_counts_for_the_employee(tmp_path):
    BEHAVIOR.clear()
    c = company(tmp_path, fire_below=0.5)
    run(c, plan("research"))
    eid = next(e["id"] for e in c.roster() if e["role"] == "research")
    BEHAVIOR[eid] = {"q": 0.2}
    evs = run(c, plan("research"))
    assert any(e.agent_id == eid + "r" for e in evs)  # the Manager's coached re-run
    assert any(x["action"] == "replace" and x["employee_id"] == eid for x in c.hiring_log())
    e = next(e for e in c.roster() if e["id"] == eid)
    assert e["runs"] == 2 and e["tokens"] == 450 and len([r for r in c.roster() if r["role"] == "research"]) == 1


def test_planning_runs_inside_the_brief(tmp_path):
    BEHAVIOR.clear()
    c = company(tmp_path)
    c.manager.provider = FakeProvider([RuntimeError("planner down")])
    evs = run(c, None)
    assert evs[-1].type == "run.end" and "planner down" in evs[-1].data["error"] and c.roster() == []
    c.manager.provider = FakeProvider()
    evs = run(c, None, "research the market")
    assert any(e.type == "llm" and e.name == "plan" for e in evs) and not evs[-1].data.get("error")
    assert c.roster() and not c.busy


def test_fleet_deploys_roster_staffed_teams(tmp_path):
    BEHAVIOR.clear()
    c = company(tmp_path)
    fleet = Fleet(tmp_path / "f.db", c)
    tid = fleet.deploy(template("ai-product-team"))
    out = asyncio.run(fleet.run(tid))
    assert not out.get("error") and {"product", "designer", "coding", "qa", "critic"} <= {e["role"] for e in c.roster()}
    asyncio.run(fleet.run(tid))
    assert len([x for x in c.hiring_log() if x["action"] == "hire"]) == 5


def test_router(tmp_path):
    BEHAVIOR.clear()
    c = company(tmp_path)
    run(c, plan("research", "product"))
    app = FastAPI()
    app.include_router(make_company_router(c))

    def client(host):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app, client=(host, 1)), base_url="http://t")

    async def main():
        async with client("127.0.0.1") as cl, client("10.1.1.1") as lan:
            org = (await cl.get("/api/team/org")).json()
            assert org["agents"][0]["id"] == "manager" and len(org["edges"]) == 3
            assert any(n["kind"] == "pm" for n in org["agents"])
            roster = (await cl.get("/api/team/roster")).json()
            eid = roster[0]["id"]
            assert len((await cl.get("/api/team/log")).json()) == 3
            detail = (await cl.get(f"/api/team/employees/{eid}")).json()
            assert detail["versions"][0]["reason"] == "hired" and detail["log"][0]["action"] == "hire"
            assert (await lan.post(f"/api/team/employees/{eid}/fire")).status_code == 403
            assert (await cl.post(f"/api/team/employees/{eid}/promote")).status_code == 400
            assert (await cl.post(f"/api/team/employees/{eid}/fire")).json()["status"] == "fired"
            assert (await cl.get("/api/team/roster?status=fired")).json()[0]["id"] == eid
            assert len((await cl.get("/api/team/org")).json()["agents"]) == 3
            assert (await cl.post("/api/team/review")).json() == []
            assert (await cl.get("/api/team/employees/nobody")).status_code == 404
            assert set(c.team_payload()) == {"org", "roster", "hiring_log"}

    asyncio.run(main())
