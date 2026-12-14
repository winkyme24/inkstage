import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "x_payer_sample_ledger",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.UniqueConstraint("id", "owner_id"),
        sa.ForeignKeyConstraint(
            ["id", "owner_id"],
            ["actions.id", "actions.owner_id"],
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    op.create_index(
        "ix_x_payer_sample_ledger_owner_id", "x_payer_sample_ledger", ["owner_id"]
    )
