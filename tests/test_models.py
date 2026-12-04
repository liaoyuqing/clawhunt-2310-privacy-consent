"""Schema guarantees: shared columns, constraints and enum checks."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.privacy.models import utcnow

SHARED_COLUMNS = {"id", "org_id", "site_id", "created_at", "created_by", "updated_at", "deleted_at"}
BUSINESS_TABLES = ("privacy_policy_versions", "privacy_consents", "privacy_consent_bindings")


def test_every_business_table_has_the_shared_columns(pg_engine):
    inspector = inspect(pg_engine)
    for table in BUSINESS_TABLES:
        columns = {column["name"] for column in inspector.get_columns(table)}
        assert SHARED_COLUMNS <= columns, f"{table} is missing shared columns"


def test_consent_table_column_types(pg_engine):
    inspector = inspect(pg_engine)
    columns = {column["name"]: column for column in inspector.get_columns("privacy_consents")}

    assert columns["member_id"]["nullable"] is True
    assert columns["openid_hash"]["nullable"] is True
    assert str(columns["client_info"]["type"]).upper() == "JSONB"
    assert columns["consented_at"]["type"].timezone is True

    checks = {check["name"] for check in inspector.get_check_constraints("privacy_consents")}
    assert {
        "ck_privacy_consents_action",
        "ck_privacy_consents_scene",
        "ck_privacy_consents_openid_hash_len",
    } <= checks

    uniques = {constraint["name"] for constraint in inspector.get_unique_constraints("privacy_consent_bindings")}
    assert "uq_privacy_consent_bindings_openid_member" in uniques


def test_policy_version_columns_and_unique_version(pg_engine):
    inspector = inspect(pg_engine)
    columns = {column["name"]: column for column in inspector.get_columns("privacy_policy_versions")}

    assert columns["summary"]["type"].length == 300
    assert columns["status"]["nullable"] is False
    uniques = {
        constraint["name"] for constraint in inspector.get_unique_constraints("privacy_policy_versions")
    }
    assert "uq_privacy_policy_versions_version" in uniques


def test_database_rejects_summary_over_300_characters(pg_engine):
    with pytest.raises(DBAPIError):
        with pg_engine.begin() as connection:
            connection.execute(
                text(
                    "insert into privacy_policy_versions "
                    "(id, org_id, site_id, version, title, content_md, summary, effective_at, status) "
                    "values (:id, :org_id, :site_id, 'v3.0', 't', 'body', :summary, :effective_at, 'published')"
                ),
                {
                    "id": uuid4(),
                    "org_id": uuid4(),
                    "site_id": uuid4(),
                    "summary": "长" * 301,
                    "effective_at": utcnow(),
                },
            )


def test_database_rejects_unknown_action_and_scene(pg_engine):
    base = {
        "id": uuid4(),
        "org_id": uuid4(),
        "site_id": uuid4(),
        "openid_hash": "a" * 64,
        "policy_version": "v1.0",
        "effective_at": utcnow(),
    }
    statement = text(
        "insert into privacy_consents "
        "(id, org_id, site_id, openid_hash, policy_version, action, scene, consented_at) "
        "values (:id, :org_id, :site_id, :openid_hash, :policy_version, :action, 'settings', now())"
    )

    with pytest.raises(IntegrityError):
        with pg_engine.begin() as connection:
            connection.execute(statement, {**base, "action": "accept"})

    with pytest.raises(IntegrityError):
        with pg_engine.begin() as connection:
            connection.execute(
                text(
                    "insert into privacy_consents "
                    "(id, org_id, site_id, openid_hash, policy_version, action, scene, consented_at) "
                    "values (:id, :org_id, :site_id, :openid_hash, :policy_version, 'agree', :scene, now())"
                ),
                {**base, "scene": "ad_banner"},
            )
