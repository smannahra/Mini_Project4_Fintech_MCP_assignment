# CLAUDE.md — FinTrack MCP Engineering Intelligence Platform

## System Description

The FinTrack MCP Engineering Intelligence Platform is a Claude-powered operational intelligence tool built for the FinTrack backend engineering team. It connects to live data sources (GitHub and PostgreSQL) via the Model Context Protocol (MCP) and automates two high-value engineering workflows: a daily morning brief that surfaces open PRs, priority issues, and overnight database anomalies before standup, and a real-time incident triage report that chains error-rate metrics with recent deploy history to help on-call engineers diagnose service degradations within seconds. The platform is designed for engineering leads and on-call engineers who need structured, data-driven summaries without manually querying multiple systems.

---

## MCP Server Registry

| Server     | URL                            | Access    | Owner           |
|------------|--------------------------------|-----------|-----------------|
| github-mcp | https://api.github.com/mcp/sse | Read-only | Platform team   |
| pg-mcp     | https://mcp.postgres.io/sse    | Read-only | Data/Infra team |

---

## Workflows

### WF-01: Morning Intelligence Brief

**Trigger:** `python main.py --workflow morning-brief`

**What it does:** Runs once each morning to give the engineering team a structured overview of what needs attention before standup. It fetches open pull requests awaiting review, open P0/P1 priority issues, and services that had elevated error rates overnight from the production database. This data is injected into a prompt template and passed to Claude, which synthesises a concise markdown report.

**MCP tools called (in order):**
1. `github_pull_requests` — via `github_tools.get_open_prs()` — fetches open, non-draft PRs older than 1 day
2. `github_issues` — via `github_tools.get_priority_issues()` — fetches open issues labelled P0 or P1
3. `db_tools.get_overnight_alerts()` — returns services with elevated error rates 00:00–07:00 UTC

**Output:** A markdown string with exactly four section headers:
- `## PRs_NEEDING_REVIEW` — list of PRs with number, title, author, days open, review count
- `## OPEN_P0_P1` — list of issues with number, title, priority, assignee, days open
- `## OVERNIGHT_DB_ALERTS` — list of services with error rate, baseline, and % increase
- `## ACTION_ITEMS` — exactly 3 bullet points, most urgent first

---

### WF-02: Incident Triage

**Trigger:** `python main.py --workflow incident-triage --service <name>`

**What it does:** Triggered during a live incident for a named microservice. Chains four data calls to build a picture of the current error rate, recent deployments to that service, and open bug issues. This data is passed to Claude via a structured prompt, and Claude returns a JSON triage report identifying the likely cause, recommended action, and whether on-call should be paged.

**MCP tools called (in order):**
1. `db_tools.get_error_rate(service, window_minutes=30)` — 30-minute baseline error rate
2. `github_commits` — via `github_tools.search_recent_commits()` — commits to `services/{service}/` in last 4 hours
3. `github_issues` — via `github_tools.get_priority_issues(labels=["bug", service])` — open bug issues
4. `db_tools.get_error_rate(service, window_minutes=5)` — current 5-minute snapshot

**Output:** A JSON dict matching this exact schema:

```json
{
  "service":              "string — name of the service",
  "error_rate_now":       "float  — errors/second in last 5 min",
  "error_rate_30min_avg": "float  — errors/second averaged over 30 min",
  "likely_cause":         "string — Claude's inference, 1-2 sentences",
  "recent_deploys":       ["string — 'sha: message' for each recent commit"],
  "recommended_action":   "string — specific next step for on-call engineer",
  "escalate":             "bool   — true if error_rate_now > 3x error_rate_30min_avg"
}
```

If Claude returns malformed JSON, the workflow returns `ESCALATE_FALLBACK` with `escalate=True`.

---

## Architecture Rules

1. **All tokens via environment variables only — NEVER hardcode credentials.** All API keys, tokens, and connection strings must be read from `.env` via `config.py`. Hardcoded credentials will be rejected in code review.

2. **Every MCP tool call must be logged via `audit.log()`.** The `AuditLogger` in `mcp/audit.py` writes a JSONL entry for every tool call, recording the tool name, SHA-256 hash of the input, status, and duration. This is the governance record.

3. **No PII flows through any prompt — use aggregated data only.** Service names, error rates, and GitHub usernames are permitted. Customer names, transaction IDs, email addresses, and any personally identifiable information must never appear in a prompt or log entry.

4. **All MCP tool call failures must degrade gracefully — never propagate exceptions to the caller.** Every tool wrapper must catch exceptions and return a safe empty value (`[]` or `{}`). Workflows must continue with partial data rather than crash.

5. **Prompt templates must be loaded from `prompts/` via `_load_prompt()` — never inline prompt text in workflow code.** This keeps prompts auditable, version-controlled, and editable without touching Python source files.

---

## Prompt Templates

### morning_brief.txt

```
You are the FinTrack Engineering Intelligence Assistant. Your role is to produce a concise, actionable daily brief for the FinTrack backend engineering team based on live data from GitHub and the production database.

## LIVE DATA

### Pull Requests Needing Review
{prs}

### Open P0/P1 Issues
{issues}

### Overnight Database Alerts (00:00–07:00 UTC)
{alerts}

## OUTPUT INSTRUCTIONS

Produce a report with EXACTLY these four section headers in this order:

## PRs_NEEDING_REVIEW
For each PR list: number, title, author, days open, review count. One PR per line.
If the data says "No data returned from github_pull_requests", write exactly that.

## OPEN_P0_P1
For each issue list: number, title, priority, assignee, days open. P0 issues before P1.
If the data says "No data returned from github_issues", write exactly that.

## OVERNIGHT_DB_ALERTS
For each alert list: service name, error rate, baseline rate, and % increase. Most severe first.
If the data says "No data returned from db_tools", write exactly that.

## ACTION_ITEMS
Write EXACTLY 3 bullet points — the three most urgent actions the team must take today. Most urgent first.

## RULES
- Use the exact section headers shown above (## PRs_NEEDING_REVIEW etc.)
- No PII, no customer names, no raw SQL queries
- Be direct and specific — this brief is read by engineers who need to act immediately
- Do not add any text before ## PRs_NEEDING_REVIEW or after the third ACTION_ITEMS bullet
```

---

### incident_triage.txt

```
You are the FinTrack Incident Triage System. A live incident is in progress for the {service_name} service. Your job is to analyse the data below and return a structured triage report.

## INCIDENT DATA

### Service Under Investigation
{service_name}

### Error Rate — Last 30 Minutes (baseline window)
{error_rate_30min}

### Error Rate — Last 5 Minutes (current snapshot)
{error_rate_5min}

### Recent Commits (last 4 hours, services/{service_name}/)
{commits}

### Open Bug Issues for this Service
{issues}

## INSTRUCTIONS

Analyse the data above and determine:
1. Whether there is an active spike (compare error_rate_now vs error_rate_30min_avg)
2. Whether any recent commit is the likely cause
3. The recommended immediate action
4. Whether on-call should be paged (escalate=true if error_rate_now > 3x error_rate_30min_avg)

Return ONLY a JSON object matching this exact schema — no preamble, no explanation, no markdown code blocks:

{
  "service": "<service name>",
  "error_rate_now": <float, errors/second from the 5-minute window>,
  "error_rate_30min_avg": <float, errors/second from the 30-minute window>,
  "likely_cause": "<1-2 sentences inferring the probable cause>",
  "recent_deploys": ["<sha: message>", ...],
  "recommended_action": "<specific next step for the on-call engineer>",
  "escalate": <true if error_rate_now > 3x error_rate_30min_avg, else false>
}

Return ONLY the JSON object. No text before it, no text after it, no markdown.
```
