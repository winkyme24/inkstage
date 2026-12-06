"""Add owner-scoped actions and append-only metering."""

import sqlalchemy as sa
from alembic import op

from app.db.migrations.append_only import append_only, drop_append_only
from app.db.types import UTCDateTime

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "actions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("project_id", sa.Uuid()),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("finished_at", UTCDateTime()),
        sa.UniqueConstraint("id", "owner_id", name="uq_actions_id_owner_id"),
        sa.ForeignKeyConstraint(
            ["project_id", "owner_id"], ["projects.id", "projects.owner_id"]
        ),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'interrupted')", name="status"
        ),
    )
    op.create_index("ix_actions_owner_id", "actions", ["owner_id"])
    op.create_table(
        "model_calls",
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
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error_class", sa.String(64)),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("provider_request_id", sa.String(255)),
        sa.Column("usage_reported", sa.Boolean(), nullable=False),
        sa.Column("usage_complete", sa.Boolean(), nullable=False),
        sa.Column("token_reasoning", sa.BigInteger()),
        sa.UniqueConstraint("id", "owner_id", name="uq_model_calls_id_owner_id"),
        sa.ForeignKeyConstraint(
            ["action_id", "owner_id"], ["actions.id", "actions.owner_id"]
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "owner_id"], ["projects.id", "projects.owner_id"]
        ),
        sa.ForeignKeyConstraint(
            ["credential_id", "owner_id"], ["credentials.id", "credentials.owner_id"]
        ),
        sa.CheckConstraint("status IN ('ok', 'error', 'aborted')", name="status"),
    )
    op.create_index("ix_model_calls_owner_id", "model_calls", ["owner_id"])
    append_only("model_calls")
    op.create_table(
        "usage_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("call_id", sa.Uuid(), nullable=False),
        sa.Column("unit", sa.String(24), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("unit_price_per_million", sa.String(80)),
        sa.Column("cost_nusd", sa.BigInteger()),
        sa.UniqueConstraint("id", "owner_id", name="uq_usage_events_id_owner_id"),
        sa.ForeignKeyConstraint(
            ["call_id", "owner_id"], ["model_calls.id", "model_calls.owner_id"]
        ),
        sa.CheckConstraint("quantity > 0", name="quantity"),
        sa.CheckConstraint(
            "unit IN ('token_in', 'token_cache_write',"
            " 'token_cache_read', 'token_out')",
            name="unit",
        ),
        sa.UniqueConstraint("call_id", "unit"),
    )
    op.create_index("ix_usage_events_owner_id", "usage_events", ["owner_id"])
    append_only("usage_events")


def downgrade() -> None:
    drop_append_only("usage_events")
    op.drop_table("usage_events")
    drop_append_only("model_calls")
    op.drop_table("model_calls")
    op.drop_table("actions")
