"""Accounts, revocable sessions and append-only management audit."""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(512), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "admin",
                "super_admin",
                "operator",
                "user",
                native_enum=False,
                create_constraint=True,
                name="user_role",
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "disabled",
                native_enum=False,
                create_constraint=True,
                name="user_status",
            ),
            nullable=False,
        ),
        sa.Column("locale", sa.String(16), nullable=False),
        sa.Column("must_change_password", sa.Boolean(), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.CheckConstraint("email = lower(email)", name="email_lowercase"),
    )
    op.create_index(
        "uq_users_single_admin",
        "users",
        ["role"],
        unique=True,
        sqlite_where=sa.text("role = 'admin'"),
        postgresql_where=sa.text("role = 'admin'"),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("actor_role", sa.String(11), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_id", sa.Uuid()),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "actor_role IN ('admin', 'super_admin', 'operator', 'system')",
            name="actor_role",
        ),
    )
    if op.get_bind().dialect.name == "sqlite":
        for operation in ("UPDATE", "DELETE"):
            op.execute(f"""
                CREATE TRIGGER audit_log_no_{operation.lower()}
                BEFORE {operation} ON audit_log
                BEGIN SELECT RAISE(ABORT, 'Audit entries are append-only'); END
            """)
        # SQLite REPLACE can skip DELETE triggers on default connections.
        op.execute("""
            CREATE TRIGGER audit_log_no_replace
            BEFORE INSERT ON audit_log
            WHEN EXISTS (SELECT 1 FROM audit_log WHERE id = NEW.id)
            BEGIN SELECT RAISE(ABORT, 'Audit entries are append-only'); END
        """)
    else:
        op.execute("""
            CREATE FUNCTION inkstage_reject_audit_mutation() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'Audit entries are append-only'; END;
            $$
        """)
        op.execute("""
            CREATE TRIGGER audit_log_append_only
            BEFORE UPDATE OR DELETE ON audit_log
            FOR EACH ROW EXECUTE FUNCTION inkstage_reject_audit_mutation()
        """)
        # TRUNCATE bypasses row-level DELETE triggers on PostgreSQL.
        op.execute("""
            CREATE TRIGGER audit_log_no_truncate
            BEFORE TRUNCATE ON audit_log
            FOR EACH STATEMENT EXECUTE FUNCTION inkstage_reject_audit_mutation()
        """)


def downgrade() -> None:
    op.drop_table("audit_log")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION inkstage_reject_audit_mutation()")
    op.drop_index("ix_sessions_user_id", table_name="sessions")
    op.drop_table("sessions")
    op.drop_index("uq_users_single_admin", table_name="users")
    op.drop_table("users")
