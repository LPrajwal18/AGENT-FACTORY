"""Web search (Brave API when a key is set, DuckDuckGo HTML otherwise), page fetch as text, generic REST/webhook."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

from .base import EXTERNAL, NETWORK, clip, http, settings, tool


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head"}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in self.SKIP
        if tag in ("p", "br", "li", "h1", "h2", "h3", "h4", "tr", "div"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(page: str) -> str:
    p = _Text()
    p.feed(page)
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", "".join(p.out))).strip()


@tool("web_search", "Search the web. Returns title, url and snippet per result.",
      {"query": {"type": "string"}, "n": {"type": "integer", "default": 8}}, NETWORK, ["query"])
async def web_search(args, ctx):
    q, n = args["query"], int(args.get("n", 8))
    key = settings().get("web", {}).get("brave_key")
    if key:
        r = await http("GET", "https://api.search.brave.com/res/v1/web/search", params={"q": q, "count": n},
                       headers={"X-Subscription-Token": key, "Accept": "application/json"})
        hits = [(x["title"], x["url"], x.get("description", "")) for x in r.json().get("web", {}).get("results", [])]
    else:
        r = await http("POST", "https://html.duckduckgo.com/html/", data={"q": q}, headers={"User-Agent": "Mozilla/5.0"})
        links = re.findall(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', r.text, re.S)
        snips = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', r.text, re.S)
        hits = [(html_to_text(t), html.unescape(u), html_to_text(s)) for (u, t), s in zip(links, snips + [""] * len(links))]
    return "\n\n".join(f"{t}\n{u}\n{s}" for t, u, s in hits[:n]) or "no results"


@tool("web_fetch", "Fetch a URL and return its readable text.",
      {"url": {"type": "string"}, "max_chars": {"type": "integer", "default": 20000}}, NETWORK, ["url"])
async def web_fetch(args, ctx):
    r = await http("GET", args["url"], headers={"User-Agent": "Mozilla/5.0 AgentFactory"})
    body = html_to_text(r.text) if "html" in r.headers.get("content-type", "") else r.text
    return clip(body, int(args.get("max_chars", 20_000)))


@tool("http_get", "GET a REST endpoint. Optional headers and query params.",
      {"url": {"type": "string"}, "headers": {"type": "object"}, "params": {"type": "object"}}, NETWORK, ["url"])
async def http_get(args, ctx):
    r = await http("GET", args["url"], headers=args.get("headers"), params=args.get("params"))
    return clip(f"{r.status_code}\n{r.text}")


@tool("http_send", "POST/PUT/PATCH/DELETE to a REST API or webhook (external write, needs approval).",
      {"method": {"type": "string", "enum": ["POST", "PUT", "PATCH", "DELETE"]}, "url": {"type": "string"},
       "json": {}, "headers": {"type": "object"}}, EXTERNAL, ["method", "url"])
async def http_send(args, ctx):
    r = await http(args["method"], args["url"], json=args.get("json"), headers=args.get("headers"))
    return clip(f"{r.status_code}\n{r.text}")


TOOLS = [web_search, web_fetch, http_get, http_send]
