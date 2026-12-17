import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from secrets import token_urlsafe
from shutil import copyfile

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.append_only import AppendOnlyMixin
from app.core.config import Settings
from app.core.security import Passwords
from app.db.base import Base
from app.db.models.accounts import Status, User
from app.db.session import make_engine, make_session_factory
from tests.test_identities import IsolationIdentity, install_identity

SAMPLE_PASSWORD = "invented-pass-123"
AccountFactory = Callable[..., Awaitable[User]]


@pytest.fixture(autouse=True)
def test_identity(
    monkeypatch: pytest.MonkeyPatch, replace_extension_entry_points: pytest.MonkeyPatch
) -> None:
    install_identity(monkeypatch, IsolationIdentity)


@pytest.fixture(scope="session")
def migrated_account_tables(migrated_account_db: Path | None) -> dict[str, bool]:
    # Extension discovery during migration maps the installed tables before a
    # particular test can replace the entry points and remove their mappings.
    return {
        mapper.local_table.name: issubclass(mapper.class_, AppendOnlyMixin)
        for mapper in Base.registry.mappers
    }


async def clear_postgresql_accounts(url: str, migrated_tables: dict[str, bool]) -> None:
    engine = make_engine(url)
    try:
        quote = engine.dialect.identifier_preparer.quote
        protected = [
            (quote(name), quote(f"{name}_no_truncate"))
            for name in sorted(
                name for name, append_only in migrated_tables.items() if append_only
            )
        ]
        tables = ", ".join(quote(name) for name in migrated_tables)
        # Keep the production guards enabled during tests. Disabling, truncating, and
        # re-enabling in one transaction also restores the guards if cleanup fails.
        async with engine.begin() as connection:
            for table, trigger in protected:
                await connection.exec_driver_sql(
                    f"ALTER TABLE {table} DISABLE TRIGGER {trigger}"
                )
            await connection.exec_driver_sql(f"TRUNCATE TABLE {tables}")
            for table, trigger in protected:
                await connection.exec_driver_sql(
                    f"ALTER TABLE {table} ENABLE TRIGGER {trigger}"
                )
    finally:
        await engine.dispose()


@pytest.fixture(autouse=True)
async def account_db(
    migrated_account_db: Path | None,
    migrated_account_tables: dict[str, bool],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[None]:
    monkeypatch.setenv("INKSTAGE_DATABASE_URL", settings.database_url)
    if migrated_account_db is not None:
        destination = settings.data_dir.parent / "test.db"
        await asyncio.to_thread(copyfile, migrated_account_db, destination)
    try:
        yield
    finally:
        if migrated_account_db is None:
            await clear_postgresql_accounts(
                settings.database_url, migrated_account_tables
            )


@pytest.fixture
async def passwords(settings: Settings) -> Passwords:
    instance = Passwords(settings)
    await instance.initialize()
    return instance


@pytest.fixture
def account_factory(
    engine: AsyncEngine, passwords: Passwords, account_db: None
) -> AccountFactory:
    async def create(
        *,
        local_owner: bool = False,
        password: str | None = SAMPLE_PASSWORD,
        must_change: bool = False,
        status: Status = Status.ACTIVE,
        locale: str = "en",
        onboarded: bool = True,
        show_adopted_password: bool = False,
    ) -> User:
        async with make_session_factory(engine).begin() as session:
            user = User(
                password_hash=await passwords.hash(password) if password else "",
                display_name="Invented sample",
                onboarded=onboarded,
                status=status,
                locale=locale,
                must_change_password=must_change,
                local_installation_id=token_urlsafe(32) if local_owner else None,
                local_show_adopted_password=show_adopted_password,
            )
            session.add(user)
            await session.flush()
            return user

    return create
