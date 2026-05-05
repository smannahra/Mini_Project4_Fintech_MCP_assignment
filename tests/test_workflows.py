"""
Integration tests for workflows.
Uses unittest.mock to avoid real API calls.
"""
import json
import pytest
from unittest.mock import MagicMock, patch

from workflows.morning_brief import MorningBriefWorkflow
from workflows.incident_triage import IncidentTriageWorkflow, ESCALATE_FALLBACK


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def mock_mcp():
    return MagicMock()


@pytest.fixture
def mock_config():
    cfg = MagicMock()
    cfg.GITHUB_REPO = "owner/repo"
    return cfg


# ── Test 1: Morning Brief structure ──────────────────────────────────────────

def test_morning_brief_structure(mock_mcp, mock_config):
    sample_prs = [
        {"number": 42, "title": "Fix timeout", "author": "alice", "days_open": 3, "review_count": 1}
    ]
    sample_issues = [
        {"number": 10, "title": "Payments crash", "priority": "P0", "assignee": "bob", "days_open": 2}
    ]
    sample_alerts = [
        {"service": "payments", "hour_utc": 3, "error_rate": 1.2, "baseline": 0.3, "delta_pct": 300.0}
    ]
    mock_response = (
        "## PRs_NEEDING_REVIEW\n"
        "#42 Fix timeout — alice — 3 days open — 1 review\n\n"
        "## OPEN_P0_P1\n"
        "#10 Payments crash — P0 — bob — 2 days open\n\n"
        "## OVERNIGHT_DB_ALERTS\n"
        "payments: 1.2 err/s (baseline 0.3, +300%)\n\n"
        "## ACTION_ITEMS\n"
        "- Investigate payments error spike immediately\n"
        "- Review and merge PR #42\n"
        "- Assign P0 issue #10 if unowned\n"
    )
    mock_mcp.ask.return_value = mock_response

    with patch("workflows.morning_brief.github_tools.get_open_prs", return_value=sample_prs), \
         patch("workflows.morning_brief.github_tools.get_priority_issues", return_value=sample_issues), \
         patch("workflows.morning_brief.db_tools.get_overnight_alerts", return_value=sample_alerts):
        workflow = MorningBriefWorkflow(mcp=mock_mcp, config=mock_config)
        result = workflow.execute()

    assert "## PRs_NEEDING_REVIEW" in result
    assert "## OPEN_P0_P1" in result
    assert "## OVERNIGHT_DB_ALERTS" in result
    assert "## ACTION_ITEMS" in result


# ── Test 2: Incident triage returns valid typed dict ─────────────────────────

def test_incident_triage_valid_json(mock_mcp, mock_config):
    sample_error_rate = {
        "service": "payments", "window_minutes": 30,
        "error_rate": 0.5, "baseline": 0.4,
        "requests_total": 10000, "errors_total": 50, "as_of": "2026-05-05T08:00:00+00:00",
    }
    valid_report = {
        "service": "payments",
        "error_rate_now": 2.1,
        "error_rate_30min_avg": 0.5,
        "likely_cause": "Recent deploy to payments service introduced a regression.",
        "recent_deploys": ["abc1234: Fix retry logic"],
        "recommended_action": "Roll back the last deploy to payments service.",
        "escalate": True,
    }
    mock_mcp.ask.return_value = json.dumps(valid_report)

    with patch("workflows.incident_triage.db_tools.get_error_rate", return_value=sample_error_rate), \
         patch("workflows.incident_triage.github_tools.search_recent_commits", return_value=[]), \
         patch("workflows.incident_triage.github_tools.get_priority_issues", return_value=[]):
        workflow = IncidentTriageWorkflow(mcp=mock_mcp, config=mock_config)
        result = workflow.execute(service_name="payments")

    required_keys = [
        "service", "error_rate_now", "error_rate_30min_avg",
        "likely_cause", "recent_deploys", "recommended_action", "escalate",
    ]
    for key in required_keys:
        assert key in result, f"Missing key: {key}"

    assert isinstance(result["service"], str)
    assert isinstance(result["error_rate_now"], float)
    assert isinstance(result["error_rate_30min_avg"], float)
    assert isinstance(result["likely_cause"], str)
    assert isinstance(result["recent_deploys"], list)
    assert isinstance(result["recommended_action"], str)
    assert isinstance(result["escalate"], bool)


# ── Test 3: Incident triage degrades gracefully on data failure ───────────────

def test_incident_triage_degraded(mock_mcp, mock_config):
    mock_mcp.ask.return_value = "not valid json {{{"

    with patch("workflows.incident_triage.db_tools.get_error_rate",
               side_effect=Exception("DB connection failed")), \
         patch("workflows.incident_triage.github_tools.search_recent_commits", return_value=[]), \
         patch("workflows.incident_triage.github_tools.get_priority_issues", return_value=[]):
        workflow = IncidentTriageWorkflow(mcp=mock_mcp, config=mock_config)
        result = workflow.execute(service_name="payments")

    assert isinstance(result, dict)
    assert result["escalate"] is True
    assert "service" in result
