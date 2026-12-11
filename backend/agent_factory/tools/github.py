"""GitHub REST: one read tool and one approved write tool cover repos, issues, PRs, contents and search."""

from __future__ import annotations

import base64
import json

from .base import EXTERNAL, NETWORK, clip, http, settings, tool

API = "https://api.github.com"


def _headers() -> dict:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token := settings().get("github", {}).get("token"):  # public reads work without one
        h["Authorization"] = f"Bearer {token}"
    return h


def _path(p: str) -> str:
    if "://" in p or ".." in p:
        raise ValueError("path must be an API path like /repos/{owner}/{repo}/issues")
    return API + "/" + p.lstrip("/")


def _lean(d):
    """Drop API link fields, node ids and nulls: they are most of GitHub's JSON and useless to an agent."""
    if isinstance(d, list):
        return [_lean(x) for x in d]
    if isinstance(d, dict):
        return {k: _lean(v) for k, v in d.items() if v is not None and k != "node_id" and k != "url"
                and not (k.endswith("_url") and k != "html_url")}
    return d


@tool("github_read", "GET a GitHub API path, e.g. /repos/o/r, /repos/o/r/issues?state=open, /repos/o/r/pulls/1/files, "
      "/repos/o/r/contents/README.md (file content is decoded), /search/code?q=...",
      {"path": {"type": "string"}}, NETWORK)
async def github_read(args, ctx):
    data = (await http("GET", _path(args["path"]), headers=_headers())).json()
    if isinstance(data, dict) and data.get("encoding") == "base64":
        return clip(base64.b64decode(data["content"]).decode("utf-8", "replace"))
    return clip(json.dumps(_lean(data), separators=(",", ":")))


@tool("github_write", "POST/PATCH/PUT a GitHub API path with a JSON body: create issues/comments/PRs "
      "(POST /repos/o/r/pulls {title, head, base, body}), update or merge (needs approval).",
      {"method": {"type": "string", "enum": ["POST", "PATCH", "PUT"]}, "path": {"type": "string"}, "body": {"type": "object"}},
      EXTERNAL)
async def github_write(args, ctx):
    r = await http(args["method"], _path(args["path"]), headers=_headers(), json=args["body"])
    d = r.json()
    return json.dumps({k: d.get(k) for k in ("number", "html_url", "state", "merged", "sha")} if isinstance(d, dict) else d)


TOOLS = [github_read, github_write]
