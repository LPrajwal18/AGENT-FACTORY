"""Owner's Gmail: email triggers, alerts and approvals, over the Gmail REST API with stdlib HTTP.

Credentials live in `.local/gmail.json` (gitignored): {"client_id", "client_secret", "refresh_token", "owner"}.
Get the refresh token once with `python -m agent_factory.scheduler.gmail login` (Google OAuth, loopback redirect).
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Callable

API = "https://gmail.googleapis.com/gmail/v1/users/me/"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/gmail.modify"
TRIGGER_QUERY = 'is:unread subject:"[agent]"'

Http = Callable[[str, str, bytes | None, dict[str, str]], Any]  # (method, url, body, headers) -> parsed JSON


def urllib_http(method: str, url: str, body: bytes | None, headers: dict[str, str]) -> Any:
    with urllib.request.urlopen(urllib.request.Request(url, data=body, method=method, headers=headers),
                                timeout=30) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


class Gmail:
    def __init__(self, creds_path: str | Path = ".local/gmail.json", http: Http = urllib_http):
        self.path, self.http = Path(creds_path), http
        self.creds: dict[str, str] = json.loads(self.path.read_text())
        self.owner = self.creds["owner"].lower()
        self._token, self._expires = "", 0.0

    def token(self) -> str:
        if time.time() > self._expires - 60:
            form = urllib.parse.urlencode({k: self.creds[k] for k in ("client_id", "client_secret", "refresh_token")}
                                          | {"grant_type": "refresh_token"}).encode()
            r = self.http("POST", TOKEN_URL, form, {"Content-Type": "application/x-www-form-urlencoded"})
            self._token, self._expires = r["access_token"], time.time() + int(r.get("expires_in", 3600))
        return self._token

    def api(self, method: str, path: str, body: dict | None = None) -> Any:
        return self.http(method, API + path, json.dumps(body).encode() if body is not None else None,
                         {"Authorization": f"Bearer {self.token()}", "Content-Type": "application/json"})

    def send(self, subject: str, body: str, *, to: str | None = None, thread_id: str | None = None) -> dict:
        msg = EmailMessage()
        msg["To"], msg["Subject"] = to or self.owner, subject
        msg.set_content(body)
        payload = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}
        return self.api("POST", "messages/send", payload | ({"threadId": thread_id} if thread_id else {}))

    def read(self, msg_id: str) -> dict[str, str]:
        m = self.api("GET", f"messages/{msg_id}?format=full")
        headers = {h["name"].lower(): h["value"] for h in m["payload"].get("headers", [])}
        return {"id": m["id"], "threadId": m["threadId"], "subject": headers.get("subject", ""),
                "from": parseaddr(headers.get("from", ""))[1].lower(), "body": _text(m["payload"]),
                "ts": m.get("internalDate", "0")}

    def unread(self, query: str = TRIGGER_QUERY) -> list[dict[str, str]]:
        ids = self.api("GET", "messages?" + urllib.parse.urlencode({"q": query, "maxResults": 20})).get("messages", [])
        return [self.read(m["id"]) for m in ids]

    def mark_read(self, msg_id: str) -> None:
        self.api("POST", f"messages/{msg_id}/modify", {"removeLabelIds": ["UNREAD"]})

    async def notify(self, subject: str, body: str) -> None:
        """Manager(notify=...): email the owner."""
        await asyncio.to_thread(self.send, subject, body)

    def alert_hook(self, alert: Any) -> None:
        """budget Governor.alert_hooks entry: sync hook, so send without blocking the caller."""
        threading.Thread(target=self.send, args=(f"Agent Factory budget alert: {alert}", str(alert)),
                         daemon=True).start()

    async def poll_trigger(self, run, *, query: str = TRIGGER_QUERY, every: float = 60.0) -> None:
        """Start a run for every unread "[agent] ..." email from the owner; others are ignored, never run."""
        while True:
            for m in await asyncio.to_thread(self.unread, query):
                await asyncio.to_thread(self.mark_read, m["id"])
                if m["from"] == self.owner:
                    subject = re.sub(r"^\s*\[agent\]\s*", "", m["subject"], flags=re.I)
                    asyncio.ensure_future(run(f"{subject}\n\n{m['body']}".strip(), "email"))
            await asyncio.sleep(every)

    async def approve(self, action: str, detail: dict, *, timeout: float = 86400, every: float = 60.0) -> bool:
        """RunContext.approve: email the owner and wait for a reply starting with APPROVE or DENY (timeout = deny)."""
        sent = await asyncio.to_thread(self.send, f"[Approval] {action}",
                                       f"An agent wants to: {action}\n\n{json.dumps(detail, indent=2)[:8000]}\n\n"
                                       "Reply APPROVE or DENY.")
        deadline = time.time() + timeout
        while time.time() < deadline:
            thread = await asyncio.to_thread(self.api, "GET", f"threads/{sent['threadId']}?format=full")
            for m in thread.get("messages", []):
                if m["id"] == sent["id"]:
                    continue
                frm = parseaddr(next((h["value"] for h in m["payload"].get("headers", [])
                                      if h["name"].lower() == "from"), ""))[1].lower()
                word = _text(m["payload"]).strip().split(maxsplit=1)[:1]
                if frm == self.owner and word and word[0].upper().strip(".!,") in ("APPROVE", "DENY"):
                    return word[0].upper().startswith("APPROVE")
            await asyncio.sleep(every)
        return False


def _text(payload: dict) -> str:
    """First text/plain part of a Gmail message payload."""
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"] + "==").decode(errors="replace")
    return next((t for p in payload.get("parts", []) if (t := _text(p))), "")


def login(creds_path: str = ".local/gmail.json", port: int = 8791) -> None:
    """One-time Google login: needs client_id/client_secret (Desktop OAuth client) already in the creds file."""
    import http.server
    import webbrowser

    path = Path(creds_path)
    creds = json.loads(path.read_text())
    redirect = f"http://127.0.0.1:{port}"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(
        {"client_id": creds["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
         "access_type": "offline", "prompt": "consent"})
    got: dict[str, str] = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            got.update(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Agent Factory is connected to Gmail. You can close this tab.")

    print("Open this URL to sign in:\n" + url)
    webbrowser.open(url)
    with http.server.HTTPServer(("127.0.0.1", port), H) as srv:
        while "code" not in got and "error" not in got:
            srv.handle_request()
    if "code" not in got:
        raise SystemExit(f"Google login failed: {got.get('error')}")
    tok = urllib_http("POST", TOKEN_URL, urllib.parse.urlencode(
        {"code": got["code"], "client_id": creds["client_id"], "client_secret": creds["client_secret"],
         "redirect_uri": redirect, "grant_type": "authorization_code"}).encode(),
        {"Content-Type": "application/x-www-form-urlencoded"})
    creds["refresh_token"] = tok["refresh_token"]
    profile = urllib_http("GET", API + "profile", None, {"Authorization": f"Bearer {tok['access_token']}"})
    creds["owner"] = profile["emailAddress"]
    path.write_text(json.dumps(creds, indent=2))
    print(f"Saved Gmail login for {creds['owner']} to {path}")


if __name__ == "__main__":
    import sys

    if sys.argv[1:2] == ["login"]:
        login(*sys.argv[2:3])
    else:
        print("usage: python -m agent_factory.scheduler.gmail login [creds_path]")
