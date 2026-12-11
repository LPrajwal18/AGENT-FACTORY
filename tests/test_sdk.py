import asyncio
import importlib.util
from pathlib import Path

import pytest

from agent_factory import Agent, Team, tool
from agent_factory.budget.governor import Governor
from agent_factory.interfaces import ChatResult, RunContext, ToolCall
from agent_factory.providers import FakeProvider

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@tool(level=1)
async def shout(text: str, times: int = 1) -> str:
    """Upper-case a text."""
    return text.upper() * times


def test_tool_decorator_schema_and_run(tmp_path):
    assert shout.spec.name == "shout" and shout.spec.level == 1 and shout.spec.description == "Upper-case a text."
    assert shout.spec.parameters["properties"] == {"text": {"type": "string"}, "times": {"type": "integer"}}
    assert shout.spec.parameters["required"] == ["text"]
    ctx = RunContext("r", "a", str(tmp_path))
    assert asyncio.run(shout.run({"text": "hi", "times": 2, "junk": 1}, ctx)) == "HIHI"


def test_agent_validation_and_blueprint():
    with pytest.raises(ValueError):
        Agent("wizard")
    team = Team("digest", [Agent("research", "Scout", prompt="custom", tools=["web_search", shout]),
                           Agent("coding", "Builder", after=["Scout"])], criteria=["links work"])
    bp = team.blueprint()
    assert bp.agents[0].system_prompt == "custom" and bp.agents[0].tools == ["web_search", "shout"]
    assert bp.edges == [["research-0", "coding-1"]] and bp.agents[-1].role == "critic"
    assert [s.role for s in Team("x", [Agent("data")], critic=False).blueprint().agents] == ["data"]


def test_team_runs_custom_tool_through_runtime_and_budget(tmp_path):
    provider = FakeProvider([ChatResult("", tool_calls=[ToolCall("1", "shout", {"text": "ok"})]), ChatResult("OK done")])
    gov = Governor(tmp_path / "f.db")
    agent = Agent("research", "Scout", task="say ok", tools=[shout])
    res = agent.run_sync(provider=provider, model="fake", budget=gov, workspace=str(tmp_path))
    assert res.output == "OK done" and not res.error and res.tokens > 0
    assert any(e.type == "tool" and e.name == "shout" and e.data["output"] == "OK" for e in res.events)
    assert gov.snapshot()["briefs"][res.run_id]["spent"] > 0


@pytest.mark.parametrize("name", ["research_digest", "custom_tool_agent", "launch_team"])
def test_examples_run_offline(name, tmp_path):
    spec = importlib.util.spec_from_file_location(name, EXAMPLES / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    runnable = getattr(mod, "team", None) or getattr(mod, "analyst")
    res = runnable.run_sync(provider=FakeProvider(), model="fake", budget=Governor(tmp_path / "f.db"),
                            workspace=str(tmp_path))
    assert res.output and not res.error
