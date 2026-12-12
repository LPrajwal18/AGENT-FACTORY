"""Manager on varied briefs through the real runtime loop, with scripted model replies and recording tools."""

import asyncio
import json

import pytest

from agent_factory.budget.governor import Governor
from agent_factory.interfaces import ChatResult, ToolCall, Usage
from agent_factory.manager import ROLES, Manager, build
from agent_factory.runtime import hirer
from agent_factory.tools import default_registry


def call(name, **args):
    return ChatResult("", tool_calls=[ToolCall(f"c-{name}", name, args)])


class Routed:
    """Planner gets `plan`; each agent gets `scripts[role][n]` at its n-th turn (or a callable of the messages)."""

    id = "routed"

    def __init__(self, plan, scripts, revise="revised result"):
        self.plan, self.scripts, self.revise = plan, scripts, revise

    async def chat(self, messages, *, model, tools=None, max_tokens=4096, on_text=None):
        sys = messages[0].content
        res = None
        if "Manager of an AI agent company" in sys:
            res = ChatResult(json.dumps(self.plan))
        elif sys.startswith("Revise the result"):
            res = ChatResult(self.revise)
        elif sys.startswith("Merge your team"):
            res = ChatResult("merged:\n" + messages[-1].content)
        for role, steps in self.scripts.items():
            if res is None and sys.startswith(ROLES[role][0]):
                step = steps(messages) if callable(steps) else steps[min(sum(m.role == "assistant" for m in messages),
                                                                       len(steps) - 1)]
                res = ChatResult(step.text, tool_calls=list(step.tool_calls))
        res = res or ChatResult('{"approve": true, "issues": []}')  # unscripted critic approves
        res.usage = Usage(30, 10)
        return res

    async def embed(self, texts, *, model=None):
        return [[0.0] for _ in texts]


class Rec:
    """Same name and permission level as the registry tool; records calls instead of touching the world."""

    def __init__(self, spec, calls, outputs):
        self.spec, self.calls, self.outputs = spec, calls, outputs

    async def run(self, args, ctx):
        self.calls.append((self.spec.name, args))
        out = self.outputs.get(self.spec.name, "ok")
        if isinstance(out, Exception):
            raise out
        return out


def run_brief(tmp_path, plan, scripts, *, outputs=None, deny=(), revise="revised result"):
    calls, approvals = [], []
    tools = [Rec(t.spec, calls, outputs or {}) for t in default_registry(memory=object()).tools.values()]

    async def approve(action, detail):
        approvals.append(action)
        return action not in deny

    provider, gov = Routed(plan, scripts, revise), Governor(tmp_path / "f.db")
    m = Manager(provider, "m", hirer(provider, "m", tools=tools, budget=gov, backoff=0), budget=gov,
                approve=approve, workspace=str(tmp_path))

    async def go():
        return [e async for e in m.run(plan.get("brief", "brief"))]

    evs = asyncio.run(go())
    assert evs[-1].type == "run.end"
    return evs, calls, approvals, gov


def test_research_brief_uses_web_tools(tmp_path):
    plan = {"team": [{"role": "research", "name": "Scout", "task": "Compare 3 vector DBs"}],
            "success_criteria": ["Every claim links a source"]}
    scripts = {"research": [call("web_search", query="vector database comparison"),
                            call("web_fetch", url="https://lancedb.com"),
                            ChatResult("LanceDB is embedded (https://lancedb.com).")]}
    evs, calls, _, gov = run_brief(tmp_path, plan, scripts, outputs={"web_search": "LanceDB https://lancedb.com"})
    assert [c[0] for c in calls] == ["web_search", "web_fetch"]
    assert "https://lancedb.com" in evs[-1].data["output"] and not evs[-1].data.get("error")
    brief = next(iter(gov.snapshot()["briefs"].values()))
    assert brief["spent"] > 0 and "research-0" in brief["slices"]


def test_data_brief_queries_sql(tmp_path):
    plan = {"team": [{"role": "data", "name": "Analyst", "task": "Monthly revenue for 2026"}]}
    scripts = {"data": [call("sql_query", db="warehouse", sql="select month, sum(total) from orders group by 1"),
                        ChatResult("Revenue peaked in March: 42,000.")]}
    evs, calls, _, _ = run_brief(tmp_path, plan, scripts, outputs={"sql_query": "month\tsum\n3\t42000"})
    assert calls == [("sql_query", {"db": "warehouse", "sql": "select month, sum(total) from orders group by 1"})]
    assert "42,000" in evs[-1].data["output"]


def test_support_brief_recalls_and_survives_critic(tmp_path):
    plan = {"team": [{"role": "support", "name": "Helpdesk", "task": "Customer can't log in"}],
            "success_criteria": ["Gives an escalation path"]}

    def critic(messages):
        ok = "Escalate" in messages[1].content
        return ChatResult(json.dumps({"approve": ok, "issues": [] if ok else ["no escalation path"]}))

    scripts = {"support": [call("memory_recall", query="login reset"), ChatResult("Reset the password in Settings.")],
               "critic": critic}
    evs, calls, _, _ = run_brief(tmp_path, plan, scripts,
                                 revise="Reset the password in Settings. Escalate to the owner if that fails.")
    assert calls[0][0] == "memory_recall"
    assert [e.data["approve"] for e in evs if e.type == "critic"] == [False, True]
    assert "Escalate" in evs[-1].data["output"] and any(e.type == "debate" for e in evs)


def test_sales_brief_send_needs_approval(tmp_path):
    plan = {"team": [{"role": "sales", "name": "Closer", "task": "Follow up with lead ana@acme.test"}]}
    scripts = {"sales": [call("web_search", query="acme news"),
                         call("gmail_send", to="ana@acme.test", subject="Quick follow-up", body="Hi Ana"),
                         ChatResult("Draft written; the owner did not approve sending.")]}
    evs, calls, approvals, _ = run_brief(tmp_path, plan, scripts, deny={"gmail_send"})
    assert approvals == ["gmail_send"] and "gmail_send" not in [c[0] for c in calls]
    assert [e.data["approved"] for e in evs if e.type == "approval.result"] == [False]
    assert "did not approve" in evs[-1].data["output"]


def test_pm_hands_prd_to_designer(tmp_path):
    plan = {"team": [{"role": "product", "name": "PM", "task": "Write a PRD for a habit tracker"},
                     {"role": "designer", "name": "Designer", "task": "Design the main screens", "after": ["PM"]}]}

    def designer(messages):
        assert "PRD: daily streaks" in messages[1].content  # PM's output reached the designer's task
        return ChatResult("Spec: Today, Streaks, Settings screens.")

    scripts = {"product": [call("file_write", path="prd.md", content="# PRD"), ChatResult("PRD: daily streaks.")],
               "designer": designer}
    evs, calls, _, _ = run_brief(tmp_path, plan, scripts)
    assert [e.data["agents"] for e in evs if e.type == "parallel.start"] == [["product-0"], ["designer-1"]]
    out = evs[-1].data["output"]
    assert "PRD: daily streaks" in out and "Spec: Today" in out and calls[0][0] == "file_write"


def test_desktop_brief_drives_desktop_and_recovers_from_tool_error(tmp_path):
    plan = {"team": [{"role": "browser", "name": "Operator", "task": "Export the report from the desktop app"}]}
    scripts = {"browser": [call("desktop", action="screenshot"), call("desktop", action="click", x=10, y=20),
                           call("browser", action="goto", url="https://example.com"),
                           ChatResult("Exported the report after the browser fallback failed.")]}
    evs, calls, approvals, _ = run_brief(
        tmp_path, plan, scripts, outputs={"desktop": '{"screenshot": "shot.png"}', "browser": RuntimeError("no display")})
    assert [c[1].get("action") for c in calls] == ["screenshot", "click", "goto"]
    tool_outs = [e.data["output"] for e in evs if e.type == "tool"]
    assert "error: no display" in tool_outs[-1] and not evs[-1].data.get("error")
    assert set(approvals) <= {"desktop", "browser"}  # whatever the ladder demands is asked, never skipped


def test_agent_failure_replans_then_emails(tmp_path):
    plan = {"team": [{"role": "research", "name": "Scout", "task": "t"}]}
    scripts = {"research": [call("web_search", query="q")] * 30}  # never finishes: runtime gives up at max steps
    sent = []

    async def notify(subject, body):
        sent.append(subject)

    provider, gov = Routed(plan, scripts), Governor(tmp_path / "f.db")
    m = Manager(provider, "m", hirer(provider, "m", budget=gov, backoff=0, max_steps=3), budget=gov, notify=notify,
                workspace=str(tmp_path), retries=1)

    async def go():
        return [e async for e in m.run("brief")]

    evs = asyncio.run(go())
    assert [e.type for e in evs].count("retry") >= 1 and any(e.name == "replan" for e in evs)
    assert evs[-1].data["error"] and len(sent) == 1


def test_cyclic_plan_runs_and_string_issues_stay_whole(tmp_path):
    plan = {"team": [{"role": "research", "name": "A", "after": ["B"]}, {"role": "data", "name": "B", "after": ["A"]}]}
    scripts = {"research": [ChatResult("a")], "data": [ChatResult("b")],
               "critic": [ChatResult('{"approve": false, "issues": "too short"}')]}
    evs, _, _, _ = run_brief(tmp_path, plan, scripts)
    assert not evs[-1].data.get("error") and evs[-1].data["output"] == "revised result"
    assert [e.data["issues"] for e in evs if e.type == "debate"][0] == ["too short"]


def test_planner_reads_llm_style_plans():
    from agent_factory.providers import FakeProvider

    reply = json.dumps({"team": [{"role": "Researcher", "name": "Scout"}, {"role": "data analyst", "name": "Dex"},
                                 {"role": "Product Manager", "name": "PM", "after": ["research", "Dex"]},
                                 {"role": ["qa"]}, {"role": "Critic"}],
                        "budget": "250000"})
    bp = asyncio.run(Manager(FakeProvider([ChatResult(reply)]), "m", None).plan("one-pager on vector DBs"))
    assert [a.role for a in bp.agents] == ["research", "data", "product", "critic"]
    assert bp.edges == [["research-0", "product-2"], ["data-1", "product-2"]] and bp.budget == 250000
    assert build("b", {"team": [{"role": "data"}], "budget": True}).budget == build("b", None).budget
    low = build("b", {"team": [{"role": "data"}], "budget": 8000})  # a real planner reply: too small to run anyone
    assert low.budget == 90_000 and all(a.token_slice == 30_000 for a in low.agents)
    assert build("b", {"team": [{"role": "data"}], "budget": 8000}, cap=50_000).budget == 50_000  # never above the cap


def test_planner_text_triggers_and_memory_from_llm_shapes():
    bp = build("b", {"team": [{"role": "data", "task": ["pull revenue", "chart it"]}],
                     "triggers": [{"type": "Schedule", "cron": "0 9 * * 1"}, {"type": "CHAT"}, "daily"],
                     "success_criteria": [{"criterion": "has a chart"}, "", 3],
                     "memory": {"long_term": "no", "shared": "yes"}})
    assert bp.tasks["data-0"] == "pull revenue\nchart it"
    assert bp.triggers == [{"type": "schedule", "cron": "0 9 * * 1"}, {"type": "chat"}]
    assert bp.success_criteria == ["has a chart", "3"] and bp.memory == {"long_term": False, "shared": True}


@pytest.mark.parametrize("text,want", [
    ('Plan: {"team": [{"role": "data"}]} (see [1])', {"team": [{"role": "data"}]}),
    ('Sure! [note] [1] {"approve": false, "issues": ["x"]}', {"approve": False, "issues": ["x"]}),
    ('```json\n[{"check": "judge"}]\n```', [{"check": "judge"}]),
    ('{"a": [1, 2', None),
    ("no json", None),
])
def test_parse_json_finds_the_payload(text, want):
    from agent_factory.evals.checks import parse_json as eval_parse
    from agent_factory.manager.blueprint import parse_json

    assert parse_json(text) == want and eval_parse(text) == want


@pytest.mark.parametrize("brief,roles", [
    ("Apply for the grant", ["research"]),
    ("Approach our leaders with a formal information pack", ["research"]),
    ("Fix the flaky fixture in CI", ["coding", "qa"]),
    ("Write a Python function with pytest tests", ["coding", "qa"]),
    ("Summarize this PDF and email leads", ["research", "sales"]),
    ("Every day check the uptime of example.com", ["monitor"]),
])
def test_keyword_fallback_matches_whole_words(brief, roles):
    from agent_factory.manager.roles import roles_for

    assert roles_for(brief) == roles


@pytest.mark.parametrize("raw,want", [
    ("coder", "coding"),
    ("Coder", "coding"),
    ("software engineer", "coding"),
    ("developer", "coding"),
    ("implementer", "coding"),
    ("builder", "coding"),
    ("Researcher", "research"),
    ("QA engineer", "qa"),
    ("verifier", "qa"),
    ("reviewer", "critic"),
    ("data analyst", "data"),
    ("coding", "coding"),
    ("not-a-role", None),
])
def test_role_of_aliases(raw, want):
    from agent_factory.manager.roles import role_of

    assert role_of(raw) == want


def test_build_forces_coding_for_python_pytest_brief():
    from agent_factory.manager.blueprint import Blueprint, build

    brief = ("Write a Python function that parses ISO-8601 durations like P1DT2H30M into seconds, "
             "with pytest tests that pass, and explain the edge cases in three bullets.")
    # Planner wrongly staffed research alone (live failure mode).
    bp = build(brief, {"team": [{"role": "research", "name": "Atlas", "task": brief}], "budget": 500_000})
    roles = [a.role for a in bp.agents]
    assert "coding" in roles and "qa" in roles and "research" not in roles

    # from_dict maps hillclimb aliases used before company.hire
    raw = bp.to_dict()
    raw["agents"][0]["role"] = "implementer"
    fixed = Blueprint.from_dict(raw)
    assert fixed.agents[0].role == "coding"
    assert "file_write" in fixed.agents[0].tools


def test_templates_cover_role_families_and_validate():
    from agent_factory.manager import TEMPLATES, template, templates

    assert len(TEMPLATES) == 8
    families = {r for t in templates() for r in t["agents"]}
    assert {"coding", "research", "data", "support", "browser", "sales", "monitor", "product", "designer"} <= families
    for tid, t in TEMPLATES.items():
        bp = template(tid)
        assert [a.role for a in bp.agents[:-1]] == [m["role"] for m in t["plan"]["team"]], tid  # nothing dropped
        assert bp.triggers == t["plan"]["triggers"] and bp.budget == t["plan"]["budget"], tid
        assert len(bp.edges) == sum(len(m.get("after", [])) for m in t["plan"]["team"]), tid
    assert template("sql-analyst", "Revenue by region?").brief == "Revenue by region?"


def test_planner_drops_invalid_cron():
    triggers = [{"type": "schedule", "cron": c} for c in
                ("0 9 * * 1-5", "*/15 * * * *", "0 9 * *", "61 * * * *", "0 25 * * *", "0 9 5-1 * *", "a b c d e", None)]
    bp = build("monitor uptime", {"triggers": triggers + [{"type": "email"}]})
    assert [t.get("cron") for t in bp.triggers] == ["0 9 * * 1-5", "*/15 * * * *", None]


@pytest.mark.parametrize("raw", [
    {"team": {"role": "research"}, "success_criteria": "has links", "memory": "yes", "budget": "lots",
     "triggers": "daily"},
    {"team": [{"role": "coding", "name": "A", "after": "A"}, {"role": "qa", "name": "A", "after": "A"}]},
    {"team": [{"role": "research"}] * 20},
    None,
])
def test_build_tolerates_malformed_plans(raw):
    bp = build("research vector databases", raw)
    assert bp.agents[-1].role == "critic" and len(bp.agents) <= 9
    assert all(len(c) > 1 for c in bp.success_criteria) and isinstance(bp.memory, dict)
    assert all(f != t for f, t in bp.edges)


def test_role_skills_resolve_on_disk():
    from pathlib import Path
    from agent_factory.manager.blueprint import hire_spec
    from agent_factory.manager.roles import ROLE_SKILLS, skill_paths
    from agent_factory.runtime.agent import ROOT

    assert set(ROLE_SKILLS) >= {"coding", "research", "manager", "critic", "sales"}
    for role, paths in ROLE_SKILLS.items():
        for rel in paths:
            assert (ROOT / rel).is_file(), rel
    coding = hire_spec("coding", "Dex", 0)
    assert any(p.endswith("ponytail/AGENTS.md") for p in coding.rules)
    assert any("test-driven-development" in p for p in coding.rules)
    assert skill_paths("sales") and (ROOT / skill_paths("sales")[0]).is_file()
