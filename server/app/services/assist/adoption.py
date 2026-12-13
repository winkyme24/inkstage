from dataclasses import dataclass
from typing import Annotated, Literal, Self, cast
from unicodedata import normalize
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models import AssistAdoption, AssistItem, AssistRun, OutlineNode, Project
from app.services.assist.adoption_records import (
    AdoptionEffects,
    AnchorAlreadyFixed,
    AnchorFixed,
    Created,
    GapReplaced,
    Location,
    NodeCreated,
    already_adopted,
    project_adoptions,
)
from app.services.assist.arrange import ArrangeAdoption, apply_ordering
from app.services.assist.context import (
    Anchor,
    ordered_outline,
    surroundings,
    validate_anchor,
)
from app.services.assist.runs import project_runs, run_items
from app.services.assist.tools import NODE_BEAT_TOOLS, Fields
from app.services.entities import EntityStore
from app.services.entity_data import EntityContent, invalid_field
from app.services.outline import OutlineBranch, OutlineStore
from app.services.outline_data import (
    BulkNode,
    NodeContent,
    OutlinePatch,
    Placement,
    Title,
)
from app.services.scenes import live_node_links

type LocalCard = Annotated[str, Field(pattern=r"^new:(0|[1-9][0-9]*)$", max_length=6)]
NODE_TOOLS = NODE_BEAT_TOOLS | {"free_question"}
SPAN_TOOLS = {"free_question", "bridge", "enrich_cast", "import_outline"}


class AdoptionNode(NodeContent):
    entity_ids: list[UUID | LocalCard] = Field(default_factory=list, max_length=30)
    # Unresolved suggestion names are never stored as references.
    entity_names: list[Title] = Field(default_factory=list)
    children: list["AdoptionNode"] = Field(default_factory=list)

    def resolved(self, cards: dict[str, UUID], path: str) -> BulkNode:
        ids: list[UUID] = []
        for index, ref in enumerate(self.entity_ids):
            target = ref if isinstance(ref, UUID) else cards.get(ref)
            field = f"{path}.entity_ids.{index}"
            if target is None:
                raise invalid_field(field, "reference_missing")
            if target in ids:
                raise invalid_field(field, "value_error")
            ids.append(target)
        return BulkNode(
            **self.model_dump(exclude={"entity_ids", "entity_names", "children"}),
            entity_ids=ids,
            children=[
                child.resolved(cards, f"{path}.children.{index}")
                for index, child in enumerate(self.children)
            ],
        )


class Adoption(Fields):
    nodes: list[AdoptionNode] = Field(min_length=1)
    cards: list[EntityContent] = Field(default_factory=list, max_length=30)
    existing_card_id: UUID | None = None
    accept_changes: bool = False
    fix_anchor: bool = False

    @model_validator(mode="after")
    def limit_nodes(self) -> Self:
        pending = list(self.nodes)
        count = 0
        while pending:
            node = pending.pop()
            count += 1
            if count > 500:
                raise invalid_field("body.nodes", "assist_too_many_nodes")
            pending.extend(node.children)
        return self


@dataclass(frozen=True)
class AdoptionResult:
    item: AssistItem
    nodes: list[OutlineBranch]
    entity_ids: list[UUID]
    adoption: AssistAdoption


def check_context(
    anchor: Anchor,
    nodes: list[OutlineNode],
    manifest: dict[str, object],
    accept_changes: bool,
    *,
    tool: str,
) -> list[OutlineNode]:
    ordered = ordered_outline(nodes)
    try:
        validate_anchor(anchor, nodes)
    except AppError:
        raise AppError("assist.anchor_changed", 409) from None

    original = manifest.get("nodes")
    old_span = manifest.get("span")
    old_nearby = manifest.get("surroundings")
    if (
        not isinstance(original, dict)
        or not isinstance(old_span, list)
        or not isinstance(old_nearby, list)
    ):
        raise AppError("assist.not_adoptable", 409)
    nearby = surroundings(anchor, ordered, nodes, tool=tool)
    current = {str(node.id): node.effective_revision for node in nodes}
    anchors = {
        str(identifier)
        for identifier in (
            anchor.node_id,
            anchor.parent_id,
            anchor.after_id,
            anchor.before_id,
        )
        if identifier is not None
    }
    span = [str(node.id) for node in nearby.span]
    anchors.update(span)
    if span != old_span or any(current[key] != original.get(key) for key in anchors):
        raise AppError("assist.anchor_changed", 409)

    if not accept_changes:
        previous_ids = set(old_nearby) - anchors
        current_ids = {str(node.id) for node in nearby.nodes()} - anchors
        changed = sorted(
            key
            for key in current_ids & previous_ids
            if current[key] != original.get(key)
        )
        added = sorted(current_ids - previous_ids)
        removed = sorted(previous_ids - current_ids)
        if changed or added or removed:
            raise AppError(
                "assist.outline_changed",
                409,
                {"changed": changed, "added": added, "removed": removed},
            )
    return nearby.span


def landing(
    anchor: Anchor,
    span: list[OutlineNode],
    nodes: list[OutlineNode],
    fix_anchor: bool,
    *,
    tool: str,
    linked: set[UUID],
) -> tuple[Placement, OutlineNode | None]:
    anchored = next((node for node in nodes if node.id == anchor.node_id), None)
    candidate = anchored or (span[0] if len(span) == 1 else None)
    # A scene keeps its linked gap, even when the outline has no beats under it.
    replace = (
        candidate
        if candidate is not None
        and candidate.state == "open"
        and not candidate.pinned
        and candidate.id not in linked
        and not fix_anchor
        and tool not in NODE_BEAT_TOOLS
        and all(node.parent_id != candidate.id for node in nodes)
        else None
    )
    if anchored is not None:
        if anchored.position is None:
            raise invalid_field("body.parent_id", "outline_parent_unplaced")
        if replace is not None:
            return Placement(parent_id=replace.parent_id, before_id=replace.id), replace
        if (
            anchored.id in linked
            and anchored.state == "open"
            and all(node.parent_id != anchored.id for node in nodes)
            and tool not in NODE_BEAT_TOOLS
            and not fix_anchor
        ):
            return Placement(parent_id=anchored.parent_id, before_id=anchored.id), None
        return Placement(parent_id=anchored.id), None
    return (
        Placement(
            parent_id=anchor.parent_id,
            after_id=anchor.after_id,
            before_id=anchor.before_id if anchor.after_id is None else None,
        ),
        replace,
    )


async def adopt_item(
    session: AsyncSession,
    project: Project,
    run_id: UUID,
    item_id: UUID,
    data: Adoption | ArrangeAdoption,
) -> AdoptionResult:
    run = await project_runs(
        session, project.owner_id, project.id, include_erased=True
    ).get(run_id, for_update=True)
    items = run_items(session, run)
    item = await items.get(item_id)
    anchor = Anchor.model_validate(run.anchor)
    writable = (
        (anchor.kind == "node" and run.tool in NODE_TOOLS)
        or (anchor.kind == "span" and run.tool in SPAN_TOOLS)
        or (
            anchor.kind == "outline"
            and run.tool in {"import_outline", "enrich_cast", "arrange"}
        )
    )
    if (
        run.erased_at is not None
        or not item.content
        or run.status != "succeeded"
        or item.kind not in {"option", "proposal"}
        or not writable
    ):
        raise AppError("assist.not_adoptable", 409)

    store = OutlineStore(session, project, locked=True)
    repo = project_adoptions(session, project.owner_id, project.id)
    history = await repo.list(
        limit=1,
        extra=(AssistAdoption.item_id == item.id,),
        order_by=(AssistAdoption.undone_at.is_not(None),),
    )
    if history and history[0].undone_at is None:
        raise already_adopted(history[0])
    if not history and await store.has_origin(item.id):
        raise AppError("assist.already_adopted", 409)
    if run.tool == "arrange":
        if not isinstance(data, ArrangeAdoption):
            raise invalid_field("body.moves", "missing")
        nodes, effects = await apply_ordering(store, item.id, run.manifest, data)
    else:
        if not isinstance(data, Adoption):
            raise invalid_field("body.nodes", "missing")
        nodes, effects = await adopt_nodes(
            session, project, store, run, item, anchor, data
        )
    adoption = await repo.create(
        project_id=project.id,
        item_id=item.id,
        tool=run.tool,
        effects=effects.model_dump(mode="json"),
    )
    picked = await items.update(item.id, state="picked", updated_at=utc_now())
    return AdoptionResult(
        picked, nodes, [card.id for card in effects.cards_created], adoption
    )


def gap_effect(replaced: OutlineNode, nodes: list[OutlineNode]) -> GapReplaced:
    # The outline store returns nodes in sibling order, before any inserts here.
    siblings = [
        node.id
        for node in nodes
        if node.position is not None and node.parent_id == replaced.parent_id
    ]
    index = siblings.index(replaced.id)
    return GapReplaced(
        node_id=replaced.id,
        parent_id=replaced.parent_id,
        previous_sibling_id=siblings[index - 1] if index else None,
        next_sibling_id=siblings[index + 1] if index + 1 < len(siblings) else None,
    )


async def adopt_nodes(
    session: AsyncSession,
    project: Project,
    store: OutlineStore,
    run: AssistRun,
    item: AssistItem,
    anchor: Anchor,
    data: Adoption,
) -> tuple[list[OutlineBranch], AdoptionEffects]:
    nodes = await store.list_nodes()
    span = check_context(
        anchor, nodes, run.manifest, data.accept_changes, tool=run.tool
    )
    candidates = {
        value
        for value in (anchor.node_id, span[0].id if len(span) == 1 else None)
        if value is not None
    }
    linked = await live_node_links(session, project, candidates)
    placement, replaced = landing(
        anchor, span, nodes, data.fix_anchor, tool=run.tool, linked=linked
    )
    effects = AdoptionEffects(schema_version=2)
    if replaced is not None:
        effects.gap_replaced = gap_effect(replaced, nodes)

    if data.fix_anchor:
        if anchor.node_id is None:
            raise invalid_field("body.fix_anchor", "assist_anchor_shape")
        anchored = await store.get(anchor.node_id)
        state_before, revision_before = anchored.state, anchored.effective_revision
        if state_before == "open" or state_before == "rough":
            fixed = await store.update(anchored.id, OutlinePatch(state="fixed"))
            effects.anchor_fix = AnchorFixed(
                node_id=fixed.id,
                state_before=cast(Literal["open", "rough"], state_before),
                effective_revision_before=revision_before,
                revision_after=fixed.revision,
            )
        else:
            effects.anchor_fix = AnchorAlreadyFixed(
                node_id=anchored.id, revision_after=anchored.effective_revision
            )

    unplaced = run.tool == "enrich_cast" and anchor.kind == "outline"
    if run.tool == "enrich_cast" and len(data.cards) + bool(data.existing_card_id) != 1:
        raise invalid_field("body.cards", "assist_figure_card_required")
    if data.existing_card_id and run.tool != "enrich_cast":
        raise invalid_field("body.existing_card_id", "value_error")
    if data.cards and not item.content.get("cards"):
        raise invalid_field("body.cards", "assist_cards_not_proposed")
    card_store = EntityStore.from_project(session, project, locked=True)
    existing = None
    if data.existing_card_id:
        existing = await card_store.get(data.existing_card_id)
        if existing.kind != item.content.get("kind"):
            raise invalid_field("body.existing_card_id", "reference_kind")
    if run.tool == "enrich_cast" and data.cards:
        proposal = data.cards[0]
        names = {
            normalize("NFKC", value).strip().casefold()
            for value in (proposal.name, *proposal.aliases)
        }
        offset = 0
        while True:
            page = await card_store.list_entities(proposal.kind, None, offset, 100)
            matches = [
                str(card.id)
                for card in page
                if names.intersection(
                    normalize("NFKC", value).strip().casefold()
                    for value in (card.name, *card.aliases)
                )
            ]
            if matches:
                raise AppError("assist.figure_card_exists", 409, {"card_ids": matches})
            if len(page) < 100:
                break
            offset += len(page)
    cards = [await card_store.create(card) for card in data.cards]
    effects.cards_created = [
        Created(id=card.id, revision=card.revision) for card in cards
    ]
    card_ids = {f"new:{index}": card.id for index, card in enumerate(cards)}
    if existing:
        card_ids["new:0"] = existing.id
    prepared = [
        node.resolved(card_ids, f"body.nodes.{index}")
        for index, node in enumerate(data.nodes)
    ]
    created = await store.create_tree(
        prepared, placement, origin_item_id=item.id, unplaced=unplaced
    )
    if replaced is not None:
        await store.delete(replaced.id, for_adoption=True)
    effects.nodes_created = [
        NodeCreated(
            id=node.id,
            revision=node.revision,
            location=Location(parent_id=node.parent_id, position=node.position),
        )
        for branch in created
        for node in branch.walk()
    ]
    return created, effects
