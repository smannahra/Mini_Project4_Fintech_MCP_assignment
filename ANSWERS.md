# ANSWERS.md — MCP Engineering Intelligence Platform
## Mini Project MCP-INTEL-01 | Week 5

---

## Section A — MCP Concepts

### Q1: What is the difference between a MCP tool call and a regular API call? Why does it matter that Claude decides which tool to call, rather than you hardcoding it?

A regular API call is hardcoded by the developer — you specify the exact endpoint, parameters, and sequence upfront. An MCP tool call instead exposes a menu of tools to Claude, which decides what to call based on context. In real-world scenarios, most tasks require more than one tool call, and the right sequence depends on what earlier calls return. This is the core of agentic workflows — Claude adapts its tool-calling decisions dynamically rather than following a fixed script.

---

### Q2: When Claude Code sends a tool call to the GitHub MCP server, what does the request look like as a JSON object? Sketch the structure for a call that fetches open issues labelled 'P0'.

When Claude Code sends a tool call to the GitHub MCP server, it wraps the request as a structured JSON object containing the tool name and input parameters. For fetching open P0 issues, the structure would be:

```json
{
  "tool": "github_issues",
  "input": {
    "repo": "owner/repo",
    "state": "open",
    "labels": ["P0"]
  }
}
```

In `mcp/client.py`, the `call()` method builds a directive prompt telling Claude to invoke a specific tool with exact parameters, while `ask()` lets Claude decide autonomously. The Anthropic SDK then handles sending this to the connected MCP server via the beta `mcp-client-2025-04-04` API.

---

### Q3: Why must the GitHub PAT used in this project be read-only? What would be the blast radius if a write-enabled token was compromised and an attacker had access to Claude's MCP session?

The GitHub PAT must be read-only because this project only needs to fetch data — never modify it. Even without malicious intent, an agentic system like Claude could accidentally trigger write operations if given that permission. If a write-enabled token were compromised, an attacker with access to Claude's MCP session could push malicious code, delete branches, or modify CI/CD pipelines across all repositories. For a financial SaaS like FinTrack processing 4.2 million daily transactions under a 99.95% uptime SLA, this could be catastrophic for 800 enterprise banking clients.

---

## Section B — Code Comprehension

### Q4: What does BaseWorkflow.run() do before and after calling execute()? Why is this pattern useful for governance?

Before calling `execute()`, the `run()` method prints a start message and begins a performance timer. After `execute()` completes, it logs the elapsed time in milliseconds; if an exception occurs, it catches it, prints the error with timing, and re-raises it. This pattern is useful for governance because every workflow automatically gets consistent logging, timing, and error handling without each developer needing to implement it themselves. It creates a reliable audit trail of workflow execution and ensures no workflow can silently fail.

---

### Q5: What fields should every audit log entry contain? Why is 'input_hash' recorded instead of the raw input?

Every audit log entry must contain six fields: timestamp (ISO 8601 UTC), workflow name, tool name, input_hash, status, and duration_ms. The `input_hash` field stores a SHA-256 hex digest of the tool input rather than the raw input because tool inputs may contain sensitive data like API tokens, database URLs, or query parameters. Logging raw inputs would create a plaintext file of credentials — a serious security risk. The hash still allows verification that the same inputs were used across calls, while being cryptographically irreversible.

---

### Q6: Why is the DB field named FINTRACK_PG_READ_URL specifically? What would you change if a query accidentally required write access?

The field is named `FINTRACK_PG_READ_URL` to make it explicitly clear that this connection string grants read-only access to the database — the name itself enforces intent. The connection string also uses a `readonly` database user, adding a second layer of protection at the database level. If a query accidentally required write access, you should create a separate `FINTRACK_PG_WRITE_URL` variable and use it only in that specific function, never exposing it to Claude's MCP session. This separation ensures that agentic tool calls can never accidentally modify live financial data.

---

## Section C — Design Thinking

### Q7: The incident_triage workflow chains 4 MCP calls in sequence: db_query → github_commits → github_code_search → db_query (second call). Why is the second DB query different from the first? What additional context does Claude have before making it?

The first DB query fetches a broad 30-minute error rate baseline — Claude has no context yet, so it casts a wide net. After seeing the error rate, then examining recent commits via GitHub, and searching for related bugs, Claude has built up a picture of what likely went wrong. The second DB query is then much more targeted — it checks the last 5 minutes specifically, informed by what the earlier calls revealed. This is identical to the EDA → targeted analysis pattern in data science: you explore broadly first, then drill down once you know what to look for.

---

### Q8: If the GitHub MCP server becomes unavailable mid-workflow, what should happen? Write pseudocode for a graceful degradation strategy that still returns a partial result.

If the GitHub MCP server becomes unavailable mid-workflow, the system should catch the error, log a warning, and continue with whatever data has already been collected rather than crashing entirely. Below is a graceful degradation strategy in pseudocode:

```
try:
    commits = github_tools.search_recent_commits(service)
except MCPUnavailableError:
    log warning to stderr: "GitHub MCP unavailable — skipping commits"
    commits = []   # empty, not None

try:
    issues = github_tools.get_priority_issues(service)
except MCPUnavailableError:
    log warning: "GitHub MCP unavailable — skipping issues"
    issues = []

# Always return partial result — never crash
return {
    "db_error_rate": db_result,      # we have this
    "recent_commits": commits,        # empty if GitHub down
    "priority_issues": issues,        # empty if GitHub down
    "warning": "GitHub data unavailable — partial result only",
    "escalate": True                  # when in doubt, escalate
}
```

The key principle is that each MCP call is wrapped independently in try/except, so one failure doesn't cascade. The workflow always returns whatever it collected, clearly flagging missing data and defaulting `escalate` to True when information is incomplete.
