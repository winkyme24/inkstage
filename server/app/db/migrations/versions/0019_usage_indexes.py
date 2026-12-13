"""Index the owner-scoped lookups used by metering totals."""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_model_calls_owner_id_action_id", "model_calls", ["owner_id", "action_id"]
    )
    op.create_index(
        "ix_usage_events_owner_id_call_id", "usage_events", ["owner_id", "call_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_usage_events_owner_id_call_id", table_name="usage_events")
    op.drop_index("ix_model_calls_owner_id_action_id", table_name="model_calls")
