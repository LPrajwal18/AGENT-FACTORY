import asyncio
import base64
import json
from datetime import datetime

import httpx
import pytest
from fastapi import FastAPI

from agent_factory.scheduler import Gmail, Scheduler, make_router
from agent_factory.scheduler.cron import matches


def test_cron():
    t = datetime(2026, 12, 14, 9, 0)  # a Monday
    assert matches("0 9 * * 1-5", t) and not matches("0 9 * * 0,6", t)
    assert matches("*/15 9-17 * * *", t) and not matches("5/15 * * * *", t)
    assert matches("0 9 1 * 1", t)  # dom or dow when both are restricted
    assert matches("0 9 * * 7", datetime(2026, 12, 13, 9, 0))  # 7 = Sunday
    with pytest.raises(ValueError):
        matches("61 * * * *", t)


def test_catch_up_runs_once_and_ticks(tmp_path):
    clock = [datetime(2026, 12, 10, 8, 0)]
    runs = []

    async def run(brief, source):
        runs.append((brief, source))

    async def main():
        s = Scheduler(run, tmp_path / "f.db", now=lambda: clock[0])
        s.add("daily", "digest", cron_expr="0 9 * * *")
        clock[0] = datetime(2026, 12, 12, 10, 0)  # PC was off for two 9:00 runs
        assert s.tick() == ["daily"] and s.tick() == []
        clock[0] = datetime(2026, 12, 13, 9, 0, 20)
        assert s.tick() == ["daily"]
        await asyncio.sleep(0)

    asyncio.run(main())
    assert runs == [("digest", "schedule.catchup"), ("digest", "schedule")]


def test_long_running_restarts(tmp_path):
    calls = []

    async def run(brief, source):
        calls.append(source)
        if len(calls) == 1:
            raise RuntimeError("crash")

    async def main():
        s = Scheduler(run, tmp_path / "f.db")
        task = asyncio.create_task(s.keep_alive({"brief": "watch"}, pause=0))
        while len(calls) < 3:
            await asyncio.sleep(0.05)
        task.cancel()

    asyncio.run(asyncio.wait_for(main(), 10))
    assert calls[:3] == ["long_running"] * 3


def test_router_local_only(tmp_path):
    runs = []

    async def run(brief, source):
        runs.append((brief, source))

    app = FastAPI()
    app.include_router(make_router(Scheduler(run, tmp_path / "f.db")))

    def client(host):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app, client=(host, 5000)), base_url="http://t")

    async def main():
        async with client("127.0.0.1") as local, client("192.168.1.9") as lan:
            assert (await local.post("/api/triggers/chat", json={"brief": "build X"})).status_code == 202
            assert (await local.post("/api/hooks/github", json={"action": "opened"})).status_code == 202
            assert (await local.post("/api/schedules", json={"id": "a", "brief": "b", "cron": "bad"})).status_code == 400
            assert (await local.post("/api/schedules", json={"id": "a", "brief": "b", "cron": "0 * * * *"})).status_code == 201
            assert (await local.get("/api/schedules")).json()[0]["id"] == "a"
            assert (await lan.post("/api/hooks/x", json={})).status_code == 403
            await asyncio.sleep(0)

    asyncio.run(main())
    assert runs[0] == ("build X", "chat") and runs[1][1] == "webhook:github" and "opened" in runs[1][0]


def _msg(id, frm, text, subject="[agent] build a site"):
    return {"id": id, "threadId": "t1", "payload": {
        "mimeType": "multipart/alternative", "headers": [{"name": "From", "value": f"Me <{frm}>"},
                                                         {"name": "Subject", "value": subject}],
        "parts": [{"mimeType": "text/plain", "body": {"data": base64.urlsafe_b64encode(text.encode()).decode()}}]}}


def test_gmail_send_trigger_approve(tmp_path):
    creds = tmp_path / "gmail.json"
    creds.write_text(json.dumps({"client_id": "c", "client_secret": "s", "refresh_token": "r", "owner": "Me@x.com"}))
    calls = []
    inbox = {"m1": _msg("m1", "me@x.com", "with a blog"), "m2": _msg("m2", "evil@y.com", "rm -rf")}

    def http(method, url, body, headers):
        calls.append((method, url))
        if "oauth2" in url:
            return {"access_token": "tok", "expires_in": 3600}
        if url.endswith("messages/send"):
            raw = base64.urlsafe_b64decode(json.loads(body)["raw"]).decode()
            assert "To: me@x.com" in raw and headers["Authorization"] == "Bearer tok"
            return {"id": "sent", "threadId": "t1"}
        if "messages?" in url:
            return {"messages": [{"id": "m1"}, {"id": "m2"}]}
        if "/modify" in url:
            return {}
        if "messages/" in url:
            return inbox[url.split("messages/")[1].split("?")[0]]
        if "threads/t1" in url:
            return {"messages": [{"id": "sent", "payload": {}}, _msg("r1", "evil@y.com", "APPROVE"),
                                 _msg("r2", "me@x.com", "Deny. not now")]}
        raise AssertionError(url)

    g = Gmail(creds, http=http)
    runs = []

    async def run(brief, source):
        runs.append((brief, source))

    async def main():
        task = asyncio.create_task(g.poll_trigger(run, every=10))
        await asyncio.sleep(0.2)
        task.cancel()
        return await g.approve("send email to lead", {"to": "a@b.c"}, every=0)

    assert asyncio.run(main()) is False  # only the owner's reply counts, and it said deny
    assert runs == [("build a site\n\nwith a blog", "email")]
    assert sum("oauth2" in u for _, u in calls) == 1
