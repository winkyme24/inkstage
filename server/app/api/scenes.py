from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import event
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.ai.router import AiRouter
from app.ai.usage_totals import CostTotals, call_cost_totals
from app.core.auth import CurrentUser
from app.core.errors import AppError
from app.core.user_text import STORED_TEXT
from app.db.models import Scene, SceneDraft, SceneVersion
from app.db.session import SessionDependency, begin_read_snapshot
from app.db.types import nusd_to_usd_str
from app.services.entity_data import RevisionNumber, StrictFields, invalid_field
from app.services.output_data import LayoutChange, ScreenplayForm
from app.services.projects import project_repository, project_writer
from app.services.review.runs import fail_scene_reviews
from app.services.runner import Runner
from app.services.scene_adaptations import (
    SceneAdaptations,
    prose_has_changed,
    screenplay_speakers,
)
from app.services.scene_assembly import AssemblyReport, assemble_scenes
from app.services.scene_context import context_preview, load_scene_prompts
from app.services.scene_context_data import (
    ContextPreview,
    ContextRequest,
    PayerContextPreview,
)
from app.services.scene_data import (
    CastEntry,
    DraftRevision,
    DraftText,
    Flavour,
    MissingSceneCards,
    Origin,
    SavedAs,
    SceneBrief,
    SceneManifest,
    SceneNote,
    ScenePlan,
    ScenePlanPatch,
    SceneStatus,
    Stop,
    VersionFormat,
    VersionText,
)
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore
from app.services.screenplay_reader import ScreenplayLineKind, read_screenplay

router = APIRouter(prefix="/api/projects/{project_id}/scenes")


class SceneSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    narrative_pos: int | None
    status: SceneStatus
    chosen_version_id: UUID | None
    chosen_char_count: int | None = None
    revision: int
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None
    outline_node_ids: list[UUID] = Field(default_factory=list)
    draft_differs: bool = False
    chosen_unfinished: bool = False


class LayoutChanges(StrictFields):
    layout_changes: list[LayoutChange] = Field(default_factory=list)


class SceneDetail(SceneSummary, LayoutChanges):
    place_id: UUID | None
    brief: SceneBrief
    cast: list[CastEntry]
    missing_cards: MissingSceneCards
    budget_usd: str | None


class VersionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    scene_id: UUID
    version_number: int
    format: VersionFormat
    source_version_id: UUID | None
    origin: Origin
    saved_as: SavedAs
    parent_ids: list[UUID]
    flavour: Flavour | None
    title: str | None
    char_count: int
    stop: Stop | None
    note: str | None
    created_at: datetime
    run_id: UUID | None
    cost_usd: str | None = None
    known_cost_usd: str | None = None
    unknown_cost_calls: int | None = None
    unsettled_calls: int | None = None


class ScreenplayLinePresentation(StrictFields):
    kind: ScreenplayLineKind
    doubtful: bool = False
    aside: str | None = None
    voice_over: bool = False


class VersionDetail(VersionSummary):
    content: VersionText
    manifest: SceneManifest | None
    screenplay_lines: list[ScreenplayLinePresentation] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class DraftResponse(DraftText):
    model_config = ConfigDict(from_attributes=True)

    revision: DraftRevision
    updated_at: datetime | None


class ConflictReplacement(DraftResponse):
    archived_version_id: UUID | None


class Placement(StrictFields):
    placed: bool = False
    before_id: UUID | None = None


class SceneCreate(ScenePlan):
    placement: Placement = Field(default_factory=Placement)


class SceneFromNode(StrictFields):
    node_id: UUID


class ScenePatch(ScenePlanPatch):
    revision: RevisionNumber


class SceneRevision(StrictFields):
    revision: RevisionNumber


class SceneMove(Placement, SceneRevision):
    placed: bool


class SaveDraft(DraftText):
    revision: DraftRevision


class DraftRevisionRequest(StrictFields):
    draft_revision: DraftRevision


class DraftVersionSource(StrictFields):
    revision: DraftRevision
    version_id: UUID


class DraftTextSource(SaveDraft):
    resolve_conflict: bool = False


class KeepConflictText(DraftRevisionRequest, DraftText):
    pass


class VersionChoice(StrictFields):
    version_id: UUID


class NotePatch(StrictFields):
    note: SceneNote | None
    expected_note: Annotated[str, Field(max_length=200)] | None


class EmptyConflictArchive(StrictFields):
    archived_version_id: None = None


def validate_plan_notes(brief: SceneBrief | None, cast: list[CastEntry] | None) -> None:
    if brief is not None and len(brief.notes) > 30_000:
        raise invalid_field("body.brief.notes", "string_too_long")
    for index, member in enumerate(cast or []):
        if member.note is not None and len(member.note) > 2_000:
            raise invalid_field(f"body.cast.{index}.note", "string_too_long")


async def read_store(
    project_id: UUID, user: CurrentUser, session: SessionDependency
) -> SceneStore:
    await begin_read_snapshot(session)
    return SceneStore(
        session, await project_repository(session, user.id).get(project_id)
    )


async def write_store(
    project_id: UUID, user: CurrentUser, request: Request, session: SessionDependency
) -> AsyncIterator[SceneStore]:
    await session.commit()
    async with project_writer(
        request.app.state.write_session_factory, user.id, project_id
    ) as (
        writer,
        project,
    ):
        yield SceneStore(writer, project)


ReadStore = Annotated[SceneStore, Depends(read_store)]
WriteStore = Annotated[SceneStore, Depends(write_store, scope="function")]


async def detail(
    store: SceneStore, scene: Scene, format: VersionFormat = "prose"
) -> SceneDetail:
    deleted = scene.deleted_at is not None
    plan, missing_cards = await store.plan_with_missing(scene.id, deleted=deleted)
    assembly = await assemble_scenes(
        store, selected={scene.id}, deleted=deleted, format=format
    )
    chosen_id = scene.chosen_version_id
    if format == "screenplay":
        adaptation = await SceneAdaptations(store.session, store.project).get(scene.id)
        chosen_id = adaptation.chosen_version_id if adaptation else None
    return SceneDetail(
        **SceneSummary.model_validate(scene).model_dump(
            exclude={
                "outline_node_ids",
                "draft_differs",
                "chosen_unfinished",
                "chosen_char_count",
                "chosen_version_id",
            }
        ),
        outline_node_ids=plan.outline_node_ids,
        draft_differs=bool(assembly.report.draft_differs),
        chosen_unfinished=bool(assembly.report.unfinished),
        chosen_char_count=assembly.chosen_char_counts[scene.id],
        chosen_version_id=chosen_id,
        place_id=plan.place_id,
        cast=plan.cast,
        missing_cards=missing_cards,
        brief=plan.brief,
        layout_changes=store.layout_changes,
        budget_usd=nusd_to_usd_str(scene.budget_nusd)
        if scene.budget_nusd is not None
        else None,
    )


def version_summary(row: SceneVersion, costs: dict[UUID, CostTotals]) -> VersionSummary:
    summary = VersionSummary.model_validate(row)
    if row.call_id is not None and row.call_id in costs:
        cost = costs[row.call_id]
        summary = summary.model_copy(update=cost.fields())
    return summary


async def version_costs(
    store: SceneStore, rows: list[SceneVersion]
) -> dict[UUID, CostTotals]:
    return await call_cost_totals(
        store.session,
        store.project.owner_id,
        [row.call_id for row in rows if row.call_id is not None],
    )


def version_detail(row: SceneVersion, costs: dict[UUID, CostTotals]) -> VersionDetail:
    return VersionDetail(
        **version_summary(row, costs).model_dump(),
        content=VersionText.model_validate(row.content, context=STORED_TEXT),
        manifest=(
            SceneManifest.from_storage(row.manifest)
            if row.manifest and row.origin != "imported"
            else None
        ),
    )


def draft_response(draft: SceneDraft | None) -> DraftResponse:
    if draft is None:
        return DraftResponse(text="", revision=0, updated_at=None)
    return DraftResponse.model_validate(draft, context=STORED_TEXT)


@router.get("")
async def list_scenes(store: ReadStore, deleted: bool = False) -> list[SceneSummary]:
    rows = await store.list_scenes(deleted=deleted)
    identifiers = {row.id for row in rows}
    if not identifiers:
        return []
    links = await store.outline_links(identifiers)
    assembly = await assemble_scenes(store, deleted=deleted)
    differs = set(assembly.report.draft_differs)
    unfinished = set(assembly.report.unfinished)
    return [
        SceneSummary.model_validate(row).model_copy(
            update={
                "outline_node_ids": links.get(row.id, []),
                "draft_differs": row.id in differs,
                "chosen_unfinished": row.id in unfinished,
                "chosen_char_count": assembly.chosen_char_counts[row.id],
            }
        )
        for row in rows
    ]


@router.get("/assembly")
async def assembly_report(
    store: ReadStore,
    scene_id: Annotated[list[UUID] | None, Query()] = None,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> AssemblyReport:
    selected = set(scene_id) if scene_id is not None else None
    return (await assemble_scenes(store, selected=selected, format=format)).report


@router.post("", status_code=201)
async def create_scene(
    store: WriteStore, data: SceneCreate | SceneFromNode
) -> SceneDetail:
    if isinstance(data, SceneFromNode):
        return await detail(store, await store.create_from_node(data.node_id))
    validate_plan_notes(data.brief, data.cast)
    row = await store.create(
        data, place=data.placement.placed, before_id=data.placement.before_id
    )
    return await detail(store, row)


@router.get("/{scene_id}")
async def get_scene(
    scene_id: UUID, store: ReadStore, deleted: bool = False
) -> SceneDetail:
    return await detail(
        store, await (store.trash if deleted else store.live).get(scene_id)
    )


@router.post("/{scene_id}/context-preview", response_model=ContextPreview)
async def preview_scene_context(
    scene_id: UUID, data: ContextRequest, store: ReadStore, request: Request
) -> ContextPreview | JSONResponse:
    prompts = await run_in_threadpool(load_scene_prompts)
    preview = await context_preview(
        store, scene_id, data, prompts, request.app.state.ai, data.payer
    )
    if isinstance(preview, PayerContextPreview):
        return JSONResponse(preview.model_dump(mode="json"))
    return preview


@router.patch("/{scene_id}")
async def patch_scene(
    scene_id: UUID, data: ScenePatch, store: WriteStore
) -> SceneDetail:
    validate_plan_notes(data.brief, data.cast)
    return await detail(store, await store.patch_plan(scene_id, data.revision, data))


@router.post("/{scene_id}/move")
async def move_scene(scene_id: UUID, data: SceneMove, store: WriteStore) -> SceneDetail:
    return await detail(
        store,
        await store.move(
            scene_id, data.revision, place=data.placed, before_id=data.before_id
        ),
    )


@router.delete("/{scene_id}")
async def delete_scene(
    scene_id: UUID,
    revision: Annotated[int, Query(ge=1, le=2**31 - 1)],
    store: WriteStore,
    request: Request,
) -> LayoutChanges:
    await store.delete(scene_id, revision)
    ai: AiRouter = request.app.state.ai
    interrupted = await fail_scene_reviews(
        store.session,
        store.project,
        scene_id,
        payers=ai.meter.payers,
    )
    if interrupted:
        runner: Runner = request.app.state.runner

        def stop_tasks(_: Session) -> None:
            runner.interrupt(interrupted)

        event.listen(store.session.sync_session, "after_commit", stop_tasks, once=True)
    return LayoutChanges(layout_changes=store.layout_changes)


@router.post("/{scene_id}/restore")
async def restore_scene(
    scene_id: UUID, data: SceneRevision, store: WriteStore
) -> SceneDetail:
    return await detail(store, await store.restore(scene_id, revision=data.revision))


@router.post("/{scene_id}/erase", status_code=204)
async def erase_scene(
    scene_id: UUID, data: SceneRevision, store: WriteStore, request: Request
) -> None:
    ai: AiRouter = request.app.state.ai
    await SceneVersions(store).erase_deleted_scene(
        scene_id, payers=ai.meter.payers, revision=data.revision
    )


@router.get("/{scene_id}/draft")
async def get_draft(
    scene_id: UUID,
    store: ReadStore,
    deleted: bool = False,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> DraftResponse:
    return draft_response(
        await SceneVersions(store, format).get_draft(scene_id, deleted=deleted)
    )


@router.put("/{scene_id}/draft")
async def save_draft(
    scene_id: UUID,
    data: SaveDraft,
    store: WriteStore,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> DraftResponse:
    return draft_response(
        await SceneVersions(store, format).save_draft(scene_id, data.revision, data)
    )


@router.post("/{scene_id}/draft/replace")
async def replace_draft(
    scene_id: UUID,
    data: DraftVersionSource | DraftTextSource,
    store: WriteStore,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> ConflictReplacement | DraftResponse:
    versions = SceneVersions(store, format)
    if isinstance(data, DraftVersionSource):
        return draft_response(
            await versions.replace_draft(
                scene_id, data.revision, from_version=data.version_id
            )
        )
    if data.resolve_conflict:
        draft, archived = await versions.resolve_conflict(
            scene_id, data.revision, data, keep_mine=True
        )
        return ConflictReplacement(
            **draft_response(draft).model_dump(),
            archived_version_id=archived.id if archived is not None else None,
        )
    return draft_response(
        await versions.replace_draft(scene_id, data.revision, mixed=data)
    )


@router.get("/{scene_id}/versions")
async def list_versions(
    scene_id: UUID,
    store: ReadStore,
    deleted: bool = False,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> list[VersionSummary]:
    rows = await SceneVersions(store, format).history(
        scene_id, deleted=deleted, include_content=False
    )
    costs = await version_costs(store, rows)
    return [version_summary(row, costs) for row in rows]


@router.post(
    "/{scene_id}/versions",
    status_code=201,
    responses={200: {"model": EmptyConflictArchive}},
)
async def keep_version(
    scene_id: UUID,
    data: DraftRevisionRequest | KeepConflictText,
    store: WriteStore,
    response: Response,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> VersionSummary | EmptyConflictArchive:
    versions = SceneVersions(store, format)
    if isinstance(data, KeepConflictText):
        _, row = await versions.resolve_conflict(
            scene_id, data.draft_revision, data, keep_mine=False
        )
        if row is None:
            response.status_code = 200
            return EmptyConflictArchive()
    else:
        row = await versions.snapshot_draft(scene_id, data.draft_revision, "kept")
    return VersionSummary.model_validate(row)


@router.get("/{scene_id}/versions/{version_id}")
async def get_version(
    scene_id: UUID,
    version_id: UUID,
    store: ReadStore,
    deleted: bool = False,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> VersionDetail:
    row = await SceneVersions(store, format).get_version(
        scene_id, version_id, deleted=deleted
    )
    detail = version_detail(row, await version_costs(store, [row]))
    if format == "screenplay":
        people = await screenplay_speakers(store.session, store.project)
        reading = read_screenplay(detail.content.text, people)
        doubtful = set(reading.doubtful_lines)
        detail.screenplay_lines = [
            ScreenplayLinePresentation(
                kind=line.kind,
                doubtful=number in doubtful,
                aside=line.aside,
                voice_over=line.voice_over,
            )
            for number, line in enumerate(reading.lines, 1)
        ]
    return detail


@router.patch("/{scene_id}/versions/{version_id}")
async def patch_version_note(
    scene_id: UUID,
    version_id: UUID,
    data: NotePatch,
    store: WriteStore,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> VersionSummary:
    row = await SceneVersions(store, format).set_note(
        scene_id, version_id, data.note, expected_note=data.expected_note
    )
    return version_summary(row, await version_costs(store, [row]))


@router.delete("/{scene_id}/versions/{version_id}", status_code=204)
async def erase_version(
    scene_id: UUID,
    version_id: UUID,
    store: WriteStore,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> None:
    await SceneVersions(store, format).erase_version(scene_id, version_id)


@router.put("/{scene_id}/chosen")
async def choose_version(
    scene_id: UUID,
    data: VersionChoice | DraftRevisionRequest,
    store: WriteStore,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> SceneDetail:
    versions = SceneVersions(store, format)
    if isinstance(data, VersionChoice):
        scene = await versions.choose(scene_id, data.version_id)
    else:
        await versions.choose_draft(scene_id, data.draft_revision)
        scene = await store.live.get(scene_id)
    return await detail(store, scene, format)


@router.delete("/{scene_id}/chosen")
async def clear_choice(
    scene_id: UUID,
    store: WriteStore,
    deleted: bool = False,
    format: Annotated[VersionFormat, Query()] = "prose",
) -> SceneDetail:
    return await detail(
        store,
        await SceneVersions(store, format).choose(scene_id, None, deleted=deleted),
        format,
    )


type AdaptationStatus = Literal["not_adapted", "adapted", "prose_changed"]
ScreenplayPath = Annotated[ScreenplayForm, Path()]


class ScreenplayState(StrictFields):
    chosen_version_id: UUID | None = None
    new_version_id: UUID | None = None
    prose_version_id: UUID | None = None
    source_version_id: UUID | None = None
    checked_version_id: UUID | None = None
    checked_explicitly: bool = False
    status: AdaptationStatus = "not_adapted"
    unfinished: bool = False
    draft_differs: bool = False
    doubtful_lines: list[int] = Field(default_factory=list)


class CheckAdaptation(StrictFields):
    prose_version_id: UUID
    screenplay_version_id: UUID


async def adaptation_state(store: SceneStore, scene_id: UUID) -> ScreenplayState:
    scene = await store.live.get(scene_id)
    adaptations = SceneAdaptations(store.session, store.project)
    choice = await adaptations.get(scene_id)
    newest = await adaptations.newest_generated(scene_id)
    if choice is None or choice.chosen_version_id is None:
        return ScreenplayState(
            prose_version_id=scene.chosen_version_id,
            new_version_id=newest.id if newest else None,
        )
    versions = SceneVersions(store, "screenplay")
    version = await versions.get_version(scene_id, choice.chosen_version_id)
    differs, unfinished = await versions.choice_state(scene_id)
    text = VersionText.model_validate(version.content, context=STORED_TEXT).text
    people = await screenplay_speakers(store.session, store.project)
    reading = read_screenplay(text, people)
    changed = prose_has_changed(
        scene.chosen_version_id, version.source_version_id, choice.checked_version_id
    )
    return ScreenplayState(
        chosen_version_id=version.id,
        new_version_id=(
            newest.id
            if newest and (newest.version_number or 0) > (version.version_number or 0)
            else None
        ),
        prose_version_id=scene.chosen_version_id,
        source_version_id=version.source_version_id,
        checked_version_id=choice.checked_version_id,
        checked_explicitly=choice.checked_explicitly
        or (
            version.source_version_id is not None
            and choice.checked_version_id is not None
        ),
        status="prose_changed" if changed else "adapted",
        unfinished=unfinished,
        draft_differs=differs,
        doubtful_lines=list(reading.doubtful_lines),
    )


@router.get("/{scene_id}/adaptations/{form}")
async def show_adaptation(
    scene_id: UUID, form: ScreenplayPath, store: ReadStore
) -> ScreenplayState:
    return await adaptation_state(store, scene_id)


@router.put("/{scene_id}/adaptations/{form}/chosen")
async def choose_adaptation(
    scene_id: UUID,
    form: ScreenplayPath,
    data: VersionChoice | DraftRevisionRequest,
    store: WriteStore,
) -> ScreenplayState:
    versions = SceneVersions(store, form)
    if isinstance(data, VersionChoice):
        await versions.choose(scene_id, data.version_id)
    else:
        await versions.choose_draft(scene_id, data.draft_revision)
    return await adaptation_state(store, scene_id)


@router.delete("/{scene_id}/adaptations/{form}/chosen")
async def clear_adaptation(
    scene_id: UUID, form: ScreenplayPath, store: WriteStore
) -> ScreenplayState:
    await SceneVersions(store, form).choose(scene_id, None)
    return await adaptation_state(store, scene_id)


@router.post("/{scene_id}/adaptations/{form}/checked")
async def check_adaptation(
    scene_id: UUID,
    form: ScreenplayPath,
    data: CheckAdaptation,
    store: WriteStore,
) -> ScreenplayState:
    scene = await store.live.get(scene_id)
    adaptations = SceneAdaptations(store.session, store.project)
    choice = await adaptations.get(scene_id)
    if (
        choice is None
        or choice.chosen_version_id != data.screenplay_version_id
        or scene.chosen_version_id != data.prose_version_id
    ):
        raise AppError("scenes.adaptation_check_conflict", 409)
    await adaptations.check(scene_id, data.prose_version_id)
    return await adaptation_state(store, scene_id)
