"""Store explicit order for unplaced outline nodes."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "outline_nodes",
        sa.Column(
            "unplaced_order",
            sa.BigInteger(),
            sa.CheckConstraint(
                "unplaced_order IS NULL OR position IS NULL",
                name=op.f("ck_outline_nodes_unplaced_order"),
            ),
        ),
    )
    op.execute(
        """
        WITH ranked AS (
            SELECT id, ROW_NUMBER() OVER (
                PARTITION BY project_id ORDER BY created_at DESC, id DESC
            ) * 1048576 AS unplaced_order
            FROM outline_nodes
            WHERE position IS NULL
        )
        UPDATE outline_nodes
        SET unplaced_order = ranked.unplaced_order
        FROM ranked
        WHERE outline_nodes.id = ranked.id
        """
    )


def downgrade() -> None:
    op.drop_column("outline_nodes", "unplaced_order")
