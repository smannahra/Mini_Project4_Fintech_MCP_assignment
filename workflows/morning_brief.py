"""
Morning Intelligence Brief Workflow (WF-01).

Pulls live data from GitHub and PostgreSQL and asks Claude to produce
a structured daily engineering brief.
"""
from __future__ import annotations
import json

from mcp import github_tools, db_tools
from workflows.base import BaseWorkflow


class MorningBriefWorkflow(BaseWorkflow):
    name = "morning_brief"

    def execute(self) -> str:
        prs    = github_tools.get_open_prs(self.mcp, self.config.GITHUB_REPO)
        issues = github_tools.get_priority_issues(self.mcp, self.config.GITHUB_REPO)
        alerts = db_tools.get_overnight_alerts()

        prs_str    = json.dumps(prs,    indent=2) if prs    else "No data returned from github_pull_requests"
        issues_str = json.dumps(issues, indent=2) if issues else "No data returned from github_issues"
        alerts_str = json.dumps(alerts, indent=2) if alerts else "No data returned from db_tools"

        prompt = self._load_prompt("morning_brief.txt").format(
            prs=prs_str,
            issues=issues_str,
            alerts=alerts_str,
        )

        return self.mcp.ask(prompt)
