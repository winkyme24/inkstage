"""Add owner-scoped projects and encrypted credentials."""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("writing_language", sa.String(255), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("deleted_at", UTCDateTime()),
        sa.UniqueConstraint("id", "owner_id", name="uq_projects_id_owner_id"),
    )
    op.create_index("ix_projects_owner_id", "projects", ["owner_id"])
    op.create_table(
        "credentials",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("base_url", sa.String(2048)),
        sa.Column("encrypted_key", sa.LargeBinary()),
        sa.Column("key_last4", sa.String(4), nullable=False),
        sa.Column("tier_models", sa.JSON(none_as_null=True)),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("monthly_cap_nusd", sa.BigInteger()),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("revoked_at", UTCDateTime()),
        sa.UniqueConstraint("id", "owner_id", name="uq_credentials_id_owner_id"),
        sa.CheckConstraint(
            "provider IN ('anthropic', 'openai', 'openai_compatible')",
            name="provider",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'disabled', 'invalid')", name="status"
        ),
    )
    op.create_index("ix_credentials_owner_id", "credentials", ["owner_id"])
    op.create_index(
        "uq_credentials_live_label",
        "credentials",
        ["owner_id", "label"],
        unique=True,
        sqlite_where=sa.text("revoked_at IS NULL"),
        postgresql_where=sa.text("revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_credentials_live_label", table_name="credentials")
    op.drop_index("ix_credentials_owner_id", table_name="credentials")
    op.drop_table("credentials")
    op.drop_index("ix_projects_owner_id", table_name="projects")
    op.drop_table("projects")
