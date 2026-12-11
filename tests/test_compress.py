import asyncio
import json

from agent_factory.budget import Governor
from agent_factory.interfaces import TraceEvent, Usage
from agent_factory.runtime.compress import TOOL_OUTPUT_CHARS, compact_output, lingua, toon


def test_toon_tables_and_quoting():
    rows = [{"genre": "Rock", "revenue": 826.65}, {"genre": "Alt, Punk", "revenue": 241.56}]
    assert toon(rows) == '[2]{genre,revenue}:\nRock,826.65\n"Alt, Punk",241.56'
    assert toon({"a": [1, "x y"], "b": None, "c": ""}) == '{a:[1,x y],b:null,c:""}'
    assert toon([{"a": 1}, {"b": 2}]) == "[{a:1},{b:2}]"  # mixed keys stay objects


def test_compact_output_reports_savings():
    big = json.dumps([{"id": i, "name": f"track {i}", "price": 0.99} for i in range(300)], indent=2)
    out, saved = compact_output(big)
    assert out.startswith("[300]{id,name,price}:") and saved["toon"] > 0 and "output cap" not in saved
    out, saved = compact_output("x" * (TOOL_OUTPUT_CHARS + 4000))
    assert saved == {"output cap": 1000} and "chars cut" in out
    assert compact_output("plain text") == ("plain text", {})
    assert asyncio.run(lingua("short")) == ("short", {})  # below the threshold, never loads a model


def test_governor_tallies_savings(tmp_path):
    g = Governor(tmp_path / "f.db")
    g.record(TraceEvent("r", "tool", "a", 0, data={"saved": {"toon": 120, "output cap": 0}}))
    g.record(TraceEvent("r", "llm", "a", 0, usage=Usage(1000, 10, 600)))
    g.record(TraceEvent("r", "tool", "a", 0, data={"saved": {"toon": 30}}))
    s = {x["how"]: x["saved"] for x in g.snapshot()["savings"]}
    assert s == {"prompt caching": 600, "toon": 150} and g.snapshot()["spent"] == 1010
