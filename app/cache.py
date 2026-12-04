"""Optional Redis cache for the rendered current-policy payload.

The cache is best effort: an unreachable Redis never breaks the endpoint, it
only means the value is recomputed from PostgreSQL. When REDIS_URL is unset a
no-op cache is used, which is the default for local runs and tests.
"""

from __future__ import annotations

import json
from typing import Any

from .config import get_settings


class PolicyCache:
    def get_json(self, key: str) -> dict[str, Any] | None:
        return None

    def set_json(self, key: str, payload: dict[str, Any], ttl: int) -> None:
        return None


class NullPolicyCache(PolicyCache):
    pass


class RedisPolicyCache(PolicyCache):
    def __init__(self, url: str) -> None:
        import redis

        self._client = redis.Redis.from_url(url, decode_responses=True)

    def get_json(self, key: str) -> dict[str, Any] | None:
        try:
            raw = self._client.get(key)
        except Exception:  # pragma: no cover - fail open on cache outages
            return None
        if not raw:
            return None
        try:
            return json.loads(raw)
        except ValueError:  # pragma: no cover - poisoned entry
            return None

    def set_json(self, key: str, payload: dict[str, Any], ttl: int) -> None:
        try:
            self._client.set(key, json.dumps(payload, ensure_ascii=False), ex=max(ttl, 1))
        except Exception:  # pragma: no cover - fail open on cache outages
            return None


def get_policy_cache() -> PolicyCache:
    url = get_settings().redis_url
    if not url:
        return NullPolicyCache()
    return RedisPolicyCache(url)
