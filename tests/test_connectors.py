import asyncio
import json
import sqlite3

import httpx

from agent_factory.tools import base, connect, google, sync
from test_tools import FakeStore, env  # noqa: F401  (env is a fixture)

GOOGLE = {"client_id": "c.apps.googleusercontent.com", "client_secret": "s", "refresh_token": "r"}


def test_connector_sync_incremental(env, tmp_path):
    db = tmp_path / "shop.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE orders (id INTEGER, total REAL, updated_at TEXT)")
        c.executemany("INSERT INTO orders VALUES (?, ?, ?)", [(1, 9.5, "2026-01-01"), (2, None, "2026-01-02")])
    seen = []

    def handler(req):
        seen.append(req.url)
        u, q = str(req.url), req.url.params
        if "oauth2" in u:
            return httpx.Response(200, json={"access_token": "a", "expires_in": 3600})
        if "/issues" in u:
            items = [] if q.get("since") == "2026-02-02T00:00:00Z" else [
                {"number": 7, "title": "Bug", "state": "open", "user": {"login": "ann"}, "labels": [{"name": "p1"}],
                 "updated_at": "2026-02-02T00:00:00Z", "html_url": "https://github.com/o/r/issues/7", "body": "crash"}]
            return httpx.Response(200, json=items)
        if u.endswith("/messages/m1"):
            return httpx.Response(200, json={"internalDate": "1767225600000", "payload": {
                "headers": [{"name": "Subject", "value": "Hi"}],
                "parts": [{"mimeType": "text/plain", "body": {"data": "aGVsbG8="}}]}})
        if "/messages" in u:
            return httpx.Response(200, json={"messages": [{"id": "m1"}]})
        if "/export" in u:
            return httpx.Response(200, text="doc text")
        if "drive/v3/files" in u:
            return httpx.Response(200, json={"files": [
                {"id": "d1", "name": "Plan", "mimeType": "application/vnd.google-apps.document",
                 "modifiedTime": "2026-03-01T00:00:00.000Z"},
                {"id": "d2", "name": "x.bin", "mimeType": "application/octet-stream",
                 "modifiedTime": "2026-03-02T00:00:00.000Z"}]})
        return httpx.Response(404)

    env["configure"]({"google": GOOGLE, "sql": {"shop": f"sqlite:///{db}"}, "sync_sources": {
        "github": ["o/r", "bad repo"], "gmail": {"days": 1}, "drive": {},
        "sql": [{"db": "shop", "table": "orders", "cursor": "updated_at", "key": "id"}]}}, handler)
    google._token.clear()
    store = FakeStore()
    res = asyncio.run(sync.sync_all(store))
    assert {k: v.get("added") for k, v in res.items()} == {"github:o/r": 1, "github:bad repo": None, "gmail": 1,
                                                           "drive": 1, "sql:shop.orders": 2}
    assert "bad repo" in res["github:bad repo"]["error"]
    added = dict(store.added)
    assert "Issue o/r#7: Bug" in added["github:o/r#7#"] and "labels: p1" in added["github:o/r#7#"]
    assert added["gmail:m1#"] == "Subject: Hi\n\nhello"
    assert added["drive:d1#"].startswith("Plan\n") and "doc text" in added["drive:d1#"]
    assert "total" not in added["sql:shop.orders:2#"]  # NULL columns are dropped
    state = sync.load_state()
    assert state["sql:shop.orders"]["watermark"] == "2026-01-02"
    assert state["drive"]["watermark"] == "2026-03-02T00:00:00.000Z" and state["gmail"]["watermark"] == 1767225599

    store.added.clear()
    seen.clear()
    res = asyncio.run(sync.sync_all(store))
    assert res["github:o/r"]["added"] == 0 and res["sql:shop.orders"]["added"] == 0 and res["github:o/r"]["total"] == 1
    assert any("after:1767225599" in (u.params.get("q") or "") for u in seen)  # resumes from the watermarks
    assert any("2026-03-02" in (u.params.get("q") or "") for u in seen)


def test_connect_router(env, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    def handler(req):
        auth, u = req.headers.get("authorization", ""), str(req.url)
        if "api.github.com/user" in u:
            return httpx.Response(200, json={"login": "ann"}) if auth == "Bearer ghp_good" else httpx.Response(401)
        if "slack.com" in u:
            return httpx.Response(200, json={"ok": auth == "Bearer xoxb-good", "user": "bot", "team": "acme",
                                             "error": "invalid_auth"})
        if "oauth2" in u:
            code = "authorization_code" in req.content.decode()
            return httpx.Response(200, json={"refresh_token": "r1"} if code else {"access_token": "a", "expires_in": 3600})
        if "gmail" in u:
            return httpx.Response(200, json={"emailAddress": "ann@x.test"})
        return httpx.Response(404)

    env["configure"]({}, handler)
    google._token.clear()
    app = FastAPI()
    app.include_router(connect.make_connect_router(FakeStore()))
    client = TestClient(app, follow_redirects=False)
    assert client.get("/api/connectors").status_code == 403  # TestClient is not a loopback address
    monkeypatch.setattr(connect, "LOCAL", {"testclient"})

    assert client.post("/api/connectors/github", json={"token": "ghp_bad"}).status_code == 400
    r = client.post("/api/connectors/github", json={"token": "ghp_good"})
    assert r.json()["connected"] and r.json()["account"] == "ann" and "ghp_good" not in r.text
    assert base.settings()["sync_sources"]["github"] == []  # seeded so Sync now is ready for owner/repo
    assert client.post("/api/connectors/slack", json={"token": "xoxb-bad"}).status_code == 400
    assert client.post("/api/connectors/slack", json={"token": "xoxb-good"}).json()["account"] == "bot @ acme"
    assert client.get("/api/connectors/github/check").json() == {"ok": True, "account": "ann"}
    raw = env["local"] / "settings.json"
    assert json.loads(raw.read_text())["tools"]["github"]["token"] == "ghp_good" and raw.stat().st_mode & 0o077 == 0

    assert client.post("/api/connectors/google/client", json={"client_id": "x", "client_secret": "s"}).status_code == 400
    r = client.post("/api/connectors/google/client", json={"client_id": GOOGLE["client_id"], "client_secret": "s"})
    assert r.json()["redirect_uri"] == "http://testserver/api/connectors/google/callback" and '"s"' not in r.text
    loc = client.get("/api/connectors/google/start").headers["location"]
    state = httpx.URL(loc).params["state"]
    assert loc.startswith("https://accounts.google.com/") and "access_type=offline" in loc
    assert client.get("/api/connectors/google/start?json=1").json()["url"].startswith("https://accounts.google.com/")
    assert "google_state" in client.get("/api/connectors/google/callback?code=c&state=forged").headers["location"]
    assert client.get(f"/api/connectors/google/callback?code=c&state={state}").headers["location"] == "/?connected=google#/settings"
    listing = client.get("/api/connectors")
    g = next(c for c in listing.json()["connectors"] if c["id"] == "google")
    assert g["connected"] and g["account"] == "ann@x.test" and "r1" not in listing.text
    assert "gmail" in base.settings()["sync_sources"] and "drive" in base.settings()["sync_sources"]

    assert client.post("/api/connectors/sync-sources", json={"jira": []}).status_code == 400
    assert client.post("/api/connectors/sync-sources", json={"github": ["o/r"]}).json() == {"sync_sources": {"github": ["o/r"]}}
    assert client.post("/api/connectors/sync").json()["results"]  # github:o/r ran against the mock
    assert not client.delete("/api/connectors/google").json()["connected"]
    assert base.settings()["google"] == {"client_id": GOOGLE["client_id"], "client_secret": "s"}  # kept for reconnect
    assert not client.delete("/api/connectors/github").json()["connected"]
