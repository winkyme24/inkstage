import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.permissions import Role
from app.db.models.accounts import User
from app.db.session import make_session_factory
from tests.accounts.conftest import AccountFactory


@pytest.mark.parametrize("role", [Role.ADMIN, Role.ADMIN], ids=["first", "second"])
async def test_account_database_starts_empty(
    engine: AsyncEngine, account_factory: AccountFactory, role: Role
) -> None:
    async with make_session_factory(engine)() as session:
        assert await session.scalar(select(User.id)) is None
    await account_factory(role, email="fixture-isolation@example.test")
