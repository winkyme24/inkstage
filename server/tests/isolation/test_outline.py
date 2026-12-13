from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import event, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.base import utc_now
from app.db.models import OutlineNode
from app.db.session import make_session_factory
from app.services.outline import MAX_POSITION, POSITION_GAP, OutlineStore
from app.services.outline_data import (
    OutlineBulk,
    OutlineCreate,
    OutlineMove,
    OutlinePatch,
)
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login

from .test_isolation import create_project


@pytest.fixture
async def outline(client: AsyncClient, account_factory: AccountFactory) -> str:
    owner = await account_factory()
    await login(client, owner.email)
    return f"/api/projects/{await create_project(client)}/outline/nodes"


async def create(client: AsyncClient, path: str, title: str, **fields: object) -> dict:
    response = await client.post(path, json={"title": title, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def invalid(response: Response, expected: str) -> None:
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_failed"
    assert expected in [field["type"] for field in error["params"]["errors"]]


async def test_outline_tree_and_parked_nodes(
    client: AsyncClient, outline: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    root = await create(
        client,
        outline,
        "Sample secret title",
        body="Sample secret body",
        purpose="Sample secret purpose",
        pinned=True,
        state="fixed",
    )
    child = await create(client, outline, "Sample child", parent_id=root["id"])
    end = await create(client, outline, "Sample second root")
    middle = await create(client, outline, "Sample midpoint", after_id=root["id"])
    start = await create(client, outline, "Sample before", before_id=root["id"])
    first_parked = await create(client, outline, "Sample parked one", unplaced=True)
    second_parked = await create(client, outline, "Sample parked two", unplaced=True)
    assert root["position"] == child["position"] == POSITION_GAP
    assert end["position"] == 2 * POSITION_GAP
    assert middle["position"] == 3 * POSITION_GAP // 2
    assert start["position"] == POSITION_GAP // 2
    result = (await client.get(outline)).json()
    assert [row["id"] for row in result["tree"]] == [
        start["id"],
        root["id"],
        middle["id"],
        end["id"],
    ]
    assert [row["id"] for row in result["unplaced"]] == [
        first_parked["id"],
        second_parked["id"],
    ]
    tree_root = result["tree"][1]
    assert tree_root["pinned"] and tree_root["state"] == "fixed"
    assert tree_root["children"][0]["id"] == child["id"]
    for row in (tree_root, tree_root["children"][0], *result["unplaced"]):
        assert "body" not in row and "purpose" not in row

    detail = (await client.get(f"{outline}/{root['id']}")).json()
    with_bodies = (await client.get(outline, params={"bodies": "true"})).json()["tree"][
        1
    ]
    assert with_bodies["body"] == detail["body"] == root["body"]
    assert with_bodies["purpose"] == detail["purpose"] == root["purpose"]
    assert with_bodies["children"][0]["body"] is None
    cleared = await client.patch(
        f"{outline}/{root['id']}",
        json={
            "revision": root["revision"],
            "body": None,
            "purpose": None,
            "pinned": False,
        },
    )
    assert cleared.status_code == 200
    assert cleared.json()["body"] is None and cleared.json()["purpose"] is None
    assert cleared.json()["pinned"] is False
    for value in (root["title"], root["body"], root["purpose"]):
        assert value not in caplog.text


async def test_unplaced_append_and_exhaustion_without_renumbering(
    client: AsyncClient, outline: str, engine: AsyncEngine
) -> None:
    first = await create(client, outline, "First piece", unplaced=True)
    second = await create(client, outline, "Second piece", unplaced=True)
    placed = await create(client, outline, "Placed")
    table = OutlineNode.__table__
    project_id = UUID(outline.split("/")[3])

    async with engine.begin() as conn:
        await conn.execute(
            update(table)
            .where(table.c.id == UUID(second["id"]))
            .values(unplaced_order=MAX_POSITION)
        )
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(
                update(table)
                .where(table.c.id == UUID(placed["id"]))
                .values(unplaced_order=POSITION_GAP)
            )

    response = await client.post(
        f"{outline}/{placed['id']}/move",
        json={"unplace": True, "revision": placed["revision"]},
    )
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    rows = (await client.get(outline)).json()["unplaced"]
    assert [row["id"] for row in rows] == [first["id"], second["id"]]
    async with engine.begin() as conn:
        assert dict(
            (
                await conn.execute(
                    select(table.c.id, table.c.unplaced_order).where(
                        table.c.project_id == project_id
                    )
                )
            ).all()
        ) == {
            UUID(first["id"]): POSITION_GAP,
            UUID(second["id"]): MAX_POSITION,
            UUID(placed["id"]): None,
        }
        await conn.execute(
            update(table)
            .where(table.c.id == UUID(second["id"]))
            .values(unplaced_order=2 * POSITION_GAP)
        )

    response = await client.post(
        f"{outline}/{placed['id']}/move",
        json={"unplace": True, "revision": placed["revision"]},
    )
    assert response.status_code == 200
    rows = (await client.get(outline)).json()["unplaced"]
    assert [row["id"] for row in rows] == [first["id"], second["id"], placed["id"]]
    async with engine.connect() as conn:
        assert (
            await conn.execute(
                select(table.c.unplaced_order, table.c.revision)
                .where(table.c.project_id == project_id)
                .order_by(table.c.unplaced_order)
            )
        ).all() == [(POSITION_GAP, 1), (2 * POSITION_GAP, 1), (3 * POSITION_GAP, 2)]

    response = await client.post(
        f"{outline}/{first['id']}/move",
        json={"parent_id": None, "revision": first["revision"]},
    )
    assert response.status_code == 200
    async with engine.connect() as conn:
        assert (
            await conn.execute(
                select(table.c.position, table.c.unplaced_order).where(
                    table.c.id == UUID(first["id"])
                )
            )
        ).one() == (POSITION_GAP, None)


async def test_outline_renumber_is_local_and_transactional(
    client: AsyncClient, outline: str
) -> None:
    root = await create(client, outline, "Sample root")
    untouched_root = await create(client, outline, "Other root")
    left = await create(client, outline, "Left", parent_id=root["id"])
    right = await create(client, outline, "Right", parent_id=root["id"])
    other = await create(client, outline, "Untouched", parent_id=untouched_root["id"])
    for i in range(20):
        nearest = await create(
            client, outline, f"Between {i}", parent_id=root["id"], after_id=left["id"]
        )
    assert nearest["position"] == left["position"] + 1
    before = (await client.get(outline)).json()
    invalid(
        await client.post(
            f"{outline}/bulk",
            json={
                "parent_id": root["id"],
                "after_id": left["id"],
                "nodes": [
                    {"title": "Triggers renumber"},
                    {"title": "Invalid", "entity_ids": [str(uuid4())]},
                ],
            },
        ),
        "reference_missing",
    )
    assert (await client.get(outline)).json() == before

    new = await create(
        client, outline, "Inserted", parent_id=root["id"], after_id=left["id"]
    )
    after = (await client.get(outline)).json()
    children = after["tree"][0]["children"]
    old_children = before["tree"][0]["children"]
    assert [row["id"] for row in children] == [
        left["id"],
        new["id"],
        *(row["id"] for row in old_children[1:]),
    ]
    assert new["position"] == 3 * POSITION_GAP // 2
    assert children[-1]["position"] == 22 * POSITION_GAP
    assert children[-1]["id"] == right["id"]
    assert children[-1]["updated_at"] != right["updated_at"]
    assert all(row["revision"] == 1 for row in children)
    assert after["tree"][1] == before["tree"][1]
    assert (await client.get(f"{outline}/{other['id']}")).json() == other


async def test_outline_moves_cycles_depth_and_unplacing(
    client: AsyncClient, outline: str
) -> None:
    async def move(node: dict, **fields: object) -> Response:
        response = await client.post(
            f"{outline}/{node['id']}/move",
            json={"revision": node["revision"], **fields},
        )
        if response.status_code == 200:
            node["revision"] = response.json()["revision"]
        return response

    first = await create(client, outline, "First")
    second = await create(client, outline, "Second")
    child = await create(client, outline, "Child", parent_id=first["id"])
    grandchild = await create(client, outline, "Grandchild", parent_id=child["id"])
    leaf = await create(client, outline, "Fourth level", parent_id=grandchild["id"])
    parked = await create(client, outline, "Parked", unplaced=True)
    assert parked["parent_id"] is parked["position"] is None

    invalid(
        await client.post(outline, json={"title": "Too far", "parent_id": leaf["id"]}),
        "outline_too_deep",
    )
    invalid(
        await client.post(
            outline, json={"title": "Blocked", "parent_id": parked["id"]}
        ),
        "outline_parent_unplaced",
    )
    invalid(await move(leaf, parent_id=parked["id"]), "outline_parent_unplaced")
    invalid(await move(first, parent_id=first["id"]), "outline_cycle")
    invalid(await move(first, parent_id=grandchild["id"]), "outline_cycle")
    invalid(await move(first, parent_id=second["id"]), "outline_too_deep")
    invalid(await move(first, unplace=True), "outline_has_children")
    invalid(
        await move(leaf, parent_id=second["id"], after_id=child["id"]),
        "reference_missing",
    )

    assert (await move(child, parent_id=second["id"])).json()["parent_id"] == second[
        "id"
    ]
    assert (
        await move(parked, parent_id=second["id"], before_id=child["id"])
    ).status_code == 200
    assert (
        await move(child, parent_id=second["id"], before_id=parked["id"])
    ).status_code == 200
    result = (await client.get(outline)).json()
    assert [row["id"] for row in result["tree"][1]["children"]] == [
        child["id"],
        parked["id"],
    ]
    assert (await move(child, parent_id=None, before_id=first["id"])).json()[
        "parent_id"
    ] is None
    assert (await move(parked, unplace=True)).json()["position"] is None
    assert [row["id"] for row in (await client.get(outline)).json()["unplaced"]] == [
        parked["id"]
    ]


async def test_outline_bulk_and_subtree_delete(
    client: AsyncClient, outline: str, engine: AsyncEngine
) -> None:
    first = await create(client, outline, "Before")
    last = await create(client, outline, "After")
    response = await client.post(
        f"{outline}/bulk",
        json={
            "before_id": last["id"],
            "nodes": [
                {
                    "title": "New first",
                    "children": [{"title": "Nested", "children": [{"title": "Leaf"}]}],
                },
                {"title": "New second", "body": "Sample body"},
            ],
        },
    )
    assert response.status_code == 201, response.text
    made, sibling = response.json()
    nested = made["children"][0]
    leaf = nested["children"][0]
    assert nested["parent_id"] == made["id"] and leaf["parent_id"] == nested["id"]
    before = (await client.get(outline)).json()
    assert [row["id"] for row in before["tree"]] == [
        first["id"],
        made["id"],
        sibling["id"],
        last["id"],
    ]
    invalid(
        await client.post(
            f"{outline}/bulk",
            json={
                "nodes": [{"title": "Many", "children": [{"title": "Sample"}] * 200}]
            },
        ),
        "too_long",
    )
    invalid(
        await client.post(
            f"{outline}/bulk",
            json={
                "parent_id": leaf["id"],
                "nodes": [{"title": "Fourth", "children": [{"title": "Fifth"}]}],
            },
        ),
        "outline_too_deep",
    )
    assert (await client.get(outline)).json() == before

    assert (
        await client.patch(
            f"{outline}/{leaf['id']}",
            json={"revision": leaf["revision"], "title": "Updated leaf"},
        )
    ).status_code == 200
    assert (
        await client.delete(
            f"{outline}/{made['id']}", params={"revision": made["revision"]}
        )
    ).status_code == 204
    deleted = {UUID(row["id"]) for row in (made, nested, leaf)}
    for identifier in deleted:
        assert (await client.get(f"{outline}/{identifier}")).status_code == 404
    async with engine.connect() as connection:
        table = OutlineNode.__table__
        timestamps = (
            await connection.scalars(
                select(table.c.deleted_at).where(table.c.id.in_(deleted))
            )
        ).all()
    assert (
        len(timestamps) == 3 and len(set(timestamps)) == 1 and timestamps[0] is not None
    )
    assert (await client.get(outline)).json()["tree"] == [
        before["tree"][i] for i in (0, 2, 3)
    ]
    invalid(
        await client.post(outline, json={"title": "Sample", "parent_id": made["id"]}),
        "reference_missing",
    )


async def test_outline_entity_references(
    client: AsyncClient, app: FastAPI, account_factory: AccountFactory
) -> None:
    async def add_entity(project: UUID, name: str) -> str:
        response = await client.post(
            f"/api/projects/{project}/entities", json={"kind": "place", "name": name}
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    other = await account_factory()
    await login(client, other.email)
    foreign_project = await create_project(client)
    foreign = await add_entity(foreign_project, "Sample foreign")
    foreign_parent = await create(
        client,
        f"/api/projects/{foreign_project}/outline/nodes",
        "Sample foreign parent",
    )
    client.cookies.clear()
    owner = await account_factory()
    await login(client, owner.email)
    project = await create_project(client)
    other_project = await create_project(client)
    cross_project = await add_entity(other_project, "Sample elsewhere")
    cross_parent = await create(
        client,
        f"/api/projects/{other_project}/outline/nodes",
        "Sample elsewhere parent",
    )
    live = await add_entity(project, "Sample location")
    outline = f"/api/projects/{project}/outline/nodes"
    row = await create(client, outline, "Sample uses entity", entity_ids=[live])
    assert row["entities"] == [{"id": live, "name": "Sample location", "kind": "place"}]
    await create(
        client, outline, "Another sample", parent_id=row["id"], entity_ids=[live]
    )
    queries: list[str] = []

    def record_query(_conn, _cursor, statement, _parameters, _context, _executemany):
        if "FROM entities" in statement:
            queries.append(statement)

    bind = app.state.session_factory.kw["bind"].sync_engine
    event.listen(bind, "before_cursor_execute", record_query)
    try:
        root = (await client.get(outline)).json()["tree"][0]
    finally:
        event.remove(bind, "before_cursor_execute", record_query)
    assert root["entities"] == root["children"][0]["entities"] == row["entities"]
    assert len(queries) == 1
    entity_path = f"/api/projects/{project}/entities/{live}"
    assert (await client.delete(entity_path)).status_code == 204
    item_path = f"{outline}/{row['id']}"
    changed = await client.patch(
        item_path, json={"title": "Sample changed", "revision": row["revision"]}
    )
    assert changed.json()["entities"] == [{"id": live, "missing": True}]
    revision = changed.json()["revision"]
    assert (
        await client.patch(item_path, json={"entity_ids": [live], "revision": revision})
    ).json()["entities"] == changed.json()["entities"]
    errors = []
    for identifier in (foreign, cross_project, live, str(uuid4())):
        response = await client.post(
            outline, json={"title": "Sample reference", "entity_ids": [identifier]}
        )
        invalid(response, "reference_missing")
        errors.append(response.json())
    assert errors.count(errors[0]) == 4
    for identifier in (foreign_parent["id"], cross_parent["id"], str(uuid4())):
        invalid(
            await client.post(
                outline, json={"title": "Sample parent", "parent_id": identifier}
            ),
            "reference_missing",
        )
    invalid(
        await client.post(
            outline,
            json={"title": "Sample", "entity_ids": [str(uuid4()) for _ in range(31)]},
        ),
        "too_long",
    )
    invalid(
        await client.post(
            outline, json={"title": "Sample", "entity_ids": [live, live]}
        ),
        "value_error",
    )
    invalid(
        await client.patch(
            item_path, json={"entity_ids": [live, live], "revision": revision}
        ),
        "value_error",
    )


async def test_outline_validation_and_deleted_project(
    client: AsyncClient, outline: str
) -> None:
    row = await create(client, outline, "Sample")
    path = f"{outline}/{row['id']}"
    invalid(
        await client.post(
            outline, json={"title": "Sample", "origin_item_id": str(uuid4())}
        ),
        "extra_forbidden",
    )
    revision = row["revision"]
    invalid(
        await client.patch(path, json={"revision": revision, "origin_item_id": None}),
        "extra_forbidden",
    )
    invalid(
        await client.patch(path, json={"revision": revision, "parent_id": None}),
        "extra_forbidden",
    )
    for key in ("title", "pinned", "state", "entity_ids"):
        invalid(
            await client.patch(path, json={"revision": revision, key: None}),
            "null_not_allowed",
        )
    for key in ("title", "body", "purpose"):
        for char in ("\x00", "\x1f"):
            changed = {key: f"a{char}b"}
            node = {"title": "Sample", **changed}
            invalid(await client.post(outline, json=node), "value_error")
            invalid(
                await client.patch(path, json={"revision": revision, **changed}),
                "value_error",
            )
            invalid(
                await client.post(f"{outline}/bulk", json={"nodes": [node]}),
                "value_error",
            )
    invalid(
        await client.post(
            outline, json={"title": "Sample", "parent_id": None, "unplaced": True}
        ),
        "outline_placement_conflict",
    )
    invalid(
        await client.post(
            f"{path}/move",
            json={"revision": revision, "parent_id": None, "unplace": True},
        ),
        "outline_placement_conflict",
    )
    invalid(await client.post(f"{path}/move", json={"revision": revision}), "missing")
    invalid(
        await client.post(
            outline,
            json={"title": "Sample", "before_id": row["id"], "after_id": row["id"]},
        ),
        "outline_placement_conflict",
    )
    assert (
        await client.delete(outline.removesuffix("/outline/nodes"))
    ).status_code == 204
    for method, url, data in (
        ("GET", outline, None),
        ("POST", outline, {"title": "Sample"}),
        ("GET", path, None),
        ("PATCH", path, {"revision": revision, "title": "Sample"}),
        ("DELETE", path, None),
        ("POST", f"{path}/move", {"revision": revision, "parent_id": None}),
        ("POST", f"{outline}/bulk", {"nodes": [{"title": "Sample"}]}),
    ):
        params = {"revision": revision} if method == "DELETE" else None
        assert (
            await client.request(method, url, json=data, params=params)
        ).status_code == 404


async def test_outline_db_constraints_and_writer(
    client: AsyncClient, engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    owner, foreign = await account_factory(), await account_factory()
    await login(client, owner.email)
    project = await create_project(client)
    sibling = await create_project(client)
    row = await create(client, f"/api/projects/{project}/outline/nodes", "Sample root")
    node = UUID(row["id"])
    async with make_session_factory(engine)() as session:
        store = await OutlineStore.for_project(session, owner.id, project)
        for write in (
            lambda: store.create(OutlineCreate(title="Sample")),
            lambda: store.update(node, OutlinePatch(title="Sample")),
            lambda: store.move(node, OutlineMove(parent_id=None)),
            lambda: store.delete(node),
            lambda: store.create_bulk(
                OutlineBulk.model_validate({"nodes": [{"title": "Sample"}]})
            ),
        ):
            with pytest.raises(RuntimeError, match="requires? a project lock"):
                await write()
    async with engine.connect() as connection:
        table = OutlineNode.__table__
        assert (
            await connection.execute(
                select(table.c.origin_item_id).where(table.c.id == node)
            )
        ).one() == (None,)
    for owner_id, project_id, parent_id, position in (
        (foreign.id, project, None, POSITION_GAP),
        (owner.id, sibling, node, POSITION_GAP),
        (owner.id, project, node, None),
    ):
        with pytest.raises(IntegrityError):
            async with engine.begin() as connection:
                await connection.execute(
                    insert(OutlineNode.__table__).values(
                        id=uuid4(),
                        owner_id=owner_id,
                        project_id=project_id,
                        parent_id=parent_id,
                        position=position,
                        title="Sample insert",
                        entity_ids=[],
                        created_at=utc_now(),
                        updated_at=utc_now(),
                    )
                )


async def test_revision_tracks_author_edits_only(
    outline: str,
    client: AsyncClient,
    engine: AsyncEngine,
) -> None:
    first = await create(client, outline, "First revision sample")
    second = await create(client, outline, "Second revision sample")
    assert first["revision"] == second["revision"] == 1
    path = f"{outline}/{first['id']}"
    changed = (
        await client.patch(
            path, json={"revision": first["revision"], "body": "Invented change"}
        )
    ).json()
    assert changed["revision"] == 2
    for data in ({}, {"body": "Invented change"}):
        unchanged = (
            await client.patch(path, json={"revision": changed["revision"], **data})
        ).json()
        assert unchanged["revision"] == 2
        assert unchanged["updated_at"] == changed["updated_at"]
    for revision, placement in enumerate(
        (
            {"parent_id": None, "after_id": second["id"]},
            {"unplace": True},
            {"unplace": True},
        ),
        start=3,
    ):
        response = await client.post(
            f"{path}/move", json={"revision": revision - 1, **placement}
        )
        assert response.status_code == 200 and response.json()["revision"] == revision
    assert (await client.get(f"{outline}/{second['id']}")).json()["revision"] == 1
    bulk = await client.post(
        f"{outline}/bulk",
        json={
            "nodes": [{"title": "Bulk parent", "children": [{"title": "Bulk child"}]}]
        },
    )
    assert bulk.status_code == 201
    inserted = bulk.json()[0]
    assert inserted["revision"] == inserted["children"][0]["revision"] == 1
    assert (await client.delete(path, params={"revision": revision})).status_code == 204
    table = OutlineNode.__table__
    async with engine.connect() as connection:
        assert (
            await connection.scalar(
                select(table.c.revision).where(table.c.id == UUID(first["id"]))
            )
            == 5
        )


async def test_outline_edits_reject_missing_and_stale_revisions(
    client: AsyncClient, outline: str, account_factory: AccountFactory
) -> None:
    node = await create(client, outline, "Original title")
    path = f"{outline}/{node['id']}"
    base_revision = node["revision"]
    first = await client.patch(
        path, json={"revision": base_revision, "title": "First edit"}
    )
    assert first.status_code == 200
    edited = first.json()

    async def edit(target: str, method: str, revision: int | None) -> Response:
        fields = {} if revision is None else {"revision": revision}
        if method == "DELETE":
            return await client.delete(target, params=fields)
        if method == "POST":
            return await client.post(f"{target}/move", json={"unplace": True, **fields})
        return await client.patch(target, json={"title": "Second edit", **fields})

    for method in ("PATCH", "POST", "DELETE"):
        invalid(await edit(path, method, None), "missing")
        conflict = await edit(path, method, base_revision)
        assert conflict.status_code == 409
        error = conflict.json()["error"]
        assert error["code"] == "revision_conflict"
        assert error["params"] == {"current_revision": edited["revision"]}
        assert (await client.get(path)).json() == edited

    foreign = await account_factory()
    client.cookies.clear()
    await login(client, foreign.email)
    caller_project = await create_project(client)
    mixed_path = f"/api/projects/{caller_project}/outline/nodes/{node['id']}"
    for target in (path, mixed_path):
        for method in ("PATCH", "POST", "DELETE"):
            for revision in (base_revision, edited["revision"], edited["revision"] + 1):
                denied = await edit(target, method, revision)
                assert denied.status_code == 404, denied.text
                error = denied.json()["error"]
                assert error["code"] == "not_found" and error["params"] == {}
