"""Anthropic Messages API client with prompt caching (system, tools and the conversation prefix)."""

from __future__ import annotations

import json
from typing import Callable

import httpx

from ..interfaces import ChatResult, Message, ToolCall, ToolSpec, Usage
from .common import ProviderError, parse_args, priced, safe_name, sse, tool_names

CACHE = {"type": "ephemeral"}


class Anthropic:
    id = "anthropic"

    def __init__(self, api_key: str, *, base_url: str = "https://api.anthropic.com/v1",
                 client: httpx.AsyncClient | None = None):
        self._url = base_url.rstrip("/")
        self._headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(300, connect=15))

    def __repr__(self) -> str:  # keep the key out of logs and tracebacks
        return "Anthropic()"

    @staticmethod
    def _messages(messages: list[Message]) -> tuple[str, list[dict]]:
        system, out = [], []
        for m in messages:
            if m.role == "system":
                system.append(m.content)
                continue
            if m.role == "tool":
                role, blocks = "user", [{"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content}]
            else:
                role = m.role
                blocks = [{"type": "text", "text": m.content}] if m.content else []
                blocks += [{"type": "tool_use", "id": c.id, "name": safe_name(c.name), "input": c.args} for c in m.tool_calls]
            if not blocks:
                continue
            if out and out[-1]["role"] == role:  # the API needs alternating roles; parallel tool results merge
                out[-1]["content"] += blocks
            else:
                out.append({"role": role, "content": blocks})
        if out:
            out[-1]["content"][-1]["cache_control"] = CACHE  # caches the whole prefix for the next agent step
        return "\n\n".join(system), out

    async def chat(self, messages: list[Message], *, model: str, tools: list[ToolSpec] | None = None,
                   max_tokens: int = 4096, on_text: Callable[[str], None] | None = None) -> ChatResult:
        system, msgs = self._messages(messages)
        body = {"model": model, "max_tokens": max_tokens, "messages": msgs, "stream": True}
        if system:
            body["system"] = [{"type": "text", "text": system, "cache_control": CACHE}]
        if tools:
            body["tools"] = [{"name": safe_name(t.name), "description": t.description, "input_schema": t.parameters}
                             for t in tools]
            body["tools"][-1]["cache_control"] = CACHE
        names = tool_names(tools)
        text, blocks, usage = [], {}, Usage()
        async for ev in sse(self._client, f"{self._url}/messages", self._headers, body):
            kind = ev.get("type")
            if kind == "message_start":
                u = ev["message"].get("usage") or {}
                cached = u.get("cache_read_input_tokens") or 0
                usage = Usage(u.get("input_tokens", 0) + cached + (u.get("cache_creation_input_tokens") or 0),
                              u.get("output_tokens", 0), cached)
            elif kind == "content_block_start" and ev["content_block"]["type"] == "tool_use":
                b = ev["content_block"]
                blocks[ev["index"]] = {"id": b["id"], "name": b["name"], "args": ""}
            elif kind == "content_block_delta":
                d = ev["delta"]
                if d.get("type") == "text_delta":
                    text.append(d["text"])
                    if on_text:
                        on_text(d["text"])
                elif d.get("type") == "input_json_delta":
                    blocks[ev["index"]]["args"] += d["partial_json"]
            elif kind == "message_delta" and ev.get("usage"):
                usage.output_tokens = ev["usage"].get("output_tokens", usage.output_tokens)
            elif kind == "error":
                raise ProviderError(529 if "overloaded" in json.dumps(ev) else 500, json.dumps(ev.get("error")))
        calls = [ToolCall(b["id"], names.get(b["name"], b["name"]), parse_args(b["args"])) for _, b in sorted(blocks.items())]
        return ChatResult("".join(text), calls, priced(model, usage), model)

    async def embed(self, texts: list[str], *, model: str | None = None) -> list[list[float]]:
        raise NotImplementedError("Anthropic has no embeddings API; use local embeddings")
