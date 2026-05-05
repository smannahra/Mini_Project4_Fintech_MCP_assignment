"""
Incident Triage Workflow (WF-02).

Triggered during a live incident. Chains 4 data calls to diagnose
the probable cause and recommend an action.

Output: A JSON dict matching the IncidentReport schema below.
"""
from __future__ import annotations
import json
import sys
from typing import TypedDict

from mcp import github_tools, db_tools
from workflows.base import BaseWorkflow


class IncidentReport(TypedDict):
    """The exact JSON schema your workflow must return."""
    service:             str
    error_rate_now:      float    # errors/second in last 5 min
    error_rate_30min_avg: float   # errors/second averaged over 30 min
    likely_cause:        str      # Claude's inference (1–2 sentences)
    recent_deploys:      list[str]  # list of "sha: message" strings
    recommended_action:  str      # specific next step
    escalate:            bool     # True if on-call should be paged


# Fallback returned when parsing fails or a critical error occurs
ESCALATE_FALLBACK: IncidentReport = {
    "service":              "unknown",
    "error_rate_now":       -1.0,
    "error_rate_30min_avg": -1.0,
    "likely_cause":         "Triage workflow failed — see stderr for details",
    "recent_deploys":       [],
    "recommended_action":   "Page on-call immediately — automated triage unavailable",
    "escalate":             True,
}


class IncidentTriageWorkflow(BaseWorkflow):
    name = "incident_triage"

    def execute(self, service_name: str = "payments") -> IncidentReport:
        """
        Chain 4 data calls, ask Claude to triage, return a structured IncidentReport.

        Args:
            service_name: The microservice being investigated (e.g. 'payments')
        """
        # 1. Collect data — each call is independent; failures use empty/default values
        try:
            error_rate_30min = db_tools.get_error_rate(service_name, window_minutes=30)
        except Exception as exc:
            print(f"[incident_triage] get_error_rate(30min) error: {exc}", file=sys.stderr)
            error_rate_30min = {}

        try:
            commits = github_tools.search_recent_commits(
                self.mcp, self.config.GITHUB_REPO, service_name, hours=4
            )
        except Exception as exc:
            print(f"[incident_triage] search_recent_commits error: {exc}", file=sys.stderr)
            commits = []

        try:
            issues = github_tools.get_priority_issues(
                self.mcp, self.config.GITHUB_REPO, labels=["bug", service_name]
            )
        except Exception as exc:
            print(f"[incident_triage] get_priority_issues error: {exc}", file=sys.stderr)
            issues = []

        try:
            error_rate_5min = db_tools.get_error_rate(service_name, window_minutes=5)
        except Exception as exc:
            print(f"[incident_triage] get_error_rate(5min) error: {exc}", file=sys.stderr)
            error_rate_5min = {}

        # 2. Fill prompt template — use replace() to avoid conflict with JSON braces
        prompt = (
            self._load_prompt("incident_triage.txt")
            .replace("{service_name}",      service_name)
            .replace("{error_rate_30min}",  json.dumps(error_rate_30min, indent=2))
            .replace("{commits}",           json.dumps(commits, indent=2))
            .replace("{issues}",            json.dumps(issues, indent=2))
            .replace("{error_rate_5min}",   json.dumps(error_rate_5min, indent=2))
        )

        # 3. Ask Claude and parse the JSON response
        raw = self.mcp.ask(prompt)
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            print(f"[incident_triage] Claude returned malformed JSON:\n{raw}", file=sys.stderr)
            fallback = dict(ESCALATE_FALLBACK)
            fallback["service"] = service_name
            fallback["likely_cause"] = "Claude returned malformed JSON"
            return fallback
