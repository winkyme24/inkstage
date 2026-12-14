import logging
from asyncio import CancelledError, Event, Task, create_task, gather, shield
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Any, Literal, cast
from uuid import UUID, uuid4
from weakref import WeakValueDictionary

from anyio import CancelScope
from pydantic import BaseModel
from sqlalchemy import inspect, or_, select, true
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from app.ai.catalogue import PriceMap, Provider, line_cost
from app.ai.estimate import MAX_NUSD, Estimate, PairBound
from app.ai.payer import (
    OWN_KEYS,
    ActionOutcome,
    CallRecord,
    Payer,
    Payers,
    choose_payer,
)
from app.ai.types import UNITS, CallContext, ProviderCredential, TextResult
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
    bound: PairBound | None = None
    input_size: int | None = None
    plan_index: int | None = None
    may_have_been_billed: bool = False
    abandoned_before_send: bool = False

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


# An in-process finisher can identify a dispatch that has committed but has
# yet to enter the adapter. After a process crash the WAL is all we have.
_before_send: WeakValueDictionary[UUID, Attempt] = WeakValueDictionary()


type DispatchCheck = Callable[[AsyncSession, PendingAttempt], Awaitable[None]]


async def create_action(
    session: AsyncSession,
    owner: UUID,
    kind: str,
    project_id: UUID | None = None,
    *,
    payers: Payers | None = None,
    requested: str | None = None,
    estimate: Estimate | None = None,
    defer_open: bool = False,
) -> Action:
    payer = await choose_payer(session, owner, payers, requested) if payers else None
    if payer is None and requested not in (None, OWN_KEYS):
        raise AppError("ai.payer_unavailable", 422)
    action = await actions(session, owner).create(
        project_id=project_id,
        type=kind,
        status="running",
        payer=payer.id if payer is not None else OWN_KEYS,
    )
    if payer is not None and not defer_open:
        await reserve_action(session, action, payer, estimate or Estimate.of([]))
    return action


async def reserve_action(
    session: AsyncSession, action: Action, payer: Payer, estimate: Estimate
) -> None:
    if payer.reserves:
        ceiling = estimate.ceiling_nusd
        if not estimate.calls or ceiling is None or ceiling > MAX_NUSD:
            raise AppError("ai.no_bounded_model", 422)
        await actions(session, action.owner_id).update(
            action.id,
            ceiling_nusd=ceiling,
            planned_input_sizes=[call.input_size for call in estimate.calls],
        )
    if payer.id != OWN_KEYS:
        try:
            await payer.open(session, action.owner_id, action.id, estimate)
        except AppError as exc:
            if payer.id != OWN_KEYS and exc.code.startswith(
                ".".join(payer.id.split(".")[:2]) + "."
            ):
                raise
            logger.error("Payer open failed (class=%s)", type(exc).__name__)
            raise AppError("internal_error", 500) from None
        except Exception as exc:
            logger.error("Payer open failed (class=%s)", type(exc).__name__)
            raise AppError("internal_error", 500) from None


async def _payer_hook(
    session: AsyncSession,
    action: Action,
    payers: Payers,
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
            if action.payer not in payers:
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
    payers: Payers,
    usage_record: "CallUsage",
) -> None:
    if usage_record.call.credential_ref is not None:
        record = usage_record.payer_record()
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
    ceiling_nusd: int | None = None,
    may_have_been_billed: bool = True,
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
        ceiling_nusd=ceiling_nusd,
        may_have_been_billed=may_have_been_billed,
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
    payers: Payers,
) -> None:
    row = await lock_pending_call(repository, identifier)
    if row is None:
        return
    unsent = _before_send.get(row.id)
    if unsent is not None:
        unsent.abandoned_before_send = True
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
        ceiling_nusd=row.ceiling_nusd,
        may_have_been_billed=unsent is None,
    )
    await repository.delete_rows(ModelCallPending.id == row.id)
    await _report_call(repository.session, action, payers, CallUsage(call, []))


async def settle_action_attempts(
    session: AsyncSession, action: Action, payers: Payers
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
    payers: Payers,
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
    payers: Payers,
    settle_pending: bool = True,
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
        records = await load_usage(session, owner, ModelCall.action_id == action_id)
        outcome = payer_outcome(action, status, records)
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
        estimate: Estimate | None = None,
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
                estimate=estimate,
            )

    @asynccontextmanager
    async def open_action(
        self,
        user: UUID,
        type: str,
        project_id: UUID | None = None,
        *,
        payer: str | None = None,
        estimate: Estimate | None = None,
    ) -> AsyncIterator[Action]:
        status = "failed"
        done = Event()
        self._open_actions.add(done)
        row = None
        try:
            with CancelScope(shield=True):
                opening = self.track(
                    self._insert_action(user, type, project_id, payer, estimate)
                )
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

    async def record(
        self, attempt: Attempt, *, missing_ok: bool = False
    ) -> tuple[UUID, int | None]:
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
            dispatched = await lock_pending_call(pending, attempt.id)
            if dispatched is None:
                # A recovery transaction already owns this immutable call ID.
                records = await load_usage(
                    session, ctx.user, ModelCall.id == attempt.id
                )
                if not records and missing_ok:
                    return attempt.id, None
                [settled] = records
                return settled.call.id, settled.total
            costs = []
            if observation is not None:
                prices = self.prices.get(cast(Provider, attempt.provider), {}).get(
                    credential.model, {}
                )
                for unit in UNITS:
                    if quantity := getattr(observation, unit):
                        price = prices.get(unit)
                        costs.append(
                            (unit, quantity, price, line_cost(quantity, price))
                        )
            known = sum(cost for _, _, _, cost in costs if cost is not None)
            over = False
            if (bound := attempt.bound) is not None and observation is not None:
                observed_input = sum(
                    getattr(observation, unit) or 0
                    for unit in UNITS
                    if unit != "token_out"
                )
                over = (
                    observed_input > bound.input_tokens
                    or (
                        bound.output_tokens is not None
                        and (observation.token_out or 0) > bound.output_tokens
                    )
                    or (bound.ceiling_nusd is not None and known > bound.ceiling_nusd)
                )
            if over:
                logger.warning(
                    "Provider exceeded ceiling for action %s call %s",
                    action.id,
                    attempt.id,
                )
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
                ceiling_nusd=dispatched.ceiling_nusd,
                over_ceiling=over,
                may_have_been_billed=attempt.may_have_been_billed or bool(costs),
                missing_usage_units=sum(
                    1 << i
                    for i, unit in enumerate(UNITS)
                    if getattr(observation, unit) is None
                )
                if observation is not None
                else None,
            )
            lines = [
                await usage(session, ctx.user).create(
                    call_id=row.id,
                    unit=unit,
                    quantity=quantity,
                    unit_price_per_million=price,
                    cost_nusd=cost,
                    created_at=finished,
                )
                for unit, quantity, price, cost in costs
            ]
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
            recorded = CallUsage(row, lines)
            await _report_call(session, action, self.payers, recorded)
            return row.id, recorded.total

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
                project = None
                if ctx.project_id is not None:
                    project = await OwnedRepository(
                        session, Project, ctx.user, true()
                    ).get(ctx.project_id, for_update=True)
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
                if project is not None and project.deleted_at is not None:
                    raise AppError("not_found", 404)
                ceiling = (
                    attempt.bound.ceiling_nusd if attempt.bound is not None else None
                )
                registered = self.payers.get(action.payer)
                if (
                    registered is not None
                    and registered.reserves
                    and action.ceiling_nusd is None
                ):
                    raise AppError("ai.ceiling_reached", 409)
                if action.ceiling_nusd is not None:
                    next_number = await check_ceiling(session, action, attempt)
                    if check is None:
                        attempt.number = next_number
                if action.payer != OWN_KEYS:
                    _before_send[attempt.id] = attempt
                await pending_calls(session, ctx.user).create(
                    id=attempt.id,
                    action_id=ctx.action_id,
                    project_id=ctx.project_id,
                    attempt=attempt.number,
                    provider=pending.provider,
                    model=pending.model,
                    credential_id=pending.credential_id,
                    credential_ref=pending.credential_ref,
                    role=ctx.role,
                    streamed=pending.streamed,
                    created_at=pending.started_at,
                    ceiling_nusd=ceiling,
                )
                inserted = True
            if attempt.abandoned_before_send or (
                can_start is not None and not can_start()
            ):
                raise CancelledError
        except CancelledError:
            # A cancelled commit may have landed, but the provider has not been called.
            if inserted:
                with CancelScope(shield=True):
                    if attempt.id in _before_send:
                        await self.record(attempt, missing_ok=True)
                    else:
                        async with self.completion.begin() as session:
                            await pending_calls(session, ctx.user).delete_rows(
                                ModelCallPending.id == attempt.id
                            )
            raise
        finally:
            _before_send.pop(attempt.id, None)


async def interrupt_stale_actions(
    engine: AsyncEngine,
    writer: WriteSessions,
    minutes: int,
    *,
    payers: Payers,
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

    @property
    def known(self) -> int:
        return sum(line.cost_nusd or 0 for line in self.lines)

    def payer_record(self) -> CallRecord:
        call = self.call
        assert call.credential_ref is not None
        counts = None
        if call.usage_reported:
            quantities = {line.unit: line.quantity for line in self.lines}
            missing = call.missing_usage_units
            counts = {
                unit: quantities.get(unit, 0)
                if call.usage_complete
                or (missing is not None and not missing & (1 << i))
                else quantities.get(unit)
                for i, unit in enumerate(UNITS)
            }
        return CallRecord(
            call.id,
            call.attempt,
            call.provider,
            call.model,
            call.credential_ref,
            call.role,
            call.status,
            call.error_class,
            counts,
            self.total,
            call.may_have_been_billed,
            call.ceiling_nusd,
            call.over_ceiling,
            self.known,
        )


def payer_outcome(
    action: Action, status: str, records: list[CallUsage]
) -> ActionOutcome:
    return ActionOutcome(
        status,
        sum(record.known for record in records),
        sum(
            record.total is None
            and (record.call.may_have_been_billed or action.ceiling_nusd is None)
            for record in records
        ),
    )


@dataclass(frozen=True)
class PayerReconciliation:
    action_id: UUID
    ceiling_nusd: int | None
    outcome: ActionOutcome
    calls: tuple[CallRecord, ...]


async def payer_errors(
    session: AsyncSession, owner: UUID, payer: Payer
) -> list[PayerReconciliation]:
    """Read ended actions whose payer hooks need reconciliation for this owner."""
    rows = await actions(session, owner).list(
        limit=None,
        extra=(
            Action.payer == payer.id,
            Action.payer_error.is_(True),
            Action.status != "running",
        ),
    )
    result = []
    for action in rows:
        records = await load_usage(session, owner, ModelCall.action_id == action.id)
        result.append(
            PayerReconciliation(
                action.id,
                action.ceiling_nusd,
                payer_outcome(action, action.status, records),
                tuple(record.payer_record() for record in records),
            )
        )
    return result


async def check_ceiling(session: AsyncSession, action: Action, attempt: Attempt) -> int:
    assert action.ceiling_nusd is not None
    requested = attempt.bound.ceiling_nusd if attempt.bound is not None else None
    if requested is None:
        raise AppError("ai.ceiling_reached", 409)
    owner = action.owner_id
    underway = await pending_calls(session, owner).list(
        limit=None,
        extra=(ModelCallPending.action_id == action.id,),
    )
    reserved = requested + sum(
        row.ceiling_nusd if row.ceiling_nusd is not None else action.ceiling_nusd
        for row in underway
    )
    used_calls = len(underway)
    last_attempt = max((row.attempt for row in underway), default=0)
    for record in await load_usage(session, owner, ModelCall.action_id == action.id):
        if record.call.over_ceiling:
            raise AppError("ai.ceiling_reached", 409)
        last_attempt = max(last_attempt, record.call.attempt)
        used_calls += record.call.may_have_been_billed or record.call.usage_reported
        held = record.known
        if record.total is None and record.call.may_have_been_billed:
            ceiling = record.call.ceiling_nusd
            held = max(held, action.ceiling_nusd if ceiling is None else ceiling)
        reserved += held
    if reserved > action.ceiling_nusd:
        raise AppError("ai.ceiling_reached", 409)
    if (sizes := action.planned_input_sizes) is not None:
        index = used_calls if attempt.plan_index is None else attempt.plan_index
        if (
            used_calls >= len(sizes)
            or not 0 <= index < len(sizes)
            or attempt.input_size is None
            or attempt.input_size > sizes[index]
        ):
            raise AppError("ai.ceiling_reached", 409)
    return last_attempt + 1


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
