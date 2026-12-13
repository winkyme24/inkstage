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


def run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=Base.metadata, render_as_batch=True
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
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(run_online())
