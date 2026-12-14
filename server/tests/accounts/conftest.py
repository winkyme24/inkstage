import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from shutil import copyfile
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.append_only import AppendOnlyMixin
from app.core.config import Settings
from app.core.identity.email import EmailIdentity
from app.core.permissions import Role
from app.core.security import Passwords
from app.db.base import Base
from app.db.models.accounts import Status, User
from app.db.session import make_engine, make_session_factory
from tests.test_identities import install_identity

SAMPLE_PASSWORD = "invented-pass-123"
AccountFactory = Callable[..., Awaitable[User]]


@pytest.fixture(autouse=True)
def legacy_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep testing the unmounted implementation until P3 removes it.
    install_identity(monkeypatch, EmailIdentity)


async def clear_postgresql_accounts(url: str) -> None:
    engine = make_engine(url)
    try:
        quote = engine.dialect.identifier_preparer.quote
        protected = [
            (quote(name), quote(f"{name}_no_truncate"))
            for name in sorted(
                mapper.local_table.name
                for mapper in Base.registry.mappers
                if issubclass(mapper.class_, AppendOnlyMixin)
            )
        ]
        tables = ", ".join(quote(table.name) for table in Base.metadata.tables.values())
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
            await clear_postgresql_accounts(settings.database_url)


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
        role: Role = Role.USER,
        *,
        email: str | None = None,
        must_change: bool = False,
        status: Status = Status.ACTIVE,
        locale: str = "en",
        onboarded: bool = True,
    ) -> User:
        async with make_session_factory(engine).begin() as session:
            user = User(
                email=email or f"{uuid4().hex}@example.test",
                password_hash=await passwords.hash(SAMPLE_PASSWORD),
                display_name="Invented sample",
                onboarded=onboarded,
                role=role,
                status=status,
                locale=locale,
                must_change_password=must_change,
            )
            session.add(user)
            await session.flush()
            return user

    return create
