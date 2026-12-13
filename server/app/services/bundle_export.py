from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.user_text import STORED_TEXT
from app.db.base import utc_now
from app.db.models import Entity, EntityRevision, Idea, OutlineNode, ProjectRule
from app.services.bundle_data import (
    FORMAT,
    FORMAT_VERSION,
    Bundle,
    BundleEntity,
    BundleIdea,
    BundleNode,
    BundleRevision,
    BundleRule,
    ExportScope,
)
from app.services.bundle_layouts import export_layouts
from app.services.bundle_scenes import SceneExport, export_scenes
from app.services.entities import replace_entity_links, snapshot_content, stored_content
from app.services.entity_data import (
    EntityContent,
    invalid_field,
)
from app.services.outline import OutlineStore, outline_tree
from app.services.project_data import ProjectCreate
from app.services.project_settings import ProjectSettings
from app.services.projects import ProjectChildRepository, project_repository
from app.services.scene_data import Writing


@dataclass(frozen=True)
class Export:
    bundle: Bundle
    entity_names: dict[UUID, str]


def outline_record(
    row: OutlineNode, parent_id: UUID | None, ids: list[str]
) -> BundleNode:
    return BundleNode.model_validate(
        {
            "id": row.id,
            "created_at": row.created_at,
            "parent_id": parent_id,
            "position": row.position,
            "title": row.title,
            "body": row.body,
            "purpose": row.purpose,
            "state": row.state,
            "pinned": row.pinned,
            "entity_ids": ids,
        },
        context=STORED_TEXT,
    )


async def export_project(
    session: AsyncSession,
    owner_id: UUID,
    project_id: UUID,
    *,
    scope: ExportScope,
    node_id: UUID | None,
    entity_ids: list[UUID],
    history: bool,
    omit_unchosen_generated: bool = False,
    include_scenes: bool = True,
) -> Export:
    # Keep the current card rows and their append-only revisions consistent
    # while ordinary project writers are active.
    project = await project_repository(session, owner_id).get(
        project_id, for_update=True
    )
    if scope == "node" and node_id is None:
        raise invalid_field("query.node_id", "missing")
    if scope == "entities" and not entity_ids:
        raise invalid_field("query.entity_id", "missing")
    if node_id is not None and scope != "node":
        raise invalid_field("query.node_id", "export_scope")
    if entity_ids and scope != "entities":
        raise invalid_field("query.entity_id", "export_scope")

    # An owned tombstone may still be referenced by a live row or a snapshot.
    entity_rows = await ProjectChildRepository(session, Entity, project, true()).list(
        limit=None
    )
    owned_ids = {row.id for row in entity_rows}
    live = {row.id: row for row in entity_rows if row.deleted_at is None}
    dangling_ids: dict[UUID, UUID] = {}

    def portable_ref(target: UUID, field: str) -> UUID:
        if target in owned_ids:
            return target
        # Never disclose an unverified ID, even from a legacy row or snapshot.
        if target not in dangling_ids:
            dangling_ids[target] = uuid4()
        return dangling_ids[target]

    node_rows: list[OutlineNode] = []
    if scope != "entities":
        roots, unplaced = outline_tree(
            await OutlineStore(session, project).list_nodes()
        )
        node_rows = [node for root in [*roots, *unplaced] for node in root.walk()]
        if scope == "node":
            branches = [*roots, *unplaced]
            while branches and branches[-1].node.id != node_id:
                branches.extend(branches.pop().children)
            if not branches:
                raise AppError("not_found", 404)
            node_rows = list(branches[-1].walk())
    if scope == "node":
        selected = {
            UUID(identifier) for node in node_rows for identifier in node.entity_ids
        }
    elif scope == "entities":
        selected = set(entity_ids)
        if not selected <= live.keys():
            raise AppError("not_found", 404)
    else:
        selected = set(live)

    def portable_content(content: EntityContent) -> EntityContent:
        data = replace_entity_links(
            content.validated_data(from_storage=True), portable_ref
        )
        return content.model_copy(update={"data": data.model_dump(mode="json")})

    entities = [
        BundleEntity.model_validate(
            {
                **portable_content(stored_content(row)).model_dump(),
                "id": row.id,
                "created_at": row.created_at,
            },
            context=STORED_TEXT,
        )
        for row in live.values()
        if row.id in selected
    ]
    revisions = None
    if history:
        history_rows = await ProjectChildRepository(
            session, EntityRevision, project, true()
        ).list(
            limit=None,
            order_by=(EntityRevision.entity_id.asc(), EntityRevision.revision.asc()),
            extra=(EntityRevision.entity_id.in_(selected),)
            if len(selected) <= 900
            else (),
        )
        revisions = [
            BundleRevision.model_construct(
                id=row.id,
                entity_id=row.entity_id,
                revision=row.revision,
                created_at=row.created_at,
                note=row.note,
                snapshot=portable_content(snapshot_content(row)),
            )
            for row in history_rows
            if row.entity_id in live and row.entity_id in selected
        ]
    rules: list[BundleRule] = []
    ideas: list[BundleIdea] = []
    if scope == "project":
        rules = [
            BundleRule.model_validate(row, from_attributes=True, context=STORED_TEXT)
            for row in await ProjectChildRepository(
                session, ProjectRule, project, ProjectRule.deleted_at.is_(None)
            ).list(limit=None)
        ]
        ideas = [
            BundleIdea.model_validate(row, from_attributes=True, context=STORED_TEXT)
            for row in await ProjectChildRepository(
                session, Idea, project, Idea.deleted_at.is_(None)
            ).list(limit=None)
        ]

    scene_export = SceneExport()
    writing = None
    if scope == "project" and include_scenes:
        scene_export = await export_scenes(
            session, project, portable_ref, small=omit_unchosen_generated
        )
        writing = Writing.model_validate(project.writing, context=STORED_TEXT)

    # Import limits bound write transactions. Exports still include all selected rows.
    layouts = (
        await export_layouts(
            session,
            project,
            {scene.id for scene in scene_export.scenes},
            scene_export.dropped,
        )
        if scope == "project" and include_scenes
        else []
    )
    bundle = Bundle.model_construct(
        format=FORMAT,
        format_version=FORMAT_VERSION,
        exported_at=utc_now(),
        scope=scope,
        project=ProjectCreate.model_validate(
            project, from_attributes=True, context=STORED_TEXT
        ),
        settings=ProjectSettings.from_storage(project.settings)
        if scope == "project"
        else None,
        rules=rules,
        entities=entities,
        entity_revisions=revisions,
        ideas=ideas,
        writing=writing,
        scenes=scene_export.scenes,
        layouts=layouts,
        dropped_references=scene_export.dropped,
        omitted_generated_versions=scene_export.omitted,
        outline_nodes=[
            outline_record(
                row,
                None if row.id == node_id else row.parent_id,
                [
                    str(portable_ref(UUID(identifier), "entity_ids"))
                    for identifier in row.entity_ids
                ],
            )
            for row in node_rows
        ],
    )
    return Export(bundle, {row.id: row.name for row in live.values()})
