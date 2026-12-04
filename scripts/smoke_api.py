"""HTTP smoke run of the three endpoints against the configured database.

The script resets the demo rows before and after the run so it can be executed
repeatedly. It prints the request, status code and a trimmed JSON body for every
call, which is stored as docs/checks/api-smoke.log.
"""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import get_settings
from app.db import get_session_factory
from app.iam_stub import StubIamGateway
from app.main import app
from app.privacy import service
from app.privacy.models import utcnow

MEMBER_ID = UUID("11111111-2222-4333-8444-555555555555")
TABLES = "privacy_consents, privacy_consent_bindings, privacy_policy_versions"


def reset() -> None:
    with get_session_factory()() as session:
        session.execute(text("TRUNCATE " + TABLES))
        session.commit()


def show(method: str, path: str, response) -> None:
    print(f"{method} {path} -> {response.status_code}")
    print(json.dumps(response.json(), ensure_ascii=False, indent=2, default=str))
    print("")


def main() -> int:
    reset()
    client = TestClient(app)
    gateway = StubIamGateway(get_settings().iam_stub_secret)
    exchanged = client.post("/api/mini/auth/openid-exchange", json={"code": "fictional-smoke-login-code"})
    show("POST", "/api/mini/auth/openid-exchange (code -> signed openid token)", exchanged)
    openid_token = exchanged.json()["openid_token"]
    anonymous = {"X-Mini-OpenId-Token": openid_token}
    member = {"X-Mini-Member-Token": gateway.sign(MEMBER_ID), "X-Mini-OpenId-Token": openid_token}

    print("== seed policy versions ==")
    with get_session_factory()() as session:
        service.create_policy_version(
            session,
            version="v1.0",
            title="会员空间隐私指引",
            content_md="# 会员空间隐私指引\n\n- 收集会员资料\n- 仅用于会员服务\n\n**提示**：可随时撤回同意。",
            summary="说明会员资料与联系方式的处理方式，可在设置中撤回同意。",
            effective_at=utcnow() - timedelta(days=30),
            status="published",
        )
        service.create_policy_version(
            session,
            version="v1.1",
            title="会员空间隐私指引",
            content_md="# 会员空间隐私指引\n\n- 收集会员资料\n- 新增资源对接记录说明",
            summary="新增资源对接记录的处理说明。",
            effective_at=utcnow() - timedelta(seconds=1),
            status="draft",
        )
        service.create_policy_version(
            session,
            version="v1.2",
            title="会员空间隐私指引",
            content_md="# 会员空间隐私指引\n\n- 草稿版本，尚未发布",
            summary="尚未发布的草稿版本。",
            effective_at=utcnow() + timedelta(days=7),
            status="draft",
        )
    print("seeded v1.0 (published), v1.1 (draft), v1.2 (draft)")
    print("")

    show("GET", "/api/mini/privacy/policy/current", client.get("/api/mini/privacy/policy/current"))

    forged = {
        "X-Mini-OpenId-Token": "oid." + "0" * 64 + "." + "f" * 64,
    }
    show(
        "POST",
        "/api/mini/privacy/consents (forged openid token is rejected)",
        client.post(
            "/api/mini/privacy/consents",
            json={"policy_version": "v1.0", "action": "agree", "scene": "first_launch"},
            headers=forged,
        ),
    )

    first = client.post(
        "/api/mini/privacy/consents",
        json={"policy_version": "v1.0", "action": "agree", "scene": "first_launch"},
        headers=anonymous,
    )
    show("POST", "/api/mini/privacy/consents (agree v1.0, anonymous)", first)
    show("GET", "/api/mini/privacy/consent-status (anonymous)", client.get("/api/mini/privacy/consent-status", headers=anonymous))

    draft_response = client.post(
        "/api/mini/privacy/consents",
        json={"policy_version": "v1.2", "action": "agree", "scene": "version_update"},
        headers=anonymous,
    )
    show("POST", "/api/mini/privacy/consents (draft v1.2 is rejected)", draft_response)

    with get_session_factory()() as session:
        service.publish_policy_version(session, "v1.1")
    print("published v1.1")
    print("")
    show("GET", "/api/mini/privacy/consent-status (after v1.1 published)", client.get("/api/mini/privacy/consent-status", headers=anonymous))

    agreed = client.post(
        "/api/mini/privacy/consents",
        json={"policy_version": "v1.1", "action": "agree", "scene": "version_update"},
        headers=anonymous,
    )
    show("POST", "/api/mini/privacy/consents (agree v1.1 after publish)", agreed)

    withdraw = client.post(
        "/api/mini/privacy/consents",
        json={"policy_version": "v1.1", "action": "withdraw", "scene": "settings"},
        headers=anonymous,
    )
    show("POST", "/api/mini/privacy/consents (withdraw v1.1)", withdraw)

    with get_session_factory()() as session:
        # The openid hash is read from the server-issued token, never guessed.
        bound = service.bind_consents_to_member(session, openid_token.split(".")[1], MEMBER_ID)
    print("bind_consents_to_member -> " + json.dumps(bound, ensure_ascii=False))
    print("")
    show("GET", "/api/mini/privacy/consent-status (member view after bind)", client.get("/api/mini/privacy/consent-status", headers=member))

    with get_session_factory()() as session:
        rows = session.execute(
            text("select policy_version, action, scene, member_id, openid_hash from privacy_consents order by consented_at")
        ).all()
    print("privacy_consents rows after the run (member_id stays NULL, binding lives in its own table):")
    for row in rows:
        print("  " + json.dumps(dict(row._mapping), ensure_ascii=False, default=str))

    reset()
    print("")
    print("demo rows removed; database reset")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
