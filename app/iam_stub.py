"""Identity resolution for the mini program.

Credentials accepted by the privacy endpoints:

* openid token (required for consent-status and consents): issued only by the
  server-side code exchange POST /api/mini/auth/openid-exchange. The token is
  oid.<sha256(openid)>.<hmac>, signed with IAM_STUB_SECRET. A client can relay
  a token but cannot mint or edit one.
* member token (optional): stub of the S2-IAM member session.

Production wiring: S2-IAM / WeChat code2session replaces exactly one method,
StubIamGateway.exchange_code. The raw openid never reaches a database column:
only sha256(openid) is signed, stored and queried.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

from .config import get_settings

MEMBER_TOKEN_HEADER = "X-Mini-Member-Token"
OPENID_TOKEN_HEADER = "X-Mini-OpenId-Token"
MIN_CODE_LENGTH = 8
MAX_CODE_LENGTH = 256
_OPENID_HASH = re.compile(r"^[0-9a-f]{64}$")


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
    openid_hash: str

    @property
    def authenticated(self) -> bool:
        return self.member_id is not None


def hash_openid(raw_openid: str) -> str:
    return hashlib.sha256(raw_openid.encode("utf-8")).hexdigest()


class StubIamGateway:
    """Local stand-in for S2-IAM and WeChat code2session.

    * sign / resolve_member model the member session token.
    * exchange_code models wx.login -> code2session: the openid is derived
      from the code only, then immediately hashed; only the hash is signed
      into the openid token.
    """

    MEMBER_PREFIX = "stub"
    OPENID_PREFIX = "oid"

    def __init__(self, secret: str) -> None:
        self._secret = secret.encode("utf-8")

    def _sign(self, payload: str) -> str:
        return hmac.new(self._secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()

    def sign(self, member_id: UUID) -> str:
        raw = str(member_id)
        return f"{self.MEMBER_PREFIX}.{raw}.{self._sign(self.MEMBER_PREFIX + chr(46) + raw)}"

    def resolve_member(self, token: str) -> UUID:
        parts = token.split(".")
        if len(parts) != 3 or parts[0] != self.MEMBER_PREFIX:
            raise IdentityError("INVALID_MEMBER_TOKEN", "member token is malformed")
        member_raw, signature = parts[1], parts[2]
        if not hmac.compare_digest(self._sign(self.MEMBER_PREFIX + chr(46) + member_raw), signature):
            raise IdentityError("INVALID_MEMBER_TOKEN", "member token signature does not match")
        try:
            return UUID(member_raw)
        except ValueError as exc:
            raise IdentityError("INVALID_MEMBER_TOKEN", "member token carries an invalid member id") from exc

    def exchange_code(self, code: str) -> str:
        """Return the raw openid for a login code (stand-in for code2session)."""

        if not isinstance(code, str) or not (MIN_CODE_LENGTH <= len(code) <= MAX_CODE_LENGTH):
            raise IdentityError("INVALID_LOGIN_CODE", "login code is missing or out of range", status_code=422)
        digest = hashlib.sha256(("stub-code2session:" + code).encode("utf-8")).hexdigest()
        return "fictional-openid-" + digest[:40]

    def issue_openid_token(self, raw_openid: str) -> str:
        """Sign the openid hash into a token; the raw openid is dropped here."""

        if not raw_openid:
            raise IdentityError("INVALID_LOGIN_CODE", "openid is empty", status_code=422)
        openid_hash = hash_openid(raw_openid)
        signature = self._sign(self.OPENID_PREFIX + chr(46) + openid_hash)
        return f"{self.OPENID_PREFIX}.{openid_hash}.{signature}"

    def issue_token_for_code(self, code: str) -> str:
        return self.issue_openid_token(self.exchange_code(code))

    def resolve_openid_token(self, token: str) -> str:
        parts = token.split(".")
        if len(parts) != 3 or parts[0] != self.OPENID_PREFIX:
            raise IdentityError("INVALID_OPENID_TOKEN", "openid token is malformed")
        openid_hash, signature = parts[1], parts[2]
        if not _OPENID_HASH.match(openid_hash):
            raise IdentityError("INVALID_OPENID_TOKEN", "openid token payload is malformed")
        if not hmac.compare_digest(self._sign(self.OPENID_PREFIX + chr(46) + openid_hash), signature):
            raise IdentityError("INVALID_OPENID_TOKEN", "openid token signature does not match")
        return openid_hash


@lru_cache(maxsize=1)
def get_iam_gateway() -> StubIamGateway:
    return StubIamGateway(get_settings().iam_stub_secret)


def _bearer(headers) -> str | None:
    value = headers.get("authorization") or headers.get("Authorization")
    if value and value.lower().startswith("bearer "):
        return value[7:].strip() or None
    return None


def resolve_identity(headers, gateway: StubIamGateway) -> MiniIdentity:
    """Build the caller identity from server-issued credentials only."""

    token = headers.get(OPENID_TOKEN_HEADER) or _bearer(headers)
    if not token:
        raise IdentityError(
            "MISSING_OPENID_TOKEN",
            "call POST /api/mini/auth/openid-exchange first and send the returned token",
            status_code=401,
        )
    openid_hash = gateway.resolve_openid_token(token)

    member_id: UUID | None = None
    member_token = headers.get(MEMBER_TOKEN_HEADER)
    if member_token:
        member_id = gateway.resolve_member(member_token)

    return MiniIdentity(member_id=member_id, openid_hash=openid_hash)

