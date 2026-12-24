"""Official Gemini API Google sign-in. Tokens stay in `.local/settings.json` under `gemini_oauth`.

This is Google Cloud OAuth for the Generative Language API. It is not Gemini-app or Google AI
subscription login. GET helpers never return a token.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from .common import TIMEOUT, ProviderError
from .openai_compat import OpenAICompat

TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
GEMINI_OPENAI = "https://generativelanguage.googleapis.com/v1beta/openai"
SCOPES = [
    "openid",
    "email",
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/generative-language.retriever",
]
_token: dict = {}


def settings_path() -> Path:
    root = Path(__file__).resolve().parents[3]
    return Path(os.environ.get("AGENT_FACTORY_LOCAL_DIR", root / ".local")) / "settings.json"


def _read() -> dict:
    path = settings_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return {}


def _write(raw: dict) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw, indent=2))
    path.chmod(0o600)


def section() -> dict:
    return dict(_read().get("gemini_oauth") or {})


def save(values: dict | None) -> dict:
    raw = _read()
    if values is None:
        raw.pop("gemini_oauth", None)
    else:
        cur = dict(raw.get("gemini_oauth") or {})
        cur.update(values)
        raw["gemini_oauth"] = cur
    _write(raw)
    _token.clear()
    return section()


def client() -> tuple[str, str]:
    sec = section()
    cid, secret = sec.get("client_id") or "", sec.get("client_secret") or ""
    if cid and secret:
        return cid, secret
    google = (_read().get("tools") or {}).get("google") or {}
    return google.get("client_id") or "", google.get("client_secret") or ""


def connected() -> bool:
    sec = section()
    return bool(sec.get("refresh_token") and sec.get("project_id") and client()[0])


def public() -> dict:
    sec = section()
    cid, secret = client()
    return {
        "gemini_connected": connected(),
        "gemini_account": sec.get("account") or "",
        "gemini_owner": sec.get("owner_email") or "",
        "gemini_project": sec.get("project_id") or "",
        "gemini_has_client": bool(cid and secret),
        "gemini_connected_at": sec.get("connected_at") or "",
    }


def disconnect() -> dict:
    keep = {k: v for k, v in section().items() if k in ("client_id", "client_secret", "project_id", "owner_email")}
    save(None)
    if keep:
        save(keep)
    return public()


def consent_url(redirect_uri: str) -> str:
    cid, _ = client()
    if not cid:
        raise LookupError("save a Google OAuth client first")
    return AUTH_URL + "?" + urlencode({
        "client_id": cid, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent",
    })


def exchange_code(code: str, redirect_uri: str) -> dict:
    cid, secret = client()
    r = httpx.post(TOKEN_URL, data={
        "code": code, "client_id": cid, "client_secret": secret,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code",
    }, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise ProviderError(r.status_code, "Google rejected the sign-in code")
    data = r.json()
    if not data.get("refresh_token"):
        raise ProviderError(400, "Google did not return a refresh token; sign in again and grant access")
    return data


def account_email(access_token: str) -> str:
    r = httpx.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise ProviderError(r.status_code, "could not read the signed-in Google account")
    email = (r.json().get("email") or "").strip().lower()
    if not email:
        raise ProviderError(400, "Google account has no email")
    return email


def access_token() -> str:
    if _token.get("exp", 0) > time.time() + 60 and _token.get("access"):
        return _token["access"]
    sec = section()
    cid, secret = client()
    refresh = sec.get("refresh_token") or ""
    if not (cid and secret and refresh):
        raise LookupError("Gemini Google sign-in is not connected")
    r = httpx.post(TOKEN_URL, data={
        "client_id": cid, "client_secret": secret,
        "refresh_token": refresh, "grant_type": "refresh_token",
    }, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise ProviderError(r.status_code, "Gemini Google sign-in expired; connect again in Settings")
    data = r.json()
    _token.update(access=data["access_token"], exp=time.time() + int(data.get("expires_in", 3600)))
    return _token["access"]


class GeminiLogin:
    """Gemini OpenAI-compat client that refreshes a Google OAuth access token per call."""

    id = "gemini"

    def __init__(self, project_id: str, *, embed_model: str | None = "gemini-embedding-001",
                 client: httpx.AsyncClient | None = None):
        self._project = project_id
        self._inner = OpenAICompat("gemini", GEMINI_OPENAI, "oauth", embed_model=embed_model, client=client)

    def __repr__(self) -> str:
        return "GeminiLogin()"

    def _apply(self) -> None:
        self._inner._headers = {
            "Authorization": f"Bearer {access_token()}",
            "x-goog-user-project": self._project,
        }

    async def chat(self, *args, **kwargs):
        self._apply()
        return await self._inner.chat(*args, **kwargs)

    async def embed(self, *args, **kwargs):
        self._apply()
        return await self._inner.embed(*args, **kwargs)
