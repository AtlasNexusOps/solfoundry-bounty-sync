from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Header, HTTPException, Request

from .config import load_settings, Settings
from .github import parse_webhook_issue, verify_github_signature
from .mapper import issue_to_bounty
from .publisher import SolFoundryPublisher, stable_payload_hash
from .service import sync_once
from .state import SyncState

logger = logging.getLogger(__name__)

# Supported GitHub webhook actions for issue events
_ISSUE_ACTIONS = {"opened", "reopened", "edited", "labeled", "unlabeled"}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Startup/shutdown: configure logging."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    logger.info("SolFoundry Bounty Sync starting")
    yield
    logger.info("SolFoundry Bounty Sync shutting down")


app = FastAPI(title="SolFoundry Bounty Sync", version="0.2.0", lifespan=lifespan)


def _publisher_from_settings(settings: Settings) -> SolFoundryPublisher:
    sf_token = settings.solfoundry_api_token.get_secret_value() if settings.solfoundry_api_token else None
    return SolFoundryPublisher(
        settings.solfoundry_api_url,
        sf_token,
        settings.dry_run,
        max_retries=settings.max_retries,
        retry_delay=settings.retry_delay_seconds,
    )


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/stats")
def stats() -> dict[str, object]:
    settings = load_settings()
    state = SyncState(settings.database_url)
    return {"dry_run": settings.dry_run, "repos": settings.github_repos, **state.stats()}


@app.post("/sync")
async def sync() -> dict[str, int]:
    settings = load_settings()
    return await sync_once(settings)


@app.post("/webhooks/github")
async def github_webhook(
    request: Request,
    x_github_event: str = Header(default=""),
    x_hub_signature_256: str | None = Header(default=None),
) -> dict[str, str]:
    settings = load_settings()
    body = await request.body()

    # HMAC verification
    if settings.github_webhook_secret:
        secret = settings.github_webhook_secret.get_secret_value()
        if not verify_github_signature(secret, body, x_hub_signature_256):
            logger.warning("Webhook: invalid signature")
            raise HTTPException(status_code=401, detail="invalid signature")

    # Only process issue events with relevant actions
    if x_github_event != "issues":
        return {"status": "ignored", "reason": f"event={x_github_event}"}

    payload = await request.json()
    action = payload.get("action", "")
    if action not in _ISSUE_ACTIONS:
        logger.debug("Webhook: ignoring issue action '%s'", action)
        return {"status": "ignored", "reason": f"action={action}"}

    repo = payload.get("repository", {}).get("full_name")
    issue = parse_webhook_issue(repo, payload) if repo else None
    if not issue:
        return {"status": "ignored", "reason": "not an issue or missing repo"}

    record = issue_to_bounty(issue)
    digest = stable_payload_hash(record)
    state = SyncState(settings.database_url)

    if state.seen_same(record.source_id, digest):
        return {"status": "duplicate"}

    publisher = _publisher_from_settings(settings)
    try:
        result = await publisher.publish(record)
        if result.status == "published":
            state.mark(record.source_id, digest, result.bounty_id)
    finally:
        await publisher.close()

    return {"status": result.status, "bounty_id": result.bounty_id or ""}
