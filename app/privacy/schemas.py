"""Request and response schemas for the mini program privacy endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ClientInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sdk_version: str | None = Field(default=None, max_length=32)
    model: str | None = Field(default=None, max_length=64)


class ConsentCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    policy_version: str = Field(min_length=1, max_length=32)
    action: Literal["agree", "withdraw"]
    scene: Literal["first_launch", "version_update", "settings"]
    client_info: ClientInfo | None = None


class PolicyCurrentOut(BaseModel):
    version: str
    title: str
    summary: str
    content_html: str
    effective_at: datetime
    status: str


class LastConsentOut(BaseModel):
    id: UUID
    policy_version: str
    action: str
    scene: str
    consented_at: datetime
    client_info: dict | None = None


class IdentityOut(BaseModel):
    member_id: UUID | None
    openid_hash: str | None
    authenticated: bool


class ConsentStatusOut(BaseModel):
    identity: IdentityOut
    current_version: str | None
    latest_agreed_version: str | None
    last_consent: LastConsentOut | None
    need_reconsent: bool
    required_action: Literal["agree", "none"]


class ConsentCreatedOut(BaseModel):
    id: UUID
    policy_version: str
    action: str
    scene: str
    member_id: UUID | None
    openid_hash: str | None
    consented_at: datetime
    next_step: Literal["none", "limited_mode"]


class OpenIdExchangeIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: str = Field(min_length=8, max_length=256)


class OpenIdExchangeOut(BaseModel):
    openid_token: str
