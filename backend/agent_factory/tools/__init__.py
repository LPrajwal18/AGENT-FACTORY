"""Tools and permission ladder (L0 read … L4 never): MCP, GitHub, web/browser, desktop control, SQL, Gmail, Slack, files.

`default_registry(memory)` holds every built-in tool (plus `memory_recall` when a MemoryStore is given);
add MCP tools with `registry.add` after `mcp.connect_all()`.
"""

from ..interfaces import MemoryStore
from . import computer, files, github, google, shell, slack, sql, web
from .base import EXTERNAL, NETWORK, NEVER, READ, SANDBOX, FnTool, Registry, tool


def default_registry(memory: MemoryStore | None = None) -> Registry:
    built_in = [t for m in (files, shell, web, github, sql, google, slack, computer) for t in m.TOOLS]
    return Registry(built_in + (shell.memory_tools(memory) if memory else []))


__all__ = ["EXTERNAL", "NETWORK", "NEVER", "READ", "SANDBOX", "FnTool", "Registry", "default_registry", "tool"]
