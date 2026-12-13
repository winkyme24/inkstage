from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.user_text import STORED_TEXT
from app.db.models import (
    OutlineNode,
    Project,
    Scene,
    SceneCast,
    SceneDraft,
    SceneNode,
    SceneVersion,
)
from app.services.bundle_data import BundleScene, BundleSceneVersion, DroppedReference
from app.services.projects import ProjectChildRepository
from app.services.scene_data import (
    CastEntry,
    DraftText,
    SceneBrief,
    ScenePlan,
    VersionText,
)
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore


@dataclass
class SceneExport:
    scenes: list[BundleScene] = field(default_factory=list)
    omitted: int = 0


async def export_scenes(
    session: AsyncSession,
    project: Project,
    card_ref: Callable[[UUID, str], UUID],
    *,
    small: bool,
) -> SceneExport:
    scene_rows = await ProjectChildRepository(session, Scene, project, true()).list(
        limit=None, order_by=(Scene.narrative_pos.asc().nulls_last(), Scene.id.asc())
    )
    if not scene_rows:
        return SceneExport()
    nodes = await ProjectChildRepository(session, OutlineNode, project, true()).list(
        limit=None
    )
    known_nodes = {row.id for row in nodes}
    output = {
        row.id: BundleScene.model_validate(
            {
                "id": row.id,
                "created_at": row.created_at,
                "deleted_at": row.deleted_at,
                "title": row.title,
                "narrative_pos": row.narrative_pos,
                "brief": row.brief,
                "place_id": row.place_id,
                "chosen_version_id": row.chosen_version_id,
            },
            context=STORED_TEXT,
        )
        for row in scene_rows
    }
    for scene in output.values():
        if scene.place_id is not None:
            scene.place_id = card_ref(scene.place_id, "place_id")
        if scene.brief.pov_id is not None:
            scene.brief.pov_id = card_ref(scene.brief.pov_id, "brief.pov_id")
        scene.brief.extra_card_ids = [
            card_ref(value, "brief.extra_card_ids")
            for value in scene.brief.extra_card_ids
        ]
    for cast in await ProjectChildRepository(session, SceneCast, project, true()).list(
        limit=None
    ):
        output[cast.scene_id].cast.append(
            CastEntry.model_validate(
                {
                    "character_id": card_ref(cast.character_id, "cast"),
                    "note": cast.note,
                },
                context=STORED_TEXT,
            )
        )
    for link in await ProjectChildRepository(session, SceneNode, project, true()).list(
        limit=None
    ):
        output[link.scene_id].outline_node_ids.append(
            link.node_id if link.node_id in known_nodes else uuid4()
        )

    rows = await ProjectChildRepository(session, SceneVersion, project, true()).list(
        limit=None
    )
    version_scenes = {row.id: row.scene_id for row in rows}
    unavailable: dict[tuple[UUID, UUID], UUID] = {}

    def parents(scene_id: UUID, parent_ids: list[str]) -> list[UUID]:
        result = []
        for value in parent_ids:
            identifier = UUID(value)
            result.append(
                identifier
                if version_scenes.get(identifier) == scene_id
                else unavailable.setdefault((scene_id, identifier), uuid4())
            )
        return result

    omitted = 0
    for row in rows:
        scene = output[row.scene_id]
        if row.erased_at is not None:
            continue
        if small and row.origin == "generated" and scene.chosen_version_id != row.id:
            omitted += 1
            continue
        scene.versions.append(
            BundleSceneVersion.model_validate(
                {
                    **row.content,
                    "id": row.id,
                    "created_at": row.created_at,
                    "origin": row.origin,
                    "saved_as": row.saved_as,
                    "parent_ids": parents(scene.id, row.parent_ids),
                    "flavour": row.flavour,
                    "title": row.title,
                    "stop": row.stop,
                    "note": row.note,
                },
                context=STORED_TEXT,
            )
        )
    for draft in await ProjectChildRepository(
        session, SceneDraft, project, SceneDraft.format == "prose"
    ).list(limit=None):
        output[draft.scene_id].draft = DraftText.model_validate(
            {
                "text": draft.text,
                "parent_ids": parents(draft.scene_id, draft.parent_ids),
            },
            context=STORED_TEXT,
        )
    return SceneExport(list(output.values()), omitted)


async def import_scenes(
    store: SceneStore,
    records: list[BundleScene],
    cards: dict[UUID, UUID],
    card_kinds: dict[UUID, str],
    nodes: dict[UUID, UUID],
    dropped: list[DroppedReference],
) -> dict[str, int]:
    versions = SceneVersions(store)
    version_count = draft_count = 0
    # Preserve file order for position ties, since the imported ids are fresh.
    positions = sorted(
        (record for record in records if record.narrative_pos is not None),
        key=lambda record: (record.narrative_pos or 0, record.id),
    )
    order = {record.id: index for index, record in enumerate(positions, 1)}
    for record in records:

        def reference(
            mapping: dict[UUID, UUID],
            field: str,
            target: UUID | None,
            kind: str | None = None,
            *,
            record_id: UUID = record.id,
        ) -> UUID | None:
            if target is None:
                return None
            resolved = (
                mapping.get(target)
                if kind is None or card_kinds.get(target) == kind
                else None
            )
            if resolved is None:
                dropped.append(
                    DroppedReference(record=record_id, field=field, target=target)
                )
            return resolved

        plan = ScenePlan(
            title=record.title,
            place_id=reference(cards, "place_id", record.place_id, "place"),
            brief=SceneBrief(
                notes=record.brief.notes,
                target_length=record.brief.target_length,
                reveals=record.brief.reveals,
                pov_id=reference(
                    cards, "brief.pov_id", record.brief.pov_id, "character"
                ),
                extra_card_ids=[
                    mapped
                    for index, target in enumerate(record.brief.extra_card_ids)
                    if (
                        mapped := reference(
                            cards, f"brief.extra_card_ids.{index}", target
                        )
                    )
                    is not None
                ],
            ),
            cast=[
                CastEntry(character_id=mapped, note=member.note)
                for index, member in enumerate(record.cast)
                if (
                    mapped := reference(
                        cards,
                        f"cast.{index}.character_id",
                        member.character_id,
                        "character",
                    )
                )
                is not None
            ],
            outline_node_ids=[
                mapped
                for index, target in enumerate(record.outline_node_ids)
                if (mapped := reference(nodes, f"outline_node_ids.{index}", target))
                is not None
            ],
        )
        position = order[record.id] * 2**20 if record.id in order else None
        row = await store.import_scene(
            plan, position, record.created_at, record.deleted_at
        )
        identifiers = {version.id: uuid4() for version in record.versions}
        for index, version in enumerate(record.versions):
            await versions.import_version(
                row,
                identifiers[version.id],
                VersionText(text=version.text, remarks=version.remarks),
                version.origin,
                version.saved_as,
                [
                    mapped
                    for offset, target in enumerate(version.parent_ids)
                    if (
                        mapped := reference(
                            identifiers, f"versions.{index}.parent_ids.{offset}", target
                        )
                    )
                    is not None
                ],
                flavour=version.flavour,
                title=version.title,
                stop=version.stop,
                note=version.note,
                created_at=version.created_at,
            )
            version_count += 1
        chosen = reference(identifiers, "chosen_version_id", record.chosen_version_id)
        if chosen is not None:
            await versions.choose(row.id, chosen, deleted=row.deleted_at is not None)
        if record.draft is not None:
            await versions.import_draft(
                row,
                DraftText(
                    text=record.draft.text,
                    parent_ids=[
                        mapped
                        for offset, target in enumerate(record.draft.parent_ids)
                        if (
                            mapped := reference(
                                identifiers, f"draft.parent_ids.{offset}", target
                            )
                        )
                        is not None
                    ],
                ),
            )
            draft_count += 1
    return {
        "scenes": len(records),
        "scene_versions": version_count,
        "scene_drafts": draft_count,
    }
