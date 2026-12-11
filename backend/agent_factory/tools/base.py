"""Tool helper, registry with the permission ladder, local credentials and the network allowlist."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import httpx

from ..interfaces import RunContext, Tool, ToolSpec

READ, SANDBOX, NETWORK, EXTERNAL, NEVER = range(5)

ROOT = Path(__file__).resolve().parents[3]
LOCAL_DIR = Path(os.environ.get("AGENT_FACTORY_LOCAL_DIR", ROOT / ".local"))


def settings() -> dict:
    """Credentials live only in the gitignored `.local/settings.json`, under the `tools` key."""
    f = LOCAL_DIR / "settings.json"
    try:
        return json.loads(f.read_text()).get("tools", {}) if f.exists() else {}
    except json.JSONDecodeError:
        return {}


def save_section(section: str, values: dict | None) -> None:
    """Merge `values` into `tools.<section>` of the gitignored settings file (None removes the section)."""
    f = LOCAL_DIR / "settings.json"
    try:
        raw = json.loads(f.read_text()) if f.exists() else {}
    except json.JSONDecodeError:
        raw = {}
    tools = raw.setdefault("tools", {})
    if values is None:
        tools.pop(section, None)
    else:
        tools[section] = {**tools.get(section, {}), **values}
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(raw, indent=2))
    os.chmod(f, 0o600)


def cred(section: str, key: str) -> str:
    v = settings().get(section, {}).get(key)
    if not v:
        raise PermissionError(f"missing credential tools.{section}.{key} in .local/settings.json")
    return v


def check_host(url: str) -> None:
    """L2: when `tools.allow_hosts` is set, only those hosts (and subdomains) are reachable."""
    allow = settings().get("allow_hosts") or []
    host = urlparse(url).hostname or ""
    if urlparse(url).scheme not in ("http", "https"):
        raise PermissionError(f"blocked scheme: {url}")
    if allow and not any(host == h or host.endswith("." + h) for h in allow):
        raise PermissionError(f"host not in allowlist: {host}")


transport: httpx.AsyncBaseTransport | None = None  # tests swap in httpx.MockTransport


async def http(method: str, url: str, **kw) -> httpx.Response:
    check_host(url)
    async with httpx.AsyncClient(timeout=30, follow_redirects=True, transport=transport) as c:
        r = await c.request(method, url, **kw)
    r.raise_for_status()
    return r


def clip(text: str, n: int = 20_000) -> str:
    """Keep tool output inside the per-call context budget."""
    return text if len(text) <= n else text[:n] + f"\n…[truncated {len(text) - n} chars]"


def in_workspace(ctx: RunContext, path: str) -> Path:
    """L1: resolve a path inside the run's sandbox, refusing escapes."""
    root = Path(ctx.workspace).resolve()
    p = (root / path).resolve()
    if not p.is_relative_to(root):
        raise PermissionError(f"path escapes workspace: {path}")
    return p


@dataclass
class FnTool:
    spec: ToolSpec
    fn: Callable[[dict[str, Any], RunContext], Awaitable[str]]

    async def run(self, args: dict[str, Any], ctx: RunContext) -> str:
        return await self.fn(args, ctx)


def tool(name: str, description: str, params: dict[str, Any], level: int = READ, required: list[str] | None = None):
    """Decorator: `params` are JSON-schema properties; all are required unless `required` says otherwise."""
    schema = {"type": "object", "properties": params, "required": list(params) if required is None else required}

    def wrap(fn):
        return FnTool(ToolSpec(name, description, schema, level), fn)
    return wrap


class Registry:
    def __init__(self, tools: list[Tool] = ()):
        self.tools: dict[str, Tool] = {}
        for t in tools:
            self.add(t)

    def add(self, t: Tool) -> None:
        self.tools[t.spec.name] = t

    def specs(self, names: list[str] | None = None) -> list[ToolSpec]:
        return [t.spec for n, t in self.tools.items() if names is None or n in names]

    async def call(self, name: str, args: dict[str, Any], ctx: RunContext) -> str:
        """Run a tool through the ladder: L4 never, L3 needs `ctx.approve`, errors come back as text."""
        t = self.tools.get(name)
        if t is None:
            return f"error: unknown tool {name}"
        if t.spec.level >= NEVER:
            return f"error: {name} is not allowed"
        if t.spec.level == EXTERNAL and not (ctx.approve and await ctx.approve(name, args)):
            return f"error: {name} needs owner approval (denied)"
        try:
            return await t.run(args, ctx)
        except Exception as e:  # the agent sees the failure and can re-plan
            return f"error: {type(e).__name__}: {e}"
