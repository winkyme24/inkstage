import json
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.base import ordered_uuids
from app.db.models import Idea, Project, ProjectRule
from app.services.bundle_data import (
    FORMAT,
    FORMAT_VERSION,
    Bundle,
    BundleEntity,
    BundleNode,
    BundleRevision,
    DroppedReference,
    ImportResult,
)
from app.services.bundle_layouts import import_layouts
from app.services.bundle_scenes import import_scenes
from app.services.entities import EntityStore, references, replace_entity_links
from app.services.entity_data import (
    EntityContent,
    EntityData,
    EntityKind,
    PlaceData,
    entity_validation_error,
    invalid_field,
)
from app.services.outline import POSITION_GAP, NewOutlineNode, OutlineStore
from app.services.outline_data import MAX_DEPTH, NodeFields
from app.services.output_layouts import OutputLayouts
from app.services.project_settings import ProjectSettings
from app.services.projects import ProjectChildRepository, project_repository
from app.services.scene_data import Writing
from app.services.scenes import SceneStore


def parse_bundle(payload: bytes | bytearray) -> Bundle:
    try:
        data = json.loads(payload)
    except (ValueError, RecursionError):
        raise invalid_field("body", "json_invalid") from None
    if isinstance(data, dict) and data.get("format") == FORMAT:
        version = data.get("format_version")
        if type(version) is int and version > FORMAT_VERSION:
            raise AppError(
                "import.unsupported_version", 422, {"supported": FORMAT_VERSION}
            )
        if isinstance(data.get("settings"), dict):
            data["settings"] = ProjectSettings.upgrade(data["settings"])
    try:
        return Bundle.model_validate(data)
    except ValidationError as exc:
        raise entity_validation_error(exc, "body") from None


@contextmanager
def bundle_path(path: str) -> Iterator[None]:
    try:
        yield
    except AppError as exc:
        if exc.code != "validation_failed":
            raise
        errors = exc.params["errors"]
        assert isinstance(errors, list)
        raise AppError(
            "validation_failed",
            422,
            {
                "errors": [
                    {
                        "field": path + value["field"].removeprefix("body"),
                        "type": value["type"],
                    }
                    for value in errors
                ]
            },
        ) from None


def validate_unique_ids(bundle: Bundle) -> None:
    seen: set[UUID] = set()
    for group in (
        "rules",
        "entities",
        "entity_revisions",
        "outline_nodes",
        "ideas",
        "scenes",
        "layouts",
    ):
        for index, row in enumerate(getattr(bundle, group) or []):
            if row.id in seen:
                raise invalid_field(f"body.{group}.{index}.id", "duplicate_id")
            seen.add(row.id)
    for index, scene in enumerate(bundle.scenes):
        for offset, version in enumerate(scene.versions):
            if version.id in seen:
                raise invalid_field(
                    f"body.scenes.{index}.versions.{offset}.id", "duplicate_id"
                )
            seen.add(version.id)
        for identifier in scene.erased_source_ids:
            if identifier in seen:
                raise invalid_field(
                    f"body.scenes.{index}.erased_source_ids", "duplicate_id"
                )
            seen.add(identifier)


class Remap:
    def __init__(self, bundle: Bundle) -> None:
        self.entity_ids = dict(
            zip(
                (entity.id for entity in bundle.entities),
                ordered_uuids(len(bundle.entities)),
                strict=True,
            )
        )
        self.dropped: list[DroppedReference] = []

    def reference(
        self,
        mapping: dict[UUID, UUID],
        record: UUID,
        field: str,
        target: UUID,
    ) -> UUID | None:
        if target not in mapping:
            self.dropped.append(
                DroppedReference(record=record, field=field, target=target)
            )
        return mapping.get(target)

    def entity(
        self, content: EntityContent, identifier: UUID, path: str
    ) -> EntityContent:
        with bundle_path(path):
            data = content.validated_data()
        remapped = replace_entity_links(
            data,
            lambda target, field: self.reference(
                self.entity_ids,
                identifier,
                f"data.{field}",
                target,
            ),
        )
        return content.model_copy(update={"data": remapped.model_dump(mode="json")})


def current_content(record: BundleEntity) -> EntityContent:
    return EntityContent.model_validate(record.model_dump(exclude={"id", "created_at"}))


def validate_place_tree(entities: list[tuple[UUID, EntityContent]]) -> None:
    parents: dict[UUID, UUID | None] = {}
    indexes: dict[UUID, int] = {}
    for index, (identifier, content) in enumerate(entities):
        if content.kind == "place":
            data = content.validated_data()
            assert isinstance(data, PlaceData)
            parents[identifier] = data.parent_place_id
            indexes[identifier] = index
    checked: set[UUID] = set()
    for identifier in parents:
        current: UUID | None = identifier
        path: set[UUID] = set()
        while current is not None and current in parents and current not in checked:
            if current in path:
                raise invalid_field(
                    f"body.entities.{indexes[current]}.data.parent_place_id",
                    "reference_cycle",
                )
            path.add(current)
            current = parents[current]
        checked.update(path)


def history_groups(bundle: Bundle) -> dict[UUID, list[tuple[int, BundleRevision]]]:
    known = {entity.id for entity in bundle.entities}
    groups: dict[UUID, list[tuple[int, BundleRevision]]] = defaultdict(list)
    for index, entry in enumerate(bundle.entity_revisions or []):
        if entry.entity_id not in known:
            raise invalid_field(
                f"body.entity_revisions.{index}.entity_id", "reference_missing"
            )
        groups[entry.entity_id].append((index, entry))
    for entries in groups.values():
        entries.sort(key=lambda pair: pair[1].revision)
        for number, (index, entry) in enumerate(entries, 1):
            if number != entry.revision:
                raise invalid_field(
                    f"body.entity_revisions.{index}.revision", "invalid_revision_order"
                )
    return groups


async def import_entities(
    store: EntityStore,
    bundle: Bundle,
    remap: Remap,
) -> int:
    groups = history_groups(bundle)
    entries = [
        remap.entity(current_content(record), record.id, f"body.entities.{index}")
        for index, record in enumerate(bundle.entities)
    ]
    validate_place_tree(
        [
            (remap.entity_ids[record.id], entry)
            for record, entry in zip(bundle.entities, entries, strict=True)
        ]
    )

    # Preallocate and stage every card before resolving references. Characters can
    # point forward, to one another, or to themselves in an existing project.
    rows = await store.stage_import(
        (
            remap.entity_ids[record.id],
            content,
            max(1, len(groups[record.id])),
            record.created_at,
        )
        for record, content in zip(bundle.entities, entries, strict=True)
    )
    kinds = {row.id: entry.kind for row, entry in zip(rows, entries, strict=True)}

    history: list[tuple[UUID, EntityContent, int, str | None, datetime | None]] = []
    for index, (record, entity, content) in enumerate(
        zip(bundle.entities, rows, entries, strict=True)
    ):
        path = f"body.entities.{index}"
        revisions = groups[record.id]
        with bundle_path(path):
            validate_import_references(content.validated_data(), kinds)
        if not revisions:
            history.append((entity.id, content, 1, None, record.created_at))
            continue
        for revision_index, revision in revisions:
            revision_path = f"body.entity_revisions.{revision_index}"
            if revision.snapshot.kind != content.kind:
                raise invalid_field(f"{revision_path}.snapshot.kind", "immutable")
            snapshot = remap.entity(
                revision.snapshot, revision.id, f"{revision_path}.snapshot"
            )
            if revision.revision == entity.revision and snapshot != content:
                raise invalid_field(
                    f"{revision_path}.snapshot", "current_snapshot_mismatch"
                )
            historical_data = snapshot.validated_data()
            with bundle_path(f"{revision_path}.snapshot"):
                if (
                    isinstance(historical_data, PlaceData)
                    and historical_data.parent_place_id == entity.id
                ):
                    raise invalid_field("body.data.parent_place_id", "reference_cycle")
                validate_import_references(historical_data, kinds)
            history.append(
                (
                    entity.id,
                    snapshot,
                    revision.revision,
                    revision.note,
                    revision.created_at,
                )
            )
    await store.add_import_revisions(history)
    return len(history)


def validate_import_references(data: EntityData, kinds: dict[UUID, EntityKind]) -> None:
    # Remapping targets the staged cards of this fresh project exclusively.
    for reference in references(data):
        path = f"body.data.{reference.field}"
        kind = kinds.get(reference.id)
        if kind is None:
            raise invalid_field(path, "reference_missing")
        if kind not in reference.kinds:
            raise invalid_field(path, "reference_kind")


async def import_outline(
    store: OutlineStore,
    nodes: list[BundleNode],
    remap: Remap,
) -> dict[UUID, UUID]:
    indexes = {node.id: index for index, node in enumerate(nodes)}
    by_id = {node.id: node for node in nodes}
    children: dict[UUID | None, list[BundleNode]] = defaultdict(list)
    unplaced: list[BundleNode] = []
    kept_ids = {identifier: identifier for identifier in indexes}
    for index, node in enumerate(nodes):
        parent = node.parent_id
        if parent is not None:
            if node.position is None:
                raise invalid_field(
                    f"body.outline_nodes.{index}.parent_id",
                    "outline_placement_conflict",
                )
            parent = remap.reference(kept_ids, node.id, "parent_id", parent)
            if parent is not None and by_id[parent].position is None:
                raise invalid_field(
                    f"body.outline_nodes.{index}.parent_id", "outline_parent_unplaced"
                )
        if node.position is None:
            unplaced.append(node)
        else:
            children[parent].append(node)
    for siblings in children.values():
        siblings.sort(key=lambda node: (node.position or 0, indexes[node.id]))

    inserted: dict[UUID, UUID] = {}
    planned: list[NewOutlineNode] = []

    def add(
        node: BundleNode,
        parent: UUID | None,
        position: int | None,
        depth: int,
        *,
        unplaced_order: int | None = None,
    ) -> None:
        index = indexes[node.id]
        path = f"body.outline_nodes.{index}"
        if depth > MAX_DEPTH:
            raise invalid_field(path + ".parent_id", "outline_too_deep")
        references = [
            resolved
            for i, target in enumerate(node.entity_ids)
            if (
                resolved := remap.reference(
                    remap.entity_ids, node.id, f"entity_ids.{i}", target
                )
            )
            is not None
        ]
        data = NodeFields(
            title=node.title,
            body=node.body,
            purpose=node.purpose,
            state=node.state,
            pinned=node.pinned,
            entity_ids=references,
        )
        row = NewOutlineNode(
            data,
            parent,
            position,
            path,
            created_at=node.created_at,
            unplaced_order=unplaced_order,
        )
        planned.append(row)
        inserted[node.id] = row.id
        for order, child in enumerate(children.get(node.id, []), 1):
            add(child, row.id, order * POSITION_GAP, depth + 1)

    for order, node in enumerate(children[None], 1):
        add(node, None, order * POSITION_GAP, 1)
    for order, node in enumerate(unplaced, 1):
        add(node, None, None, 1, unplaced_order=order * POSITION_GAP)
    for index, node in enumerate(nodes):
        if node.id not in inserted:
            raise invalid_field(
                f"body.outline_nodes.{index}.parent_id", "outline_cycle"
            )
    await store.create_imported(planned)
    return inserted


async def import_project(
    session: AsyncSession,
    owner: UUID,
    bundle: Bundle,
    *,
    name: str | None,
) -> ImportResult:
    validate_unique_ids(bundle)
    remap = Remap(bundle)
    project: Project = await project_repository(session, owner).create(
        name=name if name is not None else bundle.project.name,
        writing_language=bundle.project.writing_language,
        settings=(bundle.settings or ProjectSettings()).model_dump(mode="json"),
        writing=(bundle.writing or Writing())
        .model_copy(update={"revision": 1})
        .model_dump(mode="json"),
    )
    # This row was inserted by the enclosing write transaction and cannot be
    # changed by another writer until that transaction has committed.
    rules = ProjectChildRepository(
        session, ProjectRule, project, ProjectRule.deleted_at.is_(None)
    )
    await rules.create_many(
        [
            {
                "text": row.text,
                "applies_to": row.applies_to,
                "created_at": row.created_at,
            }
            for row in bundle.rules
        ]
    )
    revision_count = await import_entities(
        EntityStore.from_project(session, project, locked=True), bundle, remap
    )
    node_ids = await import_outline(
        OutlineStore(session, project, locked=True), bundle.outline_nodes, remap
    )
    ideas = ProjectChildRepository(session, Idea, project, Idea.deleted_at.is_(None))
    await ideas.create_many(
        [
            {
                "text": idea.text,
                "tags": idea.tags,
                "status": idea.status,
                "created_at": idea.created_at,
            }
            for idea in bundle.ideas
        ]
    )
    scene_ids: dict[UUID, UUID] = {}
    scene_counts = await import_scenes(
        SceneStore(session, project),
        bundle.scenes,
        remap.entity_ids,
        {row.id: row.kind for row in bundle.entities},
        node_ids,
        remap.dropped,
        scene_ids,
    )
    await import_layouts(
        OutputLayouts(session, project), bundle.layouts, scene_ids, remap.dropped
    )
    if bundle.format_version < 3:
        scene_counts.pop("scene_adaptations")
    return ImportResult(
        project_id=project.id,
        counts={
            "rules": len(bundle.rules),
            "entities": len(bundle.entities),
            "entity_revisions": revision_count,
            "outline_nodes": len(bundle.outline_nodes),
            "ideas": len(bundle.ideas),
            **(scene_counts if bundle.format_version >= 2 else {}),
            **(
                {"output_layouts": len(bundle.layouts)}
                if bundle.format_version >= 3
                else {}
            ),
        },
        dropped_references=remap.dropped,
    )
