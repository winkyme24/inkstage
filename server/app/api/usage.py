from collections import defaultdict
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.ai.metering import (
    CallUsage,
    actions,
    load_usage,
    monthly_usage,
    usd,
)
from app.core.auth import CurrentUser
from app.core.errors import AppError
from app.db.models import Action, ModelCall
from app.db.session import SessionDependency

router = APIRouter(prefix="/api/me/usage")


def action_output(action: Action, records: list[CallUsage]) -> dict[str, object]:
    return {
        "id": action.id,
        "project_id": action.project_id,
        "type": action.type,
        "status": action.status,
        "created_at": action.created_at,
        "finished_at": action.finished_at,
        **summary_total(records),
    }


def call_output(record: CallUsage) -> dict[str, object]:
    row = record.call
    return {
        "id": row.id,
        "action_id": row.action_id,
        "project_id": row.project_id,
        "provider": row.provider,
        "model": row.model,
        "credential_id": row.credential_id,
        "role": row.role,
        "streamed": row.streamed,
        "attempt": row.attempt,
        "status": row.status,
        "error_class": row.error_class,
        "latency_ms": row.latency_ms,
        "provider_request_id": row.provider_request_id,
        "created_at": row.created_at,
        "token_reasoning": row.token_reasoning,
        "cost_usd": usd(record.total),
        "usage_reported": row.usage_reported,
        "usage": [
            {
                "unit": line.unit,
                "quantity": line.quantity,
                "unit_price_per_million": line.unit_price_per_million,
                "cost_usd": usd(line.cost_nusd),
            }
            for line in record.lines
        ],
    }


@router.get("/actions")
async def list_actions(
    user: CurrentUser,
    session: SessionDependency,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[dict[str, object]]:
    page = await actions(session, user.id).list(offset=offset, limit=limit)
    groups: dict[UUID, list[CallUsage]] = defaultdict(list)
    if page:
        for record in await load_usage(
            session, user.id, ModelCall.action_id.in_([row.id for row in page])
        ):
            groups[record.call.action_id].append(record)
    return [action_output(row, groups[row.id]) for row in page]


@router.get("/actions/{identifier}")
async def action_detail(
    identifier: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> dict[str, object]:
    row = await actions(session, user.id).get(identifier)
    records = await load_usage(session, user.id, ModelCall.action_id == row.id)
    return {
        **action_output(row, records),
        "calls": [call_output(record) for record in records],
    }


def summary_total(records: list[CallUsage]) -> dict[str, object]:
    known_cost = 0
    unknown_calls = 0
    for record in records:
        cost = record.total
        if cost is None:
            unknown_calls += 1
        else:
            known_cost += cost
    return {
        "call_count": len(records),
        "cost_usd": usd(known_cost) if unknown_calls == 0 else None,
        "known_cost_usd": usd(known_cost),
        "unknown_cost_calls": unknown_calls,
    }


@router.get("/summary")
async def summary(
    month: Annotated[str, Query(pattern=r"^[0-9]{4}-[0-9]{2}$")],
    user: CurrentUser,
    session: SessionDependency,
) -> dict[str, object]:
    try:
        year, number = map(int, month.split("-"))
        when = datetime(year, number, 1, tzinfo=UTC)
        records = await monthly_usage(session, user.id, when)
    except (ValueError, OverflowError):
        raise AppError(
            "validation_failed",
            422,
            {
                "errors": [{"field": "query.month", "type": "invalid_month"}],
            },
        ) from None
    by_credential: dict[UUID, list[CallUsage]] = defaultdict(list)
    by_model: dict[tuple[str, str], list[CallUsage]] = defaultdict(list)
    for record in records:
        row = record.call
        by_credential[row.credential_id].append(record)
        by_model[row.provider, row.model].append(record)
    return {
        "month": month,
        "credentials": [
            {"credential_id": identifier, **summary_total(group)}
            for identifier, group in by_credential.items()
        ],
        "models": [
            {"provider": provider, "model": model, **summary_total(group)}
            for (provider, model), group in by_model.items()
        ],
    }
