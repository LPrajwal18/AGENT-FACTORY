"""Plug any MCP server in as tools.

`tools.mcp` in `.local/settings.json`: {"name": {"command": "npx", "args": [...], "env": {...}, "level": 2}}
or {"name": {"url": "http://host/mcp", "headers": {...}, "level": 2}}. `level` is the ladder rung for all its tools.
"""

from __future__ import annotations

import logging
from contextlib import AsyncExitStack

from ..interfaces import ToolSpec
from .base import NETWORK, FnTool, clip, settings

log = logging.getLogger(__name__)


class McpServer:
    def __init__(self, name: str, cfg: dict):
        self.name, self.cfg, self.stack, self.session = name, cfg, AsyncExitStack(), None

    async def start(self) -> list[FnTool]:
        from mcp import ClientSession, StdioServerParameters
        if url := self.cfg.get("url"):
            from mcp.client.streamable_http import streamablehttp_client
            read, write, _ = await self.stack.enter_async_context(streamablehttp_client(url, headers=self.cfg.get("headers")))
        else:
            from mcp.client.stdio import stdio_client
            params = StdioServerParameters(command=self.cfg["command"], args=self.cfg.get("args", []), env=self.cfg.get("env"))
            read, write = await self.stack.enter_async_context(stdio_client(params))
        self.session = await self.stack.enter_async_context(ClientSession(read, write))
        await self.session.initialize()
        return [self._wrap(t) for t in (await self.session.list_tools()).tools]

    def _wrap(self, t) -> FnTool:
        async def run(args, ctx, _name=t.name):
            r = await self.session.call_tool(_name, args)
            text = "\n".join(getattr(c, "text", f"[{c.type}]") for c in r.content)
            return clip(("error: " if r.isError else "") + text)
        spec = ToolSpec(f"mcp_{self.name}_{t.name}", t.description or "", t.inputSchema, self.cfg.get("level", NETWORK))
        return FnTool(spec, run)

    async def close(self) -> None:
        await self.stack.aclose()


async def connect_all() -> tuple[list[FnTool], list[McpServer]]:
    """Start every configured server; a server that fails to start is skipped, not fatal."""
    tools, servers = [], []
    for name, cfg in settings().get("mcp", {}).items():
        s = McpServer(name, cfg)
        try:
            tools += await s.start()
            servers.append(s)
        except Exception as e:
            log.warning("mcp server %s failed to start: %s", name, type(e).__name__)
            await s.close()
    return tools, servers
