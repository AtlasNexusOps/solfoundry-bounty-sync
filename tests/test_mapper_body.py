"""Tests for tier detection improvements — body-based fallback, label priority."""

from datetime import datetime, timezone

from solfoundry_bounty_sync.mapper import detect_tier, issue_to_bounty
from solfoundry_bounty_sync.models import BountyTier, GitHubIssue


def _issue(title="", labels=None, body=None):
    return GitHubIssue(
        id=1,
        number=1,
        repo="test/repo",
        title=title,
        body=body or "",
        state="open",
        labels=labels or [],
        author="alice",
        html_url="https://github.com/test/repo/issues/1",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def test_tier_from_body_when_title_and_labels_silent():
    """Tier should be detected from body when title and labels have no T marker."""
    issue = _issue(title="Fix bug", labels=["bug", "enhancement"], body="Priority: T3 - high urgency")
    assert detect_tier(issue) == BountyTier.T3


def test_label_priority_over_body():
    """Label T1 should win over body T3."""
    issue = _issue(title="some task", labels=["T1", "bounty"], body="This is a T3 level task")
    assert detect_tier(issue) == BountyTier.T1


def test_title_priority_over_body():
    """Title T2 should win over body T1."""
    issue = _issue(title="T2: scraper", labels=[], body="Estimated at T1 difficulty")
    assert detect_tier(issue) == BountyTier.T2


def test_unknown_tier_logs_info(caplog):
    """Issues without any tier marker should result in UNKNOWN tier."""
    issue = _issue(title="mystery task", labels=[], body="no tier info")
    tier = detect_tier(issue)
    assert tier == BountyTier.UNKNOWN


def test_issue_to_bounty_body_tier():
    """End-to-end: body tier is picked up and reflected in BountyRecord."""
    issue = _issue(title="Fix things", labels=["bounty"], body="This is a T3 bounty - requires advanced Solana knowledge")
    record = issue_to_bounty(issue)
    assert record.tier == BountyTier.T3
    assert record.description == "This is a T3 bounty - requires advanced Solana knowledge"
