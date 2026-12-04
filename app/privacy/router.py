"""HTTP routes for the mini program privacy module.

Three endpoints, all callable without an authenticated session:
  GET  /api/mini/privacy/policy/current
  GET  /api/mini/privacy/consent-status
  POST /api/mini/privacy/consents
"""

from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from ..cache import PolicyCache, get_policy_cache
from ..config import get_settings
from ..db import get_db
from ..iam_stub import StubIamGateway, resolve_identity
from . import repository, service
from .models import utcnow
from .schemas import ConsentCreate, ConsentCreatedOut, ConsentStatusOut, PolicyCurrentOut

router = APIRouter(prefix="/api/mini/privacy", tags=["mini-privacy"])


@lru_cache(maxsize=1)
def get_iam_gateway() -> StubIamGateway:
    return StubIamGateway(get_settings().iam_stub_secret)


@router.get("/policy/current", response_model=PolicyCurrentOut)
def read_current_policy(
    db: Session = Depends(get_db),
    cache: PolicyCache = Depends(get_policy_cache),
) -> dict:
    policy = repository.get_current_policy(db, utcnow())
    if policy is None:
        raise service.PrivacyError("NO_ACTIVE_POLICY", "no published policy version is in effect", 404)

    cache_key = f"mini:privacy:policy:current:{policy.id}"
    cached = cache.get_json(cache_key)
    if cached:
        return cached

    payload = service.build_policy_payload(policy)
    cache.set_json(cache_key, payload, get_settings().policy_cache_ttl_seconds)
    return payload


@router.get("/consent-status", response_model=ConsentStatusOut)
def read_consent_status(request: Request, db: Session = Depends(get_db)) -> dict:
    identity = resolve_identity(request.headers, get_iam_gateway())
    return service.build_consent_status(db, identity=identity)


@router.post("/consents", status_code=201, response_model=ConsentCreatedOut)
def submit_consent(body: ConsentCreate, request: Request, db: Session = Depends(get_db)) -> dict:
    identity = resolve_identity(request.headers, get_iam_gateway())
    client_info = body.client_info.model_dump(exclude_none=True) if body.client_info is not None else None
    consent, next_step = service.record_consent(
        db,
        identity=identity,
        policy_version=body.policy_version,
        action=body.action,
        scene=body.scene,
        client_info=client_info,
    )
    return {
        "id": consent.id,
        "policy_version": consent.policy_version,
        "action": consent.action,
        "scene": consent.scene,
        "member_id": consent.member_id,
        "openid_hash": consent.openid_hash,
        "consented_at": consent.consented_at,
        "next_step": next_step,
    }
