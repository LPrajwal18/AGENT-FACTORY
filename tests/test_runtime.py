import asyncio
import json

from agent_factory.budget import Governor
from agent_factory.interfaces import (Agent, AgentSpec, BudgetDecision, ChatResult, RunContext, ToolCall, ToolSpec,
                                      TraceEvent, Usage)
from agent_factory.manager import Manager
from agent_factory.providers import ContextOverflow, FakeProvider, ProviderError
from agent_factory.runtime import LLMAgent, ReplayProvider, TraceStore, hirer, record, replay


class Echo:
    def __init__(self, name, level=0):
        self.spec = ToolSpec(name, "echo", {"type": "object"}, level)

    async def run(self, args, ctx):
        return json.dumps({"echo": args, "pad": " " * 40})


def collect(gen):
    async def go():
        return [e async for e in gen]
    return asyncio.run(go())


def ctx(approve=None):
    return RunContext("r1", "a", "/tmp", approve=approve)


SPEC = AgentSpec("a", "Ada", "data", "You analyze data.", tools=["sql.query", "gmail.send", "rm.rf"],
                 rules=["rules/ponytail/AGENTS.md"])


def test_loop_tools_ladder_budget_and_replay(tmp_path):
    async def deny(action, detail):
        return False

    script = [ChatResult("1. query 2. email", [ToolCall("c1", "sql.query", {"q": "select 1"}),
                                                ToolCall("c2", "gmail.send", {"to": "x"}),
                                                ToolCall("c3", "rm.rf", {}), ToolCall("c4", "nope", {})]),
              ChatResult("answer: 1")]
    gov = Governor(tmp_path / "f.db")
    fake = FakeProvider(script)
    agent = hirer(fake, "m", tools=[Echo("sql.query"), Echo("gmail.send", 3), Echo("rm.rf", 4)], budget=gov)(SPEC)
    assert isinstance(agent, Agent)
    store = TraceStore(tmp_path / "f.db")
    evs = collect(record(agent.run("count rows", ctx(deny)), store))
    types = [e.type for e in evs]
    assert types[0] == "run.start" and types[-1] == "run.end" and evs[-1].data["output"] == "answer: 1"
    assert "plan" in types and "approval.request" in types
    outs = [e.data["output"] for e in evs if e.type == "tool"]
    assert outs[0].startswith("{echo:{q:") and "did not approve" in outs[1] and "never" in outs[2] and "unknown" in outs[3]
    assert "Ponytail" in fake.calls[0][0].content  # coding rules loaded into the system prompt
    assert gov.snapshot()["spent"] == sum(e.usage.total for e in evs if e.usage)
    assert store.runs()[0]["status"] == "ok"

    assert [e.type for e in collect(replay(store, "r1"))] == types
    again = LLMAgent(SPEC, ReplayProvider(store, "r1"), "m", tools=agent.tools)
    assert collect(again.run("count rows", ctx(deny)))[-1].data["output"] == "answer: 1"


def test_retries_then_escalates():
    agent = LLMAgent(SPEC, FakeProvider([RuntimeError("503")] * 3), "m", retries=2, backoff=0)
    evs = collect(agent.run("t", ctx()))
    assert [e.type for e in evs].count("retry") == 2
    assert evs[-2].data["escalate"] and evs[-1].type == "run.end" and "503" in evs[-1].data["error"]


def test_overflow_compacts_bad_args_recover_auth_fails_fast():
    script = [ChatResult("", [ToolCall("c1", "sql.query", {"_raw": "{q: oops"})]),
              ContextOverflow(400, "This model's maximum context length is 8192 tokens"),
              ChatResult("answer")]  # history this short is trimmed (fit) rather than summarized
    fake = FakeProvider(script)
    evs = collect(LLMAgent(SPEC, fake, "m", tools={"sql.query": Echo("sql.query")}, backoff=0).run("t", ctx()))
    tool = next(e for e in evs if e.type == "tool")
    assert "not valid JSON" in tool.data["output"]
    assert any(e.type == "compact" and e.data["reason"] == "context overflow" for e in evs)
    assert evs[-1].data["output"] == "answer" and "retry" not in [e.type for e in evs]

    denied = collect(LLMAgent(SPEC, FakeProvider([ProviderError(401, "bad key")] * 3), "m", backoff=0).run("t", ctx()))
    assert "retry" not in [e.type for e in denied] and "401" in denied[-1].data["error"]


class TinyBudget:
    def __init__(self, allow=True):
        self.allow, self.recorded = allow, []

    def open_brief(self, run_id, *, tokens=0, slices=None): ...

    def check(self, *, run_id, agent_id, est_tokens):
        return BudgetDecision(self.allow, 1_000, "brief budget exhausted", downshift=True)

    def record(self, event):
        self.recorded.append(event)

    def snapshot(self):
        return {}


def test_compaction_and_budget_stop():
    calls = [ChatResult("", [ToolCall(f"c{i}", "sql.query", {"i": i})]) for i in range(6)]
    big = Echo("sql.query")
    big.run = lambda args, ctx: asyncio.sleep(0, "x" * 3000)
    script = calls[:3] + [ChatResult("summary: did 3 queries")] + calls[3:] + [ChatResult("final")] * 5
    agent = LLMAgent(SPEC, FakeProvider(script), "m", tools={"sql.query": big}, budget=TinyBudget(), max_tokens=10)
    evs = collect(agent.run("t", ctx()))
    assert "budget.downshift" in [e.type for e in evs] and any(e.type == "compact" for e in evs)
    assert evs[-1].type == "run.end" and "output" in evs[-1].data

    stopped = collect(LLMAgent(SPEC, FakeProvider(), "m", budget=TinyBudget(False)).run("t", ctx()))
    assert stopped[-1].data["error"].startswith("budget:")


def test_manager_runs_team_through_runtime(tmp_path):
    plan = {"team": [{"role": "research", "name": "Scout", "task": "find"},
                     {"role": "coding", "name": "Forge", "task": "build"}],
            "success_criteria": ["works"], "budget": 2_000_000}

    class Scripted(FakeProvider):
        async def chat(self, messages, **kw):
            text = json.dumps(plan) if "Manager of an AI agent company" in messages[0].content else '{"approve": true}'
            return ChatResult(text, usage=Usage(100, 20))

    gov, store = Governor(tmp_path / "f.db"), TraceStore(tmp_path / "f.db")
    p = Scripted()
    m = Manager(p, "m", hirer(p, "m", budget=gov), budget=gov, workspace=str(tmp_path / "runs"))
    evs = collect(record(m.run("build me a thing"), store))
    assert evs[-1].type == "run.end" and "output" in evs[-1].data and "parallel.start" in [e.type for e in evs]
    run_id = evs[0].run_id
    assert gov.snapshot()["briefs"][run_id]["spent"] == sum(e.usage.total for e in evs if e.usage)
    assert len(store.events(run_id)) == len(evs)
