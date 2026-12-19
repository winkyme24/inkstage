"""Store scene review runs and findings."""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

RUNS = "review_runs"
FINDINGS = "review_findings"


def upgrade() -> None:
    op.create_table(
        RUNS,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("action_id", sa.Uuid()),
        sa.Column("payer", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("step", sa.String(16)),
        sa.Column("outcome", sa.String(16)),
        sa.Column("error_code", sa.String(100)),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("independence", sa.String(24), nullable=False),
        sa.Column("prompt_versions", sa.JSON(), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("counts", sa.JSON(), nullable=False),
        sa.Column("finished_at", UTCDateTime()),
        sa.Column("erased_at", UTCDateTime()),
        sa.UniqueConstraint("id", "owner_id", name="uq_review_runs_id_owner_id"),
        sa.UniqueConstraint("id", "owner_id", "project_id"),
        sa.ForeignKeyConstraint(
            ("project_id", "owner_id"),
            ("projects.id", "projects.owner_id"),
        ),
        sa.ForeignKeyConstraint(
            ("scene_id", "owner_id", "project_id"),
            ("scenes.id", "scenes.owner_id", "scenes.project_id"),
        ),
        sa.ForeignKeyConstraint(
            ("version_id", "scene_id", "owner_id", "project_id"),
            (
                "scene_versions.id",
                "scene_versions.scene_id",
                "scene_versions.owner_id",
                "scene_versions.project_id",
            ),
        ),
        sa.ForeignKeyConstraint(
            ("action_id", "owner_id", "project_id"),
            ("actions.id", "actions.owner_id", "actions.project_id"),
        ),
    )
    op.create_index("ix_review_runs_owner_id", RUNS, ["owner_id"])
    op.create_index(
        "ix_review_runs_project_scene",
        RUNS,
        ["owner_id", "project_id", "scene_id"],
    )
    active = sa.text("status IN ('queued', 'running')")
    op.create_index(
        "uq_review_runs_active_scene",
        RUNS,
        ["scene_id"],
        unique=True,
        sqlite_where=active,
        postgresql_where=active,
    )
    op.create_table(
        FINDINGS,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("reviewer", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("agreement", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("paragraph", sa.Integer(), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("end", sa.Integer(), nullable=False),
        sa.Column("utf16_start", sa.Integer(), nullable=False),
        sa.Column("utf16_end", sa.Integer(), nullable=False),
        sa.Column("ambiguous", sa.Boolean(), nullable=False),
        sa.Column("quote", sa.Text()),
        sa.Column("note", sa.Text()),
        sa.Column("basis", sa.Text()),
        sa.Column("refs", sa.JSON(), nullable=False),
        sa.UniqueConstraint("id", "owner_id", name="uq_review_findings_id_owner_id"),
        sa.UniqueConstraint("run_id", "position"),
        sa.ForeignKeyConstraint(
            ("project_id", "owner_id"),
            ("projects.id", "projects.owner_id"),
        ),
        sa.ForeignKeyConstraint(
            ("run_id", "owner_id", "project_id"),
            (
                "review_runs.id",
                "review_runs.owner_id",
                "review_runs.project_id",
            ),
        ),
    )
    op.create_index("ix_review_findings_owner_id", FINDINGS, ["owner_id"])


def downgrade() -> None:
    op.drop_table(FINDINGS)
    op.drop_table(RUNS)
