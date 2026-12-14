import logging
from asyncio import CancelledError, Event, Task, create_task, gather, shield
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from anyio import CancelScope
from pydantic import BaseModel
from sqlalchemy import inspect, or_, select, true
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from app.ai.catalogue import PriceMap, Provider, line_cost
from app.ai.payer import (
    OWN_KEYS,
    ActionOutcome,
    CallRecord,
    Payer,
    Payers,
    choose_payer,
)
from app.ai.types import UNITS, CallContext, ProviderCredential, TextResult, Usage
from app.core.errors import AppError
from app.core.ownership import OwnedRepository
from app.db.base import utc_now
from app.db.models import (
    Action,
    Credential,
    ModelCall,
    ModelCallPending,
    Project,
    UsageEvent,
    User,
)
from app.db.session import WriteSessions, completion_sessions, require_durable_commit
from app.db.types import nusd_to_usd_str

logger = logging.getLogger(__name__)


def month_bounds(now: datetime) -> tuple[datetime, datetime]:
    utc = now.astimezone(UTC)
    start = datetime(utc.year, utc.month, 1, tzinfo=UTC)
    return start, (start + timedelta(days=32)).replace(day=1)


def actions(session: AsyncSession, owner: UUID) -> OwnedRepository[Action]:
    return OwnedRepository(session, Action, owner, true())


def calls(session: AsyncSession, owner: UUID) -> OwnedRepository[ModelCall]:
    return OwnedRepository(session, ModelCall, owner, true())


def pending_calls(
    session: AsyncSession, owner: UUID
) -> OwnedRepository[ModelCallPending]:
    return OwnedRepository(session, ModelCallPending, owner, true())


def usage(session: AsyncSession, owner: UUID) -> OwnedRepository[UsageEvent]:
    return OwnedRepository(session, UsageEvent, owner, true())


def usd(value: int | None) -> str | None:
    return nusd_to_usd_str(value) if value is not None else None


@dataclass(frozen=True)
class MeteredResult:
    result: TextResult
    action_id: UUID
    call_id: UUID
    cost_nusd: int | None
    proxy_reached: bool | None = None


@dataclass
class Attempt:
    ctx: CallContext
    number: int
    credential_id: UUID | None
    provider: str
    credential: ProviderCredential
    streamed: bool
    started: float
    encrypted_key: bytes | None = field(repr=False)
    credential_ref: str | None = None
    id: UUID = field(default_factory=uuid4)
    status: Literal["ok", "error", "aborted"] = "aborted"
    error_class: str | None = None
    invalidate: bool = False

    def pending(self) -> "PendingAttempt":
        return PendingAttempt(
            number=self.number,
            provider=self.provider,
            model=self.credential.model,
            credential_id=self.credential_id,
            credential_ref=self.credential_ref,
            streamed=self.streamed,
            started_at=utc_now(),
        )


class PendingAttempt(BaseModel):
    number: int
    provider: str
    model: str
    credential_id: UUID | None
    credential_ref: str | None = None
    streamed: bool
    started_at: datetime


type DispatchCheck = Callable[[AsyncSession, PendingAttempt], Awaitable[None]]


async def create_action(
    session: AsyncSession,
    owner: UUID,
    kind: str,
    project_id: UUID | None = None,
    *,
    payers: Payers | None = None,
    requested: str | None = None,
) -> Action:
    identifier = uuid4()
    payer_id = OWN_KEYS
    if payers:
        payer = await choose_payer(session, owner, payers, requested)
        payer_id = payer.id
        try:
            await payer.open(session, owner, identifier, None)
        except AppError as exc:
            if payer_id != OWN_KEYS and exc.code.startswith(
                ".".join(payer_id.split(".")[:2]) + "."
            ):
                raise
            logger.error("Payer open failed (class=%s)", type(exc).__name__)
            raise AppError("internal_error", 500) from None
        except Exception as exc:
            logger.error("Payer open failed (class=%s)", type(exc).__name__)
            raise AppError("internal_error", 500) from None
    elif requested not in (None, OWN_KEYS):
        raise AppError("ai.payer_unavailable", 422)
    return await actions(session, owner).create(
        id=identifier,
        project_id=project_id,
        type=kind,
        status="running",
        payer=payer_id,
    )


async def _payer_hook(
    session: AsyncSession,
    action: Action,
    payers: Payers | None,
    hook: Callable[[Payer], Awaitable[None]],
) -> None:
    if action.payer == OWN_KEYS:
        return
    # Flush any outer work before opening the payer's savepoint.
    await session.flush()
    try:
        # The write transaction already owns the SQLite queue and the action lock.
        # A failure rolls back only the hook, including errors during its flush.
        async with session.begin_nested():
            if payers is None or action.payer not in payers:
                raise LookupError("Action payer is not installed")
            await hook(payers[action.payer])
    except Exception as exc:
        logger.error(
            "Payer hook failed for action %s (class=%s)", action.id, type(exc).__name__
        )
        await actions(session, action.owner_id).update(action.id, payer_error=True)


async def _report_call(
    session: AsyncSession,
    action: Action,
    payers: Payers | None,
    row: ModelCall,
    observation: Usage | None,
    total: int | None,
) -> None:
    if row.credential_ref is not None:
        record = CallRecord(
            row.id,
            row.attempt,
            row.provider,
            row.model,
            row.credential_ref,
            row.role,
            row.status,
            row.error_class,
            {unit: getattr(observation, unit) for unit in UNITS}
            if observation
            else None,
            total,
        )
        await _payer_hook(
            session,
            action,
            payers,
            lambda payer: payer.settled(session, action.owner_id, action.id, record),
        )


async def record_unfinished_attempt(
    session: AsyncSession,
    ctx: CallContext,
    pending: PendingAttempt,
    *,
    identifier: UUID | None = None,
) -> ModelCall:
    repository = calls(session, ctx.user)
    if identifier is None:
        # The legacy scene manifest only carried the action and attempt number.
        existing = await repository.list(
            limit=1,
            extra=(
                ModelCall.action_id == ctx.action_id,
                ModelCall.attempt == pending.number,
            ),
        )
        if existing:
            return existing[0]
    # The request may have reached the provider. The process lost the outcome.
    elapsed_ms = int((utc_now() - pending.started_at).total_seconds() * 1000)
    return await repository.create(
        id=identifier or uuid4(),
        action_id=ctx.action_id,
        project_id=ctx.project_id,
        attempt=pending.number,
        provider=pending.provider,
        model=pending.model,
        credential_id=pending.credential_id,
        credential_ref=pending.credential_ref,
        role=ctx.role,
        streamed=pending.streamed,
        status="aborted",
        error_class="Interrupted",
        latency_ms=max(0, min(elapsed_ms, 2**31 - 1)),
        created_at=pending.started_at,
        usage_reported=False,
        usage_complete=False,
    )


async def lock_pending_call(
    repository: OwnedRepository[ModelCallPending], identifier: UUID
) -> ModelCallPending | None:
    try:
        return await repository.get(identifier, for_update=True)
    except AppError as exc:
        if exc.code != "not_found":
            raise
        return None


async def settle_abandoned_attempt(
    repository: OwnedRepository[ModelCallPending],
    identifier: UUID,
    action: Action,
    payers: Payers | None,
) -> None:
    row = await lock_pending_call(repository, identifier)
    if row is None:
        return
    call = await record_unfinished_attempt(
        repository.session,
        CallContext(row.owner_id, row.action_id, row.project_id, row.role),
        PendingAttempt(
            number=row.attempt,
            provider=row.provider,
            model=row.model,
            credential_id=row.credential_id,
            credential_ref=row.credential_ref,
            streamed=row.streamed,
            started_at=row.created_at,
        ),
        identifier=row.id,
    )
    await repository.delete_rows(ModelCallPending.id == row.id)
    await _report_call(repository.session, action, payers, call, None, None)


async def settle_action_attempts(
    session: AsyncSession, action: Action, payers: Payers | None
) -> None:
    repository = pending_calls(session, action.owner_id)
    rows = await repository.list(
        limit=None, extra=(ModelCallPending.action_id == action.id,)
    )
    for row in rows:
        await settle_abandoned_attempt(repository, row.id, action, payers)


async def recover_pending_calls(
    session: AsyncSession,
    owners: Iterable[UUID] | None = None,
    *,
    payers: Payers | None = None,
) -> None:
    if owners is None:
        owners = await session.scalars(select(User.id))
    for owner in owners:
        repository = pending_calls(session, owner)
        for action_id in dict.fromkeys(
            pending.action_id for pending in await repository.list(limit=None)
        ):
            await finish_action(
                session,
                owner,
                action_id,
                "interrupted",
                finished_at=utc_now(),
                payers=payers,
            )


async def finish_action(
    session: AsyncSession,
    owner: UUID,
    action_id: UUID,
    status: str,
    *,
    finished_at: datetime,
    settle_pending: bool = True,
    payers: Payers | None = None,
) -> None:
    repository = actions(session, owner)
    action = await repository.get(action_id, for_update=True)
    if settle_pending:
        await settle_action_attempts(session, action, payers)
    elif action.payer != OWN_KEYS and await pending_calls(session, owner).list(
        limit=1, extra=(ModelCallPending.action_id == action_id,)
    ):
        # Project deletion stops the producer after commit. Let it finish saving
        # the usage it has in memory before closing the payer's action.
        return
    if action.status != "running":
        return
    await repository.update(action_id, status=status, finished_at=finished_at)
    if action.payer != OWN_KEYS:
        from app.ai.usage_totals import CostTotals, action_cost_totals

        totals = (await action_cost_totals(session, owner, [action_id])).get(
            action_id, CostTotals()
        )
        outcome = ActionOutcome(status, totals.known_nusd, totals.unknown_cost_calls)
        await _payer_hook(
            session,
            action,
            payers,
            lambda payer: payer.close(session, owner, action_id, outcome),
        )


class Metering:
    def __init__(
        self,
        read: async_sessionmaker[AsyncSession],
        write: WriteSessions,
        prices: PriceMap,
    ) -> None:
        self.read = read
        self.write = write
        self.completion = completion_sessions(write)
        self.prices = prices
        self.payers: Payers = {}
        self._commits: set[Task[Any]] = set()
        self._open_actions: set[Event] = set()

    def track[T](self, commit: Coroutine[Any, Any, T]) -> Task[T]:
        task = create_task(commit)
        self._commits.add(task)
        task.add_done_callback(self._commits.discard)
        return task

    async def drain(self) -> None:
        while self._commits or self._open_actions:
            await shield(
                gather(
                    *self._commits,
                    *(done.wait() for done in self._open_actions),
                    return_exceptions=True,
                )
            )

    async def close_action(self, user: UUID, action_id: UUID, status: str) -> None:
        async with self.completion.begin() as session:
            await finish_action(
                session,
                user,
                action_id,
                status,
                finished_at=utc_now(),
                payers=self.payers,
            )

    async def _insert_action(
        self,
        user: UUID,
        kind: str,
        project_id: UUID | None,
        payer: str | None,
    ) -> Action:
        async with self.write.begin() as session:
            if project_id is not None:
                await OwnedRepository(
                    session,
                    Project,
                    user,
                    Project.deleted_at.is_(None),
                ).get(project_id)
            return await create_action(
                session,
                user,
                kind,
                project_id,
                payers=self.payers,
                requested=payer,
            )

    @asynccontextmanager
    async def open_action(
        self,
        user: UUID,
        type: str,
        project_id: UUID | None = None,
        *,
        payer: str | None = None,
    ) -> AsyncIterator[Action]:
        status = "failed"
        done = Event()
        self._open_actions.add(done)
        row = None
        try:
            with CancelScope(shield=True):
                opening = self.track(self._insert_action(user, type, project_id, payer))
                try:
                    row = await shield(opening)
                except CancelledError:
                    # Learn whether the open committed before releasing its reservation.
                    row = await shield(opening)
                    raise
            assert row is not None
            yield row
            status = "succeeded"
        except (CancelledError, GeneratorExit):
            status = "interrupted"
            raise
        finally:
            try:
                if row is not None:
                    with CancelScope(shield=True):
                        task = self.track(self.close_action(user, row.id, status))
                        try:
                            await shield(task)
                        except CancelledError:
                            await shield(task)
                            raise
            finally:
                done.set()
                self._open_actions.discard(done)

    async def record(self, attempt: Attempt) -> tuple[UUID, int | None]:
        finished = utc_now()
        latency_ms = min(int((monotonic() - attempt.started) * 1000), 2**31 - 1)
        ctx = attempt.ctx
        credential = attempt.credential
        observation = credential.usage
        complete = observation is not None and observation.billable_counts_complete
        async with self.completion.begin() as session:
            action = await actions(session, ctx.user).get(
                ctx.action_id, for_update=True
            )
            pending = pending_calls(session, ctx.user)
            if await lock_pending_call(pending, attempt.id) is None:
                # A recovery transaction already owns this immutable call ID.
                [settled] = await load_usage(
                    session, ctx.user, ModelCall.id == attempt.id
                )
                return settled.call.id, settled.total
            row = await calls(session, ctx.user).create(
                id=attempt.id,
                action_id=ctx.action_id,
                project_id=ctx.project_id,
                attempt=attempt.number,
                provider=attempt.provider,
                model=credential.model,
                credential_id=attempt.credential_id,
                credential_ref=attempt.credential_ref,
                role=ctx.role,
                streamed=attempt.streamed,
                status=attempt.status,
                error_class=attempt.error_class,
                provider_request_id=credential.request_id,
                latency_ms=latency_ms,
                created_at=finished,
                usage_reported=observation is not None,
                usage_complete=complete,
                token_reasoning=observation.token_reasoning if observation else None,
            )
            total: int | None = 0 if complete else None
            if observation is not None:
                # Unknown prices are distinct from zero-priced units.
                models = self.prices.get(cast(Provider, attempt.provider), {})
                prices = models.get(credential.model, {})
                for unit in UNITS:
                    quantity = getattr(observation, unit)
                    if not quantity:
                        continue
                    price = prices.get(unit)
                    cost = line_cost(quantity, price)
                    total = None if cost is None or total is None else total + cost
                    await usage(session, ctx.user).create(
                        call_id=row.id,
                        unit=unit,
                        quantity=quantity,
                        unit_price_per_million=price,
                        cost_nusd=cost,
                        created_at=finished,
                    )
            if attempt.invalidate and attempt.credential_id is not None:
                try:
                    await OwnedRepository(
                        session,
                        Credential,
                        ctx.user,
                        Credential.revoked_at.is_(None)
                        & (Credential.status == "active")
                        & (Credential.encrypted_key == attempt.encrypted_key),
                    ).update(attempt.credential_id, status="invalid")
                except AppError as exc:
                    # A rejection of the old key must not invalidate its replacement.
                    if exc.code != "not_found":
                        raise
            await pending.delete_rows(ModelCallPending.id == row.id)
            await _report_call(session, action, self.payers, row, observation, total)
            return row.id, total

    async def dispatch(
        self,
        attempt: Attempt,
        check: DispatchCheck | None,
        can_start: Callable[[], bool] | None,
    ) -> None:
        ctx = attempt.ctx
        inserted = False
        try:
            async with self.write.begin() as session:
                await require_durable_commit(session)
                pending = attempt.pending()
                if check is not None:
                    await check(session, pending)
                action = await actions(session, ctx.user).get(
                    ctx.action_id, for_update=True
                )
                if action.status != "running" or (
                    can_start is not None and not can_start()
                ):
                    raise CancelledError
                await pending_calls(session, ctx.user).create(
                    id=attempt.id,
                    action_id=ctx.action_id,
                    project_id=ctx.project_id,
                    attempt=pending.number,
                    provider=pending.provider,
                    model=pending.model,
                    credential_id=pending.credential_id,
                    credential_ref=pending.credential_ref,
                    role=ctx.role,
                    streamed=pending.streamed,
                    created_at=pending.started_at,
                )
                inserted = True
            if can_start is not None and not can_start():
                raise CancelledError
        except CancelledError:
            # A cancelled commit may have landed, but the provider has not been called.
            if inserted:
                with CancelScope(shield=True):
                    async with self.completion.begin() as session:
                        await pending_calls(session, ctx.user).delete_rows(
                            ModelCallPending.id == attempt.id
                        )
            raise


async def interrupt_stale_actions(
    engine: AsyncEngine,
    writer: WriteSessions,
    minutes: int,
    *,
    payers: Payers | None = None,
) -> None:
    async with engine.connect() as connection:
        exists = await connection.run_sync(
            lambda conn: inspect(conn).has_table("actions")
        )
    if exists:
        now = utc_now()
        async with writer.begin() as session:
            for owner in await session.scalars(select(User.id)):
                stale = await actions(session, owner).list(
                    limit=None,
                    extra=(
                        Action.status == "running",
                        or_(
                            Action.type == "playground",
                            # Reservations from the old process cannot resume.
                            Action.payer != OWN_KEYS,
                            Action.created_at <= now - timedelta(minutes=minutes),
                        ),
                    ),
                )
                for action in stale:
                    await finish_action(
                        session,
                        owner,
                        action.id,
                        "interrupted",
                        finished_at=now,
                        payers=payers,
                    )


@dataclass(frozen=True)
class CallUsage:
    call: ModelCall
    lines: list[UsageEvent]

    @property
    def total(self) -> int | None:
        if not self.call.usage_complete:
            return None
        total = 0
        for line in self.lines:
            if line.cost_nusd is None:
                return None
            total += line.cost_nusd
        return total


async def load_usage(
    session: AsyncSession,
    owner: UUID,
    *filters: ColumnElement[bool],
) -> list[CallUsage]:
    records = await calls(session, owner).list(limit=None, extra=filters)
    result: list[CallUsage] = []
    for offset in range(0, len(records), 400):
        batch = records[offset : offset + 400]
        lines: dict[UUID, list[UsageEvent]] = {row.id: [] for row in batch}
        for event in await usage(session, owner).list(
            limit=None, extra=(UsageEvent.call_id.in_(lines),)
        ):
            lines[event.call_id].append(event)
        result.extend(CallUsage(row, lines[row.id]) for row in batch)
    return result
