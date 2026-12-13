from datetime import datetime
from uuid import UUID

from app.db.models.outline import OutlineNode
from app.services.assist.adoption_records import AdoptionEffects, project_adoptions
from app.services.outline_data import MAX_DEPTH, Placement
from app.services.projects import ProjectChildRepository


def deletion_group(node: OutlineNode) -> str | datetime | UUID | None:
    # Old manual deletes stamped all members of a subtree with one timestamp.
    return (
        node.deleted_at
        if node.deletion is None
        else node.deletion.get("batch") or node.id
    )


async def restorable_nodes(
    repo: ProjectChildRepository[OutlineNode],
) -> tuple[list[OutlineNode], set[UUID]]:
    rows = await repo.list(
        limit=None,
        extra=(OutlineNode.deleted_at.is_not(None),),
        order_by=(OutlineNode.deleted_at.desc(), OutlineNode.id.desc()),
    )
    legacy = {node.id for node in rows if node.deletion is None}
    possible_gaps = legacy | {
        node.id for node in rows if (node.deletion or {}).get("kind") == "assist_gap"
    }
    removed, gap_outcomes = (
        await _assist_tombstones(repo, legacy, possible_gaps)
        if possible_gaps
        else (set(), {})
    )
    retained_gaps = {
        node_id for node_id, outcome in gap_outcomes.items() if outcome == "kept"
    } - removed
    return (
        [
            node
            for node in rows
            if node.id in retained_gaps
            or "batch" in (node.deletion or {})
            or (
                node.deletion is None
                and node.id not in removed
                and (
                    node.id not in gap_outcomes
                    or gap_outcomes[node.id] in ("restored", "restored_elsewhere")
                )
            )
        ],
        retained_gaps,
    )


async def _assist_tombstones(
    repo: ProjectChildRepository[OutlineNode],
    legacy: set[UUID],
    possible_gaps: set[UUID],
) -> tuple[set[UUID], dict[UUID, object]]:
    removed_nodes: set[UUID] = set()
    gap_outcomes: dict[UUID, object] = {}
    records = project_adoptions(repo.session, repo.owner_id, repo.project_id)
    for record in await records.list(limit=None, newest_first=True):
        effects = AdoptionEffects.model_validate(record.effects)
        report = record.undo_report or {}
        if (gap := effects.gap_replaced) is not None and gap.node_id in possible_gaps:
            gap_outcomes.setdefault(
                gap.node_id, report.get("gap") if record.undone_at is not None else None
            )
        removed = report.get("removed_node_ids")
        if isinstance(removed, list):
            removed_nodes.update(
                node_id for value in removed if (node_id := UUID(value)) in legacy
            )
    return removed_nodes, gap_outcomes


def restore_placement(
    root: OutlineNode, height: int, live: list[OutlineNode]
) -> tuple[Placement | None, int | None]:
    position = root.position
    if position is None:
        return None, None
    by_id = {node.id: node for node in live}
    parent_id = root.parent_id
    depth = height
    while parent_id is not None:
        parent = by_id.get(parent_id)
        depth += 1
        if parent is None or parent.position is None or depth > MAX_DEPTH:
            return None, None
        parent_id = parent.parent_id

    siblings = _placed_siblings(root, live)
    position_free = all(sibling.position != position for sibling in siblings)
    if root.deletion is None:
        if position_free:
            return Placement(parent_id=root.parent_id), position
        before = next(
            (node.id for node in siblings if _position_key(node) > _position_key(root)),
            None,
        )
        return Placement(parent_id=root.parent_id, before_id=before), None
    previous_id = root.deletion.get("previous_id")
    next_id = root.deletion.get("next_id")
    by_id_str = {str(sibling.id): sibling for sibling in siblings}
    previous = by_id_str.get(previous_id) if previous_id is not None else None
    following = by_id_str.get(next_id) if next_id is not None else None
    # A sibling in the same slot may have been restored earlier. Keep the
    # recorded position when it fits, including between two missing anchors.
    if (
        position_free
        and (previous is None or _position_key(previous)[0] < position)
        and (following is None or position < _position_key(following)[0])
    ):
        return Placement(parent_id=root.parent_id), position
    if previous is not None:
        if following is not None and _position_key(previous) >= _position_key(
            following
        ):
            return None, None
        return Placement(parent_id=root.parent_id, after_id=previous.id), None
    if following is not None:
        return Placement(parent_id=root.parent_id, before_id=following.id), None
    before = next(
        (node.id for node in siblings if _position_key(node)[0] >= position),
        None,
    )
    return Placement(parent_id=root.parent_id, before_id=before), None


def _position_key(node: OutlineNode) -> tuple[int, UUID]:
    assert node.position is not None
    return node.position, node.id


def _placed_siblings(root: OutlineNode, live: list[OutlineNode]) -> list[OutlineNode]:
    return [
        node
        for node in live
        if node.parent_id == root.parent_id and node.position is not None
    ]


def sibling_anchors(
    root: OutlineNode, live: list[OutlineNode]
) -> dict[str, str | None]:
    if root.position is None:
        return {}
    siblings = _placed_siblings(root, live)
    index = siblings.index(root)
    return {
        "previous_id": str(siblings[index - 1].id) if index else None,
        "next_id": str(siblings[index + 1].id) if index + 1 < len(siblings) else None,
    }
