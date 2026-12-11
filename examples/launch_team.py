"""A product launch: PM writes the PRD, the designer and engineer build from it, sales drafts the announcement.
The announcement email is a level-3 action, so it is sent only if you approve it in the console.

    python examples/launch_team.py "a habit tracker for remote teams"
"""

import asyncio
import sys

from agent_factory import Agent, Team

pm = Agent("product", "PM", task="Write prd.md: users, problem, scope for v1, success metrics")
designer = Agent("designer", "Designer", task="Write design.md: screens, flows and visual direction", after=["PM"])
engineer = Agent("coding", "Engineer", task="Build a static HTML prototype of the main screen in index.html",
                 after=["PM", "Designer"])
sales = Agent("sales", "Launch", task="Draft a 120-word launch email to the owner and send it", after=["PM"])

team = Team("Product launch", [pm, designer, engineer, sales],
            criteria=["prd.md, design.md and index.html exist", "The email matches the PRD's scope"], budget=1_500_000)


async def approve(action: str, detail: dict) -> bool:
    answer = await asyncio.to_thread(input, f"\nApprove {action} {detail}? [y/N] ")
    return answer.strip().lower() == "y"


if __name__ == "__main__":
    idea = " ".join(sys.argv[1:]) or "a habit tracker for remote teams"
    result = team.run_sync(f"Launch {idea}", approve=approve)
    print(result.error or result.output)
