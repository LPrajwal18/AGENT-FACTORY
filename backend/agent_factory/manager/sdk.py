"""Python SDK: define agents and teams in code, run them through the Manager.

    from agent_factory.manager import Manager, Team, agent

    team = Team("Weekly competitor digest", [
        agent("research", "Scout", task="Find this week's competitor launches with links"),
        agent("coding", "Builder", task="Render the findings as a static HTML page", after=["Scout"]),
    ], criteria=["Every claim has a working link"])
    async for event in team.run(Manager(provider, "claude-sonnet-4", hire=runtime_hire)):
        print(event.type, event.name)
"""

from __future__ import annotations

from typing import Any, AsyncIterator

from agent_factory.interfaces import TraceEvent

from .blueprint import DEFAULT_BUDGET, Blueprint, build
from .roles import ROLES


def agent(role: str, name: str = "", *, task: str = "", prompt: str = "", tools: list[str] | None = None,
          after: list[str] | tuple[str, ...] = ()) -> dict[str, Any]:
    """One team member. `prompt`/`tools` replace the role library defaults; `after` names upstream teammates."""
    if role not in ROLES or role == "critic":
        raise ValueError(f"unknown role {role!r}; pick one of {sorted(r for r in ROLES if r != 'critic')}")
    return {"role": role, "name": name or role.title(), "task": task, "prompt": prompt, "tools": tools,
            "after": list(after)}


class Team:
    def __init__(self, name: str, agents: list[dict[str, Any]], *, criteria: list[str] | tuple[str, ...] = (),
                 triggers: list[dict[str, Any]] | tuple = (), budget: int = DEFAULT_BUDGET):
        if not agents:
            raise ValueError("a team needs at least one agent")
        self.name, self.agents, self.criteria, self.triggers, self.budget = name, agents, criteria, triggers, budget

    def blueprint(self) -> Blueprint:
        bp = build(self.name, {"team": self.agents, "success_criteria": list(self.criteria),
                               "triggers": list(self.triggers), "budget": self.budget}, cap=self.budget)
        for spec, a in zip(bp.agents, self.agents):  # build keeps team order and appends the critic last
            spec.system_prompt = a["prompt"] or spec.system_prompt
            spec.tools = list(a["tools"]) if a["tools"] is not None else spec.tools
        return bp

    def run(self, manager, brief: str = "") -> AsyncIterator[TraceEvent]:
        return manager.run(brief or self.name, self.blueprint())
