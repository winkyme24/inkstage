from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from app.core.errors import AppError
from app.db.models.outline import OutlineNode
from app.services.assist.adoption_records import PiecePlaced

POSITION_GAP = 2**20
MAX_UNPLACED_ORDER = 2**63 - 1
MAX_POSITION = 2**63 - 1


def positions_between(lower: int, upper: int | None, count: int) -> list[int] | None:
    if upper is None:
        if lower <= MAX_POSITION - count * POSITION_GAP:
            return [lower + offset * POSITION_GAP for offset in range(1, count + 1)]
    elif upper - lower > count:
        return [
            lower + (upper - lower) * offset // (count + 1)
            for offset in range(1, count + 1)
        ]
    return None


def plan_arranged_positions(
    live: Iterable[OutlineNode],
    placements: dict[UUID, tuple[UUID | None, UUID | None]],
) -> tuple[dict[UUID, int], dict[UUID, int]]:
    """Allocate final positions for inserts into each affected sibling list."""
    parents = {parent_id for parent_id, _ in placements.values()}
    first: dict[UUID | None, UUID] = {}
    last: dict[UUID | None, UUID] = {}
    following: dict[UUID, UUID | None] = {}
    original: dict[UUID, int] = {}
    for node in live:
        if node.position is None or node.parent_id not in parents:
            continue
        first.setdefault(node.parent_id, node.id)
        if node.parent_id in last:
            following[last[node.parent_id]] = node.id
        last[node.parent_id] = node.id
        following[node.id] = None
        original[node.id] = node.position

    # Use links while applying the author's sequence. An anchor may be a piece
    # or gap just placed by this same adoption.
    for identifier, (parent_id, after_id) in placements.items():
        if after_id is None:
            following[identifier] = first.get(parent_id)
            first[parent_id] = identifier
        else:
            following[identifier] = following[after_id]
            following[after_id] = identifier

    added: dict[UUID, int] = {}
    renumbered: dict[UUID, int] = {}
    for parent_id in parents:
        order: list[UUID] = []
        current: UUID | None = first[parent_id]
        while current is not None:
            order.append(current)
            current = following[current]

        lower = 0
        pending: list[UUID] = []
        for identifier in order:
            if identifier not in original:
                pending.append(identifier)
                continue
            upper = original[identifier]
            if pending:
                positions = positions_between(lower, upper, len(pending))
                if positions is None:
                    break
                added.update(zip(pending, positions, strict=True))
                pending.clear()
            lower = upper
        else:
            if not pending:
                continue
            positions = positions_between(lower, None, len(pending))
            if positions is not None:
                added.update(zip(pending, positions, strict=True))
                continue
        for index, identifier in enumerate(order, start=1):
            position = index * POSITION_GAP
            if identifier in placements:
                added[identifier] = position
            elif original[identifier] != position:
                renumbered[identifier] = position
    return added, renumbered


def unplaced_key(node: OutlineNode) -> tuple[int, UUID]:
    order = node.unplaced_order
    return (order if order is not None else MAX_UNPLACED_ORDER + 1, node.id)


def reserved_orders(pieces: Iterable[PiecePlaced]) -> set[int]:
    return {
        piece.unplaced_order_before
        for piece in pieces
        if piece.unplaced_order_before is not None
    }


def plan_unplaced_append(
    live: dict[UUID, int | None], reserved: set[int], count: int
) -> tuple[int, dict[UUID, int]]:
    highest = max(
        reserved | {order for order in live.values() if order is not None}, default=0
    )
    missing = sorted(node_id for node_id, order in live.items() if order is None)
    if highest + (count + len(missing)) * POSITION_GAP > MAX_UNPLACED_ORDER:
        raise AppError("internal_error", 500)
    assigned = {
        node_id: highest + index * POSITION_GAP
        for index, node_id in enumerate(missing, start=1)
    }
    return highest + (len(missing) + 1) * POSITION_GAP, assigned


@dataclass(frozen=True)
class UnplacedRestore:
    orders: dict[UUID, int]
    moved: dict[UUID, int]
    elsewhere: list[UUID]


def plan_unplaced_restore(
    live: Iterable[OutlineNode], returning: list[PiecePlaced], reserved: set[int]
) -> UnplacedRestore:
    orders: dict[UUID, int] = {}
    moved: dict[UUID, int] = {}
    elsewhere: list[UUID] = []
    if not returning:
        return UnplacedRestore(orders, moved, elsewhere)
    live_orders = {
        node.id: node.unplaced_order for node in live if node.position is None
    }
    counts = Counter(piece.unplaced_order_before for piece in returning)
    numbers = reserved | reserved_orders(returning)
    numbers.update(order for order in live_orders.values() if order is not None)
    for piece in returning:
        order = piece.unplaced_order_before
        if order is None or counts[order] > 1:
            elsewhere.append(piece.node_id)
            continue
        occupants = sorted(
            node_id for node_id, value in live_orders.items() if value == order
        )
        upper = min(
            (value for value in numbers if value > order),
            default=MAX_UNPLACED_ORDER + 1,
        )
        if order + len(occupants) >= upper:
            elsewhere.append(piece.node_id)
            continue
        for offset, node_id in enumerate(occupants, start=1):
            destination = order + offset
            live_orders[node_id] = moved[node_id] = destination
            numbers.add(destination)
        orders[piece.node_id] = order
    if elsewhere:
        first, assigned = plan_unplaced_append(live_orders, numbers, len(elsewhere))
        moved.update(assigned)
        orders.update(
            (node_id, first + index * POSITION_GAP)
            for index, node_id in enumerate(elsewhere)
        )
    return UnplacedRestore(orders, moved, elsewhere)
