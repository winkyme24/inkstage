import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.estimate import Estimate, Expected, PlannedCall
from app.ai.metering import actions, calls, create_action, finish_action, usage
from app.ai.payer import Payer, Payers, choose_payer
from app.ai.router import AiRouter
from app.ai.types import CallContext, Capability
from app.core.errors import AppError
from app.core.ownership import OwnedRepository
from app.db.base import utc_now
from app.db.models import Action, ModelCall, Project, UsageEvent
from app.db.models.reviews import ACTIVE, ReviewFinding, ReviewRun
from app.db.session import begin_read_snapshot
from app.services.projects import (
    ProjectChildRepository,
    project_repository,
    project_writer,
)
from app.services.runner import Runner
from app.services.scene_versions import SceneVersions, save_scene_draft_version
from app.services.scenes import SceneStore, check_revision

from .context import Prepared, prepare, prompt_versions, version_text
from .limits import ACTION, ROLE
from .output import CheckedOutput, check_output
from .storage import visible_references, without_quote

logger = logging.getLogger(__name__)
TIER: Final = "strong"


def runs(session: AsyncSession, project: Project) -> ProjectChildRepository[ReviewRun]:
    return ProjectChildRepository(session, ReviewRun, project, true())


def findings(
    session: AsyncSession, project: Project, run_id: UUID
) -> ProjectChildRepository[ReviewFinding]:
    return ProjectChildRepository(
        session, ReviewFinding, project, ReviewFinding.run_id == run_id
    )


async def source(
    store: SceneStore,
    scene_id: UUID,
    version_id: UUID | None,
    draft_revision: int | None,
) -> Prepared:
    versions = SceneVersions(store)
    if version_id is not None:
        version = await versions.get_version(scene_id, version_id)
        return await prepare(store, scene_id, version_text(version), version)
    assert draft_revision is not None
    draft = await versions.get_draft(scene_id)
    check_revision(draft.revision if draft is not None else 0, draft_revision)
    if draft is None:
        raise AppError("not_found", 404)
    return await prepare(store, scene_id, draft.text, None)


async def estimate_review(
    ai: AiRouter,
    session: AsyncSession,
    project: Project,
    payer: Payer,
    prepared: Prepared,
) -> Estimate:
    plan = PlannedCall.of(TIER, ROLE, prepared.request)
    samples = await runs(session, project).list(
        limit=30,
        newest_first=True,
        extra=(ReviewRun.payer == payer.id, ReviewRun.status == "succeeded"),
    )
    measured = [
        (
            measurement["input_bytes"],
            measurement["input_tokens"],
            measurement["output_tokens"],
        )
        for sample in samples
        if isinstance(measurement := sample.manifest.get("measurement"), dict)
    ]
    if measured:
        inputs = [
            (tokens * plan.input_bytes + size - 1) // size
            for size, tokens, _ in measured
        ]
        outputs = [output for _, _, output in measured]
        plan = PlannedCall.of(
            TIER,
            ROLE,
            prepared.request,
            Expected(min(inputs), max(inputs), min(outputs), max(outputs)),
        )
    return await ai.estimate(session, project.owner_id, payer.id, (plan,))


async def enqueue(
    session: AsyncSession,
    ai: AiRouter,
    owner: UUID,
    project_id: UUID,
    scene_id: UUID,
    version_id: UUID | None,
    draft_revision: int | None,
    requested: str | None,
) -> ReviewRun:
    project = await project_repository(session, owner).get(project_id, for_update=True)
    store = SceneStore(session, project)
    await store.live.get(scene_id)
    repo = runs(session, project)
    current = await repo.list(
        limit=1, extra=(ReviewRun.scene_id == scene_id, ReviewRun.status.in_(ACTIVE))
    )
    if current:
        raise AppError("revision_conflict", 409, {"run_id": str(current[0].id)})
    preview = await source(store, scene_id, version_id, draft_revision)
    payer = await choose_payer(session, owner, ai.meter.payers, requested)
    if version_id is None:
        assert draft_revision is not None
        version_id = (
            await save_scene_draft_version(store, scene_id, draft_revision)
        ).id
    return await repo.create(
        scene_id=scene_id,
        version_id=version_id,
        payer=payer.id,
        status="queued",
        options={"reviewers": ["logic"]},
        independence="single",
        prompt_versions=prompt_versions(),
        manifest={
            "text_characters": preview.manifest["text_characters"],
            "long_text_warning": preview.manifest["long_text_warning"],
        },
        counts=CheckedOutput("unusable").counts(),
    )


async def receipt_manifest(
    session: AsyncSession,
    run: ReviewRun,
    prepared: Prepared | None = None,
) -> dict[str, object]:
    manifest = dict(run.manifest)
    if run.action_id is None:
        return manifest
    receipts = await calls(session, run.owner_id).list(
        limit=1,
        extra=(ModelCall.action_id == run.action_id,),
        order_by=(ModelCall.attempt.desc(),),
    )
    if not receipts:
        return manifest
    receipt = receipts[0]
    manifest["call"] = {
        "id": str(receipt.id),
        "provider": receipt.provider,
        "model": receipt.model,
    }
    if prepared is not None and receipt.status == "ok" and receipt.usage_complete:
        units = {
            line.unit: line.quantity
            for line in await usage(session, run.owner_id).list(
                limit=None,
                extra=(UsageEvent.call_id == receipt.id,),
            )
        }
        manifest["measurement"] = {
            "input_bytes": PlannedCall.of(TIER, ROLE, prepared.request).input_bytes,
            "input_tokens": sum(
                units.get(unit, 0)
                for unit in ("token_in", "token_cache_write", "token_cache_read")
            ),
            "output_tokens": units.get("token_out", 0),
        }
    return manifest


async def close(
    repo: OwnedRepository[ReviewRun],
    run: ReviewRun,
    status: str,
    *,
    payers: Payers,
    settle_pending: bool = True,
    **fields: object,
) -> None:
    now = utc_now()
    if run.action_id is not None:
        await finish_action(
            repo.session,
            run.owner_id,
            run.action_id,
            "interrupted" if status in {"interrupted", "cancelled"} else status,
            finished_at=now,
            payers=payers,
            settle_pending=settle_pending,
        )
    if "manifest" not in fields:
        fields["manifest"] = await receipt_manifest(repo.session, run)
    await repo.update(run.id, status=status, step=None, finished_at=now, **fields)


async def interrupt(
    repo: OwnedRepository[ReviewRun], *, payers: Payers, startup: bool
) -> list[UUID]:
    identifiers = [row.id for row in await repo.list(limit=None)]
    stopped = []
    for identifier in identifiers:
        try:
            run = await repo.get(identifier, for_update=True)
        except AppError as error:
            if error.code != "not_found":
                raise
            continue
        await close(repo, run, "interrupted", payers=payers, settle_pending=startup)
        stopped.append(identifier)
    return stopped


async def recover(
    session: AsyncSession,
    owners: Sequence[UUID],
    *,
    payers: Payers,
    settle_pending: bool,
) -> None:
    for owner in owners:
        await interrupt(
            OwnedRepository(session, ReviewRun, owner, ReviewRun.status.in_(ACTIVE)),
            payers=payers,
            startup=settle_pending,
        )

        # A deletion can commit before its runner settles a pending receipt.
        # Startup has recovered those receipts, so finish the linked actions now.
        action_repo = actions(session, owner)
        for action in await action_repo.list(
            limit=None,
            extra=(Action.type == ACTION, Action.status == "running"),
        ):
            reviews = OwnedRepository(
                session,
                ReviewRun,
                owner,
                ReviewRun.action_id == action.id,
            )
            linked = await reviews.list(limit=1)
            status = (
                "failed" if linked and linked[0].status == "failed" else "interrupted"
            )
            await finish_action(
                session,
                owner,
                action.id,
                status,
                finished_at=utc_now(),
                payers=payers,
                settle_pending=settle_pending,
            )
            if linked:
                await reviews.update(
                    linked[0].id, manifest=await receipt_manifest(session, linked[0])
                )


async def interrupt_project(
    session: AsyncSession,
    owner: UUID,
    project_id: UUID,
    *,
    payers: Payers,
) -> Sequence[UUID]:
    return await interrupt(
        OwnedRepository(
            session,
            ReviewRun,
            owner,
            (ReviewRun.project_id == project_id) & ReviewRun.status.in_(ACTIVE),
        ),
        payers=payers,
        startup=False,
    )


async def fail_scene_reviews(
    session: AsyncSession,
    project: Project,
    scene_id: UUID,
    *,
    payers: Payers,
) -> list[UUID]:
    repo = runs(session, project)
    active = await repo.list(
        limit=None,
        extra=(ReviewRun.scene_id == scene_id, ReviewRun.status.in_(ACTIVE)),
    )
    for run in active:
        await close(
            repo,
            run,
            "failed",
            payers=payers,
            settle_pending=False,
            outcome="unusable",
            error_code="not_found",
        )
    return [run.id for run in active]


@dataclass(frozen=True)
class ReviewJob:
    ai: AiRouter
    runner: Runner
    owner: UUID
    project_id: UUID
    run_id: UUID

    async def read(self) -> Prepared | None:
        async with self.ai.meter.read() as session:
            await begin_read_snapshot(session)
            project = await project_repository(session, self.owner).get(self.project_id)
            run = await runs(session, project).get(self.run_id)
            if run.status != "queued":
                return None
            store = SceneStore(session, project)
            version = await SceneVersions(store).get_version(
                run.scene_id, run.version_id
            )
            return await prepare(store, run.scene_id, version_text(version), version)

    async def open(self, prepared: Prepared) -> UUID | None:
        async with project_writer(
            self.ai.meter.write,
            self.owner,
            self.project_id,
            include_deleted=True,
        ) as (session, project):
            repo = runs(session, project)
            run = await repo.get(self.run_id, for_update=True)
            if run.status != "queued":
                return None
            await SceneVersions(SceneStore(session, project)).get_version(
                run.scene_id, run.version_id
            )
            ai = self.ai
            payers = ai.meter.payers
            payer = await choose_payer(session, self.owner, payers, run.payer)
            estimate = await estimate_review(ai, session, project, payer, prepared)
            action = await create_action(
                session,
                self.owner,
                ACTION,
                project.id,
                payers=payers,
                requested=payer.id,
                estimate=estimate,
            )
            await repo.update(
                run.id,
                status="running",
                step="logic",
                action_id=action.id,
                manifest=prepared.manifest,
            )
            return action.id

    async def finish(
        self,
        status: str,
        checked: CheckedOutput | None = None,
        *,
        error_code: str | None = None,
        prepared: Prepared | None = None,
    ) -> None:
        async with project_writer(
            self.ai.meter.completion,
            self.owner,
            self.project_id,
            include_deleted=True,
        ) as (session, project):
            repo = runs(session, project)
            run = await repo.get(self.run_id, for_update=True)
            payers = self.ai.meter.payers
            if run.status not in ACTIVE:
                if run.action_id is not None:
                    # A deletion leaves the producer to settle any pending receipt.
                    await finish_action(
                        session,
                        self.owner,
                        run.action_id,
                        "failed" if run.status == "failed" else "interrupted",
                        finished_at=utc_now(),
                        payers=payers,
                    )
                    await repo.update(
                        run.id, manifest=await receipt_manifest(session, run)
                    )
                return
            manifest = await receipt_manifest(session, run, prepared)
            if self.runner.is_stopping(self.run_id):
                status, checked, error_code = (
                    self.runner.stop_status(self.run_id),
                    None,
                    None,
                )
            if checked is None:
                await close(
                    repo,
                    run,
                    status,
                    payers=payers,
                    manifest=manifest,
                    error_code=error_code,
                )
                return
            store = SceneStore(session, project)
            scene = await store.all.get(run.scene_id)
            version = await SceneVersions(store).generation_base(
                run.scene_id, run.version_id
            )
            if scene.deleted_at is not None or version.erased_at is not None:
                await close(
                    repo,
                    run,
                    "failed",
                    payers=payers,
                    manifest=manifest,
                    outcome="unusable",
                    error_code="not_found",
                )
                return
            results = findings(session, project, run.id)
            # The material was read before the provider call. Revalidate identifiers
            # under the project lock in case any source was erased in the meantime.
            visible = await visible_references(
                session,
                project,
                [ref for finding in checked.findings for ref in finding.refs],
            )
            for position, finding in enumerate(checked.findings, 1):
                await results.create(
                    run_id=run.id,
                    position=position,
                    reviewer=ROLE,
                    agreement="first_only",
                    kind=finding.kind,
                    severity=finding.severity,
                    state="open",
                    paragraph=finding.location.paragraph,
                    start=finding.location.start,
                    end=finding.location.end,
                    ambiguous=finding.location.ambiguous,
                    utf16_start=finding.utf16_start,
                    utf16_end=finding.utf16_end,
                    quote=finding.quote,
                    note=finding.note,
                    basis=finding.basis,
                    refs=[
                        ref
                        if (str(ref["kind"]), str(ref["id"])) in visible
                        else without_quote(ref)
                        for ref in finding.refs
                    ],
                )
            await close(
                repo,
                run,
                status,
                payers=payers,
                error_code=error_code,
                outcome=checked.outcome,
                manifest=manifest,
                counts=checked.counts(),
            )

    async def execute(self) -> None:
        runner = self.runner
        try:
            prepared = await self.read()
            if prepared is None:
                return
            with runner.saving(self.run_id):
                action_id = await self.open(prepared)
            if action_id is None:
                return
            if runner.is_stopping(self.run_id):
                raise asyncio.CancelledError
            result = await self.ai.generate_text(
                CallContext(self.owner, action_id, self.project_id, ROLE),
                Capability.TEXT,
                TIER,
                prepared.request,
                can_start=lambda: not runner.is_stopping(self.run_id),
                recording=lambda: runner.saving(self.run_id),
                plan_index=0,
            )
            checked = check_output(
                result.result.text,
                prepared.material,
                complete=result.result.stop_reason in {"end", "stop"},
            )
            with runner.saving(self.run_id):
                await self.finish(
                    "failed" if checked.outcome == "unusable" else "succeeded",
                    checked,
                    prepared=prepared,
                )
        except asyncio.CancelledError:
            with runner.saving(self.run_id):
                await self.finish(runner.stop_status(self.run_id))
        except AppError as error:
            with runner.saving(self.run_id):
                await self.finish(
                    "failed", CheckedOutput("unusable"), error_code=error.code
                )
        except Exception as error:
            logger.error(
                "Review run %s failed with %s", self.run_id, type(error).__name__
            )
            with runner.saving(self.run_id):
                await self.finish(
                    "failed", CheckedOutput("unusable"), error_code="internal_error"
                )
