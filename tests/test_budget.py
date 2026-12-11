from datetime import datetime

from agent_factory.budget import Governor
from agent_factory.budget.governor import BUILD_POOL, CAP, RESERVE
from agent_factory.interfaces import BudgetGovernor, TraceEvent, Usage


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def spend(g, n, run="r1", agent="a"):
    g.record(TraceEvent(run, "llm", agent, 0, usage=Usage(n, 0)))


def test_build_phase_pool_brief_slices_alerts(tmp_path):
    clock = Clock(datetime(2026, 12, 18, 23, 0))  # last day of the build phase, pace ~100%
    g = Governor(tmp_path / "f.db", now=clock)
    assert isinstance(g, BudgetGovernor)
    alerts = []
    g.alert_hooks.append(alerts.append)

    g.open_brief("r1", tokens=1000, slices={"a": 600, "b": 0})
    assert g.check(run_id="r1", agent_id="a", est_tokens=500).allowed
    spend(g, 500)
    d = g.check(run_id="r1", agent_id="a", est_tokens=200)
    assert not d.allowed and "slice" in d.reason
    assert g.check(run_id="r1", agent_id="b", est_tokens=400).allowed
    assert not g.check(run_id="r1", agent_id="b", est_tokens=600).allowed  # brief cap
    assert g.check(run_id="other", agent_id="x", est_tokens=4_000_000).allowed  # default 5M brief

    spend(g, int(BUILD_POOL * 0.85), run="big")
    assert [a["threshold"] for a in alerts] == [0.5, 0.8]
    spend(g, 1, run="big")
    assert len(alerts) == 2  # each threshold fires once
    assert not g.check(run_id="new", agent_id="x", est_tokens=BUILD_POOL // 5).allowed
    assert g.snapshot()["phase"] == "build" and g.snapshot()["daily"] is None


def test_normal_phase_daily_cap_reserve_and_downshift(tmp_path):
    clock = Clock(datetime(2026, 12, 19, 0, 30))
    g = Governor(tmp_path / "f.db", now=clock)
    s = g.snapshot()
    assert s["phase"] == "normal" and s["limit"] == CAP - RESERVE
    assert s["daily"] == (CAP - RESERVE) // 90

    g.open_brief("r1", tokens=10**9)
    spend(g, s["daily"] // 2, run="r1")  # half the day's allowance 30 min into the day
    d = g.check(run_id="r1", agent_id="a", est_tokens=1000)
    assert d.allowed and d.downshift and d.max_context == 16_000

    spend(g, s["daily"] // 2, run="r1")
    d = g.check(run_id="r1", agent_id="a", est_tokens=1000)
    assert not d.allowed and "daily cap" in d.reason
    assert {a["scope"].split(":")[0] for a in g.alerts} == {"daily"}

    clock.t = datetime(2026, 12, 20, 12, 0)  # next day: new allowance, spread over remaining days
    assert g.snapshot()["daily"] == (CAP - RESERVE - s["daily"]) // 89
    g.configure(unlock_reserve=True)
    assert Governor(tmp_path / "f.db", now=clock).snapshot()["limit"] == CAP  # persisted across restarts
