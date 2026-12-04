"""Domain services: policy release, consent capture and member binding.

Consent rows are only ever inserted. The member link created after login is
stored in privacy_consent_bindings, itself append-only, so this module contains
no UPDATE or DELETE statement for consent history.
"""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..config import get_settings
from ..iam_stub import MiniIdentity
from . import repository
from ..markdown import markdown_to_html
from .models import PrivacyConsent, PrivacyConsentBinding, PrivacyPolicyVersion, utcnow
from .versioning import InvalidVersion, is_older, parse_version

SUMMARY_MAX_LENGTH = 300
OPENID_HASH_LENGTH = 64
_OPENID_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class PrivacyError(Exception):
    """Domain error rendered as a structured JSON response."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _invalid_version(version: str) -> PrivacyError:
    return PrivacyError("INVALID_POLICY_VERSION", f"policy version format is not supported: {version}", 422)


def _ensure_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise PrivacyError("INVALID_EFFECTIVE_AT", "effective_at must include a timezone", 422)
    return value


def create_policy_version(
    db: Session,
    *,
    version: str,
    title: str,
    content_md: str,
    summary: str,
    effective_at: datetime,
    status: str = "draft",
    actor_id: UUID | None = None,
) -> PrivacyPolicyVersion:
    """Create a policy version in draft or published state."""

    try:
        parse_version(version)
    except InvalidVersion as exc:
        raise _invalid_version(version) from exc

    if status not in {"draft", "published"}:
        raise PrivacyError("INVALID_STATUS", "status must be draft or published", 422)

    if len(summary) > SUMMARY_MAX_LENGTH:
        raise PrivacyError(
            "SUMMARY_TOO_LONG",
            f"summary must be at most {SUMMARY_MAX_LENGTH} characters",
            422,
        )

    if repository.get_policy_version(db, version) is not None:
        raise PrivacyError("POLICY_VERSION_EXISTS", f"policy version already exists: {version}", 409)

    settings = get_settings()
    row = PrivacyPolicyVersion(
        id=uuid4(),
        org_id=settings.org_id,
        site_id=settings.site_id,
        created_by=actor_id,
        version=version,
        title=title,
        content_md=content_md,
        summary=summary,
        effective_at=_ensure_aware(effective_at),
        status=status,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def publish_policy_version(
    db: Session,
    version: str,
    *,
    effective_at: datetime | None = None,
    actor_id: UUID | None = None,
) -> PrivacyPolicyVersion:
    """Publish a draft version; publishing an already published version is a no-op."""

    row = repository.get_policy_version(db, version)
    if row is None:
        raise PrivacyError("POLICY_VERSION_UNKNOWN", f"policy version does not exist: {version}", 422)
    if row.status != "published":
        row.status = "published"
    if effective_at is not None:
        row.effective_at = _ensure_aware(effective_at)
    if actor_id is not None:
        row.created_by = actor_id
    db.commit()
    db.refresh(row)
    return row


def record_consent(
    db: Session,
    *,
    identity: MiniIdentity,
    policy_version: str,
    action: str,
    scene: str,
    client_info: dict | None = None,
) -> tuple[PrivacyConsent, str]:
    """Append a consent record and return it with the client next step."""

    policy = repository.get_policy_version(db, policy_version)
    if policy is None:
        raise PrivacyError(
            "POLICY_VERSION_UNKNOWN",
            f"policy version does not exist: {policy_version}",
            422,
        )
    if policy.status != "published":
        raise PrivacyError(
            "POLICY_VERSION_NOT_PUBLISHED",
            f"policy version is not published yet: {policy_version}",
            422,
        )

    now = utcnow()
    if policy.effective_at > now:
        raise PrivacyError(
            "POLICY_VERSION_NOT_EFFECTIVE",
            f"policy version has not taken effect yet: {policy_version}",
            422,
        )

    if identity.member_id is None and identity.openid_hash is None:
        raise PrivacyError("IDENTITY_REQUIRED", "an openid hash is required for anonymous consent", 400)

    settings = get_settings()
    consent = PrivacyConsent(
        id=uuid4(),
        org_id=settings.org_id,
        site_id=settings.site_id,
        created_by=identity.member_id,
        member_id=identity.member_id,
        openid_hash=identity.openid_hash,
        policy_version=policy_version,
        action=action,
        scene=scene,
        client_info=client_info,
        consented_at=now,
    )
    db.add(consent)
    db.commit()
    db.refresh(consent)

    next_step = "limited_mode" if action == "withdraw" else "none"
    return consent, next_step


def build_policy_payload(policy: PrivacyPolicyVersion) -> dict:
    return {
        "version": policy.version,
        "title": policy.title,
        "summary": policy.summary,
        "content_html": markdown_to_html(policy.content_md),
        "effective_at": policy.effective_at.isoformat(),
        "status": policy.status,
    }


def build_consent_status(
    db: Session,
    *,
    identity: MiniIdentity,
    now: datetime | None = None,
) -> dict:
    moment = now or utcnow()
    current = repository.get_current_policy(db, moment)
    # Member view: own rows plus bound openids. The live openid token is only
    # used for the anonymous view, so AC-4 still goes through the binding.
    history = repository.list_consents(
        db,
        member_id=identity.member_id,
        openid_hash=identity.openid_hash if identity.member_id is None else None,
    )
    latest = history[0] if history else None
    latest_agree = next((row for row in history if row.action == "agree"), None)

    need_reconsent = False
    required_action = "none"
    if current is not None:
        if latest_agree is None or latest.action == "withdraw":
            need_reconsent = True
        elif is_older(latest_agree.policy_version, current.version):
            need_reconsent = True
        required_action = "agree" if need_reconsent else "none"

    return {
        "identity": {
            "member_id": identity.member_id,
            "openid_hash": identity.openid_hash,
            "authenticated": identity.authenticated,
        },
        "current_version": current.version if current is not None else None,
        "latest_agreed_version": latest_agree.policy_version if latest_agree is not None else None,
        "last_consent": _consent_payload(latest),
        "need_reconsent": need_reconsent,
        "required_action": required_action,
    }


def _consent_payload(row: PrivacyConsent | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "policy_version": row.policy_version,
        "action": row.action,
        "scene": row.scene,
        "consented_at": row.consented_at,
        "client_info": row.client_info,
    }


def bind_consents_to_member(db: Session, openid_hash: str, member_id: UUID) -> dict:
    """Link every consent captured under an anonymous openid hash to a member.

    Called by the login flow after a member session has been established. The
    binding is append-only and idempotent: a repeated call keeps exactly one
    row per (openid_hash, member_id) pair and never rewrites consent history.
    """

    if not _OPENID_HASH_PATTERN.match(openid_hash or ""):
        raise PrivacyError("INVALID_OPENID_HASH", "openid_hash must be 64 lowercase hex characters", 400)

    settings = get_settings()
    statement = (
        pg_insert(PrivacyConsentBinding)
        .values(
            id=uuid4(),
            org_id=settings.org_id,
            site_id=settings.site_id,
            openid_hash=openid_hash,
            member_id=member_id,
            bound_at=utcnow(),
        )
        .on_conflict_do_nothing(index_elements=["openid_hash", "member_id"])
    )
    db.execute(statement)
    db.commit()

    return {
        "openid_hash": openid_hash,
        "member_id": str(member_id),
        "linked_consents": repository.count_consents_for_openid(db, openid_hash),
    }
