import logging
import re
from asyncio import CancelledError
from collections.abc import Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.estimate import PlannedCall
from app.ai.metering import MeteredResult, PendingAttempt, calls
from app.ai.payer import OWN_KEYS, Payer
from app.ai.types import (
    CallContext,
    Capability,
    Message,
    TextBlock,
    TextDelta,
    TextRequest,
    Tier,
)
from app.core.errors import AppError
from app.core.user_text import STORED_TEXT, UserText
from app.db.models import AssistItem, AssistRun, Project, SceneVersion
from app.services.assist.measurements import CallMeasurement, measured_call
from app.services.assist.runs import (
    ACTIVE,
    AssistService,
    project_runs,
    record_scene_measurement,
    run_items,
)
from app.services.assist.tools import json_items
from app.services.entity_data import StrictFields
from app.services.projects import (
    ProjectChildRepository,
    project_repository,
    project_writer,
)
from app.services.scene_budget import confirm_scene_budget
from app.services.scene_context import (
    OUTPUT_CAPS,
    PreparedScene,
    Prompt,
    prepare_context,
    select_context,
)
from app.services.scene_context_data import (
    ContextBlock,
    ContextRequest,
    SceneRunTool,
    scene_profile,
)
from app.services.scene_context_limits import wire
from app.services.scene_data import (
    PROSE_LIMIT,
    Flavour,
    SceneManifest,
    SceneTitle,
    Stop,
    VersionText,
)
from app.services.scene_estimate import plan_request, revise_quote, scene_pricing
from app.services.scene_versions import SceneVersions, save_scene_draft_version
from app.services.scenes import SceneStore
from app.services.screenplay_outcomes import ScreenplayOutcome

logger = logging.getLogger(__name__)
PARTIAL_MINIMUM = 200
REPEAT_MINIMUM = 200
REMARKS_LINE = "===REMARKS==="
REMARKS = re.compile(r"^[ \t]*===REMARKS===[ \t]*\r?$", re.MULTILINE)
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


def scene_request(
    tool: SceneRunTool, blocks: Sequence[ContextBlock], cap: int | None
) -> TextRequest:
    system, *messages = blocks
    return TextRequest(
        system=TextBlock(content=system.content),
        messages=[
            Message(role="user", content=block.content, cache=block.cache)
            for block in messages
        ],
        max_tokens=cap or OUTPUT_CAPS[tool],
        needs_output_tokens=cap,
        json_schema=ApproachesOutput.model_json_schema()
        if tool == "scene_approaches"
        else None,
    )


class SceneWriteRemarks(StrictFields):
    position: int
    text: UserText
    scene_id: UUID | None = None


def approach_options(result: MeteredResult) -> tuple[list[ApproachOption], bool, bool]:
    if result.result.stop_reason == "refusal":
        raise AppError("ai.content_refused", 422)
    raw, replacements = MODEL_CONTROL.subn("\ufffd", result.result.text)
    values = json_items(raw)
    items: list[ApproachOption] = []
    shortened = False
    adjusted = bool(replacements)
    for value in values:
        if not isinstance(value, dict) or not isinstance(
            content := value.get("content"), dict
        ):
            continue
        fields = {}
        for key in SceneApproach.model_fields:
            if not isinstance(text := content.get(key), str) or not text.strip():
                continue
            cap = 200 if key == "title" else 280
            fields[key] = MODEL_CONTROL.sub("\ufffd", text)[:cap]
        while (excess := len(wire(fields)) - 1000) > 0:
            longest = max(
                (key for key in fields if key != "flavour"),
                key=lambda key: len(fields[key]),
            )
            fields[longest] = fields[longest][: max(1, len(fields[longest]) - excess)]
        try:
            item = ApproachOption.model_validate(
                {"kind": value.get("kind"), "content": fields}
            )
        except ValidationError:
            continue
        shortened |= any(len(text) < len(content[key]) for key, text in fields.items())
        adjusted |= set(value) != {"kind", "content"} or content != fields
        items.append(item)
        if len(items) == 3:
            break
    if not items:
        raise AppError("assist.unparseable_output", 422)
    partial = (
        len(items) != 3
        or len(items) != len(values)
        or sum(row.content.flavour == "surprise" for row in items) != 1
        or result.result.stop_reason == "max_tokens"
        or shortened
        or adjusted
    )
    return items, partial, shortened


@dataclass
class DraftingCall:
    call_id: UUID | None = None
    text: str = field(default="", repr=False)
    complete: bool = False
    stop: Stop | None = None
    measurement: CallMeasurement | None = None
    version_id: UUID = field(default_factory=uuid4)

    def recorded(self, call_id: UUID) -> None:
        self.call_id = call_id

    def append(self, text: str) -> None:
        self.text += text


def unpack_version(
    raw: str, cleanup_remark: str, delimiter_remark: str
) -> tuple[str, list[str]]:
    raw, replacements = MODEL_CONTROL.subn("\ufffd", raw)
    parts = REMARKS.split(raw)
    prose = parts[0]
    if len(parts) > 1:
        prose = "\n".join(
            [prose.rstrip("\r\n"), *(part.strip("\r\n") for part in parts[1:-1])]
        )
    remarks = (
        [line[:500] for line in parts[-1].strip().splitlines()[:5]]
        if len(parts) > 1
        else []
    )
    if replacements:
        remarks.append(cleanup_remark)
    if len(parts) > 2:
        remarks.append(delimiter_remark)
    return prose, remarks


def remove_repeated_base(base: str, raw: str, *, interrupted: bool) -> tuple[str, int]:
    original = base.replace("\r\n", "\n").replace("\r", "\n")
    stripped = raw.lstrip()
    answer = stripped.replace("\r\n", "\n").replace("\r", "\n")
    if not answer:
        return raw, 0
    if original and answer.startswith(original):
        repeated = len(original)
    elif interrupted and (
        original.startswith(answer)
        or (len(answer) >= REPEAT_MINIMUM and answer in original)
    ):
        repeated = len(answer)
    else:
        repeated = 0
        if len(answer) >= REPEAT_MINIMUM:
            prefix = answer[:REPEAT_MINIMUM]
            start = original.find(prefix, max(0, len(original) - len(answer)))
            while start != -1:
                ending = original[start:]
                if answer.startswith(ending):
                    repeated = len(ending)
                    break
                start = original.find(prefix, start + 1)
    if not repeated:
        return raw, 0
    # Match normalized line breaks while retaining the provider's original seam.
    offset = repeated
    for match in re.finditer("\r\n", stripped):
        if match.start() >= offset:
            break
        offset += 1
    return stripped[offset:], repeated


@dataclass(frozen=True)
class SceneGeneration:
    assist: AssistService
    owner: UUID
    project: UUID
    run_id: UUID
    scene_id: UUID
    action_id: UUID
    tool: SceneRunTool
    prepared: PreparedScene = field(repr=False)
    cleanup_remark: str = field(repr=False)
    delimiter_remark: str = field(repr=False)
    erased_base_remark: str = field(repr=False)
    revise_cut_remark: str = field(default="", repr=False)
    continuation_repeat_remark: str = field(default="", repr=False)
    continuation_limit_remark: str = field(default="", repr=False)
    output_cap_tokens: int | None = None
    adaptation_cut_remark: str = field(default="", repr=False)
    adaptation_tier: Tier | None = None

    def request(self, index: int) -> TextRequest:
        cap = self.prepared.calls[index].output_cap_tokens or self.output_cap_tokens
        return scene_request(self.tool, self.prepared.blocks_for_call(index), cap)

    async def plan(self, store: SceneStore, payer: Payer) -> list[PlannedCall]:
        tier, role = scene_profile(
            self.tool, "screenplay" if self.prepared.calls[0].screenplay else "prose"
        )
        return [
            await plan_request(
                self.assist.ai,
                store,
                payer,
                self.tool,
                self.adaptation_tier or tier,
                role,
                self.request(index),
                call.output_characters,
            )
            for index, call in enumerate(self.prepared.calls)
        ]

    def can_start(self) -> bool:
        return not self.assist.runner.is_stopping(self.run_id)

    async def before_attempt(
        self, session: AsyncSession, pending: PendingAttempt
    ) -> None:
        await self.assist.record_scene_dispatch(
            session, self.owner, self.project, self.run_id, pending
        )

    async def note_screenplay_outcome(
        self, index: int, outcome: ScreenplayOutcome
    ) -> None:
        if (scene_id := self.prepared.calls[index].scene_id) is not None:
            await self.assist.record_screenplay_outcome(
                self.owner, self.project, self.run_id, scene_id, outcome
            )

    async def stream(
        self,
        index: int,
        pending: DraftingCall,
        context: CallContext,
        request: TextRequest,
        tier: Tier,
    ) -> MeteredResult:
        runner = self.assist.runner
        total = len(self.prepared.calls)
        runner.write_progress(self.run_id, index + 1, total, "")
        block = self.prepared.calls[index]
        earlier = block.trace.screenplay_before if block.trace is not None else None

        async def check_source(session: AsyncSession, project: Project) -> None:
            try:
                if block.scene_id is not None:
                    assert block.source_version_id is not None
                    await SceneVersions(
                        SceneStore(session, project), "prose"
                    ).get_version(block.scene_id, block.source_version_id)
                if earlier is not None:
                    await ProjectChildRepository(
                        session,
                        SceneVersion,
                        project,
                        (SceneVersion.format == "screenplay")
                        & SceneVersion.erased_at.is_(None),
                    ).get(earlier.version_id)
            except AppError as exc:
                if exc.code == "not_found":
                    raise AppError("scenes.adaptation_scene_erased", 409) from None
                raise

        async def before_attempt(
            session: AsyncSession, attempt: PendingAttempt
        ) -> None:
            await self.assist.record_scene_dispatch(
                session,
                self.owner,
                self.project,
                self.run_id,
                attempt,
                scene_id=block.scene_id,
                check_scene=check_source
                if block.scene_id is not None or earlier is not None
                else None,
            )

        async with aclosing(
            self.assist.ai.stream_text(
                context,
                Capability.TEXT,
                tier,
                request,
                can_start=self.can_start,
                on_record=pending.recorded,
                before_attempt=before_attempt,
                recording=lambda: runner.saving(self.run_id),
                plan_index=index,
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
        self, index: int, pending: DraftingCall, stop: Stop | None
    ) -> SceneVersion | None:
        if pending.call_id is None:
            return None
        prose, remarks = unpack_version(
            pending.text, self.cleanup_remark, self.delimiter_remark
        )
        partial = stop in ("failed", "cancelled", "interrupted")
        if not remarks and (
            not prose.strip() or (partial and len(prose) < PARTIAL_MINIMUM)
        ):
            return None
        block = self.prepared.calls[index]
        scene_id = block.scene_id or self.scene_id
        factory = self.assist.ai.meter.completion
        async with project_writer(
            factory, self.owner, self.project, include_deleted=True
        ) as (
            session,
            project,
        ):
            store = SceneStore(session, project)
            repo = project_runs(session, self.owner, self.project)
            try:
                await store.all.get(scene_id, for_update=True)
                run = await repo.get(self.run_id, for_update=True)
            except AppError as exc:
                if exc.code == "not_found":
                    return None
                raise
            if run.status not in ACTIVE and run.status != "interrupted":
                return None
            erased_scenes = run.anchor.get("erased_scene_ids", [])
            if isinstance(erased_scenes, list) and str(scene_id) in erased_scenes:
                return None
            versions = SceneVersions(
                store, "screenplay" if block.screenplay else "prose"
            )
            parent_ids = []
            source_version_id = block.source_version_id
            original = ""
            repeated = 0
            if prose.strip() and block.base_version_id is not None:
                base = await versions.generation_base(scene_id, block.base_version_id)
                parent_ids.append(base.id)
                source_version_id = base.source_version_id
                if base.erased_at is not None:
                    remarks.append(self.erased_base_remark)
                    if self.tool == "scene_continue" and stop is None:
                        stop = "failed"
                elif self.tool == "scene_continue":
                    original = VersionText.model_validate(
                        base.content, context=STORED_TEXT
                    ).text
                    prose, repeated = remove_repeated_base(
                        original, prose, interrupted=stop is not None
                    )
                    if repeated:
                        remarks.append(
                            self.continuation_repeat_remark.format(
                                base_count=len(original)
                            )
                        )
            keep_prose = bool(prose.strip()) and not (
                partial and len(prose) < PARTIAL_MINIMUM
            )
            if not keep_prose:
                if repeated:
                    await record_scene_measurement(repo, run, pending.measurement)
                if not remarks:
                    return None
                items = run_items(session, run)
                position = index + 1
                existing = await items.list(
                    limit=1, extra=(AssistItem.position == position,)
                )
                if not existing:
                    await items.create(
                        project_id=self.project,
                        run_id=run.id,
                        position=position,
                        kind="answer",
                        content=SceneWriteRemarks(
                            position=position,
                            text="\n".join(remarks),
                            scene_id=block.scene_id,
                        ).model_dump(mode="json", exclude_none=True),
                    )
                return None
            call = await calls(session, self.owner).get(pending.call_id)
            trace = self.prepared.manifest_for_call(index)
            manifest = SceneManifest(
                **trace.model_dump(),
                provider=call.provider,
                model=call.model,
                call_id=call.id,
            )
            joined = original + prose
            if self.tool == "scene_continue" and len(joined) > PROSE_LIMIT:
                remarks.append(self.continuation_limit_remark)
            if len(joined) > PROSE_LIMIT and stop is None:
                stop = "max_tokens"
            if self.tool == "scene_revise" and stop == "max_tokens":
                remarks.append(self.revise_cut_remark)
            if self.tool == "screenplay_adapt" and stop == "max_tokens":
                remarks.append(self.adaptation_cut_remark)
            text = VersionText.model_validate(
                {"text": joined[:PROSE_LIMIT], "remarks": "\n".join(remarks) or None},
                context=STORED_TEXT,
            )
            version = await versions.add_generated(
                scene_id,
                self.run_id,
                text,
                manifest,
                parent_ids=parent_ids,
                title=block.title,
                flavour=block.flavour,
                stop=stop,
                source_version_id=source_version_id,
                identifier=pending.version_id,
            )
            measurement = pending.measurement
            if measurement is not None and stop is not None:
                measurement = measurement.model_copy(update={"cut_short": True})
            await record_scene_measurement(repo, run, measurement)
        return version

    async def save_interrupted(
        self, index: int, pending: DraftingCall, stop: Stop
    ) -> bool:
        try:
            return (
                await self.save(
                    index, pending, pending.stop if pending.complete else stop
                )
            ) is not None
        except Exception as exc:
            logger.error(
                "Scene run %s could not store partial text: %s",
                self.run_id,
                type(exc).__name__,
            )
            return False

    async def execute(self) -> None:
        runner = self.assist.runner
        tier, role = scene_profile(
            self.tool, "screenplay" if self.prepared.calls[0].screenplay else "prose"
        )
        tier = self.adaptation_tier or tier
        context = CallContext(self.owner, self.action_id, self.project, role)
        written = 0
        skipped = 0
        refusals = 0
        unavailable = 0
        current = DraftingCall()
        index = 0
        try:
            trace = (
                self.prepared.manifest_for_call(0)
                if self.tool in {"scene_approaches", "scene_revise", "scene_continue"}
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

                async def save_approaches(result: MeteredResult) -> None:
                    options, partial, shortened = approach_options(result)
                    await self.assist.finish(
                        self.owner,
                        self.project,
                        self.run_id,
                        "succeeded",
                        measurement=measured_call(request, result),
                        items=[(item.kind, item.content) for item in options],
                        partial=partial,
                        error_code="scenes.approaches_shortened" if shortened else None,
                        preserve_interrupted=True,
                    )

                await self.assist.ai.generate_text(
                    context,
                    Capability.TEXT,
                    tier,
                    request,
                    can_start=self.can_start,
                    before_attempt=self.before_attempt,
                    recording=lambda: runner.saving(self.run_id),
                    on_result=save_approaches,
                )
                return
            for index in range(len(self.prepared.calls)):
                current = DraftingCall()
                if not self.can_start():
                    raise CancelledError
                request = self.request(index)
                try:
                    result = await self.stream(index, current, context, request, tier)
                except AppError as exc:
                    if (
                        exc.code == "scenes.adaptation_scene_erased"
                        and self.tool == "screenplay_adapt"
                    ):
                        skipped += 1
                        unavailable += 1
                        await self.note_screenplay_outcome(index, "unavailable")
                        runner.clear_progress(self.run_id)
                        continue
                    if exc.code != "ai.content_refused":
                        raise
                    current.stop = "failed"
                else:
                    if result.result.stop_reason == "refusal":
                        current.text = current.text or result.result.text
                        current.stop = "failed"
                    else:
                        current.text = result.result.text or current.text
                        current.measurement = measured_call(
                            request,
                            result,
                            self.prepared.calls[index].output_characters,
                        )
                        if result.result.stop_reason == "max_tokens":
                            current.stop = "max_tokens"
                current.complete = True
                refused = current.stop == "failed"
                refusals += refused
                with runner.saving(self.run_id):
                    version = await self.save(index, current, current.stop)
                    if version is None:
                        await self.note_screenplay_outcome(
                            index, "refused" if refused else "empty"
                        )
                    written += version is not None
                    skipped += (
                        refused
                        or version is None
                        or version.stop == "failed"
                        or (
                            self.tool == "screenplay_adapt"
                            and version.stop == "max_tokens"
                        )
                    )
                    current = DraftingCall()
                    runner.clear_progress(self.run_id)
            if not self.can_start():
                raise CancelledError
            error_code = None
            if not written:
                error_code = (
                    "scenes.adaptation_scene_erased"
                    if unavailable == len(self.prepared.calls)
                    else (
                        "ai.content_refused"
                        if skipped == refusals
                        else "assist.unparseable_output"
                    )
                )
            with runner.saving(self.run_id):
                await self.assist.finish(
                    self.owner,
                    self.project,
                    self.run_id,
                    "succeeded" if written else "failed",
                    partial=bool(skipped),
                    error_code=error_code,
                    preserve_interrupted=True,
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
                    partial=bool(saved or written or skipped),
                    preserve_interrupted=True,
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
                    partial=partial or bool(skipped),
                    error_code=code if not was_stopped else None,
                    preserve_interrupted=True,
                    failed_screenplay_scene=self.prepared.calls[index].scene_id
                    if not was_stopped
                    else None,
                )
        finally:
            runner.clear_progress(self.run_id)


def chunkwise_preview(text: str) -> str:
    # A delimiter may be split across chunks; never reveal its remarks in prose.
    end = REMARKS.search(text)
    if end:
        return text[: end.start()][:PROSE_LIMIT]
    line_start = text.rfind("\n") + 1
    fragment = text[line_start:].strip(" \t\r")
    if REMARKS_LINE.startswith(fragment):
        return text[:line_start][:PROSE_LIMIT]
    return text[:PROSE_LIMIT]


async def prepare_scene_generation(
    assist: AssistService,
    session: AsyncSession,
    run: AssistRun,
    prompts: dict[str, Prompt],
    cleanup_remark: str,
    delimiter_remark: str,
    erased_base_remark: str,
    budget_confirmation: str | None = None,
    *,
    revise_cut_remark: str,
    continuation_repeat_remark: str,
    continuation_limit_remark: str,
    context_digest_expected: str | None = None,
    payer: Payer | None = None,
) -> SceneGeneration:
    project = await project_repository(session, run.owner_id).get(run.project_id)
    request = ContextRequest.model_validate({**run.input, "tool": run.tool})
    scene_id = UUID(str(run.anchor["scene_id"]))
    store = SceneStore(session, project)
    source, prepared = await prepare_context(
        store,
        scene_id,
        request,
        prompts,
        save_draft_base=request.tool != "scene_revise",
    )
    context = select_context(source, request, prepared)
    context_digest = context.preview.context_digest
    if (
        context_digest_expected is not None
        and context_digest != context_digest_expected
    ):
        raise AppError("scenes.preview_changed", 409)
    cap = None
    if request.tool == "scene_revise":
        (call,) = context.calls
        assert call.output_characters is not None
        cap, _, pricing_status = await revise_quote(
            assist.ai,
            store,
            call.output_characters,
            format=request.format,
            payer=payer,
        )
        if request.draft_revision is not None:
            base = await save_scene_draft_version(
                store, scene_id, request.draft_revision, format=request.format
            )
            context = replace(context, calls=(replace(call, base_version_id=base.id),))
    elif payer is None or payer.id == OWN_KEYS:
        _, pricing_status = await scene_pricing(
            assist.ai, store, request.tool, format=request.format
        )
    else:
        pricing_status = "priced"
    if payer is None or not payer.reserves:
        await confirm_scene_budget(
            store,
            source.scene,
            source.writing,
            run,
            budget_confirmation,
            context_digest,
            pricing_status=pricing_status,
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
        delimiter_remark,
        erased_base_remark,
        revise_cut_remark=revise_cut_remark,
        continuation_repeat_remark=continuation_repeat_remark,
        continuation_limit_remark=continuation_limit_remark,
        output_cap_tokens=cap,
    )
