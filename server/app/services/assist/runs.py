import logging
from asyncio import CancelledError
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.ai.metering import (
    PendingAttempt,
    actions,
    calls,
    create_action,
    finish_action,
    record_unfinished_attempt,
)
from app.ai.payer import Payers, choose_payer
from app.ai.router import AiRouter
from app.ai.types import CallContext, Capability, TextBlock, TextRequest, Tier
from app.core.errors import AppError
from app.core.ownership import OwnedRepository
from app.core.user_text import UserJsonObject, UserText
from app.db.base import utc_now
from app.db.models import (
    AssistAdoption,
    AssistItem,
    AssistRun,
    Entity,
    ModelCall,
    OutlineNode,
    Project,
    User,
)
from app.services.assist.adoption_records import already_adopted, project_adoptions
from app.services.assist.arrange import Ordering, Snapshot, prepare_ordering
from app.services.assist.context import (
    Anchor,
    assemble_context,
    entities,
    import_depth,
    ordered_outline,
    validate_anchor,
    validate_scene_anchor,
)
from app.services.assist.figures import figure_card, match_card
from app.services.assist.finding_followups import (
    FindingFollowup,
    apply_finding_followup,
)
from app.services.assist.import_outline import import_nodes
from app.services.assist.measurements import (
    CallMeasurement,
    measured_call,
    with_measurement,
)
from app.services.assist.tools import (
    ITEM_STATES,
    TOOLS,
    Fields,
    Figure,
    Option,
    parse_items,
    prompt,
)
from app.services.entity_data import entity_validation_error, invalid_field
from app.services.outline import OutlineStore
from app.services.outline_data import EntityIds
from app.services.projects import project_repository, project_writer
from app.services.runner import Runner
from app.services.scene_context_data import SCENE_RUN_TOOLS, ContextRequest
from app.services.scene_data import Digest
from app.services.screenplay_outcomes import (
    ScreenplayOutcome,
    ScreenplaySceneOutcome,
    with_screenplay_outcome,
)

logger = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
type RunStatus = Literal[
    "queued", "running", "succeeded", "failed", "interrupted", "cancelled"
]
type TerminalStatus = Literal["succeeded", "failed", "interrupted", "cancelled"]
type ItemState = Literal["open", "picked", "dismissed", "ignored", "fixed", "answered"]


class RunOptions(Fields):
    second_review: bool = False
    auto_context: bool = True
    screenplay_tier: Tier | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class SceneSubmission(Fields):
    previous_run_id: UUID | None
    context_digest: Digest


class RunCreate(Fields):
    tool: Annotated[UserText, Field(min_length=1, max_length=32)]
    anchor: Anchor = Field(default_factory=Anchor)
    input: UserJsonObject = Field(default_factory=dict)
    entity_ids: EntityIds = Field(default_factory=list)
    session_id: UUID | None = None
    scene_submission: SceneSubmission | None = None
    options: RunOptions = Field(default_factory=RunOptions)
    payer: str | None = Field(default=None, min_length=1)
    budget_confirmation: (
        Annotated[str, Field(pattern=r"^[0-9]{1,12}\.[a-f0-9]{64}$")] | None
    ) = None
    skip_over_budget: bool | None = None
    skip_no_room: bool | None = None


class ItemPatch(Fields):
    state: ItemState | None = None
    note: Annotated[UserText, Field(max_length=500)] | None = None
    followup: FindingFollowup | None = None

    @model_validator(mode="after")
    def reject_null_state(self) -> "ItemPatch":
        if "state" in self.model_fields_set and self.state is None:
            raise invalid_field("body.state", "null_not_allowed")
        return self


def runs(session: AsyncSession, owner: UUID) -> OwnedRepository[AssistRun]:
    return OwnedRepository(session, AssistRun, owner, AssistRun.erased_at.is_(None))


def project_runs(
    session: AsyncSession,
    owner: UUID,
    project_id: UUID,
    *,
    include_erased: bool = False,
) -> OwnedRepository[AssistRun]:
    scope = AssistRun.project_id == project_id
    if not include_erased:
        scope = scope & AssistRun.erased_at.is_(None)
    return OwnedRepository(session, AssistRun, owner, scope)


def run_items(session: AsyncSession, run: AssistRun) -> OwnedRepository[AssistItem]:
    return OwnedRepository(
        session,
        AssistItem,
        run.owner_id,
        (AssistItem.project_id == run.project_id) & (AssistItem.run_id == run.id),
    )


async def record_screenplay_selection(
    session: AsyncSession,
    run: AssistRun,
    selected: list[UUID],
    skipped: list[UUID],
    outcomes: list[ScreenplaySceneOutcome],
) -> None:
    await project_runs(session, run.owner_id, run.project_id).update(
        run.id,
        anchor={
            "scene_ids": [str(scene_id) for scene_id in selected],
            "skipped_scene_ids": [str(scene_id) for scene_id in skipped],
            "screenplay_outcomes": [
                entry.model_dump(mode="json") for entry in outcomes
            ],
        },
    )


async def finding_anchors(
    session: AsyncSession, run: AssistRun, items: list[AssistItem]
) -> dict[UUID, list[str]]:
    anchors: dict[UUID, list[str]] = {}
    for item in items:
        ids = item.content.get("node_ids")
        if item.kind == "finding" and isinstance(ids, list):
            anchors[item.id] = ids
    if not anchors:
        return {}
    live = {
        str(node.id)
        for node in await OwnedRepository(
            session,
            OutlineNode,
            run.owner_id,
            (OutlineNode.project_id == run.project_id)
            & OutlineNode.deleted_at.is_(None),
        ).list(
            limit=None,
            extra=(
                OutlineNode.id.in_(
                    {UUID(ref) for refs in anchors.values() for ref in refs}
                ),
            ),
        )
    }
    return {
        identifier: [ref for ref in refs if ref in live]
        for identifier, refs in anchors.items()
    }


CONFIRMATION_RECEIPT = "budget_confirmation_receipt"
PAYER_QUOTE = "payer_quote"


def confirmation_receipt(token: str) -> str:
    return sha256(token.encode("ascii")).hexdigest()


async def check_scene_submission(
    session: AsyncSession, owner: UUID, project_id: UUID, data: RunCreate
) -> AssistRun | None:
    """Serialize an opt-in submission with the scene run it was previewed after."""
    submission = data.scene_submission
    if submission is None:
        return None
    is_screenplay = data.tool == "screenplay_adapt"
    if data.tool not in SCENE_RUN_TOOLS or (
        data.anchor.scene_id is None and not (is_screenplay and data.anchor.scene_ids)
    ):
        raise invalid_field("body.scene_submission", "value_error")
    if data.session_id is None:
        raise invalid_field("body.session_id", "value_error")
    # Use the same project lock as enqueue. SQLite serializes these write
    # transactions, and PostgreSQL holds this lock through prepare and commit.
    await project_repository(session, owner).get(project_id, for_update=True)
    anchor = (
        AssistRun.tool == "screenplay_adapt"
        if is_screenplay
        else AssistRun.anchor["scene_id"].as_string() == str(data.anchor.scene_id)
    )
    repeats = await project_runs(session, owner, project_id, include_erased=True).list(
        limit=1, extra=(anchor, AssistRun.session_id == data.session_id)
    )
    if repeats:
        previous = repeats[0]
        if previous.erased_at is None and previous.tool == data.tool:
            if data.payer is not None:
                action = await actions(session, owner).get(previous.action_id)
                if action.payer != data.payer:
                    raise AppError("scenes.submission_changed", 409)
            return previous
        raise AppError("scenes.submission_changed", 409)
    repo = project_runs(session, owner, project_id)
    latest = await repo.list(limit=1, extra=(anchor,), newest_first=True)
    current = latest[0] if latest else None
    if (current.id if current else None) != submission.previous_run_id:
        raise AppError(
            "scenes.submission_changed",
            409,
            {"run_id": str(current.id)} if current else {},
        )
    active = await repo.list(limit=1, extra=(anchor, AssistRun.status.in_(ACTIVE)))
    if active:
        raise AppError("scenes.submission_changed", 409, {"run_id": str(active[0].id)})
    return None


async def create_run(
    session: AsyncSession,
    owner: UUID,
    project_id: UUID,
    data: RunCreate,
    *,
    payers: Payers | None = None,
    defer_open: bool = False,
) -> AssistRun:
    project = await project_repository(session, owner).get(project_id, for_update=True)
    tool = TOOLS.get(data.tool)
    is_scene = data.tool in SCENE_RUN_TOOLS
    is_screenplay = data.tool == "screenplay_adapt"
    requested_scenes = data.anchor.scene_ids or (
        [data.anchor.scene_id] if data.anchor.scene_id is not None else []
    )
    if data.options.screenplay_tier is not None and not is_screenplay:
        raise invalid_field("body.options.screenplay_tier", "value_error")
    if tool is None and not is_scene:
        raise invalid_field("body.tool", "assist_unknown_tool")
    if not is_scene and data.budget_confirmation is not None:
        raise invalid_field("body.budget_confirmation", "value_error")
    if data.anchor.kind not in (tool.anchors if tool is not None else {"scene"}):
        raise invalid_field("body.anchor", "assist_anchor_shape")
    if (
        data.anchor.scene_ids or data.skip_over_budget or data.skip_no_room
    ) and not is_screenplay:
        raise invalid_field("body.anchor", "assist_anchor_shape")
    if (
        is_screenplay
        and (data.skip_over_budget or data.skip_no_room)
        and data.budget_confirmation is None
        and (
            not payers
            or not (await choose_payer(session, owner, payers, data.payer)).reserves
        )
    ):
        raise invalid_field("body.budget_confirmation", "value_error")
    if data.budget_confirmation is not None:
        used = await project_runs(session, owner, project_id).list(
            limit=1,
            extra=(
                AssistRun.manifest[CONFIRMATION_RECEIPT].as_string()
                == confirmation_receipt(data.budget_confirmation),
            ),
            options=(load_only(AssistRun.id, raiseload=True),),
        )
        if used:
            raise AppError(
                "scenes.budget_confirmation_used", 409, {"run_id": str(used[0].id)}
            )
    if (
        data.tool == "bridge"
        and data.anchor.after_id is None
        and data.anchor.before_id is None
    ):
        raise invalid_field("body.anchor", "assist_anchor_shape")
    inputs: dict[str, object]
    try:
        if is_scene:
            if (
                data.entity_ids
                or "tool" in data.input
                or "payer" in data.input
                or data.options.second_review
                or not data.options.auto_context
            ):
                raise invalid_field("body.input", "value_error")
            if is_screenplay:
                if data.input:
                    raise invalid_field("body.input", "value_error")
                inputs = (
                    {"tier": data.options.screenplay_tier}
                    if data.options.screenplay_tier is not None
                    else {}
                )
            else:
                inputs = ContextRequest.model_validate(
                    {**data.input, "tool": data.tool}
                ).model_dump(mode="json", exclude={"tool"}, exclude_none=True)
                if "format" not in data.input:
                    inputs.pop("format", None)
        else:
            assert tool is not None
            inputs = tool.input_model.model_validate(data.input).model_dump(mode="json")
    except ValidationError as exc:
        raise entity_validation_error(exc, "body.input") from None

    # Every enqueue for this owner locks the same account row on PostgreSQL.
    # SQLite's immediate writer serializes enqueue across projects.
    await session.execute(select(User.id).where(User.id == owner).with_for_update())
    if (
        len(
            await runs(session, owner).list(
                limit=2, extra=(AssistRun.status.in_(ACTIVE),)
            )
        )
        >= 2
    ):
        raise AppError("assist.too_many_runs", 429)
    nodes = [] if is_scene else await OutlineStore(session, project).list_nodes()
    if is_screenplay:
        for scene_id in requested_scenes:
            await validate_scene_anchor(session, project, scene_id)
    elif data.anchor.scene_id is not None:
        await validate_scene_anchor(session, project, data.anchor.scene_id)
    else:
        validate_anchor(data.anchor, nodes)
    if data.tool == "arrange" and all(node.position is not None for node in nodes):
        raise invalid_field("body.anchor", "assist_nothing_to_arrange")
    if data.tool == "ground_emotion":
        anchored = next(node for node in nodes if node.id == data.anchor.node_id)
        if not (anchored.purpose or "").strip():
            raise invalid_field("body.anchor.node_id", "assist_purpose_required")
    if data.tool == "import_outline":
        import_depth(data.anchor, ordered_outline(nodes))
    if data.entity_ids:
        known = await entities(session, project).list(
            limit=None, extra=(Entity.id.in_(data.entity_ids),)
        )
        found = {entity.id for entity in known}
        for i, identifier in enumerate(data.entity_ids):
            if identifier not in found:
                raise invalid_field(f"body.entity_ids.{i}", "reference_missing")
    if not is_scene:
        inputs["entity_ids"] = [str(identifier) for identifier in data.entity_ids]
    action = await create_action(
        session,
        owner,
        f"assist.{data.tool}",
        project_id,
        payers=payers,
        requested=data.payer,
        defer_open=defer_open,
    )
    return await project_runs(session, owner, project_id).create(
        project_id=project_id,
        tool=data.tool,
        status="queued",
        anchor=(
            {"scene_ids": [str(value) for value in requested_scenes]}
            if is_screenplay
            else {"scene_id": str(data.anchor.scene_id)}
            if is_scene
            else data.anchor.model_dump(mode="json", exclude_unset=True)
        ),
        session_id=data.session_id,
        input=inputs,
        options=data.options.model_dump(mode="json"),
        manifest={},
        action_id=action.id,
    )


async def complete(
    repo: OwnedRepository[AssistRun],
    run: AssistRun,
    status: TerminalStatus,
    *,
    payers: Payers,
    settle_pending: bool = True,
    **values: object,
) -> AssistRun:
    now = utc_now()
    action_status = "interrupted" if status == "cancelled" else status
    await finish_action(
        repo.session,
        run.owner_id,
        run.action_id,
        action_status,
        finished_at=now,
        settle_pending=settle_pending,
        payers=payers,
    )
    return await repo.update(
        run.id, status=status, step=None, finished_at=now, updated_at=now, **values
    )


async def record_scene_measurement(
    repo: OwnedRepository[AssistRun],
    run: AssistRun,
    measurement: CallMeasurement | None,
) -> None:
    if measurement is not None:
        await repo.update(run.id, manifest=with_measurement(run.manifest, measurement))


async def interrupt_stale_runs(
    session: AsyncSession,
    owners: Iterable[UUID] | None = None,
    *,
    payers: Payers,
    settle_pending: bool = True,
) -> None:
    stale = AssistRun.status.in_(ACTIVE) | AssistRun.manifest["pending_attempt"][
        "number"
    ].as_integer().is_not(None)
    if owners is None:
        owners = await session.scalars(select(User.id))
    for owner in owners:
        repo = OwnedRepository(session, AssistRun, owner, true())
        for run in await repo.list(limit=None, extra=(stale,)):
            manifest = await settle_legacy_scene_attempt(session, run)
            if run.status in ACTIVE:
                await complete(
                    repo,
                    run,
                    "interrupted",
                    settle_pending=settle_pending,
                    payers=payers,
                    manifest=manifest,
                )
            else:
                if settle_pending:
                    await finish_action(
                        session,
                        owner,
                        run.action_id,
                        "interrupted",
                        finished_at=utc_now(),
                        payers=payers,
                    )
                await repo.update(run.id, manifest=manifest)


async def settle_legacy_scene_attempt(
    session: AsyncSession, run: AssistRun
) -> dict[str, object]:
    manifest = dict(run.manifest)
    # Upgrade compatibility for scene attempts committed by earlier releases.
    value = manifest.pop("pending_attempt", None)
    if value is not None and (tool := SCENE_RUN_TOOLS.get(run.tool)) is not None:
        await record_unfinished_attempt(
            session,
            CallContext(run.owner_id, run.action_id, run.project_id, tool[1]),
            PendingAttempt.model_validate(value),
        )
    return manifest


async def interrupt_project_runs(
    session: AsyncSession,
    owner_id: UUID,
    project_id: UUID,
    *,
    payers: Payers,
) -> list[UUID]:
    # The project update blocks new enqueues. Lock each run against finish()
    # so a result either commits before deletion or leaves the run interrupted.
    repo = project_runs(session, owner_id, project_id, include_erased=True)
    active = await repo.list(
        limit=None,
        extra=(AssistRun.status.in_(ACTIVE),),
        options=(load_only(AssistRun.id, raiseload=True),),
    )
    # Updating one run may expire other rows in the session.
    active_ids = [run.id for run in active]
    interrupted = []
    for run_id in active_ids:
        run = await repo.get(run_id, for_update=True)
        if run.status in ACTIVE:
            # The running task can still have provider usage in memory.
            await complete(
                repo,
                run,
                "interrupted",
                settle_pending=run.status == "queued",
                payers=payers,
            )
            interrupted.append(run_id)
    return interrupted


async def item_patch(
    session: AsyncSession,
    project: Project,
    run: AssistRun,
    item_id: UUID,
    data: ItemPatch,
) -> tuple[AssistItem, bool | None]:
    repo = run_items(session, run)
    item = await repo.get(item_id)
    if data.state is not None and data.state != item.state:
        active = await project_adoptions(session, run.owner_id, run.project_id).list(
            limit=1,
            extra=(
                AssistAdoption.item_id == item.id,
                AssistAdoption.undone_at.is_(None),
            ),
        )
        if active:
            raise already_adopted(active[0])
    if data.state is not None and data.state not in ITEM_STATES[item.kind]:
        raise invalid_field("body.state", "assist_item_state")
    values = data.model_dump(exclude_unset=True, exclude={"followup"})
    applied = None
    if data.followup is not None:
        followup = await apply_finding_followup(session, project, item, data.followup)
        applied = bool(followup)
        values.update(followup)
    if values:
        item = await repo.update(item.id, updated_at=utc_now(), **values)
    return item, applied


async def erase(repo: OwnedRepository[AssistRun], run: AssistRun) -> None:
    items = run_items(repo.session, run)
    for item in await items.list(limit=None):
        await items.update(
            item.id, content={}, note=None, verification=None, updated_at=utc_now()
        )
    now = utc_now()
    scene_id = run.anchor.get("scene_id")
    anchor: dict[str, str] = {}
    if isinstance(scene_id, str):
        try:
            anchor = {"scene_id": str(UUID(scene_id))}
        except ValueError:
            pass
    await repo.update(
        run.id,
        anchor=run.anchor if run.tool == "screenplay_adapt" else anchor,
        input={},
        manifest={},
        erased_at=now,
        updated_at=now,
        **({"options": {}} if anchor else {}),
    )


def resolve_names(
    option: Option, cards: list[Entity], *, new_name: str | None = None
) -> dict[str, object]:
    output = option.model_dump(mode="json")
    nodes = []
    for node in option.nodes:
        values = node.model_dump(mode="json")
        ids: list[str] = []
        unmatched: list[str] = []
        for name in node.entity_names:
            if name == new_name:
                ids.append("new:0")
            elif (match := match_card(name, cards)) is not None:
                ids.append(str(match.id))
            else:
                unmatched.append(name)
        values.update(entity_ids=list(dict.fromkeys(ids)), entity_names=unmatched)
        nodes.append(values)
    output["nodes"] = nodes
    return output


def enrich_items(
    items: list[tuple[str, BaseModel]], cards: list[Entity], map_nodes: object
) -> tuple[list[tuple[str, dict[str, object]]], bool]:
    assert isinstance(map_nodes, dict)
    gaps: list[tuple[str, dict[str, object]]] = []
    figures: list[tuple[str, dict[str, object]]] = []
    for kind, content in items:
        if isinstance(content, Figure):
            details = resolve_names(content, cards, new_name=content.name)
            if content.enters_at not in map_nodes:
                details["enters_at"] = None
            card, targets = figure_card(content, cards)
            details["cards"] = [card.model_dump(mode="json")]
            details["tie_targets"] = targets
            figures.append((kind, details))
        else:
            gaps.append((kind, content.model_dump(mode="json")))
    partial = len(gaps) + len(figures) != len(items) or items[0][0] != "answer"
    return gaps + figures, partial


async def outline_request(
    session: AsyncSession, project: Project, run: AssistRun
) -> tuple[TextRequest, dict[str, object]]:
    tool = TOOLS[run.tool]
    versions, system = prompt(run.tool, tool, run.input)
    messages, manifest = await assemble_context(session, project, run)
    manifest["prompts"] = versions
    return TextRequest(
        system=TextBlock(content=system, cache=True),
        messages=messages,
        max_tokens=tool.max_tokens,
        json_schema=tool.output_model.model_json_schema(),
    ), manifest


@dataclass
class AssistService:
    ai: AiRouter
    runner: Runner

    async def record_screenplay_outcome(
        self,
        owner: UUID,
        project_id: UUID,
        run_id: UUID,
        scene_id: UUID,
        outcome: ScreenplayOutcome,
    ) -> None:
        async with self.ai.meter.completion.begin() as session:
            repo = project_runs(session, owner, project_id)
            try:
                run = await repo.get(run_id, for_update=True)
            except AppError as exc:
                if exc.code == "not_found":
                    return
                raise
            await repo.update(
                run.id,
                anchor=with_screenplay_outcome(run, scene_id, outcome),
                updated_at=utc_now(),
            )

    async def record_scene_dispatch(
        self,
        session: AsyncSession,
        owner: UUID,
        project_id: UUID,
        run_id: UUID,
        pending: PendingAttempt,
        *,
        scene_id: UUID | None = None,
        check_scene: Callable[[AsyncSession, Project], Awaitable[None]] | None = None,
    ) -> None:
        if check_scene is not None:
            project = await project_repository(session, owner).get(
                project_id, for_update=True
            )
            await check_scene(session, project)
        repo = project_runs(session, owner, project_id)
        run = await repo.get(run_id, for_update=True)
        if run.status not in ACTIVE or self.runner.is_stopping(run_id):
            raise CancelledError
        if scene_id is not None:
            anchor = dict(run.anchor)
            erased = anchor.get("erased_scene_ids", [])
            if isinstance(erased, list) and str(scene_id) in erased:
                raise AppError("scenes.adaptation_scene_erased", 409)
            attempts = anchor.get("attempt_scenes")
            anchor["attempt_scenes"] = {
                **(attempts if isinstance(attempts, dict) else {}),
                str(pending.number): str(scene_id),
            }
            await repo.update(run_id, anchor=anchor, updated_at=utc_now())

    async def start_scene(
        self,
        owner: UUID,
        project_id: UUID,
        run_id: UUID,
        context_manifest: dict[str, object],
    ) -> bool:
        async with self.ai.meter.write.begin() as session:
            repo = project_runs(session, owner, project_id)
            run = await repo.get(run_id, for_update=True)
            if run.status != "queued":
                return False
            await repo.update(
                run_id,
                status="running",
                step="generate",
                manifest={**run.manifest, "scene_context": context_manifest},
                updated_at=utc_now(),
            )
            return True

    async def cancel(self, owner: UUID, project_id: UUID, run_id: UUID) -> AssistRun:
        await self.runner.cancel(run_id)
        # The task may have been cancelled before its coroutine ever started.
        async with self.ai.meter.write.begin() as session:
            repo = project_runs(session, owner, project_id)
            run = await repo.get(run_id, for_update=True)
            if run.status in ACTIVE:
                run = await complete(
                    repo, run, "cancelled", payers=self.ai.meter.payers
                )
            return run

    async def execute(self, owner: UUID, project_id: UUID, run_id: UUID) -> None:
        try:
            async with self.ai.meter.write.begin() as session:
                repo = project_runs(session, owner, project_id)
                run = await repo.get(run_id, for_update=True)
                if run.status != "queued":
                    return
                project = await project_repository(session, owner).get(project_id)
                tool = TOOLS[run.tool]
                request, manifest = await outline_request(session, project, run)
                await repo.update(
                    run.id,
                    status="running",
                    step="generate",
                    manifest=manifest,
                    updated_at=utc_now(),
                )
            result = await self.ai.generate_text(
                CallContext(owner, run.action_id, project_id, tool.role),
                Capability.TEXT,
                tool.tier,
                request,
                can_start=lambda: not self.runner.is_stopping(run_id),
                recording=lambda: self.runner.saving(run_id),
            )
            if result.result.stop_reason == "max_tokens":
                raise AppError("assist.output_truncated", 422)
            if run.tool == "import_outline":
                text = run.input["text"]
                depth = manifest["import_depth"]
                assert isinstance(text, str) and isinstance(depth, int)
                outline, partial = import_nodes(result.result.text, text, depth)
                parsed: list[tuple[str, BaseModel]] = [("option", outline)]
            else:
                parsed, partial = parse_items(
                    tool, result.result.text, run.input, node_map=manifest["nodes"]
                )
            with self.runner.saving(run_id):
                await self.finish(
                    owner,
                    project_id,
                    run_id,
                    "succeeded",
                    items=parsed,
                    partial=partial,
                    measurement=measured_call(request, result),
                )
        except CancelledError:
            await self.finish(
                owner, project_id, run_id, self.runner.stop_status(run_id)
            )
            raise
        except AppError as exc:
            with self.runner.saving(run_id):
                await self.finish(
                    owner, project_id, run_id, "failed", error_code=exc.code
                )
        except Exception as exc:
            logger.error("Assist run %s failed with %s", run_id, type(exc).__name__)
            with self.runner.saving(run_id):
                await self.finish(
                    owner, project_id, run_id, "failed", error_code="internal_error"
                )

    async def finish(
        self,
        owner: UUID,
        project_id: UUID,
        run_id: UUID,
        status: TerminalStatus,
        *,
        items: list[tuple[str, BaseModel]] | None = None,
        partial: bool = False,
        error_code: str | None = None,
        measurement: CallMeasurement | None = None,
        preserve_interrupted: bool = False,
        failed_screenplay_scene: UUID | None = None,
    ) -> None:
        async with project_writer(
            self.ai.meter.completion, owner, project_id, include_deleted=True
        ) as (session, _):
            repo = project_runs(session, owner, project_id, include_erased=True)
            try:
                run = await repo.get(run_id, for_update=True)
            except AppError as exc:
                if preserve_interrupted and exc.code == "not_found":
                    return
                raise
            if run.status not in ACTIVE:
                await finish_action(
                    session,
                    owner,
                    run.action_id,
                    "interrupted",
                    finished_at=utc_now(),
                    payers=self.ai.meter.payers,
                )
            if run.erased_at is not None:
                return
            interrupted = preserve_interrupted and run.status == "interrupted"
            if run.status not in ACTIVE and not interrupted:
                return
            manifest = with_measurement(run.manifest, measurement)
            attempts = await calls(session, owner).list(
                limit=None,
                extra=(ModelCall.action_id == run.action_id,),
                order_by=(ModelCall.attempt.asc(),),
            )
            if attempts:
                manifest["steps"] = [
                    {
                        "provider": attempt.provider,
                        "model": attempt.model,
                        "call_id": str(attempt.id),
                    }
                    for attempt in attempts
                ]
            cards: list[Entity] = []
            if items and any(isinstance(content, Option) for _, content in items):
                # Resolve names against the project's current cards.
                cards = await OwnedRepository(
                    session,
                    Entity,
                    owner,
                    (Entity.project_id == project_id) & Entity.deleted_at.is_(None),
                ).list(limit=None)
            if run.tool == "arrange" and items is not None:
                snapshot = Snapshot.from_manifest(manifest)
                prepared = []
                for kind, ordering in items:
                    assert isinstance(ordering, Ordering)
                    try:
                        ordering, filtered = prepare_ordering(ordering, snapshot)
                    except AppError:
                        partial = True
                        continue
                    partial |= filtered
                    prepared.append((kind, ordering.model_dump(mode="json")))
                    if len(prepared) == 3:
                        break
                if not prepared:
                    status, error_code = "failed", "assist.unparseable_output"
            elif run.tool == "enrich_cast" and items:
                prepared, filtered = enrich_items(items, cards, manifest.get("nodes"))
                partial |= filtered
                if not prepared:
                    status, error_code = "failed", "assist.unparseable_output"
            else:
                prepared = [
                    (
                        kind,
                        resolve_names(content, cards)
                        if isinstance(content, Option)
                        else content.model_dump(mode="json"),
                    )
                    for kind, content in items or []
                ]
            repo_items = run_items(session, run)
            for position, (kind, content) in enumerate(prepared, start=1):
                await repo_items.create(
                    project_id=project_id,
                    run_id=run.id,
                    position=position,
                    kind=kind,
                    content=content,
                )
            anchor = (
                with_screenplay_outcome(run, failed_screenplay_scene, "failed")
                if failed_screenplay_scene is not None
                else run.anchor
            )
            if interrupted:
                await repo.update(
                    run.id,
                    anchor=anchor,
                    manifest=manifest,
                    partial=partial or run.partial,
                    updated_at=utc_now(),
                )
                return
            await complete(
                repo,
                run,
                status,
                payers=self.ai.meter.payers,
                anchor=anchor,
                manifest=manifest,
                partial=partial,
                error_code=error_code,
            )
