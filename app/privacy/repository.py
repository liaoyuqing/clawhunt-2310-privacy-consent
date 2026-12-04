"""Read paths for policy versions and consent history."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from .models import PrivacyConsent, PrivacyConsentBinding, PrivacyPolicyVersion
from .versioning import parse_version


def get_policy_version(db: Session, version: str) -> PrivacyPolicyVersion | None:
    return db.scalar(
        select(PrivacyPolicyVersion).where(
            PrivacyPolicyVersion.version == version,
            PrivacyPolicyVersion.deleted_at.is_(None),
        )
    )


def get_current_policy(db: Session, now: datetime) -> PrivacyPolicyVersion | None:
    """Latest published version whose effective_at has already passed."""

    rows = list(
        db.scalars(
            select(PrivacyPolicyVersion).where(
                PrivacyPolicyVersion.status == "published",
                PrivacyPolicyVersion.effective_at <= now,
                PrivacyPolicyVersion.deleted_at.is_(None),
            )
        )
    )
    if not rows:
        return None
    return max(rows, key=lambda row: parse_version(row.version))


def _consent_query(*, member_id: UUID | None, openid_hash: str | None) -> Select[tuple[PrivacyConsent]]:
    stmt = select(PrivacyConsent).where(PrivacyConsent.deleted_at.is_(None))
    conditions = []
    if member_id is not None:
        conditions.append(PrivacyConsent.member_id == member_id)
        bound_hashes = select(PrivacyConsentBinding.openid_hash).where(
            PrivacyConsentBinding.member_id == member_id
        )
        conditions.append(PrivacyConsent.openid_hash.in_(bound_hashes))
    if openid_hash is not None:
        conditions.append(PrivacyConsent.openid_hash == openid_hash)
    if conditions:
        stmt = stmt.where(or_(*conditions))
    return stmt


def list_consents(
    db: Session,
    *,
    member_id: UUID | None = None,
    openid_hash: str | None = None,
    limit: int = 100,
) -> list[PrivacyConsent]:
    stmt = _consent_query(member_id=member_id, openid_hash=openid_hash)
    stmt = stmt.order_by(PrivacyConsent.consented_at.desc(), PrivacyConsent.id.desc()).limit(limit)
    return list(db.scalars(stmt))


def count_consents_for_openid(db: Session, openid_hash: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(PrivacyConsent)
            .where(PrivacyConsent.openid_hash == openid_hash, PrivacyConsent.deleted_at.is_(None))
        )
        or 0
    )
