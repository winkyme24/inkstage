import logging
import re
from asyncio import CancelledError
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.metering import MeteredResult, PendingAttempt, calls
from app.ai.types import (
    CallContext,
    Capability,
    Message,
    TextBlock,
    TextDelta,
    TextRequest,
)
from app.core.errors import AppError
from app.core.user_text import UserText
from app.db.models import AssistRun
from app.services.assist.measurements import CallMeasurement, measured_call
from app.services.assist.runs import (
    ACTIVE,
    AssistService,
    project_runs,
    record_scene_measurement,
)
from app.services.entity_data import StrictFields
from app.services.projects import project_repository, project_writer
from app.services.scene_budget import confirm_scene_budget
from app.services.scene_context import (
    OUTPUT_CAPS,
    PreparedScene,
    Prompt,
    prepare_context,
    select_context,
)
from app.services.scene_context_data import SCENE_RUN_TOOLS, ContextRequest
from app.services.scene_context_limits import wire
from app.services.scene_data import (
    Flavour,
    SceneManifest,
    SceneTitle,
    Stop,
    VersionText,
    hash_text,
)
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore

logger = logging.getLogger(__name__)
PROSE_LIMIT = 30_000
PARTIAL_MINIMUM = 200
REMARKS = re.compile(r"^===REMARKS===\r?$", re.MULTILINE)
MODEL_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]")

type Sentence = Annotated[UserText, Field(min_length=1, max_length=280)]


class SceneApproach(StrictFields):
    title: SceneTitle
    flavour: Flavour
    opens_on: Sentence
    ends_on: Sentence
    carried_by: Sentence
    leaves_out: Sentence
    risk: Sentence


class ApproachOption(StrictFields):
    kind: Literal["option"]
    content: SceneApproach


class ApproachesOutput(StrictFields):
    items: Annotated[list[ApproachOption], Field(min_length=3, max_length=3)]


def approach_options(result: MeteredResult) -> ApproachesOutput:
    if result.result.stop_reason == "max_tokens":
        raise AppError("assist.output_truncated", 422)
    if result.result.stop_reason == "refusal":
        raise AppError("ai.content_refused", 422)
    try:
        parsed = ApproachesOutput.model_validate_json(result.result.text)
    except ValidationError:
        raise AppError("assist.unparseable_output", 422) from None
    if sum(row.content.flavour == "surprise" for row in parsed.items) != 1 or any(
        len(wire(row.content.model_dump(mode="json"))) > 1000 for row in parsed.items
    ):
        raise AppError("assist.unparseable_output", 422)
    return parsed


@dataclass
class DraftingCall:
    call_id: UUID | None = None
    text: str = field(default="", repr=False)
    over_limit: bool = False

    def recorded(self, call_id: UUID) -> None:
        self.call_id = call_id

    def append(self, text: str) -> None:
        # Reserve extra room for the remarks delimiter and up to five lines.
        limit = PROSE_LIMIT + 3000
        self.over_limit |= len(self.text) + len(text) > limit
        self.text += text[: limit - len(self.text)]


def unpack_version(raw: str, cleanup_remark: str) -> tuple[VersionText, bool]:
    raw, replacements = MODEL_CONTROL.subn("\ufffd", raw)
    parts = REMARKS.split(raw, maxsplit=1)
    prose = parts[0].rstrip("\r\n") if len(parts) > 1 else parts[0]
    remarks = (
        "\n".join(line[:500] for line in parts[1].strip().splitlines()[:5])
        if len(parts) > 1
        else ""
    )
    if replacements:
        remarks = "\n".join(filter(None, (remarks, cleanup_remark)))
    return VersionText(text=prose[:PROSE_LIMIT], remarks=remarks or None), (
        len(prose) > PROSE_LIMIT
    )


@dataclass(frozen=True)
class SceneGeneration:
    assist: AssistService
    owner: UUID
    project: UUID
    run_id: UUID
    scene_id: UUID
    action_id: UUID
    tool: Literal["scene_approaches", "scene_write"]
    prepared: PreparedScene = field(repr=False)
    cleanup_remark: str = field(repr=False)

    def request(self, index: int) -> TextRequest:
        system, *blocks = self.prepared.blocks_for_call(index)
        return TextRequest(
            system=TextBlock(content=system.content),
            messages=[
                Message(role="user", content=block.content, cache=block.cache)
                for block in blocks
            ],
            max_tokens=OUTPUT_CAPS[self.tool],
            json_schema=(
                ApproachesOutput.model_json_schema()
                if self.tool == "scene_approaches"
                else None
            ),
        )

    def can_start(self) -> bool:
        return not self.assist.runner.is_stopping(self.run_id)

    async def before_attempt(self, pending: PendingAttempt) -> None:
        await self.assist.record_scene_dispatch(
            self.owner, self.project, self.run_id, pending
        )

    async def stream(
        self,
        index: int,
        pending: DraftingCall,
        context: CallContext,
        request: TextRequest,
    ) -> MeteredResult:
        runner = self.assist.runner
        total = len(self.prepared.calls)
        runner.write_progress(self.run_id, index + 1, total, "")
        async with aclosing(
            self.assist.ai.stream_text(
                context,
                Capability.TEXT,
                "strong",
                request,
                can_start=self.can_start,
                on_record=pending.recorded,
                before_attempt=self.before_attempt,
            )
        ) as chunks:
            async for chunk in chunks:
                if isinstance(chunk, TextDelta):
                    pending.append(chunk.text)
                    runner.write_progress(
                        self.run_id,
                        index + 1,
                        total,
                        MODEL_CONTROL.sub("\ufffd", chunkwise_preview(pending.text)),
                    )
                else:
                    return chunk
        raise AppError("ai.outcome_unknown", 502)

    async def save(
        self,
        index: int,
        pending: DraftingCall,
        stop: Stop | None,
        measurement: CallMeasurement | None = None,
    ) -> bool:
        text, cut = unpack_version(pending.text, self.cleanup_remark)
        if pending.call_id is None or not text.text.strip():
            return False
        if (
            stop in ("failed", "cancelled", "interrupted")
            and len(text.text) < PARTIAL_MINIMUM
        ):
            return False
        if stop is None and (cut or pending.over_limit):
            stop = "max_tokens"
        factory = self.assist.ai.meter.write
        async with project_writer(factory, self.owner, self.project) as (
            session,
            project,
        ):
            repo = project_runs(session, self.owner, self.project)
            run = await repo.get(self.run_id, for_update=True)
            if run.status not in ACTIVE:
                return False
            call = await calls(session, self.owner).get(pending.call_id)
            trace = self.prepared.manifest_for_call(index)
            manifest = SceneManifest(
                **trace.model_dump(),
                provider=call.provider,
                model=call.model,
                call_id=call.id,
            )
            block = self.prepared.calls[index]
            await SceneVersions(SceneStore(session, project)).add_generated(
                self.scene_id,
                self.run_id,
                text,
                manifest,
                parent_ids=[],
                title=block.title,
                flavour=block.flavour,
                stop=stop,
            )
            await record_scene_measurement(repo, run, measurement)
        return True

    async def save_interrupted(
        self, index: int, pending: DraftingCall, stop: Stop
    ) -> bool:
        try:
            return await self.save(index, pending, stop)
        except Exception as exc:
            logger.error(
                "Scene run %s could not store partial text: %s",
                self.run_id,
                type(exc).__name__,
            )
            return False

    async def execute(self) -> None:
        runner = self.assist.runner
        role = SCENE_RUN_TOOLS[self.tool][1]
        context = CallContext(self.owner, self.action_id, self.project, role)
        written = 0
        skipped = 0
        current = DraftingCall()
        index = 0
        try:
            trace = (
                self.prepared.manifest_for_call(0)
                if self.tool == "scene_approaches"
                else self.prepared.trace
            )
            if not await self.assist.start_scene(
                self.owner, self.project, self.run_id, trace.model_dump(mode="json")
            ):
                return
            if not self.can_start():
                raise CancelledError
            if self.tool == "scene_approaches":
                request = self.request(0)
                result = await self.assist.ai.generate_text(
                    context,
                    Capability.TEXT,
                    "fast",
                    request,
                    can_start=self.can_start,
                    before_attempt=self.before_attempt,
                )
                options = approach_options(result)
                with runner.saving(self.run_id):
                    await self.assist.finish(
                        self.owner,
                        self.project,
                        self.run_id,
                        "succeeded",
                        items=[(item.kind, item.content) for item in options.items],
                        measurement=measured_call(request, result),
                    )
                return
            for index in range(len(self.prepared.calls)):
                current = DraftingCall()
                if not self.can_start():
                    raise CancelledError
                request = self.request(index)
                try:
                    result = await self.stream(index, current, context, request)
                except AppError as exc:
                    if exc.code != "ai.content_refused":
                        raise
                    skipped += 1
                    runner.clear_progress(self.run_id)
                    continue
                if result.result.stop_reason == "refusal":
                    skipped += 1
                    runner.clear_progress(self.run_id)
                    continue
                current.text = result.result.text[: PROSE_LIMIT + 3000]
                current.over_limit |= result.result.text != current.text
                finished, current = current, DraftingCall()
                with runner.saving(self.run_id):
                    if await self.save(
                        index,
                        finished,
                        "max_tokens"
                        if result.result.stop_reason == "max_tokens"
                        else None,
                        measured_call(request, result),
                    ):
                        written += 1
                    else:
                        raise AppError("assist.unparseable_output", 422)
                    runner.clear_progress(self.run_id)
            if not self.can_start():
                raise CancelledError
            if not written:
                raise AppError(
                    "ai.content_refused" if skipped else "assist.unparseable_output",
                    422,
                )
            with runner.saving(self.run_id):
                await self.assist.finish(
                    self.owner,
                    self.project,
                    self.run_id,
                    "succeeded",
                    partial=bool(skipped),
                )
        except CancelledError:
            status = runner.stop_status(self.run_id)
            with runner.saving(self.run_id):
                saved = await self.save_interrupted(index, current, status)
                await self.assist.finish(
                    self.owner,
                    self.project,
                    self.run_id,
                    status,
                    partial=bool(saved or written),
                )
            raise
        except Exception as exc:
            code = exc.code if isinstance(exc, AppError) else "internal_error"
            if not isinstance(exc, AppError):
                logger.error(
                    "Scene run %s failed with %s", self.run_id, type(exc).__name__
                )
            with runner.saving(self.run_id):
                was_stopped = not self.can_start()
                stop = runner.stop_status(self.run_id) if was_stopped else "failed"
                partial = bool(
                    await self.save_interrupted(index, current, stop) or written
                )
                await self.assist.finish(
                    self.owner,
                    self.project,
                    self.run_id,
                    "succeeded" if partial and not was_stopped else stop,
                    partial=partial,
                    error_code=code if not was_stopped else None,
                )
        finally:
            runner.clear_progress(self.run_id)


def chunkwise_preview(text: str) -> str:
    # A delimiter may be split across chunks; never reveal its remarks in prose.
    end = REMARKS.search(text)
    return text[: end.start() if end else PROSE_LIMIT][:PROSE_LIMIT]


async def prepare_scene_generation(
    assist: AssistService,
    session: AsyncSession,
    run: AssistRun,
    prompts: dict[str, Prompt],
    cleanup_remark: str,
    budget_confirmation: str | None = None,
) -> SceneGeneration:
    project = await project_repository(session, run.owner_id).get(run.project_id)
    request = ContextRequest.model_validate({**run.input, "tool": run.tool})
    assert request.tool in ("scene_approaches", "scene_write")
    scene_id = UUID(str(run.anchor["scene_id"]))
    store = SceneStore(session, project)
    source, prepared = await prepare_context(
        store, scene_id, request, prompts, save_draft_base=True
    )
    context = select_context(source, request, prepared)
    context_digest = hash_text(
        ":".join(hash_text(block.content) for block in context.common)
        + ":"
        + ":".join(hash_text(call.block.content) for call in context.calls)
    )
    await confirm_scene_budget(
        store, source.scene, source.writing, run, budget_confirmation, context_digest
    )
    return SceneGeneration(
        assist,
        run.owner_id,
        run.project_id,
        run.id,
        scene_id,
        run.action_id,
        request.tool,
        context,
        cleanup_remark,
    )
