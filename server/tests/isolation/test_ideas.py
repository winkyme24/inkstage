from collections.abc import Callable
from datetime import datetime
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import Column, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.base import utc_now
from app.db.models import Idea
from app.db.session import make_session_factory
from app.services.entities import EntityStore, stored_content
from app.services.ideas import IdeaCreate, IdeaPatch, IdeaStore
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login

from .test_isolation import create_project


async def add_idea(client: AsyncClient, path: str, **body: object) -> dict:
    response = await client.post(path, json={"text": "Invented scene idea", **body})
    assert response.status_code == 201, response.text
    return response.json()


async def test_idea_pool_lifecycle_filters_and_tags(
    client: AsyncClient,
    account_factory: AccountFactory,
    caplog: pytest.LogCaptureFixture,
    increasing_created_at: Callable[[Column[datetime]], None],
) -> None:
    caplog.set_level("DEBUG")
    increasing_created_at(Idea.__table__.c.created_at)
    owner = await account_factory()
    await login(client, owner.email)
    project = f"/api/projects/{await create_project(client)}"
    path = f"{project}/ideas"

    first = await add_idea(
        client,
        path,
        text="Invented QUAI near the river",
        tags=["  Straße ", "STRASSE", "River"],
    )
    second = await add_idea(
        client, path, text="Invented ferryman", tags=["strasse", "Night"]
    )
    third = await add_idea(
        client, path, text="Invented quay at NIGHT", tags=[" RIVER ", "night", "Alone"]
    )
    untagged = await add_idea(client, path)
    assert first["tags"] == ["Straße", "River"]
    assert untagged["tags"] == []
    assert first["status"] == "loose" and first["verification"] is None
    first_path = f"{path}/{first['id']}"
    assert (await client.get(first_path)).json() == first

    discarded = await client.patch(first_path, json={"status": "discarded"})
    assert discarded.status_code == 200 and discarded.json()["status"] == "discarded"
    assert discarded.json()["updated_at"] > first["updated_at"]
    page = await client.get(path)
    assert [row["id"] for row in page.json()] == [
        untagged["id"],
        third["id"],
        second["id"],
    ]
    discarded_page = await client.get(path, params={"status": "discarded"})
    assert [row["id"] for row in discarded_page.json()] == [first["id"]]
    all_ideas = await client.get(
        path, params={"status": "all", "offset": 1, "limit": 2}
    )
    assert [row["id"] for row in all_ideas.json()] == [third["id"], second["id"]]
    both_tags = await client.get(
        path, params=[("tag", "  rIvEr "), ("tag", "STRASSE"), ("status", "all")]
    )
    assert both_tags.status_code == 200, both_tags.text
    assert [row["id"] for row in both_tags.json()] == [first["id"]]
    q = await client.get(path, params={"q": "qUaY", "limit": 1})
    assert [row["id"] for row in q.json()] == [third["id"]]
    offset_miss = await client.get(path, params={"tag": "river", "offset": 1})
    assert offset_miss.json() == []
    tags = await client.get(f"{path}/tags")
    assert tags.json() == [
        {"tag": "Night", "count": 2},
        {"tag": "River", "count": 2},
        {"tag": "Straße", "count": 2},
        {"tag": "Alone", "count": 1},
    ]
    restored = await client.patch(
        first_path,
        json={
            "status": "loose",
            "text": "Invented edited scene",
            "tags": [" River", "rIVER", "Foam "],
        },
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["tags"] == ["River", "Foam"]
    assert restored.json()["text"] == "Invented edited scene"
    assert (await client.delete(first_path)).status_code == 204
    assert (await client.get(first_path)).status_code == 404
    assert (await client.patch(first_path, json={"status": "loose"})).status_code == 404
    assert (await client.delete(first_path)).status_code == 404
    assert first["id"] not in {
        row["id"] for row in (await client.get(path, params={"status": "all"})).json()
    }
    assert (await client.get(f"{path}/tags")).json() == [
        {"tag": "Night", "count": 2},
        {"tag": "Alone", "count": 1},
        {"tag": "RIVER", "count": 1},
        {"tag": "strasse", "count": 1},
    ]

    assert (await client.delete(project)).status_code == 204
    for method, endpoint, body in (
        ("GET", path, None),
        ("GET", f"{path}/tags", None),
        ("POST", path, {"text": "Sample"}),
        ("GET", f"{path}/{third['id']}", None),
        ("PATCH", f"{path}/{third['id']}", {"status": "discarded"}),
        ("DELETE", f"{path}/{third['id']}", None),
    ):
        response = await client.request(method, endpoint, json=body)
        assert response.status_code == 404, response.text

    for marker in ("Invented QUAI", "Invented edited scene", "Straße", "Foam"):
        assert marker not in caplog.text


async def test_idea_validation_fields(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    owner = await account_factory()
    await login(client, owner.email)
    path = f"/api/projects/{await create_project(client)}/ideas"
    idea = await add_idea(client, path, text="x" * 4000, tags=["  " + "t" * 50 + "  "])
    assert idea["tags"] == ["t" * 50]
    item = f"{path}/{idea['id']}"
    original = (await client.get(item)).json()
    for invalid, field in (
        ({"text": ""}, "text"),
        ({"text": "x" * 4001}, "text"),
        ({"text": "sample\x00line"}, "text"),
        ({"text": 12}, "text"),
        ({"text": None}, "text"),
        ({"tags": [""]}, "tags.0"),
        ({"tags": ["   "]}, "tags.0"),
        ({"tags": ["x" * 51]}, "tags.0"),
        ({"tags": ["a\x00b"]}, "tags.0"),
        ({"tags": [1]}, "tags.0"),
        ({"tags": "sample"}, "tags"),
        ({"tags": None}, "tags"),
        ({"tags": [str(n) for n in range(21)]}, "tags"),
        ({"verification": None}, "verification"),
        ({"placed_scene_id": None}, "placed_scene_id"),
    ):
        responses = (
            await client.post(path, json={"text": "Invented", **invalid}),
            await client.patch(item, json=invalid),
        )
        for response in responses:
            assert response.status_code == 422, response.text
            error = response.json()["error"]
            assert error["code"] == "validation_failed"
            assert f"body.{field}" in {
                entry["field"] for entry in error["params"]["errors"]
            }
    for response, field in (
        (await client.post(path, json={}), "body.text"),
        (
            await client.post(path, json={"text": "Sample", "status": "loose"}),
            "body.status",
        ),
        (await client.patch(item, json={"status": "placed"}), "body.status"),
        (await client.patch(item, json={"status": None}), "body.status"),
        (await client.get(path, params={"status": "placed"}), "query.status"),
        (await client.get(path, params={"tag": "  "}), "query.tag.0"),
        (await client.get(path, params={"q": "x" * 4001}), "query.q"),
    ):
        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "validation_failed"
        assert field in {entry["field"] for entry in error["params"]["errors"]}
    assert (await client.get(item)).json() == original


async def test_entity_and_idea_stores_refuse_unlocked_writes(
    client: AsyncClient, engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    owner = await account_factory()
    await login(client, owner.email)
    project_id = await create_project(client)
    base = f"/api/projects/{project_id}"
    new_entity = await client.post(
        f"{base}/entities", json={"kind": "place", "name": "Sample place"}
    )
    assert new_entity.status_code == 201, new_entity.text
    entity_id = UUID(new_entity.json()["id"])
    idea_id = UUID((await add_idea(client, f"{base}/ideas"))["id"])
    async with make_session_factory(engine)() as session:
        entities = await EntityStore.for_project(session, owner.id, project_id)
        ideas = await IdeaStore.for_project(session, owner.id, project_id)
        entity = await entities.get(entity_id)
        content = stored_content(entity)
        with pytest.raises(RuntimeError, match="require a project lock"):
            await entities.create(content)
        with pytest.raises(RuntimeError, match="require a project lock"):
            await entities.replace(entity, content, None)
        with pytest.raises(RuntimeError, match="require a project lock"):
            await entities.delete(entity_id)
        with pytest.raises(RuntimeError, match="require a project lock"):
            await ideas.create(IdeaCreate(text="Blocked"))
        with pytest.raises(RuntimeError, match="require a project lock"):
            await ideas.update(idea_id, IdeaPatch(text="Blocked"))
        with pytest.raises(RuntimeError, match="require a project lock"):
            await ideas.delete(idea_id)


async def test_database_refuses_wrong_project_owner_for_idea(
    client: AsyncClient, engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    owner = await account_factory()
    other = await account_factory()
    await login(client, owner.email)
    project_id = await create_project(client)
    now = utc_now()
    with pytest.raises(IntegrityError):
        async with engine.begin() as connection:
            await connection.execute(
                insert(Idea.__table__).values(
                    id=uuid4(),
                    project_id=project_id,
                    owner_id=other.id,
                    text="Invented sample",
                    tags=[],
                    created_at=now,
                    updated_at=now,
                )
            )
