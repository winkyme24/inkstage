import json
from collections.abc import Iterator
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Self
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import ColumnElement, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.types import Message
from app.db.models import AssistRun, Entity, Idea, OutlineNode, Project, ProjectRule
from app.services.assist.arrange import placed_parents
from app.services.assist.tools import NODE_BEAT_TOOLS, TOOLS, AnchorKind, Fields
from app.services.entity_data import character_brief, invalid_field
from app.services.outline import OutlineBranch, OutlineStore, outline_tree
from app.services.outline_data import MAX_BULK_NODES, MAX_DEPTH
from app.services.project_settings import ProjectSettings
from app.services.projects import ProjectChildRepository
from app.services.scenes import scene_repository

SPAN_FIELDS = {"parent_id", "after_id", "before_id"}
MAX_ARRANGE_HERE = 200
MAX_ARRANGE_FIXED = 20


class Anchor(Fields):
    scene_id: UUID | None = None
    scene_ids: list[UUID] = Field(default_factory=list, max_length=10)
    node_id: UUID | None = None
    parent_id: UUID | None = None
    after_id: UUID | None = None
    before_id: UUID | None = None

    @model_validator(mode="after")
    def valid_shape(self) -> Self:
        if "scene_ids" in self.model_fields_set and (
            self.model_fields_set != {"scene_ids"}
            or not self.scene_ids
            or len(set(self.scene_ids)) != len(self.scene_ids)
        ):
            raise invalid_field("body.anchor.scene_ids", "assist_anchor_shape")
        if "scene_id" in self.model_fields_set and (
            self.scene_id is None or self.model_fields_set != {"scene_id"}
        ):
            raise invalid_field("body.anchor.scene_id", "assist_anchor_shape")
        if "node_id" in self.model_fields_set and (
            self.node_id is None or self.model_fields_set & SPAN_FIELDS
        ):
            raise invalid_field("body.anchor.node_id", "assist_anchor_shape")
        return self

    @property
    def kind(self) -> AnchorKind:
        if self.scene_id is not None or self.scene_ids:
            return "scene"
        if self.node_id is not None:
            return "node"
        return "span" if self.model_fields_set else "outline"


def run_scene_filter(scene_id: UUID) -> ColumnElement[bool]:
    return or_(
        AssistRun.anchor["scene_id"].as_string() == str(scene_id),
        AssistRun.anchor["scene_ids"].as_string().contains(f'"{scene_id}"'),
    )


def anchored_scene_ids(anchor: dict[str, object]) -> list[str]:
    values = anchor.get("scene_ids", [anchor.get("scene_id")])
    if isinstance(values, list):
        return [value for value in values if isinstance(value, str)]
    return []


async def validate_scene_anchor(
    session: AsyncSession, project: Project, scene_id: UUID
) -> None:
    await scene_repository(session, project).get(scene_id)


def entities(session: AsyncSession, project: Project) -> ProjectChildRepository[Entity]:
    return ProjectChildRepository(session, Entity, project, Entity.deleted_at.is_(None))


def validate_anchor(anchor: Anchor, nodes: list[OutlineNode]) -> None:
    live = {node.id: node for node in nodes}
    for field in ("node_id", "parent_id", "after_id", "before_id"):
        identifier = getattr(anchor, field)
        if identifier is None:
            continue
        node = live.get(identifier)
        if (
            node is None
            or (field != "node_id" and node.position is None)
            or (
                field in {"after_id", "before_id"}
                and node.parent_id != anchor.parent_id
            )
        ):
            raise invalid_field(f"body.anchor.{field}", "reference_missing")
    if anchor.after_id is not None and anchor.before_id is not None:
        after, before = live[anchor.after_id], live[anchor.before_id]
        assert after.position is not None and before.position is not None
        if (after.position, after.id) >= (before.position, before.id):
            raise invalid_field("body.anchor.before_id", "assist_anchor_order")


def walk(branch: OutlineBranch, level: int = 0) -> Iterator[tuple[OutlineNode, int]]:
    yield branch.node, level
    for child in branch.children:
        yield from walk(child, level + 1)


@dataclass(frozen=True)
class Surroundings:
    upstream: list[OutlineNode]
    here: list[OutlineNode]
    downstream: list[OutlineNode]
    ancestors: list[OutlineNode]
    span: list[OutlineNode]
    placed: list[OutlineNode] = dataclass_field(default_factory=list)

    def nodes(self) -> Iterator[OutlineNode]:
        yield from self.upstream
        yield from self.here
        yield from self.downstream
        yield from self.ancestors
        yield from self.placed


def arrange_surroundings(
    tree: list[tuple[OutlineNode, int]], unplaced: list[OutlineBranch]
) -> Surroundings:
    fixed = [node for node, _ in tree if node.state == "fixed" and not node.pinned]
    if len(fixed) > MAX_ARRANGE_FIXED:
        # Sample the full range, including the first and last fixed nodes.
        last = len(fixed) - 1
        fixed = [
            fixed[index * last // (MAX_ARRANGE_FIXED - 1)]
            for index in range(MAX_ARRANGE_FIXED)
        ]
    fixed_ids = {node.id for node in fixed}
    placed = [node for node, _ in tree if node.pinned or node.id in fixed_ids]
    here = [branch.node for branch in unplaced[:MAX_ARRANGE_HERE]]
    return Surroundings([], here, [], [], [], placed=placed)


def surroundings(
    anchor: Anchor,
    tree: list[tuple[OutlineNode, int]],
    nodes: list[OutlineNode],
    *,
    tool: str,
) -> Surroundings:
    if anchor.kind == "outline":
        if tool == "stress_test":
            here = [node for node, _ in tree[:MAX_BULK_NODES]]
            return Surroundings([], here, [], [], [])
        return Surroundings([], [], [], [], [])
    indexed = {node.id: i for i, (node, _) in enumerate(tree)}
    live = {node.id: node for node in nodes}

    def end_of_subtree(index: int) -> int:
        depth = tree[index][1]
        end = index + 1
        while end < len(tree) and tree[end][1] > depth:
            end += 1
        return end

    span: list[OutlineNode] = []
    parent = anchor.parent_id
    if anchor.node_id is not None:
        node = live[anchor.node_id]
        if node.position is None:
            return Surroundings([], [node], [], [], [])
        start = indexed[node.id]
        end = start + 1
        here = [node]
        if tool in NODE_BEAT_TOOLS:
            here.extend(child for child, _ in tree if child.parent_id == node.id)
        parent = node.parent_id
    elif tool == "stress_test":
        start = 0 if parent is None else indexed[parent] + 1
        end = len(tree) if parent is None else end_of_subtree(indexed[parent])
        if anchor.after_id is not None:
            start = end_of_subtree(indexed[anchor.after_id])
        if anchor.before_id is not None:
            end = indexed[anchor.before_id]
        here = [node for node, _ in tree[start:end]]
        span = [node for node in here if node.parent_id == parent]
    else:
        start = end = len(tree)
        if anchor.after_id is not None:
            start = end_of_subtree(indexed[anchor.after_id])
            end = start
        if anchor.before_id is not None:
            end = indexed[anchor.before_id]
            if anchor.after_id is None:
                start = end
            else:
                span = [node for node, _ in tree[start:end] if node.parent_id == parent]
        if anchor.after_id is None and anchor.before_id is None and parent is not None:
            start = end = end_of_subtree(indexed[parent])
        here = span
        if tool in {"bridge", "enrich_cast"}:
            here = [
                *([live[anchor.after_id]] if anchor.after_id is not None else []),
                *span,
                *([live[anchor.before_id]] if anchor.before_id is not None else []),
            ]

    ancestors: list[OutlineNode] = []
    while parent is not None:
        ancestor = live[parent]
        ancestors.append(ancestor)
        parent = ancestor.parent_id
    here_ids = {node.id for node in here}
    excluded_upstream = here_ids | {node.id for node in ancestors}
    upstream = [node for node, _ in tree[:start] if node.id not in excluded_upstream][
        -20:
    ]
    downstream = []
    fixed = 0
    for node, _ in tree[end:]:
        if node.id in here_ids:
            continue
        if node.pinned or (node.state == "fixed" and fixed < 20):
            downstream.append(node)
        fixed += int(node.state == "fixed")
    return Surroundings(upstream, here, downstream, ancestors, span)


def ordered_outline(nodes: list[OutlineNode]) -> list[tuple[OutlineNode, int]]:
    roots, _ = outline_tree(nodes)
    return [entry for root in roots for entry in walk(root)]


def import_depth(anchor: Anchor, tree: list[tuple[OutlineNode, int]]) -> int:
    if anchor.parent_id is None:
        return MAX_DEPTH
    for node, depth in tree:
        if node.id == anchor.parent_id:
            remaining = MAX_DEPTH - depth - 1
            if remaining <= 0:
                raise invalid_field("body.anchor.parent_id", "outline_too_deep")
            return remaining
    raise invalid_field("body.anchor.parent_id", "reference_missing")


def material(label: str, value: object, *, cache: bool = False) -> Message:
    # A JSON value keeps embedded newlines and delimiter-like text inside the data.
    return Message(
        role="user",
        content=f"{label}\n{json.dumps(value, ensure_ascii=False)}",
        cache=cache,
    )


def full_node(node: OutlineNode) -> dict[str, object]:
    return {
        "id": str(node.id),
        "title": node.title,
        "body": node.body,
        "purpose": node.purpose,
        "state": node.state,
        "pinned": node.pinned,
    }


def card(entity: Entity) -> dict[str, object]:
    data = entity.data
    if entity.kind == "character":
        data = character_brief(entity, "writer").model_dump(mode="json")
    return {
        "id": str(entity.id),
        "kind": entity.kind,
        "name": entity.name,
        "aliases": entity.aliases,
        "summary": entity.summary,
        "data": data,
        "sources": entity.sources,
        "provenance": entity.provenance,
        "secret": entity.secret,
    }


async def assemble_context(
    session: AsyncSession, project: Project, run: AssistRun
) -> tuple[list[Message], dict[str, object]]:
    settings = ProjectSettings.from_storage(project.settings)
    tool = TOOLS[run.tool]
    tool_rules = tool.rules
    rule_filters = (
        ()
        if tool_rules == "all"
        else (
            ProjectRule.applies_to.is_(None) | ProjectRule.applies_to.in_(tool_rules),
        )
    )
    rules = await ProjectChildRepository(
        session, ProjectRule, project, ProjectRule.deleted_at.is_(None)
    ).list(limit=None, extra=rule_filters)
    nodes = await OutlineStore(session, project).list_nodes()
    anchor = Anchor.model_validate(run.anchor)
    roots, unplaced = outline_tree(nodes)
    validate_anchor(anchor, nodes)
    ordered = [entry for root in roots for entry in walk(root)]
    nearby = (
        arrange_surroundings(ordered, unplaced)
        if run.tool == "arrange"
        else surroundings(anchor, ordered, nodes, tool=run.tool)
    )
    placed_context = (
        {"placed": [full_node(node) for node in nearby.placed]}
        if run.tool == "arrange"
        else {"downstream": [full_node(node) for node in nearby.downstream]}
    )
    depth = import_depth(anchor, ordered) if run.tool == "import_outline" else None
    raw_selected = run.input.get("entity_ids", [])
    assert isinstance(raw_selected, list)
    identifiers = [UUID(identifier) for identifier in raw_selected]
    auto_context = run.options.get("auto_context", True)
    ideas = (
        await ProjectChildRepository(
            session, Idea, project, Idea.deleted_at.is_(None)
        ).list(
            limit=100,
            extra=(Idea.status != "discarded",),
            order_by=(Idea.created_at.desc(), Idea.id.desc()),
        )
        if run.tool == "arrange" and auto_context
        else None
    )
    pasted = ""
    if auto_context:
        identifiers.extend(
            UUID(identifier)
            for node in nearby.nodes()
            for identifier in node.entity_ids
        )
        text = run.input.get("text")
        if isinstance(text, str):
            pasted = text.casefold()
    catalog = entities(session, project)
    roster = (
        await catalog.list(
            limit=300, extra=(Entity.kind.in_(("character", "faction")),)
        )
        if tool.roster
        else []
    )
    # Bound parameter count is limited on SQLite.
    filters = (
        (Entity.id.in_(identifiers),) if not pasted and len(identifiers) <= 900 else ()
    )
    by_id = {
        entity.id: entity for entity in await catalog.list(limit=None, extra=filters)
    }
    if pasted:
        identifiers.extend(
            entity.id
            for entity in by_id.values()
            if any(
                name and name.casefold() in pasted
                for name in [entity.name, *entity.aliases]
            )
        )
    cards: list[dict[str, object]] = []
    sent_entities: dict[str, int] = {}
    size = len(json.dumps(cards))
    for identifier in dict.fromkeys(identifiers):
        entity = by_id.get(identifier)
        if entity is None:
            continue
        data = card(entity)
        added = len(json.dumps(data, ensure_ascii=False)) + (2 if cards else 0)
        if size + added > 24000:
            continue
        cards.append(data)
        sent_entities[str(identifier)] = entity.revision
        size += added
        if len(cards) == 20:
            break

    def map_line(node: OutlineNode, level: int) -> str:
        pin = ", pinned" if node.pinned else ""
        return f"{'  ' * level}{node.id} [{node.state}{pin}] {node.title}"

    # With a single end, the same node can anchor either side of the crossing.
    place = (
        {"place": anchor.model_dump(mode="json", exclude_defaults=True)}
        if run.tool == "bridge"
        and (anchor.after_id is None or anchor.before_id is None)
        else {}
    )
    messages = [
        material(
            "PROJECT",
            {
                "writing_language": project.writing_language,
                "theme": settings.theme,
                "genres": settings.genres,
                "genre_other": settings.genre_other,
                "rigour": settings.rigour.model_dump(),
            },
        ),
        # Cache RULES with PROJECT as its prefix to leave room for the system block.
        material(
            "RULES",
            [{"id": str(rule.id), "text": rule.text} for rule in rules],
            cache=True,
        ),
        material(
            "OUTLINE",
            {
                "tree": [map_line(node, level) for node, level in ordered],
                "unplaced": [map_line(branch.node, 0) for branch in unplaced],
            },
            cache=True,
        ),
        # ROSTER's cache breakpoint also covers CAST, within Claude's four blocks.
        material("CAST", cards, cache=not tool.roster),
        *(
            [
                material(
                    "ROSTER",
                    [
                        {
                            "name": entity.name,
                            "kind": entity.kind,
                            "aliases": entity.aliases,
                            "summary": (entity.summary or "")[:120],
                        }
                        for entity in roster
                    ],
                    cache=True,
                )
            ]
            if tool.roster
            else []
        ),
        material(
            "SURROUNDINGS",
            {
                "upstream": [full_node(node) for node in nearby.upstream],
                "here": [full_node(node) for node in nearby.here],
                **placed_context,
                "ancestors": [full_node(node) for node in nearby.ancestors],
                **place,
            },
        ),
        *(
            [
                material(
                    "IDEAS",
                    [
                        {"id": str(idea.id), "text": idea.text[:300], "tags": idea.tags}
                        for idea in ideas
                    ],
                )
            ]
            if ideas is not None
            else []
        ),
        material(
            "AUTHOR TEXT",
            {key: value for key, value in run.input.items() if key != "entity_ids"},
        ),
    ]
    return messages, {
        "nodes": {str(node.id): node.effective_revision for node in nodes},
        **({"placed": placed_parents(nodes)} if run.tool == "arrange" else {}),
        **({"ideas": [str(idea.id) for idea in ideas]} if ideas is not None else {}),
        "surroundings": [str(node.id) for node in nearby.nodes()],
        "span": [str(node.id) for node in nearby.span],
        "entities": sent_entities,
        **(
            {"roster": {str(entity.id): entity.revision for entity in roster}}
            if tool.roster
            else {}
        ),
        "rules": [str(rule.id) for rule in rules],
        **({"import_depth": depth} if depth is not None else {}),
        "prompts": {},
        "steps": [],
    }
