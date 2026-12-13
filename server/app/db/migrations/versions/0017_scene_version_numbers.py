"""Give each scene version a permanent number within its format."""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("scene_versions", sa.Column("version_number", sa.Integer()))
    versions = sa.table(
        "scene_versions",
        sa.column("id"),
        sa.column("scene_id"),
        sa.column("format"),
        sa.column("created_at"),
        sa.column("version_number"),
    )
    numbered = sa.select(
        versions.c.id,
        sa.func.row_number()
        .over(
            partition_by=(versions.c.scene_id, versions.c.format),
            order_by=(versions.c.created_at, versions.c.id),
        )
        .label("number"),
    ).cte()
    op.execute(
        versions.update().values(
            version_number=sa.select(numbered.c.number)
            .where(numbered.c.id == versions.c.id)
            .scalar_subquery()
        )
    )
    op.create_index(
        "ix_scene_versions_number",
        "scene_versions",
        ["scene_id", "format", "version_number"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_scene_versions_number", table_name="scene_versions")
    op.drop_column("scene_versions", "version_number")
