"""The openid credential must be server-issued; clients cannot mint one."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import text

from app.iam_stub import OPENID_TOKEN_HEADER, hash_openid

CONSENTS = "/api/mini/privacy/consents"
STATUS = "/api/mini/privacy/consent-status"
EXCHANGE = "/api/mini/auth/openid-exchange"

BODY = {"policy_version": "v1.0", "action": "agree", "scene": "first_launch"}


def _consent_count(db) -> int:
    return int(db.execute(text("select count(*) from privacy_consents")).scalar_one())


def _headers(token: str) -> dict[str, str]:
    return {OPENID_TOKEN_HEADER: token}


def test_exchange_then_consent_is_recorded(client, seed_policy, db):
    seed_policy()
    exchanged = client.post(EXCHANGE, json={"code": "fictional-login-code-0001"})
    assert exchanged.status_code == 200, exchanged.text
    token = exchanged.json()["openid_token"]
    assert token.startswith("oid.")

    response = client.post(CONSENTS, json=BODY, headers=_headers(token))
    assert response.status_code == 201, response.text
    assert response.json()["openid_hash"] == token.split(".")[1]
    assert _consent_count(db) == 1


def test_missing_credential_is_rejected_without_writing(client, seed_policy, db):
    seed_policy()
    response = client.post(CONSENTS, json=BODY)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "MISSING_OPENID_TOKEN"
    assert _consent_count(db) == 0


def test_consent_status_requires_the_same_credential(client, seed_policy):
    seed_policy()
    response = client.get(STATUS)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "MISSING_OPENID_TOKEN"


def test_forged_signature_is_rejected(client, seed_policy, db):
    seed_policy()
    openid_hash = hash_openid("attacker-chosen-openid")
    forged = f"oid.{openid_hash}.{uuid4().hex}"
    response = client.post(CONSENTS, json=BODY, headers=_headers(forged))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_OPENID_TOKEN"
    assert _consent_count(db) == 0


def test_relabelled_payload_is_rejected(client, seed_policy, openid_token, db):
    seed_policy()
    signature = openid_token.split(".")[2]
    swapped = "oid." + hash_openid("another-openid") + "." + signature
    response = client.post(CONSENTS, json=BODY, headers=_headers(swapped))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_OPENID_TOKEN"
    assert _consent_count(db) == 0


def test_short_login_code_is_rejected(client):
    response = client.post(EXCHANGE, json={"code": "short"})
    assert response.status_code == 422
