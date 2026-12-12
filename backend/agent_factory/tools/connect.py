"""Connect flows for Google (Gmail, Drive, Docs, Sheets via OAuth), GitHub and Slack tokens, plus connector sync.

`app.include_router(make_connect_router(store))`. Every route is local-only. Tokens are verified with the service,
then saved only to the gitignored `.local/settings.json` (`tools.<id>`); no response ever contains a token.
Google needs an OAuth client (Web or Desktop app) whose redirect URI is `<server>/api/connectors/google/callback`.
"""

from __future__ import annotations

import secrets
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from ..interfaces import MemoryStore
from . import google, sync
from .base import http, save_section, settings

LOCAL = {"127.0.0.1", "::1"}
CONNECTORS = {"google": "refresh_token", "github": "token", "slack": "token"}
_oauth_states: dict[str, float] = {}


async def _github_account(token: str) -> str:
    r = await http("GET", "https://api.github.com/user", headers={"Authorization": f"Bearer {token}",
                                                                  "Accept": "application/vnd.github+json"})
    return r.json()["login"]


async def _slack_account(token: str) -> str:
    d = (await http("POST", "https://slack.com/api/auth.test", headers={"Authorization": f"Bearer {token}"})).json()
    if not d.get("ok"):
        raise ValueError(d.get("error", "rejected"))
    return f"{d['user']} @ {d['team']}"


async def _google_account() -> str:
    r = await http("GET", f"{sync.GMAIL}/profile", headers=await google._auth())
    return r.json()["emailAddress"]


def _ensure_sync_defaults(cid: str) -> None:
    """After a successful connect, seed sync_sources so Sync now has something to do without a docs dive."""
    src = dict(settings().get("sync_sources") or {})
    if cid == "google":
        src.setdefault("gmail", {})
        src.setdefault("drive", {})
    elif cid == "github":
        src.setdefault("github", list(src.get("github") or []))
    else:
        return
    save_section("sync_sources", src)


def status() -> list[dict]:
    s, state = settings(), sync.load_state()
    out = []
    for cid, key in CONNECTORS.items():
        sec = s.get(cid, {})
        kinds = {"gmail", "drive"} if cid == "google" else {cid}
        item = {"id": cid, "connected": bool(sec.get(key)), "account": sec.get("account", ""),
                "connected_at": sec.get("connected_at", ""),
                "sync": {k: v for k, v in state.items() if k.split(":")[0] in kinds}}
        if cid == "google":
            item["has_client"] = bool(sec.get("client_id") and sec.get("client_secret"))
        out.append(item)
    return out


def _one(cid: str) -> dict:
    return next(c for c in status() if c["id"] == cid)


def make_connect_router(store: MemoryStore | None = None) -> APIRouter:
    r = APIRouter(prefix="/api/connectors")

    def local(req: Request) -> None:
        if not (req.scope.get("af_trusted") or (req.client and req.client.host in LOCAL)):
            raise HTTPException(403, "connectors accept local requests only")

    def callback_uri(req: Request) -> str:
        return str(req.base_url) + "api/connectors/google/callback"

    @r.get("")
    async def list_connectors(req: Request):
        local(req)
        return {"connectors": status(), "sync_sources": settings().get("sync_sources", {})}

    @r.get("/{cid}/check")
    async def check(req: Request, cid: str):
        """Live check that the saved credential still works."""
        local(req)
        if cid not in CONNECTORS or not _one(cid)["connected"]:
            return {"ok": False, "error": "not connected"}
        key = settings()[cid][CONNECTORS[cid]]
        verify = {"github": lambda: _github_account(key), "slack": lambda: _slack_account(key),
                  "google": _google_account}[cid]
        try:
            return {"ok": True, "account": await verify()}
        except Exception as e:
            return {"ok": False, "error": type(e).__name__}

    async def save_token(cid: str, body: dict, verify) -> dict:
        token = str(body.get("token") or "").strip()
        if not token:
            raise HTTPException(400, "token is required")
        try:
            account = await verify(token)
        except Exception:
            raise HTTPException(400, f"{cid} rejected the token") from None
        save_section(cid, {"token": token, "account": account, "connected_at": time.strftime("%Y-%m-%d %H:%M")})
        _ensure_sync_defaults(cid)
        return _one(cid)

    @r.post("/github")
    async def connect_github(req: Request, body: dict[str, Any]):
        local(req)
        return await save_token("github", body, _github_account)

    @r.post("/slack")
    async def connect_slack(req: Request, body: dict[str, Any]):
        local(req)
        return await save_token("slack", body, _slack_account)

    @r.post("/google/client")
    async def google_client(req: Request, body: dict[str, Any]):
        """Step 1: the OAuth client from Google Cloud Console (enable Gmail, Drive, Docs and Sheets APIs)."""
        local(req)
        cid, secret = str(body.get("client_id") or "").strip(), str(body.get("client_secret") or "").strip()
        if not cid.endswith(".apps.googleusercontent.com") or not secret:
            raise HTTPException(400, "client_id (*.apps.googleusercontent.com) and client_secret are required")
        save_section("google", {"client_id": cid, "client_secret": secret})
        return {**_one("google"), "redirect_uri": callback_uri(req)}

    @r.get("/google/start")
    async def google_start(req: Request):
        """Step 2: the Connect button navigates here; it redirects to Google's consent screen.

        Pass `?json=1` to get `{"url": ...}` instead of a 302 (LAN UI keeps the token in localStorage and
        cannot put it on a plain <a href>).
        """
        local(req)
        if not _one("google")["has_client"]:
            raise HTTPException(400, "save the Google OAuth client first")
        state = secrets.token_urlsafe(24)
        _oauth_states[state] = time.time()
        url = f"{google.consent_url(callback_uri(req))}&state={state}"
        if req.query_params.get("json") == "1":
            return {"url": url}
        return RedirectResponse(url)

    @r.get("/google/callback")
    async def google_callback(req: Request, code: str = "", state: str = "", error: str = ""):
        """Step 3: Google redirects back; the refresh token is stored and the browser returns to Settings."""
        local(req)
        if time.time() - _oauth_states.pop(state, 0) > 600:
            return RedirectResponse("/?connect_error=google_state#/settings")
        if error or not code:
            return RedirectResponse(f"/?connect_error=google_{error or 'no_code'}#/settings")
        try:
            save_section("google", {"refresh_token": await google.exchange_code(code, callback_uri(req))})
            google._token.clear()
            save_section("google", {"account": await _google_account(), "connected_at": time.strftime("%Y-%m-%d %H:%M")})
            _ensure_sync_defaults("google")
        except Exception:
            return RedirectResponse("/?connect_error=google_exchange#/settings")
        return RedirectResponse("/?connected=google#/settings")

    @r.delete("/{cid}")
    async def disconnect(req: Request, cid: str):
        """Forget the token (Google keeps its OAuth client so reconnecting is one click)."""
        local(req)
        if cid not in CONNECTORS:
            raise HTTPException(404, "unknown connector")
        client = {k: v for k, v in settings().get(cid, {}).items() if k in ("client_id", "client_secret")}
        save_section(cid, None)
        if client:
            save_section(cid, client)
        google._token.clear()
        return _one(cid)

    @r.post("/sync-sources")
    async def sync_sources(req: Request, body: dict[str, Any]):
        """Replace `tools.sync_sources` (shape in tools/sync.py)."""
        local(req)
        if unknown := set(body) - {"github", "gmail", "drive", "sql"}:
            raise HTTPException(400, f"unknown sync sources: {sorted(unknown)}")
        save_section("sync_sources", None)
        save_section("sync_sources", body)
        return {"sync_sources": body}

    if store is not None:
        @r.post("/sync")
        async def sync_now(req: Request):
            local(req)
            return {"results": await sync.sync_all(store)}

    return r
