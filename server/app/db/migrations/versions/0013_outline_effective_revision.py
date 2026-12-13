"""Record the equivalent revision of an exactly restored outline node."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "outline_nodes", sa.Column("same_as_revision", sa.Integer(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("outline_nodes", "same_as_revision")
