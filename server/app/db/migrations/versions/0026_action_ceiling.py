"""Store action reservations and attempt bounds for payer settlement."""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("actions", sa.Column("ceiling_nusd", sa.BigInteger()))
    op.add_column(
        "actions", sa.Column("planned_input_sizes", sa.JSON(none_as_null=True))
    )
    op.add_column("model_call_pending", sa.Column("ceiling_nusd", sa.BigInteger()))
    op.add_column("model_calls", sa.Column("ceiling_nusd", sa.BigInteger()))
    op.add_column(
        "model_calls",
        sa.Column(
            "over_ceiling", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.add_column(
        "model_calls",
        sa.Column(
            "may_have_been_billed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )
    op.add_column("model_calls", sa.Column("missing_usage_units", sa.Integer()))


def downgrade() -> None:
    op.drop_column("model_calls", "missing_usage_units")
    op.drop_column("model_calls", "may_have_been_billed")
    op.drop_column("model_calls", "over_ceiling")
    op.drop_column("model_calls", "ceiling_nusd")
    op.drop_column("model_call_pending", "ceiling_nusd")
    op.drop_column("actions", "ceiling_nusd")
    op.drop_column("actions", "planned_input_sizes")
