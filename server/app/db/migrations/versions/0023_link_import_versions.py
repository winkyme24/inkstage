"""Link imported scene versions to receipts in the same project and account."""

from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

RECEIPTS = "manuscript_receipts"
VERSIONS = "scene_versions"
PARENT_KEY = ["id", "owner_id", "project_id"]
UNIQUE = "uq_manuscript_receipts_id_owner_id_project_id"
FOREIGN = "fk_scene_versions_import_id_manuscript_receipts"


@contextmanager
def batch_foreign_keys() -> Iterator[None]:
    connection = op.get_bind()
    if connection.dialect.name != "sqlite":
        yield
        return
    # SQLite recreates both tables. Existing chosen versions and adaptations
    # still point to the same rows after the replacements.
    connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")
    yield
    if connection.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        raise RuntimeError("Invalid foreign key after linking manuscript receipts")
    connection.exec_driver_sql("PRAGMA defer_foreign_keys=OFF")


def upgrade() -> None:
    receipts = sa.table(RECEIPTS, *(sa.column(key) for key in PARENT_KEY))
    versions = sa.table(
        VERSIONS, *(sa.column(key) for key in ("import_id", *PARENT_KEY[1:]))
    )
    matching = sa.select(receipts.c.id).where(
        receipts.c.id == versions.c.import_id,
        receipts.c.owner_id == versions.c.owner_id,
        receipts.c.project_id == versions.c.project_id,
    )
    # Old links that already read as missing cannot be made into references.
    op.execute(
        versions.update()
        .where(versions.c.import_id.is_not(None), ~matching.exists())
        .values(import_id=None)
    )
    with batch_foreign_keys():
        with op.batch_alter_table(RECEIPTS) as batch:
            batch.create_unique_constraint(op.f(UNIQUE), PARENT_KEY)
        with op.batch_alter_table(VERSIONS) as batch:
            batch.create_foreign_key(
                op.f(FOREIGN), RECEIPTS, ["import_id", *PARENT_KEY[1:]], PARENT_KEY
            )


def downgrade() -> None:
    with batch_foreign_keys():
        with op.batch_alter_table(VERSIONS) as batch:
            batch.drop_constraint(op.f(FOREIGN), type_="foreignkey")
        with op.batch_alter_table(RECEIPTS) as batch:
            batch.drop_constraint(op.f(UNIQUE), type_="unique")
