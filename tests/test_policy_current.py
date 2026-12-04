"""GET /api/mini/privacy/policy/current."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.cache import PolicyCache, get_policy_cache
from app.main import app
from app.privacy.models import utcnow

ENDPOINT = "/api/mini/privacy/policy/current"


def test_returns_current_version_with_summary_and_html(client, seed_policy):
    seed_policy(
        "v1.0",
        content_md=(
            "# 隐私指引\n\n"
            "## 我们收集什么\n\n"
            "- 会员资料\n"
            "- 联系方式\n\n"
            "**重要**：不同意将进入受限模式。\n\n"
            "<script>alert(1)</script>"
        ),
    )

    response = client.get(ENDPOINT)

    assert response.status_code == 200
    body = response.json()
    assert body["version"] == "v1.0"
    assert body["summary"].startswith("我们更新了隐私指引")
    assert body["status"] == "published"
    effective_at = datetime.fromisoformat(body["effective_at"])
    assert effective_at.tzinfo is not None
    html = body["content_html"]
    assert "<h1>隐私指引</h1>" in html
    assert "<h2>我们收集什么</h2>" in html
    assert "<li>会员资料</li>" in html
    assert "<strong>重要</strong>" in html
    assert "<script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_ignores_published_version_that_is_not_effective_yet(client, seed_policy):
    seed_policy("v1.0")
    seed_policy("v1.1", effective_at=utcnow() + timedelta(days=3))

    body = client.get(ENDPOINT).json()

    assert body["version"] == "v1.0"


def test_404_when_only_drafts_exist(client, seed_policy):
    seed_policy("v2.0", status="draft")

    response = client.get(ENDPOINT)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NO_ACTIVE_POLICY"


class RecordingCache(PolicyCache):
    def __init__(self) -> None:
        self.store: dict[str, dict] = {}
        self.gets = 0
        self.sets = 0

    def get_json(self, key: str):
        self.gets += 1
        return self.store.get(key)

    def set_json(self, key: str, payload: dict, ttl: int) -> None:
        self.sets += 1
        self.store[key] = payload


def test_second_request_is_served_from_cache(client, seed_policy):
    seed_policy("v1.0")
    cache = RecordingCache()
    app.dependency_overrides[get_policy_cache] = lambda: cache

    first = client.get(ENDPOINT)
    second = client.get(ENDPOINT)

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert cache.sets == 1
    assert cache.gets == 2
