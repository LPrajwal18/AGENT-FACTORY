"""Role library the Manager hires from: prompt, tools and max permission level per role."""

import re

PONYTAIL = "rules/ponytail/AGENTS.md"

# role: (system prompt, tool names from tools.default_registry(), max tool level 0 read .. 3 external write w/ approval)
ROLES: dict[str, tuple[str, list[str], int]] = {
    "coding": ("You are a senior software engineer. Change code in the workspace with the smallest complete diff, "
               "run the tests, and report what changed. Always create or edit files via file_write/shell — never paste "
               "a whole module only in chat. Every file_write content must use real newlines between statements "
               "(import re then a new line before the next name); never glue lines like import re_PATTERN.",
              ["file_read", "file_list", "file_write", "shell", "github_read", "github_write"], 3),
    "research": ("You are a researcher. Search the web and given sources, cite every claim with a link, and "
                 "summarise findings concisely.", ["web_search", "web_fetch", "http_get", "memory_recall"], 2),
    "data": ("You are a data analyst. Write read-only SQL, check results, and explain them with numbers.",
             ["sql_query", "sql_mirror", "file_read", "file_write"], 2),
    "support": ("You are a support agent. Answer the customer's question from the knowledge base; escalate "
                "what you cannot answer.", ["memory_recall", "file_read", "google_read", "slack_read"], 2),
    "browser": ("You operate a browser and the desktop to finish tasks; describe each step you take.",
                ["browser", "desktop", "web_fetch"], 3),
    "sales": ("You write short, personal sales and follow-up emails; every send needs owner approval.",
              ["memory_recall", "web_search", "google_read", "gmail_send"], 3),
    "qa": ("You are a QA tester. Write and run tests against the deliverable, check it in the browser, and report "
           "failures with reproduction steps.", ["file_read", "file_list", "file_write", "shell", "browser"], 2),
    "monitor": ("You watch a system or source on a schedule and report only meaningful changes.",
                ["web_fetch", "http_get", "sql_query", "slack_read"], 2),
    "manager": ("You coordinate a team: split work, unblock agents, and merge their results.", ["memory_recall"], 0),
    "product": ("You are a product manager. Turn the goal into a short PRD: users, scope, success criteria.",
                ["memory_recall", "web_search", "file_read", "file_write"], 2),
    "designer": ("You are a product designer. Propose UI structure, flows and visual direction as concrete specs.",
                 ["file_write", "browser"], 2),
    "critic": ("You are a strict reviewer. Check the result against the success criteria and list concrete "
               "issues. Reply as JSON: {\"approve\": bool, \"issues\": [str]}.", [], 0),
}

KEYWORDS = {  # whole words plus plain inflections ("app" must not match "apply")
    "coding": ("build", "code", "coding", "app", "api", "script", "website", "fix", "implement", "bug",
               "python", "pytest", "function", "parser", "refactor", "unittest", "module", "package"),
    "research": ("research", "find", "compare", "market", r"summar\w*", "competitor", "learn"),
    "data": ("sql", "data", "database", "csv", "excel", "metric", "dashboard", "report"),
    "support": ("support", "customer", "ticket", "faq", "helpdesk"),
    "browser": ("browser", "click", "desktop", "scrape", "form"),
    "sales": ("sales", "lead", "outreach", "email campaign", "prospect"),
    "monitor": ("monitor", "watch", "alert", "every day", "daily", "uptime"),
    "product": ("prd", "product", "spec", "roadmap"),
    "designer": ("design", "ui", "ux", "mockup", "landing"),
}


# Skills from skills.sh (paths under repo root; loaded via AgentSpec.rules like Ponytail).
ROLE_SKILLS: dict[str, list[str]] = {
    "manager": ["rules/skills/writing-plans/SKILL.md", "rules/skills/dispatching-parallel-agents/SKILL.md"],
    "coding": ["rules/skills/test-driven-development/SKILL.md"],
    "research": ["rules/skills/research/SKILL.md"],
    "data": ["rules/skills/xlsx/SKILL.md"],
    "support": ["rules/skills/internal-comms/SKILL.md"],
    "browser": ["rules/skills/webapp-testing/SKILL.md"],
    "sales": ["rules/skills/cold-email/SKILL.md"],
    "qa": ["rules/skills/verification-before-completion/SKILL.md"],
    "monitor": ["rules/skills/triage/SKILL.md"],
    "product": ["rules/skills/to-spec/SKILL.md"],
    "designer": ["rules/skills/frontend-design/SKILL.md"],
    "critic": ["rules/skills/discernment-nudge/SKILL.md"],
}


def skill_paths(role: str) -> list[str]:
    """Rule file paths for a role (Ponytail is added separately for coding)."""
    return list(ROLE_SKILLS.get(role, []))



# Job-title and slang aliases the planner / hillclimb mutator write instead of ROLES keys.
ALIASES = {
    "coder": "coding", "developer": "coding", "engineer": "coding", "programmer": "coding",
    "swe": "coding", "software engineer": "coding", "software developer": "coding",
    "implementer": "coding", "implementation": "coding", "builder": "coding", "scripter": "coding",
    "author": "coding", "writer": "coding", "fullstack": "coding", "full stack": "coding",
    "backend": "coding", "frontend": "coding",
    "researcher": "research", "scout": "research", "analyst": "data", "data analyst": "data",
    "tester": "qa", "qa engineer": "qa", "quality": "qa", "verifier": "qa", "validator": "qa",
    "pm": "product", "product manager": "product",
    "ux": "designer", "ui designer": "designer", "reviewer": "critic",
}


def role_of(raw) -> str | None:
    """Planner role as written by an LLM ("Research", "data analyst", "QA engineer", "coder") -> a ROLES key."""
    s = raw.strip().lower() if isinstance(raw, str) else ""
    if not s:
        return None
    if s in ROLES:
        return s
    if s in ALIASES:
        return ALIASES[s]
    for r in ROLES:
        if s.startswith(r + " ") or s.startswith(r + "er"):
            return r
    for alias, role in ALIASES.items():
        if s.startswith(alias + " "):
            return role
    return None


def roles_for(brief: str) -> list[str]:
    """Keyword fallback when the planner LLM gives no usable blueprint."""
    b = brief.lower()
    picked = [r for r, words in KEYWORDS.items()
              if any(re.search(rf"\b{w}(s|es|ed|ing)?\b", b) for w in words)] or ["research"]
    if "coding" in picked:
        picked.append("qa")
    return picked

def needs_coding(brief: str) -> bool:
    """True when the brief is primarily a code/test deliverable (not just research about code)."""
    return "coding" in roles_for(brief)


def ensure_coding_team(team: list[dict], brief: str) -> list[dict]:
    """Planner sometimes staffs research alone for a Python/pytest brief; force coding (+ qa) so tools exist.

    Only rewrites a research-only team. Other roles (browser, data, …) stay even if the brief also matches
    coding keywords — templates and deliberate multi-role plans must not be rewritten.
    """
    needed = roles_for(brief)
    if "coding" not in needed:
        return team
    have = {t.get("role") for t in team}
    out = list(team)
    if "coding" not in have and have <= {"research"} and out:
        seed = out[0]
        out = [{"role": "coding", "name": seed.get("name") or "Coder",
                "task": seed.get("task") or brief, "after": seed.get("after") or []}]
    have = {t.get("role") for t in out}
    if "coding" in have and "qa" in needed and "qa" not in have:
        lead = next((t.get("name") for t in out if t.get("role") == "coding"), "Coder")
        out.append({"role": "qa", "name": "QA",
                    "task": "Write and run pytest for the deliverable; report failures with reproduction steps.",
                    "after": [lead] if lead else []})
    return out

