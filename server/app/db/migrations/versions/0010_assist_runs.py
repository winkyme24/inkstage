"""Add assist runs, outline revisions, and idea verification."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import sqlalchemy as sa
from alembic import op
from alembic.operations import BatchOperations

from app.db.types import UTCDateTime

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def project_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )


def project_constraints(table: str) -> tuple[sa.Constraint, ...]:
    return (
        sa.UniqueConstraint("id", "owner_id", name=f"uq_{table}_id_owner_id"),
        sa.UniqueConstraint(
            "id", "owner_id", "project_id", name=f"uq_{table}_id_owner_project"
        ),
        sa.ForeignKeyConstraint(
            ("project_id", "owner_id"), ("projects.id", "projects.owner_id")
        ),
    )


ORIGIN_KEY = "fk_outline_nodes_origin_item_id_assist_items"


@contextmanager
def outline_batch() -> Iterator[BatchOperations]:
    # SQLite checks the self-reference when Alembic drops the original table.
    # Stash the links for the batch copy and restore them in the same transaction.
    parents: sa.Table | None = None
    nodes = sa.table(
        "outline_nodes", sa.column("id", sa.Uuid()), sa.column("parent_id", sa.Uuid())
    )
    if op.get_context().dialect.name == "sqlite":
        parents = sa.Table(
            "_outline_parents_0010",
            sa.MetaData(),
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("parent_id", sa.Uuid(), nullable=False),
            prefixes=["TEMPORARY"],
        )
        op.execute(sa.schema.CreateTable(parents))
        op.execute(
            parents.insert().from_select(
                ["id", "parent_id"],
                sa.select(nodes.c.id, nodes.c.parent_id).where(
                    nodes.c.parent_id.is_not(None)
                ),
            )
        )
        op.execute(
            nodes.update().where(nodes.c.parent_id.is_not(None)).values(parent_id=None)
        )
    with op.batch_alter_table("outline_nodes") as batch:
        yield batch
    if parents is not None:
        parent = (
            sa.select(parents.c.parent_id)
            .where(parents.c.id == nodes.c.id)
            .scalar_subquery()
        )
        op.execute(
            nodes.update()
            .where(nodes.c.id.in_(sa.select(parents.c.id)))
            .values(parent_id=parent)
        )
        op.execute(sa.schema.DropTable(parents))


def upgrade() -> None:
    op.create_table(
        "assist_runs",
        *project_columns(),
        sa.Column("tool", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("step", sa.String(32)),
        sa.Column("anchor", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("session_id", sa.Uuid()),
        sa.Column("input", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("options", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("manifest", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("independence", sa.String(16)),
        sa.Column("error_code", sa.String(100)),
        sa.Column("partial", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("action_id", sa.Uuid(), nullable=False),
        sa.Column("finished_at", UTCDateTime()),
        sa.Column("erased_at", UTCDateTime()),
        *project_constraints("assist_runs"),
        sa.UniqueConstraint("action_id", name="uq_assist_runs_action_id"),
        sa.ForeignKeyConstraint(
            ("action_id", "owner_id"), ("actions.id", "actions.owner_id")
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', "
            "'interrupted', 'cancelled')",
            name="status",
        ),
    )
    op.create_index("ix_assist_runs_owner_id", "assist_runs", ["owner_id"])
    op.create_index(
        "ix_assist_runs_owner_status", "assist_runs", ["owner_id", "status"]
    )
    op.create_index(
        "ix_assist_runs_project_created",
        "assist_runs",
        ["project_id", "created_at", "id"],
    )
    op.create_table(
        "assist_items",
        *project_columns(),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("content", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("agreement", sa.String(32)),
        sa.Column(
            "unanchored", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column("verification", sa.JSON(none_as_null=True)),
        sa.Column("state", sa.String(16), server_default="open", nullable=False),
        sa.Column("note", sa.String(500)),
        *project_constraints("assist_items"),
        sa.ForeignKeyConstraint(
            ("run_id", "owner_id", "project_id"),
            ("assist_runs.id", "assist_runs.owner_id", "assist_runs.project_id"),
        ),
        sa.CheckConstraint(
            "kind IN ('option', 'finding', 'question', 'proposal', "
            "'verdict', 'answer')",
            name="kind",
        ),
        sa.CheckConstraint(
            "state IN ('open', 'picked', 'dismissed', 'ignored', 'fixed', 'answered')",
            name="state",
        ),
        sa.CheckConstraint("length(note) <= 500", name="note_length"),
    )
    op.create_index("ix_assist_items_owner_id", "assist_items", ["owner_id"])
    op.create_index(
        "ix_assist_items_run_position", "assist_items", ["run_id", "position"]
    )
    with outline_batch() as batch:
        batch.add_column(
            sa.Column("revision", sa.Integer(), server_default="1", nullable=False)
        )
        batch.create_check_constraint("revision", "revision >= 1")
        batch.create_foreign_key(
            ORIGIN_KEY,
            "assist_items",
            ["origin_item_id", "owner_id", "project_id"],
            ["id", "owner_id", "project_id"],
        )
    with op.batch_alter_table("ideas") as batch:
        batch.alter_column(
            "check", new_column_name="verification", existing_type=sa.JSON()
        )
    op.create_index(
        "ix_ideas_project_created", "ideas", ["project_id", "created_at", "id"]
    )


def downgrade() -> None:
    op.drop_index("ix_ideas_project_created", table_name="ideas")
    with op.batch_alter_table("ideas") as batch:
        batch.alter_column(
            "verification", new_column_name="check", existing_type=sa.JSON()
        )
    with outline_batch() as batch:
        batch.drop_constraint(ORIGIN_KEY, type_="foreignkey")
        batch.drop_constraint(op.f("ck_outline_nodes_revision"), type_="check")
        batch.drop_column("revision")
    op.drop_table("assist_items")
    op.drop_table("assist_runs")
