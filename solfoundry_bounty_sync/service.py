from __future__ import annotations

import logging

from .config import Settings
from .github import GitHubClient
from .mapper import issue_to_bounty
from .publisher import SolFoundryPublisher, stable_payload_hash
from .state import SyncState

logger = logging.getLogger(__name__)


async def sync_once(settings: Settings) -> dict[str, int]:
    """Run a single sync pass across all configured repos.

    Returns counters for scanned, skipped (deduplicated), published, and errored issues.
    """
    token = settings.github_token.get_secret_value() if settings.github_token else None
    sf_token = settings.solfoundry_api_token.get_secret_value() if settings.solfoundry_api_token else None
    github = GitHubClient(
        token=token,
        max_retries=settings.max_retries,
        retry_delay=settings.retry_delay_seconds,
    )
    state = SyncState(settings.database_url)
    publisher = SolFoundryPublisher(
        settings.solfoundry_api_url,
        sf_token,
        settings.dry_run,
        max_retries=settings.max_retries,
        retry_delay=settings.retry_delay_seconds,
    )
    counters: dict[str, int] = {"scanned": 0, "skipped": 0, "published": 0, "errors": 0}

    try:
        for repo in settings.github_repos:
            try:
                issues = await github.list_issues(repo, settings.github_labels_any, settings.poll_limit)
            except Exception as exc:
                logger.error("Failed to list issues for repo %s: %s", repo, exc)
                continue  # Skip this repo, continue with others

            logger.info("Repo %s: fetched %d issues", repo, len(issues))

            for issue in issues:
                counters["scanned"] += 1
                try:
                    record = issue_to_bounty(issue)
                except Exception as exc:
                    logger.error("Failed to map issue %s#%d: %s", issue.repo, issue.number, exc)
                    counters["errors"] += 1
                    continue

                digest = stable_payload_hash(record)
                if state.seen_same(record.source_id, digest):
                    counters["skipped"] += 1
                    continue

                try:
                    result = await publisher.publish(record)
                except Exception as exc:
                    logger.error("Publish threw for %s: %s", record.source_id, exc)
                    counters["errors"] += 1
                    # Still mark as seen so we don't loop on broken records
                    state.mark(record.source_id, digest, None)
                    continue

                if result.status == "error":
                    counters["errors"] += 1
                    logger.warning("Publish error for %s: %s", record.source_id, result.message)
                    state.mark(record.source_id, digest, None)
                    continue

                state.mark(record.source_id, digest, result.bounty_id)
                counters["published"] += 1

        return counters
    finally:
        await github.close()
        await publisher.close()
