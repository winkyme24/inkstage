from dataclasses import dataclass
from typing import Annotated, Self
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models import AssistItem, OutlineNode, Project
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

type LocalCard = Annotated[str, Field(pattern=r"^new:(0|[1-9][0-9]*)$", max_length=6)]
NODE_TOOLS = {"free_question", "justify", "flesh_out", "ground_emotion"}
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
    current = {str(node.id): node.revision for node in nodes}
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
) -> tuple[Placement, OutlineNode | None]:
    anchored = next((node for node in nodes if node.id == anchor.node_id), None)
    candidate = anchored or (span[0] if len(span) == 1 else None)
    # Replacing a leaf gap cannot delete any of the author's existing beats.
    replace = (
        candidate
        if candidate is not None
        and candidate.state == "open"
        and not candidate.pinned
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
    if await store.has_origin(item.id):
        raise AppError("assist.already_adopted", 409)
    if run.tool == "arrange":
        if not isinstance(data, ArrangeAdoption):
            raise invalid_field("body.moves", "missing")
        if item.state == "picked":
            raise AppError("assist.already_adopted", 409)
        arranged = await apply_ordering(store, item.id, run.manifest, data)
        picked = await items.update(item.id, state="picked", updated_at=utc_now())
        return AdoptionResult(picked, arranged, [])
    if not isinstance(data, Adoption):
        raise invalid_field("body.nodes", "missing")

    nodes = await store.list_nodes()
    span = check_context(
        anchor, nodes, run.manifest, data.accept_changes, tool=run.tool
    )
    placement, replaced = landing(anchor, span, nodes, data.fix_anchor, tool=run.tool)

    if data.fix_anchor:
        if anchor.node_id is None:
            raise invalid_field("body.fix_anchor", "assist_anchor_shape")
        anchored = await store.get(anchor.node_id)
        if anchored.state in {"open", "rough"}:
            await store.update(anchored.id, OutlinePatch(state="fixed"))

    unplaced = run.tool == "enrich_cast" and anchor.kind == "outline"
    if run.tool == "enrich_cast" and len(data.cards) != 1:
        raise invalid_field("body.cards", "assist_figure_card_required")
    if data.cards and not item.content.get("cards"):
        raise invalid_field("body.cards", "assist_cards_not_proposed")
    card_store = EntityStore.from_project(session, project, locked=True)
    new_ids = [(await card_store.create(card)).id for card in data.cards]
    card_ids = {f"new:{index}": identifier for index, identifier in enumerate(new_ids)}
    prepared = [
        node.resolved(card_ids, f"body.nodes.{index}")
        for index, node in enumerate(data.nodes)
    ]
    created = await store.create_tree(
        prepared, placement, origin_item_id=item.id, unplaced=unplaced
    )
    if replaced is not None:
        await store.delete(replaced.id)
    picked = await items.update(item.id, state="picked", updated_at=utc_now())
    return AdoptionResult(picked, created, new_ids)
