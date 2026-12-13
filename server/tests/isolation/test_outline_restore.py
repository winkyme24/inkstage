import asyncio
from random import Random
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models import OutlineNode
from app.services.outline import POSITION_GAP
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login

from .test_adoption import outline_url
from .test_adoption_records import Configured
from .test_adoption_undo import (
    adopt_at,
    assert_refused,
    detail_url,
    undo,
)
from .test_assist import configured as configured
from .test_assist import project as project
from .test_isolation import create_project
from .test_outline import create
from .test_outline import outline as outline
from .test_readopt_after_undo import arrange_piece, unplaced_orders


async def delete(client: AsyncClient, path: str, node: dict) -> None:
    response = await client.delete(
        f"{path}/{node['id']}", params={"revision": node["revision"]}
    )
    assert response.status_code == 204, response.text


async def trash(client: AsyncClient, path: str, **params: object) -> list[dict]:
    response = await client.get(path, params={"deleted": "true", **params})
    assert response.status_code == 200, response.text
    return response.json()


async def restore(client: AsyncClient, path: str, node: dict) -> dict:
    response = await client.post(f"{path}/{node['id']}/restore")
    assert response.status_code == 200, response.text
    return response.json()


async def legacy_deletions(engine: AsyncEngine, path: str) -> None:
    # Simulate tombstones written before this feature recorded their provenance.
    table = OutlineNode.__table__
    async with engine.begin() as conn:
        await conn.execute(
            update(table)
            .where(table.c.project_id == UUID(path.split("/")[3]))
            .values(deletion=None)
        )


@pytest.mark.parametrize("legacy", [False, True])
async def test_restore_only_one_deletion_group(
    client: AsyncClient, outline: str, engine: AsyncEngine, legacy: bool
) -> None:
    left = await create(client, outline, "Left")
    root = await create(client, outline, "Root", body="Invented description")
    right = await create(client, outline, "Right")
    earlier = await create(client, outline, "Earlier", parent_id=root["id"])
    also_earlier = await create(client, outline, "Also earlier", parent_id=root["id"])
    child = await create(client, outline, "Child", parent_id=root["id"])
    grandchild = await create(client, outline, "Grandchild", parent_id=child["id"])
    await delete(client, outline, earlier)
    await delete(client, outline, also_earlier)
    await delete(client, outline, root)
    if legacy:
        await legacy_deletions(engine, outline)

    trashed_root, *separate = await trash(client, outline)
    assert [row["id"] for row in separate] == [also_earlier["id"], earlier["id"]]
    assert trashed_root["id"] == root["id"] and "body" not in trashed_root
    [trashed_child] = trashed_root["children"]
    [trashed_grandchild] = trashed_child["children"]
    assert trashed_child["id"] == child["id"]
    assert trashed_grandchild["id"] == grandchild["id"]
    assert trashed_root["deleted_at"] == trashed_grandchild["deleted_at"]
    assert all(row["deleted_at"] < trashed_root["deleted_at"] for row in separate)
    listed_bodies = await trash(client, outline, bodies="true")
    assert listed_bodies[0]["body"] == root["body"]
    assert (await client.post(f"{outline}/{child['id']}/restore")).status_code == 404

    restored = await restore(client, outline, root)
    restored_child = restored["children"][0]
    assert restored["body"] == root["body"]
    assert "deleted_at" not in restored
    assert [restored["revision"], restored_child["revision"]] == [2, 2]
    assert restored_child["children"][0]["revision"] == 2
    live = (await client.get(outline)).json()
    assert [row["id"] for row in live["tree"]] == [left["id"], root["id"], right["id"]]
    assert [row["id"] for row in await trash(client, outline)] == [
        also_earlier["id"],
        earlier["id"],
    ]
    repeated = await client.post(f"{outline}/{root['id']}/restore")
    assert repeated.status_code == 404
    assert repeated.json()["error"]["code"] == "not_found"


async def test_deleted_parent_and_unplaced_order(
    client: AsyncClient, outline: str
) -> None:
    parent = await create(client, outline, "Parent")
    child = await create(client, outline, "Child", parent_id=parent["id"])
    parked = await create(client, outline, "First fragment", unplaced=True)
    await delete(client, outline, child)
    await delete(client, outline, parent)
    restored = await restore(client, outline, child)
    assert restored["parent_id"] is None and restored["position"] is None
    assert [row["id"] for row in (await client.get(outline)).json()["unplaced"]] == [
        parked["id"],
        child["id"],
    ]
    await delete(client, outline, restored)
    deleted, _ = await trash(client, outline)
    assert deleted["id"] == child["id"]
    assert (await restore(client, outline, child))["position"] is None
    assert (await restore(client, outline, parent))["children"] == []


async def test_trash_pages_placed_and_unplaced_deletions_together(
    client: AsyncClient, outline: str
) -> None:
    root = await create(client, outline, "Root")
    child = await create(client, outline, "Child", parent_id=root["id"])
    fragment = await create(client, outline, "Fragment", unplaced=True)
    await delete(client, outline, fragment)
    await delete(client, outline, root)

    [first, second] = await trash(client, outline)
    assert first["id"] == root["id"]
    assert [row["id"] for row in first["children"]] == [child["id"]]
    assert second["id"] == fragment["id"] and second["position"] is None
    assert first["deleted_at"] > second["deleted_at"]
    assert await trash(client, outline, offset=0, limit=1) == [first]
    assert await trash(client, outline, offset=1, limit=1) == [second]
    assert await trash(client, outline, offset=2, limit=1) == []
    for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        response = await client.get(outline, params={"deleted": True, **params})
        assert response.status_code == 422


async def test_restore_allocates_unplaced_order_after_live_and_reserved_slots(
    client: AsyncClient, configured: Configured
) -> None:
    project_id = configured[1]
    outline = outline_url(project_id)
    live = await create(client, outline, "Live fragment", unplaced=True)
    deleted = await create(client, outline, "Deleted fragment", unplaced=True)
    moved = await create(client, outline, "Placed by adoption", unplaced=True)
    adoption = await arrange_piece(client, configured, moved["id"])
    await delete(client, outline, deleted)
    await restore(client, outline, deleted)
    assert await unplaced_orders(configured) == {
        live["id"]: POSITION_GAP,
        deleted["id"]: 4 * POSITION_GAP,
    }
    assert (await undo(client, adoption))["complete"]
    assert await unplaced_orders(configured) == {
        live["id"]: POSITION_GAP,
        moved["id"]: 3 * POSITION_GAP,
        deleted["id"]: 4 * POSITION_GAP,
    }


async def test_restore_subtree_preserves_structure_at_depth_limit(
    client: AsyncClient, outline: str
) -> None:
    outer = await create(client, outline, "Outer")
    inner = await create(client, outline, "Inner", parent_id=outer["id"])
    parent = await create(client, outline, "Parent")
    root = await create(client, outline, "Root", parent_id=parent["id"])
    child = await create(client, outline, "Child", parent_id=root["id"])
    await delete(client, outline, root)
    moved = await client.post(
        f"{outline}/{parent['id']}/move",
        json={"parent_id": inner["id"], "revision": parent["revision"]},
    )
    assert moved.status_code == 200, moved.text
    restored = await restore(client, outline, root)
    assert restored["parent_id"] is None and restored["position"] is not None
    assert restored["children"][0]["id"] == child["id"]
    assert restored["children"][0]["parent_id"] == root["id"]
    assert [row["id"] for row in (await client.get(outline)).json()["tree"]] == [
        outer["id"],
        root["id"],
    ]


@pytest.mark.parametrize("change", ["one", "both", "reversed", "unplaced_parent"])
async def test_restore_checks_the_original_slot(
    client: AsyncClient, outline: str, change: str
) -> None:
    parent = await create(client, outline, "Parent")
    left = await create(client, outline, "Left", parent_id=parent["id"])
    node = await create(client, outline, "Deleted", parent_id=parent["id"])
    right = await create(client, outline, "Right", parent_id=parent["id"])
    await delete(client, outline, node)
    if change in {"one", "both", "unplaced_parent"}:
        await delete(client, outline, left)
    if change in {"both", "unplaced_parent"}:
        await delete(client, outline, right)
    if change == "reversed":
        moved = await client.post(
            f"{outline}/{left['id']}/move",
            json={"parent_id": parent["id"], "after_id": right["id"], "revision": 1},
        )
        assert moved.status_code == 200, moved.text
    if change == "unplaced_parent":
        moved = await client.post(
            f"{outline}/{parent['id']}/move", json={"unplace": True, "revision": 1}
        )
        assert moved.status_code == 200, moved.text
    restored = await restore(client, outline, node)
    if change in {"one", "both"}:
        assert restored["parent_id"] == parent["id"]
        assert restored["position"] == node["position"]
    else:
        assert restored["parent_id"] is None and restored["position"] is None


@pytest.mark.parametrize("with_child", [False, True])
async def test_restore_keeps_parent_when_a_new_sibling_takes_the_old_position(
    client: AsyncClient, outline: str, with_child: bool
) -> None:
    parent = await create(client, outline, "Part One")
    other = await create(client, outline, "Part Two")
    old = await create(client, outline, "Old chapter", parent_id=parent["id"])
    child = (
        await create(client, outline, "Scene", parent_id=old["id"])
        if with_child
        else None
    )
    await delete(client, outline, old)
    new = await create(client, outline, "New chapter", parent_id=parent["id"])
    assert new["position"] == old["position"]

    restored = await restore(client, outline, old)
    assert restored["parent_id"] == parent["id"]
    assert [row["id"] for row in restored["children"]] == (
        [child["id"]] if child is not None else []
    )
    tree = (await client.get(outline)).json()
    assert [row["id"] for row in tree["tree"]] == [parent["id"], other["id"]]
    assert [row["id"] for row in tree["tree"][0]["children"]] == [
        old["id"],
        new["id"],
    ]
    assert tree["unplaced"] == []


async def test_concurrent_restore_with_missing_entity(
    client: AsyncClient, outline: str
) -> None:
    entities = f"{outline.split('/outline/')[0]}/entities"
    response = await client.post(entities, json={"kind": "character", "name": "Scout"})
    assert response.status_code == 201, response.text
    card = response.json()
    root = await create(client, outline, "Fragment", entity_ids=[card["id"]])
    await delete(client, outline, root)
    assert (
        await client.delete(f"{entities}/{card['id']}", params={"revision": 1})
    ).status_code == 204
    missing = [{"id": card["id"], "missing": True}]
    assert (await trash(client, outline))[0]["entities"] == missing

    path = f"{outline}/{root['id']}/restore"
    responses = await asyncio.gather(client.post(path), client.post(path))
    assert sorted(response.status_code for response in responses) == [200, 404]
    restored = next(response.json() for response in responses if response.is_success)
    assert restored["entities"] == missing and restored["revision"] == 2
    assert (await trash(client, outline)) == []


async def test_trash_is_isolated(
    client: AsyncClient, outline: str, account_factory: AccountFactory
) -> None:
    node = await create(client, outline, "Private fragment")
    await delete(client, outline, node)
    other_project = outline_url(await create_project(client))
    assert await trash(client, other_project) == []
    assert (
        await client.post(f"{other_project}/{node['id']}/restore")
    ).status_code == 404
    other_owner = await account_factory()
    await login(client, other_owner.email)
    assert (await client.get(outline, params={"deleted": "true"})).status_code == 404
    assert (await client.post(f"{outline}/{node['id']}/restore")).status_code == 404


@pytest.mark.parametrize("legacy", [False, True])
async def test_adoption_tombstones_stay_with_undo(
    client: AsyncClient, configured: Configured, engine: AsyncEngine, legacy: bool
) -> None:
    _, project_id, _, _ = configured
    outline = outline_url(project_id)
    gap = await create(client, outline, "Gap", state="open")
    adopted = await adopt_at(client, configured, gap["id"])
    [replacement] = adopted["nodes"]
    if legacy:
        await legacy_deletions(engine, outline)
    assert (await trash(client, outline)) == []
    assert (await client.post(f"{outline}/{gap['id']}/restore")).status_code == 404

    report = await undo(client, detail_url(project_id, adopted))
    assert report["gap"] == "restored"
    assert report["removed_node_ids"] == [replacement["id"]]
    if legacy:
        await legacy_deletions(engine, outline)
    assert (await trash(client, outline)) == []
    assert (
        await client.post(f"{outline}/{replacement['id']}/restore")
    ).status_code == 404
    await delete(client, outline, gap)
    if legacy:
        await legacy_deletions(engine, outline)
    assert [row["id"] for row in (await trash(client, outline))] == [gap["id"]]
    assert (await restore(client, outline, gap))["revision"] == gap["revision"] + 1


@pytest.mark.parametrize("replace_gap", [False, True])
async def test_manual_restore_protects_adopted_work_from_undo(
    client: AsyncClient, configured: Configured, replace_gap: bool
) -> None:
    _, project_id, _, _ = configured
    outline = outline_url(project_id)
    anchor = await create(
        client, outline, "Anchor", state="open" if replace_gap else "fixed"
    )
    adopted = await adopt_at(client, configured, anchor["id"])
    [replacement] = adopted["nodes"]
    await delete(client, outline, replacement)
    listing = await trash(client, outline, origin_item_id=replacement["origin_item_id"])
    assert [row["id"] for row in listing] == [replacement["id"]]
    restored = await restore(client, outline, replacement)
    assert restored["revision"] == replacement["revision"] + 1

    target = detail_url(project_id, adopted)
    await assert_refused(
        client, target, {"id": replacement["id"], "kind": "node", "reason": "edited"}
    )
    report = await undo(client, target, keep=True)
    assert report["gap"] == ("kept" if replace_gap else None)
    assert [row["id"] for row in (await trash(client, outline))] == (
        [anchor["id"]] if replace_gap else []
    )
    assert (await client.get(f"{outline}/{replacement['id']}")).status_code == 200
    await delete(client, outline, restored)
    assert (await restore(client, outline, replacement))["revision"] == (
        restored["revision"] + 1
    )


@pytest.mark.parametrize(
    ("titles", "deletions"),
    [
        ("LABR", "AB"),
        ("ABC", "CB"),
        ("ABC", "AB"),
        ("ABC", "ABC"),
    ],
)
async def test_restore_neighbours_in_deletion_order(
    client: AsyncClient, outline: str, titles: str, deletions: str
) -> None:
    originals = {title: await create(client, outline, title) for title in titles}
    for title in deletions:
        await delete(client, outline, originals[title])
    for title in deletions:
        restored = await restore(client, outline, originals[title])
        assert restored["position"] == originals[title]["position"]
    live = (await client.get(outline)).json()
    assert [node["title"] for node in live["tree"]] == list(titles)
    assert live["unplaced"] == []


async def test_restore_uses_anchors_when_saved_position_is_now_occupied(
    client: AsyncClient, outline: str
) -> None:
    left = await create(client, outline, "Left")
    deleted = await create(client, outline, "Deleted")
    right = await create(client, outline, "Right")
    await delete(client, outline, deleted)
    occupant = await create(client, outline, "Occupant", after_id=left["id"])
    assert occupant["position"] == deleted["position"]
    restored = await restore(client, outline, deleted)
    assert left["position"] < restored["position"] < occupant["position"]
    live = (await client.get(outline)).json()["tree"]
    assert [row["id"] for row in live] == [
        left["id"],
        deleted["id"],
        occupant["id"],
        right["id"],
    ]


async def test_restore_chapters_with_scenes_in_deletion_order(
    client: AsyncClient, outline: str
) -> None:
    first = await create(client, outline, "Part 1")
    second = await create(client, outline, "Part 2")
    chapters = [
        await create(client, outline, f"Chapter {index}", parent_id=first["id"])
        for index in range(3)
    ]
    scenes = [
        await create(client, outline, "Scene", parent_id=chapter["id"])
        for chapter in chapters
    ]
    for chapter in reversed(chapters[1:]):
        await delete(client, outline, chapter)
    for chapter in reversed(chapters[1:]):
        restored = await restore(client, outline, chapter)
        assert restored["parent_id"] == first["id"]
        assert restored["position"] == chapter["position"]
    [part_one, part_two] = (await client.get(outline)).json()["tree"]
    assert part_two["id"] == second["id"]
    assert [node["id"] for node in part_one["children"]] == [
        chapter["id"] for chapter in chapters
    ]
    assert [node["children"][0]["id"] for node in part_one["children"]] == [
        scene["id"] for scene in scenes
    ]


@pytest.mark.parametrize("seed", [22, 34, 66])
async def test_random_restore_order_matches_sibling_model(
    client: AsyncClient, outline: str, seed: int
) -> None:
    random = Random(seed)
    originals = [await create(client, outline, f"Beat {index}") for index in range(8)]
    current = {row["id"]: row for row in originals}
    deleted: set[str] = set()
    for _ in range(28):
        node = random.choice(originals)
        node_id = node["id"]
        if node_id in deleted:
            restored = await restore(client, outline, node)
            assert restored["revision"] == current[node_id]["revision"] + 1
            current[node_id] = restored
            deleted.remove(node_id)
        else:
            await delete(client, outline, current[node_id])
            deleted.add(node_id)
        live = (await client.get(outline)).json()
        assert live["unplaced"] == []
        assert [row["id"] for row in live["tree"]] == [
            row["id"] for row in originals if row["id"] not in deleted
        ]
        assert {row["id"] for row in (await trash(client, outline))} == deleted


@pytest.mark.parametrize("legacy", [False, True])
async def test_restore_retained_gap_without_interfering_with_other_undo(
    client: AsyncClient, configured: Configured, engine: AsyncEngine, legacy: bool
) -> None:
    _, project_id, _, _ = configured
    outline = outline_url(project_id)
    anchor = await create(client, outline, "Original gap", state="open")
    earlier = await adopt_at(
        client,
        configured,
        anchor["id"],
        [{"title": "Gap", "state": "open", "body": "Initial text"}],
    )
    [gap] = earlier["nodes"]
    revised = await client.patch(
        f"{outline}/{gap['id']}", json={"revision": 1, "body": "Author revision"}
    )
    assert revised.status_code == 200, revised.text
    later = await adopt_at(client, configured, gap["id"])
    [replacement] = later["nodes"]
    revised_replacement = await client.patch(
        f"{outline}/{replacement['id']}",
        json={"revision": 1, "body": "Author replacement revision"},
    )
    assert revised_replacement.status_code == 200, revised_replacement.text
    assert (await client.post(f"{outline}/{gap['id']}/restore")).status_code == 404

    later_url = detail_url(project_id, later)
    assert (await undo(client, later_url, keep=True))["gap"] == "kept"
    if legacy:
        await legacy_deletions(engine, outline)
    [entry] = await trash(client, outline, bodies=True)
    assert entry["id"] == gap["id"] and entry["body"] == "Author revision"
    recovered = await restore(client, outline, gap)
    assert recovered["body"] == entry["body"] and recovered["revision"] == 3
    assert recovered["position"] is None
    assert (await client.post(f"{outline}/{gap['id']}/restore")).status_code == 404
    assert (await client.post(f"{later_url}/undo")).json()["error"]["code"] == (
        "assist.already_undone"
    )

    earlier_url = detail_url(project_id, earlier)
    await assert_refused(
        client, earlier_url, {"id": gap["id"], "kind": "node", "reason": "moved"}
    )
    await delete(client, outline, recovered)
    assert (await undo(client, earlier_url))["gap"] == "restored_elsewhere"
    assert (await client.get(f"{outline}/{replacement['id']}")).json() == (
        revised_replacement.json()
    )
    assert (await restore(client, outline, gap))["body"] == "Author revision"
