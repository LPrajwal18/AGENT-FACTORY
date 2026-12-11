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
        return ChatResult(text, usage=Usage(100, 20, cost_usd=0.001))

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
    with TestClient(main.app) as c:
        f = live.factory()
        f.memory.embed = fake_embed
        assert f.gmail is None  # no Gmail login: the app still runs
        assert "memory_recall" in f.registry.tools
        assert c.get("/api/budget").json()["phase"] in ("build", "normal")
        assert c.get("/api/runs/latest").status_code == 404 and c.get("/api/blueprint").status_code == 404
        assert c.get("/api/schedules").status_code == 403  # scheduler router mounted; local-only, testclient isn't

        sid = c.post("/api/briefs", json={"text": "build me a thing"}).json()["session_id"]
        wait(c, "awaiting approval")
        bp = c.get("/api/blueprint").json()
        assert bp["success"] == ["says ok"] and bp["budget"]["max_steps"]
        team = c.get("/api/team").json()
        assert {a["name"] for a in team["agents"]} >= {"Manager", "Scout", "Forge", "Critic"}

        assert c.post("/api/blueprint/approve").json()["status"] == "running"
        s = wait(c, "done", "failed")
        assert s["status"] == "done", s

        trace = c.get("/api/runs/latest").json()
        assert trace["run_id"] == s["run_id"] and trace["totals"]["tokens"] > 0 and trace["approval"] is None
        assert trace["spans"] and {"llm", "handoff"} <= {sp["type"] for sp in trace["spans"]}
        body = c.get(f"/api/runs/{sid}/events").text  # session id resolves to its run; stream ends at run.end
        assert body.count("event: trace") == len(f.store.events(s["run_id"]))
        assert c.get("/api/outputs").json()[0]["title"] == "Final deliverable"
        ev = c.get("/api/evals").json()
        assert ev["iterations"][0]["kept"] and ev["categories"][0]["pass"] == 1
        fleet = c.get("/api/fleet").json()
        assert fleet["agents"][0]["id"] == sid
        assert c.post(f"/api/fleet/{sid}/rollback", json={"version": "v1"}).json()["version"] == "v2"
        snap = c.get("/api/budget").json()
        assert snap["briefs"][s["run_id"]]["spent"] > 0 and snap["spent"] >= sum(sp["tokens"] for sp in trace["spans"])
        data = c.get("/api/data").json()
        assert data["retention"]["traces_count"] > 0 and "sk-proj" not in data["redaction"]["after"]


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
