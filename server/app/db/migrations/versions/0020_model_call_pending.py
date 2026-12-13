"""Store model attempts until their append-only ledger entry is committed."""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_call_pending",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("action_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid()),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("credential_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text()),
        sa.Column("streamed", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("id", "owner_id", name="uq_model_call_pending_id_owner_id"),
        sa.ForeignKeyConstraint(
            ["action_id", "owner_id"], ["actions.id", "actions.owner_id"]
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "owner_id"], ["projects.id", "projects.owner_id"]
        ),
        sa.ForeignKeyConstraint(
            ["credential_id", "owner_id"], ["credentials.id", "credentials.owner_id"]
        ),
    )
    op.create_index(
        "ix_model_call_pending_owner_id", "model_call_pending", ["owner_id"]
    )
    op.create_index(
        "ix_model_call_pending_owner_action",
        "model_call_pending",
        ["owner_id", "action_id"],
    )


def downgrade() -> None:
    op.drop_table("model_call_pending")
