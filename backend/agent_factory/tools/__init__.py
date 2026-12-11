"""Tools and permission ladder (L0 read … L4 never): MCP, GitHub, web/browser, desktop control, SQL, Gmail, Slack, files.

`default_registry()` holds every built-in tool; add MCP tools with `registry.add` after `mcp.connect_all()`.
"""

from . import computer, files, github, google, slack, sql, web
from .base import EXTERNAL, NETWORK, NEVER, READ, SANDBOX, FnTool, Registry, tool


def default_registry() -> Registry:
    return Registry([t for m in (files, web, github, sql, google, slack, computer) for t in m.TOOLS])


__all__ = ["EXTERNAL", "NETWORK", "NEVER", "READ", "SANDBOX", "FnTool", "Registry", "default_registry", "tool"]
