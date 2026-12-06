"""Add project outline nodes."""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "outline_nodes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("deleted_at", UTCDateTime()),
        sa.Column("parent_id", sa.Uuid()),
        sa.Column("position", sa.BigInteger()),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text()),
        sa.Column("purpose", sa.Text()),
        sa.Column("state", sa.String(16), server_default="rough", nullable=False),
        sa.Column("pinned", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("entity_ids", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("origin_item_id", sa.Uuid()),
        sa.UniqueConstraint("id", "owner_id", name="uq_outline_nodes_id_owner_id"),
        sa.UniqueConstraint(
            "id", "owner_id", "project_id", name="uq_outline_nodes_id_owner_project"
        ),
        sa.ForeignKeyConstraint(
            ("project_id", "owner_id"), ("projects.id", "projects.owner_id")
        ),
        sa.ForeignKeyConstraint(
            ("parent_id", "owner_id", "project_id"),
            ("outline_nodes.id", "outline_nodes.owner_id", "outline_nodes.project_id"),
        ),
        sa.CheckConstraint("state IN ('fixed', 'rough', 'open')", name="state"),
        sa.CheckConstraint(
            "position IS NOT NULL OR parent_id IS NULL", name="unplaced"
        ),
        sa.CheckConstraint("length(title) BETWEEN 1 AND 200", name="title_length"),
        sa.CheckConstraint("length(body) <= 4000", name="body_length"),
        sa.CheckConstraint("length(purpose) <= 1000", name="purpose_length"),
    )
    op.create_index("ix_outline_nodes_owner_id", "outline_nodes", ["owner_id"])
    op.create_index(
        "ix_outline_nodes_siblings",
        "outline_nodes",
        ["project_id", "parent_id", "position"],
    )


def downgrade() -> None:
    op.drop_table("outline_nodes")
