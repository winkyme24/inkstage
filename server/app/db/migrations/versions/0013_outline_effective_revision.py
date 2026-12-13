"""Record the equivalent revision of an exactly restored outline node."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "outline_nodes", sa.Column("same_as_revision", sa.Integer(), nullable=True)
    )


def downgrade() -> None:
    # Version 0012's reader forbids extra fields on stored undo reports.
    adoptions = sa.table(
        "assist_adoptions",
        sa.column("id", sa.Uuid()),
        sa.column("undo_report", sa.JSON()),
    )
    connection = op.get_bind()
    reports = connection.execute(
        sa.select(adoptions.c.id, adoptions.c.undo_report).where(
            adoptions.c.undo_report.is_not(None)
        )
    ).all()
    for adoption_id, report in reports:
        if isinstance(report, dict) and report.get("schema_version") in (1, 2):
            report.pop("schema_version")
            report.pop("unplaced_elsewhere_node_ids", None)
            connection.execute(
                adoptions.update()
                .where(adoptions.c.id == adoption_id)
                .values(undo_report=report)
            )
    op.drop_column("outline_nodes", "same_as_revision")
