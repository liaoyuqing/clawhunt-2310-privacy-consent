"""Runtime configuration read exclusively from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

DEFAULT_ORG_ID = "6f1d8b4e-2a3c-4a5e-9a71-3c5d7e9f1b20"
DEFAULT_SITE_ID = "0b7c2f61-8d4e-4a19-9c3b-5e6f7a8b9c01"


class ConfigurationError(RuntimeError):
    """Raised when a required environment variable is missing or malformed."""


def _env(name: str, default: str | None = None) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return default
    raw = raw.strip()
    return raw or default


def _as_uuid(value: str, name: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as exc:  # pragma: no cover - defensive
        raise ConfigurationError(f"{name} must be a UUID, got {value!r}") from exc


@dataclass(frozen=True)
class Settings:
    database_url: str
    org_id: UUID
    site_id: UUID
    iam_stub_secret: str
    redis_url: str | None
    policy_cache_ttl_seconds: int


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Build settings once per process; every value comes from the environment."""

    database_url = _env("DATABASE_URL")
    if not database_url:
        raise ConfigurationError("DATABASE_URL is required")
    if not database_url.startswith("postgresql"):
        raise ConfigurationError("DATABASE_URL must point at PostgreSQL")

    secret = _env("IAM_STUB_SECRET")
    if secret is None or len(secret) < 16:
        raise ConfigurationError("IAM_STUB_SECRET is required and must be at least 16 characters")

    ttl_raw = _env("POLICY_CACHE_TTL_SECONDS", "60")
    try:
        ttl = int(ttl_raw)
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive
        raise ConfigurationError("POLICY_CACHE_TTL_SECONDS must be an integer") from exc
    if ttl < 0:
        raise ConfigurationError("POLICY_CACHE_TTL_SECONDS must not be negative")

    return Settings(
        database_url=database_url,
        org_id=_as_uuid(_env("ORG_ID", DEFAULT_ORG_ID), "ORG_ID"),
        site_id=_as_uuid(_env("SITE_ID", DEFAULT_SITE_ID), "SITE_ID"),
        iam_stub_secret=secret,
        redis_url=_env("REDIS_URL"),
        policy_cache_ttl_seconds=ttl,
    )
