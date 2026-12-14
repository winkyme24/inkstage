import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

SCENE_VERSION_FK = "fk_x_suite_sample_records_scene_version_id_scene_versions"


def upgrade() -> None:
    with op.batch_alter_table("x_suite_sample_records") as table:
        table.add_column(
            sa.Column(
                "snapshot", sa.JSON(), nullable=False, server_default=sa.text("'{}'")
            )
        )
        table.add_column(sa.Column("scene_version_id", sa.Uuid()))
        table.create_foreign_key(
            SCENE_VERSION_FK,
            "scene_versions",
            ["scene_version_id", "owner_id"],
            ["id", "owner_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("x_suite_sample_records") as table:
        table.drop_constraint(SCENE_VERSION_FK, type_="foreignkey")
        table.drop_column("scene_version_id")
        table.drop_column("snapshot")
