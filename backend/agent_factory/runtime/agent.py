"""The agent loop: plan, call tools, observe, finish. Retries model calls, then escalates via `run.end` error.

Every stream ends with exactly one `run.end` carrying data["output"] or data["error"]. Events with usage are
recorded on the budget here; storing events is the stream consumer's job (see trace.TraceStore).
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import AsyncIterator, Callable

from ..interfaces import (Agent, AgentSpec, BudgetDecision, BudgetGovernor, ChatResult, Message, MemoryStore,
                          Provider, RunContext, Tool, ToolCall, TraceEvent)

from .compress import compact_output, lingua

ROOT = Path(__file__).resolve().parents[3]
RULE_CHAR_CAP = 10_000  # per skill/rule file in the system prompt
CONTEXT_TARGET = 32_000  # used when no governor is attached
CONTEXT_HARD = 100_000
KEEP_TAIL = 4  # recent messages kept verbatim when compacting
CALL_TIMEOUT = 600  # seconds for one whole model call; providers also time out on 120s of stream silence
OVERFLOW_SHRINKS = 2  # compact-and-retry rounds after the vendor reports a context overflow
PLANNING = ("Work step by step. On your first turn, state a short numbered plan, then act. Use tools when they help. "
            "When done, reply with the final result and no tool calls.")


def now_ms() -> int:
    return int(time.time() * 1000)


def estimate(messages: list[Message]) -> int:
    # shortcut: ~4 chars per token; swap in the vendor tokenizer if ceilings get tight
    return sum(len(m.content) + sum(len(json.dumps(c.args)) for c in m.tool_calls) for m in messages) // 4


def fit(messages: list[Message], limit: int) -> list[Message]:
    """Last resort under the ceiling: halve the longest non-system message until it fits."""
    while estimate(messages) > limit:
        m = max(messages[1:], key=lambda m: len(m.content), default=None)
        if not m or len(m.content) < 200:
            break
        m.content = m.content[: len(m.content) // 2] + "\n…[truncated]"
    return messages


class LLMAgent:
    def __init__(self, spec: AgentSpec, provider: Provider, model: str, *, tools: dict[str, Tool] | None = None,
                 budget: BudgetGovernor | None = None, memory: MemoryStore | None = None, max_steps: int = 20,
                 retries: int = 2, backoff: float = 1.0, max_tokens: int = 4096,
                 on_delta: Callable[[str, str, str], None] | None = None):
        """on_delta(run_id, agent_id, text) gets streamed model text as it arrives (not stored in the trace)."""
        self.spec, self.provider, self.model = spec, provider, model
        self.tools, self.budget, self.memory = tools or {}, budget, memory
        self.max_steps, self.retries, self.backoff, self.max_tokens = max_steps, retries, backoff, max_tokens
        self.on_delta = on_delta

    def _ev(self, ctx: RunContext, type, t0: int | None = None, **kw) -> TraceEvent:
        ev = TraceEvent(ctx.run_id, type, self.spec.id, now_ms(), dur_ms=now_ms() - t0 if t0 else 0, **kw)
        if self.budget and (ev.usage or ev.data.get("saved")):
            self.budget.record(ev)
        return ev

    def _system(self) -> str:
        rules = []
        for rel in self.spec.rules:
            path = ROOT / rel
            if not path.is_file():
                continue
            body = path.read_text()
            if len(body) > RULE_CHAR_CAP:
                body = body[:RULE_CHAR_CAP] + "\n\n[skill truncated for context]"
            rules.append(body)
        return "\n\n".join([self.spec.system_prompt, PLANNING, *rules])

    async def run(self, task: str, ctx: RunContext) -> AsyncIterator[TraceEvent]:
        t0 = now_ms()
        yield self._ev(ctx, "run.start", name=self.spec.name, data={"task": task[:2000], "model": self.model})
        try:
            async for ev in self._loop(task, ctx, t0):
                yield ev
        except Exception as e:  # anything unexpected still ends the stream properly
            yield self._ev(ctx, "error", data={"error": str(e) or type(e).__name__, "escalate": True})
            yield self._ev(ctx, "run.end", t0, data={"error": str(e) or type(e).__name__})

    async def _loop(self, task: str, ctx: RunContext, t0: int) -> AsyncIterator[TraceEvent]:
        if self.memory:
            try:
                hits = await self.memory.recall(task, agent_id=self.spec.id, k=5)
            except Exception as e:  # memory is an aid; an offline embedder must not fail the run
                hits = []
                yield self._ev(ctx, "memory.recall", data={"hits": [], "error": f"{type(e).__name__}: {e}"})
            if hits:  # retrieval instead of stuffing whole documents
                task += "\n\nRelevant memory:\n" + "\n".join(f"- {h.text} ({h.source})" for h in hits)
                yield self._ev(ctx, "memory.recall", data={"hits": [{"source": h.source, "score": h.score} for h in hits]})
        msgs = [Message("system", self._system()), Message("user", task)]
        specs = [t.spec for t in self.tools.values()] or None
        downshifted = False
        for step in range(self.max_steps):
            d = self._check(ctx, msgs)
            if not d.allowed:
                yield self._ev(ctx, "error", data={"error": d.reason, "escalate": True, "budget": True})
                yield self._ev(ctx, "run.end", t0, data={"error": f"budget: {d.reason}"})
                return
            if d.downshift and not downshifted:
                downshifted = True
                yield self._ev(ctx, "budget.downshift", data={"max_context": d.max_context})
            limit = min(d.max_context, CONTEXT_HARD)
            if estimate(msgs) > limit:
                msgs, ev = await self._shrink(ctx, msgs, limit, "context target")
                yield ev

            res, attempt, shrinks = None, 0, 0
            on_text = (lambda t: self.on_delta(ctx.run_id, self.spec.id, t)) if self.on_delta else None
            while res is None:
                tc = now_ms()
                try:
                    res = await asyncio.wait_for(self.provider.chat(
                        msgs, model=self.model, tools=specs, max_tokens=self.max_tokens, on_text=on_text), CALL_TIMEOUT)
                except Exception as e:
                    err = str(e) or type(e).__name__
                    if getattr(e, "overflow", False) and shrinks < OVERFLOW_SHRINKS:  # vendor's window < our estimate
                        shrinks += 1
                        limit = max(2_000, min(limit, estimate(msgs)) // 2)
                        msgs, ev = await self._shrink(ctx, msgs, limit, "context overflow")
                        yield ev
                        continue
                    if attempt >= self.retries or not getattr(e, "retryable", True):  # e.g. 401: retrying won't help
                        yield self._ev(ctx, "error", data={"error": err, "escalate": True})
                        yield self._ev(ctx, "run.end", t0, data={"error": err})
                        return
                    attempt += 1
                    yield self._ev(ctx, "retry", data={"attempt": attempt, "error": err})
                    await asyncio.sleep(self.backoff * 2 ** (attempt - 1))
            yield self._ev(ctx, "llm", tc, name=f"step {step + 1}", usage=res.usage,
                           data={"model": res.model, "text": res.text, "tool_calls": [asdict(c) for c in res.tool_calls]})
            if step == 0 and res.text and res.tool_calls:
                yield self._ev(ctx, "plan", data={"text": res.text})
            if not res.tool_calls:
                yield self._ev(ctx, "run.end", t0, data={"output": res.text, "steps": step + 1})
                return
            msgs.append(Message("assistant", res.text, tool_calls=res.tool_calls, extra=res.extra))
            for call in res.tool_calls:
                out = None
                async for ev in self._tool(call, ctx):
                    out = ev.data["output"] if ev.type == "tool" else out
                    yield ev
                msgs.append(Message("tool", out, name=call.name, tool_call_id=call.id))
        yield self._ev(ctx, "error", data={"error": "max steps reached", "escalate": True})
        yield self._ev(ctx, "run.end", t0, data={"error": f"no final answer after {self.max_steps} steps"})

    async def _tool(self, call: ToolCall, ctx: RunContext) -> AsyncIterator[TraceEvent]:
        """Permission ladder: level 4 never runs, level 3 needs the owner's approval. Errors go back to the model."""
        tool, t0, out = self.tools.get(call.name), now_ms(), None
        if not tool:
            out = f"error: unknown tool {call.name}; available: {', '.join(self.tools) or 'none'}"
        elif set(call.args) == {"_raw"}:  # arguments the provider could not parse or repair
            out = (f"error: the arguments for {call.name} were not valid JSON: {str(call.args['_raw'])[:300]!r}. "
                   "Call it again with one JSON object that matches its parameters.")
        elif tool.spec.level >= 4:
            out = f"error: {call.name} is never allowed"
        elif tool.spec.level == 3:
            yield self._ev(ctx, "approval.request", name=call.name, data={"args": call.args})
            ok = bool(ctx.approve) and bool(await ctx.approve(call.name, call.args))
            yield self._ev(ctx, "approval.result", name=call.name, data={"approved": ok})
            out = None if ok else f"error: the owner did not approve {call.name}"
        if out is None:
            try:
                out = str(await tool.run(call.args, ctx))
            except Exception as e:
                out = f"error: {e or type(e).__name__}"
        out, saved = await lingua(out)
        out, more = compact_output(out)
        yield self._ev(ctx, "tool", t0, name=call.name, data={"args": call.args, "output": out, "saved": saved | more,
                                                              "level": tool.spec.level if tool else None})

    def _check(self, ctx: RunContext, msgs: list[Message]) -> BudgetDecision:
        if not self.budget:
            return BudgetDecision(True, CONTEXT_TARGET)
        return self.budget.check(run_id=ctx.run_id, agent_id=self.spec.id, est_tokens=estimate(msgs) + self.max_tokens)

    async def _shrink(self, ctx: RunContext, msgs: list[Message], limit: int, reason: str):
        before, tc = estimate(msgs), now_ms()
        msgs, usage = await self._compact(msgs, limit)
        after = estimate(msgs)
        return msgs, self._ev(ctx, "compact", tc, usage=usage, data={
            "before": before, "after": after, "reason": reason,
            "saved": {"compaction": max(0, before - after - (usage.output_tokens if usage else 0))}})

    async def _compact(self, msgs: list[Message], limit: int):
        """Rolling summarization: fold everything between the task and the recent tail into the task message."""
        cut = max(2, len(msgs) - KEEP_TAIL)
        while cut > 2 and msgs[cut].role == "tool":  # keep tool results next to the call that requested them
            cut -= 1
        middle, usage = msgs[2:cut], None
        if middle:
            transcript = "\n".join(f"[{m.role}{':' + m.name if m.name else ''}] {m.content[:4000]}"
                                   + "".join(f" <call {c.name} {json.dumps(c.args)[:500]}>" for c in m.tool_calls)
                                   for m in middle)
            res: ChatResult = await self.provider.chat(
                [Message("system", "Summarize this agent work log for the agent itself. Keep facts, numbers, file paths, "
                                   "decisions, open questions and what remains to do. Be terse; bullet points."),
                 Message("user", transcript)], model=self.model, max_tokens=1500)
            usage = res.usage
            task = Message("user", msgs[1].content + "\n\nProgress so far (summary):\n" + res.text)
            msgs = [msgs[0], task, *msgs[cut:]]
        return fit(msgs, limit), usage


def hirer(provider: Provider, model: str, *, tools: list[Tool] = (), budget: BudgetGovernor | None = None,
          memory: MemoryStore | None = None, **kw) -> Callable[[AgentSpec], Agent]:
    """The `hire(AgentSpec) -> Agent` callable the Manager is given. Each agent sees only its own tools."""
    registry = {t.spec.name: t for t in tools}
    return lambda spec: LLMAgent(spec, provider, model, tools={n: registry[n] for n in spec.tools if n in registry},
                                 budget=budget, memory=memory, **kw)
