from datetime import UTC, datetime
from itertools import chain
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.ai.catalogue import Provider
from app.ai.metering import (
    CallUsage,
    actions,
    load_usage,
    pending_calls,
    usd,
)
from app.ai.payer import OWN_KEYS, Amount, payer_amounts
from app.ai.types import Unit
from app.ai.usage_totals import (
    CostTotals,
    action_cost_totals,
    call_cost_total,
    monthly_cost_totals,
    usage_credential_labels,
)
from app.core.auth import CurrentUser
from app.core.errors import AppError
from app.db.models import Action, ModelCall, ModelCallPending
from app.db.session import SessionDependency, begin_read_snapshot
from app.db.types import nusd_to_usd_str

router = APIRouter(prefix="/api/me/usage")
type ActionStatus = Literal["running", "succeeded", "failed", "interrupted"]
type CallStatus = Literal["ok", "error", "aborted"]
type PendingCallStatus = Literal["pending", "unresolved"]


class CostSummary(BaseModel):
    call_count: int
    cost_usd: str | None
    known_cost_usd: str
    unknown_cost_calls: int
    unsettled_calls: int


class UsageAction(CostSummary):
    id: UUID
    project_id: UUID | None
    type: str
    status: ActionStatus
    created_at: datetime
    finished_at: datetime | None


class UsageLine(BaseModel):
    unit: Unit
    quantity: int
    unit_price_per_million: str | None
    cost_usd: str | None


class UsageCall(BaseModel):
    id: UUID
    action_id: UUID
    project_id: UUID | None
    provider: Provider
    model: str
    credential_id: UUID
    credential_label: str
    role: str | None
    streamed: bool
    attempt: int
    status: CallStatus
    error_class: str | None
    latency_ms: int
    provider_request_id: str | None
    created_at: datetime
    token_reasoning: int | None
    cost_usd: str | None
    usage_reported: bool
    usage: list[UsageLine]


class PendingUsageCall(BaseModel):
    id: UUID
    provider: Provider
    model: str
    credential_id: UUID
    credential_label: str
    attempt: int
    status: PendingCallStatus
    created_at: datetime


class UsageActionDetail(UsageAction):
    calls: list[UsageCall | PendingUsageCall]


class PayerUsageAction(BaseModel):
    id: UUID
    project_id: UUID | None
    type: str
    status: ActionStatus
    created_at: datetime
    finished_at: datetime | None
    call_count: int
    amount: Amount | None = Field(default=None, exclude_if=lambda value: value is None)


class TokenCount(BaseModel):
    unit: Unit
    quantity: int


class PayerUsageCall(BaseModel):
    id: UUID
    provider: Provider
    model: str
    credential_ref: str
    attempt: int
    status: CallStatus | PendingCallStatus
    created_at: datetime
    token_reasoning: int | None = None
    usage: list[TokenCount]


class PayerUsageDetail(PayerUsageAction):
    calls: list[PayerUsageCall]


class CredentialUsage(CostSummary):
    credential_id: UUID
    label: str


class ModelUsage(CostSummary):
    provider: Provider
    model: str


class MonthlyUsage(BaseModel):
    month: str
    known_cost_usd: str
    unknown_cost_calls: int
    unsettled_calls: int
    credentials: list[CredentialUsage]
    models: list[ModelUsage]


def action_output(action: Action, cost: CostTotals) -> dict[str, object]:
    return {
        "id": action.id,
        "project_id": action.project_id,
        "type": action.type,
        "status": action.status,
        "created_at": action.created_at,
        "finished_at": action.finished_at,
        "call_count": cost.call_count,
        **cost.fields(),
    }


def call_output(record: CallUsage, credential_label: str) -> dict[str, object]:
    row = record.call
    return {
        "id": row.id,
        "action_id": row.action_id,
        "project_id": row.project_id,
        "provider": row.provider,
        "model": row.model,
        "credential_id": row.credential_id,
        "credential_label": credential_label,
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


@router.get("/actions", response_model=list[UsageAction])
async def list_actions(
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[UsageAction | PayerUsageAction] | JSONResponse:
    page = await actions(session, user.id).list(
        offset=offset, limit=limit, newest_first=True
    )
    totals = await action_cost_totals(session, user.id, [row.id for row in page])
    amounts = await payer_amounts(
        session,
        user.id,
        request.app.state.ai.meter.payers,
        {row.id: row.payer for row in page},
    )
    entries = [
        UsageAction.model_validate(action_output(row, totals.get(row.id, CostTotals())))
        if row.payer == OWN_KEYS
        else PayerUsageAction.model_validate(
            {
                **payer_action_output(row, totals.get(row.id, CostTotals()).call_count),
                "amount": amounts.get(row.id),
            }
        )
        for row in page
    ]
    if any(isinstance(entry, PayerUsageAction) for entry in entries):
        return JSONResponse([entry.model_dump(mode="json") for entry in entries])
    return entries


def payer_action_output(action: Action, call_count: int) -> dict[str, object]:
    return {
        "id": action.id,
        "project_id": action.project_id,
        "type": action.type,
        "status": action.status,
        "created_at": action.created_at,
        "finished_at": action.finished_at,
        "call_count": call_count,
    }


@router.get("/actions/{identifier}", response_model=UsageActionDetail)
async def action_detail(
    identifier: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> dict[str, object] | JSONResponse:
    await begin_read_snapshot(session)
    row = await actions(session, user.id).get(identifier)
    records = await load_usage(session, user.id, ModelCall.action_id == row.id)
    pending = await pending_calls(session, user.id).list(
        limit=None,
        extra=(ModelCallPending.action_id == row.id,),
    )
    running = row.status == "running"
    if row.payer != OWN_KEYS:
        amounts = await payer_amounts(
            session, user.id, request.app.state.ai.meter.payers, {row.id: row.payer}
        )
        payer_calls = [
            PayerUsageCall(
                id=call.id,
                provider=cast(Provider, call.provider),
                model=call.model,
                credential_ref=call.credential_ref,
                attempt=call.attempt,
                status=cast(CallStatus, call.status),
                created_at=call.created_at,
                token_reasoning=call.token_reasoning,
                usage=[
                    TokenCount(unit=cast(Unit, line.unit), quantity=line.quantity)
                    for line in record.lines
                ],
            )
            for record in records
            if (call := record.call).credential_ref is not None
        ]
        payer_calls.extend(
            PayerUsageCall(
                id=attempt.id,
                provider=cast(Provider, attempt.provider),
                model=attempt.model,
                credential_ref=attempt.credential_ref,
                attempt=attempt.attempt,
                status="pending" if running else "unresolved",
                created_at=attempt.created_at,
                usage=[],
            )
            for attempt in pending
            if attempt.credential_ref is not None
        )
        detail = PayerUsageDetail.model_validate(
            {
                **payer_action_output(row, len(payer_calls)),
                "amount": amounts.get(row.id),
                "calls": sorted(
                    payer_calls, key=lambda call: (call.created_at, call.attempt)
                ),
            }
        )
        return JSONResponse(detail.model_dump(mode="json"))
    total = await call_cost_total(
        session, user.id, [record.call.id for record in records]
    )
    total += CostTotals(
        call_count=len(pending),
        unsettled_calls=len(pending) if running else 0,
        unknown_cost_calls=0 if running else len(pending),
    )
    labels = await usage_credential_labels(
        session,
        user.id,
        chain(
            (
                key_id
                for record in records
                if (key_id := record.call.credential_id) is not None
            ),
            (
                key_id
                for attempt in pending
                if (key_id := attempt.credential_id) is not None
            ),
        ),
    )
    attempts = [
        (
            record.call.created_at,
            record.call.attempt,
            call_output(record, labels[key_id]),
        )
        for record in records
        if (key_id := record.call.credential_id) is not None
    ]
    attempts.extend(
        (
            attempt.created_at,
            attempt.attempt,
            PendingUsageCall(
                id=attempt.id,
                provider=cast(Provider, attempt.provider),
                model=attempt.model,
                credential_id=key_id,
                credential_label=labels[key_id],
                attempt=attempt.attempt,
                status="pending" if running else "unresolved",
                created_at=attempt.created_at,
            ).model_dump(),
        )
        for attempt in pending
        if (key_id := attempt.credential_id) is not None
    )
    return {
        **action_output(row, total),
        "calls": [
            output for _, _, output in sorted(attempts, key=lambda item: item[:2])
        ],
    }


@router.get("/summary", response_model=MonthlyUsage)
async def summary(
    month: Annotated[str, Query(pattern=r"^[0-9]{4}-[0-9]{2}$")],
    user: CurrentUser,
    session: SessionDependency,
) -> dict[str, object]:
    try:
        year, number = map(int, month.split("-"))
        when = datetime(year, number, 1, tzinfo=UTC)
        totals = await monthly_cost_totals(session, user.id, when)
    except (ValueError, OverflowError):
        raise AppError(
            "validation_failed",
            422,
            {
                "errors": [{"field": "query.month", "type": "invalid_month"}],
            },
        ) from None
    return {
        "month": month,
        "known_cost_usd": nusd_to_usd_str(totals.total.known_nusd),
        "unknown_cost_calls": totals.total.unknown_cost_calls,
        "unsettled_calls": totals.total.unsettled_calls,
        "credentials": [
            {
                "credential_id": identifier,
                "label": totals.labels[identifier],
                "call_count": cost.call_count,
                **cost.fields(),
            }
            for identifier, cost in totals.credentials.items()
        ],
        "models": [
            {
                "provider": provider,
                "model": model,
                "call_count": cost.call_count,
                **cost.fields(),
            }
            for (provider, model), cost in totals.models.items()
        ],
    }
