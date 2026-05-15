from __future__ import annotations

import logging
import re

from .models import BountyRecord, BountyTier, GitHubIssue

logger = logging.getLogger(__name__)

# Matches T1/T2/T3 in various formats: "T1", "(T2)", "[T3]", "Tier 1", etc.
_TIER_RE = re.compile(r"\bT([123])\b", re.IGNORECASE)


def detect_tier(issue: GitHubIssue) -> BountyTier:
    """Detect bounty tier from title, labels, AND body.

    Priority: labels → title → body. The first match wins.
    """
    # Check labels first (most reliable)
    for label in issue.labels or []:
        match = _TIER_RE.search(label)
        if match:
            return BountyTier(f"T{match.group(1)}")

    # Check title
    match = _TIER_RE.search(issue.title)
    if match:
        return BountyTier(f"T{match.group(1)}")

    # Check body (fallback – some repos put tier info in the description)
    if issue.body:
        match = _TIER_RE.search(issue.body)
        if match:
            logger.debug("Tier detected from body for %s: T%s", issue.html_url, match.group(1))
            return BountyTier(f"T{match.group(1)}")

    return BountyTier.UNKNOWN


def issue_to_bounty(issue: GitHubIssue) -> BountyRecord:
    record = BountyRecord(
        source_id=f"{issue.repo}#{issue.number}",
        source_url=issue.html_url,
        repo=issue.repo,
        issue_number=issue.number,
        title=issue.title.strip(),
        description=(issue.body or "").strip(),
        tier=detect_tier(issue),
        labels=issue.labels,
        author=issue.author,
        metadata={
            "github_issue_id": issue.id,
            "github_state": issue.state,
            "github_created_at": issue.created_at.isoformat(),
            "github_updated_at": issue.updated_at.isoformat(),
        },
    )
    if record.tier == BountyTier.UNKNOWN:
        logger.info(
            "No tier detected for %s (repo=%s, labels=%s)",
            record.source_id,
            record.repo,
            record.labels,
        )
    return record
