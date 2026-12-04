"""AC3: duplicate consent appends rows and the module has no UPDATE or DELETE.

The source scan covers app/ (the module itself). The SQL guard tests prove the
database rejects row changes even if application code ever tried one.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.privacy import service
from app.privacy.models import utcnow

APP_DIR = Path(__file__).resolve().parents[1] / "app"
ENDPOINT = "/api/mini/privacy/consents"

FORBIDDEN_PATTERNS = (
    r"\bUPDATE\s+privacy_consents\b",
    r"\bDELETE\s+FROM\s+privacy_consents\b",
    r"\bUPDATE\s+privacy_consent_bindings\b",
    r"\bDELETE\s+FROM\s+privacy_consent_bindings\b",
    r"\bupdate\s*\(\s*PrivacyConsent\b",
    r"\bdelete\s*\(\s*PrivacyConsent\b",
)


def _submit(client, headers, version: str = "v1.0", action: str = "agree"):
    return client.post(
        ENDPOINT,
        json={"policy_version": version, "action": action, "scene": "settings"},
        headers=headers,
    )


def test_duplicate_consent_appends_a_new_row(client, seed_policy, anonymous_headers, db):
    seed_policy("v1.0")

    first = _submit(client, anonymous_headers)
    second = _submit(client, anonymous_headers)

    assert first.status_code == second.status_code == 201
    assert first.json()["id"] != second.json()["id"]

    rows = db.execute(
        text("select policy_version, action from privacy_consents order by consented_at")
    ).all()
    assert len(rows) == 2
    assert rows[0].action == rows[1].action == "agree"


def test_consent_module_has_no_update_or_delete_dml():
    offenders: list[str] = []
    scanned: list[str] = []
    for path in sorted(APP_DIR.rglob("*.py")):
        scanned.append(str(path.relative_to(APP_DIR.parent)))
        content = path.read_text(encoding="utf-8")
        for pattern in FORBIDDEN_PATTERNS:
            for match in re.finditer(pattern, content, flags=re.IGNORECASE):
                offenders.append(f"{path.name}: {match.group(0)}")
    assert scanned, "no module files were scanned"
    assert offenders == []


def test_database_guard_rejects_row_update(pg_engine, client, seed_policy, anonymous_headers):
    seed_policy("v1.0")
    created = _submit(client, anonymous_headers).json()

    with pytest.raises(DBAPIError) as excinfo:
        with pg_engine.begin() as connection:
            connection.execute(
                text("UPDATE privacy_consents SET scene = 'settings' WHERE id = :consent_id"),
                {"consent_id": created["id"]},
            )

    assert "append-only" in str(excinfo.value)


def test_database_guard_rejects_row_delete(pg_engine, client, seed_policy, anonymous_headers):
    seed_policy("v1.0")
    _submit(client, anonymous_headers)

    with pytest.raises(DBAPIError) as excinfo:
        with pg_engine.begin() as connection:
            connection.execute(text("DELETE FROM privacy_consents"))

    assert "append-only" in str(excinfo.value)


def test_bindings_are_append_only_as_well(pg_engine, db, member_id, openid_hash):
    service.bind_consents_to_member(db, openid_hash, member_id)

    with pytest.raises(DBAPIError) as excinfo:
        with pg_engine.begin() as connection:
            connection.execute(
                text("UPDATE privacy_consent_bindings SET member_id = gen_random_uuid()")
            )

    assert "append-only" in str(excinfo.value)


def test_no_application_path_mutates_consent_rows(client, seed_policy, anonymous_headers, db):
    """A second consent never rewrites the first one, even across a member bind."""

    seed_policy("v1.0")
    created = _submit(client, anonymous_headers).json()
    service.bind_consents_to_member(db, created["openid_hash"], uuid.uuid4())
    _submit(client, anonymous_headers)

    rows = db.execute(text("select id, consented_at from privacy_consents order by consented_at")).all()
    assert len(rows) == 2
    assert rows[0].id == uuid.UUID(created["id"])
    assert rows[0].consented_at <= utcnow()
