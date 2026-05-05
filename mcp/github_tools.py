"""
GitHub MCP Tool Wrappers.

Each function wraps one or more GitHub MCP tool calls, handles errors
gracefully (returning [] on failure), and logs every call via AuditLogger.

The caller (workflow code) should never see an exception from this module.
"""
from __future__ import annotations
import sys
import time
from datetime import datetime, timezone, timedelta
from typing import TYPE_CHECKING

from mcp.audit import AuditLogger

if TYPE_CHECKING:
    from mcp.client import MCPClient


_audit = AuditLogger()


def get_open_prs(mcp: "MCPClient", repo: str, min_age_days: int = 1) -> list[dict]:
    """
    Fetch open, non-draft pull requests older than min_age_days.

    Args:
        mcp:          The MCPClient context (use mcp.call())
        repo:         GitHub repo in 'owner/repo' format
        min_age_days: Only return PRs open for at least this many days

    Returns:
        List of dicts with: number, title, author, days_open, review_count.
        Returns [] on any error.
    """
    tool_input = {"repo": repo, "state": "open"}
    start = time.monotonic()
    status = "success"
    try:
        raw = mcp.call("github_pull_requests", tool_input)
        prs = raw.get("pull_requests", []) if isinstance(raw, dict) else []
        now = datetime.now(timezone.utc)
        result = []
        for pr in prs:
            if pr.get("draft"):
                continue
            created_at = datetime.fromisoformat(pr["created_at"].replace("Z", "+00:00"))
            days_open = (now - created_at).days
            if days_open < min_age_days:
                continue
            result.append({
                "number":       pr["number"],
                "title":        pr["title"],
                "author":       pr["user"]["login"],
                "days_open":    days_open,
                "review_count": len(pr.get("reviews", [])),
            })
        return result
    except Exception as exc:
        status = "error"
        print(f"[github_tools] get_open_prs error: {exc}", file=sys.stderr)
        return []
    finally:
        _audit.log(
            workflow="github_tools",
            tool="github_pull_requests",
            tool_input=tool_input,
            status=status,
            duration_ms=int((time.monotonic() - start) * 1000),
        )


def get_priority_issues(
    mcp: "MCPClient",
    repo: str,
    labels: list[str] | None = None,
) -> list[dict]:
    """
    Fetch open issues matching any of the given labels.

    Args:
        mcp:    The MCPClient context
        repo:   GitHub repo in 'owner/repo' format
        labels: List of label names to filter by (default: ['P0', 'P1'])

    Returns:
        List of dicts with: number, title, priority, assignee, days_open.
        Sorted by priority (P0 first), then by days_open descending.
        Returns [] on any error.
    """
    if labels is None:
        labels = ["P0", "P1"]
    tool_input = {"repo": repo, "labels": labels, "state": "open"}
    start = time.monotonic()
    status = "success"
    try:
        raw = mcp.call("github_issues", tool_input)
        issues = raw.get("issues", []) if isinstance(raw, dict) else []
        now = datetime.now(timezone.utc)
        result = []
        for issue in issues:
            issue_label_names = {lbl["name"] for lbl in issue.get("labels", [])}
            matched = [lbl for lbl in labels if lbl in issue_label_names]
            if not matched:
                continue
            created_at = datetime.fromisoformat(issue["created_at"].replace("Z", "+00:00"))
            days_open = (now - created_at).days
            assignee_obj = issue.get("assignee")
            assignee = assignee_obj["login"] if assignee_obj else "unassigned"
            result.append({
                "number":    issue["number"],
                "title":     issue["title"],
                "priority":  matched[0],
                "assignee":  assignee,
                "days_open": days_open,
            })
        result.sort(key=lambda x: (x["priority"], -x["days_open"]))
        return result
    except Exception as exc:
        status = "error"
        print(f"[github_tools] get_priority_issues error: {exc}", file=sys.stderr)
        return []
    finally:
        _audit.log(
            workflow="github_tools",
            tool="github_issues",
            tool_input=tool_input,
            status=status,
            duration_ms=int((time.monotonic() - start) * 1000),
        )


def search_recent_commits(
    mcp: "MCPClient",
    repo: str,
    service: str,
    hours: int = 4,
) -> list[dict]:
    """
    Find commits touching files under services/{service}/ in the last N hours.

    Args:
        mcp:     The MCPClient context
        repo:    GitHub repo in 'owner/repo' format
        service: Service name (e.g. 'payments' → looks in services/payments/')
        hours:   How many hours back to search

    Returns:
        List of dicts with: sha_short, author, message, timestamp, files_changed.
        Returns [] on any error.
    """
    tool_input = {"repo": repo, "path": f"services/{service}/"}
    start = time.monotonic()
    status = "success"
    try:
        raw = mcp.call("github_commits", tool_input)
        commits = raw.get("commits", []) if isinstance(raw, dict) else []
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        result = []
        for commit in commits:
            date_str = commit["commit"]["author"]["date"].replace("Z", "+00:00")
            timestamp = datetime.fromisoformat(date_str)
            if timestamp < cutoff:
                continue
            result.append({
                "sha_short":     commit["sha"][:7],
                "author":        commit["author"]["login"],
                "message":       commit["commit"]["message"].splitlines()[0],
                "timestamp":     timestamp.isoformat(),
                "files_changed": len(commit.get("files", [])),
            })
        return result
    except Exception as exc:
        status = "error"
        print(f"[github_tools] search_recent_commits error: {exc}", file=sys.stderr)
        return []
    finally:
        _audit.log(
            workflow="github_tools",
            tool="github_commits",
            tool_input=tool_input,
            status=status,
            duration_ms=int((time.monotonic() - start) * 1000),
        )
