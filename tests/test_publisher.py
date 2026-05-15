"""Tests for publisher retry and error handling."""

import pytest
import respx
from httpx import Response

from solfoundry_bounty_sync.models import BountyRecord, BountyTier
from solfoundry_bounty_sync.publisher import SolFoundryPublisher, stable_payload_hash


@pytest.fixture
def record():
    return BountyRecord(
        source_id="test/repo#1",
        source_url="https://github.com/test/repo/issues/1",
        repo="test/repo",
        issue_number=1,
        title="Test",
        description="",
        tier=BountyTier.T1,
        labels=["bounty"],
        author="alice",
        metadata={},
    )


@pytest.mark.asyncio
async def test_publish_retries_on_429(record):
    publisher = SolFoundryPublisher("https://api.example.com", "token", dry_run=False, max_retries=2, retry_delay=0.01)
    with respx.mock as mock:
        # First two calls return 429, third succeeds
        mock.post("https://api.example.com/bounties").mock(
            side_effect=[
                Response(429),
                Response(429),
                Response(200, json={"id": "bounty-99"}),
            ]
        )
        result = await publisher.publish(record)
    assert result.status == "published"
    assert result.bounty_id == "bounty-99"
    await publisher.close()


@pytest.mark.asyncio
async def test_publish_returns_error_on_exhausted_retries(record):
    publisher = SolFoundryPublisher("https://api.example.com", "token", dry_run=False, max_retries=2, retry_delay=0.01)
    with respx.mock as mock:
        mock.post("https://api.example.com/bounties").mock(return_value=Response(503))
        result = await publisher.publish(record)
    assert result.status == "error"
    assert "exhausted" in result.message
    await publisher.close()


@pytest.mark.asyncio
async def test_publish_dry_run_skips_post(record):
    publisher = SolFoundryPublisher("https://api.example.com", "token", dry_run=True)
    result = await publisher.publish(record)
    assert result.status == "dry_run"
    await publisher.close()


def test_stable_payload_hash_deterministic(record):
    h1 = stable_payload_hash(record)
    h2 = stable_payload_hash(record)
    assert h1 == h2
    record.title = "Changed"
    assert stable_payload_hash(record) != h1
