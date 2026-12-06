"""Add the project idea pool."""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ideas",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("deleted_at", UTCDateTime()),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("tags", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="loose"),
        sa.Column("check", sa.JSON(none_as_null=True)),
        sa.UniqueConstraint("id", "owner_id", name="uq_ideas_id_owner_id"),
        sa.ForeignKeyConstraint(
            ("project_id", "owner_id"), ("projects.id", "projects.owner_id")
        ),
        sa.CheckConstraint("status IN ('loose', 'discarded')", name="status"),
        sa.CheckConstraint("length(text) BETWEEN 1 AND 4000", name="text_length"),
    )
    op.create_index("ix_ideas_owner_id", "ideas", ["owner_id"])


def downgrade() -> None:
    op.drop_table("ideas")
