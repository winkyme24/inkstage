"""Remember which follow-ups were made from a finding."""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name in ("finding_gap_created", "finding_rule_created"):
        op.add_column(
            "assist_items",
            sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade() -> None:
    # Both columns are independent. Keep the referenced parent table in place.
    op.drop_column("assist_items", "finding_rule_created")
    op.drop_column("assist_items", "finding_gap_created")
