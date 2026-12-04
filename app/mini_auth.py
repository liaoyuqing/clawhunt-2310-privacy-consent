"""Server-side code exchange for the mini program openid credential.

The client sends the short-lived code produced by wx.login. The server
exchanges it with WeChat (stubbed locally for development), derives the openid
and returns only a signed token carrying sha256(openid). The consent endpoints
accept that token and never read an openid from a client-supplied header.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from .iam_stub import StubIamGateway, get_iam_gateway
from .privacy.schemas import OpenIdExchangeIn, OpenIdExchangeOut

router = APIRouter(prefix="/api/mini/auth", tags=["mini-auth"])


@router.post("/openid-exchange", response_model=OpenIdExchangeOut)
def exchange_login_code(
    body: OpenIdExchangeIn,
    gateway: StubIamGateway = Depends(get_iam_gateway),
) -> dict:
    return {"openid_token": gateway.issue_token_for_code(body.code)}

