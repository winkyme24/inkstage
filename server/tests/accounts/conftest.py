import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import SERVER_DIR, Settings
from app.core.permissions import Role
from app.core.security import Passwords
from app.db.models.accounts import Status, User
from app.db.session import make_session_factory

SAMPLE_PASSWORD = "invented-pass-123"
AccountFactory = Callable[..., Awaitable[User]]


@pytest.fixture(autouse=True)
async def account_db(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[None]:
    monkeypatch.setenv("INKSTAGE_DATABASE_URL", settings.database_url)
    config = Config(str(SERVER_DIR / "alembic.ini"))
    await asyncio.to_thread(command.upgrade, config, "head")
    try:
        yield
    finally:
        await asyncio.to_thread(command.downgrade, config, "base")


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
    ) -> User:
        async with make_session_factory(engine).begin() as session:
            user = User(
                email=email or f"{uuid4().hex}@example.test",
                password_hash=await passwords.hash(SAMPLE_PASSWORD),
                display_name="Invented sample",
                role=role,
                status=status,
                locale=locale,
                must_change_password=must_change,
            )
            session.add(user)
            await session.flush()
            return user

    return create
