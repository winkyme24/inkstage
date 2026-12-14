"""Record the payer of an action and the credential source of each attempt."""

import sqlalchemy as sa
from alembic import op

from app.db.migrations.append_only import append_only
from app.db.migrations.batch import batch_foreign_keys

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "actions",
        sa.Column("payer", sa.Text(), nullable=False, server_default="own_keys"),
    )
    op.add_column(
        "actions",
        sa.Column(
            "payer_error", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    with batch_foreign_keys():
        for table in ("model_calls", "model_call_pending"):
            with op.batch_alter_table(table) as batch:
                batch.add_column(sa.Column("credential_ref", sa.String(64)))
                batch.alter_column(
                    "credential_id", existing_type=sa.Uuid(), nullable=True
                )
                batch.create_check_constraint(
                    "credential_source",
                    "(credential_id IS NULL) <> (credential_ref IS NULL)",
                )
        if op.get_bind().dialect.name == "sqlite":
            # Dropping the old table drops its triggers on SQLite.
            append_only("model_calls")


def downgrade() -> None:
    actions = sa.table("actions", sa.column("payer"))
    if op.get_bind().scalar(
        sa.select(sa.literal(1))
        .select_from(actions)
        .where(actions.c.payer != "own_keys")
        .limit(1)
    ):
        raise RuntimeError("Cannot downgrade a database with extension payer actions")
    with batch_foreign_keys():
        for table in ("model_call_pending", "model_calls"):
            with op.batch_alter_table(table) as batch:
                batch.drop_constraint("credential_source", type_="check")
                batch.drop_column("credential_ref")
                batch.alter_column(
                    "credential_id", existing_type=sa.Uuid(), nullable=False
                )
        if op.get_bind().dialect.name == "sqlite":
            append_only("model_calls")
    op.drop_column("actions", "payer_error")
    op.drop_column("actions", "payer")
