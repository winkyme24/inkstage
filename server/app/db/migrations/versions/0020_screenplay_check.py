"""Distinguish an author's screenplay check from its initial prose baseline."""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "scene_adaptations",
        sa.Column(
            "checked_explicitly",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("scene_adaptations", "checked_explicitly")
