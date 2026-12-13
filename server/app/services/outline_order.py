from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from app.core.errors import AppError
from app.db.models.outline import OutlineNode
from app.services.assist.adoption_records import PiecePlaced

POSITION_GAP = 2**20
MAX_UNPLACED_ORDER = 2**63 - 1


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
