"""SQLAlchemy models for privacy policy versions and consent records.

All business tables carry the seven platform-wide columns: id, org_id,
site_id, created_at, created_by, updated_at and deleted_at (soft delete).
Consent records are append-only: nothing in this module mutates them after the
insert, and the database enforces the same rule with a guard trigger.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    """Timezone-aware current time in UTC."""

    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TenantAuditMixin:
    """The seven shared columns required for every business table."""

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow, server_default=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PrivacyPolicyVersion(TenantAuditMixin, Base):
    __tablename__ = "privacy_policy_versions"

    version: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(String(300), nullable=False)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft", server_default="draft")

    __table_args__ = (
        UniqueConstraint("version", name="uq_privacy_policy_versions_version"),
        CheckConstraint("status IN ('draft', 'published')", name="ck_privacy_policy_versions_status"),
        CheckConstraint("char_length(summary) <= 300", name="ck_privacy_policy_versions_summary_len"),
    )


class PrivacyConsent(TenantAuditMixin, Base):
    __tablename__ = "privacy_consents"

    member_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    openid_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    scene: Mapped[str] = mapped_column(String(24), nullable=False)
    client_info: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("action IN ('agree', 'withdraw')", name="ck_privacy_consents_action"),
        CheckConstraint(
            "scene IN ('first_launch', 'version_update', 'settings')",
            name="ck_privacy_consents_scene",
        ),
        CheckConstraint(
            "openid_hash IS NULL OR char_length(openid_hash) = 64",
            name="ck_privacy_consents_openid_hash_len",
        ),
        Index("ix_privacy_consents_openid_hash", "openid_hash"),
        Index("ix_privacy_consents_member_id", "member_id"),
        Index("ix_privacy_consents_policy_version", "policy_version"),
    )


class PrivacyConsentBinding(TenantAuditMixin, Base):
    """Append-only link between an anonymous openid hash and a member.

    This is a minimal mapping table, not a consent table: it has no version,
    action or scene column. Consent rows are never rewritten, so the member
    link lives here and reads combine both sources.
    """

    __tablename__ = "privacy_consent_bindings"

    openid_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    bound_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        UniqueConstraint("openid_hash", "member_id", name="uq_privacy_consent_bindings_openid_member"),
        CheckConstraint("char_length(openid_hash) = 64", name="ck_privacy_consent_bindings_openid_hash_len"),
        Index("ix_privacy_consent_bindings_member_id", "member_id"),
    )
