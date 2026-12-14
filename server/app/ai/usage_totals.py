from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, TypedDict
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Integer,
    Select,
    and_,
    case,
    false,
    func,
    literal,
    select,
    true,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import Subquery

from app.ai.metering import actions, calls, month_bounds, pending_calls, usage
from app.core.ownership import OwnedRepository, VisibleRows, read_from_visible
from app.db.models import Credential, ModelCall, ModelCallPending
from app.db.types import nusd_to_usd_str


class CostFields(TypedDict):
    cost_usd: str | None
    known_cost_usd: str
    unknown_cost_calls: int
    unsettled_calls: int


@dataclass(frozen=True)
class CostTotals:
    call_count: int = 0
    known_nusd: int = 0
    unknown_cost_calls: int = 0
    unsettled_calls: int = 0

    def __add__(self, other: "CostTotals") -> "CostTotals":
        return CostTotals(
            self.call_count + other.call_count,
            self.known_nusd + other.known_nusd,
            self.unknown_cost_calls + other.unknown_cost_calls,
            self.unsettled_calls + other.unsettled_calls,
        )

    def fields(self) -> CostFields:
        known = nusd_to_usd_str(self.known_nusd)
        return {
            "cost_usd": known
            if not (self.unknown_cost_calls or self.unsettled_calls)
            else None,
            "known_cost_usd": known,
            "unknown_cost_calls": self.unknown_cost_calls,
            "unsettled_calls": self.unsettled_calls,
        }


@dataclass(frozen=True)
class MonthlyTotals:
    total: CostTotals
    credentials: dict[UUID, CostTotals]
    models: dict[tuple[str, str], CostTotals]
    labels: dict[UUID, str]


def pending_with_action_status(pending: Subquery, action_rows: Subquery) -> Subquery:
    # A stopped action may still have a producer saving its final usage.
    return (
        select(pending, (action_rows.c.status == "running").label("unsettled"))
        .join(action_rows, action_rows.c.id == pending.c.action_id)
        .subquery()
    )


WORD_BITS = 32
# A call has at most four billable lines. A bucket of 2**28 calls keeps
# even the sum of the unsigned low words within SQLite's signed BIGINT.
BUCKET_BITS = 28


def _cost_projection(
    selected: Subquery, lines: Subquery, *, with_pending: bool
) -> Select[Any]:
    row = selected.c
    position = func.row_number().over(order_by=(row.created_at, row.id))
    ranked = select(
        row.id,
        row.action_id,
        row.credential_id,
        row.provider,
        row.model,
        row.usage_complete,
        (row.unsettled if with_pending else false()).label("unsettled"),
        position.label("position"),
    ).subquery()
    cost = lines.c.cost_nusd
    call = ranked.c
    return (
        select(
            call.id,
            call.action_id,
            call.credential_id,
            call.provider,
            call.model,
            call.position,
            call.unsettled,
            func.coalesce(
                func.sum(cost.bitwise_rshift(literal(WORD_BITS, Integer))), 0
            ).label("high"),
            func.coalesce(
                func.sum(cost.bitwise_and(literal(2**WORD_BITS - 1, BigInteger))), 0
            ).label("low"),
            and_(
                call.usage_complete,
                func.count(lines.c.id) == func.count(cost),
            ).label("known"),
        )
        .select_from(ranked.outerjoin(lines, lines.c.call_id == call.id))
        .group_by(
            call.id,
            call.action_id,
            call.credential_id,
            call.provider,
            call.model,
            call.position,
            call.usage_complete,
            call.unsettled,
        )
    )


async def _group_totals(
    session: AsyncSession,
    owner: UUID,
    *group_names: str,
    filters: tuple[ColumnElement[bool], ...],
    pending_filters: tuple[ColumnElement[bool], ...] | None = None,
) -> dict[tuple[object, ...], CostTotals]:
    def grouped(
        selected: Subquery,
        lines: Subquery,
        pending: Subquery | None = None,
        action_rows: Subquery | None = None,
    ) -> Select[Any]:
        if pending is not None:
            assert action_rows is not None
            pending = pending_with_action_status(pending, action_rows)
            fields = (
                "id",
                "created_at",
                "action_id",
                "credential_id",
                "provider",
                "model",
            )
            selected = (
                select(
                    *(selected.c[name] for name in fields),
                    selected.c.usage_complete,
                    false().label("unsettled"),
                )
                .union_all(
                    select(
                        *(pending.c[name] for name in fields),
                        false(),
                        pending.c.unsettled,
                    )
                )
                .subquery()
            )
        costs = _cost_projection(
            selected, lines, with_pending=pending is not None
        ).subquery()
        call = costs.c
        groups = [call[name] for name in group_names]
        bucket = call.position.bitwise_rshift(literal(BUCKET_BITS, Integer))
        return (
            select(
                *groups,
                func.count(literal(1)).label("calls"),
                func.sum(call.high).label("high"),
                func.sum(call.low).label("low"),
                func.sum(case((call.known | call.unsettled, 0), else_=1)).label(
                    "unknown"
                ),
                func.sum(case((call.unsettled, 1), else_=0)).label("unsettled"),
            )
            .select_from(costs)
            .group_by(*groups, bucket)
            .order_by(func.min(call.position))
        )

    sources: tuple[VisibleRows, ...] = (
        calls(session, owner).visible_rows(*filters),
        usage(session, owner).visible_rows(),
    )
    if pending_filters is not None:
        sources += (
            pending_calls(session, owner).visible_rows(*pending_filters),
            actions(session, owner).visible_rows(),
        )
    result = await read_from_visible(session, grouped, *sources)
    totals: dict[tuple[object, ...], CostTotals] = {}
    for row in result.mappings():
        group = tuple(row[name] for name in group_names)
        partial = CostTotals(
            int(row["calls"]),
            (int(row["high"]) << WORD_BITS) + int(row["low"]),
            int(row["unknown"]),
            int(row["unsettled"]),
        )
        totals[group] = totals.get(group, CostTotals()) + partial
    return totals


async def _totals_by_id(
    session: AsyncSession,
    owner: UUID,
    group: str,
    *filters: ColumnElement[bool],
    pending_filters: tuple[ColumnElement[bool], ...] | None = None,
) -> dict[UUID, CostTotals]:
    totals = await _group_totals(
        session, owner, group, filters=filters, pending_filters=pending_filters
    )
    by_id: dict[UUID, CostTotals] = {}
    for (identifier,), total in totals.items():
        assert isinstance(identifier, UUID)
        by_id[identifier] = total
    return by_id


async def action_cost_totals(
    session: AsyncSession, owner: UUID, action_ids: list[UUID]
) -> dict[UUID, CostTotals]:
    if not action_ids:
        return {}
    return await _totals_by_id(
        session,
        owner,
        "action_id",
        ModelCall.action_id.in_(action_ids),
        pending_filters=(ModelCallPending.action_id.in_(action_ids),),
    )


async def call_cost_total(
    session: AsyncSession,
    owner: UUID,
    call_ids: list[UUID],
    *,
    own_keys: bool = False,
) -> CostTotals:
    # Detail responses show these exact append-only calls, even while new calls arrive.
    total = CostTotals()
    for start in range(0, len(call_ids), 400):
        batch = call_ids[start : start + 400]
        filters: tuple[ColumnElement[bool], ...] = (ModelCall.id.in_(batch),)
        if own_keys:
            filters += (ModelCall.credential_id.is_not(None),)
        groups = await _group_totals(session, owner, filters=filters)
        total += groups.get((), CostTotals())
    return total


async def call_cost_totals(
    session: AsyncSession, owner: UUID, call_ids: list[UUID]
) -> dict[UUID, CostTotals]:
    totals: dict[UUID, CostTotals] = {}
    for start in range(0, len(call_ids), 400):
        totals.update(
            await _totals_by_id(
                session,
                owner,
                "id",
                ModelCall.id.in_(call_ids[start : start + 400]),
                ModelCall.credential_id.is_not(None),
            )
        )
    return totals


def _month_filters(when: datetime) -> tuple[ColumnElement[bool], ...]:
    start, end = month_bounds(when)
    return ModelCall.created_at >= start, ModelCall.created_at < end


def _pending_month_filters(when: datetime) -> tuple[ColumnElement[bool], ...]:
    start, end = month_bounds(when)
    return ModelCallPending.created_at >= start, ModelCallPending.created_at < end


async def monthly_credential_totals(
    session: AsyncSession, owner: UUID, when: datetime, credential_ids: list[UUID]
) -> dict[UUID, CostTotals]:
    if not credential_ids:
        return {}
    # A key can still have an open attempt from before the UTC month rolled over.
    # Only settled costs and unknowns are limited to the current month.
    return await _totals_by_id(
        session,
        owner,
        "credential_id",
        *_month_filters(when),
        ModelCall.credential_id.in_(credential_ids),
        pending_filters=(ModelCallPending.credential_id.in_(credential_ids),),
    )


async def usage_credential_labels(
    session: AsyncSession, owner: UUID, credential_ids: Iterable[UUID]
) -> dict[UUID, str]:
    # Revocation retains the row for usage history. Project only the label.
    repository = OwnedRepository(session, Credential, owner, true())
    labels: dict[UUID, str] = {}
    identifiers = list(dict.fromkeys(credential_ids))
    for start_index in range(0, len(identifiers), 400):
        batch = identifiers[start_index : start_index + 400]
        result = await read_from_visible(
            session,
            lambda rows: select(rows.c.id, rows.c.label),
            repository.visible_rows(Credential.id.in_(batch)),
        )
        for identifier, label in result:
            assert isinstance(identifier, UUID) and isinstance(label, str)
            labels[identifier] = label
    return labels


async def monthly_cost_totals(
    session: AsyncSession, owner: UUID, when: datetime
) -> MonthlyTotals:
    # Group by the finest grain once, then combine the disjoint SQL subtotals.
    groups = await _group_totals(
        session,
        owner,
        "credential_id",
        "provider",
        "model",
        filters=(*_month_filters(when), ModelCall.credential_id.is_not(None)),
        pending_filters=(
            *_pending_month_filters(when),
            ModelCallPending.credential_id.is_not(None),
        ),
    )
    total = CostTotals()
    credentials: dict[UUID, CostTotals] = {}
    models: dict[tuple[str, str], CostTotals] = {}
    for (credential, provider, model), subtotal in groups.items():
        assert isinstance(provider, str) and isinstance(model, str)
        total += subtotal
        if isinstance(credential, UUID):
            credentials[credential] = (
                credentials.get(credential, CostTotals()) + subtotal
            )
        key = (provider, model)
        models[key] = models.get(key, CostTotals()) + subtotal

    labels = await usage_credential_labels(session, owner, credentials)
    return MonthlyTotals(total, credentials, models, labels)
