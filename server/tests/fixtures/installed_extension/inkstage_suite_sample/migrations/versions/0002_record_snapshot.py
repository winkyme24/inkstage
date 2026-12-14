import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "x_suite_sample_records",
        sa.Column(
            "snapshot", sa.JSON(), nullable=False, server_default=sa.text("'{}'")
        ),
    )


def downgrade() -> None:
    with op.batch_alter_table("x_suite_sample_records") as table:
        table.drop_column("snapshot")
