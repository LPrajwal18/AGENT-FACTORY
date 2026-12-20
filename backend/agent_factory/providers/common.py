"""Helpers shared by the vendor clients: errors, SSE parsing with retries, tool names, pricing."""

from __future__ import annotations

import asyncio
import json
import random
import re
from typing import Any, AsyncIterator, Awaitable, Callable

import httpx

from ..interfaces import ToolSpec, Usage

TIMEOUT = httpx.Timeout(connect=15, read=120, write=60, pool=30)  # read = max silence between streamed chunks
RETRYABLE = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}
ATTEMPTS = 5
OVERFLOW = re.compile(r"context[_ ]length|context window|maximum context|prompt is too long|too many tokens|"
                      r"input is too long|reduce the length|exceeds? the (model's )?(maximum|context)", re.I)


class ProviderError(Exception):
    """Vendor call failed. Never carries the API key. `retryable`/`overflow` let runtime react without importing us."""

    overflow = False

    def __init__(self, status: int, detail: str):
        super().__init__(f"provider error {status}: {detail[:300]}")
        self.status = status

    @property
    def retryable(self) -> bool:
        return self.status in RETRYABLE or self.status == 0


class ContextOverflow(ProviderError):
    """The prompt did not fit the model's context window; the caller should compact and retry."""

    overflow = True


def error(status: int, detail: str) -> ProviderError:
    return (ContextOverflow if status in (400, 413, 422) and OVERFLOW.search(detail) else ProviderError)(status, detail)


def wait_s(attempt: int, retry_after: str | None = None) -> float:
    """Retry-After when the vendor sends one (capped at 60s), else exponential backoff with jitter."""
    try:
        return min(60.0, float(retry_after)) if retry_after else min(30.0, 2 ** attempt) * random.uniform(0.5, 1.0)
    except ValueError:
        return min(30.0, 2 ** attempt)


async def sse(client: httpx.AsyncClient, url: str, headers: dict, body: dict, *, attempts: int = ATTEMPTS,
              sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> AsyncIterator[dict[str, Any]]:
    """POST and yield each `data:` JSON payload of a server-sent event stream.

    Rate limits (429), overload and 5xx answers, timeouts and dropped connections are retried with backoff as long
    as nothing has been yielded yet; after the first chunk a failure is raised (the agent loop retries the step).
    """
    for attempt in range(attempts):
        started, last = False, attempt == attempts - 1
        try:
            async with client.stream("POST", url, headers=headers, json=body) as resp:
                if resp.status_code >= 400:
                    err = error(resp.status_code, (await resp.aread()).decode(errors="replace"))
                    if err.retryable and not last:
                        await sleep(wait_s(attempt, resp.headers.get("retry-after")))
                        continue
                    raise err
                async for line in resp.aiter_lines():
                    if line.startswith("data:") and (data := line[5:].strip()) and data != "[DONE]":
                        try:
                            payload = json.loads(data)
                        except json.JSONDecodeError:  # a garbled keep-alive or proxy line; skip it
                            continue
                        started = True
                        yield payload
                return
        except (httpx.TimeoutException, httpx.TransportError) as e:
            if started or last:
                raise ProviderError(0, f"{type(e).__name__}: network error or timeout") from None
            await sleep(wait_s(attempt))


def safe_name(name: str) -> str:
    """Vendors allow only [a-zA-Z0-9_-]{1,64} in tool names; ours use dots."""
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:64]


def tool_names(tools: list[ToolSpec] | None) -> dict[str, str]:
    """Vendor-safe name -> our name."""
    return {safe_name(t.name): t.name for t in tools or []}


def _escape_raw_newlines(s: str) -> str:
    """JSON forbids raw newlines inside strings; models sometimes emit them in tool arguments."""
    out, in_str, esc = [], False, False
    for ch in s:
        if in_str:
            if esc:
                out.append(ch)
                esc = False
            elif ch == '\\':
                out.append(ch)
                esc = True
            elif ch == '"':
                out.append(ch)
                in_str = False
            elif ch == '\n':
                out.append('\\n')
            elif ch == '\r':
                out.append('\\r')
            elif ch == '\t':
                out.append('\\t')
            else:
                out.append(ch)
        else:
            if ch == '"':
                in_str = True
            out.append(ch)
    return ''.join(out)


def parse_args(raw: str) -> dict[str, Any]:
    """Tool-call arguments, repairing common slips (code fences, prose around the object, trailing commas).
    Unrepairable input comes back as {"_raw": raw}; the agent loop asks the model to call again."""
    candidates = [raw or "{}"]
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip())
    if (i := s.find("{")) >= 0 and (j := s.rfind("}")) > i:
        s = s[i:j + 1]
    candidates += [s, re.sub(r",\s*([}\]])", r"\1", s), _escape_raw_newlines(s)]
    for c in candidates:
        try:
            args = json.loads(c)
        except json.JSONDecodeError:
            continue
        if isinstance(args, dict):
            return args
    return {"_raw": raw}


# USD per 1M tokens: (input, cached input, output).
# shortcut: list prices copied by hand Dec 2026; update when vendors change prices or fetch them per model.
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-sonnet-4-5": (3, 0.3, 15), "claude-opus-4-1": (15, 1.5, 75), "claude-haiku-4-5": (1, 0.1, 5),
    "gpt-5": (1.25, 0.125, 10), "gpt-5-mini": (0.25, 0.025, 2), "o4-mini": (1.1, 0.275, 4.4),
    "gemini-2.5-pro": (1.25, 0.31, 10), "gemini-2.5-flash": (0.3, 0.075, 2.5),
    "gemini-helium": (1.5, 0.075, 7.5), "gemini-4-neon": (3, 0.15, 15), "gemini-4-carbon": (4, 0.2, 20),
    "gemini-3.8-flash": (0.75, 0.075, 3.75), "gemini-3.5-flash-lite": (0.3, 0.03, 2.5),
    "deepseek-chat": (0.28, 0.028, 0.42), "deepseek-reasoner": (0.28, 0.028, 0.42),
    "qwen3-max": (1.2, 0.24, 6), "qwen3-coder-plus": (1, 0.1, 5),
    # proxy aliases (e.g. api.proxion.in): estimated at the vendor's list price
    "ClaudeSonnet4.6": (3, 0.3, 15), "ClaudeOpus4.8": (15, 1.5, 75), "ClaudeHaiku4.5": (1, 0.1, 5),
    "anthropic/claude-sonnet-4.5": (3, 0.3, 15), "openai/gpt-5": (1.25, 0.125, 10),
    "qwen/qwen3-coder": (0.22, 0.22, 0.95), "deepseek/deepseek-r1": (0.4, 0.4, 2),
}


def priced(model: str, usage: Usage) -> Usage:
    p_in, p_cached, p_out = PRICES.get(model, (0, 0, 0))
    fresh = usage.input_tokens - usage.cached_tokens
    usage.cost_usd = (fresh * p_in + usage.cached_tokens * p_cached + usage.output_tokens * p_out) / 1e6
    return usage
