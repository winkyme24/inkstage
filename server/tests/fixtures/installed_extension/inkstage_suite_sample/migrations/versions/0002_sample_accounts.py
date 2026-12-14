import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "x_suite_sample_accounts",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("proof_hash", sa.String(), nullable=False),
        sa.Column("management", sa.Boolean(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("x_suite_sample_accounts")
