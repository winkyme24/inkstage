from dataclasses import replace
from importlib import import_module

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.permissions import Role
from app.db.models import User
from app.db.session import make_write_session_factory
from app.extensions.loader import LoadedExtension, discover_extensions
from app.services.identity import create_user
from tests.accounts.conftest import account_db, migrated_account_tables, passwords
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
