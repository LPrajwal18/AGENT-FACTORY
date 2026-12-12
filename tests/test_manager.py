import asyncio
import json

from agent_factory.interfaces import BudgetDecision, ChatResult, TraceEvent, Usage
from agent_factory.manager import Manager, build

PLAN = {"team": [{"role": "research", "name": "Scout", "task": "find sources"},
                 {"role": "coding", "name": "Builder", "task": "build page", "after": ["Scout"]},
                 {"role": "designer", "name": "Ui", "task": "style it"},
                 {"role": "nope", "name": "x"}],
        "success_criteria": ["has links"], "budget": 900_000, "triggers": [{"type": "schedule", "cron": "0 9 * * *"}]}


class FakeProvider:
    id = "fake"

    def __init__(self, plan=PLAN):
        self.plan, self.calls = plan, []

    async def chat(self, messages, *, model, tools=None, max_tokens=4096, on_text=None):
        sys = messages[0].content
        self.calls.append(sys[:20])
        text = json.dumps(self.plan) if "Manager of an AI agent company" in sys else f"merged:{messages[-1].content[:30]}"
        return ChatResult(text, usage=Usage(100, 50))

    async def embed(self, texts, *, model=None):
        return [[0.0] for _ in texts]


class FakeAgent:
    log: list = []

    def __init__(self, spec, fail=0, critic_replies=None):
        self.spec, self.fail, self.critic_replies = spec, fail, critic_replies or []

    async def run(self, task, ctx):
        FakeAgent.log.append((self.spec.id, task))
        await asyncio.sleep(0)
        if self.fail:
            self.fail -= 1
            yield TraceEvent(ctx.run_id, "run.end", self.spec.id, 0, data={"error": "boom"})
            return
        out = self.critic_replies.pop(0) if self.critic_replies else f"{self.spec.role} done"
        yield TraceEvent(ctx.run_id, "run.end", self.spec.id, 0, data={"output": out})


class FakeBudget:
    def __init__(self, downshift=False):
        self.opened, self.recorded, self.downshift = None, [], downshift

    def open_brief(self, run_id, *, tokens=0, slices=None):
        self.opened = (tokens, slices)

    def check(self, *, run_id, agent_id, est_tokens):
        return BudgetDecision(True, 32_000, downshift=self.downshift)

    def record(self, event):
        self.recorded.append(event)

    def snapshot(self):
        return {}


async def collect(gen):
    return [e async for e in gen]


def test_build_validates_and_adds_critic():
    bp = build("make a site", PLAN)
    assert [a.role for a in bp.agents] == ["research", "coding", "designer", "critic"]
    assert "rules/ponytail/AGENTS.md" in bp.agents[1].rules
    assert any("test-driven-development" in r for r in bp.agents[1].rules)
    assert any("research" in r for r in bp.agents[0].rules)
    assert bp.edges == [["research-0", "coding-1"]] and bp.budget == 900_000
    assert sum(a.token_slice for a in bp.agents) < bp.budget
    fallback = build("build a sql dashboard app", "garbage")
    assert {"coding", "data", "qa", "critic"} <= {a.role for a in fallback.agents}


def test_run_parallel_merge_critic_debate(tmp_path):
    critic_replies = ['{"approve": false, "issues": ["no links"]}', '{"approve": true, "issues": []}']
    hire = lambda s: FakeAgent(s, critic_replies=critic_replies if s.role == "critic" else None)
    budget = FakeBudget()
    m = Manager(FakeProvider(), "m", hire, budget=budget, workspace=str(tmp_path))
    evs = asyncio.run(collect(m.run("make a site")))
    types = [e.type for e in evs]
    assert types[0] == "run.start" and types[-1] == "run.end" and evs[-1].data["output"].startswith("merged:")
    assert budget.opened[0] == 900_000 and "coding-1" in budget.opened[1]
    waves = [e.data["agents"] for e in evs if e.type == "parallel.start"]
    assert waves == [["research-0", "designer-2"], ["coding-1"]]
    builder_task = next(t for i, t in FakeAgent.log if i == "coding-1")
    assert "research done" in builder_task
    assert "debate" in types and [e.data["approve"] for e in evs if e.type == "critic"] == [False, True]
    assert all(e.agent_id == "manager" for e in budget.recorded)


def test_downshift_cuts_parallel_and_critic(tmp_path):
    plan = {"team": [{"role": r, "task": "t"} for r in ("research", "designer", "product")]}
    hire = lambda s: FakeAgent(s, critic_replies=['{"approve": false, "issues": ["x"]}'] * 2 if s.role == "critic" else None)
    m = Manager(FakeProvider(plan), "m", hire, budget=FakeBudget(downshift=True), workspace=str(tmp_path))
    evs = asyncio.run(collect(m.run("x")))
    assert max(len(e.data["agents"]) for e in evs if e.type == "parallel.start") == 2
    assert len([e for e in evs if e.type == "critic"]) == 1


def test_retry_then_replan_then_email(tmp_path):
    sent = []

    async def notify(subject, body):
        sent.append(subject)

    m = Manager(FakeProvider({"team": [{"role": "research", "task": "t"}]}), "m",
                lambda s: FakeAgent(s, fail=1 if s.role != "critic" else 0), workspace=str(tmp_path), notify=notify)
    evs = asyncio.run(collect(m.run("x")))
    assert "retry" in [e.type for e in evs] and not evs[-1].data.get("error") and not sent

    m.hire_fn = lambda s: FakeAgent(s, fail=9)
    evs = asyncio.run(collect(m.run("x")))
    assert [e.name for e in evs if e.name == "replan"] and evs[-1].data["error"] and len(sent) == 1


def test_failed_teammate_cancels_the_rest_of_its_wave(tmp_path):
    finished = []

    class Slow(FakeAgent):
        async def run(self, task, ctx):
            await asyncio.sleep(1)
            finished.append(self.spec.id)
            yield TraceEvent(ctx.run_id, "run.end", self.spec.id, 0, data={"output": "late"})

    plan = {"team": [{"role": "research", "task": "t"}, {"role": "designer", "task": "t"}]}
    m = Manager(FakeProvider(plan), "m", lambda s: Slow(s) if s.role == "designer" else FakeAgent(s, fail=9),
                workspace=str(tmp_path), retries=0)

    async def go():
        evs = await collect(m.run("x"))
        await asyncio.sleep(1.2)
        return evs

    evs = asyncio.run(go())
    assert evs[-1].data["error"] and finished == []


def test_fire_and_restaff_by_score(tmp_path):
    async def scorer(task, out, criteria):
        s = 0.2 if not hasattr(scorer, "seen") and not setattr(scorer, "seen", 1) else 0.9
        return s, Usage(40, 2)

    budget = FakeBudget()
    m = Manager(FakeProvider({"team": [{"role": "research", "task": "t"}]}), "m", FakeAgent, scorer=scorer,
                budget=budget, workspace=str(tmp_path))
    evs = asyncio.run(collect(m.run("x")))
    names = [(e.name, e.agent_id) for e in evs if e.type == "plan" and e.name]
    assert ("fire", "research-0") in names and ("hire", "research-0r") in names
    assert 0 < budget.opened[1]["research-0r"] <= budget.opened[1]["research-0"]  # re-hire got what was left
    scored = [e for e in budget.recorded if e.name == "score"]
    assert len(scored) == 2 and all(e.agent_id == "manager" and e.usage.total == 42 for e in scored)


def test_raising_scorer_fails_the_case_not_the_run(tmp_path):
    async def scorer(task, out, criteria):
        raise RuntimeError("judge down")

    m = Manager(FakeProvider({"team": [{"role": "research", "task": "t"}]}), "m", FakeAgent, scorer=scorer,
                workspace=str(tmp_path), fire_below=0.0)
    evs = asyncio.run(collect(m.run("x")))
    assert evs[-1].type == "run.end" and not evs[-1].data.get("error") and evs[-1].data["output"]
    assert [e.data["error"] for e in evs if e.name == "score" and e.type == "llm"] == ["judge down"]
    assert [e.data["score"] for e in evs if e.name == "score" and e.type == "plan"] == [0.0]


def test_hire_refused_when_budget_runs_out(tmp_path):
    m = Manager(FakeProvider({"team": [{"role": "research", "task": "t"}], "budget": 100}), "m", FakeAgent,
                workspace=str(tmp_path), cap=100)
    evs = asyncio.run(collect(m.run("x")))
    assert any(e.name == "hire.refused" for e in evs) and evs[-1].data["error"]


def test_roles_tools_resolve_in_registry():
    from agent_factory.manager import ROLES
    from agent_factory.tools import default_registry

    reg = default_registry(memory=object()).tools
    for role, (_, tools, level) in ROLES.items():
        for name in tools:
            assert name in reg, f"{role}: {name} is not a registry tool"
            assert reg[name].spec.level <= level, f"{role}: {name} needs level {reg[name].spec.level} > {level}"


def test_end_to_end_with_real_runtime_and_budget(tmp_path):
    from agent_factory.budget.governor import Governor
    from agent_factory.providers import FakeProvider as ScriptedProvider
    from agent_factory.runtime import hirer

    provider, gov = ScriptedProvider(), Governor(tmp_path / "f.db")
    m = Manager(provider, "m", hirer(provider, "m", budget=gov), budget=gov, workspace=str(tmp_path))
    evs = asyncio.run(collect(m.run("build an app")))
    assert evs[-1].type == "run.end" and evs[-1].data["output"] and not evs[-1].data.get("error")
    assert {"coding-0", "qa-1", "critic-2"} <= {e.agent_id for e in evs}


def test_critic_slice_is_reserved_before_the_team(tmp_path):
    plan = {"team": [{"role": "research", "task": "t"}, {"role": "coding", "task": "t"}], "budget": 300_000}
    hire = lambda s: FakeAgent(s, critic_replies=['{"approve": true, "issues": []}'] if s.role == "critic" else None)
    evs = asyncio.run(collect(Manager(FakeProvider(plan), "m", hire, budget=FakeBudget(), workspace=str(tmp_path)).run("x")))
    hires = [e.data["role"] for e in evs if e.type == "plan" and e.name == "hire"]
    assert hires[0] == "critic" and any(e.type == "critic" for e in evs)
