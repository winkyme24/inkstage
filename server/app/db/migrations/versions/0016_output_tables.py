"""Add layouts, adaptations and format-specific version provenance."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

VERSION_KEY = ("id", "scene_id", "owner_id", "project_id")
VERSION_TARGET = tuple(f"scene_versions.{name}" for name in VERSION_KEY)
ORIGINS = "'generated', 'author', 'edited', 'mixed'"
MOMENTS = "'generated', 'kept', 'chosen', 'before_replace', 'conflict', 'base'"
FORMATS = "format IN ('prose', 'screenplay')"


@contextmanager
def preserve_scene_choices() -> Iterator[None]:
    if op.get_bind().dialect.name != "sqlite":
        yield
        return
    # SQLite must be able to replace the referenced table with FK checks on.
    op.execute(
        "CREATE TEMP TABLE output_migration_choices AS "
        "SELECT id, chosen_version_id FROM scenes WHERE chosen_version_id IS NOT NULL"
    )
    op.execute("UPDATE scenes SET chosen_version_id = NULL")
    yield
    op.execute(
        "UPDATE scenes SET chosen_version_id = "
        "(SELECT chosen_version_id FROM output_migration_choices WHERE id = scenes.id)"
    )
    op.execute("DROP TABLE output_migration_choices")


def change_versions(*, upgrade: bool) -> None:
    with preserve_scene_choices(), op.batch_alter_table("scene_versions") as batch:
        for constraint in ("origin", "saved_as", "format"):
            batch.drop_constraint(
                op.f(f"ck_scene_versions_{constraint}"), type_="check"
            )
        origins = ORIGINS + ", 'imported'" if upgrade else ORIGINS
        moments = MOMENTS + ", 'imported'" if upgrade else MOMENTS
        batch.create_check_constraint(
            op.f("ck_scene_versions_origin"), f"origin IN ({origins})"
        )
        batch.create_check_constraint(
            op.f("ck_scene_versions_saved_as"), f"saved_as IN ({moments})"
        )
        batch.create_check_constraint(
            op.f("ck_scene_versions_format"), FORMATS if upgrade else "format = 'prose'"
        )
        name = op.f("fk_scene_versions_source_version_id_scene_versions")
        if upgrade:
            batch.add_column(sa.Column("import_id", sa.Uuid()))
            batch.add_column(sa.Column("source_version_id", sa.Uuid()))
            batch.create_foreign_key(
                name,
                "scene_versions",
                ["source_version_id", *VERSION_KEY[1:]],
                list(VERSION_KEY),
            )
        else:
            batch.drop_constraint(name, type_="foreignkey")
            batch.drop_column("source_version_id")
            batch.drop_column("import_id")


def child_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )


def child_constraints(table: str) -> tuple[sa.Constraint, ...]:
    return (
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
        sa.UniqueConstraint("id", "owner_id", name=f"uq_{table}_id_owner_id"),
        sa.ForeignKeyConstraint(
            ("owner_id",), ("users.id",), name=op.f(f"fk_{table}_owner_id_users")
        ),
        sa.ForeignKeyConstraint(
            ("project_id", "owner_id"),
            ("projects.id", "projects.owner_id"),
            name=op.f(f"fk_{table}_project_id_projects"),
        ),
    )


def upgrade() -> None:
    change_versions(upgrade=True)
    with op.batch_alter_table("scene_drafts") as batch:
        batch.create_check_constraint(op.f("ck_scene_drafts_format"), FORMATS)
        batch.add_column(sa.Column("source_version_id", sa.Uuid()))
        batch.create_foreign_key(
            op.f("fk_scene_drafts_source_version_id_scene_versions"),
            "scene_versions",
            ["source_version_id", *VERSION_KEY[1:]],
            list(VERSION_KEY),
        )
    op.create_table(
        "output_layouts",
        *child_columns(),
        sa.Column("form", sa.String(16), nullable=False),
        sa.Column("settings", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("marks", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("act_records", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        *child_constraints("output_layouts"),
        sa.CheckConstraint(
            "form IN ('novel', 'screenplay')", name=op.f("ck_output_layouts_form")
        ),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_output_layouts_revision")),
        sa.UniqueConstraint(
            "project_id", "form", name=op.f("uq_output_layouts_project_id")
        ),
    )
    op.create_table(
        "scene_adaptations",
        *child_columns(),
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("form", sa.String(16), nullable=False),
        sa.Column("chosen_version_id", sa.Uuid()),
        sa.Column("checked_version_id", sa.Uuid()),
        *child_constraints("scene_adaptations"),
        sa.CheckConstraint(
            "form = 'screenplay'", name=op.f("ck_scene_adaptations_form")
        ),
        sa.UniqueConstraint(
            "scene_id", "form", name=op.f("uq_scene_adaptations_scene_id")
        ),
        sa.ForeignKeyConstraint(
            ("scene_id", "owner_id", "project_id"),
            ("scenes.id", "scenes.owner_id", "scenes.project_id"),
            name=op.f("fk_scene_adaptations_scene_id_scenes"),
        ),
        *(
            sa.ForeignKeyConstraint(
                (column, *VERSION_KEY[1:]),
                VERSION_TARGET,
                name=op.f(f"fk_scene_adaptations_{column}_scene_versions"),
            )
            for column in ("chosen_version_id", "checked_version_id")
        ),
    )
    for table in ("output_layouts", "scene_adaptations"):
        op.create_index(op.f(f"ix_{table}_owner_id"), table, ["owner_id"])


def downgrade() -> None:
    # The older schema cannot store these rows or their provenance.
    for table, clause in (
        ("output_layouts", ""),
        ("scene_adaptations", ""),
        (
            "scene_versions",
            " WHERE format <> 'prose' OR origin = 'imported' "
            "OR saved_as = 'imported' OR import_id IS NOT NULL "
            "OR source_version_id IS NOT NULL",
        ),
        ("scene_drafts", " WHERE format <> 'prose' OR source_version_id IS NOT NULL"),
    ):
        if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {table}{clause} LIMIT 1")):
            raise RuntimeError(
                "Downgrade would discard text output data. "
                "Keep a version 3 project bundle for a compatible Inkstage version. "
                "An older Inkstage cannot read that bundle."
            )
    op.drop_table("scene_adaptations")
    op.drop_table("output_layouts")
    with op.batch_alter_table("scene_drafts") as batch:
        batch.drop_constraint(
            op.f("fk_scene_drafts_source_version_id_scene_versions"), type_="foreignkey"
        )
        batch.drop_column("source_version_id")
        batch.drop_constraint(op.f("ck_scene_drafts_format"), type_="check")
    change_versions(upgrade=False)
