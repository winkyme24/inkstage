import asyncio

from alembic import context
from sqlalchemy import Connection

from app.core.config import Settings
from app.db import models  # noqa: F401 -- register all migration metadata
from app.db.base import Base
from app.db.session import make_engine

settings: Settings = context.config.attributes.get("settings") or Settings()
settings.prepare_data_dir()
assert settings.database_url is not None
extension_name: str | None = context.config.attributes.get("extension_name")
version_table = (
    f"alembic_version_x_{extension_name}" if extension_name else "alembic_version"
)


def include_table(name: str) -> bool:
    if extension_name:
        return name.startswith(f"x_{extension_name}_")
    return not name.startswith(("x_", "alembic_version_x_"))


def include_name(name: str | None, type_: str, parents: object) -> bool:
    return type_ != "table" or (name is not None and include_table(name))


LEGACY_COLUMNS = {
    ("users", "email"),
    ("users", "role"),
    ("users", "created_by_id"),
    ("audit_log", "actor_role"),
}
LEGACY_CONSTRAINTS = {
    "uq_users_email",
    "fk_users_created_by_id_users",
    "ck_users_email_lowercase",
    "ck_users_user_role",
}


def include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    if type_ == "table":
        return name is not None and include_table(name)
    if reflected:
        if type_ == "column":
            table = getattr(obj, "table", None)
            if table is not None and (table.name, name) in LEGACY_COLUMNS:
                return False
        if (
            type_ in {"unique_constraint", "foreign_key_constraint", "check_constraint"}
            and name in LEGACY_CONSTRAINTS
        ):
            return False
    return True


def run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_as_batch=True,
        version_table=version_table,
        include_name=include_name,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    assert settings.database_url is not None
    engine = make_engine(settings.database_url)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    context.configure(
        url=settings.database_url,
        target_metadata=Base.metadata,
        render_as_batch=True,
        version_table=version_table,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(run_online())
