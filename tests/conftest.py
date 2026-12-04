"""Test bootstrap.

The suite runs against a real PostgreSQL 16 database (pgvector build). It
never falls back to SQLite: the schema is created by ``alembic upgrade head``,
and every test starts from empty tables. Set TEST_DATABASE_URL to a scratch
PostgreSQL 16 database before running.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

ROOT = Path(__file__).resolve().parents[1]

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
if not TEST_DATABASE_URL:
    raise RuntimeError(
        "TEST_DATABASE_URL must point at a PostgreSQL 16 database; the suite refuses to run on SQLite"
    )
if not TEST_DATABASE_URL.startswith("postgresql"):
    raise RuntimeError("TEST_DATABASE_URL must be a postgresql+psycopg URL")

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("IAM_STUB_SECRET", "local-test-secret-0123456789abcdef")
os.environ.setdefault("POLICY_CACHE_TTL_SECONDS", "30")

from app.config import get_settings  # noqa: E402  (environment must be set first)
from app.iam_stub import (  # noqa: E402
    MEMBER_TOKEN_HEADER,
    OPENID_TOKEN_HEADER,
    StubIamGateway,
    hash_openid,
)
from app.privacy import service  # noqa: E402
from app.privacy.models import utcnow  # noqa: E402

TABLES = ("privacy_consents", "privacy_consent_bindings", "privacy_policy_versions")


@pytest.fixture(scope="session")
def pg_engine() -> Iterator[Engine]:
    engine = create_engine(TEST_DATABASE_URL, future=True, pool_pre_ping=True)

    with engine.connect() as connection:
        version = connection.execute(text("select version()")).scalar_one()
        extensions = connection.execute(
            text("select extname, extversion from pg_extension order by extname")
        ).all()

    print(f"\n[pg] select version() -> {version}")
    print(f"[pg] extensions -> {extensions}")
    assert version.startswith("PostgreSQL 16"), f"PostgreSQL 16 required, got: {version}"

    with engine.begin() as connection:
        connection.execute(text("drop schema if exists public cascade"))
        connection.execute(text("create schema public"))

    env = {**os.environ, "DATABASE_URL": TEST_DATABASE_URL}
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    print("[alembic] upgrade head stdout/stderr:")
    print(completed.stdout)
    print(completed.stderr)
    assert completed.returncode == 0, "alembic upgrade head failed"

    output = completed.stdout + completed.stderr
    assert "PostgresqlImpl" in output, "migrations did not report a PostgreSQL context"

    with engine.connect() as connection:
        revision = connection.execute(text("select version_num from alembic_version")).scalar_one()
        tables = {
            row[0]
            for row in connection.execute(
                text("select tablename from pg_tables where schemaname = 'public'")
            )
        }
        trigger_rows = connection.execute(
            text(
                "select event_object_table, trigger_name from information_schema.triggers "
                "where trigger_schema = 'public' order by event_object_table"
            )
        ).all()

    print(f"[alembic] stamped revision -> {revision}")
    print(f"[schema] tables -> {sorted(tables)}")
    print(f"[schema] triggers -> {trigger_rows}")
    assert revision == "0001_privacy_consent"
    for table in TABLES:
        assert table in tables, f"missing table {table}"

    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def _clean_tables(pg_engine: Engine) -> Iterator[None]:
    yield
    with pg_engine.begin() as connection:
        connection.execute(text("TRUNCATE " + ", ".join(TABLES)))


@pytest.fixture()
def db(pg_engine: Engine) -> Iterator[Session]:
    factory = sessionmaker(bind=pg_engine, expire_on_commit=False, future=True)
    session = factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def member_id() -> UUID:
    return UUID("11111111-2222-4333-8444-555555555555")


@pytest.fixture()
def gateway() -> StubIamGateway:
    return StubIamGateway(get_settings().iam_stub_secret)


@pytest.fixture()
def openid() -> str:
    return "fictional-openid-0001"


@pytest.fixture()
def openid_hash(openid: str) -> str:
    return hash_openid(openid)


@pytest.fixture()
def openid_token(openid: str, gateway: StubIamGateway) -> str:
    return gateway.issue_openid_token(openid)


@pytest.fixture()
def anonymous_headers(openid_token: str) -> dict[str, str]:
    return {OPENID_TOKEN_HEADER: openid_token}


@pytest.fixture()
def member_headers(member_id: UUID, gateway: StubIamGateway, openid_token: str) -> dict[str, str]:
    return {MEMBER_TOKEN_HEADER: gateway.sign(member_id), OPENID_TOKEN_HEADER: openid_token}


@pytest.fixture()
def seed_policy(db: Session):
    """Seed a policy version directly through the domain service."""

    def _seed(
        version: str = "v1.0",
        *,
        status: str = "published",
        effective_at: datetime | None = None,
        summary: str = "我们更新了隐私指引，说明会员资料与联系方式的处理方式。",
        content_md: str = "# 隐私指引\n\n本指引说明会员资料的处理方式。",
        title: str = "会员空间隐私指引",
    ):
        moment = effective_at or (utcnow() - timedelta(days=1))
        return service.create_policy_version(
            db,
            version=version,
            title=title,
            content_md=content_md,
            summary=summary,
            effective_at=moment,
            status=status,
        )

    return _seed


@pytest.fixture()
def publish(db: Session):
    def _publish(version: str = "v1.1", effective_at: datetime | None = None):
        return service.publish_policy_version(
            db,
            version,
            effective_at=effective_at or (utcnow() - timedelta(seconds=1)),
        )

    return _publish


@pytest.fixture()
def consent_count(db: Session):
    def _count() -> int:
        return int(db.execute(text("select count(*) from privacy_consents")).scalar_one())

    return _count


def utc(*args, **kwargs) -> datetime:  # small helper for readability in tests
    return datetime(*args, tzinfo=timezone.utc, **kwargs)
