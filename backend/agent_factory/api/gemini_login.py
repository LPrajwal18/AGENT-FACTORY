"""Local-only Gemini API Google sign-in routes. Responses never include tokens."""

from __future__ import annotations

import secrets
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from ..providers import gemini_oauth

LOCAL = {"127.0.0.1", "::1"}
_oauth_states: dict[str, float] = {}


def make_gemini_router() -> APIRouter:
    r = APIRouter(prefix="/api/gemini")

    def local(req: Request) -> None:
        if not (req.scope.get("af_trusted") or (req.client and req.client.host in LOCAL)):
            raise HTTPException(403, "Gemini sign-in accepts local requests only")

    def callback_uri(req: Request) -> str:
        return str(req.base_url) + "api/gemini/callback"

    @r.get("")
    def status(req: Request):
        local(req)
        return {**gemini_oauth.public(), "redirect_uri": callback_uri(req)}

    @r.post("/client")
    def save_client(req: Request, body: dict[str, Any]):
        local(req)
        project = str(body.get("project_id") or "").strip()
        owner = str(body.get("owner_email") or "").strip().lower()
        cid = str(body.get("client_id") or "").strip()
        secret = str(body.get("client_secret") or "").strip()
        if not project:
            raise HTTPException(400, "project_id is required")
        values: dict[str, Any] = {"project_id": project}
        if owner:
            values["owner_email"] = owner
        if cid or secret:
            if not cid.endswith(".apps.googleusercontent.com") or not secret:
                raise HTTPException(400, "client_id (*.apps.googleusercontent.com) and client_secret are required")
            values.update(client_id=cid, client_secret=secret)
        elif not gemini_oauth.public()["gemini_has_client"]:
            raise HTTPException(400, "save a Google OAuth client first")
        gemini_oauth.save(values)
        return {**gemini_oauth.public(), "redirect_uri": callback_uri(req)}

    @r.get("/start")
    def start(req: Request):
        local(req)
        if not gemini_oauth.section().get("project_id"):
            raise HTTPException(400, "save the Google Cloud project id first")
        if not gemini_oauth.public()["gemini_has_client"]:
            raise HTTPException(400, "save a Google OAuth client first")
        state = secrets.token_urlsafe(24)
        _oauth_states[state] = time.time()
        url = f"{gemini_oauth.consent_url(callback_uri(req))}&state={state}"
        if req.query_params.get("json") == "1":
            return {"url": url}
        return RedirectResponse(url)

    @r.get("/callback")
    def callback(req: Request, code: str = "", state: str = "", error: str = ""):
        local(req)
        if time.time() - _oauth_states.pop(state, 0) > 600:
            return RedirectResponse("/?connect_error=gemini_state#/settings")
        if error or not code:
            return RedirectResponse(f"/?connect_error=gemini_{error or 'no_code'}#/settings")
        try:
            tokens = gemini_oauth.exchange_code(code, callback_uri(req))
            email = gemini_oauth.account_email(tokens["access_token"])
            owner = (gemini_oauth.section().get("owner_email") or "").strip().lower()
            if owner and email != owner:
                return RedirectResponse("/?connect_error=gemini_account#/settings")
            gemini_oauth.save({
                "refresh_token": tokens["refresh_token"],
                "account": email,
                "owner_email": owner or email,
                "connected_at": time.strftime("%Y-%m-%d %H:%M"),
            })
        except Exception:
            return RedirectResponse("/?connect_error=gemini_exchange#/settings")
        return RedirectResponse("/?connected=gemini#/settings")

    @r.delete("")
    def disconnect(req: Request):
        local(req)
        return gemini_oauth.disconnect()

    return r
