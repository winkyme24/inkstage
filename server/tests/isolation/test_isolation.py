from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import UniqueConstraint, delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import aliased

from app.core.ownership import OwnedMixin, OwnedRepository, unscoped
from app.core.permissions import Role
from app.db.base import Base
from app.db.models import Credential, Project
from app.db.session import make_session_factory
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login

from .test_usage_isolation import METERING_REGISTRY


@dataclass(frozen=True)
class Resource:
    create: Callable[[AsyncClient], Awaitable[UUID]]
    collection: str
    changes: dict[str, object]
    detail_read: bool = False


async def create_project(client: AsyncClient) -> UUID:
    response = await client.post(
        "/api/projects", json={"name": "Sample project", "writing_language": "zh-Hans"}
    )
    assert response.status_code == 201
    return UUID(response.json()["id"])


async def create_credential(client: AsyncClient) -> UUID:
    response = await client.post(
        "/api/me/credentials",
        json={"provider": "openai", "label": "Sample", "key": "invented-key-sample"},
    )
    assert response.status_code == 201
    return UUID(response.json()["id"])


REGISTRY: dict[type[OwnedMixin], Resource] = {
    Project: Resource(
        create_project,
        "/api/projects",
        {"name": "Updated project"},
        detail_read=True,
    ),
    Credential: Resource(
        create_credential,
        "/api/me/credentials",
        {"label": "Updated credential"},
    ),
}

# These tables store account, authentication and platform audit infrastructure.
# They have no creative-content owner and are deliberately excluded from isolation.
INFRASTRUCTURE_TABLES = frozenset({"users", "sessions", "audit_log"})


def test_isolation_registry_covers_all_owned_models() -> None:
    owned = {
        mapper.class_
        for mapper in Base.registry.mappers
        if issubclass(mapper.class_, OwnedMixin)
    }
    assert owned == set(REGISTRY) | set(METERING_REGISTRY)
    owned_tables = {model.__tablename__ for model in owned}
    assert not owned_tables & INFRASTRUCTURE_TABLES
    assert set(Base.metadata.tables) == owned_tables | INFRASTRUCTURE_TABLES


def test_infrastructure_models_have_no_relationship_to_owned_models() -> None:
    for mapper in Base.registry.mappers:
        if not issubclass(mapper.class_, OwnedMixin):
            for relationship in mapper.relationships:
                assert not issubclass(relationship.mapper.class_, OwnedMixin), (
                    f"{mapper.class_.__name__}.{relationship.key} targets owned data"
                )


def test_owned_foreign_keys_keep_references_within_owner() -> None:
    owned_tables = {
        table
        for mapper in Base.registry.mappers
        if issubclass(mapper.class_, OwnedMixin)
        for table in mapper.tables
    }
    for table in owned_tables:
        assert any(
            isinstance(constraint, UniqueConstraint)
            and tuple(constraint.columns.keys()) == ("id", "owner_id")
            for constraint in table.constraints
        ), f"{table.name} requires UNIQUE (id, owner_id)"
        for foreign_key in table.foreign_key_constraints:
            if foreign_key.referred_table in owned_tables:
                pairs = {
                    (element.parent.name, element.column.name)
                    for element in foreign_key.elements
                }
                assert len(pairs) > 1 and ("owner_id", "owner_id") in pairs, (
                    f"{table.name}: {foreign_key.name} requires a composite "
                    "foreign key pairing the two owner_id columns"
                )


@pytest.mark.parametrize(
    "resource", list(REGISTRY.values()), ids=["projects", "credentials"]
)
@pytest.mark.parametrize("other_role", [Role.USER, Role.ADMIN])
async def test_cross_owner_isolation(
    resource: Resource,
    other_role: Role,
    client: AsyncClient,
    account_factory: AccountFactory,
) -> None:
    owner = await account_factory()
    other = await account_factory(other_role)
    await login(client, owner.email)
    identifier = await resource.create(client)
    assert (await client.get(resource.collection)).json()[0]["id"] == str(identifier)

    client.cookies.clear()
    await login(client, other.email)
    assert (await client.get(resource.collection)).json() == []
    methods = ["PATCH", "DELETE"]
    if resource.detail_read:
        methods.append("GET")
    for method in methods:
        kwargs = {"json": resource.changes} if method == "PATCH" else {}
        foreign = await client.request(
            method, f"{resource.collection}/{identifier}", **kwargs
        )
        absent = await client.request(
            method, f"{resource.collection}/{uuid4()}", **kwargs
        )
        assert foreign.status_code == absent.status_code == 404
        assert foreign.json() == absent.json()
        assert foreign.json()["error"]["code"] == "not_found"

    client.cookies.clear()
    await login(client, owner.email)
    assert (await client.get(resource.collection)).json()[0]["id"] == str(identifier)


async def test_owner_guard(
    engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    user = await account_factory()
    async with make_session_factory(engine).begin() as session:
        repo = OwnedRepository(session, Project, user.id, Project.deleted_at.is_(None))
        created = await repo.create(name="Sample", writing_language="en")
        assert (await repo.get(created.id)).owner_id == user.id
        assert (await repo.list())[0].id == created.id
        for statement in (
            select(Project),
            select(aliased(Project)),
            select(func.count()).select_from(Project.__table__),
            select(select(Project.id).subquery()),
            update(Project).values(name="Blocked"),
            delete(Project),
        ):
            with pytest.raises(RuntimeError, match="requires an owner scope"):
                await session.execute(statement)
        with unscoped("test a content-free aggregate"):
            assert await session.scalar(select(func.count()).select_from(Project)) == 1
            assert await session.scalar(text("SELECT count(*) FROM projects")) == 1
        for statement in (text("SELECT 1"), select(Project).where(text("1 = 1"))):
            with pytest.raises(RuntimeError, match="Textual SQL requires unscoped"):
                await session.execute(statement)
        with pytest.raises(RuntimeError, match="requires an owner scope"):
            await session.execute(select(Project))
        with pytest.raises(ValueError, match="requires a reason"), unscoped(" "):
            pytest.fail("Blank scope bypass reason was accepted")


async def test_owned_flush_insert_is_rejected(
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    async with make_session_factory(engine)() as session:
        session.add(Project(owner_id=user.id, name="Sample", writing_language="en"))
        with pytest.raises(RuntimeError, match="inserts and deletes require unscoped"):
            await session.flush()


async def test_owned_flush_delete_is_rejected(
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    async with make_session_factory(engine)() as session:
        repo = OwnedRepository(session, Project, user.id, Project.deleted_at.is_(None))
        row = await repo.create(name="Sample", writing_language="en")
        await session.delete(row)
        with pytest.raises(RuntimeError, match="inserts and deletes require unscoped"):
            await session.flush()


@pytest.mark.parametrize("allow_unscoped", [False, True])
async def test_owned_flush_cannot_change_owner(
    engine: AsyncEngine,
    account_factory: AccountFactory,
    allow_unscoped: bool,
) -> None:
    user, other = await account_factory(), await account_factory()
    async with make_session_factory(engine)() as session:
        repo = OwnedRepository(session, Project, user.id, Project.deleted_at.is_(None))
        row = await repo.create(name="Sample", writing_language="en")
        row.name = "Updated"
        await session.flush()
        row.owner_id = other.id
        with pytest.raises(RuntimeError, match="owner_id is immutable"):
            if allow_unscoped:
                with unscoped("verify that flush still enforces immutable ownership"):
                    await session.flush()
            else:
                await session.flush()
