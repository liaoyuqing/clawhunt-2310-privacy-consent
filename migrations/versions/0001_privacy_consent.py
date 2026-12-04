"""privacy policy versions and append-only consent records

Revision ID: 0001_privacy_consent
Revises:
Create Date: 2026-12-04 00:00:00

``privacy_policy_versions`` and ``privacy_consents`` are the two tables the
requirement asks for. ``privacy_consent_bindings`` is a minimal append-only
mapping used only to attribute anonymous rows to a member after login; it
carries no consent semantics (no version, action or scene).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_privacy_consent"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION privacy_consent_reject_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % is rejected', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$;
"""

GUARD_TRIGGERS = {
    "privacy_consents": """
        CREATE TRIGGER trg_privacy_consents_append_only
        BEFORE UPDATE OR DELETE ON privacy_consents
        FOR EACH ROW EXECUTE FUNCTION privacy_consent_reject_change();
    """,
    "privacy_consent_bindings": """
        CREATE TRIGGER trg_privacy_consent_bindings_append_only
        BEFORE UPDATE OR DELETE ON privacy_consent_bindings
        FOR EACH ROW EXECUTE FUNCTION privacy_consent_reject_change();
    """,
}


def _shared_columns() -> list[sa.Column]:
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "privacy_policy_versions",
        *_shared_columns(),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content_md", sa.Text(), nullable=False),
        sa.Column("summary", sa.String(length=300), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="draft", nullable=False),
        sa.CheckConstraint("status IN ('draft', 'published')", name="ck_privacy_policy_versions_status"),
        sa.CheckConstraint("char_length(summary) <= 300", name="ck_privacy_policy_versions_summary_len"),
        sa.UniqueConstraint("version", name="uq_privacy_policy_versions_version"),
    )
    op.create_index(
        "ix_privacy_policy_versions_status_effective_at",
        "privacy_policy_versions",
        ["status", "effective_at"],
    )

    op.create_table(
        "privacy_consents",
        *_shared_columns(),
        sa.Column("member_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("openid_hash", sa.String(length=64), nullable=True),
        sa.Column("policy_version", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("scene", sa.String(length=24), nullable=False),
        sa.Column("client_info", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("consented_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("action IN ('agree', 'withdraw')", name="ck_privacy_consents_action"),
        sa.CheckConstraint(
            "scene IN ('first_launch', 'version_update', 'settings')",
            name="ck_privacy_consents_scene",
        ),
        sa.CheckConstraint(
            "openid_hash IS NULL OR char_length(openid_hash) = 64",
            name="ck_privacy_consents_openid_hash_len",
        ),
    )
    op.create_index("ix_privacy_consents_openid_hash", "privacy_consents", ["openid_hash"])
    op.create_index("ix_privacy_consents_member_id", "privacy_consents", ["member_id"])
    op.create_index("ix_privacy_consents_policy_version", "privacy_consents", ["policy_version"])

    op.create_table(
        "privacy_consent_bindings",
        *_shared_columns(),
        sa.Column("openid_hash", sa.String(length=64), nullable=False),
        sa.Column("member_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("bound_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("char_length(openid_hash) = 64", name="ck_privacy_consent_bindings_openid_hash_len"),
        sa.UniqueConstraint(
            "openid_hash",
            "member_id",
            name="uq_privacy_consent_bindings_openid_member",
        ),
    )
    op.create_index("ix_privacy_consent_bindings_member_id", "privacy_consent_bindings", ["member_id"])

    op.execute(GUARD_FUNCTION)
    for table_name, trigger_sql in GUARD_TRIGGERS.items():
        op.execute(trigger_sql)

    op.execute(
        "COMMENT ON TABLE privacy_consents IS "
        "'append-only consent history, guarded by trigger'"
    )
    op.execute(
        "COMMENT ON TABLE privacy_consent_bindings IS "
        "'append-only openid-to-member mapping, no consent semantics'"
    )


def downgrade() -> None:
    for table_name in GUARD_TRIGGERS:
        op.execute("DROP TRIGGER IF EXISTS trg_" + table_name + "_append_only ON " + table_name)
    op.execute("DROP FUNCTION IF EXISTS privacy_consent_reject_change()")
    op.drop_index("ix_privacy_consent_bindings_member_id", table_name="privacy_consent_bindings")
    op.drop_table("privacy_consent_bindings")
    op.drop_index("ix_privacy_consents_policy_version", table_name="privacy_consents")
    op.drop_index("ix_privacy_consents_member_id", table_name="privacy_consents")
    op.drop_index("ix_privacy_consents_openid_hash", table_name="privacy_consents")
    op.drop_table("privacy_consents")
    op.drop_index("ix_privacy_policy_versions_status_effective_at", table_name="privacy_policy_versions")
    op.drop_table("privacy_policy_versions")
