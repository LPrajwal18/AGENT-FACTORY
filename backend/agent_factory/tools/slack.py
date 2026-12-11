"""Slack Web API with a bot token from `tools.slack.token`."""

from __future__ import annotations

import json

from .base import EXTERNAL, NETWORK, clip, cred, http, tool

READ_PREFIXES = ("conversations.", "users.", "search.", "team.", "reactions.get", "files.list", "files.info")


async def _call(method: str, **kw) -> dict:
    r = await http("POST" if "json" in kw else "GET", f"https://slack.com/api/{method}",
                   headers={"Authorization": f"Bearer {cred('slack', 'token')}"}, **kw)
    d = r.json()
    if not d.get("ok"):
        raise RuntimeError(f"slack {method}: {d.get('error')}")
    return d


@tool("slack_read", "Call a read-only Slack method, e.g. conversations.list, conversations.history {channel}, "
      "conversations.replies {channel, ts}, search.messages {query}, users.info {user}.",
      {"method": {"type": "string"}, "params": {"type": "object"}}, NETWORK, ["method"])
async def slack_read(args, ctx):
    if not args["method"].startswith(READ_PREFIXES) or args["method"].endswith((".join", ".leave", ".archive", ".create")):
        raise PermissionError(f"{args['method']} is not a read method; use slack_post")
    return clip(json.dumps(await _call(args["method"], params=args.get("params") or {}), separators=(",", ":")))


@tool("slack_post", "Post a Slack message (needs approval). Optional thread_ts to reply in a thread.",
      {"channel": {"type": "string"}, "text": {"type": "string"}, "thread_ts": {"type": "string"}}, EXTERNAL,
      ["channel", "text"])
async def slack_post(args, ctx):
    d = await _call("chat.postMessage", json={k: v for k, v in args.items() if v})
    return json.dumps({"channel": d["channel"], "ts": d["ts"]})


TOOLS = [slack_read, slack_post]
