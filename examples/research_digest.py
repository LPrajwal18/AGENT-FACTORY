"""A two-agent team: a researcher finds sources, a writer turns them into a Markdown digest.

    python examples/research_digest.py "open-source vector databases"
"""

import sys

from agent_factory import Agent, Team

scout = Agent("research", "Scout", task="Find this week's most important news on the topic, with a link for each item")
writer = Agent("coding", "Writer", task="Write digest.md: one heading per item, two lines each, link at the end",
               tools=["file_write"], after=["Scout"])

team = Team("Weekly research digest", [scout, writer],
            criteria=["At least 5 items", "Every item links a source", "digest.md exists"],
            triggers=[{"type": "schedule", "cron": "0 9 * * 1"}], budget=400_000)

if __name__ == "__main__":
    topic = " ".join(sys.argv[1:]) or "open-source vector databases"
    result = team.run_sync(f"Weekly digest on: {topic}", on_event=lambda e: print(f"[{e.agent_id}] {e.type} {e.name}"))
    print(result.error or result.output, f"\n\n{result.tokens} tokens")
