"""AC4: anonymous consent history becomes visible by member_id after bind."""

from __future__ import annotations

from uuid import UUID

import pytest
from sqlalchemy import text

from app.privacy import repository, service
from app.privacy.service import PrivacyError

CONSENT_ENDPOINT = "/api/mini/privacy/consents"
STATUS_ENDPOINT = "/api/mini/privacy/consent-status"


def _agree(client, headers, version: str = "v1.0"):
    return client.post(
        CONSENT_ENDPOINT,
        json={"policy_version": version, "action": "agree", "scene": "first_launch"},
        headers=headers,
    )


def test_ac4_bind_makes_anonymous_consents_queryable_by_member(
    client, db, seed_policy, anonymous_headers, member_headers, member_id, openid_hash
):
    seed_policy("v1.0")
    created = _agree(client, anonymous_headers).json()

    before = client.get(STATUS_ENDPOINT, headers=member_headers).json()
    assert before["identity"]["member_id"] == str(member_id)
    assert before["latest_agreed_version"] is None
    assert before["need_reconsent"] is True

    result = service.bind_consents_to_member(db, openid_hash, member_id)

    assert result["linked_consents"] == 1
    assert result["member_id"] == str(member_id)

    rows = repository.list_consents(db, member_id=member_id)
    assert [str(row.id) for row in rows] == [created["id"]]
    assert rows[0].openid_hash == openid_hash
    assert rows[0].member_id is None

    after = client.get(STATUS_ENDPOINT, headers=member_headers).json()
    assert after["latest_agreed_version"] == "v1.0"
    assert after["last_consent"]["policy_version"] == "v1.0"
    assert after["need_reconsent"] is False


def test_bind_is_idempotent_and_keeps_one_binding(
    client, db, seed_policy, anonymous_headers, member_id, openid_hash
):
    seed_policy("v1.0")
    _agree(client, anonymous_headers)

    first = service.bind_consents_to_member(db, openid_hash, member_id)
    second = service.bind_consents_to_member(db, openid_hash, member_id)

    assert first["linked_consents"] == second["linked_consents"] == 1
    bindings = db.execute(text("select count(*) from privacy_consent_bindings")).scalar_one()
    assert bindings == 1

    rows = repository.list_consents(db, member_id=member_id)
    assert len(rows) == 1


def test_bind_rejects_malformed_openid_hash(db, member_id):
    with pytest.raises(PrivacyError) as excinfo:
        service.bind_consents_to_member(db, "not-a-sha256-digest", member_id)

    assert excinfo.value.code == "INVALID_OPENID_HASH"
    assert excinfo.value.status_code == 400


def test_member_view_ignores_other_openids(client, db, seed_policy, anonymous_headers, member_id, openid_hash):
    seed_policy("v1.0")
    _agree(client, anonymous_headers)

    service.bind_consents_to_member(db, openid_hash, member_id)
    other_member = UUID("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")
    assert repository.list_consents(db, member_id=other_member) == []
