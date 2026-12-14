import asyncio
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.db.models import AssistAdoption
from app.services.assist.adoption_records import project_adoptions
from app.services.outline import OutlineStore
from app.services.projects import project_writer
from tests.async_wait import wait_with_active_timeout
from tests.isolation.test_adoption import item_path, make_node, outline_url, proposal
from tests.isolation.test_adoption_records import Configured, outline_snapshot, records
from tests.isolation.test_arrange import gap, ordering, piece, run_arrange
from tests.isolation.test_assist import ADOPTIONS, project
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_enrich_cast import GAP, figure
from tests.isolation.test_enrich_cast import run_tool as run_figure
from tests.isolation.test_outline_assist_tools import options, run_tool


def detail_url(project_id, result):
    return f"{ADOPTIONS.format(project_id=project_id)}/{result['adoption']['id']}"


async def post_adoption(client, endpoint, **body):
    reply = await client.post(endpoint, json=body)
    assert reply.status_code == 201, reply.text
    return reply.json()


async def adopt_at(client, configured, anchor, nodes=None, *, fix=False):
    path, items = await proposal(client, configured, {"node_id": anchor})
    return await post_adoption(
        client,
        item_path(path, items[1]),
        nodes=nodes or [{"title": "Proposed beat"}],
        fix_anchor=fix,
    )


async def undo(client, url, *, keep=False):
    preview = (await client.get(url)).json()["preview"]
    reply = await client.post(f"{url}/undo", json={"keep_edited": keep})
    assert reply.status_code == 200, reply.text
    report = reply.json()
    assert outcomes(preview) == outcomes(report)
    return report


def outcomes(payload):
    return {
        key: payload[key]
        for key in (
            "anchor",
            "gap",
            "gap_destination",
            "unplaced_elsewhere_node_ids",
            "complete",
        )
    }


async def assert_refused(client, url, *kept):
    detail = (await client.get(url)).json()
    assert not detail["preview"]["complete"]
    assert [
        {
            key: value
            for key, value in entry.items()
            if key != "status" and value is not None
        }
        for entry in detail["preview"]["effects"]
        if entry["status"] == "changed"
    ] == list(kept)
    reply = await client.post(f"{url}/undo")
    assert reply.status_code == 409, reply.text
    assert reply.json()["error"]["code"] == "assist.adoption_edited"
    assert reply.json()["error"]["params"]["kept"] == list(kept)
    assert outcomes(reply.json()["error"]["params"]) == outcomes(detail["preview"])
    assert (await client.get(url)).json() == detail
    return detail["preview"]


@pytest.mark.parametrize("change", ["edited", "moved", "has_children"])
async def test_changed_created_nodes_and_ancestors_stay(client, configured, change):
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Original", state="open")
    adopted = await adopt_at(
        client,
        configured,
        anchor,
        [
            {"title": "Parent", "children": [{"title": "Nested"}]},
            {"title": "Removable"},
        ],
        fix=True,
    )
    parent, sibling = adopted["nodes"]
    nested = parent["children"][0]["id"]
    url = outline_url(project_id)
    if change == "edited":
        reply = await client.patch(
            f"{url}/{nested}", json={"body": "Invented later text", "revision": 1}
        )
        assert reply.status_code == 200
    elif change == "moved":
        reply = await client.post(
            f"{url}/{nested}/move", json={"parent_id": anchor, "revision": 1}
        )
        assert reply.status_code == 200
    else:
        await make_node(client, project_id, "New child", parent_id=nested)
    before = (await client.get(url, params={"bodies": True})).json()
    target = detail_url(project_id, adopted)
    expected = [{"id": nested, "kind": "node", "reason": change}]
    if change != "moved":
        expected.insert(
            0, {"id": parent["id"], "kind": "node", "reason": "has_children"}
        )
    await assert_refused(client, target, *expected)
    assert (await client.get(url, params={"bodies": True})).json() == before
    report = await undo(client, target, keep=True)
    assert report["anchor"] == "kept"
    assert sibling["id"] in report["removed_node_ids"]
    assert nested not in report["removed_node_ids"]
    assert (await client.get(f"{url}/{anchor}")).json()["state"] == "fixed"
    assert (await client.get(f"{url}/{nested}")).status_code == 200


@pytest.mark.parametrize(
    "change",
    [None, "node_edit", "card_edit", "other_node", "other_card", "replaced_node"],
)
async def test_card_use_after_undo(client, configured, change):
    _, project_id, _, _ = configured
    left = await make_node(client, project_id, "Left")
    right = await make_node(client, project_id, "Right")
    path, run = await run_figure(
        client,
        configured,
        [GAP, figure("First"), figure("Second"), figure("Third")],
        {"after_id": left, "before_id": right},
    )
    item = run["items"][1]
    adopted = await post_adoption(
        client,
        item_path(path, item),
        cards=item["content"]["cards"],
        nodes=[
            {"title": "Uses card", "state": "open", "entity_ids": ["new:0"]},
            {"title": "Also uses card", "entity_ids": ["new:0"]},
        ],
    )
    first, second = [node["id"] for node in adopted["nodes"]]
    [card] = adopted["entity_ids"]
    entities = f"/api/projects/{project_id}/entities"
    outline = outline_url(project_id)
    expected = []
    later = None
    if change == "node_edit":
        assert (
            await client.patch(
                f"{outline}/{first}",
                json={"body": "Invented later text", "revision": 1},
            )
        ).status_code == 200
        expected.append({"id": first, "kind": "node", "reason": "edited"})
    elif change == "card_edit":
        assert (
            await client.patch(
                f"{entities}/{card}", json={"name": "Revised card", "revision": 1}
            )
        ).status_code == 200
    elif change == "other_node":
        await make_node(client, project_id, "Independent reference", entity_ids=[card])
    elif change == "other_card":
        reply = await client.post(
            entities,
            json={
                "kind": "item",
                "name": "Lantern",
                "data": {"initial_holder_id": card},
            },
        )
        assert reply.status_code == 201, reply.text
    elif change == "replaced_node":
        later = await adopt_at(client, configured, first)
        expected.append(
            {
                "id": first,
                "kind": "node",
                "reason": "replaced",
                "replacing_adoption_id": later["adoption"]["id"],
            }
        )
    target = detail_url(project_id, adopted)
    if change:
        expected.append(
            {
                "id": card,
                "kind": "card",
                "reason": "edited" if change == "card_edit" else "referenced",
            }
        )
        await assert_refused(client, target, *expected)
    report = await undo(client, target, keep=bool(change))
    assert (await client.get(f"{entities}/{card}")).status_code == (
        200 if change else 404
    )
    assert (await client.get(f"{outline}/{second}")).status_code == 404
    assert report["complete"] is (change is None)
    if later:
        await undo(client, detail_url(project_id, later))
        assert [
            entry["id"]
            for entry in (await client.get(f"{outline}/{first}")).json()["entities"]
        ] == [card]


@pytest.mark.parametrize("earlier_first", [True, False])
@pytest.mark.parametrize("keep_first", [True, False])
async def test_shared_anchor_both_orders(client, configured, earlier_first, keep_first):
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Shared", state="open")
    original = await outline_snapshot(client, project_id)
    first = await adopt_at(client, configured, anchor, fix=True)
    second = await adopt_at(client, configured, anchor, fix=True)
    ordered = [first, second] if earlier_first else [second, first]
    first_url, second_url = [detail_url(project_id, result) for result in ordered]
    anchor_url = f"{outline_url(project_id)}/{anchor}"
    collection = ADOPTIONS.format(project_id=project_id)
    assert [
        entry["anchor_fixed"] for entry in (await client.get(collection)).json()
    ] == [0, 1]
    assert [
        (await client.get(url)).json()["anchor_fixed"]
        for url in (first_url, second_url)
    ] == ([1, 0] if earlier_first else [0, 1])
    if keep_first:
        kept = ordered[0]["nodes"][0]["id"]
        assert (
            await client.patch(
                f"{outline_url(project_id)}/{kept}",
                json={"title": "Kept", "revision": 1},
            )
        ).status_code == 200
        await assert_refused(
            client, first_url, {"id": kept, "kind": "node", "reason": "edited"}
        )
    assert (await undo(client, first_url, keep=keep_first))["anchor"] == (
        "kept" if keep_first else "shared"
    )
    assert (await client.get(anchor_url)).json()["state"] == "fixed"
    assert (await undo(client, second_url))["anchor"] == (
        "kept" if keep_first else "restored"
    )
    assert (await client.get(anchor_url)).json()["state"] == (
        "fixed" if keep_first else "open"
    )
    if not keep_first:
        assert await outline_snapshot(client, project_id) == original


async def test_edited_anchor_is_never_reset(client, configured):
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Anchor", state="open")
    adopted = await adopt_at(client, configured, anchor, fix=True)
    anchor_url = f"{outline_url(project_id)}/{anchor}"
    reply = await client.patch(
        anchor_url, json={"title": "Revised original", "revision": 2}
    )
    assert reply.status_code == 200
    target = detail_url(project_id, adopted)
    await assert_refused(
        client, target, {"id": anchor, "kind": "anchor", "reason": "edited"}
    )
    assert (await undo(client, target, keep=True))["anchor"] == "kept"
    assert (await client.get(anchor_url)).json() == reply.json()


@pytest.mark.parametrize("reopen", [True, False])
async def test_preview_shows_shared_anchor_after_an_author_edit(
    client, configured, reopen
):
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Anchor", state="open")
    await adopt_at(client, configured, anchor, fix=True)
    anchor_url = f"{outline_url(project_id)}/{anchor}"
    edit = {"state": "open"} if reopen else {"title": "Revised original"}
    assert (
        await client.patch(anchor_url, json={**edit, "revision": 2})
    ).status_code == 200
    later = await adopt_at(client, configured, anchor, fix=True)
    target = detail_url(project_id, later)
    preview = (await client.get(target)).json()["preview"]
    assert preview["anchor"] == "shared" and preview["complete"]
    assert all(entry["status"] == "untouched" for entry in preview["effects"])
    assert (await undo(client, target))["anchor"] == "shared"
    assert (await client.get(anchor_url)).json()["state"] == "fixed"


async def test_conflict_announces_that_keeping_a_node_keeps_the_gap_deleted(
    client,
    configured,
):
    _, project_id, _, _ = configured
    original = await make_node(client, project_id, "Original gap", state="open")
    adopted = await adopt_at(
        client,
        configured,
        original,
        [
            {"title": "First replacement"},
            {"title": "Second replacement"},
        ],
    )
    kept, removed = [node["id"] for node in adopted["nodes"]]
    outline = outline_url(project_id)
    edit = await client.patch(
        f"{outline}/{kept}", json={"title": "Kept", "revision": 1}
    )
    assert edit.status_code == 200
    target = detail_url(project_id, adopted)
    preview = await assert_refused(
        client, target, {"id": kept, "kind": "node", "reason": "edited"}
    )
    assert preview["gap"] == "kept" and preview["gap_destination"] is None
    report = await undo(client, target, keep=True)
    assert report["removed_node_ids"] == [removed]
    assert (await client.get(f"{outline}/{original}")).status_code == 404


@pytest.mark.parametrize("change", ["moved", "has_children"])
async def test_changed_piece_stays_placed(client, configured, change):
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Anchor")
    kept = await make_node(client, project_id, "Loose", unplaced=True)
    clean = await make_node(client, project_id, "Other loose", unplaced=True)
    moves = [piece(kept), piece(clean, kept)]
    path, run = await run_arrange(client, configured, [ordering(moves)])
    adopted = await post_adoption(client, item_path(path, run["items"][0]), moves=moves)
    outline = outline_url(project_id)
    if change == "moved":
        assert (
            await client.post(
                f"{outline}/{kept}/move", json={"parent_id": anchor, "revision": 2}
            )
        ).status_code == 200
    else:
        await make_node(client, project_id, "Dependent", parent_id=kept)
    before = (await client.get(f"{outline}/{kept}")).json()
    target = detail_url(project_id, adopted)
    await assert_refused(
        client, target, {"id": kept, "kind": "piece", "reason": change}
    )
    result = await undo(client, target, keep=True)
    assert result["unplaced_node_ids"] == [clean]
    assert (await client.get(f"{outline}/{kept}")).json() == before


@pytest.mark.parametrize(
    "placement",
    ["first", "last", "only", "parent_gone", "depth_limit", "unplaced", "between"],
)
async def test_replaced_gap_restores_same_row(client, configured, placement):
    _, project_id, _, _ = configured
    outline = outline_url(project_id)
    parent = None
    if placement in ("parent_gone", "depth_limit", "unplaced", "between"):
        parent = await make_node(client, project_id, "Parent")
    if placement in ("last", "between"):
        await make_node(client, project_id, "Left", parent_id=parent)
    original = await make_node(
        client, project_id, "Original gap", parent_id=parent, state="open"
    )
    if placement in ("first", "between"):
        await make_node(client, project_id, "Right", parent_id=parent)
    before = await outline_snapshot(client, project_id)
    adopted = await adopt_at(client, configured, original)
    target = detail_url(project_id, adopted)
    if placement == "parent_gone":
        assert (
            await client.delete(f"{outline}/{parent}", params={"revision": 1})
        ).status_code == 204
    elif placement == "depth_limit":
        created = adopted["nodes"][0]["id"]
        assert (
            await client.delete(f"{outline}/{created}", params={"revision": 1})
        ).status_code == 204
        ancestor = None
        for title in ("Top", "Next", "Third"):
            ancestor = await make_node(client, project_id, title, parent_id=ancestor)
        assert (
            await client.post(
                f"{outline}/{parent}/move", json={"parent_id": ancestor, "revision": 1}
            )
        ).status_code == 200
    elif placement == "unplaced":
        created = adopted["nodes"][0]["id"]
        assert (
            await client.delete(f"{outline}/{created}", params={"revision": 1})
        ).status_code == 204
        assert (
            await client.post(
                f"{outline}/{parent}/move", json={"unplace": True, "revision": 1}
            )
        ).status_code == 200
    status = {
        "parent_gone": "gone",
        "depth_limit": "depth_limit",
        "unplaced": "unplaced",
        "between": "present",
    }.get(placement, "root")
    detail = (await client.get(target)).json()
    assert detail["effects"]["names"][original] == "Original gap"
    assert (
        detail["effects"]["names"][adopted["nodes"][0]["id"]]
        == (adopted["nodes"][0]["title"])
    )
    assert (
        detail["effects"]["gap_replaced"]["parent_status"]
        == detail["preview"]["gap_parent"]
        == status
    )
    assert detail["effects"]["gap_replaced"]["parent_id"] == parent
    report = await undo(client, target)
    restored = (await client.get(f"{outline}/{original}")).json()
    assert restored["id"] == original and restored["state"] == "open"
    if status in ("root", "present"):
        assert report["gap"] == "restored" and report["complete"]
        assert restored["revision"] == 1
        assert await outline_snapshot(client, project_id) == before
    else:
        assert report["gap"] == "restored_elsewhere" and not report["complete"]
        assert report["gap_destination"] == {
            "unplaced": True,
            "parent_id": None,
            "after_id": None,
            "before_id": None,
        }
        assert (
            restored["revision"] == 2
            and restored["position"] is None
            and restored["parent_id"] is None
        )


@pytest.mark.parametrize("both_gone", [False, True])
async def test_gap_falls_back_to_next_sibling_then_old_position(
    client, configured, both_gone
):
    _, project_id, _, _ = configured
    outline = outline_url(project_id)
    left = await make_node(client, project_id, "Left")
    original = await make_node(client, project_id, "Original gap", state="open")
    right = await make_node(client, project_id, "Right")
    adopted = await adopt_at(client, configured, original)
    new = await make_node(client, project_id, "New sibling")
    gone = [left, right] if both_gone else [left]
    for node_id in gone:
        response = await client.delete(f"{outline}/{node_id}", params={"revision": 1})
        assert response.status_code == 204
    target = detail_url(project_id, adopted)
    detail = (await client.get(target)).json()["effects"]["gap_replaced"]
    assert detail["previous_sibling_id"] == left
    assert detail["previous_sibling_status"] == "gone"
    report = await undo(client, target)
    nodes = (await client.get(outline)).json()["tree"]
    assert [node["id"] for node in nodes] == (
        [original, new] if both_gone else [original, right, new]
    )
    assert report["gap"] == ("restored_elsewhere" if both_gone else "restored")
    assert report["gap_destination"] == {
        "unplaced": False,
        "parent_id": None,
        "after_id": None,
        "before_id": new if both_gone else right,
    }
    restored = next(node for node in nodes if node["id"] == original)
    assert restored["revision"] == (2 if both_gone else 1)


@pytest.mark.parametrize("earlier_first", [True, False])
@pytest.mark.parametrize("stack", ["children", "replace", "arrange_bridge"])
async def test_stacked_adoptions_both_orders(client, configured, earlier_first, stack):
    _, project_id, _, _ = configured
    left = await make_node(client, project_id, "Left")
    outline = outline_url(project_id)
    loose = None
    if stack == "arrange_bridge":
        loose = await make_node(client, project_id, "Loose", unplaced=True)
    elif stack == "replace":
        original = await make_node(client, project_id, "Original", state="open")
    right = await make_node(client, project_id, "Right")
    before = await outline_snapshot(client, project_id)
    if stack == "arrange_bridge":
        moves = [piece(loose, right), gap(left)]
        path, run = await run_arrange(client, configured, [ordering(moves)])
        first = await post_adoption(
            client, item_path(path, run["items"][0]), moves=moves
        )
        shared = first["nodes"][1]["id"]
    elif stack == "replace":
        first = await adopt_at(
            client,
            configured,
            original,
            [
                {"title": "First replacement"},
                {"title": "Second gap", "state": "open"},
            ],
        )
        shared = first["nodes"][1]["id"]
    else:
        first = await adopt_at(client, configured, left)
        shared = first["nodes"][0]["id"]
    after_first = await outline_snapshot(client, project_id)
    if stack == "arrange_bridge":
        path, run = await run_tool(
            client,
            configured,
            "bridge",
            {"after_id": left, "before_id": right},
            options("bridge"),
        )
        second = await post_adoption(
            client, item_path(path, run["items"][0]), nodes=[{"title": "Bridge beat"}]
        )
    else:
        second = await adopt_at(client, configured, shared)
    first_url, second_url = [
        detail_url(project_id, result) for result in (first, second)
    ]
    if not earlier_first:
        assert (await undo(client, second_url))["complete"]
        assert await outline_snapshot(client, project_id) == after_first
        assert (await undo(client, first_url))["complete"]
        assert await outline_snapshot(client, project_id) == before
    else:
        expected = {"id": shared, "kind": "node", "reason": "has_children"}
        if stack != "children":
            expected.update(
                reason="replaced", replacing_adoption_id=second["adoption"]["id"]
            )
        await assert_refused(client, first_url, expected)
        partial = await undo(client, first_url, keep=True)
        assert not partial["complete"]
        assert partial["gap"] == ("kept" if stack == "replace" else None)
        await undo(client, second_url)
        after_both = await outline_snapshot(client, project_id)
        if stack == "children":
            assert after_both == after_first
        else:
            roots = after_both["tree"]
            assert [node["id"] for node in roots] == [left, shared, right]
            assert roots[0] == before["tree"][0] and roots[-1] == before["tree"][-1]
            assert roots[1]["state"] == "open" and roots[1]["children"] == []
            assert after_both["unplaced"] == before["unplaced"]
            assert (await client.get(f"{outline}/{shared}")).status_code == 200


async def test_replaced_node_stays_replaced_after_partial_undo(client, configured):
    _, project_id, _, _ = configured
    original = await make_node(client, project_id, "Original", state="open")
    first = await adopt_at(
        client, configured, original, [{"title": "Gap", "state": "open"}]
    )
    shared = first["nodes"][0]["id"]
    second = await adopt_at(client, configured, shared)
    created = second["nodes"][0]["id"]
    assert (
        await client.patch(
            f"{outline_url(project_id)}/{created}",
            json={"title": "Kept", "revision": 1},
        )
    ).status_code == 200
    assert (await undo(client, detail_url(project_id, second), keep=True))[
        "gap"
    ] == "kept"
    await assert_refused(
        client,
        detail_url(project_id, first),
        {
            "id": shared,
            "kind": "node",
            "reason": "replaced",
            "replacing_adoption_id": second["adoption"]["id"],
        },
    )


async def test_gone_nodes_and_anchor_close_record(client, configured):
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Gone anchor")
    adopted = await adopt_at(client, configured, anchor, fix=True)
    assert (
        await client.delete(
            f"{outline_url(project_id)}/{anchor}", params={"revision": 2}
        )
    ).status_code == 204
    target = detail_url(project_id, adopted)
    before = (await client.get(target)).json()
    assert {entry["id"]: entry["status"] for entry in before["preview"]["effects"]} == {
        anchor: "gone",
        adopted["nodes"][0]["id"]: "gone",
    }
    report = await undo(client, target)
    assert report["complete"] and report["anchor"] == "gone"
    assert report["removed_node_ids"] == [] and report["kept"] == []


async def test_undo_is_atomic_on_failure_and_concurrent_retries(
    client: AsyncClient,
    configured: Configured,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level("DEBUG")
    _, project_id, _, _ = configured
    original = await make_node(client, project_id, "Original", state="open")
    adopted = await adopt_at(
        client, configured, original, [{"title": "Invented private beat"}]
    )
    target = detail_url(project_id, adopted)
    before = (await client.get(outline_url(project_id))).json()
    detail = (await client.get(target)).json()
    [record] = await records(configured)

    async def fail_restore(*args, **kwargs):
        raise AppError("internal_error", 500)

    with monkeypatch.context() as patch:
        patch.setattr(OutlineStore, "restore_gap", fail_restore)
        failed = await client.post(f"{target}/undo")
    assert failed.status_code == 500
    assert (await client.get(outline_url(project_id))).json() == before
    assert (await client.get(target)).json() == detail
    [after_failure] = await records(configured)
    assert after_failure.updated_at == record.updated_at
    assert after_failure.undo_report is None
    replies = await asyncio.gather(*(client.post(f"{target}/undo") for _ in range(2)))
    success, conflict = sorted(replies, key=lambda response: response.status_code)
    assert success.status_code == 200 and success.json()["gap"] == "restored"
    assert (
        conflict.status_code == 409
        and conflict.json()["error"]["code"] == "assist.already_undone"
    )
    [after_success] = await records(configured)
    assert after_success.updated_at == after_success.undone_at
    assert after_success.undo_report == {"schema_version": 2, **success.json()}
    assert "Invented private beat" not in caplog.text
    assert "Invented private beat" in detail["effects"]["names"].values()
    for payload in (failed.json(), success.json(), conflict.json()):
        assert "Invented private beat" not in repr(payload)


async def test_adoption_fk_rejects_item_from_another_project_of_same_owner(
    client,
    configured,
):
    owner, project_id, _, ai = configured
    anchor = await make_node(client, project_id, "Anchor")
    path, items = await proposal(client, configured, {"node_id": anchor})
    assert path
    other_project = await project(client)
    with pytest.raises(IntegrityError):
        async with ai.meter.write.begin() as session:
            repo = project_adoptions(session, owner, other_project)
            assert repo.model is AssistAdoption
            await repo.create(
                project_id=other_project,
                item_id=UUID(items[1]["id"]),
                tool="free_question",
                effects={"schema_version": 1},
            )


async def test_undo_reads_version_one_records(client, configured):
    owner, project_id, _, ai = configured
    anchor = await make_node(client, project_id, "Original gap", state="open")
    before = await outline_snapshot(client, project_id)
    adopted = await adopt_at(client, configured, anchor)
    async with project_writer(ai.meter.write, owner, project_id) as (session, _):
        repo = project_adoptions(session, owner, project_id)
        record = await repo.get(UUID(adopted["adoption"]["id"]))
        effects = {
            **record.effects,
            "schema_version": 1,
            "nodes_created": [
                {"id": node["id"], "revision": node["revision"]}
                for node in adopted["nodes"]
            ],
        }
        await repo.update(record.id, effects=effects)
    assert (await undo(client, detail_url(project_id, adopted)))["complete"]
    assert await outline_snapshot(client, project_id) == before


async def test_readoption_waits_for_undo_of_same_item(client, configured, monkeypatch):
    _, project_id, _, _ = configured
    anchor = await make_node(client, project_id, "Original gap", state="open")
    path, items = await proposal(client, configured, {"node_id": anchor})
    endpoint = item_path(path, items[1])
    body = {"nodes": [{"title": "Proposed beat"}]}
    adopted = await post_adoption(client, endpoint, **body)
    target = detail_url(project_id, adopted)
    restoring = asyncio.Event()
    continue_undo = asyncio.Event()
    restore = OutlineStore.restore_gap

    async def paused_restore(self, *args, **kwargs):
        restoring.set()
        await continue_undo.wait()
        await restore(self, *args, **kwargs)

    monkeypatch.setattr(OutlineStore, "restore_gap", paused_restore)
    async with asyncio.TaskGroup() as group:
        undo_call = group.create_task(client.post(f"{target}/undo"))
        await wait_with_active_timeout(restoring.wait(), 10)
        adopt_call = group.create_task(client.post(endpoint, json=body))
        await asyncio.sleep(0)
        continue_undo.set()
    finished_undo = undo_call.result()
    readopted = adopt_call.result()
    assert finished_undo.status_code == 200, finished_undo.text
    assert readopted.status_code == 201, readopted.text
    first, second = await records(configured)
    assert first.undone_at is not None and second.undone_at is None
    assert first.item_id == second.item_id
