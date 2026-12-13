"""Record outline deletion groups and their original slots."""

import sqlalchemy as sa
from alembic import op

revision = "0013_outline_trash"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("outline_nodes", sa.Column("deletion", sa.JSON(none_as_null=True)))


def downgrade() -> None:
    op.drop_column("outline_nodes", "deletion")
