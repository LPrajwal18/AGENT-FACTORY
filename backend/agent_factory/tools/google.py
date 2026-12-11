"""Gmail, Drive, Docs and Sheets over REST with the owner's Google OAuth refresh token.

`tools.google` in `.local/settings.json`: client_id, client_secret, refresh_token.
`consent_url` / `exchange_code` are for the api's "Sign in with Google" settings flow.
"""

from __future__ import annotations

import base64
import json
import time
from email.message import EmailMessage
from urllib.parse import urlencode, urlparse

from .base import EXTERNAL, NETWORK, clip, cred, http, tool

TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/drive",
          "https://www.googleapis.com/auth/documents", "https://www.googleapis.com/auth/spreadsheets"]
_token: dict = {}


def consent_url(redirect_uri: str) -> str:
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": cred("google", "client_id"), "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent"})


async def exchange_code(code: str, redirect_uri: str) -> str:
    """Returns the refresh token; the caller stores it in settings."""
    r = await http("POST", TOKEN_URL, data={"code": code, "client_id": cred("google", "client_id"),
                                           "client_secret": cred("google", "client_secret"),
                                           "redirect_uri": redirect_uri, "grant_type": "authorization_code"})
    return r.json()["refresh_token"]


async def _auth() -> dict:
    if _token.get("exp", 0) < time.time() + 60:
        r = await http("POST", TOKEN_URL, data={"client_id": cred("google", "client_id"),
                                               "client_secret": cred("google", "client_secret"),
                                               "refresh_token": cred("google", "refresh_token"),
                                               "grant_type": "refresh_token"})
        d = r.json()
        _token.update(access=d["access_token"], exp=time.time() + d.get("expires_in", 3600))
    return {"Authorization": f"Bearer {_token['access']}"}


def _url(url: str) -> str:
    if not (urlparse(url).hostname or "").endswith(".googleapis.com"):
        raise PermissionError("only https://*.googleapis.com URLs")
    return url


def _gmail_text(msg: dict) -> str:
    h = {x["name"]: x["value"] for x in msg.get("payload", {}).get("headers", [])}
    parts, body = [msg.get("payload", {})], []
    while parts:
        p = parts.pop()
        parts += p.get("parts", [])
        if p.get("mimeType") == "text/plain" and p.get("body", {}).get("data"):
            body.append(base64.urlsafe_b64decode(p["body"]["data"]).decode("utf-8", "replace"))
    return "\n".join(f"{k}: {h[k]}" for k in ("From", "To", "Date", "Subject") if k in h) + "\n\n" + "\n".join(body)


@tool("google_read", "GET a Google API URL. Gmail: https://gmail.googleapis.com/gmail/v1/users/me/messages?q=... "
      "(a single message .../messages/ID is returned as headers + plain text); Drive: https://www.googleapis.com/drive/v3/files?q=...; "
      "Drive export as text: .../drive/v3/files/ID/export?mimeType=text/plain; "
      "Docs: https://docs.googleapis.com/v1/documents/ID; Sheets: https://sheets.googleapis.com/v4/spreadsheets/ID/values/A1:Z100",
      {"url": {"type": "string"}}, NETWORK)
async def google_read(args, ctx):
    r = await http("GET", _url(args["url"]), headers=await _auth())
    if "json" not in r.headers.get("content-type", ""):  # Drive export/download (alt=media)
        return clip(r.text)
    d = r.json()
    return clip(_gmail_text(d) if "payload" in d else json.dumps(d, separators=(",", ":")))


@tool("google_write", "POST/PATCH/PUT a Google API URL with a JSON body, e.g. Docs batchUpdate, Sheets values update, "
      "Drive file create (needs approval).",
      {"method": {"type": "string", "enum": ["POST", "PATCH", "PUT"]}, "url": {"type": "string"}, "body": {"type": "object"}},
      EXTERNAL)
async def google_write(args, ctx):
    r = await http(args["method"], _url(args["url"]), headers=await _auth(), json=args["body"])
    return clip(r.text, 2000)


@tool("gmail_send", "Send an email from the owner's Gmail (needs approval).",
      {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}}, EXTERNAL)
async def gmail_send(args, ctx):
    m = EmailMessage()
    m["To"], m["Subject"] = args["to"], args["subject"]
    m.set_content(args["body"])
    raw = base64.urlsafe_b64encode(m.as_bytes()).decode()
    r = await http("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                   headers=await _auth(), json={"raw": raw})
    return json.dumps({"id": r.json().get("id")})


TOOLS = [google_read, google_write, gmail_send]
