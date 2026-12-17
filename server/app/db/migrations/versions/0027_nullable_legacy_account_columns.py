"""Make legacy account and audit role columns nullable and adopt legacy owners."""

from secrets import token_urlsafe

import sqlalchemy as sa
from alembic import op

from app.db.base import NAMING_CONVENTION
from app.db.migrations.append_only import append_only
from app.db.migrations.batch import batch_foreign_keys

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    users = sa.table(
        "users",
        sa.column("id", sa.Uuid()),
        sa.column("role", sa.String()),
        sa.column("password_hash", sa.String()),
        sa.column("local_installation_id", sa.String()),
        sa.column("local_show_adopted_password", sa.Boolean()),
    )
    has_owner = connection.scalar(
        sa.select(users.c.id).where(users.c.local_installation_id.is_not(None)).limit(1)
    )
    if has_owner is None:
        legacy = connection.execute(
            sa.select(users.c.id, users.c.password_hash)
            .where(users.c.role == "admin")
            .limit(1)
        ).first()
        if legacy is not None:
            connection.execute(
                sa.update(users)
                .where(users.c.id == legacy.id)
                .values(
                    local_installation_id=token_urlsafe(32),
                    local_show_adopted_password=bool(legacy.password_hash),
                )
            )

    with batch_foreign_keys():
        op.drop_index("uq_users_single_admin", table_name="users")
        with op.batch_alter_table(
            "users", naming_convention=NAMING_CONVENTION
        ) as batch:
            batch.alter_column("email", existing_type=sa.String(254), nullable=True)
            batch.alter_column(
                "role",
                existing_type=sa.Enum(
                    "admin",
                    "super_admin",
                    "operator",
                    "user",
                    native_enum=False,
                    create_constraint=True,
                    name="user_role",
                ),
                nullable=True,
            )
        op.create_index(
            "uq_users_local_owner",
            "users",
            [sa.text("(local_installation_id IS NOT NULL)")],
            unique=True,
            sqlite_where=sa.text("local_installation_id IS NOT NULL"),
            postgresql_where=sa.text("local_installation_id IS NOT NULL"),
        )
        with op.batch_alter_table(
            "audit_log", naming_convention=NAMING_CONVENTION
        ) as batch:
            batch.drop_constraint("actor_role", type_="check")
            batch.alter_column("actor_role", existing_type=sa.String(11), nullable=True)
        if connection.dialect.name == "sqlite":
            # Dropping the old table drops its triggers on SQLite.
            append_only("audit_log")


def downgrade() -> None:
    connection = op.get_bind()
    users = sa.table(
        "users",
        sa.column("id", sa.Uuid()),
        sa.column("email", sa.String()),
        sa.column("role", sa.String()),
        sa.column("local_installation_id", sa.String()),
    )
    audit_log = sa.table(
        "audit_log",
        sa.column("id", sa.Uuid()),
        sa.column("actor_role", sa.String()),
    )
    for user_id, local_id in connection.execute(
        sa.select(users.c.id, users.c.local_installation_id).where(
            sa.or_(users.c.email.is_(None), users.c.role.is_(None))
        )
    ).all():
        connection.execute(
            sa.update(users)
            .where(users.c.id == user_id)
            .values(
                email=f"{str(user_id).replace('-', '')}@downgrade.invalid",
                role="admin" if local_id is not None else "user",
            )
        )
    with batch_foreign_keys():
        op.drop_index("uq_users_local_owner", table_name="users")
        with op.batch_alter_table(
            "users", naming_convention=NAMING_CONVENTION
        ) as batch:
            batch.alter_column("email", existing_type=sa.String(254), nullable=False)
            batch.alter_column(
                "role",
                existing_type=sa.Enum(
                    "admin",
                    "super_admin",
                    "operator",
                    "user",
                    native_enum=False,
                    create_constraint=True,
                    name="user_role",
                ),
                nullable=False,
            )
        op.create_index(
            "uq_users_single_admin",
            "users",
            ["role"],
            unique=True,
            sqlite_where=sa.text("role = 'admin'"),
            postgresql_where=sa.text("role = 'admin'"),
        )
        if connection.scalar(
            sa.select(audit_log.c.id).where(audit_log.c.actor_role.is_(None)).limit(1)
        ):
            raise RuntimeError("Cannot downgrade audit_log rows with null actor_role")
        with op.batch_alter_table(
            "audit_log", naming_convention=NAMING_CONVENTION
        ) as batch:
            batch.alter_column(
                "actor_role", existing_type=sa.String(11), nullable=False
            )
            batch.create_check_constraint(
                "actor_role",
                "actor_role IN ('admin', 'super_admin', 'operator', 'system')",
            )
        if connection.dialect.name == "sqlite":
            append_only("audit_log")
