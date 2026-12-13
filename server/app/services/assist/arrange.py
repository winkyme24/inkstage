from collections.abc import Mapping
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, ValidationError, field_validator

from app.core.errors import AppError
from app.core.user_text import UserText
from app.db.models import OutlineNode
from app.services.assist.adoption_records import (
    AdoptionEffects,
    Location,
    NodeCreated,
    PiecePlaced,
)
from app.services.entity_data import invalid_field
from app.services.outline import OutlineBranch, OutlineStore
from app.services.outline_data import (
    MAX_DEPTH,
    BulkNode,
    OutlineInput,
    OutlineMove,
    Title,
)

type Reason = Annotated[UserText, Field(min_length=1, max_length=4000)]
type GapKey = Annotated[UserText, Field(min_length=1, max_length=100)]
type ParentMap = dict[str, str | None]
MAX_MOVES = 500


class Landing(OutlineInput):
    parent_id: UUID | None
    after_id: GapKey | None


class PieceMove(Landing):
    node_id: UUID
    reason: Reason


class GapMove(Landing):
    gap: GapKey
    title: Title
    purpose: Annotated[UserText, Field(min_length=1, max_length=1000)]

    @field_validator("gap")
    @classmethod
    def local_key(cls, key: str) -> str:
        try:
            UUID(key)
        except ValueError:
            return key
        raise ValueError("Gap keys must be distinct from node identifiers")


type Move = PieceMove | GapMove


class Leftover(OutlineInput):
    node_id: UUID
    reason: Reason


class IdeaNote(OutlineInput):
    idea_id: UUID
    after_id: GapKey | None
    reason: Reason


class Ordering(OutlineInput):
    title: Title
    moves: list[Move] = Field(max_length=MAX_MOVES)
    leftover: list[Leftover]
    ideas: list[IdeaNote]
    holds_because: Reason
    costs: Reason


class ArrangeItem(OutlineInput):
    kind: Literal["option"]
    content: Ordering


class ArrangeOutput(OutlineInput):
    items: list[ArrangeItem]


class ArrangeAdoption(OutlineInput):
    moves: list[Move] = Field(max_length=MAX_MOVES)
    accept_changes: bool = False


def placed_parents(nodes: list[OutlineNode]) -> ParentMap:
    return {
        str(node.id): str(node.parent_id) if node.parent_id is not None else None
        for node in nodes
        if node.position is not None
    }


class Snapshot(OutlineInput):
    nodes: dict[str, int]
    placed: ParentMap
    ideas: list[str] = Field(default_factory=list)

    @classmethod
    def from_manifest(cls, manifest: Mapping[str, object]) -> "Snapshot":
        try:
            return cls.model_validate(
                {
                    key: manifest[key]
                    for key in ("nodes", "placed", "ideas")
                    if key in manifest
                }
            )
        except ValidationError:
            raise AppError("assist.not_adoptable", 409) from None


def validate_moves(
    moves: list[Move], unplaced: set[str], placed: ParentMap
) -> ParentMap:
    parents = placed.copy()
    gaps: set[str] = set()
    for index, move in enumerate(moves):
        path = f"body.moves.{index}"
        parent = str(move.parent_id) if move.parent_id is not None else None
        if parent is not None and (parent not in parents or parent in gaps):
            raise invalid_field(f"{path}.parent_id", "reference_missing")
        after = move.after_id
        if after is not None and (after not in parents or parents[after] != parent):
            raise invalid_field(f"{path}.after_id", "reference_missing")

        ancestor = parent
        depth = 1
        while ancestor is not None:
            ancestor = parents[ancestor]
            depth += 1
        if depth > MAX_DEPTH:
            raise invalid_field(f"{path}.parent_id", "outline_too_deep")

        if isinstance(move, PieceMove):
            key = str(move.node_id)
            if key not in unplaced or key in parents:
                raise invalid_field(f"{path}.node_id", "reference_missing")
        else:
            key = move.gap
            if key in parents or key in unplaced:
                raise invalid_field(f"{path}.gap", "value_error")
            gaps.add(key)
        parents[key] = parent
    return parents


def prepare_ordering(ordering: Ordering, snapshot: Snapshot) -> tuple[Ordering, bool]:
    unplaced = set(snapshot.nodes) - snapshot.placed.keys()
    parents = validate_moves(ordering.moves, unplaced, snapshot.placed)
    seen = set(parents) - snapshot.placed.keys()
    leftover = []
    for index, entry in enumerate(ordering.leftover):
        key = str(entry.node_id)
        if key not in snapshot.nodes:
            continue
        if key not in unplaced or key in seen:
            raise invalid_field(f"body.leftover.{index}.node_id", "value_error")
        seen.add(key)
        leftover.append(entry)
    idea_ids = set(snapshot.ideas)
    ideas = [
        entry
        for entry in ordering.ideas
        if str(entry.idea_id) in idea_ids
        and (entry.after_id is None or entry.after_id in parents)
    ]
    filtered = len(leftover) != len(ordering.leftover) or len(ideas) != len(
        ordering.ideas
    )
    return ordering.model_copy(update={"leftover": leftover, "ideas": ideas}), filtered


async def apply_ordering(
    store: OutlineStore,
    item_id: UUID,
    manifest: Mapping[str, object],
    data: ArrangeAdoption,
) -> tuple[list[OutlineBranch], AdoptionEffects]:
    snapshot = Snapshot.from_manifest(manifest)
    unplaced = set(snapshot.nodes) - snapshot.placed.keys()
    validate_moves(data.moves, unplaced, snapshot.placed)

    live_nodes = await store.list_nodes()
    live = {str(node.id): node for node in live_nodes}
    placed = placed_parents(live_nodes)
    changed: set[str] = set()
    for index, move in enumerate(data.moves):
        if isinstance(move, PieceMove):
            key = str(move.node_id)
            node = live.get(key)
            if (
                node is None
                or key in placed
                or node.effective_revision != snapshot.nodes[key]
            ):
                raise AppError("assist.anchor_changed", 409)
        for field, reference in (
            ("parent_id", str(move.parent_id) if move.parent_id is not None else None),
            ("after_id", move.after_id),
        ):
            if reference is None or reference not in snapshot.placed:
                continue
            node = live.get(reference)
            if node is None:
                raise invalid_field(f"body.moves.{index}.{field}", "reference_missing")
            if (
                reference not in placed
                or placed[reference] != snapshot.placed[reference]
                or node.effective_revision != snapshot.nodes[reference]
            ):
                changed.add(reference)
    if changed and not data.accept_changes:
        raise AppError(
            "assist.outline_changed",
            409,
            {"changed": sorted(changed), "added": [], "removed": []},
        )
    # With consent, the edited plan must still fit the current tree.
    validate_moves(data.moves, set(live) - placed.keys(), placed)

    ids = {key: live[key].id for key in placed}
    applied: list[OutlineBranch] = []
    effects = AdoptionEffects(schema_version=2)
    for move in data.moves:
        after = ids[move.after_id] if move.after_id is not None else None
        placement = await store.arrange_placement(move.parent_id, after)
        if isinstance(move, PieceMove):
            piece = live[str(move.node_id)]
            revision_before = piece.effective_revision
            order_before = piece.unplaced_order
            node = await store.move(move.node_id, OutlineMove(**placement.model_dump()))
            ids[str(node.id)] = node.id
            applied.append(OutlineBranch(node))
            effects.pieces_placed.append(
                PiecePlaced(
                    node_id=node.id,
                    effective_revision_before=revision_before,
                    revision_after=node.revision,
                    unplaced_order_before=order_before,
                )
            )
        else:
            branches = await store.create_tree(
                [BulkNode(title=move.title, purpose=move.purpose, state="open")],
                placement,
                origin_item_id=item_id,
            )
            gap = branches[0].node
            ids[move.gap] = gap.id
            effects.nodes_created.append(NodeCreated(id=gap.id, revision=gap.revision))
            applied.extend(branches)
    locations = {
        node.id: Location(parent_id=node.parent_id, position=node.position)
        for branch in applied
        for node in branch.walk()
    }
    for created in effects.nodes_created:
        created.location = locations[created.id]
    for placed_piece in effects.pieces_placed:
        placed_piece.location = locations[placed_piece.node_id]
    return applied, effects
