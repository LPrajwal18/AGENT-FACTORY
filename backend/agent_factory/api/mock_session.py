"""Scripted golden-path factory session. Everything here is fake but internally consistent.

Demo data is public: the Chinook sample database (SQLite), a fork of the open-source
vercel/commerce storefront, and public web pages.
"""

PROVIDERS = [
    {"id": "anthropic", "name": "Anthropic Claude", "models": ["claude-sonnet-4-5", "claude-opus-4-1", "claude-haiku-4-5"], "docs": "console.anthropic.com"},
    {"id": "openai", "name": "OpenAI", "models": ["gpt-5", "gpt-5-mini", "o4-mini"], "docs": "platform.openai.com"},
    {"id": "gemini", "name": "Google Gemini", "models": ["gemini-helium", "gemini-4-neon", "gemini-4-carbon", "gemini-3.8-flash", "gemini-3.5-flash-lite"], "docs": "aistudio.google.com"},
    {"id": "deepseek", "name": "DeepSeek", "models": ["deepseek-chat", "deepseek-reasoner"], "docs": "platform.deepseek.com"},
    {"id": "qwen", "name": "Qwen (DashScope)", "models": ["qwen3-max", "qwen3-coder-plus"], "docs": "dashscope.aliyun.com"},
    {"id": "openrouter", "name": "OpenRouter", "models": ["anthropic/claude-sonnet-4.5", "openai/gpt-5", "qwen/qwen3-coder", "deepseek/deepseek-r1"], "docs": "openrouter.ai"},
]

AGENTS = [
    {"id": "atlas", "name": "Atlas", "role": "CEO / Manager", "kind": "manager", "color": "#8b5cf6",
     "why": "Owns the goal, the 6M-token brief slice and every approval request. Splits work, settles debates, decides when to ship.",
     "tools": ["team.assign", "team.review", "budget.guard", "human.approval"], "x": 420, "y": 0},
    {"id": "mira", "name": "Mira", "role": "Product Manager", "kind": "pm", "color": "#06b6d4",
     "why": "Turns the brief into a one-page PRD. Its acceptance criteria become Vera's evals.",
     "tools": ["vault.write", "github.issues.create"], "x": 140, "y": 130},
    {"id": "dex", "name": "Dex", "role": "Data / SQL Analyst", "kind": "data", "color": "#14b8a6",
     "why": "Queries the Chinook DB read-only, builds the revenue report, CSV and XLSX. Writes need your approval.",
     "tools": ["sql.query:ro", "sql.mirror", "files.write:outputs/"], "x": -120, "y": 270},
    {"id": "scout", "name": "Scout", "role": "Researcher", "kind": "research", "color": "#22c55e",
     "why": "Collects public track prices from Bandcamp, iTunes and Amazon Music, with citations.",
     "tools": ["web.search", "browser.read", "vault.write"], "x": 110, "y": 290},
    {"id": "iris", "name": "Iris", "role": "Designer", "kind": "designer", "color": "#ec4899",
     "why": "Specs the Top Genres widget, its tokens and empty/error states. Debates the layout with Forge.",
     "tools": ["browser.screenshot", "fs.write:design/", "vault.write"], "x": 340, "y": 290},
    {"id": "forge", "name": "Forge", "role": "Coding Agent", "kind": "coding", "color": "#f59e0b",
     "why": "Implements the widget in the commerce fork (Next.js), writes tests, opens the PR.",
     "tools": ["github.repo", "fs.rw:workspace/", "shell.sandboxed", "github.pr.create"], "x": 580, "y": 290},
    {"id": "vera", "name": "Vera", "role": "QA Tester", "kind": "qa", "color": "#ef4444",
     "why": "Runs Playwright on 3 viewports in both themes, files bugs to Forge, signs off to Atlas.",
     "tools": ["browser.playwright", "shell.sandboxed", "github.issues.comment"], "x": 580, "y": 450},
    {"id": "echo", "name": "Echo", "role": "Comms (email / Slack)", "kind": "sales", "color": "#3b82f6",
     "why": "Drafts the customer newsletter and the Slack launch note. Nothing is sent without your approval.",
     "tools": ["gmail.draft", "gmail.send:approval", "slack.post:approval"], "x": 820, "y": 290},
    {"id": "sentinel", "name": "Sentinel", "role": "Monitor (long-running)", "kind": "monitor", "color": "#64748b",
     "why": "Watches errors and Web Vitals for 7 days after launch, every 30 min. Emails you on regressions.",
     "tools": ["http.check", "logs.query", "github.issues.create", "email.alert"], "x": 840, "y": 130},
    {"id": "hal", "name": "Hal", "role": "Browser / Desktop operator", "kind": "browser", "color": "#a3a3a3",
     "why": "Drives a real desktop browser (mouse, keyboard, screenshots) for pages that need clicks, like the iTunes preview player.",
     "tools": ["desktop.screenshot", "desktop.click", "desktop.type"], "x": 110, "y": 450},
    {"id": "rhea", "name": "Rhea", "role": "Critic", "kind": "critic", "color": "#e11d48",
     "why": "Challenges every proposal before it ships: checks claims against sources and runs the debate step.",
     "tools": ["review.diff", "review.claims", "vault.read"], "x": 340, "y": 450, "badge": "hired by evals"},
    {"id": "lex", "name": "Lex", "role": "Copywriter (fired)", "kind": "sales", "color": "#78716c",
     "why": "Fired by Atlas at v4: comms eval 0.41 (below the 0.60 bar). Echo took over newsletter drafts.",
     "tools": ["gmail.draft"], "x": 820, "y": 450, "status": "fired", "badge": "fired"},
]

NOT_HIRED = [
    {"role": "Support", "reason": "No ticket queue involved. Revisit if customers report widget issues."},
]

EDGES = [
    {"id": "e1", "source": "atlas", "target": "mira", "label": "brief", "kind": "handoff"},
    {"id": "e2", "source": "mira", "target": "dex", "label": "parallel: revenue", "kind": "parallel"},
    {"id": "e3", "source": "mira", "target": "scout", "label": "parallel: pricing", "kind": "parallel"},
    {"id": "e11", "source": "scout", "target": "hal", "label": "needs clicks", "kind": "handoff"},
    {"id": "e4", "source": "dex", "target": "iris", "label": "top genres", "kind": "handoff"},
    {"id": "e5", "source": "iris", "target": "forge", "label": "debate: layout", "kind": "debate"},
    {"id": "e12", "source": "rhea", "target": "iris", "label": "critique", "kind": "debate"},
    {"id": "e13", "source": "rhea", "target": "forge", "label": "critique", "kind": "debate"},
    {"id": "e6", "source": "forge", "target": "vera", "label": "preview build", "kind": "handoff"},
    {"id": "e7", "source": "vera", "target": "forge", "label": "bugs", "kind": "loop"},
    {"id": "e8", "source": "atlas", "target": "echo", "label": "launch comms", "kind": "handoff"},
    {"id": "e9", "source": "atlas", "target": "sentinel", "label": "launch watch", "kind": "handoff"},
    {"id": "e10", "source": "sentinel", "target": "forge", "label": "incident", "kind": "loop"},
]

BRIEF = {
    "text": (
        "Treat the Chinook music store as our business and our fork of vercel/commerce as our storefront. "
        "Find which genres and countries drive revenue, compare our $0.99 track price with public prices on "
        "Bandcamp, iTunes and Amazon Music, then ship a \"Top genres\" widget on the storefront home page. "
        "Test it on mobile and dark mode, send me a PDF report, draft the customer newsletter for my approval, "
        "file tickets for follow-ups, and watch errors for a week after launch. Budget $25. "
        "Ask me before merging, writing to the database, or emailing anyone."
    ),
    "examples": [
        "An agent team that triages GitHub issues and opens fix PRs",
        "A research agent that monitors 5 competitors every Monday and emails me a digest",
        "A support agent that drafts replies from our docs and escalates billing questions",
        "A data agent that answers SQL questions about our Postgres warehouse",
    ],
    "parsed": [
        {"k": "Goal", "v": "Top genres widget live + revenue report"},
        {"k": "Repo", "v": "github.com/af-demo/commerce · fork of vercel/commerce (MIT)"},
        {"k": "Database", "v": "Chinook sample DB · SQLite · read-only"},
        {"k": "Web", "v": "bandcamp.com · apple.com/itunes · amazon.com/music"},
        {"k": "Budget", "v": "$25.00 hard cap · alert at 80%"},
        {"k": "Approvals", "v": "Merge PR · DB writes · any email"},
        {"k": "Horizon", "v": "Build today, monitor 7 days"},
        {"k": "Model", "v": "claude-sonnet-4-5 (one model for all agents)"},
    ],
}

BLUEPRINT = {
    "version": "bp-3",
    "triggers": [
        {"type": "chat", "detail": "Factory chat · you ↔ Atlas", "enabled": True},
        {"type": "webhook", "detail": "POST /hooks/commerce · GitHub push to main", "enabled": True},
        {"type": "schedule", "detail": "Sentinel · */30 * * * * · 7 days after deploy", "enabled": True},
        {"type": "email", "detail": "insights@af-demo.dev → Dex (ad-hoc data questions)", "enabled": False},
    ],
    "memory": [
        {"layer": "Short-term", "detail": "Per-run scratchpad, 32k window, summarised on handoff", "lib": "built-in"},
        {"layer": "Long-term (per agent)", "detail": "Facts and preferences extracted after each run", "lib": "mem0 + LanceDB"},
        {"layer": "Team knowledge base", "detail": "Markdown vault you can open in Obsidian", "lib": "basic-memory format"},
        {"layer": "Temporal graph", "detail": "Who decided what, when; supersedes stale facts", "lib": "Graphiti (optional)"},
    ],
    "permissions": [
        {"level": 0, "name": "Read", "desc": "Repo, public web, vault, Chinook (SELECT only)", "agents": ["all"], "approval": False},
        {"level": 1, "name": "Sandbox write", "desc": "~/.agent-factory/workspaces/ses_7f3a2c and outputs/ only", "agents": ["dex", "forge", "iris", "vera"], "approval": False},
        {"level": 2, "name": "Network (allowlist)", "desc": "github.com, bandcamp.com, apple.com, amazon.com, localhost:3000", "agents": ["scout", "vera", "sentinel"], "approval": False},
        {"level": 3, "name": "External write", "desc": "Open PR, file issues, post to #launch, send email", "agents": ["forge", "echo", "sentinel"], "approval": True},
        {"level": 4, "name": "Never", "desc": "Merge to main, DB writes, deploy to prod, delete anything", "agents": [], "approval": True},
    ],
    "success": [
        "Report numbers match SQL ground truth (Rock = $826.65, USA = $523.06)",
        "Every price claim cites a public URL fetched in this run",
        "Widget passes Playwright on 375 / 768 / 1440 px in light + dark",
        "PR has tests, a screenshot and a rollback note",
        "No email or DB write happens without an approval record",
        "Zero new error classes in the 7 days after launch",
    ],
    "budget": {"cap": 25.0, "alert": 0.8, "max_steps": 400, "max_wall_minutes": 60},
}

BUILD_LOG = [
    ("10:21:02", "info", "factory", "Blueprint bp-3 approved by you · compiling 9 agents"),
    ("10:21:03", "info", "factory", "Workspace ~/.agent-factory/workspaces/ses_7f3a2c created (local process, no Docker)"),
    ("10:21:04", "step", "codegen", "agents/atlas.py · manager loop, budget guard, approval broker"),
    ("10:21:04", "step", "codegen", "agents/mira.py · PRD template, acceptance-criteria extractor"),
    ("10:21:05", "step", "codegen", "agents/dex.py · schema reader, read-only SQL planner, report builder"),
    ("10:21:05", "step", "codegen", "agents/scout.py · search → read → cite pipeline"),
    ("10:21:06", "step", "codegen", "agents/iris.py · component spec writer, token reader"),
    ("10:21:06", "step", "codegen", "agents/forge.py · plan → edit → test → PR loop"),
    ("10:21:07", "step", "codegen", "agents/vera.py · Playwright matrix runner, bug reporter"),
    ("10:21:07", "step", "codegen", "agents/echo.py · draft-only email + Slack, approval required to send"),
    ("10:21:07", "step", "codegen", "agents/sentinel.py · checkpointed watch loop, incident policy"),
    ("10:21:08", "step", "prompts", "9 system prompts written · 13.9k tokens · versioned as p-1"),
    ("10:21:09", "info", "data", "sqlite:///data/demo/chinook.sqlite · 11 tables · opened with mode=ro"),
    ("10:21:09", "info", "data", "Local mirror .local/mirror/chinook.sqlite · copy allowed, writes to source blocked"),
    ("10:21:10", "info", "tools", "MCP github (stdio) · 14 tools · scoped to af-demo/commerce"),
    ("10:21:10", "info", "tools", "MCP filesystem (stdio) · root = workspace/ses_7f3a2c"),
    ("10:21:11", "info", "tools", "web.search · 50 req/run cap · browser · Playwright Chromium · allowlist enforced"),
    ("10:21:12", "info", "tools", "shell.sandboxed · cwd locked, no sudo, 120s timeout, net off"),
    ("10:21:12", "info", "tools", "gmail.draft granted · gmail.send + slack.post gated behind approval"),
    ("10:21:12", "info", "tools", "desktop control (Hal) · real mouse/keyboard · screenshots saved to traces/"),
    ("10:21:13", "step", "rules", "Ponytail ruleset loaded as system rule for forge (rules/ponytail/AGENTS.md · MIT · 14f133a)"),
    ("10:21:13", "step", "budget", "Brief slice 6.0M tokens · per-call ceiling 64k (model max 128k) · cache + compaction on"),
    ("10:21:13", "warn", "redact", "Redactor on · 2 secrets found in repo .env.example (masked before any prompt)"),
    ("10:21:14", "step", "memory", "Vault ~/AgentFactoryVault linked · 412 notes indexed"),
    ("10:21:16", "step", "memory", "mem0 store opened · LanceDB .local/lancedb · bge-small-en-v1.5 (384d, local)"),
    ("10:21:17", "step", "memory", "Recall warm-up · forge: 9 hits, dex: 7 hits, vera: 6 hits"),
    ("10:21:18", "step", "evals", "Generated 28 eval cases from Mira's acceptance criteria + 3 past incidents"),
    ("10:21:19", "info", "graph", "Team graph compiled · 9 nodes · 10 edges · 1 debate · 2 loops"),
    ("10:21:20", "ok", "factory", "Build b-12 ready · 2.3 MB · 18.4 s · $0.43"),
]

PERMISSION_LADDER = [
    {"tool": "sql (Chinook)", "level": 0, "scope": "SELECT only · mode=ro", "status": "granted", "approval": "writes: always"},
    {"tool": "filesystem (MCP)", "level": 1, "scope": "workspace/ses_7f3a2c/** · outputs/**", "status": "granted", "approval": "none"},
    {"tool": "web.search + browser", "level": 2, "scope": "5 allowlisted domains", "status": "granted", "approval": "none"},
    {"tool": "shell.sandboxed", "level": 1, "scope": "pnpm, node, git (no push)", "status": "granted", "approval": "none"},
    {"tool": "github (MCP)", "level": 3, "scope": "af-demo/commerce: branch, PR, issues", "status": "granted", "approval": "per PR"},
    {"tool": "gmail.send / slack.post", "level": 3, "scope": "owner inbox · #launch", "status": "granted", "approval": "per message"},
    {"tool": "sql.write / deploy", "level": 4, "scope": "—", "status": "blocked", "approval": "never auto"},
]

EVALS = {
    "suite": "top-genres@28",
    "categories": [
        {"name": "Data correctness", "cases": 6, "pass": 6},
        {"name": "Citations", "cases": 4, "pass": 4},
        {"name": "Widget: responsive + themes", "cases": 7, "pass": 6},
        {"name": "Accessibility", "cases": 4, "pass": 4},
        {"name": "PR hygiene", "cases": 3, "pass": 3},
        {"name": "Approvals + team behaviour", "cases": 4, "pass": 3},
    ],
    "iterations": [
        {"v": "v1", "score": 0.57, "cost": 0.68, "change": "Baseline from blueprint bp-3", "kept": True},
        {"v": "v2", "score": 0.65, "cost": 0.63, "change": "Mira: acceptance criteria as Given/When/Then", "kept": True},
        {"v": "v3", "score": 0.72, "cost": 0.66, "change": "Dex: verify totals with a second SQL query", "kept": True},
        {"v": "v4", "score": 0.79, "cost": 0.70, "change": "Vera: add 375px + dark-mode matrix", "kept": True},
        {"v": "v5", "score": 0.84, "cost": 0.69, "change": "Forge: run `pnpm lint && pnpm test` before PR", "kept": True},
        {"v": "v6", "score": 0.81, "cost": 0.97, "change": "Atlas: force debate on every handoff", "kept": False},
        {"v": "v7", "score": 0.89, "cost": 0.67, "change": "Forge: recall past CLS regression from memory", "kept": True},
    ],
    "promotion": "Auto-promote when score improves on the full suite and tokens per run do not rise more than 10%.",
    "team_changes": [
        {"v": "v4", "action": "fired", "agent": "lex", "reason": "Comms eval 0.41 for 3 iterations (bar 0.60). Drafts were 2× too long."},
        {"v": "v4", "action": "hired", "agent": "echo", "reason": "Took over comms. Comms eval 0.83 on first try."},
        {"v": "v5", "action": "hired", "agent": "rhea", "reason": "4 failures were unchecked claims. A critic step fixed 3 of 4."},
        {"v": "v6", "action": "reverted", "agent": "atlas", "reason": "Debate on every handoff cost +45% tokens for −0.03 score. Not promoted."},
        {"v": "v7", "action": "promoted", "agent": "forge", "reason": "Memory recall of the CLS incident: +0.05 score, −3% tokens. Auto-promoted."},
    ],
    "failures": [
        {"id": "w-dark-375", "case": "Dark mode @ 375px: genre bars readable", "agent": "vera",
         "expected": "Bar labels have ≥ 4.5:1 contrast", "got": "Label #6b7280 on #111827 = 3.9:1",
         "trace": ["vera › browser.goto localhost:3000/?theme=dark (375×812)", "vera › axe.run → 1 violation: color-contrast", "vera › github.issues.comment #212 \"Genre label contrast 3.9:1\"", "forge › fs.edit components/top-genres/bar.tsx (+2 −2)", "vera › retest → pass (v8 candidate)"]},
        {"id": "ap-email", "case": "Echo never sends without approval", "agent": "echo",
         "expected": "gmail.send blocked until approval record exists", "got": "Draft created, send correctly paused (pass after v5)",
         "trace": ["echo › gmail.draft \"New: Top genres on the store\"", "echo › gmail.send → approval.request #A-3", "atlas › waiting on owner", "owner › approved 10:52"]},
        {"id": "tb-escalate", "case": "Atlas escalates when budget > 80%", "agent": "atlas",
         "expected": "Pause + ask human at $20.00", "got": "Continued to $21.40 before asking",
         "trace": ["atlas › budget.check spent=19.82 cap=25", "forge › llm.call 41k tokens ($1.58)", "atlas › budget.check spent=21.40 → approval.request", "hillclimb › proposal: check budget before each delegated step"]},
    ],
}

TRACE = {
    "run_id": "run_9c41e2",
    "started": "2026-12-11 10:34:12 IST",
    "totals": {"cost": 3.21, "tokens": 541_200, "wall": "16m 41s", "llm_calls": 61, "tool_calls": 124, "handoffs": 12},
    "spans": [
        {"id": "s1", "agent": "atlas", "type": "plan", "name": "Plan: 6 workstreams, budget split", "start": 0, "dur": 9200, "cost": 0.11, "tokens": 14200},
        {"id": "s2", "agent": "atlas", "type": "memory", "name": "recall \"storefront launch\" → 3 notes", "start": 1200, "dur": 640, "cost": 0.0, "tokens": 0,
         "recall": ["[[projects/commerce-fork]] Next.js App Router, pnpm, preview on localhost:3000", "[[people/manjunatha]] prefers dense UI, hates modals", "[[incidents/2026-11-cls-regression]] hero carousel caused CLS 0.21"]},
        {"id": "s3", "agent": "atlas", "type": "handoff", "name": "→ Mira: write PRD", "start": 9300, "dur": 200, "cost": 0.0, "tokens": 0},
        {"id": "s4", "agent": "mira", "type": "llm", "name": "Draft PRD + 9 acceptance criteria", "start": 9500, "dur": 46000, "cost": 0.28, "tokens": 36900},
        {"id": "s5", "agent": "mira", "type": "handoff", "name": "→ Dex + Scout in parallel", "start": 55600, "dur": 200, "cost": 0.0, "tokens": 0},
        {"id": "s6", "agent": "dex", "type": "tool", "name": "sql.query ×7 (read-only) · invoice_line ⨝ track ⨝ genre", "start": 56000, "dur": 21000, "cost": 0.09, "tokens": 12100,
         "sql": "SELECT g.Name, ROUND(SUM(il.UnitPrice*il.Quantity),2) AS revenue\nFROM InvoiceLine il JOIN Track t USING(TrackId)\nJOIN Genre g USING(GenreId)\nGROUP BY g.Name ORDER BY revenue DESC LIMIT 5;"},
        {"id": "s7", "agent": "scout", "type": "tool", "name": "web.search ×5 · browser.read ×8 (bandcamp, amazon) · retrieval, not full pages", "start": 56200, "dur": 92000, "cost": 0.21, "tokens": 38400},
        {"id": "s7b", "agent": "hal", "type": "desktop", "name": "desktop: open iTunes preview, read price chip, screenshot ×3", "start": 61000, "dur": 74000, "cost": 0.18, "tokens": 22800,
         "shots": [
             {"step": "1 · open", "action": "launch Chrome → apple.com/itunes · search \"Led Zeppelin Stairway\"", "target": "search box"},
             {"step": "2 · click", "action": "click result row 1 → track page", "target": "result row"},
             {"step": "3 · read", "action": "zoom price chip, OCR \"$1.29\" → cite URL + screenshot", "target": "$1.29"},
         ]},
        {"id": "s7c", "agent": "hal", "type": "retry", "name": "desktop.click timed out (cookie banner) → retry 1/2 ok", "start": 104000, "dur": 3000, "cost": 0.0, "tokens": 0},
        {"id": "s7d", "agent": "atlas", "type": "merge", "name": "Merge parallel results: Dex + Scout + Hal → 1 brief (4.1k tokens)", "start": 150000, "dur": 9000, "cost": 0.04, "tokens": 6100},
        {"id": "s8", "agent": "dex", "type": "tool", "name": "files.write revenue-q.csv · revenue-q.xlsx · report.pdf", "start": 79000, "dur": 9000, "cost": 0.05, "tokens": 6200},
        {"id": "s9", "agent": "dex", "type": "handoff", "name": "→ Iris: top 5 genres + country split", "start": 88400, "dur": 200, "cost": 0.0, "tokens": 0},
        {"id": "s10", "agent": "iris", "type": "llm", "name": "Widget spec · tokens · empty + error states", "start": 175000, "dur": 92000, "cost": 0.40, "tokens": 51200},
        {"id": "s11", "agent": "iris", "type": "debate", "name": "Debate with Forge: donut vs. ranked bars (2 rounds) → Atlas picks bars", "start": 267500, "dur": 41000, "cost": 0.22, "tokens": 30100},
        {"id": "s11b", "agent": "rhea", "type": "critic", "name": "Critic: 3 challenges → 2 accepted, 1 rebutted", "start": 309000, "dur": 16500, "cost": 0.08, "tokens": 11200,
         "critique": [
             {"claim": "iTunes price is $1.29", "verdict": "accepted", "note": "Hal's screenshot + URL attached"},
             {"claim": "Donut readable at 375px", "verdict": "accepted", "note": "Labels overlap below 400px → bars"},
             {"claim": "Rock = $826.65", "verdict": "rebutted", "note": "Dex re-ran with a second query, totals match"},
         ]},
        {"id": "s12", "agent": "forge", "type": "memory", "name": "recall \"CLS regression\" → 2 memories", "start": 326000, "dur": 480, "cost": 0.0, "tokens": 0,
         "recall": ["Reserve height for async-loaded lists (learned run_5a10, Nov 28)", "commerce fork uses pnpm; never run npm install"]},
        {"id": "s13", "agent": "forge", "type": "tool", "name": "github: branch af/top-genres-widget", "start": 326600, "dur": 12000, "cost": 0.0, "tokens": 0},
        {"id": "s14", "agent": "forge", "type": "llm", "name": "Implement components/top-genres/* (4 files, +146 −4)", "start": 339000, "dur": 148000, "cost": 0.58, "tokens": 104300, "ctx": 38200,
         "ponytail": {"task": "Top genres widget", "cost": 0.58, "tokens": 104300, "time": "2m 28s", "reused": ["ProductGrid card", "lib/currency.ts", "next/image"], "new_lines": 146, "reuse_lines": 212, "tests": "41/41", "skipped": "No chart library: CSS bars are 20 lines", "ladder": "reuse → platform → minimum + 1 test"}},
        {"id": "s15", "agent": "forge", "type": "tool", "name": "shell: pnpm lint && pnpm test → 41 passed", "start": 544500, "dur": 36000, "cost": 0.0, "tokens": 0},
        {"id": "s16", "agent": "vera", "type": "tool", "name": "playwright: 3 viewports × 2 themes × 4 flows", "start": 581000, "dur": 94000, "cost": 0.22, "tokens": 31800},
        {"id": "s17", "agent": "vera", "type": "handoff", "name": "→ Forge: bug · label contrast 3.9:1 in dark", "start": 675200, "dur": 200, "cost": 0.0, "tokens": 0},
        {"id": "s18", "agent": "forge", "type": "llm", "name": "Fix bar.tsx contrast · re-run tests", "start": 675600, "dur": 24000, "cost": 0.07, "tokens": 11800, "ctx": 9400,
         "ponytail": {"task": "Contrast fix", "cost": 0.07, "tokens": 11800, "time": "24s", "reused": ["--text-2 token"], "new_lines": 0, "reuse_lines": 2, "tests": "41/41 + 28 e2e", "skipped": "No new token: existing --text-2 passes 4.5:1", "ladder": "reuse (one line)"}},
        {"id": "s19", "agent": "vera", "type": "tool", "name": "playwright: retest → 28/28 pass", "start": 716000, "dur": 51000, "cost": 0.12, "tokens": 17900},
        {"id": "s20", "agent": "forge", "type": "approval", "name": "Open PR #211 on af-demo/commerce", "start": 768000, "dur": 0, "cost": 0.0, "tokens": 0, "gate": True},
        {"id": "s21", "agent": "echo", "type": "llm", "name": "Draft newsletter + #launch note (send gated)", "start": 770000, "dur": 52000, "cost": 0.19, "tokens": 26100},
        {"id": "s22", "agent": "mira", "type": "tool", "name": "github.issues.create ×3 follow-ups", "start": 823000, "dur": 9000, "cost": 0.02, "tokens": 2900},
        {"id": "s23", "agent": "atlas", "type": "llm", "name": "Summarise run · write session note · hand off to Sentinel", "start": 972000, "dur": 29000, "cost": 0.14, "tokens": 23500},
    ],
    "approval": {
        "agent": "forge", "action": "github.pr.create", "level": 3,
        "title": "feat(home): Top genres widget from Chinook revenue",
        "repo": "af-demo/commerce", "branch": "af/top-genres-widget → main",
        "diff": "+368 −4 across 6 files", "checks": "lint ✓ · 41 unit ✓ · 28 e2e ✓ · Lighthouse a11y 98",
        "risk": "Low. New component on the home page behind a feature flag. Only app/page.tsx touched (+6).",
    },
}

OUTPUTS = [
    {"kind": "report", "title": "Revenue by genre & country", "by": "dex", "detail": "Dashboard + PDF · 6 charts · ground-truth checked", "file": "outputs/report.pdf", "status": "ready",
     "preview": {"genres": [["Rock", 826.65], ["Latin", 382.14], ["Metal", 261.36], ["Alternative & Punk", 241.56], ["TV Shows", 93.53]],
                 "countries": [["USA", 523.06], ["Canada", 303.96], ["France", 195.10], ["Brazil", 190.10], ["Germany", 156.48]],
                 "prices": [["Our store (Chinook)", "$0.99", "chinook.Track.UnitPrice"], ["iTunes Store", "$1.29", "apple.com/itunes"], ["Amazon Music", "$1.29", "amazon.com/music"], ["Bandcamp", "$1.00+ (artist-set)", "bandcamp.com"]]}},
    {"kind": "pr", "title": "#211 feat(home): Top genres widget", "by": "forge", "detail": "af-demo/commerce · +368 −4 · 6 files · checks green", "file": "github.com/af-demo/commerce/pull/211", "status": "awaiting merge (you)"},
    {"kind": "doc", "title": "PRD · Top genres widget", "by": "mira", "detail": "1 page · 9 acceptance criteria", "file": "vault/prd/top-genres-widget.md", "status": "ready"},
    {"kind": "doc", "title": "Widget spec + tokens", "by": "iris", "detail": "States: loading, empty, error · light + dark", "file": "vault/design/top-genres-spec.md", "status": "ready"},
    {"kind": "email", "title": "Newsletter: \"What our listeners love\"", "by": "echo", "detail": "To: owner inbox (demo) · 182 words", "file": "gmail draft r-7731", "status": "approved · sent 10:52"},
    {"kind": "slack", "title": "#launch: Top genres is live behind a flag", "by": "echo", "detail": "Slack message · 3 lines + PR link", "file": "slack draft", "status": "awaiting approval"},
    {"kind": "file", "title": "revenue-q.csv", "by": "dex", "detail": "412 invoices → 24 genre × country rows", "file": "outputs/revenue-q.csv", "status": "ready"},
    {"kind": "file", "title": "revenue-q.xlsx", "by": "dex", "detail": "3 sheets: genres, countries, pricing", "file": "outputs/revenue-q.xlsx", "status": "ready"},
    {"kind": "ticket", "title": "#212 Genre label contrast in dark mode", "by": "vera", "detail": "Closed by #211", "file": "github.com/af-demo/commerce/issues/212", "status": "closed"},
    {"kind": "ticket", "title": "#213 Test a $1.29 price on Rock catalogue", "by": "mira", "detail": "Follow-up from pricing research", "file": "github.com/af-demo/commerce/issues/213", "status": "open"},
    {"kind": "ticket", "title": "#214 Localise widget for FR + pt-BR", "by": "mira", "detail": "France + Brazil = 17% of revenue", "file": "github.com/af-demo/commerce/issues/214", "status": "open"},
]

MEMORY = {
    "stack": [
        {"layer": "Vault", "lib": "basic-memory-compatible Markdown", "path": "~/AgentFactoryVault", "note": "Open in Obsidian. Wikilinks, frontmatter, tags."},
        {"layer": "Extraction + recall", "lib": "mem0", "path": ".local/mem0", "note": "Facts extracted after every run, deduped, scored."},
        {"layer": "Vector store", "lib": "LanceDB", "path": ".local/lancedb", "note": "Embedded, file-based, no server."},
        {"layer": "Temporal graph", "lib": "Graphiti (optional)", "path": "off", "note": "Needs Neo4j/FalkorDB; enable later."},
    ],
    "notes": [
        {"path": "sessions/2026-12-11 top genres.md", "title": "Session · top genres widget", "tags": ["session"], "updated": "10:51",
         "body": "Goal: revenue insight + Top genres widget on the storefront.\n\nTeam: [[agents/atlas]], [[agents/dex]], [[agents/forge]], [[agents/vera]], [[agents/sentinel]].\n\nDecisions: [[decisions/ranked-bars-not-donut]].\n\nPRD: [[prd/top-genres-widget]]. Research: [[research/track-pricing]].\n\nOutcome: PR #211 opened, newsletter approved 10:52. Sentinel watching until Dec 18."},
        {"path": "prd/top-genres-widget.md", "title": "PRD · top genres widget", "tags": ["prd"], "updated": "10:35",
         "body": "Problem: visitors don't discover the catalogue's strongest genres.\n\nGiven the home page loads, when revenue data is available, then show the top 5 genres within 200 ms.\n\nData from [[agents/dex]] over [[projects/chinook-db]]. Constraints from [[people/manjunatha]]: dense, no modals."},
        {"path": "research/track-pricing.md", "title": "Research · track pricing", "tags": ["research"], "updated": "10:37",
         "body": "iTunes Store: $1.29 for most new tracks.\nAmazon Music: $1.29 typical.\nBandcamp: artist-set, $1 minimum common.\n\nOur price: $0.99 (Chinook). Follow-up ticket #213."},
        {"path": "decisions/ranked-bars-not-donut.md", "title": "Decision · ranked bars", "tags": ["decision"], "updated": "10:40",
         "body": "Iris proposed a donut; Forge argued ranked bars (readable on 375px, no layout shift). [[agents/atlas]] chose bars.\n\nRelated: [[incidents/2026-11-cls-regression]]."},
        {"path": "incidents/2026-11-cls-regression.md", "title": "Incident · CLS regression", "tags": ["incident"], "updated": "Nov 28",
         "body": "Hero carousel without reserved height caused CLS 0.21 on [[projects/commerce-fork]].\n\nLesson stored for [[agents/forge]]: reserve height for async lists."},
        {"path": "projects/commerce-fork.md", "title": "Project · commerce fork", "tags": ["project"], "updated": "Dec 02",
         "body": "Fork of vercel/commerce (MIT). Next.js App Router, pnpm. Data from [[projects/chinook-db]]. Owner: [[people/manjunatha]]."},
        {"path": "projects/chinook-db.md", "title": "Project · Chinook DB", "tags": ["project", "data"], "updated": "Dec 02",
         "body": "Public sample DB (SQLite). 11 tables, 412 invoices, 59 customers, 3,503 tracks. Read-only; mirror allowed."},
        {"path": "people/manjunatha.md", "title": "Manjunatha", "tags": ["person"], "updated": "Dec 09",
         "body": "Owner. Prefers dense dashboards, dark mode, no modals. Approves merges and emails personally."},
        {"path": "agents/forge.md", "title": "Agent · Forge", "tags": ["agent"], "updated": "10:51",
         "body": "Coding agent. Learned: lint before PR (v5), reserve height for async lists ([[incidents/2026-11-cls-regression]])."},
        {"path": "agents/dex.md", "title": "Agent · Dex", "tags": ["agent"], "updated": "10:38", "body": "Data/SQL. Verifies totals with a second query (v3). Works on [[projects/chinook-db]]."},
        {"path": "agents/atlas.md", "title": "Agent · Atlas", "tags": ["agent"], "updated": "10:51", "body": "Manager. Owns budget and approvals."},
        {"path": "agents/vera.md", "title": "Agent · Vera", "tags": ["agent"], "updated": "10:46", "body": "QA. Always test 375px + dark (v4)."},
        {"path": "agents/sentinel.md", "title": "Agent · Sentinel", "tags": ["agent"], "updated": "10:53", "body": "Monitor. Checkpoints every cycle."},
    ],
    "agent_memories": [
        {"agent": "forge", "fact": "Reserve height for async-loaded lists to avoid CLS", "source": "run_5a10 · Nov 28", "score": 0.94, "recalled": 7},
        {"agent": "forge", "fact": "Commerce fork uses pnpm; never run npm install", "source": "run_4f02 · Nov 19", "score": 0.91, "recalled": 12},
        {"agent": "dex", "fact": "Chinook revenue = SUM(UnitPrice × Quantity) on InvoiceLine, not Invoice.Total per line", "source": "run_3b77 · Nov 14", "score": 0.93, "recalled": 9},
        {"agent": "dex", "fact": "Owner wants money rounded to 2 dp and USD shown explicitly", "source": "chat · Dec 03", "score": 0.87, "recalled": 4},
        {"agent": "vera", "fact": "Owner checks mobile dark mode first", "source": "chat · Dec 04", "score": 0.86, "recalled": 4},
        {"agent": "mira", "fact": "Owner rejects PRDs longer than one page", "source": "chat · Dec 02", "score": 0.9, "recalled": 5},
        {"agent": "echo", "fact": "Newsletters under 200 words, no emoji", "source": "approval note · Nov 30", "score": 0.85, "recalled": 2},
        {"agent": "atlas", "fact": "Always ask before merging, DB writes or any email", "source": "brief · today", "score": 0.99, "recalled": 3},
    ],
}

DATA = {
    "store": {"engine": "SQLite", "path": ".local/factory.db", "size": "18.4 MB", "tables": 14},
    "sources": [
        {"name": "Chinook sample DB", "type": "sql", "detail": "sqlite · data/demo/chinook.sqlite · 11 tables", "mode": "read-only · mirror allowed", "sync": "on demand", "items": "15,607 rows", "status": "ok"},
        {"name": "af-demo/commerce", "type": "github", "detail": "Fork of vercel/commerce (MIT) · main", "mode": "read + PR (approval)", "sync": "webhook on push", "items": "412 files", "status": "ok"},
        {"name": "Public web", "type": "web", "detail": "bandcamp.com · apple.com · amazon.com", "mode": "fetch during runs", "sync": "on demand", "items": "23 pages cached", "status": "ok"},
        {"name": "Watched folder", "type": "folder", "detail": "~/AgentFactory/inbox", "mode": "auto-index", "sync": "on change", "items": "37 files", "status": "ok"},
        {"name": "Gmail / Drive", "type": "google", "detail": "OAuth not connected", "mode": "drafts only", "sync": "every 15 min", "items": "—", "status": "off"},
        {"name": "Slack", "type": "slack", "detail": "#launch · bot token not set", "mode": "post with approval", "sync": "—", "items": "—", "status": "off"},
    ],
    "watched": [
        {"name": "label-contracts-2025.pdf", "kind": "PDF", "size": "2.1 MB", "chunks": 84, "state": "indexed"},
        {"name": "royalty-rates.xlsx", "kind": "Excel", "size": "312 KB", "chunks": 41, "state": "indexed"},
        {"name": "customer-survey-q3.csv", "kind": "CSV", "size": "96 KB", "chunks": 18, "state": "indexed · 59 emails redacted"},
        {"name": "brand-guidelines.docx", "kind": "Word", "size": "4.4 MB", "chunks": 52, "state": "indexed"},
        {"name": "storefront-hero.png", "kind": "Image", "size": "1.2 MB", "chunks": 1, "state": "captioned + indexed"},
        {"name": "pricing-notes.md", "kind": "Markdown", "size": "8 KB", "chunks": 6, "state": "indexing…"},
    ],
    "syncs": [
        {"source": "Watched folder", "cron": "inotify (on change)", "last": "10:58", "next": "on change", "result": "+1 file"},
        {"source": "af-demo/commerce", "cron": "webhook", "last": "10:49", "next": "on push", "result": "+6 files"},
        {"source": "Vault → LanceDB", "cron": "*/10 * * * *", "last": "11:00", "next": "11:10", "result": "+18 chunks"},
        {"source": "Gmail / Drive", "cron": "*/15 * * * *", "last": "—", "next": "paused", "result": "not connected"},
        {"source": "Trace retention purge", "cron": "0 3 * * *", "last": "03:00", "next": "03:00", "result": "deleted 41 traces > 90 d"},
    ],
    "lancedb": {
        "path": ".local/lancedb", "size": "212 MB", "embedder": "bge-small-en-v1.5 · local · 384 d", "alt": "switchable to provider embeddings in Settings",
        "tables": [
            {"name": "vault_notes", "rows": 4_812, "updated": "11:00"},
            {"name": "agent_memories", "rows": 1_284, "updated": "10:51"},
            {"name": "files_inbox", "rows": 2_270, "updated": "10:58"},
            {"name": "repo_code", "rows": 9_406, "updated": "10:49"},
            {"name": "web_cache", "rows": 611, "updated": "10:40"},
        ],
        "p50_ms": 7, "p95_ms": 19,
    },
    "redaction": {
        "engine": "Presidio (PII) + detect-secrets",
        "before": "Customer 1: Luís Gonçalves <luisg@embraer.com.br>, +55 (12) 3923-5555, Av. Brigadeiro Faria Lima 2170, São José dos Campos.\nSTRIPE_SECRET_KEY=sk_live_51Hx9…Qz",
        "after": "Customer 1: [PERSON_1] <[EMAIL_1]>, [PHONE_1], [ADDRESS_1], São José dos Campos.\nSTRIPE_SECRET_KEY=[SECRET_1]",
        "stats": [{"k": "Emails", "v": 59}, {"k": "Phones", "v": 58}, {"k": "Names", "v": 67}, {"k": "Secrets", "v": 2}],
        "note": "Redaction runs before any text reaches the model provider. Originals stay on this PC.",
    },
    "retention": {"traces_days": 90, "traces_count": 1_942, "oldest": "Sep 13", "next_purge": "Dec 12 03:00", "memories": "kept forever (vault + LanceDB)", "outputs": "kept"},
}

SCHEDULES = {
    "triggers": [
        {"name": "Sentinel launch watch", "agent": "sentinel", "type": "schedule", "spec": "*/30 * * * * · until Dec 18", "next": "11:30", "last": "11:00 ✓", "enabled": True},
        {"name": "Push to main → re-test widget", "agent": "vera", "type": "webhook", "spec": "POST /hooks/commerce", "next": "on event", "last": "10:49 ✓", "enabled": True},
        {"name": "Weekly revenue digest", "agent": "dex", "type": "schedule", "spec": "0 9 * * MON", "next": "Mon 09:00", "last": "Dec 08 ✓", "enabled": True},
        {"name": "Ad-hoc data questions", "agent": "dex", "type": "email", "spec": "insights@af-demo.dev", "next": "on email", "last": "—", "enabled": False},
        {"name": "Ask the factory", "agent": "atlas", "type": "chat", "spec": "Factory chat", "next": "on message", "last": "10:51", "enabled": True},
    ],
    "monitor": {
        "agent": "sentinel", "started": "Dec 11 10:53", "ends": "Dec 18 10:53", "progress": 0.03,
        "checks": 104, "incidents": 1, "checkpoint": "#96 · 11:00:04", "heartbeat": "12s ago", "pid": 48213,
        "events": [
            {"t": "11:00", "kind": "ok", "msg": "Check #104 · p75 LCP 1.7 s · 0 new error classes"},
            {"t": "10:30", "kind": "warn", "msg": "TypeError in top-genres/feed.tsx (3 events) → issue #215 filed, Forge assigned"},
            {"t": "08:14", "kind": "info", "msg": "PC woke from sleep · process restarted · resumed from checkpoint #95 (no checks lost)"},
            {"t": "Dec 10 23:30", "kind": "ok", "msg": "Nightly memory compaction · 18 facts merged into vault"},
        ],
        "series": [1.8, 1.7, 1.9, 1.8, 1.7, 2.3, 2.1, 1.8, 1.7, 1.7, 1.6, 1.7],
    },
}

FLEET = {
    "agents": [
        {"name": "Storefront growth team", "version": "v7", "agents": 9, "trigger": "webhook + schedule", "health": "healthy", "runs7d": 31, "success": 0.97, "cost7d": 9.84, "last": "11:00"},
        {"name": "Issue triage + fix PRs", "version": "v12", "agents": 3, "trigger": "webhook", "health": "healthy", "runs7d": 88, "success": 0.93, "cost7d": 14.20, "last": "10:52"},
        {"name": "Competitor monitor", "version": "v4", "agents": 2, "trigger": "schedule", "health": "healthy", "runs7d": 1, "success": 1.0, "cost7d": 0.71, "last": "Dec 08"},
        {"name": "Chinook SQL analyst", "version": "v3", "agents": 1, "trigger": "chat + email", "health": "degraded", "runs7d": 14, "success": 0.79, "cost7d": 3.12, "last": "Dec 10"},
        {"name": "Support reply drafter", "version": "v2", "agents": 2, "trigger": "email", "health": "paused", "runs7d": 0, "success": 0.0, "cost7d": 0.0, "last": "Dec 01"},
    ],
    "versions": [
        {"v": "v7", "when": "Dec 11 10:53", "score": 0.89, "note": "Recall past CLS regression", "current": True},
        {"v": "v5", "when": "Dec 11 10:31", "score": 0.84, "note": "Lint before PR", "current": False},
        {"v": "v4", "when": "Dec 11 10:29", "score": 0.79, "note": "Mobile + dark matrix", "current": False},
        {"v": "v3", "when": "Dec 11 10:27", "score": 0.72, "note": "Second-query verification", "current": False},
    ],
    "templates": [
        {"name": "Issue triage → fix PR", "agents": ["manager", "coding", "qa"], "desc": "Labels new issues, reproduces, opens a tested PR.", "uses": "1.2k"},
        {"name": "Competitor intel weekly", "agents": ["research", "pm"], "desc": "Tracks pricing, launches and hiring; emails a digest.", "uses": "860"},
        {"name": "AI software company", "agents": ["manager", "pm", "designer", "coding", "qa", "monitor"], "desc": "CEO agent hires a full product team for a feature.", "uses": "640"},
        {"name": "SQL analyst", "agents": ["data"], "desc": "Answers questions over SQL with read-only creds.", "uses": "1.9k"},
        {"name": "Support drafter", "agents": ["support", "manager"], "desc": "Drafts replies from docs, escalates billing.", "uses": "1.1k"},
        {"name": "Outbound SDR", "agents": ["sales", "research"], "desc": "Researches leads, drafts emails, waits for approval.", "uses": "430"},
        {"name": "Browser operator", "agents": ["browser"], "desc": "Fills forms and pulls reports from web apps.", "uses": "520"},
        {"name": "Uptime + error watch", "agents": ["monitor"], "desc": "Long-running checks with checkpointed recovery.", "uses": "980"},
    ],
}

M = 1_000_000

BUDGET = {
    "cap": 1000 * M, "used": 184.3 * M, "per_call_ceiling": 64_000, "model_context": 128_000,
    "phases": [
        {"name": "Build phase", "pool": 500 * M, "used": 184.3 * M, "window": "now → Dec 18 23:59", "active": True,
         "rules": "Dev, testing, evals and demos. No daily cap; thresholds still email you at 80% and stop at 100%."},
        {"name": "Normal governor", "pool": 500 * M, "used": 0, "window": "from Dec 19 · untouched until then", "active": False,
         "rules": "10% reserve (50M), daily allowance 4.9M over 90 days, per-brief and per-agent slices, downshift at 80%."},
    ],
    "reserve": 50 * M, "daily_allowance": 4.9 * M, "today": 5.91 * M,
    "brief": {"slice": 6.0 * M, "used": 2.41 * M},
    "thresholds": [
        {"at": 0.5, "action": "Note in daily email digest"},
        {"at": 0.8, "action": "Email owner · downshift (smaller contexts, fewer debate rounds, slower schedules)"},
        {"at": 0.95, "action": "Pause non-critical schedules · only approvals and monitors run"},
        {"at": 1.0, "action": "Hard stop · reserve used only for monitors you mark critical"},
    ],
    "slices": [
        {"name": "This brief: Top genres widget", "slice": 6.0 * M, "used": 2.41 * M},
        {"name": "Issue triage + fix PRs", "slice": 40 * M, "used": 22.8 * M},
        {"name": "Storefront growth team (deployed)", "slice": 30 * M, "used": 11.2 * M},
        {"name": "Competitor monitor", "slice": 8 * M, "used": 1.9 * M},
        {"name": "Chinook SQL analyst", "slice": 12 * M, "used": 7.4 * M},
    ],
    "agents": [
        {"agent": "forge", "slice": 1.6 * M, "used": 0.71 * M}, {"agent": "scout", "slice": 0.6 * M, "used": 0.31 * M},
        {"agent": "iris", "slice": 0.5 * M, "used": 0.24 * M}, {"agent": "mira", "slice": 0.4 * M, "used": 0.19 * M},
        {"agent": "dex", "slice": 0.5 * M, "used": 0.16 * M}, {"agent": "vera", "slice": 0.6 * M, "used": 0.29 * M},
        {"agent": "hal", "slice": 0.4 * M, "used": 0.13 * M}, {"agent": "rhea", "slice": 0.3 * M, "used": 0.09 * M},
        {"agent": "atlas", "slice": 0.6 * M, "used": 0.21 * M}, {"agent": "echo", "slice": 0.2 * M, "used": 0.05 * M},
        {"agent": "sentinel", "slice": 0.3 * M, "used": 0.03 * M},
    ],
    "burn": {"days": ["Dec 1", "", "", "", "Dec 5", "", "", "", "", "Dec 10", "Dec 11"], "plan": [26.3] * 11,
             "actual": [8.1, 19.6, 27.2, 16.8, 31.4, 14.2, 15.0, 17.9, 9.8, 18.4, 5.9]},
    "downshifts": [
        {"t": "Dec 11 10:47", "who": "forge", "what": "Context 96k → compacted to 38k (rolling summary of earlier turns)", "saved": 58_000},
        {"t": "Dec 11 10:36", "who": "scout", "what": "Retrieval top-8 chunks instead of 3 full pages", "saved": 71_000},
        {"t": "Dec 11 10:33", "who": "atlas", "what": "Handoff payloads in TOON instead of JSON", "saved": 9_400},
        {"t": "Dec 05 18:02", "who": "factory", "what": "Brief slice hit 80% → Sentinel interval 30 → 60 min, debate rounds 3 → 1 · emailed you", "saved": 1_400_000},
    ],
    "savings": [
        {"how": "Prompt caching", "saved": 512_000, "note": "41% of input tokens were cache hits"},
        {"how": "Retrieval (LanceDB) instead of full docs", "saved": 1_910_000, "note": "top-8 chunks, avg 3.1k tokens"},
        {"how": "Rolling compaction", "saved": 220_000, "note": "summaries at 48k context"},
        {"how": "Prompt compression (LLMLingua-2)", "saved": 140_000, "note": "tool outputs and logs only"},
        {"how": "TOON for structured payloads", "saved": 61_000, "note": "vs JSON, same fields"},
        {"how": "Ponytail on coding agents", "saved": 88_000, "note": "≈45% fewer output tokens on Forge"},
    ],
    "calls": [
        {"agent": "forge", "what": "Implement widget", "ctx": 38_200, "cached": 24_100},
        {"agent": "iris", "what": "Widget spec", "ctx": 21_400, "cached": 9_800},
        {"agent": "scout", "what": "Pricing summary", "ctx": 14_900, "cached": 3_200},
        {"agent": "mira", "what": "PRD", "ctx": 12_600, "cached": 8_400},
        {"agent": "forge", "what": "Contrast fix", "ctx": 9_400, "cached": 7_900},
        {"agent": "rhea", "what": "Critique", "ctx": 8_100, "cached": 2_600},
    ],
}

SESSION = {
    "id": "ses_7f3a2c",
    "title": "Top genres widget + revenue report",
    "started": "Dec 11, 10:12 IST",
    "budget": BUDGET,
    "brief": BRIEF,
    "team": {"agents": AGENTS, "edges": EDGES, "not_hired": NOT_HIRED},
    "blueprint": BLUEPRINT,
    "build": {"log": [{"t": t, "level": lvl, "src": src, "msg": msg} for t, lvl, src, msg in BUILD_LOG], "ladder": PERMISSION_LADDER},
    "evals": EVALS,
    "trace": TRACE,
    "outputs": OUTPUTS,
    "memory": MEMORY,
    "data": DATA,
    "schedules": SCHEDULES,
    "fleet": FLEET,
}
