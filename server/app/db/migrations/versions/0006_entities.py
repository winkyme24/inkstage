"""Add project entities and their immutable revisions."""

from typing import Any

import sqlalchemy as sa
from alembic import op

from app.db.migrations.append_only import append_only, drop_append_only
from app.db.types import UTCDateTime

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def project_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )


def project_key() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ("project_id", "owner_id"), ("projects.id", "projects.owner_id")
    )


def upgrade() -> None:
    op.create_table(
        "entities",
        *project_columns(),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("aliases", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("summary", sa.String(2000)),
        sa.Column("data", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("provenance", sa.String(24)),
        sa.Column("sources", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("secret", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("deleted_at", UTCDateTime()),
        project_key(),
        sa.UniqueConstraint("id", "owner_id", name="uq_entities_id_owner_id"),
        sa.UniqueConstraint(
            "id", "owner_id", "project_id", name="uq_entities_id_owner_project"
        ),
        sa.CheckConstraint(
            "kind IN ('character','place','faction','item','lore')", name="kind"
        ),
        sa.CheckConstraint("revision >= 1", name="positive_revision"),
    )
    op.create_index("ix_entities_owner_id", "entities", ["owner_id"])
    op.create_index("ix_entities_project_kind", "entities", ["project_id", "kind"])
    op.create_index("ix_entities_project_name", "entities", ["project_id", "name"])
    op.create_table(
        "entity_revisions",
        *project_columns(),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("note", sa.String(500)),
        project_key(),
        sa.UniqueConstraint("id", "owner_id", name="uq_entity_revisions_id_owner_id"),
        sa.ForeignKeyConstraint(
            ("entity_id", "owner_id"), ("entities.id", "entities.owner_id")
        ),
        sa.ForeignKeyConstraint(
            ("entity_id", "owner_id", "project_id"),
            ("entities.id", "entities.owner_id", "entities.project_id"),
            name="fk_entity_revisions_entity_owner_project",
        ),
        sa.UniqueConstraint(
            "entity_id", "revision", name="uq_entity_revisions_entity_revision"
        ),
        sa.CheckConstraint("revision >= 1", name="positive_revision"),
    )
    op.create_index("ix_entity_revisions_owner_id", "entity_revisions", ["owner_id"])
    append_only("entity_revisions", unique_key=("entity_id", "revision"))


def downgrade() -> None:
    drop_append_only("entity_revisions")
    op.drop_table("entity_revisions")
    op.drop_table("entities")
