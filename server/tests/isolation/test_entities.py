import asyncio
import json
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import insert, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import AppError
from app.core.ownership import unscoped
from app.db.base import utc_now
from app.db.models import Entity, EntityRevision
from app.db.session import make_session_factory
from app.services.entities import entity_writer, stored_content
from app.services.entity_data import character_brief
from tests.accounts.conftest import AccountFactory
from tests.async_wait import wait_with_active_timeout
from tests.test_identities import login

from .test_isolation import create_project


@pytest.fixture
async def entities(client: AsyncClient, account_factory: AccountFactory) -> str:
    user = await account_factory()
    await login(client, user.email)
    return f"/api/projects/{await create_project(client)}/entities"


async def create(client: AsyncClient, path: str, **changes: object) -> dict:
    body = {"kind": "character", "name": "Invented entry", **changes}
    response = await client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def test_delete_and_restore_respect_the_supplied_revision(
    client: AsyncClient, entities: str
) -> None:
    card = await create(client, entities)
    path = f"{entities}/{card['id']}"
    updated = await client.patch(path, json={"revision": 1, "name": "Revised card"})
    assert updated.status_code == 200, updated.text
    delete = await client.delete(path, params={"revision": 1})
    assert delete.status_code == 409
    assert delete.json()["error"]["params"] == {"current_revision": 2}
    assert (await client.get(path)).status_code == 200
    assert (await client.delete(path, params={"revision": 2})).status_code == 204
    restore = await client.post(f"{path}/restore", params={"revision": 1})
    assert restore.status_code == 409
    assert restore.json()["error"]["params"] == {"current_revision": 2}
    assert (await client.get(path)).status_code == 404
    restored = await client.post(f"{path}/restore", params={"revision": 2})
    assert restored.status_code == 200
    assert restored.json()["revision"] == 3


@pytest.mark.parametrize("method", ["POST", "PATCH"])
async def test_entity_rejects_surrogate_in_free_json_key(
    client: AsyncClient, entities: str, method: str
) -> None:
    data = {"extra_fields": {"invented\ud800key": "Sample"}}
    if method == "PATCH":
        row = await create(client, entities)
        path = f"{entities}/{row['id']}"
        payload = {"revision": row["revision"], "data": data}
    else:
        path = entities
        payload = {"kind": "character", "name": "Sample", "data": data}

    response = await client.request(
        method,
        path,
        content=json.dumps(payload),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_failed"
    assert "invented" not in response.text


async def test_entity_response_json(client: AsyncClient, entities: str) -> None:
    row = await create(
        client,
        entities,
        kind="lore",
        provenance="historical",
        sources=[{"title": "Sample citation"}],
    )
    path = f"{entities}/{row['id']}"
    snapshot = {
        "kind": "lore",
        "name": "Invented entry",
        "aliases": [],
        "summary": None,
        "data": {"schema_version": 1, "extra_fields": {}, "content": None},
        "provenance": "historical",
        "sources": [{"title": "Sample citation", "locator": None, "url": None}],
        "secret": False,
    }
    assert row == {
        **snapshot,
        "id": row["id"],
        "project_id": entities.split("/")[-2],
        "revision": 1,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    assert row["created_at"].endswith("Z") and row["updated_at"].endswith("Z")
    assert (await client.get(path)).json() == row
    assert (await client.get(entities, params={"kind": "lore"})).json() == [row]

    updated = (
        await client.patch(path, json={"revision": 1, "name": "Edited sample"})
    ).json()
    assert updated == {
        **row,
        "name": "Edited sample",
        "revision": 2,
        "updated_at": updated["updated_at"],
    }
    history_path = f"{path}/revisions"
    history = (await client.get(history_path)).json()
    assert history == [
        {"revision": 2, "note": None, "created_at": history[0]["created_at"]},
        {"revision": 1, "note": None, "created_at": history[1]["created_at"]},
    ]
    assert (await client.get(f"{history_path}/1")).json() == {
        **history[1],
        "snapshot": snapshot,
    }
    restored = (
        await client.post(f"{history_path}/1/restore", json={"revision": 2})
    ).json()
    assert restored == {**row, "revision": 3, "updated_at": restored["updated_at"]}


async def test_entities_crud_search_and_lore_validation(
    client: AsyncClient, entities: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    cards = {
        "character": {
            "persona": {"role": "Sample role"},
            "true_self": {"identity": "Sample identity"},
        },
        "place": {"atmosphere": "Sample atmosphere"},
        "faction": {"livelihood": "Sample trade", "practice": "Sample practice"},
        "item": {"description": "Sample object", "significance": "Sample meaning"},
        "lore": {"content": "Sample entry"},
    }
    for kind, data in cards.items():
        extras: dict[str, object] = (
            {
                "provenance": "invented",
                "sources": [{"title": "Sample citation"}],
                "secret": True,
            }
            if kind == "lore"
            else {}
        )
        row = await create(
            client,
            entities,
            kind=kind,
            name="Invented confidential name",
            aliases=["Älias"],
            summary="Invented confidential summary",
            data=data,
            **extras,
        )
        assert row["revision"] == 1
        path = f"{entities}/{row['id']}"
        fetched = await client.get(path)
        assert fetched.json() == row
        assert row["data"]["schema_version"] == 1
        assert all(row["data"][key] for key in data)
        if kind == "character":
            assert row["data"]["true_self"]["identity"] == "Sample identity"
        result = await client.get(entities, params={"q": "äLIAS", "kind": kind})
        assert [entry["id"] for entry in result.json()] == [row["id"]]
        assert (
            await client.get(entities, params={"q": "confIDENTIAL NAME", "kind": kind})
        ).json()[0]["id"] == row["id"]
        old_kind = await client.patch(path, json={"kind": "place", "revision": 1})
        assert old_kind.status_code == 422
        update = await client.patch(
            path,
            json={
                "revision": 1,
                "name": "Edited confidential name",
                "summary": "Edited confidential summary",
            },
        )
        assert update.status_code == 200, update.text
        assert update.json()["revision"] == 2
        assert update.json()["kind"] == kind
        assert (await client.delete(path)).status_code == 204
        assert (await client.get(path)).status_code == 404
    assert (await client.get(entities)).json() == []

    for payload in (
        {"kind": "lore"},
        {"kind": "item", "provenance": "historical"},
        {"kind": "item", "sources": [{"title": "Sample citation"}]},
        {"kind": "item", "secret": True},
        {"aliases": ["Sample", "Sample"]},
        {"name": ""},
        {"name": "x" * 201},
        {"aliases": ["x" * 201]},
        {"aliases": [str(n) for n in range(21)]},
        {"summary": "x" * 2001},
        {
            "kind": "lore",
            "provenance": "historical",
            "sources": [{"title": "Sample"}] * 21,
        },
    ):
        response = await client.post(
            entities, json={"kind": "character", "name": "Sample", **payload}
        )
        assert response.status_code == 422, response.text
    for marker in (
        "Invented confidential name",
        "Invented confidential summary",
        "Edited confidential name",
        "Edited confidential summary",
    ):
        assert marker not in caplog.text


async def test_revisions_noop_restore_conflict_and_soft_delete(
    client: AsyncClient, entities: str, engine: AsyncEngine
) -> None:
    row = await create(client, entities, name="Original")
    path = f"{entities}/{row['id']}"
    v1 = (await client.get(f"{path}/revisions/1")).json()
    assert v1["revision"] == 1 and v1["snapshot"]["name"] == "Original"
    assert v1["snapshot"]["data"] == row["data"]
    for body in (
        {"name": "Missing revision"},
        {"revision": "1", "name": "Bad revision"},
    ):
        assert (await client.patch(path, json=body)).status_code == 422
    assert (
        await client.post(f"{path}/revisions/1/restore", json={})
    ).status_code == 422
    same = await client.patch(
        path, json={"revision": 1, "name": "Original", "note": "No-op"}
    )
    assert same.json() == row
    changed = await client.patch(
        path, json={"revision": 1, "name": "Second", "note": "Change"}
    )
    assert changed.status_code == 200 and changed.json()["revision"] == 2
    v2 = (await client.get(f"{path}/revisions/2")).json()
    assert v2["snapshot"]["name"] == "Second" and v2["note"] == "Change"
    for method, endpoint in (("PATCH", path), ("POST", f"{path}/revisions/1/restore")):
        stale = await client.request(method, endpoint, json={"revision": 1})
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "revision_conflict"
        assert stale.json()["error"]["params"] == {"current_revision": 2}
    restored = await client.post(f"{path}/revisions/1/restore", json={"revision": 2})
    assert restored.status_code == 200 and restored.json()["revision"] == 3
    assert (await client.get(f"{path}/revisions/3")).json()["snapshot"] == v1[
        "snapshot"
    ]
    first = (await client.get(f"{path}/revisions", params={"limit": 2})).json()
    second = (
        await client.get(f"{path}/revisions", params={"limit": 2, "offset": 2})
    ).json()
    assert [r["revision"] for r in first + second] == [3, 2, 1]
    assert all(set(row) == {"revision", "note", "created_at"} for row in first + second)
    assert (await client.delete(path)).status_code == 204
    assert (await client.get(f"{path}/revisions")).status_code == 404
    entity, revs = Entity.__table__, EntityRevision.__table__
    async with engine.connect() as connection:
        identifier = UUID(row["id"])
        assert (
            await connection.scalar(
                select(entity.c.revision).where(entity.c.id == identifier)
            )
            == 3
        )
        assert list(
            await connection.scalars(
                select(revs.c.revision)
                .where(revs.c.entity_id == identifier)
                .order_by(revs.c.revision)
            )
        ) == [1, 2, 3]


async def test_reference_validation_missing_projection_and_restore(
    client: AsyncClient, entities: str, account_factory: AccountFactory
) -> None:
    sibling = f"/api/projects/{await create_project(client)}/entities"
    other_owner = await account_factory()
    owner_cookies = dict(client.cookies)
    client.cookies.clear()
    await login(client, other_owner.email)
    foreign = f"/api/projects/{await create_project(client)}/entities"
    foreign_targets = {
        kind: (await create(client, foreign, kind=kind))["id"]
        for kind in ("character", "place")
    }
    client.cookies.clear()
    client.cookies.update(owner_cookies)
    wrong = (await create(client, entities, kind="item"))["id"]
    for source, field, target_kind in (
        ("character", "relations", "character"),
        ("place", "parent_place_id", "place"),
        ("item", "initial_holder_id", "character"),
    ):
        local_target = (await create(client, entities, kind=target_kind))["id"]
        sibling_target = (await create(client, sibling, kind=target_kind))["id"]

        def data(
            target: str, source: str = source, field: str = field
        ) -> dict[str, object]:
            reference = (
                [{"entity_id": target, "label": "Sample tie"}]
                if source == "character"
                else target
            )
            return {field: reference}

        deleted = (await create(client, entities, kind=target_kind))["id"]
        assert (await client.delete(f"{entities}/{deleted}")).status_code == 204
        linked = await create(client, entities, kind=source, data=data(local_target))
        item = f"{entities}/{linked['id']}"
        path = "relations.0.entity_id" if source == "character" else field
        for target, error_type in (
            (sibling_target, "reference_missing"),
            (foreign_targets[target_kind], "reference_missing"),
            (deleted, "reference_missing"),
            (str(uuid4()), "reference_missing"),
            (wrong, "reference_kind"),
        ):
            for rejected in (
                await client.post(
                    entities,
                    json={"name": "Sample", "kind": source, "data": data(target)},
                ),
                await client.patch(item, json={"revision": 1, "data": data(target)}),
            ):
                assert rejected.status_code == 422, rejected.text
                error = rejected.json()["error"]
                assert error["code"] == "validation_failed"
                assert error["params"] == {
                    "errors": [{"field": f"body.data.{path}", "type": error_type}]
                }
        assert (await client.delete(f"{entities}/{local_target}")).status_code == 204
        missing = (await client.get(item)).json()["data"]
        if source == "character":
            assert missing["relations"][0]["missing"] is True
        else:
            assert missing[field.removesuffix("_id")] == {
                "id": local_target,
                "missing": True,
            }
        new_link = await client.post(
            entities,
            json={"name": "Sample", "kind": source, "data": data(local_target)},
        )
        assert new_link.status_code == 422
        retained = await client.patch(
            item,
            json={
                "revision": 1,
                "data": {**data(local_target), "extra_fields": {"sample": "Edit"}},
            },
        )
        assert retained.status_code == 200, retained.text
        assert retained.json()["revision"] == 2
        assert retained.json()["data"] == {
            **missing,
            "extra_fields": {"sample": "Edit"},
        }
        clear = await client.patch(item, json={"revision": 2, "data": {}})
        assert clear.status_code == 200, clear.text
        restore = await client.post(f"{item}/revisions/1/restore", json={"revision": 3})
        assert restore.status_code == 200, restore.text
        assert restore.json()["data"] == missing

    faction = await create(client, entities, kind="faction")
    dead = await create(client, entities)
    relation = {"entity_id": dead["id"], "label": "Invented old tie"}
    card = await create(client, entities, data={"relations": [relation]})
    assert (await client.delete(f"{entities}/{dead['id']}")).status_code == 204
    response = await client.patch(
        f"{entities}/{card['id']}",
        json={
            "revision": 1,
            "data": {
                "relations": [
                    {"entity_id": faction["id"], "label": "Invented faction tie"},
                    {**relation, "label": "Edited old tie"},
                ]
            },
        },
    )
    assert response.status_code == 200, response.text
    faction_relation, dead_relation = response.json()["data"]["relations"]
    assert faction_relation == {
        "entity_id": faction["id"],
        "label": "Invented faction tie",
    }
    assert dead_relation == {
        "entity_id": dead["id"],
        "label": "Edited old tie",
        "missing": True,
    }
    assert (await create(client, entities, data={"relations": [faction_relation]}))[
        "data"
    ]["relations"] == [faction_relation]

    parent = await create(client, entities, kind="place")
    child = await create(
        client, entities, kind="place", data={"parent_place_id": parent["id"]}
    )
    for target in (child["id"], parent["id"]):
        cycle = await client.patch(
            f"{entities}/{parent['id']}",
            json={"revision": 1, "data": {"parent_place_id": target}},
        )
        assert (
            cycle.status_code == 422
            and cycle.json()["error"]["code"] == "validation_failed"
        )


async def test_postgresql_two_sessions_compete_for_one_revision(
    client: AsyncClient, engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    if engine.dialect.name != "postgresql":
        pytest.skip("SQLite stale writes are covered through the API")
    owner = await account_factory()
    await login(client, owner.email)
    project = await create_project(client)
    row = await create(client, f"/api/projects/{project}/entities")
    identifier = UUID(row["id"])
    factory = make_session_factory(engine)
    ready = asyncio.Event()
    entered = asyncio.Event()

    async def first() -> int:
        async with entity_writer(factory, owner.id, project) as store:
            current = await store.checked(identifier, 1)
            ready.set()
            await entered.wait()
            changes = stored_content(current).model_copy(update={"name": "Winner"})
            return (await store.replace(current, changes, None)).revision

    async def second() -> int:
        await ready.wait()
        entered.set()
        with pytest.raises(AppError, match="revision_conflict") as captured:
            async with entity_writer(factory, owner.id, project) as store:
                await store.checked(identifier, 1)
        return int(captured.value.params["current_revision"])

    assert await wait_with_active_timeout(asyncio.gather(first(), second()), 10) == [
        2,
        2,
    ]
    history = (
        await client.get(f"/api/projects/{project}/entities/{identifier}/revisions")
    ).json()
    assert [entry["revision"] for entry in history] == [2, 1]


async def test_revisions_database_append_only(
    client: AsyncClient, entities: str, engine: AsyncEngine
) -> None:
    await create(client, entities)
    table = EntityRevision.__table__
    cols = ", ".join(table.columns.keys())
    commands = [
        "UPDATE entity_revisions SET note = 'Changed'",
        "DELETE FROM entity_revisions",
    ]
    copied = f" INTO entity_revisions ({cols}) SELECT {cols} FROM entity_revisions"
    if engine.dialect.name == "sqlite":
        commands += ["INSERT OR REPLACE" + copied, "REPLACE" + copied]
        new_id = ", ".join(
            f"'{uuid4().hex}'" if name == "id" else name
            for name in table.columns.keys()
        )
        commands += [
            f"REPLACE INTO entity_revisions ({cols}) "
            f"SELECT {new_id} FROM entity_revisions"
        ]
    else:
        commands += [
            "TRUNCATE entity_revisions",
            "INSERT" + copied + " ON CONFLICT (id) DO UPDATE SET note = 'Changed'",
        ]
    async with engine.connect() as connection:
        original = (await connection.execute(select(table))).all()
    assert len(original) == 1
    for command in commands:
        with pytest.raises(DBAPIError, match="entity_revisions rows are append-only"):
            async with engine.begin() as connection:
                await connection.execute(text(command))
        async with engine.connect() as connection:
            assert (await connection.execute(select(table))).all() == original

    async with make_session_factory(engine)() as session:
        with unscoped("verify entity history is protected on flush"):
            row = (await session.scalars(select(EntityRevision))).one()
            row.note = "Blocked"
            with pytest.raises(ValueError, match="Rows are append-only"):
                await session.flush()


async def test_database_rejects_wrong_entity_and_revision_ownership(
    client: AsyncClient, engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    owner = await account_factory()
    stranger = await account_factory()
    await login(client, owner.email)
    project = await create_project(client)
    sibling = await create_project(client)
    entity = await create(client, f"/api/projects/{project}/entities")
    client.cookies.clear()
    await login(client, stranger.email)
    foreign = await create_project(client)
    with pytest.raises(IntegrityError):
        async with engine.begin() as connection:
            await connection.execute(
                insert(Entity.__table__).values(
                    id=uuid4(),
                    project_id=project,
                    owner_id=stranger.id,
                    kind="place",
                    name="Sample",
                    aliases=[],
                    data={},
                    sources=[],
                    created_at=utc_now(),
                    updated_at=utc_now(),
                    revision=1,
                )
            )
    for project_id, owner_id in ((foreign, stranger.id), (sibling, owner.id)):
        with pytest.raises(IntegrityError):
            async with engine.begin() as connection:
                await connection.execute(
                    insert(EntityRevision.__table__).values(
                        id=uuid4(),
                        project_id=project_id,
                        owner_id=owner_id,
                        entity_id=UUID(entity["id"]),
                        revision=7,
                        snapshot={},
                        created_at=utc_now(),
                    )
                )


def test_character_brief_fails_closed() -> None:
    row = Entity(kind="character", data={"true_self": {"identity": "Invented"}})
    for viewer in ("author", "writer", "reviewer"):
        assert character_brief(row, viewer).true_self is not None
    with pytest.raises(ValueError, match="Unsupported"):
        character_brief(row, "unsupported")
