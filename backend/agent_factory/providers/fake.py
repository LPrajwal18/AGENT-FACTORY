"""Scripted provider for tests and offline demos: no network, no key."""

from __future__ import annotations

import hashlib
from typing import Callable

from ..interfaces import ChatResult, Message, ToolSpec, Usage


class FakeProvider:
    id = "fake"

    def __init__(self, script: list[ChatResult | Exception] | None = None):
        self.script = list(script or [])
        self.calls: list[list[Message]] = []

    async def chat(self, messages: list[Message], *, model: str, tools: list[ToolSpec] | None = None,
                   max_tokens: int = 4096, on_text: Callable[[str], None] | None = None) -> ChatResult:
        self.calls.append(list(messages))
        step = self.script.pop(0) if self.script else ChatResult("done")
        if isinstance(step, Exception):
            raise step
        if not step.usage.total:
            step.usage = Usage(sum(len(m.content) for m in messages) // 4, len(step.text) // 4 + 1)
        if on_text and step.text:
            on_text(step.text)
        step.model = model
        return step

    async def embed(self, texts: list[str], *, model: str | None = None) -> list[list[float]]:
        return [[b / 255 for b in hashlib.sha256(t.encode()).digest()[:16]] for t in texts]
