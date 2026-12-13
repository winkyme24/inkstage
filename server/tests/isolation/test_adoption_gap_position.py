from random import Random
from uuid import UUID

import pytest

from app.services.assist.adoption_records import project_adoptions
from app.services.projects import project_writer
from tests.isolation.test_adoption import item_path, make_node
from tests.isolation.test_adoption_gap_neighbours import Gaps
from tests.isolation.test_adoption_gap_neighbours import gaps as gaps
from tests.isolation.test_adoption_undo import detail_url, post_adoption, undo
from tests.isolation.test_arrange import ordering, piece, run_arrange
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_outline_assist_tools import options, run_tool


async def bridge(gaps: Gaps, title: str, *, after: str, before: str) -> str:
    anchor = {
        "parent_id": gaps.parent,
        "after_id": gaps.nodes[after],
        "before_id": gaps.nodes[before],
    }
    path, run = await run_tool(
        gaps.client, gaps.configured, "bridge", anchor, options("bridge")
    )
    result = await post_adoption(
        gaps.client, item_path(path, run["items"][0]), nodes=[{"title": title}]
    )
    gaps.nodes[title] = result["nodes"][0]["id"]
    return detail_url(gaps.project_id, result)


async def use_version_one_effects(gaps: Gaps, adoption: str) -> None:
    owner, project_id, _, ai = gaps.configured
    async with project_writer(ai.meter.write, owner, project_id) as (session, _):
        repo = project_adoptions(session, owner, project_id)
        row = await repo.get(UUID(adoption.rsplit("/", 1)[1]))
        effects = row.effects.copy()
        effects["schema_version"] = 1
        effects["nodes_created"] = [
            {"id": node["id"], "revision": node["revision"]}
            for node in effects["nodes_created"]
        ]
        await repo.update(row.id, effects=effects)


@pytest.mark.parametrize("version_one", [False, True])
async def test_gap_returns_before_right_sibling_after_bridge_undo(
    gaps: Gaps, version_one: bool
) -> None:
    await gaps.add("G", "R", "S")
    bridge_url = await bridge(gaps, "Middle", after="G", before="R")
    await gaps.replace("G", "Replacement")
    if version_one:
        await use_version_one_effects(gaps, gaps.adoptions["G"])
    assert (await undo(gaps.client, bridge_url))["complete"]
    await gaps.undo("G", before="R", elsewhere=True)
    await gaps.expect("G", "R", "S")


async def test_gap_returns_after_both_neighbouring_bridges_are_undone(
    gaps: Gaps,
) -> None:
    await gaps.add("L", "G", "R")
    earlier = await bridge(gaps, "Earlier", after="L", before="G")
    later = await bridge(gaps, "Later", after="G", before="R")
    await gaps.replace("G", "Replacement")
    await undo(gaps.client, earlier)
    await undo(gaps.client, later)
    await gaps.undo("G", before="R", elsewhere=True)
    await gaps.expect("L", "G", "R")


async def test_gap_returns_after_arranged_neighbour_is_unplaced(gaps: Gaps) -> None:
    await gaps.add("G", "R")
    loose = await make_node(gaps.client, gaps.project_id, "Loose", unplaced=True)
    moves = [piece(loose, gaps.nodes["G"], parent_id=gaps.parent)]
    path, run = await run_arrange(gaps.client, gaps.configured, [ordering(moves)])
    arrange = await post_adoption(
        gaps.client, item_path(path, run["items"][0]), moves=moves
    )
    await gaps.replace("G", "Replacement")
    assert (await undo(gaps.client, detail_url(gaps.project_id, arrange)))[
        "unplaced_node_ids"
    ] == [loose]
    await gaps.undo("G", before="R", elsewhere=True)
    await gaps.expect("G", "R")


async def test_gap_returns_last_if_no_sibling_has_a_greater_position(
    gaps: Gaps,
) -> None:
    await gaps.add("L", "G")
    bridge_url = await bridge(gaps, "Middle", after="L", before="G")
    await gaps.replace("G", "Replacement")
    await undo(gaps.client, bridge_url)
    await gaps.undo("G", after="L", elsewhere=True)
    await gaps.expect("L", "G")


async def test_moved_direct_neighbour_wins_over_old_position(gaps: Gaps) -> None:
    await gaps.add("L", "G", "R", "S")
    bridge_url = await bridge(gaps, "Middle", after="L", before="G")
    await gaps.replace("G", "Replacement")
    await gaps.move("R", parent=gaps.parent, after="S")
    await undo(gaps.client, bridge_url)
    await gaps.undo("G", before="R")
    await gaps.expect("L", "S", "G", "R")


async def test_stand_in_wins_over_old_position(gaps: Gaps) -> None:
    await gaps.add("G1", "G2", "R")
    await gaps.replace("G1", "N1")
    await gaps.replace("G2", "N2")
    n2 = gaps.nodes["N2"]
    moved = await gaps.client.post(
        f"{gaps.outline}/{gaps.nodes['R']}/move",
        json={"revision": 1, "parent_id": gaps.parent, "before_id": n2},
    )
    assert moved.status_code == 200
    gaps.nodes["T"] = await make_node(
        gaps.client, gaps.project_id, "T", parent_id=gaps.parent, before_id=n2
    )
    await gaps.undo("G1", before="N2")
    await gaps.expect("R", "T", "G1", "N2")


async def test_sole_child_remains_exact_when_neighbour_is_gone(gaps: Gaps) -> None:
    await gaps.add("G", "R")
    bridge_url = await bridge(gaps, "Middle", after="G", before="R")
    await gaps.replace("G", "Replacement")
    await undo(gaps.client, bridge_url)
    await gaps.remove("R")
    await gaps.undo("G")
    await gaps.expect("G")


async def test_gap_destination_explains_the_guess_after_sibling_renumbering(
    gaps: Gaps,
) -> None:
    await gaps.add("G", "R")
    bridge_url = await bridge(gaps, "Middle", after="G", before="R")
    await gaps.replace("G", "Replacement")
    await undo(gaps.client, bridge_url)
    right = gaps.nodes["R"]
    right_url = f"{gaps.outline}/{right}"
    old_position = (await gaps.client.get(right_url)).json()["position"]
    for index in range(25):
        await make_node(
            gaps.client,
            gaps.project_id,
            f"Inserted {index}",
            parent_id=gaps.parent,
            before_id=right,
        )
    assert (await gaps.client.get(right_url)).json()["position"] != old_position
    report = await undo(gaps.client, gaps.adoptions["G"])
    assert report["gap"] == "restored_elsewhere" and not report["complete"]
    destination = report["gap_destination"]
    assert destination["parent_id"] == gaps.parent
    siblings = await gaps.siblings()
    gap_index = next(
        i for i, node in enumerate(siblings) if node["id"] == gaps.nodes["G"]
    )
    assert siblings[gap_index]["revision"] == 2
    if destination["before_id"]:
        assert siblings[gap_index + 1]["id"] == destination["before_id"]
    else:
        assert siblings[gap_index - 1]["id"] == destination["after_id"]


async def test_gap_returns_after_sibling_with_equal_old_position(gaps: Gaps) -> None:
    await gaps.add("L", "G")
    original = await gaps.client.get(f"{gaps.outline}/{gaps.nodes['G']}")
    bridge_url = await bridge(gaps, "Middle", after="L", before="G")
    await gaps.replace("G", "Replacement")
    await undo(gaps.client, bridge_url)
    await gaps.remove("Replacement")
    await gaps.add("T", "R")
    equal = await gaps.client.get(f"{gaps.outline}/{gaps.nodes['T']}")
    assert equal.json()["position"] == original.json()["position"]
    await gaps.undo("G", before="R", elsewhere=True)
    await gaps.expect("L", "T", "G", "R")


async def test_old_position_uses_the_siblings_present_order(gaps: Gaps) -> None:
    await gaps.add("G", "R", "S")
    bridge_url = await bridge(gaps, "Middle", after="G", before="R")
    await gaps.replace("G", "Replacement")
    await undo(gaps.client, bridge_url)
    await gaps.move("R", parent=gaps.parent, after="S")
    await gaps.undo("G", before="S", elsewhere=True)
    await gaps.expect("G", "S", "R")


@pytest.mark.parametrize("seed", range(4))
async def test_seeded_bridge_and_gap_undo_orders_restore_original_order(
    gaps: Gaps, seed: int
) -> None:
    await gaps.add("G1", "R", "G2", "S", "G3", "T")
    rng = Random(seed)
    pairs = [("G1", "R"), ("G2", "S"), ("G3", "T")]
    rng.shuffle(pairs)
    pending = []
    by_gap_id = {}
    for gap, neighbour in pairs:
        pending.append(
            (await bridge(gaps, f"Bridge {gap}", after=gap, before=neighbour), None)
        )
        await gaps.replace(gap, f"Replacement {gap}")
        pending.append((gaps.adoptions[gap], gap))
        by_gap_id[gaps.nodes[gap]] = 1
    rng.shuffle(pending)
    for url, gap in pending:
        report = await undo(gaps.client, url)
        if gap and report["gap"] == "restored_elsewhere":
            by_gap_id[gaps.nodes[gap]] = 2
    await gaps.expect("G1", "R", "G2", "S", "G3", "T")
    assert all(
        node["revision"] == by_gap_id.get(node["id"], 1)
        for node in await gaps.siblings()
    )
