"""Brief → blueprint: roles, tasks, tools, permissions, memory, triggers, success criteria, budget."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from agent_factory.interfaces import AgentSpec, ChatResult, Message, Provider

from .roles import (PONYTAIL, ROLE_SKILLS, ROLES, ensure_coding_team, role_of, roles_for,
                    skill_paths)

DEFAULT_BUDGET = 5_000_000  # per-brief cap from the budget decisions
MIN_SLICE = 30_000  # floor per agent: real team runs used 10-30k tokens each, LLM estimates can be far lower
TRIGGERS = {"chat", "schedule", "webhook", "email"}
MAX_TEAM = 8  # each hire is charged to the brief; more agents than this only thins every slice

PLAN_PROMPT = """You are the Manager of an AI agent company. Turn the owner's brief into a team blueprint.
Available roles: {roles}.
Reply with JSON only:
{{"team": [{{"role": "<role>", "name": "<short name>", "task": "<what this agent must deliver>", "after": ["<name>"]}}],
 "triggers": [{{"type": "chat|schedule|webhook|email", "cron": "<5-field cron, schedule only>"}}],
 "success_criteria": ["<checkable criterion>"],
 "memory": {{"long_term": true, "shared": true}},
 "budget": <estimated total tokens, at most {cap}>}}
Hire as few agents as the job needs; each hire costs budget. Do not hire a critic, one is added automatically.
For code, Python, pytest, scripts, parsers or implementations you MUST hire coding (usually with qa). Never staff research alone for a code deliverable."""


@dataclass
class Blueprint:
    brief: str
    agents: list[AgentSpec]
    tasks: dict[str, str]  # agent id -> its sub-task
    edges: list[list[str]] = field(default_factory=list)  # [from_id, to_id]: to waits for from's output
    triggers: list[dict[str, Any]] = field(default_factory=lambda: [{"type": "chat"}])
    success_criteria: list[str] = field(default_factory=list)
    permissions: dict[str, int] = field(default_factory=dict)  # agent id -> max tool level
    memory: dict[str, bool] = field(default_factory=lambda: {"long_term": True, "shared": True})
    budget: int = DEFAULT_BUDGET
    version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Blueprint:
        """Rebuild from JSON (fleet / hillclimb). Aliases like coder→coding; unknown roles are dropped."""
        agents = []
        for a in d.get("agents") or []:
            if not isinstance(a, dict):
                continue
            role = role_of(a.get("role"))
            if not role or role not in ROLES:
                continue
            tools = a.get("tools") if isinstance(a.get("tools"), list) and a.get("tools") else list(ROLES[role][1])
            prompt = a.get("system_prompt") or ROLES[role][0]
            rules = list(a.get("rules") or [])
            if role == "coding" and PONYTAIL not in rules:
                rules = [PONYTAIL, *skill_paths(role), *rules]
            elif not rules:
                rules = skill_paths(role)
            agents.append(AgentSpec(
                id=str(a.get("id") or f"{role}-{len(agents)}"),
                name=str(a.get("name") or role.title()),
                role=role,
                system_prompt=str(prompt),
                tools=list(tools),
                rules=rules,
                token_slice=int(a.get("token_slice") or 0),
            ))
        if not agents:
            raise ValueError("blueprint has no known agent roles")
        keep = {a.id for a in agents}
        return cls(
            brief=str(d.get("brief") or ""),
            agents=agents,
            tasks={k: v for k, v in (d.get("tasks") or {}).items() if k in keep},
            edges=[[f, t] for f, t in (d.get("edges") or []) if f in keep and t in keep],
            triggers=list(d.get("triggers") or [{"type": "chat"}]),
            success_criteria=list(d.get("success_criteria") or []),
            permissions={k: int(v) for k, v in (d.get("permissions") or {}).items() if k in keep},
            memory=d.get("memory") if isinstance(d.get("memory"), dict) else {"long_term": True, "shared": True},
            budget=int(d.get("budget") or DEFAULT_BUDGET),
            version=int(d.get("version") or 1),
        )


def parse_json(text: str) -> Any:
    """Largest JSON object/array in an LLM reply (tolerates ``` fences, prose and stray brackets); None if absent."""
    best, size, dec = None, 0, json.JSONDecoder()
    for m in re.finditer(r"[\[{]", text):
        try:
            v, end = dec.raw_decode(text, m.start())
        except json.JSONDecodeError:
            continue
        if end - m.start() > size:
            best, size = v, end - m.start()
    return best



def manager_skill_text(limit: int = 12000) -> str:
    """CEO/Manager planning skills from skills.sh (capped so the plan call stays small)."""
    chunks = []
    size = 0
    for rel in ROLE_SKILLS.get("manager", []):
        path = Path(__file__).resolve().parents[3] / rel
        if not path.is_file():
            continue
        body = path.read_text()
        if size + len(body) > limit:
            body = body[: max(0, limit - size)] + "\n\n[skill truncated]"
        chunks.append(body)
        size += len(body)
        if size >= limit:
            break
    return "\n\n".join(chunks)


def hire_spec(role: str, name: str, idx: int, prompt_extra: str = "", token_slice: int = 0) -> AgentSpec:
    prompt, tools, _ = ROLES[role]
    return AgentSpec(id=f"{role}-{idx}", name=name or role.title(), role=role,
                     system_prompt=prompt + (f"\n{prompt_extra}" if prompt_extra else ""), tools=list(tools),
                     rules=([PONYTAIL] if role == "coding" else []) + skill_paths(role), token_slice=token_slice)


def build(brief: str, raw: Any, cap: int = DEFAULT_BUDGET) -> Blueprint:
    """Validate a planner reply into a Blueprint; unknown roles are dropped, empty plans fall back to keywords."""
    raw = raw if isinstance(raw, dict) else {}
    team = [{**t, "role": r} for t in _list(raw.get("team"))
            if isinstance(t, dict) and (r := role_of(t.get("role"))) and r not in ("critic", "manager")][:MAX_TEAM]
    if not team:
        team = [{"role": r, "task": brief} for r in roles_for(brief)]
    team = ensure_coding_team(team, brief)[:MAX_TEAM]
    try:  # LLMs send 250000, 250000.0 or "250000"; a bool is not a budget
        budget = 0 if isinstance(raw.get("budget"), bool) else int(raw.get("budget"))
    except (TypeError, ValueError):
        budget = 0
    budget = min(budget, cap) if budget > 0 else cap
    agents, tasks, by_name = [], {}, {}
    for i, t in enumerate(team):
        spec = hire_spec(t["role"], str(t.get("name") or ""), i)
        agents.append(spec)
        tasks[spec.id] = _text(t.get("task")) or brief
        by_name.setdefault(spec.name.lower(), spec.id)  # duplicate names: "after" points at the first one
    for spec in agents:  # "after" may name a role instead of a teammate
        by_name.setdefault(spec.role, spec.id)
    edges = [[by_name[str(a).lower()], s.id] for t, s in zip(team, agents)
             for a in _list(t.get("after")) if str(a).lower() in by_name and by_name[str(a).lower()] != s.id]
    critic = hire_spec("critic", "Critic", len(agents))
    agents.append(critic)
    budget = min(cap, max(budget, MIN_SLICE * (len(agents) + 1)))
    share = budget // (len(agents) + 1)  # +1 keeps a slice for the Manager's own planning/merge calls
    for a in agents:
        a.token_slice = share
    triggers = [{**t, "type": k} for t in _list(raw.get("triggers")) if isinstance(t, dict)
                and (k := str(t.get("type", "")).lower()) in TRIGGERS and (k != "schedule" or valid_cron(t.get("cron")))]
    criteria = [c for c in map(_text, _list(raw.get("success_criteria"))) if c] or [f"The result fully delivers: {brief}"]
    memory = raw.get("memory") if isinstance(raw.get("memory"), dict) else {}
    memory = {k: v if isinstance(v, bool) else str(v).lower() in ("true", "yes", "1") for k, v in memory.items()}
    return Blueprint(brief=brief, agents=agents, tasks=tasks, edges=edges, triggers=triggers or [{"type": "chat"}],
                     success_criteria=criteria, permissions={a.id: ROLES[a.role][2] for a in agents},
                     memory={"long_term": True, "shared": True, **memory}, budget=budget)


CRON_BOUNDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
CRON_PART = re.compile(r"^(\*|(\d+)(?:-(\d+))?)(?:/([1-9]\d*))?$")


def valid_cron(expr: Any) -> bool:
    """5-field cron with *, lists, ranges and steps, in bounds; the scheduler rejects anything else at deploy."""
    fields = expr.split() if isinstance(expr, str) else []
    if len(fields) != 5:
        return False
    for f, (lo, hi) in zip(fields, CRON_BOUNDS):
        for part in f.split(","):
            m = CRON_PART.match(part)
            if not m or (m[2] and not lo <= int(m[2]) <= int(m[3] or m[2]) <= hi):
                return False
    return True


def _text(v: Any) -> str:
    """Planner text fields sometimes arrive as lists or {"criterion": "..."} objects."""
    if isinstance(v, list):
        return "\n".join(filter(None, map(_text, v)))
    if isinstance(v, dict):
        return next((x for x in v.values() if isinstance(x, str)), "")
    return "" if v is None else str(v)


def _list(v: Any) -> list:
    """Planner JSON is untrusted: a lone string or object stands for a one-item list."""
    return v if isinstance(v, list) else [] if v is None or v == "" else [v]


async def plan(brief: str, provider: Provider, model: str, *, cap: int = DEFAULT_BUDGET,
               feedback: str = "") -> tuple[Blueprint, ChatResult]:
    sys = PLAN_PROMPT.format(roles=", ".join(r for r in ROLES if r not in ("critic", "manager")), cap=cap)
    if skills := manager_skill_text():
        sys = sys + "\n\n" + skills
    user = brief + (f"\n\nThe previous plan failed: {feedback}\nRe-plan around the failure." if feedback else "")
    res = await provider.chat([Message("system", sys), Message("user", user)], model=model, max_tokens=1500)
    return build(brief, parse_json(res.text), cap), res
