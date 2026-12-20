"""OpenAI Chat Completions client. Also serves Gemini, DeepSeek, Qwen and OpenRouter via their
OpenAI-compatible endpoints. Prompt caching is automatic on these vendors (prefix caching); for
Anthropic models through OpenRouter the system prompt gets an explicit cache breakpoint."""

from __future__ import annotations

import json
from typing import Callable

import httpx

from ..interfaces import ChatResult, Message, ToolCall, ToolSpec, Usage
from .common import TIMEOUT, error, parse_args, priced, safe_name, sse, tool_names


def _text(piece) -> str:
    """Stream deltas are usually a string; Gemini sometimes sends a list of content parts."""
    if not piece:
        return ""
    if isinstance(piece, str):
        return piece
    if isinstance(piece, list):
        out = []
        for part in piece:
            if isinstance(part, str):
                out.append(part)
            elif isinstance(part, dict) and part.get("text"):
                out.append(part["text"])
        return "".join(out)
    return str(piece)


def _thought_sig(obj) -> str:
    extra = obj.get("extra_content") if isinstance(obj, dict) else None
    if not isinstance(extra, dict):
        return ""
    google = extra.get("google") if isinstance(extra.get("google"), dict) else extra
    sig = google.get("thought_signature") if isinstance(google, dict) else None
    return sig if isinstance(sig, str) else ""


class OpenAICompat:
    def __init__(self, id: str, base_url: str, api_key: str, *, max_tokens_field: str = "max_tokens",
                 embed_model: str | None = None, client: httpx.AsyncClient | None = None,
                 headers: dict[str, str] | None = None):
        self.id = id
        self._url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}", **(headers or {})}
        self._max_field = max_tokens_field
        self._embed_model = embed_model
        self._client = client or httpx.AsyncClient(timeout=TIMEOUT)

    def __repr__(self) -> str:  # keep the key out of logs and tracebacks
        return f"OpenAICompat({self.id})"

    def _messages(self, messages: list[Message], model: str) -> list[dict]:
        out = []
        for m in messages:
            if m.role == "tool":
                out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
            elif m.role == "assistant" and m.tool_calls:
                calls = []
                for c in m.tool_calls:
                    item = {"id": c.id, "type": "function",
                            "function": {"name": safe_name(c.name), "arguments": json.dumps(c.args)}}
                    if self.id == "gemini" and (sig := (c.extra or {}).get("thought_signature")):
                        item["extra_content"] = {"google": {"thought_signature": sig}}
                    calls.append(item)
                msg = {"role": "assistant", "content": m.content or None, "tool_calls": calls}
                if self.id == "gemini" and (sig := (m.extra or {}).get("thought_signature")):
                    msg["extra_content"] = {"google": {"thought_signature": sig}}
                out.append(msg)
            elif m.role == "system" and self.id == "openrouter" and model.startswith("anthropic/"):
                out.append({"role": "system", "content": [
                    {"type": "text", "text": m.content, "cache_control": {"type": "ephemeral"}}]})
            else:
                msg = {"role": m.role, "content": m.content}
                if m.role == "assistant" and self.id == "gemini" and (sig := (m.extra or {}).get("thought_signature")):
                    msg["extra_content"] = {"google": {"thought_signature": sig}}
                out.append(msg)
        return out

    async def chat(self, messages: list[Message], *, model: str, tools: list[ToolSpec] | None = None,
                   max_tokens: int = 4096, on_text: Callable[[str], None] | None = None) -> ChatResult:
        names = tool_names(tools)
        # shortcut: Gemini thinking tokens count against max_tokens, so a 4096 agent cap can return empty
        cap = max(max_tokens, 16384) if self.id == "gemini" else max_tokens
        body = {"model": model, "messages": self._messages(messages, model), self._max_field: cap,
                "stream": True, "stream_options": {"include_usage": True}}
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": safe_name(t.name), "description": t.description,
                                                               "parameters": t.parameters}} for t in tools]
        text, calls, usage, extra = [], {}, Usage(), {}
        async for chunk in sse(self._client, f"{self._url}/chat/completions", self._headers, body):
            if u := chunk.get("usage"):
                details = u.get("prompt_tokens_details") or {}
                prompt = u.get("prompt_tokens", 0)
                cached = details.get("cached_tokens") or u.get("prompt_cache_hit_tokens") or 0
                if cached > prompt:  # some proxies count cache reads outside prompt_tokens, Anthropic-style
                    prompt += cached
                usage = Usage(prompt, u.get("completion_tokens", 0), cached)
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                if piece := _text(delta.get("content")):
                    text.append(piece)
                    if on_text:
                        on_text(piece)
                if self.id == "gemini" and (sig := _thought_sig(delta)):
                    extra["thought_signature"] = sig
                for tc in delta.get("tool_calls") or []:
                    slot = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": "", "sig": ""})
                    fn = tc.get("function") or {}
                    slot["id"] = tc.get("id") or slot["id"]
                    slot["name"] += fn.get("name") or ""
                    args = fn.get("arguments") or ""
                    slot["args"] = json.dumps(args) if isinstance(args, dict) else slot["args"] + args
                    if self.id == "gemini" and (sig := _thought_sig(tc)):
                        slot["sig"] = sig
        tool_calls = [ToolCall(c["id"] or f"call_{i}", names.get(c["name"], c["name"]), parse_args(c["args"]),
                               extra={"thought_signature": c["sig"]} if c.get("sig") else {})
                      for i, c in sorted(calls.items())]
        return ChatResult("".join(text), tool_calls, priced(model, usage), model, extra=extra)

    async def embed(self, texts: list[str], *, model: str | None = None) -> list[list[float]]:
        model = model or self._embed_model
        if not model:
            raise NotImplementedError(f"{self.id} has no embeddings endpoint; use local embeddings")
        resp = await self._client.post(f"{self._url}/embeddings", headers=self._headers, json={"model": model, "input": texts})
        if resp.status_code >= 400:
            raise error(resp.status_code, resp.text)
        return [d["embedding"] for d in sorted(resp.json()["data"], key=lambda d: d["index"])]
