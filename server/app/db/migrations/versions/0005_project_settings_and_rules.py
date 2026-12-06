"""Add project settings and owner-scoped project rules."""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "settings",
            sa.JSON(none_as_null=True),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )
    op.create_table(
        "project_rules",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("deleted_at", UTCDateTime()),
        sa.Column("text", sa.String(500), nullable=False),
        sa.Column("applies_to", sa.String(16)),
        sa.UniqueConstraint("id", "owner_id", name="uq_project_rules_id_owner_id"),
        sa.ForeignKeyConstraint(
            ("project_id", "owner_id"), ("projects.id", "projects.owner_id")
        ),
        sa.CheckConstraint("length(text) BETWEEN 1 AND 500", name="text_length"),
    )
    op.create_index("ix_project_rules_owner_id", "project_rules", ["owner_id"])
    op.create_index(
        "ix_project_rules_owner_project_created",
        "project_rules",
        ["owner_id", "project_id", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_table("project_rules")
    op.drop_column("projects", "settings")
