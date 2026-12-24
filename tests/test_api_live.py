import asyncio
import json
import time

from fastapi.testclient import TestClient

from agent_factory.api import live, main
from agent_factory.interfaces import ChatResult, Usage

PLAN = {"team": [{"role": "research", "name": "Scout", "task": "find"},
                 {"role": "coding", "name": "Forge", "task": "build", "after": ["Scout"]}],
        "success_criteria": ["says ok"], "budget": 2_000_000}


class Scripted:
    id = "fake"

    async def chat(self, messages, *, model, tools=None, max_tokens=4096, on_text=None):
        sys = messages[0].content
        if "Manager of an AI agent company" in sys:
            text = json.dumps(PLAN)
        elif "eval cases" in sys:
            text = json.dumps([{"check": "contains", "description": "says ok", "args": {"text": ["ok"]}}])
        else:
            text = json.dumps({"approve": True, "issues": [], "score": 9, "reason": "ok"})
        if on_text:
            on_text(text[:10])
        return ChatResult(text, usage=Usage(100, 20, cached_tokens=40, cost_usd=0.001))

    async def embed(self, texts, *, model=None):
        return [[1.0, 0.0] for _ in texts]


async def fake_embed(texts):
    return [[float(len(t) % 7), 1.0] for t in texts]


def wait(c, *statuses, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        s = c.get("/api/briefs/current").json()
        if s["status"] in statuses:
            return s
        time.sleep(0.05)
    raise AssertionError(f"stuck at {s}")


def test_brief_to_outputs_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_FACTORY_LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(live, "_factory", None)
    monkeypatch.setattr(live.providers, "from_settings", lambda: (Scripted(), "m"))
    monkeypatch.setattr(main, "LOCAL_DIR", tmp_path)
    monkeypatch.setattr(main, "SETTINGS_FILE", tmp_path / "settings.json")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "notes.md").write_text("# Notes\n\nRock is our top genre.")
    main.TRUSTED.add("testclient")  # TestClient's host stands in for this PC
    with TestClient(main.app, base_url="http://127.0.0.1") as c:
        f = live.factory()
        f.memory.embed = fake_embed
        deltas = []
        f.on_delta = lambda *a: deltas.append(a)
        assert c.post("/api/settings", json={"provider": "openai", "model": "m", "watch_folder": "/nope"}).status_code == 400
        assert c.post("/api/settings", json={"provider": "openai", "model": "m",
                                             "watch_folder": str(inbox)}).json()["watch_folder"] == str(inbox)
        assert f.watcher is not None
        assert c.get("/api/data").json()["watched"][0]["name"] == "notes.md"
        up = c.post("/api/data/upload", files=[("files", ("plan.md", b"# Plan\n\nShip on Friday.", "text/markdown"))]).json()
        assert up == {"saved": ["plan.md"], "indexed": 1}
        assert {"name": "uploads/plan.md", "state": "indexed"}.items() <= next(
            w for w in c.get("/api/data").json()["watched"] if w["name"].startswith("uploads/")).items()
        assert c.post("/api/data/upload", files=[("files", ("x.exe", b"MZ", "application/octet-stream"))]).status_code == 400
        assert f.gmail is None  # no Gmail login: the app still runs
        assert "memory_recall" in f.registry.tools
        assert c.get("/api/budget").json()["phase"] in ("build", "normal")
        assert c.get("/api/runs/latest").status_code == 404
        assert c.get("/api/blueprint").status_code == 200 and c.get("/api/blueprint").json()["version"] == "bp-0"
        assert c.get("/api/team").json()["agents"][0]["id"] == "manager"
        assert c.get("/api/build").json()["log"] == [] and c.get("/api/build").json()["ladder"]
        assert c.get("/api/outputs").json() == [] and c.get("/api/evals").json()["iterations"] == []
        assert c.get("/api/schedules").status_code == 200  # scheduler router mounted

        sid = c.post("/api/briefs", json={"text": "build me a thing"}).json()["session_id"]
        wait(c, "awaiting approval")
        bp = c.get("/api/blueprint").json()
        assert bp["success"] == ["says ok"] and bp["budget"]["max_steps"]
        team = c.get("/api/team").json()
        assert {a["name"] for a in team["agents"]} >= {"Manager", "Scout", "Forge", "Critic"}
        ids = {a["name"]: a["id"] for a in team["agents"]}
        ed = c.post("/api/blueprint/edit", json={"add_role": "Data analyst"}).json()
        data = next(a["id"] for a in ed["agents"] if a["role"] == "Data")
        ed = c.post("/api/blueprint/edit", json={"edges": [[ids["Scout"], data], ["manager", data], [data, data]]}).json()
        assert [(e["source"], e["target"]) for e in ed["edges"] if e["id"].startswith("e")] == [(ids["Scout"], data)]
        assert c.get("/api/blueprint").json()["version"] == "bp-3"
        assert c.post("/api/blueprint/edit", json={"add_role": "critic"}).status_code == 400

        assert c.post("/api/blueprint/approve").json()["status"] == "queued"
        s = wait(c, "done", "failed")
        assert s["status"] == "done", s
        for _ in range(40):  # the session's own trace (planning, evals, hillclimb) closes right after "done"
            if all(r["status"] != "running" for r in c.get("/api/runs").json()):
                break
            time.sleep(0.05)
        assert {r["run_id"]: r["status"] for r in c.get("/api/runs").json()}.get(sid) == "ok"
        team = c.get("/api/team").json()  # staffed from the company roster: employee ids, org and hiring log
        roster = {e["id"] for e in team["roster"]}
        assert roster and {a["id"] for a in team["agents"][1:]} <= roster
        assert team["org"]["agents"][0]["name"] == "CEO" and team["hiring_log"][-1]["action"] == "hire"
        assert {e["id"] for e in c.get("/api/team/roster").json()} == roster
        assert all(e["runs"] >= 1 for e in team["roster"])
        main.TRUSTED.discard("testclient")  # now a LAN host: every state change is refused
        assert c.post("/api/team/review").status_code == 403  # company router mounted
        assert c.post("/api/connectors/github", json={"token": "x"}).status_code == 403  # connect router mounted
        assert c.post(f"/api/fleet/{s['team']}/rollback", json={"version": "v1"}).status_code == 403
        assert c.post("/api/settings", json={"provider": "openai"}).status_code == 403
        assert c.get("/api/team/roster").status_code == 200  # reads stay open
        main.TRUSTED.add("testclient")

        trace = c.get("/api/runs/latest").json()
        assert trace["run_id"] == s["run_id"] and trace["totals"]["tokens"] > 0 and trace["approval"] is None
        assert trace["spans"] and {"llm", "handoff"} <= {sp["type"] for sp in trace["spans"]}
        body = c.get(f"/api/runs/{sid}/events").text  # session id resolves to its run; stream ends at run.end
        assert body.count("event: trace") == len(f.store.events(s["run_id"]))
        assert c.get("/api/outputs").json()[0]["title"] == "Final deliverable"
        ev = c.get("/api/evals").json()
        assert ev["iterations"][0]["kept"] and ev["categories"][0]["pass"] == 1
        assert len(ev["iterations"]) == 4  # baseline + 3 hillclimb rounds without gain (patience 3)
        fleet = c.get("/api/fleet").json()
        assert fleet["agents"][0]["id"] == s["team"] and len(fleet["versions"]) == 4 and len(fleet["templates"]) == 8
        snap = c.get("/api/budget").json()
        assert snap["briefs"][s["run_id"]]["spent"] > 0 and snap["spent"] >= sum(sp["tokens"] for sp in trace["spans"])
        assert {x["how"] for x in snap["savings"]} >= {"prompt caching"}
        assert deltas and deltas[0][0] == s["run_id"]
        build = c.get("/api/build").json()
        assert any(line["src"] == "hillclimb" for line in build["log"]) and build["ladder"]
        assert c.get("/api/build/events").text.count("event: log") == len(build["log"])
        data = c.get("/api/data").json()
        assert data["retention"]["traces_count"] > 0 and "sk-proj" not in data["redaction"]["after"]

        tid = c.post("/api/briefs", json={"template": "sql-analyst", "text": "Top 3 genres"}).json()["session_id"]
        assert c.get("/api/blueprint", params={"session": tid}).json()["success"][0] == "Shows the SQL"
        assert c.post(f"/api/briefs/{tid}/cancel").json()["status"] == "cancelled"
        assert [b["id"] for b in c.get("/api/briefs").json()] == [tid, sid]
        assert c.get("/api/briefs/current", params={"session": sid}).json()["status"] == "done"
        assert c.post("/api/briefs", json={"template": "nope"}).status_code == 400

        lan = c.get("/api/health", headers={"Origin": "http://172.30.179.211:5173"})
        assert lan.headers["access-control-allow-origin"] == "http://172.30.179.211:5173"
        assert "access-control-allow-origin" not in c.get("/api/health", headers={"Origin": "http://evil.com"}).headers


def test_restart_serves_persisted_screens(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_FACTORY_LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(live, "_factory", None)
    monkeypatch.setattr(live.providers, "from_settings", lambda: (Scripted(), "m"))
    monkeypatch.setattr(main, "LOCAL_DIR", tmp_path)
    monkeypatch.setattr(main, "SETTINGS_FILE", tmp_path / "settings.json")
    main.TRUSTED.add("testclient")
    with TestClient(main.app, base_url="http://127.0.0.1") as c:
        f = live.factory()
        f.memory.embed = fake_embed
        sid = c.post("/api/briefs", json={"text": "build me a thing"}).json()["session_id"]
        wait(c, "awaiting approval")
        assert c.post("/api/blueprint/approve").json()["status"] == "queued"
        s = wait(c, "done", "failed")
        assert s["status"] == "done", s
        team_id, brief = s["team"], s["brief"]
    monkeypatch.setattr(live, "_factory", None)
    with TestClient(main.app, base_url="http://127.0.0.1") as c:
        live.factory().memory.embed = fake_embed
        assert c.get("/api/briefs").json() == []
        team = c.get("/api/team")
        assert team.status_code == 200 and any(a["id"] == "manager" for a in team.json()["agents"])
        assert len(team.json()["agents"]) > 1
        bp = c.get("/api/blueprint")
        assert bp.status_code == 200 and bp.json()["success"]
        build = c.get("/api/build")
        assert build.status_code == 200 and build.json()["log"] == [] and build.json()["ladder"]
        cur = c.get("/api/briefs/current").json()
        assert cur["brief"] == brief and cur["status"] == "done" and cur["team"] == team_id
        assert c.get("/api/evals").status_code == 200 and c.get("/api/evals").json()["iterations"]
        assert c.get("/api/outputs").status_code == 200
        assert c.post("/api/blueprint/approve").status_code == 404  # restored view is not a live awaiting brief
        assert c.get("/api/briefs/current", params={"session": sid}).status_code == 404


def test_briefs_queue_and_cancel(tmp_path, monkeypatch):
    monkeypatch.setattr(live.providers, "from_settings", lambda: (Scripted(), "m"))

    async def go():
        f = live.Factory(tmp_path)
        f.slots = asyncio.Semaphore(1)
        await f.slots.acquire()  # another brief holds the only slot
        s = f.new_session("x", "ui")
        await f.plan(s)
        s["task"] = f.spawn(f.run(s))
        await asyncio.sleep(0.01)
        assert s["status"] == "queued"
        f.cancel(s)
        await asyncio.sleep(0.01)
        assert s["status"] == "cancelled" and s["task"].cancelled()
        f.slots.release()
        assert not f.slots.locked()
    asyncio.run(go())


def test_approvals_first_answer_wins(tmp_path, monkeypatch):
    async def go():
        f = live.Factory(tmp_path)
        monkeypatch.setattr(live, "_factory", f)
        task = asyncio.ensure_future(f.approve("gmail_send", {"to": "x"}))
        await asyncio.sleep(0)
        aid = next(iter(f.approvals))
        assert (await live.answer_approval(aid, live.ApprovalIn(approved=True)))["approved"]
        assert await task and not f.approvals
    asyncio.run(go())


def test_daily_cap_requeues_brief_for_tomorrow(tmp_path, monkeypatch):
    from datetime import datetime
    calls = []

    def settings():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("budget: daily cap reached; work queues until tomorrow")
        return Scripted(), "m"

    monkeypatch.setattr(live.providers, "from_settings", settings)
    f = live.Factory(tmp_path)
    f.governor.now = lambda: datetime(2026, 12, 20, 22, 0)
    slept = []

    async def sleep(sec):
        slept.append(sec)

    f.sleep = sleep
    s = f.new_session("weekly report", "test")
    asyncio.run(f.plan(s))
    assert s["status"] == "awaiting approval" and slept == [7200] and s["until"] == "2026-12-21T00:00"
    assert any("re-queued" in line["msg"] for line in s["log"])

    s = f.new_session("other", "test")
    s.update(status="failed", error="provider down")
    assert not asyncio.run(f.wait_for_tomorrow(s)) and s["status"] == "failed"  # other failures still fail
