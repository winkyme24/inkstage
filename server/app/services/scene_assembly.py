from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import Select, case, func, select
from sqlalchemy.sql.selectable import FromClause, Subquery

from app.core.errors import AppError
from app.core.ownership import VisibleRows, read_from_visible
from app.db.models import Scene, SceneAdaptation, SceneDraft, SceneVersion
from app.services.projects import ProjectChildRepository
from app.services.scene_adaptations import prose_has_changed
from app.services.scene_data import VersionFormat
from app.services.scenes import SceneStore


class AssemblyReport(BaseModel):
    not_chosen: list[UUID] = Field(default_factory=list)
    unplaced: list[UUID] = Field(default_factory=list)
    draft_differs: list[UUID] = Field(default_factory=list)
    unfinished: list[UUID] = Field(default_factory=list)


@dataclass(frozen=True)
class AssemblyScene:
    id: UUID
    title: str
    placed: bool
    text: str | None


@dataclass(frozen=True)
class Assembly:
    scenes: list[AssemblyScene]
    report: AssemblyReport
    titles: dict[UUID, str]
    chosen_char_counts: dict[UUID, int | None]
    placed_ids: tuple[UUID, ...]
    prose_changed: tuple[UUID, ...] = ()
    unselected_adaptations: tuple[UUID, ...] = ()


async def assemble_scenes(
    store: SceneStore,
    *,
    selected: set[UUID] | None = None,
    include_text: bool = False,
    deleted: bool = False,
    format: VersionFormat = "prose",
    excluded: frozenset[UUID] = frozenset(),
    include_prose_choice: bool = False,
) -> Assembly:
    versions = ProjectChildRepository(
        store.session,
        SceneVersion,
        store.project,
        SceneVersion.erased_at.is_(None) & (SceneVersion.format == format),
    )
    drafts = ProjectChildRepository(
        store.session, SceneDraft, store.project, SceneDraft.format == format
    )
    repo = store.trash if deleted else store.live
    scene_source = (
        repo.visible_rows()
        if selected is None
        else repo.visible_rows(Scene.id.in_(selected))
    )

    def query(
        scenes: Subquery, version: Subquery, draft: Subquery, *adaptations: Subquery
    ) -> Select[Any]:
        source: FromClause = scenes
        chosen = scenes.c.chosen_version_id
        adaptation_fields = []
        if adaptations:
            (adaptation,) = adaptations
            source = scenes.outerjoin(adaptation, adaptation.c.scene_id == scenes.c.id)
            chosen = adaptation.c.chosen_version_id
            if include_prose_choice:
                adaptation_fields = [
                    scenes.c.chosen_version_id.label("prose_version_id"),
                    version.c.source_version_id,
                    adaptation.c.checked_version_id,
                    (
                        select(func.max(version.c.version_number))
                        .where(
                            version.c.scene_id == scenes.c.id,
                            version.c.run_id.is_not(None),
                        )
                        .correlate(scenes)
                        .scalar_subquery()
                        > func.coalesce(version.c.version_number, 0)
                    ).label("new_adaptation"),
                ]
        text = version.c.content["text"].as_string()
        if excluded:
            text = case((scenes.c.id.not_in(excluded), text))
        return (
            select(
                scenes.c.id,
                scenes.c.title,
                scenes.c.narrative_pos,
                version.c.id.label("version_id"),
                version.c.char_count,
                version.c.stop,
                (draft.c.text_hash != version.c.text_hash).label("draft_differs"),
                *([text.label("text")] if include_text else []),
                *adaptation_fields,
            )
            .select_from(source)
            .outerjoin(version, version.c.id == chosen)
            .outerjoin(draft, draft.c.scene_id == scenes.c.id)
            .order_by(scenes.c.narrative_pos.asc().nulls_last(), scenes.c.id.asc())
        )

    adaptation_sources: tuple[VisibleRows, ...] = ()
    if format == "screenplay":
        adaptation_sources = (
            ProjectChildRepository(
                store.session,
                SceneAdaptation,
                store.project,
                SceneAdaptation.form == format,
            ).visible_rows(),
        )
    results = await read_from_visible(
        store.session,
        query,
        scene_source,
        versions.visible_rows(),
        drafts.visible_rows(),
        *adaptation_sources,
    )
    rows = results.mappings().all()
    if selected is not None and selected != {row.id for row in rows}:
        raise AppError("not_found", 404)
    assembled: list[AssemblyScene] = []
    report = AssemblyReport()
    changed = []
    unselected = []
    for row in rows:
        if row.id in excluded:
            continue
        placed = row.narrative_pos is not None
        if row.version_id is None:
            report.not_chosen.append(row.id)
        elif not placed:
            report.unplaced.append(row.id)
        if (
            row.version_id is not None
            and include_prose_choice
            and format == "screenplay"
            and prose_has_changed(
                row.prose_version_id, row.source_version_id, row.checked_version_id
            )
        ):
            changed.append(row.id)
        if row.draft_differs:
            report.draft_differs.append(row.id)
        if row.get("new_adaptation"):
            unselected.append(row.id)
        if row.stop is not None:
            report.unfinished.append(row.id)
        if placed or row.version_id is not None:
            assembled.append(AssemblyScene(row.id, row.title, placed, row.get("text")))
    return Assembly(
        scenes=assembled,
        report=report,
        titles={row.id: row.title for row in rows},
        chosen_char_counts={row.id: row.char_count for row in rows},
        placed_ids=tuple(row.id for row in rows if row.narrative_pos is not None),
        prose_changed=tuple(changed),
        unselected_adaptations=tuple(unselected),
    )
