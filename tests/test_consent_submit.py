"""POST /api/mini/privacy/consents: validation, withdrawal and AC2."""

from __future__ import annotations

from datetime import timedelta

from app.privacy.models import utcnow

ENDPOINT = "/api/mini/privacy/consents"


def _submit(client, headers, **overrides):
    payload = {"policy_version": "v1.0", "action": "agree", "scene": "first_launch"}
    payload.update(overrides)
    return client.post(ENDPOINT, json=payload, headers=headers)


def test_ac2_consent_for_draft_version_returns_422(client, seed_policy, anonymous_headers, consent_count):
    seed_policy("v2.0", status="draft")

    response = _submit(client, anonymous_headers, policy_version="v2.0")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "POLICY_VERSION_NOT_PUBLISHED"
    assert consent_count() == 0


def test_consent_for_unknown_version_returns_422(client, seed_policy, anonymous_headers, consent_count):
    seed_policy("v1.0")

    response = _submit(client, anonymous_headers, policy_version="v9.9")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "POLICY_VERSION_UNKNOWN"
    assert consent_count() == 0


def test_consent_for_future_effective_version_returns_422(client, seed_policy, anonymous_headers):
    seed_policy("v1.1", effective_at=utcnow() + timedelta(days=1))

    response = _submit(client, anonymous_headers, policy_version="v1.1")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "POLICY_VERSION_NOT_EFFECTIVE"


def test_withdraw_returns_limited_mode_next_step(client, seed_policy, anonymous_headers):
    seed_policy("v1.0")

    response = _submit(client, anonymous_headers, action="withdraw", scene="settings")

    assert response.status_code == 201
    body = response.json()
    assert body["action"] == "withdraw"
    assert body["next_step"] == "limited_mode"
    assert body["member_id"] is None
    assert len(body["openid_hash"]) == 64


def test_agree_returns_none_next_step_and_records_client_info(client, seed_policy, anonymous_headers):
    seed_policy("v1.0")

    response = _submit(
        client,
        anonymous_headers,
        client_info={"sdk_version": "3.4.5", "model": "fictional-device"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["next_step"] == "none"
    assert body["scene"] == "first_launch"

    status_body = client.get("/api/mini/privacy/consent-status", headers=anonymous_headers).json()
    assert status_body["last_consent"]["client_info"] == {
        "sdk_version": "3.4.5",
        "model": "fictional-device",
    }


def test_authenticated_consent_stores_member_id(client, seed_policy, member_headers, member_id):
    seed_policy("v1.0")

    response = _submit(client, member_headers)

    assert response.status_code == 201
    assert response.json()["member_id"] == str(member_id)


def test_missing_credential_returns_401(client, seed_policy, consent_count):
    seed_policy("v1.0")

    response = _submit(client, {})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "MISSING_OPENID_TOKEN"
    assert consent_count() == 0


def test_invalid_action_is_rejected_by_schema(client, seed_policy, anonymous_headers, consent_count):
    seed_policy("v1.0")

    response = _submit(client, anonymous_headers, action="accept")

    assert response.status_code == 422
    assert consent_count() == 0


def test_openid_is_never_stored_in_clear_text(client, seed_policy, anonymous_headers, openid, db):
    from sqlalchemy import text

    seed_policy("v1.0")
    _submit(client, anonymous_headers)

    rows = db.execute(text("select openid_hash from privacy_consents")).scalars().all()
    assert rows and all(row != openid for row in rows)
    assert all(len(row) == 64 for row in rows)
