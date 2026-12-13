"""Record the effects of each assist adoption."""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assist_adoptions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("tool", sa.String(32), nullable=False),
        sa.Column("effects", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("undone_at", UTCDateTime()),
        sa.Column("undo_report", sa.JSON(none_as_null=True)),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.UniqueConstraint("id", "owner_id", name="uq_assist_adoptions_id_owner_id"),
        sa.ForeignKeyConstraint(
            ("project_id", "owner_id"), ("projects.id", "projects.owner_id")
        ),
        sa.ForeignKeyConstraint(
            ("item_id", "owner_id", "project_id"),
            ("assist_items.id", "assist_items.owner_id", "assist_items.project_id"),
        ),
    )
    for name, columns in (
        ("ix_assist_adoptions_owner_id", ["owner_id"]),
        ("ix_assist_adoptions_item_id", ["item_id"]),
        ("ix_assist_adoptions_project_created", ["project_id", "created_at", "id"]),
    ):
        op.create_index(name, "assist_adoptions", columns)
    op.create_index(
        "uq_assist_adoptions_active_item",
        "assist_adoptions",
        ["item_id"],
        unique=True,
        sqlite_where=sa.text("undone_at IS NULL"),
        postgresql_where=sa.text("undone_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("assist_adoptions")
