"""Identity resolution for the mini program.

Production wiring: S2-IAM (identity, roles and data scopes) is the source of
truth for members. Until that service is reachable, this module ships a signed
stub token so the privacy endpoints can be built and tested in isolation. The
stub is a drop-in for one call: StubIamGateway.resolve_member.

The WeChat openid never leaves this module in clear text for storage: it is
hashed with SHA-256 and only the digest is persisted.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from uuid import UUID

MEMBER_TOKEN_HEADER = "X-Mini-Member-Token"
OPENID_HEADER = "X-Mini-OpenId"
MIN_OPENID_LENGTH = 6
MAX_OPENID_LENGTH = 128


class IdentityError(Exception):
    """Identity cannot be established for the request."""

    def __init__(self, code: str, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class MiniIdentity:
    member_id: UUID | None
    openid_hash: str | None

    @property
    def authenticated(self) -> bool:
        return self.member_id is not None


def hash_openid(raw_openid: str) -> str:
    return hashlib.sha256(raw_openid.encode("utf-8")).hexdigest()


class StubIamGateway:
    """Local stand-in for S2-IAM.

    Token shape: stub.<member uuid>.<hex hmac sha256> where the signature
    covers the member uuid and is keyed with IAM_STUB_SECRET.
    """

    PREFIX = "stub"

    def __init__(self, secret: str) -> None:
        self._secret = secret.encode("utf-8")

    def sign(self, member_id: UUID) -> str:
        raw = str(member_id)
        digest = hmac.new(self._secret, raw.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{self.PREFIX}.{raw}.{digest}"

    def resolve_member(self, token: str) -> UUID:
        parts = token.split(".")
        if len(parts) != 3 or parts[0] != self.PREFIX:
            raise IdentityError("INVALID_MEMBER_TOKEN", "member token is malformed")
        member_raw, signature = parts[1], parts[2]
        expected = hmac.new(self._secret, member_raw.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise IdentityError("INVALID_MEMBER_TOKEN", "member token signature does not match")
        try:
            return UUID(member_raw)
        except ValueError as exc:
            raise IdentityError("INVALID_MEMBER_TOKEN", "member token carries an invalid member id") from exc


def resolve_identity(headers, gateway: StubIamGateway) -> MiniIdentity:
    """Build the caller identity from request headers.

    Anonymous calls are allowed as long as the client forwards the openid that
    the login code exchange produced; the openid is stored only as a hash.
    """

    token = headers.get(MEMBER_TOKEN_HEADER)
    raw_openid = headers.get(OPENID_HEADER)

    member_id: UUID | None = None
    if token:
        member_id = gateway.resolve_member(token)

    openid_hash: str | None = None
    if raw_openid:
        if not (MIN_OPENID_LENGTH <= len(raw_openid) <= MAX_OPENID_LENGTH):
            raise IdentityError("INVALID_OPENID", "openid length is out of range", status_code=400)
        openid_hash = hash_openid(raw_openid)

    if member_id is None and openid_hash is None:
        raise IdentityError(
            "IDENTITY_REQUIRED",
            "send a member token or a mini program openid header",
            status_code=400,
        )
    return MiniIdentity(member_id=member_id, openid_hash=openid_hash)
