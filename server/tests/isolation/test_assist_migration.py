import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import (
    JSON,
    Column,
    Connection,
    MetaData,
    Table,
    Uuid,
    inspect,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import SERVER_DIR
from app.db.models import AssistAdoption, AssistItem, Idea, OutlineNode
from app.services.outline import POSITION_GAP
from tests.isolation.registry import AccountFactory
from tests.isolation.test_adoption import item_path, make_node, proposal
from tests.isolation.test_adoption_records import Configured
from tests.isolation.test_adoption_undo import detail_url, post_adoption, undo
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_assist import project
from tests.test_identities import login

pytestmark = pytest.mark.usefixtures("core_migration_db")


async def test_0013_adds_and_drops_equivalence_without_changing_saved_runs(
    client: AsyncClient, configured: Configured, engine: AsyncEngine
) -> None:
    owner, project_id, _, ai = configured
    anchor = await make_node(client, project_id, "Legacy anchor", state="open")
    path, items = await proposal(client, configured, {"node_id": anchor})
    endpoint = item_path(path, items[1])
    body = {"nodes": [{"title": "Beat"}], "fix_anchor": True}
    table = OutlineNode.__table__
    config = Config(str(SERVER_DIR / "alembic.ini"))

    def columns(conn: Connection) -> set[str]:
        return {column["name"] for column in inspect(conn).get_columns("outline_nodes")}

    application_engine: AsyncEngine = ai.meter.read.kw["bind"]
    await application_engine.dispose()
    await engine.dispose()
    try:
        await asyncio.to_thread(command.downgrade, config, "0012")
        async with engine.connect() as conn:
            assert "same_as_revision" not in await conn.run_sync(columns)
            assert (
                await conn.scalar(
                    select(table.c.revision).where(table.c.id == UUID(anchor))
                )
                == 1
            )
        await engine.dispose()
        await asyncio.to_thread(command.upgrade, config, "0013")
        async with engine.connect() as conn:
            at_0013 = await conn.run_sync(columns)
            assert "same_as_revision" in at_0013 and "deletion" not in at_0013
            assert (
                await conn.execute(
                    select(table.c.revision, table.c.same_as_revision).where(
                        table.c.id == UUID(anchor)
                    )
                )
            ).one() == (1, None)
        await engine.dispose()
        # The live app selects fields introduced by migrations after 0013.
        await asyncio.to_thread(command.upgrade, config, "head")
        await login(client, owner)
        adopted = await post_adoption(client, endpoint, **body)
        first_report = await undo(client, detail_url(project_id, adopted))
        assert first_report["complete"]
        readopted = await post_adoption(client, endpoint, **body)
        second_report = await undo(client, detail_url(project_id, readopted))
        assert second_report["complete"]
        await application_engine.dispose()
        await engine.dispose()
        await asyncio.to_thread(command.downgrade, config, "0012")
        async with engine.connect() as conn:
            assert "same_as_revision" not in await conn.run_sync(columns)
            assert (
                await conn.execute(
                    select(table.c.revision, table.c.state).where(
                        table.c.id == UUID(anchor)
                    )
                )
            ).one() == (5, "open")
            history = AssistAdoption.__table__
            stored = dict(
                (await conn.execute(select(history.c.id, history.c.undo_report))).all()
            )
            assert stored == {
                UUID(result["adoption"]["id"]): {
                    key: value
                    for key, value in report.items()
                    if key != "unplaced_elsewhere_node_ids"
                }
                for result, report in (
                    (adopted, first_report),
                    (readopted, second_report),
                )
            }
    finally:
        await engine.dispose()
        await asyncio.to_thread(command.upgrade, config, "head")
    await login(client, owner)
    reply = await client.post(endpoint, json=body)
    assert reply.status_code == 409
    assert reply.json()["error"]["code"] == "assist.anchor_changed"


async def test_0014_restores_a_subtree_deleted_before_trash_metadata(
    client: AsyncClient, configured: Configured, engine: AsyncEngine
) -> None:
    owner, project_id, _, ai = configured
    root = await make_node(client, project_id, "Legacy root")
    child = await make_node(client, project_id, "Legacy child", parent_id=root)
    url = f"/api/projects/{project_id}/outline/nodes"
    table = OutlineNode.__table__
    config = Config(str(SERVER_DIR / "alembic.ini"))
    application_engine: AsyncEngine = ai.meter.read.kw["bind"]
    await application_engine.dispose()
    await engine.dispose()
    try:
        await asyncio.to_thread(command.downgrade, config, "0013")
        async with engine.begin() as conn:
            # At 0013 a subtree delete stamps each newly deleted row with one time.
            deleted_at = datetime(2026, 1, 1, tzinfo=UTC)
            await conn.execute(
                update(table)
                .where(table.c.id.in_((UUID(root), UUID(child))))
                .values(deleted_at=deleted_at, updated_at=deleted_at)
            )
    finally:
        await engine.dispose()
        await asyncio.to_thread(command.upgrade, config, "head")

    await login(client, owner)
    listing = await client.get(url, params={"deleted": True})
    assert listing.status_code == 200, listing.text
    [entry] = listing.json()
    assert entry["id"] == root and entry["children"][0]["id"] == child
    restored = await client.post(f"{url}/{root}/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json()["children"][0]["revision"] == 2


async def test_0010_preserves_existing_nodes_and_idea_verification(
    client: AsyncClient,
    account_factory: AccountFactory,
    engine: AsyncEngine,
) -> None:
    owner = await account_factory()
    await login(client, owner.id)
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


async def test_0012_active_index_and_downgrade_preserves_items(
    client: AsyncClient, configured, engine: AsyncEngine
) -> None:
    owner_id, project_id, _, _ = configured
    node_id = await make_node(client, project_id, "Anchor")
    _, items = await proposal(client, configured, {"node_id": node_id})
    item_id = UUID(items[1]["id"])
    config = Config(str(SERVER_DIR / "alembic.ini"))
    table = AssistAdoption.__table__
    now = datetime.now(UTC)
    values = {
        "owner_id": owner_id,
        "project_id": project_id,
        "item_id": item_id,
        "tool": "free_question",
        "effects": {"schema_version": 1},
        "created_at": now,
        "updated_at": now,
    }
    await engine.dispose()
    try:
        await asyncio.to_thread(command.downgrade, config, "0011")
        async with engine.connect() as conn:
            assert not await conn.run_sync(
                lambda sync: inspect(sync).has_table("assist_adoptions")
            )
            assert (
                await conn.scalar(
                    select(AssistItem.__table__.c.id).where(
                        AssistItem.__table__.c.id == item_id
                    )
                )
                == item_id
            )
        await engine.dispose()
        await asyncio.to_thread(command.upgrade, config, "0012")
        async with engine.begin() as conn:
            assert await conn.scalar(select(table.c.id)) is None
            await conn.execute(table.insert().values(id=uuid4(), **values))
            with pytest.raises(IntegrityError):
                async with conn.begin_nested():
                    await conn.execute(table.insert().values(id=uuid4(), **values))
            await conn.execute(
                table.insert().values(id=uuid4(), undone_at=now, **values)
            )
            await conn.execute(
                table.insert().values(id=uuid4(), undone_at=now, **values)
            )
            assert len((await conn.scalars(select(table.c.id))).all()) == 3
        await engine.dispose()
        await asyncio.to_thread(command.downgrade, config, "0011")
        async with engine.connect() as conn:
            assert not await conn.run_sync(
                lambda sync: inspect(sync).has_table("assist_adoptions")
            )
            assert (
                await conn.scalar(
                    select(AssistItem.__table__.c.id).where(
                        AssistItem.__table__.c.id == item_id
                    )
                )
                == item_id
            )
    finally:
        await engine.dispose()
        await asyncio.to_thread(command.upgrade, config, "head")


async def test_0011_backfills_legacy_unplaced_order(
    client: AsyncClient, account_factory: AccountFactory, engine: AsyncEngine
) -> None:
    owner = await account_factory()
    await login(client, owner.id)
    project_id = await project(client)
    ids = []
    for title in ("Older", "Newer", "Same time"):
        response = await client.post(
            f"/api/projects/{project_id}/outline/nodes",
            json={"title": title, "unplaced": True},
        )
        assert response.status_code == 201
        ids.append(UUID(response.json()["id"]))

    config = Config(str(SERVER_DIR / "alembic.ini"))
    table = OutlineNode.__table__
    await engine.dispose()
    try:
        await asyncio.to_thread(command.downgrade, config, "0010")
        async with engine.begin() as conn:
            for node_id, day in zip(ids, (1, 2, 2), strict=True):
                await conn.execute(
                    update(table)
                    .where(table.c.id == node_id)
                    .values(created_at=datetime(2026, 1, day, tzinfo=UTC))
                )
        await engine.dispose()
        await asyncio.to_thread(command.upgrade, config, "0011")
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(table.c.id, table.c.unplaced_order, table.c.revision)
                    .where(table.c.project_id == project_id)
                    .order_by(table.c.unplaced_order)
                )
            ).all()
        assert rows == [
            (node_id, index * POSITION_GAP, 1)
            for index, node_id in enumerate([*sorted(ids[1:], reverse=True), ids[0]], 1)
        ]
    finally:
        await engine.dispose()
        await asyncio.to_thread(command.upgrade, config, "head")
