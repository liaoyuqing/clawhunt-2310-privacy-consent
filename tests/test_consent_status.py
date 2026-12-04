"""GET /api/mini/privacy/consent-status, including AC1."""

from __future__ import annotations

ENDPOINT = "/api/mini/privacy/consent-status"
CONSENT_ENDPOINT = "/api/mini/privacy/consents"


def _consent(client, headers, version: str, action: str = "agree", scene: str = "first_launch"):
    return client.post(
        CONSENT_ENDPOINT,
        json={"policy_version": version, "action": action, "scene": scene},
        headers=headers,
    )


def test_ac1_need_reconsent_turns_true_after_new_version_is_published(
    client, seed_policy, publish, anonymous_headers
):
    seed_policy("v1.0")
    assert _consent(client, anonymous_headers, "v1.0").status_code == 201

    before = client.get(ENDPOINT, headers=anonymous_headers).json()
    assert before["current_version"] == "v1.0"
    assert before["latest_agreed_version"] == "v1.0"
    assert before["need_reconsent"] is False
    assert before["required_action"] == "none"

    seed_policy("v1.1", status="draft")
    publish("v1.1")

    after = client.get(ENDPOINT, headers=anonymous_headers).json()
    assert after["current_version"] == "v1.1"
    assert after["latest_agreed_version"] == "v1.0"
    assert after["need_reconsent"] is True
    assert after["required_action"] == "agree"


def test_no_reconsent_when_latest_agree_matches_current_version(client, seed_policy, anonymous_headers):
    seed_policy("v1.1")
    _consent(client, anonymous_headers, "v1.1", scene="version_update")

    body = client.get(ENDPOINT, headers=anonymous_headers).json()

    assert body["need_reconsent"] is False
    assert body["latest_agreed_version"] == "v1.1"
    assert body["last_consent"]["scene"] == "version_update"


def test_never_consented_member_must_agree(client, seed_policy, member_headers):
    seed_policy("v1.0")

    body = client.get(ENDPOINT, headers=member_headers).json()

    assert body["identity"]["authenticated"] is True
    assert body["last_consent"] is None
    assert body["latest_agreed_version"] is None
    assert body["need_reconsent"] is True


def test_withdraw_requires_consent_again(client, seed_policy, anonymous_headers):
    seed_policy("v1.0")
    _consent(client, anonymous_headers, "v1.0")
    withdrawn = _consent(client, anonymous_headers, "v1.0", action="withdraw", scene="settings")
    assert withdrawn.status_code == 201

    body = client.get(ENDPOINT, headers=anonymous_headers).json()

    assert body["last_consent"]["action"] == "withdraw"
    assert body["latest_agreed_version"] == "v1.0"
    assert body["need_reconsent"] is True
