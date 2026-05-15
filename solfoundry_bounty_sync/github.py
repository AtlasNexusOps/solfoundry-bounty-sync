from __future__ import annotations

import asyncio
import hmac
import logging
from hashlib import sha256
from typing import Any

import httpx

from .models import GitHubIssue

GITHUB_API = "https://api.github.com"

logger = logging.getLogger(__name__)

_RETRY_STATUSES = {429, 502, 503, 504}
_MAX_PER_PAGE = 100


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        base_url: str = GITHUB_API,
        max_retries: int = 3,
        retry_delay: float = 1.0,
    ) -> None:
        headers: dict[str, str] = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.client = httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            timeout=30,
        )

    async def close(self) -> None:
        await self.client.aclose()

    async def _request_with_retry(self, url: str, **kwargs: Any) -> httpx.Response:
        """GET with exponential backoff on rate-limit / transient server errors."""
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = await self.client.get(url, **kwargs)
                if response.status_code not in _RETRY_STATUSES:
                    response.raise_for_status()
                    return response
                # Respect GitHub Retry-After header on 429
                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After")
                    wait = float(retry_after) if retry_after else self.retry_delay * (2**attempt)
                    logger.warning("Rate limited (429). Waiting %.1fs before retry %d/%d", wait, attempt + 1, self.max_retries)
                else:
                    wait = self.retry_delay * (2**attempt)
                    logger.warning("HTTP %d on %s. Retry %d/%d after %.1fs", response.status_code, url, attempt + 1, self.max_retries, wait)
                await asyncio.sleep(wait)
                continue
            except httpx.HTTPStatusError as exc:
                # Non-retryable 4xx (except 429) → raise immediately
                if exc.response.status_code not in _RETRY_STATUSES:
                    raise
                last_exc = exc
                wait = self.retry_delay * (2**attempt)
                logger.warning("HTTP %d, retry %d/%d in %.1fs", exc.response.status_code, attempt + 1, self.max_retries, wait)
                await asyncio.sleep(wait)
            except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                wait = self.retry_delay * (2**attempt)
                logger.warning("Network error (%s), retry %d/%d in %.1fs", type(exc).__name__, attempt + 1, self.max_retries, wait)
                await asyncio.sleep(wait)
        raise last_exc  # type: ignore[misc]

    async def list_issues(
        self, repo: str, labels: list[str] | None = None, limit: int = 50
    ) -> list[GitHubIssue]:
        """Fetch open issues with pagination support.

        The *limit* parameter controls how many issues to retrieve across all pages,
        not just per-page. We page through results respecting GitHub's 100-issue cap.
        """
        params: dict[str, Any] = {
            "state": "open",
            "per_page": min(_MAX_PER_PAGE, limit),
            "sort": "updated",
        }
        if labels:
            params["labels"] = ",".join(labels)

        issues: list[GitHubIssue] = []
        page = 1
        while len(issues) < limit:
            paged_params = {**params, "page": page}
            response = await self._request_with_retry(f"/repos/{repo}/issues", params=paged_params)
            raw_items: list[dict[str, Any]] = response.json()

            if not raw_items:
                break  # No more pages

            for item in raw_items:
                if "pull_request" in item:
                    continue
                try:
                    issues.append(self._parse_issue(repo, item))
                except (KeyError, TypeError) as exc:
                    logger.warning("Skipping malformed issue in repo %s: %s", repo, exc)
                    continue

                if len(issues) >= limit:
                    break

            # If we got fewer than per_page, there are no more pages
            if len(raw_items) < params["per_page"]:
                break
            page += 1

        return issues[:limit]

    def _parse_issue(self, repo: str, raw: dict[str, Any]) -> GitHubIssue:
        return GitHubIssue(
            id=raw["id"],
            number=raw["number"],
            repo=repo,
            title=raw["title"],
            body=raw.get("body") or "",
            state=raw["state"],
            labels=[label["name"] for label in raw.get("labels", [])],
            author=raw.get("user", {}).get("login", "unknown"),
            html_url=raw["html_url"],
            created_at=raw["created_at"],
            updated_at=raw["updated_at"],
        )


def verify_github_signature(secret: str, body: bytes, signature: str | None) -> bool:
    if not signature or not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def parse_webhook_issue(repo_full_name: str, payload: dict[str, Any]) -> GitHubIssue | None:
    """Parse a webhook payload into a GitHubIssue, skipping PRs.

    Uses a throwaway client only for _parse_issue (no API calls involved).
    """
    issue_data = payload.get("issue")
    if not issue_data or "pull_request" in issue_data:
        return None
    # Use a static helper – no client needed for parsing
    return _parse_issue_static(repo_full_name, issue_data)


def _parse_issue_static(repo: str, raw: dict[str, Any]) -> GitHubIssue:
    """Stateless issue parser – same logic as GitHubClient._parse_issue."""
    return GitHubIssue(
        id=raw["id"],
        number=raw["number"],
        repo=repo,
        title=raw["title"],
        body=raw.get("body") or "",
        state=raw["state"],
        labels=[label["name"] for label in raw.get("labels", [])],
        author=raw.get("user", {}).get("login", "unknown"),
        html_url=raw["html_url"],
        created_at=raw["created_at"],
        updated_at=raw["updated_at"],
    )
