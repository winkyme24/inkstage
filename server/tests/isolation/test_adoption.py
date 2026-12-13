import json
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import event

from app.db.models import Entity, OutlineNode, ProjectRule
from app.services.assist.runs import project_runs, run_items
from app.services.outline import OutlineStore, outline_branches, outline_tree
from app.services.projects import ProjectChildRepository, project_writer
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login
from tests.isolation.test_assist import (
    ADOPTIONS,
    ANSWER,
    PREFIX,
    enqueue,
    option,
    project,
    terminal,
)
from tests.isolation.test_assist import configured as configured


def outline_url(project_id: UUID) -> str:
    return f"/api/projects/{project_id}/outline/nodes"


async def make_node(client: AsyncClient, project_id: UUID, title: str, **fields) -> str:
    response = await client.post(
        outline_url(project_id), json={"title": title, **fields}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def proposal(client, configured, anchor):
    _, project_id, fake, _ = configured
    fake.response = json.dumps(
        {"items": [ANSWER, option("First"), option("Second"), option("Third")]}
    )
    run = await enqueue(
        client,
        project_id,
        anchor=anchor,
        input={"question": "Sample", "want_options": True},
    )
    path = f"{PREFIX.format(project_id=project_id)}/{run['id']}"
    detail = await terminal(client, path)
    assert detail["status"] == "succeeded"
    return path, detail["items"]


def item_path(path, item):
    return f"{path}/items/{item['id']}/adopt"


async def conflict(client, path, code, **fields):
    response = await client.post(
        path, json={"nodes": [{"title": "Sample inserted"}], **fields}
    )
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == code
    return error["params"]


@pytest.mark.parametrize("where", ["node", "span", "open_node", "fix_open"])
async def test_adoption_lands_at_anchor_and_can_find_nodes_by_origin(
    client, configured, where
):
    _, project_id, _, _ = configured
    root = await make_node(client, project_id, "Parent")
    left = await make_node(client, project_id, "Left", parent_id=root, pinned=True)
    gap = await make_node(
        client,
        project_id,
        "Gap",
        parent_id=root,
        state="open" if where != "node" else "rough",
    )
    right = await make_node(client, project_id, "Right", parent_id=root, state="fixed")
    anchor = (
        {"node_id": gap}
        if where != "span"
        else {"parent_id": root, "after_id": left, "before_id": right}
    )
    path, items = await proposal(client, configured, anchor)
    endpoint = item_path(path, items[1])
    body = {
        "nodes": [
            {**items[1]["content"]["nodes"][0], "title": "Edited first"},
            {"title": "Edited second", "children": [{"title": "Nested"}]},
        ],
        "fix_anchor": where == "fix_open",
    }
    if where in {"node", "fix_open"}:
        # Children of the second proposal here would grow to depth four.
        parent = gap
    else:
        parent = root
    response = await client.post(endpoint, json=body)
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["item"]["state"] == "picked"
    first, second = result["nodes"]
    assert first["parent_id"] == second["parent_id"] == parent
    assert (
        first["origin_item_id"]
        == second["origin_item_id"]
        == second["children"][0]["origin_item_id"]
        == items[1]["id"]
    )
    assert [first["title"], second["title"]] == ["Edited first", "Edited second"]
    outline = outline_url(project_id)
    tree = (await client.get(outline)).json()["tree"][0]["children"]
    assert tree[0]["id"] == left and tree[0]["revision"] == 1
    assert tree[-1]["id"] == right and tree[-1]["revision"] == 1
    if where in {"span", "open_node"}:
        assert [row["id"] for row in tree] == [left, first["id"], second["id"], right]
        assert (await client.get(f"{outline}/{gap}")).status_code == 404
    else:
        assert [row["id"] for row in tree[1]["children"]] == [first["id"], second["id"]]
        assert tree[1]["state"] == ("fixed" if where == "fix_open" else "rough")

    found = (
        await client.get(outline, params={"origin_item_id": items[1]["id"]})
    ).json()
    assert [row["id"] for row in found["tree"]] == [first["id"], second["id"]]
    await conflict(client, endpoint, "assist.already_adopted")


async def test_active_adoption_survives_manual_deletion_of_all_its_nodes(
    client, configured
):
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Anchor")
    path, items = await proposal(client, configured, {"node_id": anchor})
    endpoint = item_path(path, items[1])
    body = {"nodes": [{"title": "First"}, {"title": "Second"}]}
    adopted = await client.post(endpoint, json=body)
    assert adopted.status_code == 201, adopted.text
    first, second = adopted.json()["nodes"]
    outline = outline_url(project_id)
    expected = {"adoption_id": adopted.json()["adoption"]["id"]}
    for node in (first, second):
        deleted = await client.delete(
            f"{outline}/{node['id']}", params={"revision": node["revision"]}
        )
        assert deleted.status_code == 204
        assert await conflict(client, endpoint, "assist.already_adopted") == expected


async def test_adoption_list_reads_only_run_and_item_identifiers(client, configured):
    _, project_id, _, ai = configured
    anchor = await make_node(client, project_id, "Anchor")
    path, items = await proposal(client, configured, {"node_id": anchor})
    response = await client.post(
        item_path(path, items[1]), json={"nodes": [{"title": "Sample adopted node"}]}
    )
    assert response.status_code == 201
    selections = []
    engine = ai.meter.read.kw["bind"].sync_engine

    def observe_select(_conn, _cursor, statement, *_args):
        columns, _, rest = " ".join(statement.lower().split()).partition(" from ")
        if rest.split(" ", 1)[0] in {"assist_runs", "assist_items"}:
            selections.append(set(columns.removeprefix("select ").split(", ")))

    event.listen(engine, "before_cursor_execute", observe_select)
    try:
        listed = await client.get(ADOPTIONS.format(project_id=project_id))
    finally:
        event.remove(engine, "before_cursor_execute", observe_select)
    assert listed.status_code == 200
    [adoption] = listed.json()
    assert adoption["run_id"] == path.rsplit("/", 1)[1]
    assert adoption["item_id"] == items[1]["id"]
    assert selections == [
        {"assist_items.id", "assist_items.run_id"},
        {"assist_runs.id"},
    ]


async def test_nodes_cap_counts_nested_nodes(client, configured):
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Anchor")
    path, items = await proposal(client, configured, {"node_id": anchor})
    response = await client.post(
        item_path(path, items[1]),
        json={"nodes": [{"title": "Parent", "children": [{"title": "Beat"}] * 500}]},
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_failed"
    assert error["params"]["errors"] == [
        {"field": "body.nodes", "type": "assist_too_many_nodes"}
    ]


async def test_full_tree_rejects_orphans_and_subset_can_include_them(
    client, configured
):
    owner, project_id, _, ai = configured
    parent = await make_node(client, project_id, "Parent")
    child = await make_node(client, project_id, "Child", parent_id=parent)
    async with project_writer(ai.meter.write, owner, project_id) as (session, row):
        store = OutlineStore(session, row)
        node = await store.get(UUID(child))
        roots, _ = outline_tree([node], allow_orphans=True)
        assert [root.node.id for root in roots] == [node.id]
        await ProjectChildRepository(
            session, OutlineNode, row, OutlineNode.deleted_at.is_(None)
        ).update(UUID(parent), deleted_at=node.created_at)
        with pytest.raises(RuntimeError, match="no live parent"):
            outline_branches(await store.list_nodes())


@pytest.mark.parametrize(
    ("what", "how"),
    [
        (what, how)
        for what in ("node", "left", "parent", "span")
        for how in ("edit", "move", "delete")
    ]
    + [("span", "insert")],
)
async def test_anchor_drift_is_never_overridden(client, configured, what, how):
    _, project_id, _, _ = configured
    outline = outline_url(project_id)
    parent = await make_node(client, project_id, "Parent")
    left = await make_node(client, project_id, "Left", parent_id=parent)
    inside = await make_node(client, project_id, "Inside", parent_id=parent)
    right = await make_node(client, project_id, "Right", parent_id=parent)
    anchor = (
        {"node_id": inside}
        if what == "node"
        else {"parent_id": parent, "after_id": left, "before_id": right}
    )
    path, items = await proposal(client, configured, anchor)
    key = {"node": inside, "left": left, "parent": parent, "span": inside}[what]
    if how == "edit":
        assert (
            await client.patch(
                f"{outline}/{key}", json={"title": "Changed", "revision": 1}
            )
        ).status_code == 200
    elif how == "move":
        assert (
            await client.post(
                f"{outline}/{key}/move", json={"parent_id": None, "revision": 1}
            )
        ).status_code == 200
    elif how == "delete":
        assert (
            await client.delete(f"{outline}/{key}", params={"revision": 1})
        ).status_code == 204
    else:
        await make_node(
            client, project_id, "New inside", parent_id=parent, after_id=left
        )
    for accept in (False, True):
        await conflict(
            client,
            item_path(path, items[1]),
            "assist.anchor_changed",
            accept_changes=accept,
        )


async def test_surroundings_report_changed_added_removed(client, configured):
    _, project_id, _, _ = configured
    outline = outline_url(project_id)
    upstream = await make_node(client, project_id, "Edited upstream")
    removed = await make_node(client, project_id, "Removed upstream")
    anchor = await make_node(client, project_id, "Anchor")
    moved = await make_node(client, project_id, "Out of initial context")
    path, items = await proposal(client, configured, {"node_id": anchor})
    endpoint = item_path(path, items[1])
    assert (
        await client.patch(
            f"{outline}/{upstream}", json={"title": "Edited", "revision": 1}
        )
    ).status_code == 200
    assert (
        await client.delete(f"{outline}/{removed}", params={"revision": 1})
    ).status_code == 204
    new = await make_node(client, project_id, "New upstream", before_id=anchor)
    assert (
        await client.post(
            f"{outline}/{moved}/move",
            json={"parent_id": None, "before_id": anchor, "revision": 1},
        )
    ).status_code == 200
    assert await conflict(client, endpoint, "assist.outline_changed") == {
        "changed": [upstream],
        "added": sorted([new, moved]),
        "removed": [removed],
    }
    response = await client.post(
        endpoint, json={"nodes": [{"title": "New beat"}], "accept_changes": True}
    )
    assert response.status_code == 201, response.text


async def test_only_revisions_and_surroundings_matter(client, configured):
    owner, project_id, _, ai = configured
    parent = await make_node(client, project_id, "Parent")
    anchor = await make_node(client, project_id, "Anchor", parent_id=parent)
    outside = await make_node(client, project_id, "Outside surroundings")
    async with project_writer(ai.meter.write, owner, project_id) as (
        session,
        project_row,
    ):
        rule = await ProjectChildRepository(
            session, ProjectRule, project_row, ProjectRule.deleted_at.is_(None)
        ).create(text="Draft rule")
        card = await ProjectChildRepository(
            session, Entity, project_row, Entity.deleted_at.is_(None)
        ).create(
            name="Selected figure", kind="character", aliases=[], sources=[], data={}
        )
    fake = configured[2]
    fake.response = json.dumps(
        {"items": [ANSWER, option("First"), option("Second"), option("Third")]}
    )
    run = await enqueue(
        client,
        project_id,
        anchor={"node_id": anchor},
        entity_ids=[str(card.id)],
        input={"question": "Sample", "want_options": True},
    )
    path = f"{PREFIX.format(project_id=project_id)}/{run['id']}"
    items = (await terminal(client, path))["items"]
    async with project_writer(ai.meter.write, owner, project_id) as (
        session,
        project_row,
    ):
        await ProjectChildRepository(
            session, ProjectRule, project_row, ProjectRule.deleted_at.is_(None)
        ).update(rule.id, text="Edited rule")
        await ProjectChildRepository(
            session, Entity, project_row, Entity.deleted_at.is_(None)
        ).update(card.id, name="Edited card", revision=2)
        # Force the same position-only update used during sibling renumbering.
        await ProjectChildRepository(
            session, OutlineNode, project_row, OutlineNode.deleted_at.is_(None)
        ).update(UUID(anchor), position=8)
    assert (
        await client.patch(
            f"{outline_url(project_id)}/{outside}",
            json={"title": "Changed outside", "revision": 1},
        )
    ).status_code == 200
    response = await client.post(
        item_path(path, items[1]), json={"nodes": [{"title": "Inserted"}]}
    )
    assert response.status_code == 201, response.text


async def test_validation_unadoptable_items_and_erasure(client, configured):
    owner, project_id, _, ai = configured
    anchor = await make_node(client, project_id, "Anchor")
    path, items = await proposal(client, configured, {"node_id": anchor})
    await conflict(client, item_path(path, items[0]), "assist.not_adoptable")
    run_id = UUID(path.rsplit("/", 1)[1])
    async with ai.meter.write.begin() as session:
        run = await project_runs(session, owner, project_id).get(run_id)
        await run_items(session, run).update(UUID(items[2]["id"]), kind="finding")
    await conflict(client, item_path(path, items[2]), "assist.not_adoptable")
    endpoint = item_path(path, items[1])
    too_deep = {"title": "Too deep"}
    for _ in range(3):
        too_deep = {"title": "Parent", "children": [too_deep]}
    for body in ({"title": "Invalid\u0000"}, too_deep):
        response = await client.post(endpoint, json={"nodes": [body]})
        assert response.status_code == 422, response.text
    assert (await client.delete(path)).status_code == 204
    await conflict(client, endpoint, "assist.not_adoptable")
    path, items = await proposal(client, configured, {})
    await conflict(client, item_path(path, items[1]), "assist.not_adoptable")


async def test_cards_and_nodes_roll_back_together(client, configured):
    owner, project_id, _, ai = configured
    anchor = await make_node(client, project_id, "Anchor")
    path, items = await proposal(client, configured, {"node_id": anchor})
    endpoint = item_path(path, items[1])
    card = {"name": "Proposed card", "kind": "character"}
    run_id = UUID(path.rsplit("/", 1)[1])
    async with ai.meter.write.begin() as session:
        run = await project_runs(session, owner, project_id).get(run_id)
        await run_items(session, run).update(
            UUID(items[1]["id"]),
            content={**items[1]["content"], "cards": [card]},
        )
    other_project = await project(client)
    response = await client.post(f"/api/projects/{other_project}/entities", json=card)
    assert response.status_code == 201, response.text
    foreign_entity = response.json()["id"]

    body = {
        "cards": [card],
        "nodes": [{"title": "Valid first", "entity_ids": ["new:0"]}],
    }
    invalid_card = {
        "name": "Invalid card",
        "kind": "place",
        "data": {"parent_place_id": str(uuid4())},
    }
    for invalid in (
        {**body, "cards": [card, invalid_card]},
        {
            **body,
            "nodes": [
                *body["nodes"],
                {"title": "Invalid reference", "entity_ids": [foreign_entity]},
            ],
        },
    ):
        response = await client.post(endpoint, json=invalid)
        assert response.status_code == 422, response.text
        assert (await client.get(f"/api/projects/{project_id}/entities")).json() == []
        assert (await client.get(outline_url(project_id))).json()["tree"][0][
            "children"
        ] == []
        assert (await client.get(path)).json()["items"][1]["state"] == "open"
        assert (await client.get(ADOPTIONS.format(project_id=project_id))).json() == []

    response = await client.post(endpoint, json=body)
    assert response.status_code == 201, response.text
    adoption = response.json()
    assert adoption["nodes"][0]["entities"][0]["id"] == adoption["entity_ids"][0]


async def test_adopt_hides_other_users_and_projects(
    client, configured, account_factory: AccountFactory
):
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Anchor")
    path, items = await proposal(client, configured, {"node_id": anchor})
    endpoint = item_path(path, items[1])
    assert (
        await client.post(
            item_path(path, {"id": str(uuid4())}), json={"nodes": [{"title": "Sample"}]}
        )
    ).status_code == 404
    other = await account_factory()
    await login(client, other.email)
    own_project = await project(client)
    for target in (endpoint, endpoint.replace(str(project_id), str(own_project))):
        assert (
            await client.post(target, json={"nodes": [{"title": "Sample"}]})
        ).status_code == 404
    response = await client.get(
        outline_url(own_project), params={"origin_item_id": items[1]["id"]}
    )
    assert response.json() == {"tree": [], "unplaced": []}
