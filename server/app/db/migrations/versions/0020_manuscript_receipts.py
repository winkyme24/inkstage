"""Move manuscript receipts out of novel layout settings."""

from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

NAME = "manuscript_receipts"
LEGACY_KEY = "_manuscript_receipts"
layouts = sa.table(
    "output_layouts",
    sa.column("id", sa.Uuid()),
    sa.column("owner_id", sa.Uuid()),
    sa.column("project_id", sa.Uuid()),
    sa.column("form", sa.String()),
    sa.column("settings", sa.JSON(none_as_null=True)),
)
receipts = sa.table(
    NAME,
    sa.column("id", sa.Uuid()),
    sa.column("owner_id", sa.Uuid()),
    sa.column("project_id", sa.Uuid()),
    sa.column("created_at", UTCDateTime()),
    sa.column("removed", sa.Boolean()),
    sa.column("data", sa.JSON(none_as_null=True)),
)


def upgrade() -> None:
    op.create_table(
        NAME,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("removed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("data", sa.JSON(none_as_null=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_manuscript_receipts")),
        sa.UniqueConstraint(
            "id", "owner_id", name="uq_manuscript_receipts_id_owner_id"
        ),
        sa.ForeignKeyConstraint(
            ("owner_id",),
            ("users.id",),
            name=op.f("fk_manuscript_receipts_owner_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ("project_id", "owner_id"),
            ("projects.id", "projects.owner_id"),
            name=op.f("fk_manuscript_receipts_project_id_projects"),
        ),
    )
    op.create_index("ix_manuscript_receipts_owner_id", NAME, ["owner_id"])
    op.create_index(
        "ix_manuscript_receipts_owner_id_project_id", NAME, ["owner_id", "project_id"]
    )
    conn = op.get_bind()
    for row in conn.execute(
        sa.select(layouts).where(layouts.c.form == "novel")
    ).mappings():
        settings = dict(row["settings"])
        if LEGACY_KEY not in settings:
            continue
        old_receipts = settings.pop(LEGACY_KEY)
        try:
            for identifier, old_data in old_receipts.items():
                data = dict(old_data)
                conn.execute(
                    receipts.insert().values(
                        id=UUID(identifier),
                        owner_id=row["owner_id"],
                        project_id=row["project_id"],
                        created_at=datetime.fromisoformat(data.pop("created_at")),
                        removed=data.pop("removed", False),
                        data=data,
                    )
                )
        except (AttributeError, KeyError, TypeError, ValueError):
            raise RuntimeError("Invalid legacy manuscript receipt") from None
        conn.execute(
            layouts.update().where(layouts.c.id == row["id"]).values(settings=settings)
        )


def downgrade() -> None:
    conn = op.get_bind()
    copied = 0
    for row in conn.execute(
        sa.select(layouts).where(layouts.c.form == "novel")
    ).mappings():
        stored = conn.execute(
            sa.select(receipts).where(
                receipts.c.project_id == row["project_id"],
                receipts.c.owner_id == row["owner_id"],
            )
        ).mappings()
        legacy = {
            str(item["id"]): {
                **item["data"],
                "created_at": item["created_at"].isoformat(),
                "removed": item["removed"],
            }
            for item in stored
        }
        if legacy:
            settings = {**row["settings"], LEGACY_KEY: legacy}
            conn.execute(
                layouts.update()
                .where(layouts.c.id == row["id"])
                .values(settings=settings)
            )
            copied += len(legacy)
    if copied != conn.scalar(sa.select(sa.func.count(receipts.c.id))):
        raise RuntimeError("Downgrade would discard manuscript receipts")
    op.drop_table(NAME)
