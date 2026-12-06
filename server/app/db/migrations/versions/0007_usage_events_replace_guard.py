"""Protect the alternate key of usage events from SQLite replacement."""

from alembic import op

from app.db.migrations.append_only import create_sqlite_no_replace_trigger

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def _rebuild_sqlite_trigger(*, unique_key: tuple[str, ...] = ()) -> None:
    if op.get_bind().dialect.name == "sqlite":
        op.execute("DROP TRIGGER usage_events_no_replace")
        create_sqlite_no_replace_trigger("usage_events", unique_key=unique_key)


def upgrade() -> None:
    _rebuild_sqlite_trigger(unique_key=("call_id", "unit"))


def downgrade() -> None:
    _rebuild_sqlite_trigger()
