"""Runs a blueprint: hire (charged to the brief budget), parallel waves, merge, critic/debate, eval-based re-staffing.

Failure ladder per agent: retry, then the Manager re-plans the failed sub-task, then the run fails and the owner is
emailed through `notify`.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import AsyncIterator, Awaitable, Callable

from agent_factory.interfaces import (Agent, AgentSpec, BudgetGovernor, ChatResult, Message, Provider, RunContext,
                                      TraceEvent, Usage)

from .blueprint import DEFAULT_BUDGET, Blueprint, _list, hire_spec, parse_json, plan

Hire = Callable[[AgentSpec], Agent]  # runtime: AgentSpec -> runnable Agent
Scorer = Callable[[str, str, list[str]], Awaitable[tuple[float, Usage]]]  # (task, output, criteria) -> (0..1, usage)
Notify = Callable[[str, str], Awaitable[None]]  # (subject, body) -> email the owner
DOWNSHIFT_PARALLEL = 2  # max agents per wave while the governor says spend is ahead of plan


class BudgetExceeded(Exception):
    pass


class AgentFailed(Exception):
    def __init__(self, spec: AgentSpec, err: str):
        super().__init__(f"{spec.name} ({spec.role}) failed: {err}")
        self.spec, self.err = spec, err


class Manager:
    def __init__(self, provider: Provider, model: str, hire: Hire, *, budget: BudgetGovernor | None = None,
                 notify: Notify | None = None, scorer: Scorer | None = None, approve=None,
                 workspace: str = ".local/runs", cap: int = DEFAULT_BUDGET, retries: int = 1,
                 fire_below: float = 0.5, critic_rounds: int = 2):
        self.provider, self.model, self.hire_fn = provider, model, hire
        self.budget, self.notify, self.scorer, self.approve = budget, notify, scorer, approve
        self.workspace, self.cap, self.retries = workspace, cap, retries
        self.fire_below, self.critic_rounds = fire_below, critic_rounds

    async def plan(self, brief: str) -> Blueprint:
        return (await plan(brief, self.provider, self.model, cap=self.cap))[0]

    async def run(self, brief: str, blueprint: Blueprint | None = None, *,
                  staff: Callable[[Blueprint], Blueprint] | None = None) -> AsyncIterator[TraceEvent]:
        """Stream every TraceEvent of the run; the last one is `run.end` with data["output"].
        `staff` rewrites the (planned) blueprint before anyone is hired, e.g. to seat roster employees."""
        q: asyncio.Queue[TraceEvent | None] = asyncio.Queue()
        task = asyncio.create_task(_Run(self, uuid.uuid4().hex[:12], q.put_nowait).go(brief, blueprint, staff))
        task.add_done_callback(lambda _: q.put_nowait(None))
        try:
            while (ev := await q.get()) is not None:
                yield ev
            task.result()
        finally:
            task.cancel()


class _Run:
    def __init__(self, m: Manager, run_id: str, put: Callable[[TraceEvent], None]):
        self.m, self.run_id, self.put = m, run_id, put
        self.budget = self.spent = self.reserved = 0  # brief budget, manager's own tokens, hired agents' slices
        self.downshift = False
        self.slices: dict[str, int] = {}
        self.workspace = Path(m.workspace) / run_id

    @property
    def remaining(self) -> int:
        return self.budget - self.spent - self.reserved

    def check(self, agent_id: str, est_tokens: int) -> bool:
        if not self.m.budget:
            return True
        d = self.m.budget.check(run_id=self.run_id, agent_id=agent_id, est_tokens=est_tokens)
        if d.downshift and not self.downshift:
            self.emit("budget.downshift", name="governor", data={"reason": d.reason})
        self.downshift = self.downshift or d.downshift
        return d.allowed

    def emit(self, type, agent_id: str = "manager", **kw) -> None:
        ev = TraceEvent(self.run_id, type, agent_id, int(time.time() * 1000), **kw)
        if self.m.budget and ev.usage:
            self.m.budget.record(ev)  # agents' events are recorded by the runtime that emits them
        self.put(ev)

    def charge(self, res: ChatResult, name: str, t0: int) -> None:
        self.spent += res.usage.total
        self.emit("llm", name=name, dur_ms=int(time.time() * 1000) - t0, usage=res.usage)

    async def chat(self, name: str, system: str, user: str, max_tokens: int = 2000) -> str:
        if not self.check("manager", (len(system) + len(user)) // 4 + max_tokens):
            raise BudgetExceeded(f"budget refused manager call {name}")
        t0 = int(time.time() * 1000)
        res = await self.m.provider.chat([Message("system", system), Message("user", user)], model=self.m.model,
                                         max_tokens=max_tokens)
        self.charge(res, name, t0)
        return res.text

    async def replan(self, brief: str, feedback: str = "") -> Blueprint:
        t0 = int(time.time() * 1000)
        bp, res = await plan(brief, self.m.provider, self.m.model, cap=self.m.cap, feedback=feedback)
        self.charge(res, "replan" if feedback else "plan", t0)
        return bp

    async def go(self, brief: str, bp: Blueprint | None, staff=None) -> None:
        self.emit("run.start", data={"brief": brief})
        try:
            bp = bp or await self.replan(brief)
            bp = staff(bp) if staff else bp
            self.budget = bp.budget
            self.slices = {a.id: a.token_slice for a in bp.agents if a.token_slice}
            self.open_brief()
            self.emit("plan", data={"blueprint": bp.to_dict()})
            self.workspace.mkdir(parents=True, exist_ok=True)
            out = await self.execute(bp)
            self.emit("run.end", data={"output": out, "budget_left": self.remaining, "version": bp.version})
        except Exception as e:  # last rung of the failure ladder: tell the owner
            self.emit("error", data={"error": str(e)})
            if self.m.notify:
                await self.m.notify(f"Agent Factory run failed: {brief[:60]}",
                                    f"Run {self.run_id} failed after retries and a re-plan.\n\nBrief: {brief}\n\n{e}")
            self.emit("run.end", data={"output": "", "error": str(e)})

    def hire(self, spec: AgentSpec) -> Agent | None:
        """Reserve the agent's token slice from the brief budget; refuse when it does not fit."""
        if spec.token_slice > self.remaining:
            self.emit("budget.downshift", spec.id, name="hire.refused",
                      data={"role": spec.role, "slice": spec.token_slice, "remaining": self.remaining})
            return None
        self.reserved += spec.token_slice
        if spec.token_slice and spec.id not in self.slices:  # re-hires and re-plan sub-teams join the brief
            self.slices[spec.id] = spec.token_slice
            self.open_brief()
        self.emit("plan", spec.id, name="hire", data={"role": spec.role, "name": spec.name, "slice": spec.token_slice})
        return self.m.hire_fn(spec)

    def open_brief(self) -> None:
        """Re-opening keeps the brief's spend (it lives in the governor's usage table) and replaces the slices."""
        if self.m.budget:
            self.m.budget.open_brief(self.run_id, tokens=self.budget, slices=dict(self.slices))

    async def score(self, aid: str, task: str, out: str, criteria: list[str]) -> float:
        """Scorer tokens are charged to the brief like any other manager call."""
        t0 = int(time.time() * 1000)
        try:
            s, usage = await self.m.scorer(task, out, criteria)
        except Exception as e:  # a broken scorer fails this case, not the finished run
            self.emit("llm", name="score", data={"agent": aid, "error": str(e) or type(e).__name__})
            return 0.0
        self.spent += usage.total
        self.emit("llm", name="score", dur_ms=int(time.time() * 1000) - t0, usage=usage, data={"agent": aid})
        return s

    async def execute(self, bp: Blueprint, depth: int = 0) -> str:
        critic = next((a for a in bp.agents if a.role == "critic"), None)
        reviewer = self.hire(critic) if critic else None  # reserved first: an overrunning team can't crowd out review
        hired = {a.id: ag for a in bp.agents if a.role != "critic" and (ag := self.hire(a))}
        if not hired:
            raise BudgetExceeded("no agent fits the remaining brief budget")
        edges = [(f, t) for f, t in bp.edges if f in hired and t in hired]
        outputs: dict[str, str] = {}
        while pending := [i for i in hired if i not in outputs]:
            wave = [i for i in pending if all(f in outputs for f, t in edges if t == i)] or pending  # cycle: run rest
            self.check("manager", 0)
            wave = wave[:DOWNSHIFT_PARALLEL] if self.downshift else wave
            self.emit("parallel.start", data={"agents": wave})
            tasks = [asyncio.ensure_future(self.attempt(hired[i], self.task_for(bp, i, outputs, edges), depth))
                     for i in wave]
            try:
                done = await asyncio.gather(*tasks)
            except BaseException:
                for t in tasks:  # one teammate failed for good: stop the rest instead of orphaning them
                    t.cancel()
                raise
            outputs.update(zip(wave, done))
        if self.m.scorer:
            outputs = dict(zip(outputs, await asyncio.gather(
                *(self.restaff(bp, hired[i].spec, o, depth) for i, o in outputs.items()))))
        merged = await self.merge(bp, hired, outputs)
        return await self.review(bp, critic, merged, reviewer) if reviewer else merged

    @staticmethod
    def task_for(bp: Blueprint, aid: str, outputs: dict[str, str], edges) -> str:
        ups = [outputs[f] for f, t in edges if t == aid and f in outputs]  # a cycle runs before its inputs exist
        return (bp.tasks.get(aid, bp.brief) + (f"\n\nOverall brief: {bp.brief}" if bp.tasks.get(aid) != bp.brief else "")
                + ("\n\nInput from teammates:\n" + "\n---\n".join(ups) if ups else ""))

    async def work(self, agent: Agent, task: str) -> str:
        err = ""
        for attempt in range(self.m.retries + 1):
            if attempt:
                self.emit("retry", agent.spec.id, data={"attempt": attempt, "error": err})
            try:
                return await self.drive(agent, task)
            except BudgetExceeded:
                raise
            except Exception as e:
                err = str(e) or type(e).__name__
        raise AgentFailed(agent.spec, err)

    async def drive(self, agent: Agent, task: str) -> str:
        ctx = RunContext(self.run_id, agent.spec.id, str(self.workspace), approve=self.m.approve)
        out = None
        async for ev in agent.run(task, ctx):
            self.put(ev)
            if ev.type == "run.end":
                if ev.data.get("error"):
                    raise RuntimeError(ev.data["error"])
                out = ev.data.get("output", "")
        if out is None:
            raise RuntimeError("agent stopped without run.end")
        return str(out)

    async def attempt(self, agent: Agent, task: str, depth: int) -> str:
        try:
            return await self.work(agent, task)
        except AgentFailed as e:
            if depth >= 1:
                raise
            self.emit("plan", agent.spec.id, name="replan", data={"error": e.err})
            sub = await self.replan(task, feedback=str(e))
            for a in sub.agents:  # sub-team shares this run's budget, not a fresh brief cap
                a.id, a.token_slice = f"{agent.spec.id}.{a.id}", min(a.token_slice, agent.spec.token_slice)
            sub.tasks = {f"{agent.spec.id}.{k}": v for k, v in sub.tasks.items()}
            sub.edges = [[f"{agent.spec.id}.{f}", f"{agent.spec.id}.{t}"] for f, t in sub.edges]
            return await self.execute(sub, depth + 1)

    async def restaff(self, bp: Blueprint, spec: AgentSpec, out: str, depth: int) -> str:
        """Fire an agent whose output scores below the bar and hire one replacement (charged again)."""
        task = bp.tasks.get(spec.id, bp.brief)
        score = await self.score(spec.id, task, out, bp.success_criteria)
        self.emit("plan", spec.id, name="score", data={"score": score})
        if score >= self.m.fire_below:
            return out
        self.emit("plan", spec.id, name="fire", data={"score": score})
        new = hire_spec(spec.role, spec.name, 0, f"A previous {spec.role} agent scored {score:.2f}/1 on this task. "
                        "Meet every success criterion: " + "; ".join(bp.success_criteria),
                        min(spec.token_slice, self.remaining))  # what is left after the critic's reserved slice
        new.id = spec.id + "r"
        agent = self.hire(new) if new.token_slice > 0 else None
        if not agent:
            return out
        try:
            out2 = await self.attempt(agent, task, depth)
        except AgentFailed:
            return out
        score2 = await self.score(new.id, task, out2, bp.success_criteria)
        self.emit("plan", new.id, name="score", data={"score": score2})
        return out2 if score2 > score else out

    async def merge(self, bp: Blueprint, hired: dict[str, Agent], outputs: dict[str, str]) -> str:
        if len(outputs) == 1:
            return next(iter(outputs.values()))
        parts = "\n\n".join(f"## {hired[i].spec.name} ({hired[i].spec.role})\n{o}" for i, o in outputs.items())
        merged = await self.chat("merge", "Merge your team's results into one deliverable for the brief. Keep every "
                                 "concrete artifact (code, links, numbers, files); remove duplication.",
                                 f"Brief: {bp.brief}\n\n{parts}")
        self.emit("parallel.merge", data={"agents": list(outputs)})
        return merged

    async def review(self, bp: Blueprint, spec: AgentSpec, result: str, critic: Agent) -> str:
        criteria = "\n".join(f"- {c}" for c in bp.success_criteria)
        for rnd in range(self.m.critic_rounds):
            if rnd and (self.downshift or self.remaining < self.budget // 10):
                self.emit("budget.downshift", name="critic.skipped", data={"remaining": self.remaining})
                break
            try:
                reply = await self.work(critic, f"Brief: {bp.brief}\nSuccess criteria:\n{criteria}\n\nResult:\n{result}")
            except AgentFailed as e:
                self.emit("critic", spec.id, data={"round": rnd, "error": e.err})
                break
            verdict = parse_json(reply)
            verdict = verdict if isinstance(verdict, dict) else {"approve": True, "issues": []}
            issues = [str(i) for i in _list(verdict.get("issues")) if i]
            self.emit("critic", spec.id, data={"round": rnd, **verdict, "issues": issues})
            if verdict.get("approve") or not issues:
                break
            result = await self.chat("debate", "Revise the result to fix every reviewer issue. If an issue is wrong, "
                                     "keep that part and say why in one line at the end.",
                                     f"Brief: {bp.brief}\nSuccess criteria:\n{criteria}\n\nResult:\n{result}\n\n"
                                     "Issues:\n" + "\n".join(f"- {i}" for i in issues))
            self.emit("debate", data={"round": rnd, "issues": issues})
        return result
