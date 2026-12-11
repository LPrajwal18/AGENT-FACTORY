#!/usr/bin/env python3
"""Real-provider smoke test: one small brief end to end (plan, team run, critic, evals) with the model in Settings.

    .venv/bin/python scripts/real_smoke.py

Skips (exit 0) when `.local/settings.json` has no API key. Every model call goes through a hard token cap (200k by
default, `--cap`): a call that could cross it is refused before it is sent. Prints tokens, cost, time and verdict;
never the key (all output is scrubbed of it). Exit 1 when the run fails or scores below 0.6.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from agent_factory import providers  # noqa: E402
from agent_factory.budget import Governor  # noqa: E402
from agent_factory.evals import generate, judge_scorer, score  # noqa: E402
from agent_factory.interfaces import Usage  # noqa: E402
from agent_factory.manager import Manager, plan  # noqa: E402
from agent_factory.runtime import TraceStore, hirer, record  # noqa: E402

BRIEF = ("Write a 5-item checklist for reviewing a small Python pull request. "
         "Each item one line. Keep the whole answer under 120 words.")
CAP = 200_000
EVAL_RESERVE = 20_000
PASS = 0.6


class CapExceeded(RuntimeError):
    pass


class Capped:
    """Provider wrapper with a hard token ceiling across every call it serves."""

    def __init__(self, inner, cap: int):
        self.inner, self.cap, self.id = inner, cap, inner.id
        self.used, self.cost, self.calls = 0, 0.0, 0

    async def chat(self, messages, *, max_tokens: int = 4096, **kw):
        est_in = sum(len(m.content) for m in messages) // 3 + 200  # generous: ~3 chars per token
        room = self.cap - self.used - est_in
        if room < 256:
            raise CapExceeded(f"hard cap {self.cap:,} tokens reached ({self.used:,} used)")
        res = await self.inner.chat(messages, max_tokens=min(max_tokens, room), **kw)
        self.used += res.usage.total
        self.cost += res.usage.cost_usd
        self.calls += 1
        return res

    async def embed(self, texts, **kw):
        return await self.inner.embed(texts, **kw)


async def smoke(provider, model: str, *, cap: int = CAP, brief: str = BRIEF, workdir: str | None = None) -> dict:
    p = Capped(provider, cap)
    work = Path(workdir or tempfile.mkdtemp(prefix="af-smoke-"))
    work.mkdir(parents=True, exist_ok=True)
    db = work / "smoke.db"
    gov, store = Governor(db), TraceStore(db)
    t0 = time.time()
    bp, _ = await plan(brief, p, model, cap=max(10_000, cap - EVAL_RESERVE))
    bp.budget = max(10_000, cap - EVAL_RESERVE - p.used)
    mgr = Manager(p, model, hirer(p, model, budget=gov), budget=gov, scorer=judge_scorer(p, model),
                  workspace=str(work / "runs"), cap=bp.budget)
    end: dict = {"error": "run did not finish"}
    async for ev in record(mgr.run(bp.brief, bp), store):
        if ev.agent_id == "manager" and ev.type == "run.end":
            end = ev.data
    out, err, rep = end.get("output", ""), end.get("error"), None
    if not err:
        cases, _ = await generate(brief, bp.success_criteria, p, model)
        rep = await score(cases, out, workspace=str(work), provider=p, model=model)
    ok = not err and rep is not None and rep.score >= PASS
    return {"provider": provider.id, "model": model, "agents": [a.name for a in bp.agents], "tokens": p.used,
            "cap": cap, "calls": p.calls, "cost_usd": round(p.cost, 4), "seconds": round(time.time() - t0, 1),
            "score": round(rep.score, 2) if rep else None, "verdict": "PASS" if ok else "FAIL", "error": err,
            "output": out[:600]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cap", type=int, default=CAP, help="hard token cap for the whole smoke run")
    ap.add_argument("--brief", default=BRIEF)
    args = ap.parse_args()
    try:
        key = json.loads(providers.settings_path().read_text()).get("api_key") or ""
    except (OSError, ValueError):
        key = ""

    def say(text: str) -> None:
        print(text.replace(key, "***") if key else text)

    try:
        provider, model = providers.from_settings()
    except LookupError as e:
        say(f"SKIP real smoke: {e}")
        return 0
    say(f"real smoke: {provider.id} · {model} · hard cap {args.cap:,} tokens")
    try:
        r = asyncio.run(smoke(provider, model, cap=args.cap, brief=args.brief))
    except Exception as e:  # the key never appears: provider errors don't carry it and output is scrubbed anyway
        say(f"FAIL: {type(e).__name__}: {e}")
        return 1
    say(f"team:    {', '.join(r['agents'])}")
    say(f"tokens:  {r['tokens']:,} / {r['cap']:,} in {r['calls']} calls")
    say(f"cost:    ${r['cost_usd']:.4f}")
    say(f"time:    {r['seconds']}s")
    say(f"score:   {r['score']}")
    say(f"verdict: {r['verdict']}" + (f" ({r['error']})" if r["error"] else ""))
    say("output:\n" + r["output"])
    return 0 if r["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
