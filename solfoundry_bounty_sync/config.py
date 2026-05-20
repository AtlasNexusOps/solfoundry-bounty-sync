from __future__ import annotations

import logging
from functools import lru_cache

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="SOLFOUNDRY_", extra="ignore")

    github_token: SecretStr | None = None
    github_repos: list[str] = Field(default_factory=lambda: ["SolFoundry/solfoundry"])
    github_labels_any: list[str] = Field(default_factory=lambda: ["bounty", "T1", "T2", "T3"])
    github_webhook_secret: SecretStr | None = None

    solfoundry_api_url: AnyHttpUrl | None = None
    solfoundry_api_token: SecretStr | None = None
    dry_run: bool = True

    poll_limit: int = 50
    database_url: str = "sqlite:///./solfoundry_bounty_sync.db"

    # Retry / resilience
    max_retries: int = 3
    retry_delay_seconds: float = 1.0

    @field_validator("github_repos", mode="before")
    @classmethod
    def _validate_repos(cls, v: object) -> list[str]:
        """Accept JSON string or list, reject malformed repo names."""
        import json as _json

        repos: list[str]
        if isinstance(v, str):
            try:
                repos = _json.loads(v)
            except _json.JSONDecodeError:
                repos = [r.strip() for r in v.split(",") if r.strip()]
        elif isinstance(v, list):
            repos = v
        else:
            repos = []
        validated: list[str] = []
        for repo in repos:
            repo = repo.strip()
            if repo.count("/") != 1 or repo.startswith("/") or repo.endswith("/"):
                logger.warning("Skipping malformed repo '%s' – expected owner/name format", repo)
                continue
            validated.append(repo)
        return validated


@lru_cache
def load_settings() -> Settings:
    return Settings()
