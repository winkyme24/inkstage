from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import usage_totals
from app.ai.metering import actions, calls, usage
from app.ai.types import UNITS
from app.core.permissions import Role
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login


async def record_call(
    session: AsyncSession,
    owner: UUID,
    action: UUID,
    credential: UUID,
    model: str,
    at: datetime,
    costs: tuple[int | None, ...],
    *,
    complete: bool = True,
) -> None:
    call = await calls(session, owner).create(
        action_id=action,
        credential_id=credential,
        provider="anthropic",
        model=model,
        created_at=at,
        status="ok",
        attempt=1,
        streamed=False,
        latency_ms=0,
        usage_reported=bool(costs) or complete,
        usage_complete=complete,
    )
    for unit, cost in zip(UNITS[: len(costs)], costs, strict=True):
        price = f"{cost // 1000}.{cost % 1000:03d}" if cost is not None else None
        await usage(session, owner).create(
            call_id=call.id,
            unit=unit,
            quantity=1,
            unit_price_per_million=price,
            cost_nusd=cost,
        )


async def test_monthly_usage_exact_totals_and_revoked_labels(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Force several SQL buckets in a small fixture.
    monkeypatch.setattr(usage_totals, "BUCKET_BITS", 0)
    owner = await account_factory()
    await login(client, owner.email)

    async def key(label: str) -> UUID:
        response = await client.post(
            "/api/me/credentials",
            json={"label": label, "provider": "anthropic", "key": "invented-key"},
        )
        assert response.status_code == 201
        return UUID(response.json()["id"])

    revoked = await key("Retired sample")
    active = await key("Current sample")
    assert (await client.delete(f"/api/me/credentials/{revoked}")).status_code == 204
    assert [
        entry["id"] for entry in (await client.get("/api/me/credentials")).json()
    ] == [str(active)]
    other = await account_factory(Role.ADMIN)
    client.cookies.clear()
    await login(client, other.email)
    foreign = await key("Foreign sample")

    # January evening and March morning locally both fall in February UTC.
    start = datetime(2026, 1, 31, 19, tzinfo=timezone(-timedelta(hours=5)))
    end = datetime(2026, 3, 1, 8, tzinfo=timezone(timedelta(hours=8)))
    before = start - timedelta(microseconds=1)
    last = end - timedelta(microseconds=1)
    max_line = 2**63 - 1
    async with app.state.ai.meter.write.begin() as session:
        action = await actions(session, owner.id).create(
            type="playground", status="succeeded"
        )
        for credential, model, at, costs, complete in (
            (revoked, "outside", before, (42,), True),
            (revoked, "shared", start, (max_line, max_line), True),
            (revoked, "shared", start, (None, max_line - 123), True),
            (revoked, "partial", start, (max_line - 456,), False),
            (active, "shared", last, (max_line, 101), True),
            (active, "zero", last, (0,), True),
            (active, "zero", last, (), True),
            (active, "unreported", last, (), False),
            (active, "outside", end, (42,), True),
        ):
            await record_call(
                session,
                owner.id,
                action.id,
                credential,
                model,
                at,
                costs,
                complete=complete,
            )
        other_action = await actions(session, other.id).create(
            type="playground", status="succeeded"
        )
        await record_call(
            session,
            other.id,
            other_action.id,
            foreign,
            "shared",
            start.astimezone(UTC),
            (42,),
        )

    summary = "/api/me/usage/summary"
    params = {"month": "2026-02"}
    foreign_total = (await client.get(summary, params=params)).json()
    assert foreign_total["known_cost_usd"] == "0.000000042"
    assert [row["label"] for row in foreign_total["credentials"]] == ["Foreign sample"]
    actions_path = "/api/me/usage/actions"
    assert (await client.get(f"{actions_path}/{action.id}")).status_code == 404
    client.cookies.clear()
    await login(client, owner.email)
    result = await client.get(summary, params=params)
    assert result.status_code == 200, result.text
    report = result.json()
    assert report["known_cost_usd"] == "46116860184.273878557"
    assert report["unknown_cost_calls"] == 3
    assert report["credentials"] == [
        {
            "credential_id": str(revoked),
            "label": "Retired sample",
            "call_count": 3,
            "cost_usd": None,
            "known_cost_usd": "36893488147.419102649",
            "unknown_cost_calls": 2,
            "unsettled_calls": 0,
        },
        {
            "credential_id": str(active),
            "label": "Current sample",
            "call_count": 4,
            "cost_usd": None,
            "known_cost_usd": "9223372036.854775908",
            "unknown_cost_calls": 1,
            "unsettled_calls": 0,
        },
    ]
    by_model = {row["model"]: row for row in report["models"]}
    assert set(by_model) == {"shared", "partial", "zero", "unreported"}
    assert by_model["shared"] == {
        "provider": "anthropic",
        "model": "shared",
        "call_count": 3,
        "cost_usd": None,
        "known_cost_usd": "36893488147.419103206",
        "unknown_cost_calls": 1,
        "unsettled_calls": 0,
    }
    assert by_model["zero"] == {
        "provider": "anthropic",
        "model": "zero",
        "call_count": 2,
        "cost_usd": "0",
        "known_cost_usd": "0",
        "unknown_cost_calls": 0,
        "unsettled_calls": 0,
    }
    for model, known in (("partial", "9223372036.854775351"), ("unreported", "0")):
        assert by_model[model]["cost_usd"] is None
        assert by_model[model]["known_cost_usd"] == known
        assert by_model[model]["unknown_cost_calls"] == 1
    page = await client.get(actions_path)
    assert page.status_code == 200, page.text
    detail = await client.get(f"{actions_path}/{action.id}")
    assert detail.status_code == 200, detail.text
    assert {
        (call["credential_id"], call["credential_label"])
        for call in detail.json()["calls"]
    } == {(str(revoked), "Retired sample"), (str(active), "Current sample")}
    assert (await client.get(f"{actions_path}/{other_action.id}")).status_code == 404
    expected = {
        "cost_usd": None,
        "known_cost_usd": "46116860184.273878641",
        "unknown_cost_calls": 3,
        "call_count": 9,
    }
    for action_report in (page.json()[0], detail.json()):
        assert {key: action_report[key] for key in expected} == expected
    for month in ("2026-01", "2026-03"):
        outside = (await client.get(summary, params={"month": month})).json()
        assert outside["known_cost_usd"] == "0.000000042"
        assert outside["unknown_cost_calls"] == 0
    assert (await client.get(summary, params={"month": "2026-13"})).status_code == 422
