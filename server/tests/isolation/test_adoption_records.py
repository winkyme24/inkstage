import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

from app.ai.router import AiRouter
from app.db.base import utc_now
from app.db.models import AssistAdoption, OutlineNode
from app.services.assist.adoption_records import project_adoptions
from app.services.assist.tools import TOOLS
from app.services.outline import OutlineStore
from app.services.outline_data import OutlineMove
from app.services.projects import ProjectChildRepository, project_writer
from tests.isolation.registry import AccountFactory
from tests.isolation.test_adoption import (
    conflict,
    item_path,
    make_node,
    outline_url,
    proposal,
)
from tests.isolation.test_arrange import gap, ordering, piece, run_arrange
from tests.isolation.test_assist import ADOPTIONS, Script, project
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_enrich_cast import GAP, figure
from tests.isolation.test_enrich_cast import run_tool as run_figure
from tests.isolation.test_import_outline import import_result, marker
from tests.isolation.test_outline_assist_tools import options, run_tool
from tests.test_identities import download, login

ADOPTING_TOOLS = (
    "arrange",
    "bridge",
    "enrich_cast",
    "flesh_out",
    "free_question",
    "ground_emotion",
    "import_outline",
    "justify",
)
BEAT_TOOLS = ("flesh_out", "ground_emotion", "justify")
type Configured = tuple[UUID, UUID, Script, AiRouter]


def test_record_cases_cover_all_adopting_tools() -> None:
    assert set(ADOPTING_TOOLS) == {
        name
        for name, tool in TOOLS.items()
        if {"option", "proposal"} & tool.items.keys() or not tool.items
    }


def created(nodes: list[dict[str, Any]]) -> Iterator[dict[str, object]]:
    for node in nodes:
        yield {
            "id": node["id"],
            "revision": node["revision"],
            "location": {"parent_id": node["parent_id"], "position": node["position"]},
        }
        yield from created(node["children"])


async def records(configured: Configured) -> list[AssistAdoption]:
    owner, project_id, _, ai = configured
    async with ai.meter.read() as session:
        return await project_adoptions(session, owner, project_id).list(limit=None)


async def outline_snapshot(client: AsyncClient, project_id: UUID) -> dict[str, object]:
    def node_snapshot(node: dict[str, Any]) -> dict[str, object]:
        return {
            **{
                key: value
                for key, value in node.items()
                if key not in {"position", "revision", "updated_at", "children"}
            },
            "children": [node_snapshot(child) for child in node.get("children", [])],
        }

    response = await client.get(outline_url(project_id), params={"bodies": True})
    assert response.status_code == 200
    return {
        key: [node_snapshot(node) for node in nodes]
        for key, nodes in response.json().items()
    }


@pytest.mark.parametrize("tool", ADOPTING_TOOLS)
async def test_every_adopting_tool_writes_one_record(
    client: AsyncClient,
    configured: Configured,
    tool: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")
    owner, project_id, _, ai = configured
    left = await make_node(
        client, project_id, "Left", state="rough", purpose="Set up the next beat"
    )
    right = await make_node(client, project_id, "Right")
    span = {"after_id": left, "before_id": right}
    expected: dict[str, Any] = {
        "schema_version": 2,
        "nodes_created": [],
        "cards_created": [],
        "anchor_fix": None,
        "gap_replaced": None,
        "pieces_placed": [],
    }
    if tool == "arrange":
        moved = await make_node(client, project_id, "Loose piece", unplaced=True)
        child = await make_node(client, project_id, "Loose detail", unplaced=True)
        await make_node(client, project_id, "Spare piece", unplaced=True)
        moves = [piece(moved, left), gap(moved), piece(child, parent_id=moved)]
        alternative = ordering(moves)
        alternative["content"]["title"] = "Another ordering"
        path, run = await run_arrange(
            client, configured, [ordering(moves), alternative]
        )
        endpoint = item_path(path, run["items"][0])
        body = {"moves": moves}
        async with ai.meter.read() as session:
            store = await OutlineStore.for_project(session, owner, project_id)
            expected["pieces_placed"] = [
                {
                    "node_id": node_id,
                    "effective_revision_before": 1,
                    "revision_after": 2,
                    "unplaced_order_before": (
                        await store.get(UUID(node_id))
                    ).unplaced_order,
                }
                for node_id in (moved, child)
            ]
    elif tool == "import_outline":
        endpoint, _, nodes = await import_result(
            client, configured, "Sample record body", [marker("Beat", "Sample record")]
        )
        body = {"nodes": nodes}
    elif tool == "enrich_cast":
        path, run = await run_figure(
            client,
            configured,
            [GAP, figure("First"), figure("Second"), figure("Third")],
            span,
        )
        item = run["items"][1]
        endpoint = item_path(path, item)
        body = {field: item["content"][field] for field in ("nodes", "cards")}
    elif tool == "free_question":
        path, items = await proposal(client, configured, {"node_id": left})
        endpoint = item_path(path, items[1])
        body = {
            "nodes": [{"title": "Sample record node", "body": "Sample record body"}]
        }
    else:
        anchor = span if tool == "bridge" else {"node_id": left}
        path, run = await run_tool(client, configured, tool, anchor, options(tool))
        item = run["items"][0]
        endpoint = item_path(path, item)
        body = {"nodes": item["content"]["nodes"], "fix_anchor": tool in BEAT_TOOLS}
        if tool in BEAT_TOOLS:
            expected["anchor_fix"] = {
                "node_id": left,
                "changed": True,
                "state_before": "rough",
                "effective_revision_before": 1,
                "revision_after": 2,
            }

    before = await outline_snapshot(client, project_id)
    response = await client.post(endpoint, json=body)
    assert response.status_code == 201, response.text
    result = response.json()
    [record] = await records(configured)
    assert str(record.id) == result["adoption"]["id"] == result["item"]["adoption_id"]
    assert str(record.item_id) == result["item"]["id"] and record.tool == tool
    assert record.undone_at is None and record.undo_report is None
    expected["nodes_created"] = list(
        created(
            [
                node
                for node in result["nodes"]
                if node["origin_item_id"] == result["item"]["id"]
            ]
        )
    )
    assert expected["nodes_created"]
    expected["cards_created"] = [
        {"id": identifier, "revision": 1} for identifier in result["entity_ids"]
    ]
    assert (len(expected["cards_created"]) == 1) == (tool == "enrich_cast")
    locations = {node["id"]: node["location"] for node in created(result["nodes"])}
    for placed in expected["pieces_placed"]:
        placed["location"] = locations[placed["node_id"]]
    assert record.effects == expected
    detail_url = f"{ADOPTIONS.format(project_id=project_id)}/{record.id}"
    preview = await client.get(detail_url)
    assert preview.json()["preview"]["complete"]
    assert all(
        effect["status"] == "untouched"
        for effect in preview.json()["preview"]["effects"]
    )
    undone = await client.post(f"{detail_url}/undo")
    assert undone.status_code == 200, undone.text
    assert undone.json()["complete"]
    assert await outline_snapshot(client, project_id) == before
    async with ai.meter.read() as session:
        store = await OutlineStore.for_project(session, owner, project_id)
        anchor = await store.get(UUID(left))
        assert anchor.revision == (3 if tool in BEAT_TOOLS else 1)
        assert anchor.effective_revision == 1
        assert (await store.get(UUID(right))).revision == 1
        for placed_piece in expected["pieces_placed"]:
            node = await store.get(UUID(placed_piece["node_id"]))
            assert node.revision == placed_piece["revision_after"] + 1
            assert node.effective_revision == placed_piece["effective_revision_before"]
            assert node.unplaced_order == placed_piece["unplaced_order_before"]
    assert set(undone.json()["removed_node_ids"]) == {
        effect["id"] for effect in expected["nodes_created"]
    }
    for card_id in result["entity_ids"]:
        assert (
            await client.get(f"/api/projects/{project_id}/entities/{card_id}")
        ).status_code == 404
    detail = await client.get(detail_url)
    assert detail.json()["report"] == undone.json() and detail.json()["preview"] is None
    run_url = endpoint.split("/items/")[0]
    items_after = (await client.get(run_url)).json()["items"]
    item = next(item for item in items_after if item["id"] == result["item"]["id"])
    assert item["state"] == "open" and item["adoption_id"] is None
    if tool == "free_question":
        node_id = result["nodes"][0]["id"]
        for read in (preview, detail):
            assert read.json()["effects"]["names"][node_id] == "Sample record node"
    assert "Sample record node" not in undone.text
    for payload in (preview.text, undone.text, detail.text):
        assert "Sample record body" not in payload
    retry = await client.post(endpoint, json=body)
    assert retry.status_code == 201, retry.text
    retry_id = retry.json()["adoption"]["id"]
    collection = ADOPTIONS.format(project_id=project_id)
    assert (await client.post(f"{collection}/{retry_id}/undo")).status_code == 200
    alternative = next(
        (
            entry
            for entry in items_after
            if entry["id"] != item["id"] and entry["kind"] in {"option", "proposal"}
        ),
        None,
    )
    if alternative is not None:
        retry = await client.post(item_path(run_url, alternative), json=body)
        assert retry.status_code == 201, retry.text
    assert "Sample record body" not in caplog.text
    assert "Sample record node" not in caplog.text
    assert "Sample record body" not in json.dumps(record.effects)


@pytest.mark.parametrize("tool", BEAT_TOOLS)
async def test_anchor_requests_with_and_without_changes(
    client: AsyncClient, configured: Configured, tool: str
) -> None:
    _, project_id, _, _ = configured
    anchor = await make_node(
        client, project_id, "Anchor", state="open", purpose="Set up the next beat"
    )
    for requested in (False, True, True):
        path, run = await run_tool(
            client, configured, tool, {"node_id": anchor}, options(tool)
        )
        item = run["items"][0]
        response = await client.post(
            item_path(path, item),
            json={
                "nodes": item["content"]["nodes"],
                "fix_anchor": requested,
            },
        )
        assert response.status_code == 201, response.text
    first, fixed, shared = await records(configured)
    assert first.effects["anchor_fix"] is None
    assert fixed.effects["anchor_fix"] == {
        "node_id": anchor,
        "changed": True,
        "state_before": "open",
        "effective_revision_before": 1,
        "revision_after": 2,
    }
    assert shared.effects["anchor_fix"] == {
        "node_id": anchor,
        "changed": False,
        "revision_after": 2,
    }


async def test_bridge_records_original_gap_neighbours(
    client: AsyncClient, configured: Configured
) -> None:
    _, project_id, _, _ = configured
    parent = await make_node(client, project_id, "Parent")
    left = await make_node(client, project_id, "Left", parent_id=parent)
    replaced = await make_node(
        client, project_id, "Gap", parent_id=parent, state="open"
    )
    right = await make_node(client, project_id, "Right", parent_id=parent)
    path, run = await run_tool(
        client,
        configured,
        "bridge",
        {"parent_id": parent, "after_id": left, "before_id": right},
        options("bridge"),
    )
    item = run["items"][0]
    response = await client.post(
        item_path(path, item), json={"nodes": item["content"]["nodes"]}
    )
    assert response.status_code == 201, response.text
    [record] = await records(configured)
    expected = {
        "node_id": replaced,
        "parent_id": parent,
        "previous_sibling_id": left,
        "next_sibling_id": right,
    }
    assert record.effects["gap_replaced"] == expected
    detail = await client.get(f"{ADOPTIONS.format(project_id=project_id)}/{record.id}")
    assert detail.status_code == 200
    assert detail.json()["effects"]["gap_replaced"] == {
        **expected,
        "parent_status": "present",
        "previous_sibling_status": "untouched",
        "next_sibling_status": "untouched",
    }


async def test_whole_outline_enrichment_records_unplaced_nodes(
    client: AsyncClient, configured: Configured
) -> None:
    path, run = await run_figure(
        client,
        configured,
        [GAP, figure("First"), figure("Second"), figure("Third")],
    )
    item = run["items"][1]
    response = await client.post(
        item_path(path, item),
        json={field: item["content"][field] for field in ("nodes", "cards")},
    )
    assert response.status_code == 201, response.text
    [record] = await records(configured)
    assert record.effects["nodes_created"] == list(created(response.json()["nodes"]))
    assert record.effects["cards_created"] == [
        {"id": identifier, "revision": 1}
        for identifier in response.json()["entity_ids"]
    ]
    assert all(node["position"] is None for node in response.json()["nodes"])


async def test_arrange_can_adopt_picked_item_but_refuses_empty_ordering(
    client: AsyncClient, configured: Configured
) -> None:
    _, project_id, _, _ = configured
    loose = await make_node(client, project_id, "Loose piece", unplaced=True)
    moves = [piece(loose)]
    path, run = await run_arrange(client, configured, [ordering(moves)])
    item = run["items"][0]
    endpoint = item_path(path, item)
    patch_url = endpoint.removesuffix("/adopt")
    marked = await client.patch(patch_url, json={"state": "picked"})
    assert marked.status_code == 200 and marked.json()["adoption_id"] is None
    empty = await client.post(endpoint, json={"moves": []})
    assert empty.status_code == 422
    assert await records(configured) == []
    assert (await client.get(path)).json()["items"][0]["adoption_id"] is None
    adopted = await client.post(endpoint, json={"moves": moves})
    assert adopted.status_code == 201, adopted.text
    identifier = adopted.json()["adoption"]["id"]
    assert adopted.json()["item"]["ordering_counts"] == {"pieces": 1, "gaps": 0}
    assert (await client.get(path)).json()["items"][0]["ordering_counts"] == {
        "pieces": 1,
        "gaps": 0,
    }
    [record] = await records(configured)
    assert record.effects["pieces_placed"][0]["node_id"] == loose
    refused = await client.patch(patch_url, json={"state": "open"})
    retry = await client.post(endpoint, json={"moves": moves})
    for result in (refused, retry):
        assert result.status_code == 409
        assert result.json()["error"]["code"] == "assist.already_adopted"
        assert result.json()["error"]["params"] == {"adoption_id": identifier}
    note = await client.patch(patch_url, json={"note": "Sample note"})
    assert note.status_code == 200
    assert (
        note.json()["adoption_id"] == identifier
        and note.json()["note"] == "Sample note"
    )
    unchanged = await client.patch(patch_url, json={"state": "picked"})
    assert unchanged.status_code == 200
    assert (await client.get(path)).json()["items"][0]["adoption_id"] == identifier
    collection = ADOPTIONS.format(project_id=project_id)
    undone = await client.post(f"{collection}/{identifier}/undo")
    assert undone.status_code == 200 and undone.json()["complete"]
    assert (await client.get(path)).json()["items"][0]["state"] == "open"
    assert (await client.post(endpoint, json={"moves": moves})).status_code == 201


async def test_legacy_fallback_applies_only_without_any_record(
    client: AsyncClient, configured: Configured
) -> None:
    owner, project_id, _, ai = configured
    anchor = await make_node(client, project_id, "Anchor")
    path, items = await proposal(client, configured, {"node_id": anchor})
    item = items[1]
    loose = await make_node(client, project_id, "Earlier adopted node")
    async with project_writer(ai.meter.write, owner, project_id) as (session, row):
        await ProjectChildRepository(
            session, OutlineNode, row, OutlineNode.deleted_at.is_(None)
        ).update(UUID(loose), origin_item_id=UUID(item["id"]))
    endpoint = item_path(path, item)
    assert (
        await conflict(client, endpoint, "assist.already_adopted", accept_changes=True)
        == {}
    )
    async with ai.meter.write.begin() as session:
        await project_adoptions(session, owner, project_id).create(
            project_id=project_id,
            item_id=UUID(item["id"]),
            tool="free_question",
            effects={"schema_version": 1},
            undone_at=utc_now(),
        )
    assert (await client.get(path)).json()["items"][1]["adoption_id"] is None
    adopted = await client.post(
        endpoint, json={"nodes": [{"title": "Another beat"}], "accept_changes": True}
    )
    assert adopted.status_code == 201, adopted.text
    assert len(await records(configured)) == 2
    collection = ADOPTIONS.format(project_id=project_id)
    active = (await client.get(collection, params={"active": True})).json()
    undone = (
        await client.get(collection, params={"active": False, "item_id": item["id"]})
    ).json()
    assert len(active) == len(undone) == 1
    assert active[0]["id"] == adopted.json()["adoption"]["id"]
    assert undone[0]["undone_at"] is not None
    assert (
        await client.get(collection, params={"offset": 1, "limit": 1})
    ).json() == undone
    assert (
        await client.get(collection, params={"item_id": items[2]["id"]})
    ).json() == []


async def test_legacy_arrange_with_no_origin_nodes_fails_stale_context(
    client: AsyncClient, configured: Configured
) -> None:
    owner, project_id, _, ai = configured
    loose = await make_node(client, project_id, "Piece", unplaced=True)
    moves = [piece(loose)]
    path, run = await run_arrange(client, configured, [ordering(moves)])
    endpoint = item_path(path, run["items"][0])
    async with project_writer(ai.meter.write, owner, project_id) as (session, row):
        await OutlineStore(session, row, locked=True).move(
            UUID(loose), OutlineMove(parent_id=None)
        )
    assert (
        await client.patch(endpoint.removesuffix("/adopt"), json={"state": "picked"})
    ).status_code == 200
    result = await client.post(endpoint, json={"moves": moves})
    assert result.status_code == 409
    assert result.json()["error"]["code"] == "assist.anchor_changed"
    assert await records(configured) == []


@pytest.mark.parametrize("management", [False, True], ids=["ordinary", "management"])
async def test_adoption_reads_are_scoped_and_erasure_keeps_record(
    client: AsyncClient,
    configured: Configured,
    account_factory: AccountFactory,
    management: bool,
) -> None:
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Anchor")
    path, items = await proposal(client, configured, {"node_id": anchor})
    endpoint = item_path(path, items[1])
    adopted = (
        await client.post(endpoint, json={"nodes": [{"title": "Kept beat"}]})
    ).json()
    identifier = adopted["adoption"]["id"]
    collection = ADOPTIONS.format(project_id=project_id)
    detail_url = f"{collection}/{identifier}"
    [entry] = (await client.get(collection)).json()
    assert entry == {
        **adopted["adoption"],
        "item_id": items[1]["id"],
        "run_id": items[1]["run_id"],
        "tool": "free_question",
        "undone_at": None,
        "nodes_created": 1,
        "cards_created": 0,
        "pieces_placed": 0,
        "anchor_fixed": 0,
        "gap_replaced": 0,
    }
    before = (await client.get(detail_url)).json()
    assert before["preview"]["complete"] and before["report"] is None
    assert before == {
        **entry,
        "preview": before["preview"],
        "report": None,
        "effects": {
            "nodes_created": [adopted["nodes"][0]["id"]],
            "cards_created": [],
            "pieces_placed": [],
            "anchor_id": None,
            "gap_replaced": None,
            "names": {adopted["nodes"][0]["id"]: "Kept beat"},
        },
    }
    [record_before] = await records(configured)
    assert (await client.delete(path)).status_code == 204
    assert (await client.get(collection)).json() == [{**entry, "run_id": None}]
    assert (await client.get(detail_url)).json() == {**before, "run_id": None}
    [record_after] = await records(configured)
    assert record_after.effects == record_before.effects
    assert record_after.updated_at == record_before.updated_at
    assert (
        await client.get(f"{outline_url(project_id)}/{adopted['nodes'][0]['id']}")
    ).status_code == 200
    await conflict(client, endpoint, "assist.not_adoptable")
    undone = await client.post(f"{detail_url}/undo")
    assert undone.status_code == 200 and undone.json()["complete"]
    assert (
        await client.get(f"{outline_url(project_id)}/{adopted['nodes'][0]['id']}")
    ).status_code == 404
    await conflict(client, endpoint, "assist.not_adoptable")

    own_other_project = ADOPTIONS.format(project_id=await project(client))
    assert (await client.get(f"{own_other_project}/{identifier}")).status_code == 404
    assert (
        await client.post(f"{own_other_project}/{identifier}/undo")
    ).status_code == 404
    assert (await client.get(own_other_project)).json() == []
    other = await account_factory(management=management)
    await login(client, other.id)
    other_project = ADOPTIONS.format(project_id=await project(client))
    assert (await client.get(other_project)).json() == []
    for url in (collection, detail_url, f"{other_project}/{identifier}"):
        assert (await client.get(url)).status_code == 404
    for url in (detail_url, f"{other_project}/{identifier}"):
        assert (await client.post(f"{url}/undo")).status_code == 404


async def test_bundle_round_trip_leaves_adoption_history_out(
    client: AsyncClient, configured: Configured
) -> None:
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Anchor")
    path, items = await proposal(client, configured, {"node_id": anchor})
    response = await client.post(
        item_path(path, items[1]), json={"nodes": [{"title": "Saved beat"}]}
    )
    assert response.status_code == 201, response.text
    adopted = response.json()
    exported = await download(
        client, f"/api/projects/{project_id}/export", {"format": "bundle"}
    )
    assert exported.status_code == 200, exported.text
    assert adopted["adoption"]["id"] not in exported.text
    assert items[1]["id"] not in exported.text
    assert "adoptions" not in exported.json()
    imported = await client.post("/api/projects/import", json=exported.json())
    assert imported.status_code == 201, imported.text
    new_project = imported.json()["project_id"]
    assert (await client.get(ADOPTIONS.format(project_id=new_project))).json() == []
    outline = (await client.get(outline_url(new_project))).json()
    assert outline["tree"][0]["children"][0]["title"] == "Saved beat"
