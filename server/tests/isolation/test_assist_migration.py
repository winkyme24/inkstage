import asyncio
from uuid import UUID

from alembic import command
from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import JSON, Column, MetaData, Table, Uuid, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import SERVER_DIR
from app.db.models import Idea, OutlineNode
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login
from tests.isolation.test_assist import project


async def test_0010_preserves_existing_nodes_and_idea_verification(
    client: AsyncClient,
    account_factory: AccountFactory,
    engine: AsyncEngine,
) -> None:
    owner = await account_factory()
    await login(client, owner.email)
    project_id = await project(client)
    reply = await client.post(
        f"/api/projects/{project_id}/outline/nodes", json={"title": "Existing outline"}
    )
    assert reply.status_code == 201
    node_id = UUID(reply.json()["id"])
    reply = await client.post(
        f"/api/projects/{project_id}/outline/nodes",
        json={"title": "Existing child", "parent_id": str(node_id)},
    )
    assert reply.status_code == 201
    child_id = UUID(reply.json()["id"])
    reply = await client.post(
        f"/api/projects/{project_id}/ideas", json={"text": "Existing idea"}
    )
    assert reply.status_code == 201
    idea_id = UUID(reply.json()["id"])

    config = Config(str(SERVER_DIR / "alembic.ini"))
    # Use the test database configured by account_db and avoid reusing cached
    # PostgreSQL statements across DDL runs on separate connections.
    await engine.dispose()
    old_ideas = Table(
        "ideas",
        MetaData(),
        Column("id", Uuid(), primary_key=True),
        Column("check", JSON(), quote=True),
    )
    saved = {"summary": "Sample legacy verification"}
    try:
        await asyncio.to_thread(command.downgrade, config, "0009")
        async with engine.begin() as conn:
            await conn.execute(
                update(old_ideas).where(old_ideas.c.id == idea_id).values(check=saved)
            )
        await engine.dispose()
        await asyncio.to_thread(command.upgrade, config, "0010")
        async with engine.connect() as conn:
            assert (
                await conn.scalar(
                    select(Idea.__table__.c.verification).where(
                        Idea.__table__.c.id == idea_id
                    )
                )
            ) == saved
            nodes = OutlineNode.__table__
            assert (
                await conn.scalar(select(nodes.c.revision).where(nodes.c.id == node_id))
            ) == 1
            assert (
                await conn.execute(
                    select(nodes.c.revision, nodes.c.parent_id).where(
                        nodes.c.id == child_id
                    )
                )
            ).one() == (1, node_id)
        await engine.dispose()
        await asyncio.to_thread(command.downgrade, config, "0009")
        async with engine.connect() as conn:
            assert (
                await conn.scalar(
                    select(old_ideas.c.check).where(old_ideas.c.id == idea_id)
                )
            ) == saved
    finally:
        await engine.dispose()
        await asyncio.to_thread(command.upgrade, config, "head")
