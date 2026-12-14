"""Store local installation state and the separate session key hash."""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("local_installation_id", sa.String(43)))
    op.add_column(
        "users",
        sa.Column(
            "local_show_adopted_password",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "local_onboarded", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "local_network_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column("sessions", sa.Column("key_hash", sa.String(64)))


def downgrade() -> None:
    op.drop_column("sessions", "key_hash")
    op.drop_column("users", "local_network_enabled")
    op.drop_column("users", "local_onboarded")
    op.drop_column("users", "local_show_adopted_password")
    op.drop_column("users", "local_installation_id")
