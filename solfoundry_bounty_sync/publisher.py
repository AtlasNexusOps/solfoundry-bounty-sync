from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Any

import httpx

from .models import BountyRecord, PublishResult

logger = logging.getLogger(__name__)

_RETRY_STATUSES = {429, 502, 503, 504}


def stable_payload_hash(record: BountyRecord) -> str:
    import json as _json
    return hashlib.sha256(
        _json.dumps(record.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()


class SolFoundryPublisher:
    def __init__(
        self,
        api_url: str | None,
        token: str | None,
        dry_run: bool = True,
        max_retries: int = 3,
        retry_delay: float = 1.0,
    ) -> None:
        self.api_url = str(api_url).rstrip("/") if api_url else None
        self.token = token
        self.dry_run = dry_run
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        # Shared client for connection reuse
        headers: dict[str, str] = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client: httpx.AsyncClient | None = None
        self._client_kwargs: dict[str, Any] = {
            "timeout": 30,
            "headers": headers,
        }

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(**self._client_kwargs)
        return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    async def publish(self, record: BountyRecord) -> PublishResult:
        if self.dry_run or not self.api_url:
            return PublishResult(status="dry_run", bounty_id=record.source_id, message="validated only")

        client = await self._ensure_client()
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = await client.post(
                    f"{self.api_url}/bounties",
                    json=record.model_dump(mode="json"),
                )
                if response.status_code in _RETRY_STATUSES:
                    wait = self.retry_delay * (2**attempt)
                    logger.warning(
                        "Publisher HTTP %d on attempt %d/%d, retrying in %.1fs",
                        response.status_code,
                        attempt + 1,
                        self.max_retries,
                        wait,
                    )
                    await asyncio.sleep(wait)
                    continue
                response.raise_for_status()
                data = response.json()
                logger.info("Published %s → bounty_id=%s", record.source_id, data.get("id", record.source_id))
                return PublishResult(
                    status="published",
                    bounty_id=str(data.get("id", record.source_id)),
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in _RETRY_STATUSES:
                    last_exc = exc
                    wait = self.retry_delay * (2**attempt)
                    logger.warning("HTTP %d, retry %d/%d", exc.response.status_code, attempt + 1, self.max_retries)
                    await asyncio.sleep(wait)
                    continue
                logger.error("Publish failed for %s: HTTP %d – %s", record.source_id, exc.response.status_code, exc.response.text[:200])
                return PublishResult(
                    status="error",
                    bounty_id=record.source_id,
                    message=f"HTTP {exc.response.status_code}",
                )
            except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                wait = self.retry_delay * (2**attempt)
                logger.warning("Network error (%s), retry %d/%d in %.1fs", type(exc).__name__, attempt + 1, self.max_retries, wait)
                await asyncio.sleep(wait)
        # Exhausted retries
        logger.error("Publish failed for %s after %d retries: %s", record.source_id, self.max_retries, last_exc)
        return PublishResult(status="error", bounty_id=record.source_id, message="exhausted retries")
