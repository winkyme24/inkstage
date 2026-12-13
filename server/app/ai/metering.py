from asyncio import CancelledError
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Literal, cast
from uuid import UUID

from anyio import CancelScope
from pydantic import BaseModel
from sqlalchemy import inspect, true, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from app.ai.catalogue import PriceMap, Provider, line_cost
from app.ai.types import UNITS, CallContext, ProviderCredential, TextResult
from app.core.errors import AppError
from app.core.ownership import OwnedRepository, unscoped
from app.db.base import utc_now
from app.db.models import Action, Credential, ModelCall, Project, UsageEvent
from app.db.session import WriteSessions
from app.db.types import nusd_to_usd_str


def month_bounds(now: datetime) -> tuple[datetime, datetime]:
    utc = now.astimezone(UTC)
    start = datetime(utc.year, utc.month, 1, tzinfo=UTC)
    return start, (start + timedelta(days=32)).replace(day=1)


def actions(session: AsyncSession, owner: UUID) -> OwnedRepository[Action]:
    return OwnedRepository(session, Action, owner, true())


def calls(session: AsyncSession, owner: UUID) -> OwnedRepository[ModelCall]:
    return OwnedRepository(session, ModelCall, owner, true())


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
    credential_id: UUID
    provider: str
    credential: ProviderCredential
    streamed: bool
    started: float
    encrypted_key: bytes = field(repr=False)
    status: Literal["ok", "error", "aborted"] = "aborted"
    error_class: str | None = None
    invalidate: bool = False

    def pending(self) -> "PendingAttempt":
        return PendingAttempt(
            number=self.number,
            provider=self.provider,
            model=self.credential.model,
            credential_id=self.credential_id,
            streamed=self.streamed,
            started_at=utc_now(),
        )


class PendingAttempt(BaseModel):
    number: int
    provider: str
    model: str
    credential_id: UUID
    streamed: bool
    started_at: datetime


async def record_unfinished_attempt(
    session: AsyncSession, ctx: CallContext, pending: PendingAttempt
) -> None:
    repository = calls(session, ctx.user)
    if await repository.list(
        limit=1,
        extra=(
            ModelCall.action_id == ctx.action_id,
            ModelCall.attempt == pending.number,
        ),
    ):
        return
    # The request may have reached the provider. The process lost the outcome.
    elapsed_ms = int((utc_now() - pending.started_at).total_seconds() * 1000)
    await repository.create(
        action_id=ctx.action_id,
        project_id=ctx.project_id,
        attempt=pending.number,
        provider=pending.provider,
        model=pending.model,
        credential_id=pending.credential_id,
        role=ctx.role,
        streamed=pending.streamed,
        status="aborted",
        error_class="Interrupted",
        latency_ms=max(0, min(elapsed_ms, 2**31 - 1)),
        created_at=pending.started_at,
        usage_reported=False,
        usage_complete=False,
    )


async def finish_action(
    session: AsyncSession,
    owner: UUID,
    action_id: UUID,
    status: str,
    *,
    finished_at: datetime,
) -> None:
    await actions(session, owner).update(
        action_id, status=status, finished_at=finished_at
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
        self.prices = prices

    @asynccontextmanager
    async def open_action(
        self,
        user: UUID,
        type: str,
        project_id: UUID | None = None,
    ) -> AsyncIterator[Action]:
        async with self.write.begin() as session:
            if project_id is not None:
                await OwnedRepository(
                    session,
                    Project,
                    user,
                    Project.deleted_at.is_(None),
                ).get(project_id)
            row = await actions(session, user).create(
                project_id=project_id, type=type, status="running"
            )
        status = "failed"
        try:
            yield row
            status = "succeeded"
        except (CancelledError, GeneratorExit):
            status = "interrupted"
            raise
        finally:
            with CancelScope(shield=True):
                async with self.write.begin() as session:
                    await finish_action(
                        session, user, row.id, status, finished_at=utc_now()
                    )

    async def record(self, attempt: Attempt) -> tuple[UUID, int | None]:
        ctx = attempt.ctx
        credential = attempt.credential
        observation = credential.usage
        complete = observation is not None and observation.billable_counts_complete
        finished = utc_now()
        latency_ms = min(int((monotonic() - attempt.started) * 1000), 2**31 - 1)
        async with self.write.begin() as session:
            row = await calls(session, ctx.user).create(
                action_id=ctx.action_id,
                project_id=ctx.project_id,
                attempt=attempt.number,
                provider=attempt.provider,
                model=credential.model,
                credential_id=attempt.credential_id,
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
            if attempt.invalidate:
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
            return row.id, total


async def interrupt_stale_actions(
    engine: AsyncEngine,
    writer: WriteSessions,
    minutes: int,
) -> None:
    async with engine.connect() as connection:
        exists = await connection.run_sync(
            lambda conn: inspect(conn).has_table("actions")
        )
    if exists:
        now = utc_now()
        async with writer.begin() as session:
            with unscoped("mark stale actions interrupted"):
                await session.execute(
                    update(Action)
                    .where(
                        Action.status == "running",
                        Action.created_at <= now - timedelta(minutes=minutes),
                    )
                    .values(status="interrupted", finished_at=now)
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
