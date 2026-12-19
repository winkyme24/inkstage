import re
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement
from starlette._utils import get_route_path
from starlette.datastructures import QueryParams

from app.ai.payer import OWN_KEYS, Amount, Quote, choose_payer, payer_amounts
from app.ai.router import AiRouter
from app.ai.usage_totals import CostTotals, action_cost_totals
from app.api.bundles import DownloadTicketInput, DownloadTicketOutput
from app.core.auth import CurrentUser
from app.core.download_tickets import DownloadTickets
from app.core.errors import AppError, error_message
from app.db.base import utc_now
from app.db.models import Project, Scene
from app.db.models.reviews import ACTIVE, ReviewFinding, ReviewRun
from app.db.session import SessionDependency, WriteSession, begin_read_snapshot
from app.db.types import nusd_to_usd_str
from app.services.projects import project_repository
from app.services.review.limits import MAX_TOKENS, ReviewFindingState
from app.services.review.runs import (
    ReviewJob,
    enqueue,
    estimate_review,
    findings,
    runs,
    source,
)
from app.services.review.storage import (
    clear_findings,
    visible_references,
    without_quote,
)
from app.services.scene_context_data import ContextSize
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore

router = APIRouter(prefix="/api")
COLLECTION = "/projects/{project_id}/reviews"
SCENE_COLLECTION = "/projects/{project_id}/scenes/{scene_id}/reviews"
RUN = COLLECTION + "/{run_id}"
FINDING = RUN + "/findings/{finding_id}"
type Offset = Annotated[int, Query(ge=0, le=2**31 - 1)]
type Limit = Annotated[int, Query(ge=1, le=100)]


class ReviewStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_id: UUID | None = None
    draft_revision: int | None = Field(default=None, ge=0, le=2**31 - 1, strict=True)

    payer: str | None = None

    @model_validator(mode="after")
    def one_source(self) -> Self:
        if (self.version_id is None) == (self.draft_revision is None):
            raise ValueError("Specify exactly one version or draft revision")
        return self


class ReviewChangeFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: ReviewFindingState


class ReviewRunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    scene_id: UUID
    version_id: UUID
    action_id: UUID | None
    status: str
    step: str | None
    outcome: str | None
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None
    erased_at: datetime | None
    counts: dict[str, object]


class ReviewRunListItem(ReviewRunSummary):
    cost_usd: str | None
    known_cost_usd: str
    unknown_cost_calls: int
    unsettled_calls: int


class ReviewPayerRunListItem(ReviewRunSummary):
    amount: Amount | None


type ReviewCostedRun = ReviewRunListItem | ReviewPayerRunListItem


class ReviewFindingOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    position: int
    reviewer: str
    kind: str
    severity: str
    agreement: str
    state: str
    paragraph: int
    start: int = Field(
        description="Inclusive offset in Unicode code points in the stored text"
    )
    end: int = Field(
        description="Exclusive offset in Unicode code points in the stored text"
    )
    utf16_start: int = Field(
        description="Inclusive offset for JavaScript string slicing"
    )
    utf16_end: int = Field(description="Exclusive offset for JavaScript string slicing")
    ambiguous: bool
    quote: str | None
    note: str | None
    basis: str | None
    refs: list[dict[str, object]]
    chosen: bool = False
    working: bool = False


type ReviewOffsetUnit = Literal["unicode_code_point"]
type ReviewBrowserOffsetUnit = Literal["utf16_code_unit"]


class ReviewRunContents(BaseModel):
    manifest: dict[str, object]
    prompt_versions: dict[str, int]
    options: dict[str, object]
    independence: str
    offset_unit: ReviewOffsetUnit = "unicode_code_point"
    browser_offset_unit: ReviewBrowserOffsetUnit = "utf16_code_unit"
    findings: list[ReviewFindingOutput]


class ReviewRunDetail(ReviewRunListItem, ReviewRunContents):
    pass


class ReviewPayerRunDetail(ReviewPayerRunListItem, ReviewRunContents):
    pass


class ReviewStarted(ReviewRunSummary):
    long_text_warning: bool


class ReviewRunPage(BaseModel):
    items: list[ReviewCostedRun]
    next_offset: int | None


class ReviewPreview(ContextSize):
    text_characters: int
    long_text_warning: bool
    calls: int = 1
    output_cap_tokens: int = MAX_TOKENS
    includes_hidden_card_sides: bool = True
    includes_style_samples: bool = False
    includes_outline_map: bool = False
    blocks: list[dict[str, object]]


class ReviewOwnKeysPreview(ReviewPreview):
    expected_low_usd: str | None
    expected_high_usd: str | None
    ceiling_usd: str | None


class ReviewPayerPreview(ReviewPreview):
    quote: Quote


@router.post(SCENE_COLLECTION + "/preview")
async def preview_review(
    project_id: UUID,
    scene_id: UUID,
    body: ReviewStart,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> ReviewOwnKeysPreview | ReviewPayerPreview:
    await begin_read_snapshot(session)
    project = await project_repository(session, user.id).get(project_id)
    prepared = await source(
        SceneStore(session, project),
        scene_id,
        body.version_id,
        body.draft_revision,
    )
    ai: AiRouter = request.app.state.ai
    payer = await choose_payer(session, user.id, ai.meter.payers, body.payer)
    estimate = await estimate_review(ai, session, project, payer, prepared)
    payload = {
        **prepared.preview.model_dump(exclude={"estimate"}),
        "text_characters": prepared.manifest["text_characters"],
        "long_text_warning": prepared.manifest["long_text_warning"],
        "blocks": prepared.manifest["block_sizes"],
    }
    if payer.id != OWN_KEYS:
        return ReviewPayerPreview(**payload, quote=payer.quote(estimate))
    expected = estimate.expected_nusd
    return ReviewOwnKeysPreview(
        **payload,
        expected_low_usd=nusd_to_usd_str(expected[0]) if expected else None,
        expected_high_usd=nusd_to_usd_str(expected[1]) if expected else None,
        ceiling_usd=nusd_to_usd_str(estimate.ceiling_nusd)
        if estimate.ceiling_nusd is not None
        else None,
    )


@router.post(SCENE_COLLECTION, status_code=202)
async def start_review(
    project_id: UUID,
    scene_id: UUID,
    body: ReviewStart,
    request: Request,
    user: CurrentUser,
    session: WriteSession,
) -> ReviewStarted:
    ai: AiRouter = request.app.state.ai
    run = await enqueue(
        session,
        ai,
        user.id,
        project_id,
        scene_id,
        body.version_id,
        body.draft_revision,
        body.payer,
    )
    job = ReviewJob(ai, request.app.state.runner, user.id, project_id, run.id)

    def spawn(_: Session) -> None:
        job.runner.spawn(job.run_id, job.execute())

    event.listen(session.sync_session, "after_commit", spawn, once=True)
    return ReviewStarted(
        **ReviewRunSummary.model_validate(run).model_dump(),
        long_text_warning=bool(run.manifest["long_text_warning"]),
    )


async def cost_rows(
    session: AsyncSession,
    owner: UUID,
    ai: AiRouter,
    rows: list[ReviewRun],
) -> list[ReviewCostedRun]:
    costs = await action_cost_totals(
        session,
        owner,
        [
            row.action_id
            for row in rows
            if row.action_id is not None and row.payer == OWN_KEYS
        ],
    )
    amounts = await payer_amounts(
        session,
        owner,
        ai.meter.payers,
        {row.action_id: row.payer for row in rows if row.action_id is not None},
    )
    items: list[ReviewCostedRun] = []
    for row in rows:
        summary = ReviewRunSummary.model_validate(row).model_dump()
        if row.payer == OWN_KEYS:
            cost = (
                costs.get(row.action_id, CostTotals())
                if row.action_id
                else CostTotals()
            )
            items.append(ReviewRunListItem(**summary, **cost.fields()))
        else:
            amount = amounts.get(row.action_id) if row.action_id else None
            items.append(ReviewPayerRunListItem(**summary, amount=amount))
    return items


async def list_reviews(
    project_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
    scene_id: UUID | None = None,
    offset: Offset = 0,
    limit: Limit = 25,
) -> ReviewRunPage:
    project = await project_repository(session, user.id).get(project_id)
    filters: tuple[ColumnElement[bool], ...] = ()
    if scene_id is not None:
        await SceneStore(session, project).live.get(scene_id)
        filters = (ReviewRun.scene_id == scene_id,)
    rows = await runs(session, project).list(
        offset=offset,
        limit=limit + 1,
        newest_first=True,
        extra=filters,
    )
    return ReviewRunPage(
        items=await cost_rows(session, user.id, request.app.state.ai, rows[:limit]),
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.get(COLLECTION)
async def list_project_reviews(
    project_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
    offset: Offset = 0,
    limit: Limit = 25,
) -> ReviewRunPage:
    return await list_reviews(
        project_id, request, user, session, offset=offset, limit=limit
    )


@router.get(SCENE_COLLECTION)
async def list_scene_reviews(
    project_id: UUID,
    scene_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
    offset: Offset = 0,
    limit: Limit = 25,
) -> ReviewRunPage:
    return await list_reviews(
        project_id, request, user, session, scene_id, offset, limit
    )


async def review(
    session: AsyncSession,
    owner: UUID,
    project_id: UUID,
    run_id: UUID,
    *,
    lock: bool = False,
) -> tuple[Project, ReviewRun]:
    project = await project_repository(session, owner).get(project_id, for_update=lock)
    run = await runs(session, project).get(run_id, for_update=lock)
    return project, run


@dataclass(frozen=True)
class TextState:
    chosen: bool
    working: bool
    erased: bool


async def current_text(
    session: AsyncSession,
    project: Project,
    run: ReviewRun,
) -> TextState:
    store = SceneStore(session, project)
    scene: Scene = await store.all.get(run.scene_id)
    versions = SceneVersions(store)
    version = await versions.generation_base(run.scene_id, run.version_id)
    erased = run.erased_at is not None or version.erased_at is not None
    if scene.deleted_at is not None or version.erased_at is not None:
        return TextState(chosen=False, working=False, erased=erased)
    draft = await versions.get_draft(run.scene_id)
    return TextState(
        chosen=scene.chosen_version_id == run.version_id,
        working=draft is not None and draft.text_hash == version.text_hash,
        erased=erased,
    )


def reference_rows(rows: list[ReviewFinding]) -> list[dict[str, object]]:
    return [ref for row in rows for ref in row.refs]


@router.get(RUN)
async def read_review(
    project_id: UUID,
    run_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> ReviewRunDetail | ReviewPayerRunDetail:
    await begin_read_snapshot(session)
    project, run = await review(session, user.id, project_id, run_id)
    text = await current_text(session, project, run)
    rows = await findings(session, project, run.id).list(
        order_by=(ReviewFinding.position.asc(),)
    )
    visible = await visible_references(session, project, reference_rows(rows))
    (summary,) = await cost_rows(session, user.id, request.app.state.ai, [run])
    output = (
        ReviewRunDetail
        if isinstance(summary, ReviewRunListItem)
        else ReviewPayerRunDetail
    )
    return output(
        **summary.model_dump(),
        manifest=run.manifest,
        options=run.options,
        prompt_versions=run.prompt_versions,
        independence=run.independence,
        findings=[finding_output(row, text, visible) for row in rows],
    )


def finding_output(
    row: ReviewFinding,
    text: TextState,
    visible: set[tuple[str, str]],
) -> ReviewFindingOutput:
    refs = [
        without_quote(ref)
        if text.erased or (str(ref["kind"]), str(ref["id"])) not in visible
        else ref
        for ref in row.refs
    ]
    updates: dict[str, object] = {
        "chosen": text.chosen,
        "working": text.working,
        "refs": refs,
    }
    if text.erased:
        updates.update({"quote": None, "note": None, "basis": None})
    return ReviewFindingOutput.model_validate(row).model_copy(update=updates)


@router.patch(FINDING)
async def change_finding(
    project_id: UUID,
    run_id: UUID,
    finding_id: UUID,
    body: ReviewChangeFinding,
    user: CurrentUser,
    session: WriteSession,
) -> ReviewFindingOutput:
    project, run = await review(session, user.id, project_id, run_id, lock=True)
    repo = findings(session, project, run.id)
    row = await repo.update(finding_id, state=body.state)
    all_findings = await repo.list()
    await runs(session, project).update(
        run.id,
        counts={
            **run.counts,
            "ignored": sum(result.state == "ignored" for result in all_findings),
            "fixed": sum(result.state == "fixed" for result in all_findings),
        },
    )
    return finding_output(
        row,
        await current_text(session, project, run),
        await visible_references(session, project, row.refs),
    )


@router.post(RUN + "/stop")
async def stop_review(
    project_id: UUID,
    run_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> ReviewRunSummary:
    _, run = await review(session, user.id, project_id, run_id)
    await session.commit()
    if run.status in ACTIVE:
        job = ReviewJob(
            request.app.state.ai, request.app.state.runner, user.id, project_id, run_id
        )
        await job.runner.cancel(run_id)
        await job.finish("cancelled")
    session.expunge(run)
    _, run = await review(session, user.id, project_id, run_id)
    return ReviewRunSummary.model_validate(run)


@router.delete(RUN, status_code=204)
async def erase_review(
    project_id: UUID,
    run_id: UUID,
    user: CurrentUser,
    session: WriteSession,
) -> Response:
    project, run = await review(session, user.id, project_id, run_id, lock=True)
    if run.status in ACTIVE:
        raise AppError("review.active", 409)
    if run.erased_at is None:
        repo = findings(session, project, run.id)
        await clear_findings(repo)
        await runs(session, project).update(run.id, erased_at=utc_now())
    return Response(status_code=204)


MARKDOWN = re.compile(r"[\\`*_{}\[\]()<>#+\-.!|&:]")


def markdown_text(text: str) -> str:
    # The export displays untrusted words as text, including Markdown and HTML syntax.
    return MARKDOWN.sub(r"\\\g<0>", " ".join(text.splitlines()))


@router.post(RUN + "/export/ticket", status_code=201)
async def issue_review_ticket(
    project_id: UUID,
    run_id: UUID,
    data: DownloadTicketInput,
    request: Request,
    response: Response,
    user: CurrentUser,
    session: SessionDependency,
) -> DownloadTicketOutput:
    await review(session, user.id, project_id, run_id)
    session_id: UUID | None = getattr(request.state, "login_session_id", None)
    if session_id is None:
        raise AppError("auth.authentication_required", 401)
    query = QueryParams(data.query)
    if "ticket" in query:
        raise AppError("auth.download_ticket_invalid", 403)
    tickets: DownloadTickets = request.app.state.download_tickets
    response.headers["Cache-Control"] = "no-store"
    return DownloadTicketOutput(
        ticket=tickets.issue(
            session_id,
            get_route_path(request.scope).removesuffix("/ticket"),
            query.multi_items(),
        )
    )


@router.get(RUN + "/export")
async def export_review(
    project_id: UUID,
    run_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> Response:
    await begin_read_snapshot(session)
    project, run = await review(session, user.id, project_id, run_id)
    tickets: DownloadTickets = request.app.state.download_tickets
    tickets.consume(request)
    version = await SceneVersions(SceneStore(session, project)).generation_base(
        run.scene_id, run.version_id
    )
    erased = run.erased_at is not None or version.erased_at is not None

    def label(key: str) -> str:
        return error_message(request, f"review.export.{key}")

    lines = [f"# {label('title')}", "", label("based_on"), ""]
    if erased:
        lines.append(label("erased"))
    else:
        rows = await findings(session, project, run.id).list(
            order_by=(ReviewFinding.position.asc(),)
        )
        for row in rows:
            classification = " · ".join(
                label(key) for key in (row.kind, row.severity, row.state)
            )
            lines.extend(
                [
                    f"## {row.position}. {classification}",
                    "",
                    f"> {markdown_text(row.quote or '')}",
                    "",
                    f"**{label('note')}** {markdown_text(row.note or '')}",
                    "",
                    f"**{label('basis')}** {markdown_text(row.basis or '')}",
                    "",
                ]
            )
    return Response(
        "\n".join(lines) + "\n",
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="review-{run.id}.md"'},
    )
