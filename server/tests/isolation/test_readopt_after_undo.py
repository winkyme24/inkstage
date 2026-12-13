from uuid import UUID

from httpx import AsyncClient

from app.services.assist.adoption_records import project_adoptions
from app.services.outline import OutlineStore
from app.services.projects import project_writer
from tests.isolation.test_adoption import item_path, make_node, outline_url, proposal
from tests.isolation.test_adoption_records import Configured, outline_snapshot, records
from tests.isolation.test_adoption_undo import adopt_at, detail_url, post_adoption, undo
from tests.isolation.test_arrange import ordering, piece, run_arrange
from tests.isolation.test_assist import configured as configured


async def test_repeated_readoption_keeps_old_and_active_manifests_distinct(
    client: AsyncClient, configured: Configured
) -> None:
    owner, project_id, _, ai = configured
    anchor = await make_node(client, project_id, "Anchor", state="open")
    old_path, old_items = await proposal(client, configured, {"node_id": anchor})
    endpoint = item_path(old_path, old_items[1])
    body = {"nodes": [{"title": "New beat"}], "fix_anchor": True}
    for revision in (2, 4, 6):
        adopted = await post_adoption(client, endpoint, **body)
        active_path, active_items = await proposal(
            client, configured, {"node_id": anchor}
        )
        assert (await undo(client, detail_url(project_id, adopted)))["complete"]
        active_reply = await client.post(
            item_path(active_path, active_items[1]),
            json={**body, "accept_changes": True},
        )
        assert active_reply.status_code == 409
        assert active_reply.json()["error"]["code"] == "assist.anchor_changed"
        record = (await records(configured))[-1]
        assert record.effects["anchor_fix"]["revision_after"] == revision
        assert record.effects["anchor_fix"]["effective_revision_before"] == 1
        async with ai.meter.read() as session:
            store = await OutlineStore.for_project(session, owner, project_id)
            node = await store.get(UUID(anchor))
            assert (node.revision, node.same_as_revision, node.state) == (
                revision + 1,
                1,
                "open",
            )

    url = f"{outline_url(project_id)}/{anchor}"
    fresh_path, _ = await proposal(client, configured, {"node_id": anchor})
    assert (await client.get(fresh_path)).json()["manifest"]["nodes"][anchor] == 1
    stale = await client.patch(url, json={"revision": 1, "title": "New title"})
    assert stale.status_code == 409
    edit = await client.patch(url, json={"revision": 7, "title": "New title"})
    assert edit.status_code == 200 and edit.json()["revision"] == 8
    retry = await client.post(endpoint, json={**body, "accept_changes": True})
    assert (
        retry.status_code == 409
        and retry.json()["error"]["code"] == "assist.anchor_changed"
    )
    async with ai.meter.read() as session:
        store = await OutlineStore.for_project(session, owner, project_id)
        assert (await store.get(UUID(anchor))).same_as_revision is None


async def test_undo_later_anchor_fix_makes_creator_fully_reversible(
    client: AsyncClient, configured: Configured
) -> None:
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Anchor", state="rough")
    initial = await outline_snapshot(client, project_id)
    earlier = await adopt_at(client, configured, anchor)
    created_id = earlier["nodes"][0]["id"]
    later = await adopt_at(client, configured, created_id, fix=True)
    assert (await undo(client, detail_url(project_id, later)))["anchor"] == "restored"
    restored = await client.get(f"{outline_url(project_id)}/{created_id}")
    assert restored.json()["revision"] == 3
    earlier_undo = await undo(client, detail_url(project_id, earlier))
    assert earlier_undo["complete"] and earlier_undo["removed_node_ids"] == [created_id]
    assert await outline_snapshot(client, project_id) == initial


async def test_unversioned_shared_report_can_pass_its_anchor_state_forward(
    client: AsyncClient, configured: Configured
) -> None:
    owner, project_id, _, ai = configured
    anchor = await make_node(client, project_id, "Shared", state="open")
    earlier = await adopt_at(client, configured, anchor, fix=True)
    later = await adopt_at(client, configured, anchor, fix=True)
    target = detail_url(project_id, earlier)
    report = await undo(client, target)
    assert report["anchor"] == "shared"
    assert "schema_version" not in report
    async with project_writer(ai.meter.write, owner, project_id) as (session, _):
        repo = project_adoptions(session, owner, project_id)
        await repo.update(UUID(earlier["adoption"]["id"]), undo_report=report)
    assert (await client.get(target)).json()["report"] == report
    assert (await undo(client, detail_url(project_id, later)))["anchor"] == "restored"


async def test_unplaced_order_tie_prioritizes_the_returning_piece(
    client: AsyncClient, configured: Configured
) -> None:
    owner, project_id, _, ai = configured
    first = await make_node(client, project_id, "First", unplaced=True)
    returning = await make_node(client, project_id, "Returning", unplaced=True)
    moves = [piece(returning)]
    path, run = await run_arrange(client, configured, [ordering(moves)])
    adopted = await post_adoption(client, item_path(path, run["items"][0]), moves=moves)
    new = await make_node(client, project_id, "New piece", unplaced=True)
    assert (await undo(client, detail_url(project_id, adopted)))["complete"]
    tree = (await client.get(outline_url(project_id))).json()
    assert [node["id"] for node in tree["unplaced"]] == [first, returning, new]
    async with ai.meter.read() as session:
        store = await OutlineStore.for_project(session, owner, project_id)
        rows = [await store.get(UUID(node_id)) for node_id in (first, returning, new)]
        assert len({row.unplaced_order for row in rows}) == len(rows)
        assert [row.revision for row in rows] == [1, 3, 1]
        assert [row.effective_revision for row in rows] == [1, 1, 1]
