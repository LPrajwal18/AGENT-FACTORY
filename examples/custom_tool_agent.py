"""One data agent with a custom Python tool next to the built-in SQL tools.

    python examples/custom_tool_agent.py sales.csv
"""

import csv
import statistics
import sys

from agent_factory import Agent, tool
from agent_factory.tools.base import in_workspace


@tool
def csv_summary(path: str, ctx) -> dict:
    """Row count and the mean of every numeric column of a CSV file in the run workspace."""
    with open(in_workspace(ctx, path), newline="") as f:
        rows = list(csv.DictReader(f))
    means = {}
    for col in rows[0] if rows else []:
        try:
            means[col] = statistics.fmean(float(r[col]) for r in rows)
        except ValueError:
            continue
    return {"rows": len(rows), "means": means}


analyst = Agent("data", "Analyst", task="Summarise the CSV and point out anything unusual in two sentences",
                tools=[csv_summary, "sql_query", "file_read"])

if __name__ == "__main__":
    print(analyst.run_sync(f"Summarise {sys.argv[1] if len(sys.argv) > 1 else 'sales.csv'}").output)
