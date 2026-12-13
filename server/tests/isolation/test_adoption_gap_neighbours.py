from datetime import timedelta
from itertools import permutations
from random import Random
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

from app.services.assist.adoption_records import project_adoptions
from app.services.projects import project_writer
from tests.isolation.test_adoption import make_node, outline_url
from tests.isolation.test_adoption_records import Configured
from tests.isolation.test_adoption_undo import adopt_at, detail_url, undo
from tests.isolation.test_assist import configured as configured


class Gaps:
    def __init__(
        self, client: AsyncClient, configured: Configured, parent: str | None
    ) -> None:
        self.client = client
        self.configured = configured
        self.project_id = configured[1]
        self.parent = parent
        self.nodes: dict[str, str] = {}
        self.adoptions: dict[str, str] = {}
        self.outline = outline_url(self.project_id)

    async def add(self, *labels: str) -> None:
        for label in labels:
            self.nodes[label] = await make_node(
                self.client,
                self.project_id,
                label,
                parent_id=self.parent,
                state="open" if label.startswith("G") else "rough",
            )

    async def replace(self, label: str, *new: str, open_node: bool = False) -> None:
        result = await adopt_at(
            self.client,
            self.configured,
            self.nodes[label],
            [
                {"title": name, "state": "open" if open_node else "rough"}
                for name in new
            ],
        )
        self.adoptions[label] = detail_url(self.project_id, result)
        self.nodes.update(
            zip(new, (node["id"] for node in result["nodes"]), strict=True)
        )

    async def undo(
        self,
        label: str,
        *,
        after: str | None = None,
        before: str | None = None,
        elsewhere: bool = False,
        keep: bool = False,
    ) -> None:
        report = await undo(self.client, self.adoptions[label], keep=keep)
        if keep:
            assert report["gap"] == "kept"
            return
        assert report["gap"] == ("restored_elsewhere" if elsewhere else "restored")
        assert report["complete"] == (not elsewhere)
        expected = {
            "unplaced": False,
            "parent_id": self.parent,
            "after_id": self.nodes[after] if after else None,
            "before_id": self.nodes[before] if before else None,
        }
        if after or before:
            assert report["gap_destination"] == expected
        response = await self.client.get(f"{self.outline}/{self.nodes[label]}")
        assert response.json()["revision"] == (2 if elsewhere else 1)

    async def siblings(self) -> list[dict[str, Any]]:
        tree = (await self.client.get(f"{self.outline}?bodies=true")).json()["tree"]
        if self.parent is not None:
            [tree] = [node["children"] for node in tree if node["id"] == self.parent]
        return tree

    async def expect(self, *labels: str) -> None:
        tree = await self.siblings()
        assert [node["id"] for node in tree] == [self.nodes[label] for label in labels]

    async def remove(self, label: str) -> None:
        response = await self.client.delete(
            f"{self.outline}/{self.nodes[label]}", params={"revision": 1}
        )
        assert response.status_code == 204

    async def move(
        self, label: str, *, parent: str | None, after: str | None = None
    ) -> None:
        response = await self.client.post(
            f"{self.outline}/{self.nodes[label]}/move",
            json={
                "revision": 1,
                "parent_id": parent,
                "after_id": self.nodes[after] if after else None,
            },
        )
        assert response.status_code == 200, response.text


@pytest.fixture(params=[False, True], ids=["root", "under-parent"])
async def gaps(
    client: AsyncClient, configured: Configured, request: pytest.FixtureRequest
) -> Gaps:
    parent = await make_node(client, configured[1], "Parent") if request.param else None
    return Gaps(client, configured, parent)


@pytest.mark.parametrize("later_first", [False, True])
async def test_adjacent_open_gaps_restore_in_either_order(gaps, later_first):
    await gaps.add("G1", "G2", "R", "S")
    await gaps.replace("G1", "N1")
    await gaps.replace("G2", "N2")
    if later_first:
        await gaps.undo("G2", after="N1")
        await gaps.expect("N1", "G2", "R", "S")
        await gaps.undo("G1", before="G2")
    else:
        await gaps.undo("G1", before="N2")
        await gaps.expect("G1", "N2", "R", "S")
        # The direct later sibling wins over the earlier stand-in.
        await gaps.undo("G2", before="R")
    await gaps.expect("G1", "G2", "R", "S")
    assert [node["revision"] for node in await gaps.siblings()] == [1, 1, 1, 1]


async def test_restored_gap_stands_in_for_a_removed_created_neighbour(gaps):
    await gaps.add("G1", "G2")
    await gaps.replace("G1", "N1")
    await gaps.replace("G2", "N2")
    await gaps.add("T")
    await gaps.undo("G1", before="N2")
    await gaps.expect("G1", "N2", "T")
    await gaps.undo("G2", after="G1")
    await gaps.expect("G1", "G2", "T")


async def test_stand_in_follows_a_chain_of_restored_gaps(gaps: Gaps) -> None:
    await gaps.add("G1", "G2")
    await gaps.replace("G1", "N1", open_node=True)
    await gaps.replace("N1", "P")
    await gaps.replace("G2", "N2")
    await gaps.add("T")
    await gaps.undo("N1", before="N2")
    await gaps.undo("G1", before="N2")
    await gaps.undo("G2", after="G1")
    await gaps.expect("G1", "G2", "T")


async def test_gap_uses_an_earlier_stand_in_when_adopted_in_reverse(gaps):
    await gaps.add("X", "G1", "G2")
    await gaps.replace("G2", "N2")
    await gaps.replace("G1", "N1")
    await gaps.add("T")
    await gaps.undo("G2", after="N1")
    await gaps.expect("X", "N1", "G2", "T")
    await gaps.undo("G1", after="X")
    await gaps.expect("X", "G1", "G2", "T")


@pytest.mark.parametrize("earlier_side", [False, True])
async def test_stand_in_uses_the_closest_edge_of_multiple_created_nodes(
    gaps, earlier_side
):
    await gaps.add("G1", "G2")
    if earlier_side:
        await gaps.replace("G2", "M1")
        await gaps.replace("G1", "N1", "N2")
        await gaps.undo("G2", after="N2")
        await gaps.expect("N1", "N2", "G2")
    else:
        await gaps.replace("G1", "N1")
        await gaps.replace("G2", "M1", "M2")
        await gaps.undo("G1", before="M1")
        await gaps.expect("G1", "M1", "M2")


@pytest.mark.parametrize("order", list(permutations(("G1", "G2", "G3"))))
async def test_three_adjacent_gap_places_are_preserved_in_all_undo_orders(gaps, order):
    await gaps.add("G1", "G2", "G3", "R")
    for index in range(1, 4):
        await gaps.replace(f"G{index}", f"N{index}")
    slots = ["N1", "N2", "N3", "R"]
    for label in order:
        await gaps.undo(label)
        slots[int(label[-1]) - 1] = label
        await gaps.expect(*slots)
    assert [node["revision"] for node in await gaps.siblings()] == [1, 1, 1, 1]


@pytest.mark.parametrize("deleted", [False, True], ids=["chain", "cycle"])
async def test_stand_in_follows_replaced_created_nodes_without_looping(gaps, deleted):
    await gaps.add("G1", "G2", "R")
    await gaps.replace("G1", "N1")
    await gaps.replace("G2", "N2", open_node=True)
    await gaps.replace("N2", "P")
    if deleted:
        await gaps.remove("P")
        await gaps.undo("G1", after="R", elsewhere=True)
        await gaps.expect("R", "G1")
    else:
        await gaps.undo("G1", before="P")
        await gaps.expect("G1", "P", "R")


async def test_kept_nodes_stand_in_after_partial_neighbour_undo(gaps):
    await gaps.add("G1", "G2", "R")
    await gaps.replace("G1", "N1")
    await gaps.replace("G2", "M1", "M2")
    response = await gaps.client.patch(
        f"{gaps.outline}/{gaps.nodes['M2']}",
        json={"title": "Revised", "revision": 1},
    )
    assert response.status_code == 200
    await gaps.undo("G2", keep=True)
    await gaps.undo("G1", before="M2")
    await gaps.expect("G1", "M2", "R")


@pytest.mark.parametrize("change", ["other_parent", "other_position", "deleted"])
async def test_moved_or_deleted_stand_in_does_not_mark_the_original_place(gaps, change):
    await gaps.add("G1", "G2", "R")
    await gaps.replace("G1", "N1")
    await gaps.replace("G2", "N2")
    if change == "other_parent":
        await gaps.move("N2", parent=gaps.nodes["R"])
    elif change == "other_position":
        await gaps.move("N2", parent=gaps.parent, after="R")
    else:
        await gaps.remove("N2")
    last = "N2" if change == "other_position" else "R"
    await gaps.undo("G1", after=last, elsewhere=True)
    await gaps.expect(*(["R", "N2"] if change == "other_position" else ["R"]), "G1")


async def test_direct_neighbour_precedes_the_stand_in(gaps):
    await gaps.add("X", "G1", "G2")
    await gaps.replace("G1", "N1")
    await gaps.replace("G2", "N2")
    await gaps.undo("G1", after="X")
    await gaps.expect("X", "G1", "N2")


async def test_inverted_direct_and_stand_in_neighbours_change_gap_revision(gaps):
    await gaps.add("L", "G1", "G2", "R")
    await gaps.replace("G1", "N1")
    await gaps.replace("G2", "N2")
    await gaps.move("L", parent=gaps.parent, after="R")
    await gaps.undo("G1", after="L", elsewhere=True)
    await gaps.expect("N2", "R", "L", "G1")


@pytest.mark.parametrize("seed", range(5))
async def test_random_adjacent_gap_sequences_restore_the_original_outline(gaps, seed):
    rng = Random(seed)
    labels = ["G1", "G2", "G3", "G4"]
    await gaps.add("L", *labels, "R")

    def stable_fields(tree):
        return [
            {
                key: value
                for key, value in node.items()
                if key not in {"position", "updated_at"}
            }
            for node in tree
        ]

    before = stable_fields(await gaps.siblings())
    rng.shuffle(labels)
    active = []
    while labels or active:
        if labels and (not active or rng.choice([True, False])):
            label = labels.pop()
            stem = label[-1]
            await gaps.replace(label, f"N{stem}", f"M{stem}")
            active.append(label)
        else:
            label = active.pop(rng.randrange(len(active)))
            await gaps.undo(label)
    assert stable_fields(await gaps.siblings()) == before


async def test_gap_tombstone_still_restores_if_the_application_clock_went_back(gaps):
    await gaps.add("G1", "R")
    await gaps.replace("G1", "N1")
    adoption_id = UUID(gaps.adoptions["G1"].rsplit("/", 1)[1])
    owner, project_id, _, ai = gaps.configured
    async with project_writer(ai.meter.write, owner, project_id) as (session, _):
        repo = project_adoptions(session, owner, project_id)
        record = await repo.get(adoption_id)
        await repo.update(
            adoption_id, created_at=record.created_at - timedelta(minutes=1)
        )
    await gaps.undo("G1", before="R")
    await gaps.expect("G1", "R")
