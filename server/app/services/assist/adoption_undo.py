from collections import defaultdict
from dataclasses import dataclass
from typing import Literal, Self, cast
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models import AssistAdoption, AssistItem, Entity, OutlineNode, Project
from app.services.assist.adoption_records import (
    AdoptionEffects,
    AnchorFixed,
    Effect,
    GapReplaced,
    Location,
    NodeCreated,
    project_adoptions,
)
from app.services.entities import EntityStore, references
from app.services.entity_data import EntityKind, parse_data
from app.services.outline import OutlineStore
from app.services.outline_data import MAX_DEPTH, Placement
from app.services.outline_order import (
    UnplacedRestore,
    plan_unplaced_restore,
    reserved_orders,
)
from app.services.projects import ProjectChildRepository
from app.services.scenes import live_card_links, live_node_links

type UndoEffectKind = Literal["node", "card", "piece", "anchor", "gap"]
type EffectStatus = Literal["untouched", "changed", "gone"]
type UndoEffectReason = Literal[
    "edited", "moved", "has_children", "referenced", "replaced"
]
type AnchorOutcome = Literal["restored", "shared", "kept", "gone"]
type GapOutcome = Literal["restored", "restored_elsewhere", "kept", "gone"]
type GapParent = Literal["root", "present", "gone", "unplaced", "depth_limit"]


class UndoRequest(Effect):
    keep_edited: bool = False


class KeptEffect(Effect):
    id: UUID
    kind: UndoEffectKind
    reason: UndoEffectReason
    replacing_adoption_id: UUID | None = None


class EffectPreview(Effect):
    id: UUID | None
    kind: UndoEffectKind
    status: EffectStatus
    reason: UndoEffectReason | None = None
    replacing_adoption_id: UUID | None = None

    @classmethod
    def gone(cls, kind: UndoEffectKind, identifier: UUID | None) -> Self:
        return cls(id=identifier, kind=kind, status="gone")

    @classmethod
    def classify(
        cls,
        identifier: UUID,
        kind: UndoEffectKind,
        reason: UndoEffectReason | None = None,
    ) -> Self:
        return cls(
            id=identifier,
            kind=kind,
            status="untouched" if reason is None else "changed",
            reason=reason,
        )

    def kept(self) -> KeptEffect:
        assert self.status == "changed" and self.id is not None and self.reason
        return KeptEffect(
            id=self.id,
            kind=self.kind,
            reason=self.reason,
            replacing_adoption_id=self.replacing_adoption_id,
        )


class GapDestination(Effect):
    unplaced: bool
    parent_id: UUID | None
    after_id: UUID | None
    before_id: UUID | None


class UndoOutcome(Effect):
    anchor: AnchorOutcome | None
    gap: GapOutcome | None
    gap_destination: GapDestination | None = None
    unplaced_elsewhere_node_ids: list[UUID] = Field(default_factory=list)
    complete: bool


class UndoPreview(UndoOutcome):
    effects: list[EffectPreview]
    gap_parent: GapParent | None


class UndoReport(UndoOutcome):
    removed_node_ids: list[UUID]
    removed_entity_ids: list[UUID]
    unplaced_node_ids: list[UUID]
    kept: list[KeptEffect]


class StoredUndoReport(UndoReport):
    # Reports written by step 2 omitted the version.
    schema_version: Literal[1, 2] = 1

    @model_validator(mode="after")
    def check_version(self) -> Self:
        if (
            self.schema_version == 1
            and "unplaced_elsewhere_node_ids" in self.model_fields_set
        ):
            raise ValueError("Version 1 undo reports contain a version 2 field")
        return self


@dataclass(frozen=True)
class History:
    row: AssistAdoption
    effects: AdoptionEffects

    @property
    def report(self) -> StoredUndoReport | None:
        if self.row.undo_report is None:
            return None
        return StoredUndoReport.model_validate(self.row.undo_report)


@dataclass(frozen=True)
class AnchorPlan:
    preview: EffectPreview
    outcome: AnchorOutcome
    restore: AnchorFixed | None = None
    blocked_by_kept: bool = False


@dataclass(frozen=True)
class GapPlan:
    preview: EffectPreview
    outcome: GapOutcome
    parent: GapParent
    placement: Placement | None = None


@dataclass(frozen=True)
class UndoPlan:
    preview: UndoPreview
    report: UndoReport
    anchor: AnchorPlan | None
    gap: GapPlan | None
    unplaced: UnplacedRestore


def replaced_nodes(
    nodes: dict[UUID, OutlineNode], history: list[History]
) -> dict[UUID, UUID]:
    replaced = {}
    for record in history:
        gap = record.effects.gap_replaced
        if gap is None or (node := nodes.get(gap.node_id)) is None:
            continue
        if node.deleted_at is None or "batch" in (node.deletion or {}):
            continue
        report = record.report
        if record.row.undone_at is None or (
            report is not None and report.gap == "kept"
        ):
            replaced[node.id] = record.row.id
    return replaced


def revision_reason(
    node: OutlineNode, revision: int, location: Location | None
) -> UndoEffectReason | None:
    if node.effective_revision == revision:
        return None
    if location is not None and (
        node.parent_id != location.parent_id or node.position != location.position
    ):
        return "moved"
    return "edited"


def replaced_preview(
    node_id: UUID,
    kind: UndoEffectKind,
    replaced: dict[UUID, UUID],
    known: dict[UUID, OutlineNode],
) -> EffectPreview:
    if node_id not in replaced:
        return EffectPreview.gone(kind, node_id if node_id in known else None)
    return EffectPreview(
        id=node_id,
        kind=kind,
        status="changed",
        reason="replaced",
        replacing_adoption_id=replaced[node_id],
    )


def classify_nodes(
    effects: AdoptionEffects,
    live: dict[UUID, OutlineNode],
    children: dict[UUID, set[UUID]],
    replaced: dict[UUID, UUID],
    known: dict[UUID, OutlineNode],
    linked: set[UUID],
) -> list[EffectPreview]:
    # Effects record a preorder walk. Check children before their parents.
    classified = []
    removed: set[UUID] = set()
    for created in reversed(effects.nodes_created):
        node = live.get(created.id)
        if node is None:
            classified.append(replaced_preview(created.id, "node", replaced, known))
            continue
        reason = revision_reason(node, created.revision, created.location)
        if reason is None and node.id in linked:
            reason = "referenced"
        if reason is None and children[node.id] - removed:
            reason = "has_children"
        classified.append(EffectPreview.classify(node.id, "node", reason))
        if reason is None:
            removed.add(node.id)
    return classified[::-1]


def classify_pieces(
    effects: AdoptionEffects,
    live: dict[UUID, OutlineNode],
    children: dict[UUID, set[UUID]],
    replaced: dict[UUID, UUID],
    removed: set[UUID],
    known: dict[UUID, OutlineNode],
) -> list[EffectPreview]:
    detached = removed.copy()
    classified = []
    for piece in reversed(effects.pieces_placed):
        node = live.get(piece.node_id)
        if node is None:
            classified.append(replaced_preview(piece.node_id, "piece", replaced, known))
            continue
        reason = revision_reason(node, piece.revision_after, piece.location)
        if node.position is None:
            reason = "moved"
        if reason is None and children[node.id] - detached:
            reason = "has_children"
        classified.append(EffectPreview.classify(node.id, "piece", reason))
        if reason is None:
            detached.add(node.id)
    return classified


async def classify_cards(
    session: AsyncSession,
    project: Project,
    effects: AdoptionEffects,
    surviving_nodes: list[OutlineNode],
) -> list[EffectPreview]:
    if not effects.cards_created:
        return []
    known = {
        row.id: row
        for row in await ProjectChildRepository(session, Entity, project, true()).list(
            limit=None,
            options=(
                load_only(
                    Entity.id,
                    Entity.kind,
                    Entity.data,
                    Entity.revision,
                    Entity.deleted_at,
                    raiseload=True,
                ),
            ),
        )
    }
    cards = {
        card_id: card for card_id, card in known.items() if card.deleted_at is None
    }
    candidates = {
        card.id
        for card in effects.cards_created
        if card.id in cards and cards[card.id].revision == card.revision
    }
    references_by_card = {
        card.id: {
            ref.id
            for ref in references(
                parse_data(cast(EntityKind, card.kind), card.data, from_storage=True)
            )
            if ref.id in candidates
        }
        for card in cards.values()
    }
    surviving_refs = {
        UUID(value) for node in surviving_nodes for value in node.entity_ids
    } & candidates
    surviving_refs.update((await live_card_links(session, project)) & candidates)
    for card_id in cards.keys() - candidates:
        surviving_refs.update(references_by_card[card_id])

    # A retained card can itself keep another candidate alive.
    pending = list(surviving_refs)
    while pending:
        new_refs = references_by_card[pending.pop()] - surviving_refs
        surviving_refs.update(new_refs)
        pending.extend(new_refs)

    return [
        EffectPreview.gone("card", card.id if card.id in known else None)
        if card.id not in cards
        else EffectPreview.classify(
            card.id,
            "card",
            "edited"
            if card.id not in candidates
            else ("referenced" if card.id in surviving_refs else None),
        )
        for card in effects.cards_created
    ]


def anchor_plan(
    current: History,
    history: list[History],
    live: dict[UUID, OutlineNode],
    keep_place: bool,
    known: dict[UUID, OutlineNode],
) -> AnchorPlan | None:
    fix = current.effects.anchor_fix
    if fix is None:
        return None
    node = live.get(fix.node_id)
    if node is None:
        return AnchorPlan(
            EffectPreview.gone("anchor", fix.node_id if fix.node_id in known else None),
            "gone",
        )

    source = fix if isinstance(fix, AnchorFixed) else None
    source_time = current.row.created_at if source else None
    shared = False
    kept_times = []
    for record in history:
        other = record.effects.anchor_fix
        if record.row.id == current.row.id or other is None or other.node_id != node.id:
            continue
        report = record.report
        outcome = report.anchor if report else None
        active = record.row.undone_at is None
        shared |= active
        if outcome == "kept" and record.row.undone_at is not None:
            kept_times.append(record.row.undone_at)
        if (
            isinstance(other, AnchorFixed)
            and record.row.created_at <= current.row.created_at
            and (active or outcome == "shared")
            and (source_time is None or record.row.created_at > source_time)
        ):
            source, source_time = other, record.row.created_at

    # Classify against this request's snapshot. Restoring an inherited state
    # separately requires that the older change is still untouched.
    baseline = fix.revision_after
    if baseline is None and source is not None:
        baseline = source.revision_after
    edited = node.state != "fixed" or node.effective_revision != baseline
    preview = EffectPreview.classify(node.id, "anchor", "edited" if edited else None)
    blocked = any(source_time is None or time >= source_time for time in kept_times)
    if edited or keep_place or blocked:
        return AnchorPlan(preview, "kept", blocked_by_kept=blocked)
    if shared:
        return AnchorPlan(preview, "shared")
    if source is not None and node.effective_revision == source.revision_after:
        return AnchorPlan(preview, "restored", restore=source)
    return AnchorPlan(preview, "kept")


def gap_parent(parent_id: UUID | None, live: dict[UUID, OutlineNode]) -> GapParent:
    if parent_id is None:
        return "root"
    depth = 0
    while parent_id is not None and depth < MAX_DEPTH:
        parent = live.get(parent_id)
        if parent is None:
            return "gone"
        if parent.position is None:
            return "unplaced"
        depth += 1
        parent_id = parent.parent_id
    return "depth_limit" if depth >= MAX_DEPTH else "present"


def neighbour_stand_in(
    original: UUID | None,
    siblings: dict[UUID, OutlineNode],
    replacements: dict[UUID, list[list[NodeCreated]]],
    original_gaps: dict[UUID, UUID],
    *,
    earlier: bool,
) -> OutlineNode | None:
    visited: set[UUID] = set()

    def resolve(node_id: UUID) -> list[OutlineNode]:
        if node_id in visited:
            return []
        visited.add(node_id)
        if node_id in siblings:
            return [siblings[node_id]]
        candidates: list[OutlineNode] = []
        for created in replacements.get(node_id, []):
            for effect in created:
                sibling = siblings.get(effect.id)
                if sibling is not None and (
                    revision_reason(sibling, effect.revision, effect.location)
                    == "moved"
                ):
                    continue
                candidates.extend(resolve(effect.id))
            if candidates:
                break
        if node_id in original_gaps:
            candidates.extend(resolve(original_gaps[node_id]))
        return candidates

    if original is None:
        return None
    candidates = resolve(original)
    if not candidates:
        return None
    return (max if earlier else min)(candidates, key=sibling_key)


def sibling_key(node: OutlineNode) -> tuple[int, UUID]:
    assert node.position is not None
    return node.position, node.id


def gap_plan(
    gap: GapReplaced,
    adoption_id: UUID,
    live: dict[UUID, OutlineNode],
    replaced: dict[UUID, UUID],
    keep_place: bool,
    known: dict[UUID, OutlineNode],
    history: list[History],
) -> GapPlan:
    parent = gap_parent(gap.parent_id, live)
    if gap.node_id in live:
        return GapPlan(
            EffectPreview.classify(gap.node_id, "gap", "edited"), "kept", parent
        )
    if replaced.get(gap.node_id) != adoption_id:
        preview = replaced_preview(gap.node_id, "gap", replaced, known)
        return GapPlan(preview, "gone" if preview.status == "gone" else "kept", parent)
    preview = EffectPreview.classify(gap.node_id, "gap")
    if keep_place:
        return GapPlan(preview, "kept", parent)
    if parent not in ("root", "present"):
        return GapPlan(preview, "restored_elsewhere", parent)
    siblings = {
        node.id: node
        for node in live.values()
        if node.parent_id == gap.parent_id and node.position is not None
    }
    replacements: dict[UUID, list[list[NodeCreated]]] = defaultdict(list)
    original_gaps: dict[UUID, UUID] = {}
    for record in reversed(history):
        replaced_gap = record.effects.gap_replaced
        if replaced_gap is not None:
            replacements[replaced_gap.node_id].append(record.effects.nodes_created)
            for effect in record.effects.nodes_created:
                original_gaps[effect.id] = replaced_gap.node_id
    previous = (
        siblings.get(gap.previous_sibling_id) if gap.previous_sibling_id else None
    )
    following = siblings.get(gap.next_sibling_id) if gap.next_sibling_id else None
    previous_stand_in = (
        neighbour_stand_in(
            gap.previous_sibling_id, siblings, replacements, original_gaps, earlier=True
        )
        if previous is None
        else None
    )
    following_stand_in = (
        neighbour_stand_in(
            gap.next_sibling_id, siblings, replacements, original_gaps, earlier=False
        )
        if following is None
        else None
    )
    placement = Placement(parent_id=gap.parent_id)
    if previous is not None:
        placement.after_id = previous.id
    elif following is not None:
        placement.before_id = following.id
    elif previous_stand_in is not None:
        placement.after_id = previous_stand_in.id
    elif following_stand_in is not None:
        placement.before_id = following_stand_in.id
    earlier = previous or previous_stand_in
    later = following or following_stand_in
    elsewhere = False
    if earlier is None and later is None and siblings:
        old_position = known[gap.node_id].position
        ordered = sorted(siblings.values(), key=sibling_key)
        following_position = next(
            (
                sibling
                for sibling in ordered
                if old_position is not None and sibling_key(sibling)[0] > old_position
            ),
            None,
        )
        if following_position is None:
            placement.after_id = ordered[-1].id
        else:
            placement.before_id = following_position.id
        elsewhere = True
    if earlier is not None and later is not None:
        elsewhere = sibling_key(earlier) > sibling_key(later)
    return GapPlan(
        preview, "restored_elsewhere" if elsewhere else "restored", parent, placement
    )


def untouched_ids(effects: list[EffectPreview]) -> list[UUID]:
    return [entry.id for entry in effects if entry.status == "untouched" and entry.id]


async def plan_undo(
    session: AsyncSession, project: Project, current: History
) -> UndoPlan:
    effects = current.effects
    history = (
        [
            History(row, AdoptionEffects.model_validate(row.effects))
            for row in await project_adoptions(
                session, project.owner_id, project.id
            ).list(limit=None)
        ]
        if effects.nodes_created
        or effects.cards_created
        or effects.pieces_placed
        or effects.anchor_fix
        or effects.gap_replaced
        else []
    )
    nodes = {
        node.id: node
        for node in await ProjectChildRepository(
            session, OutlineNode, project, true()
        ).list(
            limit=None,
            options=(
                load_only(
                    OutlineNode.id,
                    OutlineNode.parent_id,
                    OutlineNode.position,
                    OutlineNode.unplaced_order,
                    OutlineNode.state,
                    OutlineNode.revision,
                    OutlineNode.same_as_revision,
                    OutlineNode.deleted_at,
                    OutlineNode.deletion,
                    OutlineNode.entity_ids,
                    raiseload=True,
                ),
            ),
        )
    }
    live = {node.id: node for node in nodes.values() if node.deleted_at is None}
    replaced = replaced_nodes(nodes, history)
    children: dict[UUID, set[UUID]] = defaultdict(set)
    for node_id in live.keys() | replaced.keys():
        if (parent_id := nodes[node_id].parent_id) is not None:
            children[parent_id].add(node_id)
    linked = await live_node_links(
        session, project, {node.id for node in effects.nodes_created}
    )
    nodes_preview = classify_nodes(effects, live, children, replaced, nodes, linked)
    removed = untouched_ids(nodes_preview)
    removed_set = set(removed)
    pieces_preview = classify_pieces(
        effects, live, children, replaced, removed_set, nodes
    )
    unplaced_ids = untouched_ids(pieces_preview)
    returning = [
        piece for piece in effects.pieces_placed if piece.node_id in unplaced_ids
    ]
    unplaced = plan_unplaced_restore(
        (node for node_id, node in live.items() if node_id not in removed_set),
        returning,
        reserved_orders(
            piece
            for record in history
            if record.row.undone_at is None
            for piece in record.effects.pieces_placed
        ),
    )
    cards_preview = await classify_cards(
        session,
        project,
        effects,
        [nodes[node_id] for node_id in (live.keys() | replaced.keys()) - removed_set],
    )
    keep_place = any(entry.status == "changed" for entry in nodes_preview)
    anchor = anchor_plan(current, history, live, keep_place, nodes)
    gap = (
        gap_plan(
            effects.gap_replaced,
            current.row.id,
            {
                node_id: node
                for node_id, node in live.items()
                if node_id not in removed_set
            },
            replaced,
            keep_place,
            nodes,
            history,
        )
        if effects.gap_replaced is not None
        else None
    )
    previews = nodes_preview + cards_preview + pieces_preview[::-1]
    if anchor is not None:
        previews.append(anchor.preview)
    if gap is not None:
        previews.append(gap.preview)
    kept = [entry.kept() for entry in previews if entry.status == "changed"]
    complete = (
        not kept
        and not unplaced.elsewhere
        and (anchor is None or not anchor.blocked_by_kept)
        and (gap is None or gap.outcome != "restored_elsewhere")
    )
    destination = None
    if gap is not None and gap.outcome in ("restored", "restored_elsewhere"):
        placement = gap.placement
        destination = GapDestination(
            unplaced=placement is None,
            parent_id=placement.parent_id if placement else None,
            after_id=placement.after_id if placement else None,
            before_id=placement.before_id if placement else None,
        )
    outcome = UndoOutcome(
        anchor=anchor.outcome if anchor else None,
        gap=gap.outcome if gap else None,
        gap_destination=destination,
        unplaced_elsewhere_node_ids=unplaced.elsewhere,
        complete=complete,
    )
    report = UndoReport(
        **outcome.model_dump(),
        removed_node_ids=removed,
        removed_entity_ids=untouched_ids(cards_preview),
        unplaced_node_ids=unplaced_ids,
        kept=kept,
    )
    return UndoPlan(
        UndoPreview(
            **outcome.model_dump(),
            effects=[entry for entry in previews if entry.id is not None],
            gap_parent=gap.parent if gap and gap.preview.id is not None else None,
        ),
        report,
        anchor,
        gap,
        unplaced,
    )


async def undo_adoption(
    session: AsyncSession, project: Project, adoption_id: UUID, request: UndoRequest
) -> UndoReport:
    repo = project_adoptions(session, project.owner_id, project.id)
    row = await repo.get(adoption_id)
    if row.undone_at is not None:
        raise AppError("assist.already_undone", 409)
    effects = AdoptionEffects.model_validate(row.effects)
    plan = await plan_undo(session, project, History(row, effects))
    report = plan.report
    if report.kept and not request.keep_edited:
        raise AppError(
            "assist.adoption_edited",
            409,
            {
                "kept": [
                    entry.model_dump(mode="json", exclude_none=True)
                    for entry in report.kept
                ],
                **plan.preview.model_dump(
                    mode="json",
                    include={
                        "anchor",
                        "gap",
                        "gap_destination",
                        "unplaced_elsewhere_node_ids",
                        "complete",
                    },
                ),
            },
        )

    outline = OutlineStore(session, project, locked=True)
    await outline.undo_remove_nodes(report.removed_node_ids[::-1])
    cards = EntityStore.from_project(session, project, locked=True)
    for card_id in report.removed_entity_ids:
        await cards.delete(card_id)
    before = {piece.node_id: piece for piece in effects.pieces_placed}
    await outline.assign_unplaced_orders(plan.unplaced.moved)
    for node_id in report.unplaced_node_ids:
        piece = before[node_id]
        await outline.undo_unplace(
            node_id,
            plan.unplaced.orders[node_id],
            None
            if node_id in plan.unplaced.elsewhere
            else piece.effective_revision_before,
        )
    if plan.anchor is not None and (restore := plan.anchor.restore) is not None:
        await outline.restore_anchor(
            restore.node_id, restore.state_before, restore.effective_revision_before
        )
    if plan.gap is not None and plan.gap.outcome in ("restored", "restored_elsewhere"):
        assert effects.gap_replaced is not None
        await outline.restore_gap(
            effects.gap_replaced.node_id,
            plan.gap.placement,
            elsewhere=plan.gap.outcome == "restored_elsewhere",
        )
    now = utc_now()
    await ProjectChildRepository(session, AssistItem, project, true()).update(
        row.item_id, state="open", updated_at=now
    )
    await repo.update(
        row.id,
        undone_at=now,
        undo_report=StoredUndoReport(
            schema_version=2, **report.model_dump()
        ).model_dump(mode="json"),
        updated_at=now,
    )
    return report
