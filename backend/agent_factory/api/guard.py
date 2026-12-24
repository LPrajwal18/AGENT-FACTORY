"""Who may change state. The server listens on 0.0.0.0, so POST/PUT/PATCH/DELETE are accepted only from loopback and
the WSL host gateway (the Windows host, so the WSL-IP URL keeps working from a Windows browser). Other LAN hosts get
403 unless AGENT_FACTORY_ALLOW_LAN=1 and they send the token from `.local/lan-token` (header `X-AF-Token` or
`?token=`). A public tunnel Host is never trusted, even when the tunnel process connects from loopback. Trusted
requests carry `scope["af_trusted"]`, which the routers' own local-only checks also accept.
`AGENT_FACTORY_PUBLIC_DEMO=1` lets public visitors start and approve briefs on the saved model key.
Settings, connectors, and Gemini sign-in stay local-only, and the key is never returned.
"""

from __future__ import annotations

import hmac
import ipaddress
import os
import re
import secrets
import socket
import struct
from pathlib import Path
from urllib.parse import parse_qs

from fastapi.responses import JSONResponse

LOOPBACK = {"127.0.0.1", "::1"}
WRITE = {"POST", "PUT", "PATCH", "DELETE"}
PUBLIC_DEMO_WRITE = re.compile(r"^/api/(briefs(/[^/]+/cancel)?|blueprint/(approve|edit)|approvals/[^/]+)$")


def default_gateway(route_file: str | Path = "/proc/net/route") -> str | None:
    """IPv4 default gateway from the kernel routing table; under WSL2 that is the Windows host."""
    try:
        for line in Path(route_file).read_text().splitlines()[1:]:
            f = line.split()
            if f[1] == "00000000" and int(f[3], 16) & 2:  # default route with the gateway flag
                return socket.inet_ntoa(struct.pack("<L", int(f[2], 16)))
    except (OSError, IndexError, ValueError):
        pass
    return None


def request_host_is_local(scope) -> bool:
    """True when the browser Host is localhost or a private LAN address, not a public tunnel name."""
    raw = dict(scope.get("headers") or []).get(b"host", b"").decode().strip().lower()
    if not raw:
        return False
    name = raw.rsplit(":", 1)[0].strip("[]")
    if name in {"localhost", "127.0.0.1", "::1"} or name.startswith("127."):
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    return bool(ip.is_private or ip.is_loopback)


def public_demo_write(scope) -> bool:
    """Public demo visitors may start and approve briefs. They still cannot change the saved key."""
    return (os.environ.get("AGENT_FACTORY_PUBLIC_DEMO") == "1"
            and scope.get("method") in WRITE
            and not request_host_is_local(scope)
            and bool(PUBLIC_DEMO_WRITE.match(scope.get("path") or "")))


def lan_token(local_dir: Path) -> str:
    f = local_dir / "lan-token"
    if not f.exists():
        local_dir.mkdir(parents=True, exist_ok=True)
        f.write_text(secrets.token_urlsafe(24))
        f.chmod(0o600)
    return f.read_text().strip()


class Guard:
    def __init__(self, app, trusted: set[str], token: str | None = None):
        self.app, self.trusted, self.token = app, trusted, token

    def _sent_token(self, scope) -> str:
        sent = dict(scope.get("headers") or []).get(b"x-af-token", b"").decode()
        return sent or parse_qs(scope.get("query_string", b"").decode()).get("token", [""])[0]

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            host = (scope.get("client") or ("",))[0]
            peer_ok = host in self.trusted or bool(self.token and hmac.compare_digest(self._sent_token(scope), self.token))
            ok = peer_ok and request_host_is_local(scope)
            scope["af_trusted"] = ok
            if not ok and not public_demo_write(scope) and scope["method"] in WRITE:
                return await JSONResponse({"detail": "changes are accepted only from this PC"}, 403)(scope, receive, send)
        await self.app(scope, receive, send)
