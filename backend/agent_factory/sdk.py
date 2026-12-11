"""Developer SDK: define agents, teams and tools in Python; they run through the same Manager, runtime and budget.

    from agent_factory import Agent, Team, tool

    @tool
    def word_count(text: str) -> int:
        "Count the words in a text."
        return len(text.split())

    scout = Agent("research", "Scout", task="Find 5 sources on LanceDB", tools=["web_search", word_count])
    writer = Agent("coding", "Writer", task="Turn the sources into README.md", after=["Scout"])
    result = Team("LanceDB notes", [scout, writer], criteria=["Every claim links a source"]).run_sync()
    print(result.output)

Provider and model come from Settings unless passed. Level-3 tools (sends, external writes) are denied unless
`approve=` is given. Spend lands in the factory's budget like any other brief.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import typing
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable

from .budget.governor import Governor
from .interfaces import MemoryStore, Provider, Tool, TraceEvent
from .manager import ROLES, Blueprint, Manager, build
from .manager.blueprint import DEFAULT_BUDGET
from .runtime import hirer
from .tools import default_registry
from .tools.base import LOCAL_DIR, READ
from .tools.base import tool as _registry_tool

JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}


def tool(fn: Callable | None = None, *, name: str = "", level: int = READ, description: str = ""):
    """Turn a function into an agent tool. Type hints become the JSON schema, the docstring the description.

    The function may be async and may take `ctx` (the RunContext). `level` follows the permission ladder:
    0 read, 1 sandbox write, 2 network, 3 external write (needs approval).
    """

    def wrap(f: Callable) -> Tool:
        sig, hints = inspect.signature(f), typing.get_type_hints(f)
        names = [p for p in sig.parameters if p != "ctx"]
        params = {p: {"type": JSON_TYPES.get(typing.get_origin(hints.get(p)) or hints.get(p), "string")} for p in names}
        required = [p for p in names if sig.parameters[p].default is inspect.Parameter.empty]

        async def run(args: dict, ctx) -> str:
            out = f(**{k: v for k, v in args.items() if k in names}, **({"ctx": ctx} if "ctx" in sig.parameters else {}))
            out = await out if inspect.isawaitable(out) else out
            return out if isinstance(out, str) else json.dumps(out, default=str)

        return _registry_tool(name or f.__name__, description or inspect.getdoc(f) or f.__name__, params, level,
                              required)(run)

    return wrap(fn) if fn else wrap


@dataclass
class Result:
    output: str
    error: str = ""
    run_id: str = ""
    tokens: int = 0
    events: list[TraceEvent] = field(default_factory=list)


@dataclass
class Agent:
    """One team member from the role library. `prompt`/`tools` replace the role defaults; `after` names teammates
    whose output this agent receives. Tools are registry names (e.g. "web_search") or `@tool` functions."""

    role: str
    name: str = ""
    task: str = ""
    prompt: str = ""
    tools: list[str | Tool] | None = None
    after: list[str] = field(default_factory=list)

    def __post_init__(self):
        if self.role not in ROLES or self.role == "critic":
            raise ValueError(f"unknown role {self.role!r}; pick one of {sorted(r for r in ROLES if r != 'critic')}")
        self.name = self.name or self.role.title()

    def team(self) -> Team:
        return Team(self.name, [self], critic=False)

    def stream(self, brief: str = "", **kw) -> AsyncIterator[TraceEvent]:
        return self.team().stream(brief or self.task, **kw)

    async def run(self, brief: str = "", **kw) -> Result:
        return await self.team().run(brief or self.task, **kw)

    def run_sync(self, brief: str = "", **kw) -> Result:
        return asyncio.run(self.run(brief, **kw))


class Team:
    def __init__(self, name: str, agents: list[Agent], *, criteria: list[str] | tuple[str, ...] = (),
                 triggers: list[dict] | tuple = (), budget: int = DEFAULT_BUDGET, critic: bool = True):
        if not agents:
            raise ValueError("a team needs at least one agent")
        self.name, self.agents, self.criteria, self.triggers = name, agents, list(criteria), list(triggers)
        self.budget, self.critic = budget, critic

    def custom_tools(self) -> list[Tool]:
        return [t for a in self.agents for t in a.tools or [] if not isinstance(t, str)]

    def blueprint(self) -> Blueprint:
        bp = build(self.name, {"team": [{"role": a.role, "name": a.name, "task": a.task or self.name, "after": a.after}
                                        for a in self.agents],
                               "success_criteria": self.criteria, "triggers": self.triggers, "budget": self.budget},
                   cap=self.budget)
        for spec, a in zip(bp.agents, self.agents):  # build keeps team order and appends the critic last
            spec.system_prompt = a.prompt or spec.system_prompt
            if a.tools is not None:
                spec.tools = [t if isinstance(t, str) else t.spec.name for t in a.tools]
        if not self.critic:
            bp.agents = [s for s in bp.agents if s.role != "critic"]
        return bp

    def manager(self, *, provider: Provider | None = None, model: str = "", budget: Governor | None = None,
                memory: MemoryStore | None = None, approve=None, workspace: str = "", **kw) -> Manager:
        """The same Manager/runtime/budget stack the factory uses, with this team's custom tools registered."""
        if provider is None:
            from .providers import from_settings
            provider, model = from_settings()
        registry = default_registry(memory)
        for t in self.custom_tools():
            registry.add(t)
        gov = budget or Governor(LOCAL_DIR / "factory.db")
        hire = hirer(provider, model, tools=list(registry.tools.values()), budget=gov, memory=memory)
        return Manager(provider, model, hire, budget=gov, approve=approve,
                       workspace=workspace or str(LOCAL_DIR / "runs"), cap=self.budget, **kw)

    def stream(self, brief: str = "", **kw) -> AsyncIterator[TraceEvent]:
        return self.manager(**kw).run(brief or self.name, self.blueprint())

    async def run(self, brief: str = "", *, on_event: Callable[[TraceEvent], None] | None = None, **kw) -> Result:
        events = []
        async for ev in self.stream(brief, **kw):
            events.append(ev)
            if on_event:
                on_event(ev)
        end = events[-1].data if events and events[-1].type == "run.end" else {"error": "run did not finish"}
        tokens = sum(e.usage.total for e in events if e.usage)
        return Result(str(end.get("output", "")), str(end.get("error", "")), events[0].run_id if events else "",
                      tokens, events)

    def run_sync(self, brief: str = "", **kw) -> Result:
        return asyncio.run(self.run(brief, **kw))
