from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.user_text import STORED_TEXT
from app.db.base import batch_created_times, ordered_uuids
from app.db.models import (
    OutlineNode,
    Project,
    Scene,
    SceneAdaptation,
    SceneCast,
    SceneDraft,
    SceneNode,
    SceneVersion,
)
from app.services.bundle_data import (
    BundleAdaptation,
    BundleDraft,
    BundleScene,
    BundleSceneVersion,
    DroppedReference,
)
from app.services.projects import ProjectChildRepository
from app.services.scene_data import (
    VERSION_FORMATS,
    CastEntry,
    DraftText,
    SceneBrief,
    ScenePlan,
    VersionText,
    draft_origin,
)
from app.services.scene_versions import MissingDraftParents, SceneVersions
from app.services.scenes import ImportedScene, SceneStore


@dataclass
class SceneExport:
    scenes: list[BundleScene] = field(default_factory=list)
    omitted: int = 0
    dropped: list[DroppedReference] = field(default_factory=list)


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

    rows = [
        row
        for format in VERSION_FORMATS
        for row in await ProjectChildRepository(
            session, SceneVersion, project, SceneVersion.format == format
        ).list(limit=None)
    ]
    drafts = [
        row
        for format in VERSION_FORMATS
        for row in await ProjectChildRepository(
            session, SceneDraft, project, SceneDraft.format == format
        ).list(limit=None)
    ]
    adaptations = await ProjectChildRepository(
        session, SceneAdaptation, project, SceneAdaptation.form == "screenplay"
    ).list(limit=None)
    chosen = {
        *(scene.chosen_version_id for scene in output.values()),
        *(row.chosen_version_id for row in adaptations),
        *(row.checked_version_id for row in adaptations),
    }
    kept = [
        row
        for row in rows
        if row.erased_at is None
        and (
            not small
            or row.origin != "generated"
            or row.ever_chosen
            or row.id in chosen
            or row.note is not None
        )
    ]
    required_sources = {
        *(row.source_version_id for row in kept),
        *(row.source_version_id for row in drafts),
    }
    kept_ids = {row.id for row in kept} | required_sources
    erased = {row.id for row in rows if row.erased_at is not None}
    dropped: list[DroppedReference] = []

    def source_ref(scene: BundleScene, source: UUID | None, field: str) -> UUID | None:
        if source in erased:
            assert source is not None
            if source not in scene.erased_source_ids:
                scene.erased_source_ids.append(source)
            dropped.append(
                DroppedReference(record=scene.id, field=field, target=source)
            )
        return source

    for adaptation in adaptations:
        scene = output[adaptation.scene_id]
        scene.adaptation = BundleAdaptation(
            chosen_version_id=adaptation.chosen_version_id,
            checked_explicitly=adaptation.checked_explicitly,
            checked_version_id=source_ref(
                scene, adaptation.checked_version_id, "adaptation.checked_version_id"
            ),
        )
    version_scenes = {row.id: row.scene_id for row in rows}
    version_origins = {row.id: row.origin for row in rows}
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

    visible = [row for row in rows if row.erased_at is None]
    slots = sorted(
        (row for row in visible if row.id in kept_ids),
        key=lambda row: (row.created_at, row.id),
    )
    omitted = len(visible) - len(slots)
    # Keep the chronological interleaving of formats. Within a format the
    # portable list order carries the permanent version order.
    numbered: dict[tuple[UUID, str], list[SceneVersion]] = defaultdict(list)
    for row in sorted(slots, key=lambda item: item.version_number or 0, reverse=True):
        numbered[row.scene_id, row.format].append(row)
    for slot in slots:
        row = numbered[slot.scene_id, slot.format].pop()
        scene = output[row.scene_id]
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
                    "ever_chosen": row.ever_chosen,
                    "format": row.format,
                    "source_version_id": source_ref(
                        scene, row.source_version_id, "versions.source_version_id"
                    ),
                },
                context=STORED_TEXT,
            )
        )
    for draft in drafts:
        parent_count = len(draft.parent_ids) + draft.missing_parent_count
        has_model_parent = draft.missing_model_parent or any(
            version_origins.get(UUID(value)) not in {"author", "imported"}
            for value in draft.parent_ids
        )
        scene = output[draft.scene_id]
        portable = BundleDraft.model_validate(
            {
                "text": draft.text,
                "parent_ids": parents(draft.scene_id, draft.parent_ids),
                "origin": draft_origin(parent_count, has_model_parent),
                "parent_count": parent_count,
                "source_version_id": source_ref(
                    scene, draft.source_version_id, "screenplay_draft.source_version_id"
                ),
            },
            context=STORED_TEXT,
        )
        if draft.format == "prose":
            scene.draft = portable
        else:
            scene.screenplay_draft = portable
    return SceneExport(list(output.values()), omitted, dropped)


async def import_scenes(
    store: SceneStore,
    records: list[BundleScene],
    cards: dict[UUID, UUID],
    card_kinds: dict[UUID, str],
    nodes: dict[UUID, UUID],
    dropped: list[DroppedReference],
    scene_ids: dict[UUID, UUID] | None = None,
) -> dict[str, int]:
    versions = {format: SceneVersions(store, format) for format in VERSION_FORMATS}
    version_count = draft_count = 0
    adaptations: list[dict[str, object]] = []
    # Preserve file order for position ties, since the imported ids are fresh.
    positions = sorted(
        (record for record in records if record.narrative_pos is not None),
        key=lambda record: (record.narrative_pos or 0, record.id),
    )
    order = {record.id: index for index, record in enumerate(positions, 1)}
    plans: list[ImportedScene] = []
    missing: dict[UUID, list[DroppedReference]] = defaultdict(list)

    def reference(
        record_id: UUID,
        mapping: dict[UUID, UUID],
        field: str,
        target: UUID | None,
        kind: str | None = None,
    ) -> UUID | None:
        if target is None:
            return None
        resolved = (
            mapping.get(target)
            if kind is None or card_kinds.get(target) == kind
            else None
        )
        if resolved is None:
            missing[record_id].append(
                DroppedReference(record=record_id, field=field, target=target)
            )
        return resolved

    for record in records:
        cast: list[CastEntry] = []
        notes = [record.brief.notes] if record.brief.notes else []
        for index, member in enumerate(record.cast):
            character = reference(
                record.id,
                cards,
                f"cast.{index}.character_id",
                member.character_id,
                "character",
            )
            if character is not None:
                cast.append(CastEntry(character_id=character, note=member.note))
            elif member.note:
                notes.append(member.note)

        plan = ScenePlan(
            title=record.title,
            place_id=reference(record.id, cards, "place_id", record.place_id, "place"),
            brief=SceneBrief(
                notes="\n\n".join(notes),
                target_length=record.brief.target_length,
                reveals=record.brief.reveals,
                pov_id=reference(
                    record.id, cards, "brief.pov_id", record.brief.pov_id, "character"
                ),
                extra_card_ids=[
                    mapped
                    for index, target in enumerate(record.brief.extra_card_ids)
                    if (
                        mapped := reference(
                            record.id, cards, f"brief.extra_card_ids.{index}", target
                        )
                    )
                    is not None
                ],
            ),
            cast=cast,
            outline_node_ids=[
                mapped
                for index, target in enumerate(record.outline_node_ids)
                if (
                    mapped := reference(
                        record.id, nodes, f"outline_node_ids.{index}", target
                    )
                )
                is not None
            ],
        )
        position = order[record.id] * 2**20 if record.id in order else None
        plans.append(
            ImportedScene(plan, position, record.created_at, record.deleted_at)
        )

    imported = await store.import_scenes(plans)
    erased_sources = {
        record.id: dict(
            zip(
                record.erased_source_ids,
                ordered_uuids(len(record.erased_source_ids)),
                strict=True,
            )
        )
        for record in records
    }
    await versions["prose"].import_erased_sources(
        [
            (row, identifier)
            for record, row in zip(records, imported, strict=True)
            for identifier in erased_sources[record.id].values()
        ]
    )
    for record, row in zip(records, imported, strict=True):
        if scene_ids is not None:
            scene_ids[record.id] = row.id
        identifiers = dict(
            zip(
                (version.id for version in record.versions),
                ordered_uuids(len(record.versions)),
                strict=True,
            )
        )
        by_format = {
            format: {
                v.id: identifiers[v.id] for v in record.versions if v.format == format
            }
            for format in VERSION_FORMATS
        }
        prose_sources = by_format["prose"] | erased_sources[record.id]
        prepared = []
        for index, (version, timestamp) in enumerate(
            zip(record.versions, batch_created_times(len(record.versions)), strict=True)
        ):
            parents = [
                mapped
                for offset, target in enumerate(version.parent_ids)
                if (
                    mapped := reference(
                        record.id,
                        by_format[version.format],
                        f"versions.{index}.parent_ids.{offset}",
                        target,
                    )
                )
                is not None
            ]
            source_version = reference(
                record.id,
                prose_sources,
                f"versions.{index}.source_version_id",
                version.source_version_id,
            )
            prepared.append((version, timestamp, parents, source_version))
        version_counts = dict.fromkeys(VERSION_FORMATS, 0)
        for version, timestamp, parents, source_version in sorted(
            prepared, key=lambda item: item[0].format != "prose"
        ):
            version_counts[version.format] += 1
            await versions[version.format].import_version(
                row,
                identifiers[version.id],
                VersionText(text=version.text, remarks=version.remarks),
                version.origin,
                version.saved_as,
                parents,
                flavour=version.flavour,
                title=version.title,
                stop=version.stop,
                note=version.note,
                created_at=version.created_at or timestamp,
                ever_chosen=version.ever_chosen
                or (
                    version.origin == "generated"
                    and version.format == "screenplay"
                    and record.adaptation is not None
                    and record.adaptation.chosen_version_id == version.id
                ),
                source_version_id=source_version,
                version_number=version_counts[version.format],
            )
            version_count += 1
        chosen = reference(
            record.id, by_format["prose"], "chosen_version_id", record.chosen_version_id
        )
        if chosen is not None:
            await versions["prose"].choose(
                row.id, chosen, deleted=row.deleted_at is not None
            )
        if record.adaptation is not None:
            choice = reference(
                record.id,
                by_format["screenplay"],
                "adaptation.chosen_version_id",
                record.adaptation.chosen_version_id,
            )
            checked = reference(
                record.id,
                prose_sources,
                "adaptation.checked_version_id",
                record.adaptation.checked_version_id,
            )
            adaptations.append(
                {
                    "scene_id": row.id,
                    "form": "screenplay",
                    "chosen_version_id": choice,
                    "checked_version_id": checked,
                    "checked_explicitly": record.adaptation.checked_explicitly,
                }
            )
        for format in VERSION_FORMATS:
            source = record.draft if format == "prose" else record.screenplay_draft
            if source is None:
                continue
            draft_field = "draft" if format == "prose" else "screenplay_draft"
            resolved = [
                mapped
                for offset, target in enumerate(dict.fromkeys(source.parent_ids))
                if (
                    mapped := reference(
                        record.id,
                        by_format[format],
                        f"{draft_field}.parent_ids.{offset}",
                        target,
                    )
                )
                is not None
            ]
            minimum = 2 if source.origin == "mixed" else int(source.origin == "edited")
            count = max(len(set(source.parent_ids)), source.parent_count or 0, minimum)
            await versions[format].import_draft(
                row,
                DraftText(text=source.text, parent_ids=resolved),
                missing=MissingDraftParents(
                    count=count - len(resolved),
                    # A missing parent in a legacy bundle may have a model origin.
                    has_model_parent=count > len(resolved)
                    and source.origin != "author",
                ),
                source_version_id=reference(
                    record.id,
                    prose_sources,
                    f"{draft_field}.source_version_id",
                    source.source_version_id,
                ),
            )
            draft_count += 1
        dropped.extend(missing[record.id])
    await ProjectChildRepository(
        store.session,
        SceneAdaptation,
        store.project,
        SceneAdaptation.form == "screenplay",
    ).create_many(adaptations)
    return {
        "scenes": len(records),
        "scene_versions": version_count,
        "scene_drafts": draft_count,
        "scene_adaptations": len(adaptations),
    }
