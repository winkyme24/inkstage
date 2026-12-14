import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.config import Settings
from app.core.identity import create_user
from app.core.permissions import Role
from app.db.models import User
from app.db.session import make_engine, make_write_session_factory
from app.extensions.loader import LoadedExtension, discover_extensions
from tests.accounts.conftest import account_db, migrated_account_tables, passwords
from tests.conftest import migrate
from tests.isolation.registry import AccountFactory, extension_contributions
from tests.test_identities import IsolationIdentity, with_identity

__all__ = ["account_db", "account_factory", "migrated_account_tables", "passwords"]


@pytest.fixture(autouse=True)
def test_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    def discover() -> tuple[LoadedExtension, ...]:
        loaded = discover_extensions()
        provider = extension_contributions().identity_provider
        if provider is not None:
            assert any(
                item.name == provider and item.identity is not None for item in loaded
            )
            return loaded
        without_identity = tuple(
            replace(item, identity=None, identity_routers=()) if item.identity else item
            for item in loaded
        )
        return with_identity(without_identity, IsolationIdentity())

    monkeypatch.setattr(import_module("app.main"), "discover_extensions", discover)


@pytest.fixture
def account_factory(engine: AsyncEngine, account_db: None) -> AccountFactory:
    writer = make_write_session_factory(engine)

    async def create(*, management: bool = False, locale: str = "en") -> User:
        fixture = extension_contributions().identity
        async with writer.begin() as session:
            if fixture is not None:
                return await fixture.create_account(
                    session, management=management, locale=locale
                )
            user = await create_user(
                session, display_name="Invented sample", locale=locale
            )
            if management:
                user.role = Role.ADMIN
            return user

    return create


@asynccontextmanager
async def core_migration_url(shared_url: str, directory: Path) -> AsyncIterator[str]:
    url = make_url(shared_url)
    if url.get_backend_name() == "sqlite":
        yield f"sqlite+aiosqlite:///{(directory / 'core-migration.db').as_posix()}"
        return

    schema = f"core_migration_{uuid4().hex}"
    engine = make_engine(shared_url)
    try:
        async with engine.begin() as connection:
            await connection.execute(CreateSchema(schema))
        try:
            # asyncpg applies the DSN's search path to all connections,
            # including the separate ones Alembic uses for DDL.
            yield url.update_query_dict(
                {"dsn": f"postgresql:///?search_path={schema}"}
            ).render_as_string(hide_password=False)
        finally:
            async with engine.begin() as connection:
                await connection.execute(DropSchema(schema, cascade=True))
    finally:
        await engine.dispose()


@pytest.fixture
async def core_migration_db(
    account_db: None,
    replace_extension_entry_points: pytest.MonkeyPatch,
    settings: Settings,
    tmp_path: Path,
) -> AsyncIterator[None]:
    assert settings.database_url is not None
    # Leave the shared account database and its extension schema intact.
    async with core_migration_url(settings.database_url, tmp_path) as url:
        await asyncio.to_thread(migrate, url, settings.data_dir, upgrade=True)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(settings, "database_url", url)
            patch.setenv("INKSTAGE_DATABASE_URL", url)
            patch.setenv("INKSTAGE_DATA_DIR", str(settings.data_dir))
            yield
