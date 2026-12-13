"""Store the scene workbench and its immutable text versions."""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "writing",
            sa.JSON(none_as_null=True),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    with op.batch_alter_table("actions", schema=None) as batch_op:
        batch_op.create_index(
            "uq_actions_id_owner_project", ["id", "owner_id", "project_id"], unique=True
        )

    with op.batch_alter_table("model_calls", schema=None) as batch_op:
        batch_op.create_index(
            "uq_model_calls_id_owner_project",
            ["id", "owner_id", "project_id"],
            unique=True,
        )
    op.create_table(
        "scenes",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("narrative_pos", sa.BigInteger(), nullable=True),
        sa.Column(
            "status", sa.String(length=16), server_default="idea", nullable=False
        ),
        sa.Column("place_id", sa.Uuid(), nullable=True),
        sa.Column("brief", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("chosen_version_id", sa.Uuid(), nullable=True),
        sa.Column("budget_nusd", sa.BigInteger(), nullable=True),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("deleted_at", UTCDateTime(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.CheckConstraint(
            "status IN ('idea', 'draft')", name=op.f("ck_scenes_status")
        ),
        sa.CheckConstraint("budget_nusd >= 0", name=op.f("ck_scenes_budget")),
        sa.CheckConstraint("narrative_pos > 0", name=op.f("ck_scenes_narrative_pos")),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_scenes_revision")),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_scenes_owner_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["place_id", "owner_id", "project_id"],
            ["entities.id", "entities.owner_id", "entities.project_id"],
            name=op.f("fk_scenes_place_id_entities"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "owner_id"],
            ["projects.id", "projects.owner_id"],
            name=op.f("fk_scenes_project_id_projects"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scenes")),
        sa.UniqueConstraint("id", "owner_id", "project_id", name=op.f("uq_scenes_id")),
        sa.UniqueConstraint("id", "owner_id", name="uq_scenes_id_owner_id"),
    )
    with op.batch_alter_table("scenes", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_scenes_owner_id"), ["owner_id"], unique=False
        )
        batch_op.create_index(
            "ix_scenes_project_position",
            ["project_id", "narrative_pos", "id"],
            unique=False,
        )

    op.create_table(
        "scene_cast",
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("character_id", sa.Uuid(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["character_id", "owner_id", "project_id"],
            ["entities.id", "entities.owner_id", "entities.project_id"],
            name=op.f("fk_scene_cast_character_id_entities"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_scene_cast_owner_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "owner_id"],
            ["projects.id", "projects.owner_id"],
            name=op.f("fk_scene_cast_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["scene_id", "owner_id", "project_id"],
            ["scenes.id", "scenes.owner_id", "scenes.project_id"],
            name=op.f("fk_scene_cast_scene_id_scenes"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scene_cast")),
        sa.UniqueConstraint("id", "owner_id", name="uq_scene_cast_id_owner_id"),
        sa.UniqueConstraint(
            "scene_id", "character_id", name=op.f("uq_scene_cast_scene_id")
        ),
    )
    with op.batch_alter_table("scene_cast", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_scene_cast_owner_id"), ["owner_id"], unique=False
        )

    op.create_table(
        "scene_drafts",
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column(
            "format", sa.String(length=16), server_default="prose", nullable=False
        ),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.String(length=64), nullable=False),
        sa.Column("parent_ids", sa.JSON(none_as_null=True), nullable=False),
        sa.Column(
            "missing_parent_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "missing_model_parent",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_scene_drafts_revision")),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_scene_drafts_owner_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "owner_id"],
            ["projects.id", "projects.owner_id"],
            name=op.f("fk_scene_drafts_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["scene_id", "owner_id", "project_id"],
            ["scenes.id", "scenes.owner_id", "scenes.project_id"],
            name=op.f("fk_scene_drafts_scene_id_scenes"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scene_drafts")),
        sa.UniqueConstraint("id", "owner_id", name="uq_scene_drafts_id_owner_id"),
        sa.UniqueConstraint(
            "scene_id", "format", name=op.f("uq_scene_drafts_scene_id")
        ),
    )
    with op.batch_alter_table("scene_drafts", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_scene_drafts_owner_id"), ["owner_id"], unique=False
        )

    op.create_table(
        "scene_versions",
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("saved_as", sa.String(length=16), nullable=False),
        sa.Column("parent_ids", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("flavour", sa.String(length=16), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column(
            "format", sa.String(length=16), server_default="prose", nullable=False
        ),
        sa.Column("content", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("text_hash", sa.String(length=64), nullable=True),
        sa.Column("stop", sa.String(length=16), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("action_id", sa.Uuid(), nullable=True),
        sa.Column("call_id", sa.Uuid(), nullable=True),
        sa.Column("manifest", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column(
            "ever_chosen", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column("erased_at", UTCDateTime(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.CheckConstraint(
            "flavour IN ('expected', 'surprise')",
            name=op.f("ck_scene_versions_flavour"),
        ),
        sa.CheckConstraint("format = 'prose'", name=op.f("ck_scene_versions_format")),
        sa.CheckConstraint(
            "origin IN ('generated', 'author', 'edited', 'mixed')",
            name=op.f("ck_scene_versions_origin"),
        ),
        sa.CheckConstraint(
            "saved_as IN ('generated', 'kept', 'chosen', "
            "'before_replace', 'conflict', 'base')",
            name=op.f("ck_scene_versions_saved_as"),
        ),
        sa.CheckConstraint(
            "(origin = 'generated') = (saved_as = 'generated')",
            name=op.f("ck_scene_versions_generated_origin"),
        ),
        sa.CheckConstraint(
            "stop IN ('max_tokens', 'cancelled', 'failed', 'interrupted')",
            name=op.f("ck_scene_versions_stop"),
        ),
        sa.CheckConstraint(
            "char_count >= 0", name=op.f("ck_scene_versions_char_count")
        ),
        sa.CheckConstraint(
            "length(note) <= 200", name=op.f("ck_scene_versions_note_length")
        ),
        sa.ForeignKeyConstraint(
            ["action_id", "owner_id", "project_id"],
            ["actions.id", "actions.owner_id", "actions.project_id"],
            name=op.f("fk_scene_versions_action_id_actions"),
        ),
        sa.ForeignKeyConstraint(
            ["call_id", "owner_id", "project_id"],
            ["model_calls.id", "model_calls.owner_id", "model_calls.project_id"],
            name=op.f("fk_scene_versions_call_id_model_calls"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_scene_versions_owner_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "owner_id"],
            ["projects.id", "projects.owner_id"],
            name=op.f("fk_scene_versions_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "owner_id", "project_id"],
            ["assist_runs.id", "assist_runs.owner_id", "assist_runs.project_id"],
            name=op.f("fk_scene_versions_run_id_assist_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["scene_id", "owner_id", "project_id"],
            ["scenes.id", "scenes.owner_id", "scenes.project_id"],
            name=op.f("fk_scene_versions_scene_id_scenes"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scene_versions")),
        sa.UniqueConstraint("id", "owner_id", name="uq_scene_versions_id_owner_id"),
        sa.UniqueConstraint(
            "id",
            "scene_id",
            "owner_id",
            "project_id",
            name=op.f("uq_scene_versions_id"),
        ),
    )
    with op.batch_alter_table("scene_versions", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_scene_versions_owner_id"), ["owner_id"], unique=False
        )
        batch_op.create_index(
            "ix_scene_versions_scene_created",
            ["scene_id", "created_at", "id"],
            unique=False,
        )

    op.create_table(
        "scene_nodes",
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["node_id", "owner_id", "project_id"],
            ["outline_nodes.id", "outline_nodes.owner_id", "outline_nodes.project_id"],
            name=op.f("fk_scene_nodes_node_id_outline_nodes"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_scene_nodes_owner_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "owner_id"],
            ["projects.id", "projects.owner_id"],
            name=op.f("fk_scene_nodes_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["scene_id", "owner_id", "project_id"],
            ["scenes.id", "scenes.owner_id", "scenes.project_id"],
            name=op.f("fk_scene_nodes_scene_id_scenes"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scene_nodes")),
        sa.UniqueConstraint("id", "owner_id", name="uq_scene_nodes_id_owner_id"),
        sa.UniqueConstraint(
            "scene_id", "node_id", name=op.f("uq_scene_nodes_scene_id")
        ),
    )
    with op.batch_alter_table("scene_nodes", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_scene_nodes_owner_id"), ["owner_id"], unique=False
        )
        batch_op.create_index(
            "ix_scene_nodes_project_node", ["project_id", "node_id"], unique=False
        )

    with op.batch_alter_table("scenes") as batch:
        batch.create_foreign_key(
            "fk_scenes_chosen_version",
            "scene_versions",
            ["chosen_version_id", "id", "owner_id", "project_id"],
            ["id", "scene_id", "owner_id", "project_id"],
        )


def downgrade() -> None:
    for table in ("scene_nodes", "scene_drafts", "scene_cast"):
        op.drop_table(table)

    # Clear both sides of the cycle before SQLite rebuilds the scenes table.
    scenes = sa.table("scenes", sa.column("chosen_version_id"))
    op.execute(scenes.update().values(chosen_version_id=None))
    op.execute(sa.table("scene_versions").delete())
    with op.batch_alter_table("scenes") as batch:
        batch.drop_constraint("fk_scenes_chosen_version", type_="foreignkey")
    op.drop_table("scene_versions")
    op.drop_table("scenes")
    op.drop_index("uq_model_calls_id_owner_project", table_name="model_calls")
    op.drop_index("uq_actions_id_owner_project", table_name="actions")
    op.drop_column("projects", "writing")
