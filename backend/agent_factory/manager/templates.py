"""Ready blueprints, one per main role family. Each is a planner-shaped dict, validated through `build` like LLM plans."""

from __future__ import annotations

from .blueprint import Blueprint, build

TEMPLATES: dict[str, dict] = {
    "issue-to-pr": {
        "name": "Issue triage → fix PR", "desc": "Reproduces a GitHub issue, fixes it with a minimal diff, opens a tested PR.",
        "brief": "Fix the newest bug-labelled GitHub issue in the configured repo and open a PR",
        "plan": {"team": [{"role": "coding", "name": "Engineer", "task": "Reproduce the issue, fix it, open a PR"},
                          {"role": "qa", "name": "QA", "task": "Run the tests and try the fix", "after": ["Engineer"]}],
                 "triggers": [{"type": "webhook"}],
                 "success_criteria": ["Tests pass", "A PR links the issue", "The diff touches only what the fix needs"],
                 "budget": 1_500_000}},
    "competitor-digest": {
        "name": "Competitor intel weekly", "desc": "Tracks competitors' launches and pricing; emails a linked digest.",
        "brief": "Weekly digest of competitors' launches, pricing and hiring, emailed to the owner",
        "plan": {"team": [{"role": "research", "name": "Scout", "task": "Find this week's competitor news with links"}],
                 "triggers": [{"type": "schedule", "cron": "0 8 * * 1"}],
                 "success_criteria": ["Every item links a source", "At most 10 items"], "budget": 400_000}},
    "sql-analyst": {
        "name": "SQL analyst", "desc": "Answers business questions over SQL with read-only credentials.",
        "brief": "Answer the owner's question from the configured database with numbers and the SQL used",
        "plan": {"team": [{"role": "data", "name": "Analyst", "task": "Query read-only, check results, explain"}],
                 "triggers": [{"type": "chat"}],
                 "success_criteria": ["Shows the SQL", "Numbers match the query result"], "budget": 300_000}},
    "support-drafter": {
        "name": "Support drafter", "desc": "Drafts replies from the knowledge base and escalates what it can't answer.",
        "brief": "Draft replies to new support emails from the knowledge base; escalate billing and unknowns",
        "plan": {"team": [{"role": "support", "name": "Helpdesk", "task": "Draft a reply per new support email"}],
                 "triggers": [{"type": "email"}],
                 "success_criteria": ["Every reply cites a knowledge-base note", "Billing questions are escalated"],
                 "budget": 300_000}},
    "desktop-operator": {
        "name": "Desktop operator", "desc": "Fills web forms and drives desktop apps step by step, with screenshots.",
        "brief": "Export last month's invoices from the accounting web app into invoices.csv",
        "plan": {"team": [{"role": "browser", "name": "Operator", "task": "Log in, filter last month, export CSV"}],
                 "triggers": [{"type": "chat"}],
                 "success_criteria": ["invoices.csv exists", "Each step has a screenshot"], "budget": 500_000}},
    "outbound-sdr": {
        "name": "Outbound SDR", "desc": "Researches leads, drafts personal emails, sends only after approval.",
        "brief": "Research the new leads in the sheet and send each a short personal intro email",
        "plan": {"team": [{"role": "research", "name": "Researcher", "task": "One relevant fact per lead, with link"},
                          {"role": "sales", "name": "SDR", "task": "Draft and send one email per lead",
                           "after": ["Researcher"]}],
                 "triggers": [{"type": "schedule", "cron": "0 10 * * 1-5"}],
                 "success_criteria": ["Each email mentions the lead's fact", "Every send was approved"],
                 "budget": 600_000}},
    "uptime-monitor": {
        "name": "Uptime & price monitor", "desc": "Checks sites and endpoints every 15 minutes; alerts only on change.",
        "brief": "Check the configured URLs every 15 minutes and report only status or price changes",
        "plan": {"team": [{"role": "monitor", "name": "Watcher", "task": "Fetch each URL, compare with last run"}],
                 "triggers": [{"type": "schedule", "cron": "*/15 * * * *"}],
                 "success_criteria": ["Reports only changes", "Each change has the URL and old/new value"],
                 "budget": 200_000}},
    "ai-product-team": {
        "name": "AI product team", "desc": "PM writes the PRD, designer specs it, engineer builds and QA checks it.",
        "brief": "Take the feature idea from PRD to a tested prototype",
        "plan": {"team": [{"role": "product", "name": "PM", "task": "Write prd.md"},
                          {"role": "designer", "name": "Designer", "task": "Write design.md", "after": ["PM"]},
                          {"role": "coding", "name": "Engineer", "task": "Build the prototype",
                           "after": ["PM", "Designer"]},
                          {"role": "qa", "name": "QA", "task": "Test the prototype", "after": ["Engineer"]}],
                 "triggers": [{"type": "chat"}],
                 "success_criteria": ["prd.md and design.md exist", "The prototype's tests pass"],
                 "budget": 2_500_000}},
}


def templates() -> list[dict]:
    return [{"id": k, "name": t["name"], "desc": t["desc"], "brief": t["brief"],
             "agents": [m["role"] for m in t["plan"]["team"]],
             "trigger": " + ".join(x["type"] for x in t["plan"]["triggers"])} for k, t in TEMPLATES.items()]


def template(id: str, brief: str = "") -> Blueprint:
    """A fresh Blueprint from a template; `brief` replaces the template's example brief."""
    t = TEMPLATES[id]
    return build(brief or t["brief"], t["plan"], cap=t["plan"]["budget"])
