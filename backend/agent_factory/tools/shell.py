"""`shell` for coding and QA agents, and `memory_recall` bound to a MemoryStore."""

from __future__ import annotations

import asyncio
import os
import signal

from ..interfaces import MemoryStore
from .base import READ, SANDBOX, FnTool, tool

MAX_OUT = 12_000


@tool("shell", "Run a shell command (bash) in the run workspace, e.g. tests, builds, git. Returns exit code and the "
      "last part of combined stdout/stderr.",
      {"command": {"type": "string"}, "timeout_s": {"type": "integer", "default": 120}}, SANDBOX, ["command"])
async def shell(args, ctx):
    # shortcut: cwd is the workspace but the process is not jailed; add a container/bubblewrap before untrusted briefs
    timeout = min(int(args.get("timeout_s", 120)), 900)
    p = await asyncio.create_subprocess_exec("bash", "-lc", args["command"], cwd=ctx.workspace, start_new_session=True,
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), timeout)
        status = f"exit {p.returncode}"
    except asyncio.TimeoutError:
        os.killpg(p.pid, signal.SIGKILL)
        out, _ = await p.communicate()
        status = f"timeout after {timeout}s (killed)"
    text = out.decode("utf-8", "replace")
    if len(text) > MAX_OUT:  # test and build output matters most at the end
        text = f"…[{len(text) - MAX_OUT} chars cut]\n" + text[-MAX_OUT:]
    return f"{status}\n{text}"


def memory_tools(store: MemoryStore) -> list[FnTool]:
    @tool("memory_recall", "Recall relevant memories and team knowledge for a query (yours plus shared ones).",
          {"query": {"type": "string"}, "k": {"type": "integer", "default": 8}}, READ, ["query"])
    async def memory_recall(args, ctx):
        hits = await store.recall(args["query"], agent_id=ctx.agent_id, k=int(args.get("k", 8)))
        return "\n".join(f"[{h.score:.2f}] {h.text} (source: {h.source})" for h in hits) or "no memories"
    return [memory_recall]


TOOLS = [shell]
