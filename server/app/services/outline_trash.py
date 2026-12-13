from datetime import datetime
from uuid import UUID

from app.db.models.outline import OutlineNode
from app.services.assist.adoption_records import AdoptionEffects, project_adoptions
from app.services.outline_data import MAX_DEPTH, Placement
from app.services.projects import ProjectChildRepository


def deletion_group(node: OutlineNode) -> str | datetime | None:
    # Old manual deletes stamped all members of a subtree with one timestamp.
    return node.deleted_at if node.deletion is None else node.deletion["batch"]


async def restorable_nodes(
    repo: ProjectChildRepository[OutlineNode],
) -> list[OutlineNode]:
    rows = await repo.list(
        limit=None,
        extra=(OutlineNode.deleted_at.is_not(None),),
        order_by=(OutlineNode.deleted_at.desc(), OutlineNode.id.desc()),
    )
    legacy = {node.id for node in rows if node.deletion is None}
    excluded = await _legacy_assist_tombstones(repo, legacy) if legacy else set()
    return [
        node
        for node in rows
        if node.id not in excluded
        and (node.deletion is None or "batch" in node.deletion)
    ]


async def _legacy_assist_tombstones(
    repo: ProjectChildRepository[OutlineNode], legacy: set[UUID]
) -> set[UUID]:
    excluded: set[UUID] = set()
    records = project_adoptions(repo.session, repo.owner_id, repo.project_id)
    for record in await records.list(limit=None):
        effects = AdoptionEffects.model_validate(record.effects)
        report = record.undo_report or {}
        if (
            (gap := effects.gap_replaced) is not None
            and gap.node_id in legacy
            and report.get("gap") not in ("restored", "restored_elsewhere")
        ):
            excluded.add(gap.node_id)
        removed = report.get("removed_node_ids")
        if isinstance(removed, list):
            excluded.update(
                node_id for value in removed if (node_id := UUID(value)) in legacy
            )
    return excluded


def restore_placement(
    root: OutlineNode, height: int, live: list[OutlineNode]
) -> Placement | None:
    if root.position is None:
        return None
    by_id = {node.id: node for node in live}
    parent_id = root.parent_id
    depth = height
    while parent_id is not None:
        parent = by_id.get(parent_id)
        depth += 1
        if parent is None or parent.position is None or depth > MAX_DEPTH:
            return None
        parent_id = parent.parent_id

    siblings = _placed_siblings(root, live)
    if root.deletion is None:
        before = next(
            (node.id for node in siblings if _position_key(node) > _position_key(root)),
            None,
        )
        return Placement(parent_id=root.parent_id, before_id=before)
    previous_id = root.deletion.get("previous_id")
    next_id = root.deletion.get("next_id")
    by_id_str = {str(sibling.id): sibling for sibling in siblings}
    previous = by_id_str.get(previous_id) if previous_id is not None else None
    following = by_id_str.get(next_id) if next_id is not None else None
    if previous is not None:
        if following is not None and _position_key(previous) >= _position_key(
            following
        ):
            return None
        return Placement(parent_id=root.parent_id, after_id=previous.id)
    if following is not None:
        return Placement(parent_id=root.parent_id, before_id=following.id)
    if previous_id is None and next_id is None and not siblings:
        return Placement(parent_id=root.parent_id)
    return None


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
