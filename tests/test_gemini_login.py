import asyncio
import json

import httpx
from fastapi.testclient import TestClient

from agent_factory import providers
from agent_factory.api import gemini_login, main
from agent_factory.interfaces import Message
from agent_factory.providers import gemini_oauth

CLIENT = {"client_id": "c.apps.googleusercontent.com", "client_secret": "s", "project_id": "proj-1"}


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_FACTORY_LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(main, "LOCAL_DIR", tmp_path)
    monkeypatch.setattr(main, "SETTINGS_FILE", tmp_path / "settings.json")
    main.TRUSTED.add("testclient")
    monkeypatch.setattr(gemini_login, "LOCAL", {"testclient"})
    gemini_oauth._token.clear()
    return TestClient(main.app, base_url="http://127.0.0.1", follow_redirects=False)


def test_gemini_login_redacts_tokens_and_locks_account(tmp_path, monkeypatch):
    c = _env(tmp_path, monkeypatch)
    assert c.get("/api/gemini").json()["gemini_connected"] is False
    assert c.post("/api/gemini/client", json={"project_id": "proj-1"}).status_code == 400
    r = c.post("/api/gemini/client", json={**CLIENT, "owner_email": "owner@x.test"}).json()
    assert r["gemini_has_client"] and r["gemini_project"] == "proj-1" and "client_secret" not in r and '"s"' not in str(r)
    loc = c.get("/api/gemini/start").headers["location"]
    state = httpx.URL(loc).params["state"]
    assert loc.startswith("https://accounts.google.com/") and "cloud-platform" in loc
    assert c.get("/api/gemini/start?json=1").json()["url"].startswith("https://accounts.google.com/")
    assert "gemini_state" in c.get("/api/gemini/callback?code=c&state=forged").headers["location"]

    monkeypatch.setattr(gemini_oauth, "exchange_code", lambda code, uri: {
        "refresh_token": "refresh-secret", "access_token": "access-secret"})
    monkeypatch.setattr(gemini_oauth, "account_email", lambda tok: "other@x.test")
    assert "gemini_account" in c.get(f"/api/gemini/callback?code=c&state={state}").headers["location"]
    assert "refresh-secret" not in (tmp_path / "settings.json").read_text()

    loc = c.get("/api/gemini/start").headers["location"]
    state = httpx.URL(loc).params["state"]
    monkeypatch.setattr(gemini_oauth, "account_email", lambda tok: "owner@x.test")
    assert c.get(f"/api/gemini/callback?code=c&state={state}").headers["location"] == "/?connected=gemini#/settings"
    got = c.get("/api/gemini").json()
    assert got["gemini_connected"] and got["gemini_account"] == "owner@x.test"
    assert "refresh-secret" not in str(got) and "access-secret" not in str(got)
    public = c.get("/api/settings").json()
    assert public["gemini_connected"] and "refresh-secret" not in str(public) and "gemini_account" not in public
    stored = json.loads((tmp_path / "settings.json").read_text())
    assert stored["gemini_oauth"]["refresh_token"] == "refresh-secret"
    assert c.get("/api/health").json()["mode"] == "live"
    kept = c.delete("/api/gemini").json()
    assert not kept["gemini_connected"] and kept["gemini_project"] == "proj-1" and kept["gemini_has_client"]
    assert "refresh_token" not in json.loads((tmp_path / "settings.json").read_text()).get("gemini_oauth", {})


def test_gemini_login_runs_with_bearer_and_project(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_FACTORY_LOCAL_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({
        "provider": "gemini", "model": "gemini-helium",
        "gemini_oauth": {**CLIENT, "refresh_token": "r", "account": "owner@x.test"},
    }))
    gemini_oauth._token.clear()
    monkeypatch.setattr(gemini_oauth, "access_token", lambda: "ya29-token")
    p, model = providers.from_settings()
    assert p.id == "gemini" and model == "gemini-helium" and p.__class__.__name__ == "GeminiLogin"
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers)
        body = 'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    p._inner._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    r = asyncio.run(p.chat([Message("user", "hi")], model="gemini-helium"))
    assert r.text == "ok"
    assert seen[0]["authorization"] == "Bearer ya29-token"
    assert seen[0]["x-goog-user-project"] == "proj-1"
    assert "ya29-token" not in repr(p)


def test_from_settings_keeps_api_key_when_gemini_is_not_signed_in(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_FACTORY_LOCAL_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"provider": "gemini", "model": "gemini-helium", "api_key": "k"}))
    p, model = providers.from_settings()
    assert p.id == "gemini" and model == "gemini-helium" and p._headers["Authorization"] == "Bearer k"
