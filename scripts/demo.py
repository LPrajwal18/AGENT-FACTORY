#!/usr/bin/env python3
"""Golden-path demo: brief -> blueprint -> approve -> company-staffed run with critic/debate -> evals -> deploy
-> schedule, then a summary with token and cost totals.

    .venv/bin/python scripts/demo.py           # scripted FakeProvider (no key, no network)
    .venv/bin/python scripts/demo.py --real    # the model in Settings, under a hard token cap; skips without a key

State goes to a temp dir; `.local/` is only read (for the key), never written.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "scripts")]

from real_smoke import Capped  # noqa: E402

from agent_factory import providers  # noqa: E402
from agent_factory.budget import Governor  # noqa: E402
from agent_factory.company import Company  # noqa: E402
from agent_factory.evals import generate, judge_scorer, score  # noqa: E402
from agent_factory.fleet import Fleet  # noqa: E402
from agent_factory.interfaces import ChatResult  # noqa: E402
from agent_factory.manager import Manager, plan  # noqa: E402
from agent_factory.providers import FakeProvider  # noqa: E402
from agent_factory.runtime import hirer  # noqa: E402
from agent_factory.scheduler import Scheduler  # noqa: E402

BRIEF = ("Every Monday, send me a one-page digest of what our three main competitors in AI note-taking shipped "
         "last week, with a source link for every item.")


class ScriptedProvider(FakeProvider):
    """Answers by prompt type rather than call order, so parallel agents get the right reply."""

    id = "fake"

    def __init__(self):
        super().__init__()
        self.reviews = 0

    async def chat(self, messages, *, model, **kw):
        system = messages[0].content
        if "Manager of an AI agent company" in system:
            text = json.dumps({
                "team": [{"role": "research", "name": "Scout", "task": "Find what each competitor shipped last week, "
                          "with links."},
                         {"role": "product", "name": "Mira", "task": "Write the one-page digest.", "after": ["Scout"]}],
                "triggers": [{"type": "chat"}, {"type": "schedule", "cron": "0 9 * * 1"}],
                "success_criteria": ["One page", "Every item links its source"], "budget": 400_000})
        elif system.startswith("You are a strict reviewer"):
            self.reviews += 1
            text = json.dumps({"approve": self.reviews > 1, "issues": [] if self.reviews > 1 else
                               ["Item 2 has no source link"]})
        elif system.startswith("Revise the result"):
            text = ("# Competitor digest\n- Otter: live summaries (https://otter.ai/blog)\n"
                    "- Fireflies: CRM sync (https://fireflies.ai/blog)\n- Notion AI: meeting notes "
                    "(https://notion.so/releases)\nSource: company blogs.")
        elif system.startswith("Merge your team"):
            text = "# Competitor digest\n" + messages[-1].content[-600:]
        elif "Write eval cases" in system:
            text = json.dumps([{"check": "contains", "description": "Cites sources", "args": {"text": ["https://"]}},
                               {"check": "judge", "description": "Reads as a one-page digest", "args": {}}])
        elif system.startswith("Grade the output"):
            text = json.dumps({"score": 8, "reason": "Covers all three with links."})
        elif system.startswith("You are a researcher"):
            text = "Otter shipped live summaries (https://otter.ai/blog); Fireflies shipped CRM sync; Notion AI " \
                   "shipped meeting notes (https://notion.so/releases)."
        else:
            text = "Digest: Otter live summaries, Fireflies CRM sync, Notion AI meeting notes."
        self.script = [ChatResult(text)]
        return await super().chat(messages, model=model, **kw)


def line(step: str, text: str) -> None:
    print(f"  {step:<10} {text}")


async def demo(provider, model: str, cap: int) -> dict:
    p = Capped(provider, cap)
    work = Path(tempfile.mkdtemp(prefix="af-demo-"))
    db, t0 = work / "demo.db", time.time()
    gov = Governor(db)

    bp, _ = await plan(BRIEF, p, model, cap=cap // 2)
    line("brief", BRIEF[:90] + "…")
    line("blueprint", ", ".join(f"{a.name} ({a.role})" for a in bp.agents) + f"; budget {bp.budget:,} tokens")
    line("approve", "blueprint approved (scripted owner approval)")

    mgr = Manager(p, model, hirer(p, model, budget=gov, backoff=0), budget=gov, scorer=judge_scorer(p, model),
                  workspace=str(work / "runs"), cap=bp.budget)
    company = Company(db, mgr)
    end, critic, debates = {}, [], 0
    async for ev in company.run(BRIEF, bp):
        if ev.type == "critic":
            critic.append("approved" if ev.data.get("approve") else f"{len(ev.data.get('issues', []))} issue(s)")
        debates += ev.type == "debate"
        if ev.agent_id == "manager" and ev.type == "run.end":
            end = ev.data
    line("run", "error: " + end["error"] if end.get("error") else f"{len(end.get('output', ''))} chars of output")
    line("critic", " -> ".join(critic) + f"; {debates} debate round(s)")

    rep = None
    if not end.get("error"):
        cases, _ = await generate(BRIEF, bp.success_criteria, p, model)
        rep = await score(cases, end["output"], workspace=str(work), provider=p, model=model)
        line("eval", f"{rep.score:.2f} over {len(cases)} cases")

    sched = Scheduler(lambda brief, source: fleet.scheduler_run(company.run)(brief, source), db)
    fleet = Fleet(db, company, scheduler=sched)
    tid = fleet.deploy(bp, name="Competitor digest", score=rep.score if rep else 0.0)
    line("deploy", f"team {tid} v1 promoted; staffed by {', '.join(e['name'] for e in company.roster())}")
    line("schedule", "; ".join(f"cron '{s['cron']}' ({'enabled' if s['enabled'] else 'paused'})"
                               for s in sched.list()) or "chat only")
    return {"ok": not end.get("error") and rep is not None, "tokens": p.used, "calls": p.calls,
            "cost": p.cost, "seconds": time.time() - t0, "score": rep.score if rep else None}


def run(label: str, provider, model: str, cap: int) -> bool:
    print(f"\n{label}: {provider.id} · {model} · hard cap {cap:,} tokens")
    try:
        r = asyncio.run(demo(provider, model, cap))
    except Exception as e:  # provider errors never carry the key
        print(f"  FAIL       {type(e).__name__}: {e}")
        return False
    print(f"  summary    {'PASS' if r['ok'] else 'FAIL'} · {r['tokens']:,} tokens in {r['calls']} calls · "
          f"${r['cost']:.4f} · {r['seconds']:.1f}s")
    return r["ok"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--real", action="store_true", help="use the provider and model saved in Settings")
    ap.add_argument("--cap", type=int, default=200_000, help="hard token cap for a real run")
    args = ap.parse_args()
    if not args.real:
        return 0 if run("demo (scripted)", ScriptedProvider(), "fake", 2_000_000) else 1
    try:
        provider, model = providers.from_settings()
    except LookupError as e:
        print(f"\nSKIP real demo: {e}")
        return 0
    return 0 if run("demo (real)", provider, model, args.cap) else 1


if __name__ == "__main__":
    sys.exit(main())
