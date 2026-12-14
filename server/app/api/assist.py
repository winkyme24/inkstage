from datetime import datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from starlette.concurrency import run_in_threadpool

from app.ai.metering import actions, reserve_action
from app.ai.payer import OWN_KEYS, Amount, Quote, payer_amounts
from app.ai.types import Tier
from app.ai.usage_totals import CostTotals, action_cost_totals
from app.api.outline import TreeNode, tree_node
from app.api.scenes import ReadStore
from app.core.auth import CurrentUser
from app.core.errors import error_message
from app.core.ownership import read_from_visible
from app.db.models import Action, AssistAdoption, AssistItem, AssistRun, Entity, Scene
from app.db.session import SessionDependency
from app.services.assist.adoption import Adoption, adopt_item
from app.services.assist.adoption_records import AdoptionEffects, project_adoptions
from app.services.assist.arrange import ArrangeAdoption
from app.services.assist.context import anchored_scene_ids
from app.services.assist.figures import describe_figure_ties, figure_relation_ids
from app.services.assist.runs import (
    ACTIVE,
    CONFIRMATION_RECEIPT,
    PAYER_QUOTE,
    AssistService,
    ItemPatch,
    ItemState,
    RunCreate,
    RunStatus,
    check_scene_submission,
    create_run,
    erase,
    finding_anchors,
    item_patch,
    outline_request,
    project_runs,
    run_items,
)
from app.services.assist.tools import TOOLS, AnchorKind, ItemKind, ToolCode
from app.services.outline import OutlineStore
from app.services.projects import (
    ProjectChildRepository,
    project_children,
    project_repository,
    project_writer,
)
from app.services.scene_context import load_scene_prompts
from app.services.scene_context_data import SCENE_RUN_TOOLS
from app.services.scene_estimate import plan_request
from app.services.scene_generation import prepare_scene_generation
from app.services.scenes import SceneStore
from app.services.screenplay_outcomes import (
    ScreenplaySceneResult,
    screenplay_scene_outcomes,
)
from app.services.screenplay_runs import (
    PayerScreenplayPreview,
    ScreenplayPreview,
    ScreenplaySelection,
    prepare_screenplay_generation,
    screenplay_preview,
    screenplay_prompts,
)

router = APIRouter(prefix="/api/projects/{project_id}/assist/runs")
tools_router = APIRouter(prefix="/api/assist")


class ToolOutput(BaseModel):
    tool: ToolCode
    anchors: list[AnchorKind]
    tier: Tier
    ready: bool


@tools_router.get("/tools")
async def list_tools(
    request: Request, user: CurrentUser, session: SessionDependency
) -> list[ToolOutput]:
    ai = service(request).ai
    readiness = {
        (tier, role): await ai.has_usable_pair(session, user.id, tier, role)
        for tier, role in dict.fromkeys(
            [(tool.tier, tool.role) for tool in TOOLS.values()]
            + list(SCENE_RUN_TOOLS.values())
        )
    }
    return [
        ToolOutput(
            tool=cast(ToolCode, code),
            anchors=sorted(tool.anchors),
            tier=tool.tier,
            ready=readiness[tool.tier, tool.role],
        )
        for code, tool in TOOLS.items()
    ] + [
        ToolOutput(
            tool=cast(ToolCode, code),
            anchors=["scene"],
            tier=tier,
            ready=readiness[tier, role],
        )
        for code, (tier, role) in SCENE_RUN_TOOLS.items()
    ]


class OrderingCounts(BaseModel):
    pieces: int
    gaps: int


class ItemOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    position: int
    kind: ItemKind
    content: dict[str, object] = Field(
        description="See Answer or OptionContent for free_question, OptionContent for "
        "bridge and ground_emotion, JustifyContent for justify, GapReading or "
        "FigureContent for enrich_cast, FindingContent for stress_test, "
        "FleshOutContent for flesh_out, Ordering for arrange, and "
        "ImportedOutlineContent for import_outline, and SceneApproach for "
        "scene_approaches and SceneWriteRemarks for scene writer runs. Erased items "
        "can contain an empty object."
    )
    state: ItemState
    note: str | None
    agreement: str | None
    unanchored: bool
    verification: dict[str, object] | None
    updated_at: datetime
    adoption_id: UUID | None = None
    finding_gap_created: bool = False
    finding_rule_created: bool = False
    finding_followup_applied: bool | None = None
    ordering_counts: OrderingCounts | None = None


async def item_outputs(
    session: AsyncSession, run: AssistRun, items: list[AssistItem]
) -> list[ItemOutput]:
    anchors = await finding_anchors(session, run, items)
    active = (
        await project_adoptions(session, run.owner_id, run.project_id).list(
            limit=None,
            extra=(
                AssistAdoption.item_id.in_([item.id for item in items]),
                AssistAdoption.undone_at.is_(None),
            ),
        )
        if items
        else []
    )
    adoptions = {row.item_id: row for row in active}
    figures = [
        item for item in items if run.tool == "enrich_cast" and item.kind == "option"
    ]
    figure_ids = {ref for item in figures for ref in figure_relation_ids(item.content)}
    live_cards: dict[str, Entity] = {}
    if figure_ids:
        cards = await project_children(
            session, run.owner_id, run.project_id, Entity, Entity.deleted_at.is_(None)
        )
        live_cards = {
            str(card.id): card
            for card in await cards.list(limit=None, extra=(Entity.id.in_(figure_ids),))
        }
    figure_item_ids = {item.id for item in figures}
    outputs = []
    for item in items:
        output = ItemOutput.model_validate(item)
        if (adoption := adoptions.get(item.id)) is not None:
            output.adoption_id = adoption.id
            if run.tool == "arrange":
                effects = AdoptionEffects.model_validate(adoption.effects)
                output.ordering_counts = OrderingCounts(
                    pieces=len(effects.pieces_placed), gaps=len(effects.nodes_created)
                )
        if item.id in anchors:
            output.content["node_ids"] = anchors[item.id]
        if item.id in figure_item_ids:
            output.content = describe_figure_ties(output.content, live_cards)
        outputs.append(output)
    return outputs


class AdoptionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime


class AdoptionOutput(BaseModel):
    item: ItemOutput
    nodes: list[TreeNode]
    entity_ids: list[UUID]
    adoption: AdoptionSummary


class RunOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    tool: ToolCode
    status: RunStatus
    step: str | None
    anchor: dict[str, object]
    session_id: UUID | None
    input: dict[str, object]
    options: dict[str, object]
    manifest: dict[str, object]
    independence: str | None
    error_code: str | None
    error_message: str | None
    partial: bool
    action_id: UUID
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None
    entity_ids: list[UUID]
    quote: Quote | None = Field(default=None, exclude_if=lambda value: value is None)

    @classmethod
    def from_run(cls, run: AssistRun, request: Request) -> "RunOutput":
        values = {
            name: getattr(run, name)
            for name in cls.model_fields
            if name not in {"entity_ids", "error_message", "quote"}
        }
        payload = dict(run.input)
        values.update(input=payload, entity_ids=payload.pop("entity_ids", []))
        values["anchor"] = {
            key: value
            for key, value in run.anchor.items()
            if key not in {"attempt_scenes", "erased_scene_ids", "screenplay_outcomes"}
        }
        values["manifest"] = {
            key: value
            for key, value in run.manifest.items()
            if key
            not in {
                "pending_attempt",
                "measurements",
                CONFIRMATION_RECEIPT,
                PAYER_QUOTE,
            }
        }
        if cls is RunOutput:
            values["quote"] = run.manifest.get(PAYER_QUOTE)
        values["error_message"] = (
            error_message(request, run.error_code)
            if run.error_code is not None
            else None
        )
        return cls.model_validate(values)


class RunWithCost(RunOutput):
    cost_usd: str | None
    known_cost_usd: str
    unknown_cost_calls: int
    unsettled_calls: int


class RunWithAmount(RunOutput):
    amount: Amount | None = Field(default=None, exclude_if=lambda value: value is None)


class SceneWriteProgress(BaseModel):
    position: int
    total: int
    text: str
    scene_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)


class RunDetail(RunWithCost):
    items: list[ItemOutput]
    writing: SceneWriteProgress | None = None
    scene_outcomes: list[ScreenplaySceneResult] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )


class PayerRunDetail(RunWithAmount):
    items: list[ItemOutput]
    writing: SceneWriteProgress | None = None
    scene_outcomes: list[ScreenplaySceneResult] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )


class RunListEntry(RunWithCost):
    anchor_title: str | None


class PayerRunListEntry(RunWithAmount):
    anchor_title: str | None


def anchor_id(run: AssistRun, field: str) -> UUID | None:
    value = run.anchor.get(field)
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            return None
    return None


def service(request: Request) -> AssistService:
    return AssistService(request.app.state.ai, request.app.state.runner)


async def visible_run(
    session: AsyncSession, owner: UUID, project_id: UUID, run_id: UUID
) -> AssistRun:
    await project_repository(session, owner).get(project_id)
    return await project_runs(session, owner, project_id).get(run_id)


@router.post("", status_code=202)
async def enqueue(
    project_id: UUID,
    data: RunCreate,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> RunOutput:
    assist = service(request)
    await session.commit()
    is_screenplay = data.tool == "screenplay_adapt"
    adaptation_prompts = (
        await run_in_threadpool(screenplay_prompts) if is_screenplay else None
    )
    prompts = (
        await run_in_threadpool(load_scene_prompts)
        if data.tool in SCENE_RUN_TOOLS and not is_screenplay
        else None
    )
    async with assist.ai.meter.write.begin() as writer:
        previous = await check_scene_submission(writer, user.id, project_id, data)
        if previous is not None:
            return RunOutput.from_run(previous, request)
        run = await create_run(
            writer,
            user.id,
            project_id,
            data,
            payers=assist.ai.meter.payers,
            defer_open=True,
        )
        action = await actions(writer, user.id).get(run.action_id)
        payer = assist.ai.meter.payers[action.payer]
        scene = (
            await prepare_scene_generation(
                assist,
                writer,
                run,
                prompts,
                error_message(request, "scenes.controls_replaced"),
                error_message(request, "scenes.extra_remarks_delimiter"),
                error_message(
                    request,
                    "scenes.continuation_base_erased"
                    if run.tool == "scene_continue"
                    else "scenes.base_erased",
                ),
                data.budget_confirmation,
                context_digest_expected=data.scene_submission.context_digest
                if data.scene_submission is not None
                else None,
                revise_cut_remark=error_message(request, "scenes.revise_cut"),
                continuation_repeat_remark=error_message(
                    request, "scenes.continuation_repeat_removed"
                ),
                continuation_limit_remark=error_message(
                    request, "scenes.continuation_limit"
                ),
                payer=payer,
            )
            if prompts is not None
            else None
        )
        if adaptation_prompts is not None:
            project = await project_repository(writer, user.id).get(project_id)
            scene = await prepare_screenplay_generation(
                assist,
                SceneStore(writer, project),
                run,
                adaptation_prompts,
                data.budget_confirmation,
                data.skip_over_budget is True,
                data.skip_no_room is True,
                error_message(request, "scenes.controls_replaced"),
                error_message(request, "scenes.extra_remarks_delimiter"),
                error_message(request, "scenes.base_erased"),
                error_message(request, "scenes.adaptation_cut"),
                expected_context=data.scene_submission.context_digest
                if data.scene_submission is not None
                else None,
                tier=data.options.screenplay_tier or "strong",
                payer=payer,
            )
        if payer.id != OWN_KEYS:
            project = await project_repository(writer, user.id).get(project_id)
            store = SceneStore(writer, project)
            if scene is None:
                tool = TOOLS[run.tool]
                payload, _ = await outline_request(writer, project, run)
                plan = [
                    await plan_request(
                        assist.ai, store, payer, run.tool, tool.tier, tool.role, payload
                    )
                ]
            else:
                plan = await scene.plan(store, payer)
            estimate = await assist.ai.estimate(writer, user.id, payer.id, plan)
            await reserve_action(writer, action, payer, estimate)
            run = await project_runs(writer, user.id, project_id).update(
                run.id,
                manifest={**run.manifest, PAYER_QUOTE: vars(payer.quote(estimate))},
            )
    work = (
        scene.execute()
        if scene is not None
        else assist.execute(user.id, project_id, run.id)
    )
    try:
        assist.runner.spawn(run.id, work)
    except Exception:
        work.close()
        await assist.finish(
            user.id, project_id, run.id, "failed", error_code="internal_error"
        )
        raise
    return RunOutput.from_run(run, request)


@router.post("/screenplay-preview", response_model=ScreenplayPreview)
async def preview_adaptation(
    data: ScreenplaySelection, store: ReadStore, request: Request
) -> ScreenplayPreview | JSONResponse:
    prompts = await run_in_threadpool(screenplay_prompts)
    preview = await screenplay_preview(
        store,
        data.scene_ids,
        prompts,
        service(request).ai,
        data.tier,
        data.payer,
    )
    if isinstance(preview, PayerScreenplayPreview):
        return JSONResponse(preview.model_dump(mode="json"))
    return preview


@router.get("", response_model=list[RunListEntry])
async def list_runs(
    project_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
    tool: Annotated[ToolCode | str | None, Query()] = None,
    status: RunStatus | None = None,
    session_id: UUID | None = None,
    scene_id: UUID | None = None,
    has_options: bool = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[RunListEntry | PayerRunListEntry] | JSONResponse:
    project = await project_repository(session, user.id).get(project_id)
    filters: list[ColumnElement[bool]] = []
    if tool is not None:
        filters.append(AssistRun.tool == tool)
    if status is not None:
        filters.append(AssistRun.status == status)
    if session_id is not None:
        filters.append(AssistRun.session_id == session_id)
    if scene_id is not None:
        filters.append(AssistRun.anchor["scene_id"].as_string() == str(scene_id))
    repository = project_runs(session, user.id, project_id)
    if has_options:
        options = ProjectChildRepository(
            session, AssistItem, project, AssistItem.kind == "option"
        )
        matching = await read_from_visible(
            session,
            lambda runs, items: (
                select(runs.c.id)
                .where(select(items.c.id).where(items.c.run_id == runs.c.id).exists())
                .order_by(runs.c.created_at.desc(), runs.c.id.desc())
                .offset(offset)
                .limit(limit)
            ),
            repository.visible_rows(*filters),
            options.visible_rows(),
        )
        filters.append(AssistRun.id.in_(matching.scalars().all()))
        offset = 0
    rows = await repository.list(
        limit=limit, offset=offset, newest_first=True, extra=tuple(filters)
    )
    action_payers = {
        row.id: row.payer
        for row in await actions(session, user.id).list(
            limit=None,
            extra=(Action.id.in_([row.action_id for row in rows]),),
        )
    }
    costs = await action_cost_totals(
        session,
        user.id,
        [
            identifier
            for identifier, payer in action_payers.items()
            if payer == OWN_KEYS
        ],
    )
    amounts = await payer_amounts(
        session, user.id, service(request).ai.meter.payers, action_payers
    )
    anchors = {row.id: anchor_id(row, "node_id") for row in rows}
    titles = await OutlineStore(session, project).node_titles(
        {node_id for node_id in anchors.values() if node_id is not None}
    )
    scene_ids = {
        identifier for row in rows if (identifier := anchor_id(row, "scene_id"))
    }
    scene_titles = (
        {
            scene.id: scene.title
            for scene in await ProjectChildRepository(
                session, Scene, project, Scene.deleted_at.is_(None)
            ).list(limit=None, extra=(Scene.id.in_(scene_ids),))
        }
        if scene_ids
        else {}
    )
    entries = [
        (
            RunListEntry
            if action_payers[row.action_id] == OWN_KEYS
            else PayerRunListEntry
        ).model_validate(
            {
                **RunOutput.from_run(row, request).model_dump(),
                **(
                    costs.get(row.action_id, CostTotals()).fields()
                    if action_payers[row.action_id] == OWN_KEYS
                    else {"amount": amounts.get(row.action_id)}
                ),
                "anchor_title": titles.get(node_id)
                if (node_id := anchors[row.id])
                else scene_titles.get(scene_id)
                if (scene_id := anchor_id(row, "scene_id"))
                else None,
            }
        )
        for row in rows
    ]
    if any(isinstance(entry, PayerRunListEntry) for entry in entries):
        return JSONResponse([entry.model_dump(mode="json") for entry in entries])
    return entries


@router.get("/{run_id}", response_model=RunDetail)
async def show(
    project_id: UUID,
    run_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> RunDetail | JSONResponse:
    run = await visible_run(session, user.id, project_id, run_id)
    items = await run_items(session, run).list(
        limit=None, order_by=(AssistItem.position.asc(),)
    )
    action = await actions(session, user.id).get(run.action_id)
    cost_fields: dict[str, object]
    if action.payer == OWN_KEYS:
        costs = await action_cost_totals(session, user.id, [run.action_id])
        cost_fields = dict(costs.get(run.action_id, CostTotals()).fields())
    else:
        amounts = await payer_amounts(
            session,
            user.id,
            service(request).ai.meter.payers,
            {action.id: action.payer},
        )
        cost_fields = {"amount": amounts.get(action.id)}
    progress = (
        service(request).runner.progress(run.id) if run.status in ACTIVE else None
    )
    progress_scene = None
    if progress and run.tool == "screenplay_adapt":
        identifiers = anchored_scene_ids(run.anchor)
        identifier = identifiers[progress[0] - 1]
        erased = run.anchor.get("erased_scene_ids")
        if isinstance(erased, list) and identifier in erased:
            progress = None
        else:
            progress_scene = UUID(identifier)
    detail = (RunDetail if action.payer == OWN_KEYS else PayerRunDetail).model_validate(
        {
            **RunOutput.from_run(run, request).model_dump(),
            **cost_fields,
            "items": await item_outputs(session, run, items),
            "scene_outcomes": await screenplay_scene_outcomes(session, run),
            "writing": (
                SceneWriteProgress(
                    position=progress[0],
                    total=progress[1],
                    text=progress[2],
                    scene_id=progress_scene,
                )
                if progress is not None
                else None
            ),
        }
    )
    if isinstance(detail, PayerRunDetail):
        return JSONResponse(detail.model_dump(mode="json"))
    return detail


@router.post("/{run_id}/cancel")
async def cancel(
    project_id: UUID,
    run_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> RunOutput:
    run = await visible_run(session, user.id, project_id, run_id)
    await session.commit()
    if run.status in ACTIVE:
        run = await service(request).cancel(user.id, project_id, run_id)
    return RunOutput.from_run(run, request)


@router.patch("/{run_id}/items/{item_id}")
async def patch_item(
    project_id: UUID,
    run_id: UUID,
    item_id: UUID,
    data: ItemPatch,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> ItemOutput:
    await session.commit()
    factory = service(request).ai.meter.write
    async with project_writer(factory, user.id, project_id) as (writer, project):
        run = await project_runs(writer, user.id, project_id).get(
            run_id, for_update=True
        )
        item, applied = await item_patch(writer, project, run, item_id, data)
        output = (await item_outputs(writer, run, [item]))[0]
        output.finding_followup_applied = applied
        return output


@router.post("/{run_id}/items/{item_id}/adopt", status_code=201)
async def adopt(
    project_id: UUID,
    run_id: UUID,
    item_id: UUID,
    data: Adoption | ArrangeAdoption,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> AdoptionOutput:
    await session.commit()
    factory = service(request).ai.meter.write
    async with project_writer(factory, user.id, project_id) as (writer, project):
        result = await adopt_item(writer, project, run_id, item_id, data)
        entities = await OutlineStore(writer, project).resolve_entities(
            node for branch in result.nodes for node in branch.walk()
        )
        run = await project_runs(writer, user.id, project_id).get(run_id)
        item = (await item_outputs(writer, run, [result.item]))[0]
        return AdoptionOutput(
            item=item,
            nodes=[tree_node(branch, entities, bodies=True) for branch in result.nodes],
            entity_ids=result.entity_ids,
            adoption=AdoptionSummary.model_validate(result.adoption),
        )


@router.delete("/{run_id}", status_code=204)
async def delete(
    project_id: UUID,
    run_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> None:
    run = await visible_run(session, user.id, project_id, run_id)
    await session.commit()
    assist = service(request)
    if run.status in ACTIVE:
        await assist.cancel(user.id, project_id, run_id)
    async with assist.ai.meter.write.begin() as writer:
        repo = project_runs(writer, user.id, project_id)
        await erase(repo, await repo.get(run_id, for_update=True))
