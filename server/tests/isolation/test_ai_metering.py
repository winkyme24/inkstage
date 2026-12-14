import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import QueuePool

from app.ai.catalogue import Catalogue, line_cost
from app.ai.errors import (
    AccessDenied,
    AuthFailed,
    ContentRefused,
    InvalidRequest,
    OutcomeUnknown,
    ProviderUnavailable,
    ProxyConnectionFailed,
    RateLimited,
    Timeout,
)
from app.ai.metering import (
    actions,
    calls,
    load_usage,
    month_bounds,
    usage,
)
from app.ai.providers.fake import FakeAdapter
from app.ai.router import AiRouter, resolve
from app.ai.types import (
    CallContext,
    Capability,
    Message,
    ProviderCredential,
    TextDelta,
    TextRequest,
    TextResult,
    Usage,
)
from app.core.config import Settings
from app.core.crypto import generate_master_key, master_keyring
from app.core.errors import AppError
from app.db.base import Base, utc_now
from app.db.models import Credential, ModelCall
from app.db.session import make_session_factory
from app.main import create_app
from app.services.credentials import CredentialRepository
from tests.accounts.conftest import AccountFactory
from tests.async_wait import active_timeout
from tests.test_identities import login

SAMPLE = TextRequest(
    messages=[Message(role="user", content="Invented sample")], max_tokens=32
)
OBSERVED = Usage(token_in=1, token_out=2, token_reasoning=1)


@pytest.fixture
def fake(app: FastAPI, client: AsyncClient) -> AiRouter:
    api: AiRouter = app.state.ai
    api.adapters = {
        "anthropic": FakeAdapter("invented-response-marker", OBSERVED),
        "openai": FakeAdapter("invented-response-marker", OBSERVED),
    }
    api.meter.prices = {
        "anthropic": {"sample": {"token_in": "0.0005", "token_out": "0.00125"}},
        "openai": {"sample": {"token_in": "0.0005", "token_out": "0.00125"}},
    }
    return api


async def add_credential(
    client: AsyncClient,
    provider: str = "anthropic",
    *,
    cap: str | None = None,
) -> UUID:
    response = await client.post(
        "/api/me/credentials",
        json={
            "provider": provider,
            "label": provider,
            "key": "invented-api-key",
            "tier_models": {"text.fast": "sample"},
            "monthly_cap_usd": cap,
            "priority": 5 if provider == "openai" else 0,
        },
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


@pytest.mark.parametrize("outcome", ["success", "unreachable", "rejected_key"])
async def test_playground_reports_proxy_contact(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
    outcome: str,
) -> None:
    class ProxyAdapter(FakeAdapter):
        async def generate_text(
            self, request: TextRequest, credential: ProviderCredential
        ) -> TextResult:
            credential.proxy_reached = outcome != "unreachable"
            if outcome == "unreachable":
                raise ProxyConnectionFailed()
            if outcome == "rejected_key":
                raise AuthFailed()
            return await super().generate_text(request, credential)

    fake.adapters["anthropic"] = ProxyAdapter("Invented answer", OBSERVED)
    user = await account_factory()
    await login(client, user.email)
    key = await add_credential(client)
    reply = await client.post(
        "/api/playground/generate",
        json={
            "credential_id": str(key),
            "model": "sample",
            "prompt": "Invented prompt",
            "max_tokens": 32,
        },
    )
    if outcome == "success":
        assert reply.status_code == 200
        assert reply.json()["proxy_reached"] is True
    else:
        assert reply.status_code == 502
        failure = reply.json()["error"]
        if outcome == "unreachable":
            assert failure["code"] == "ai.proxy_connection_failed"
            assert failure["params"]["proxy_reached"] is False
        else:
            assert failure["code"] == "ai.all_credentials_failed"
            assert failure["params"] == {
                "errors": ["AuthFailed"],
                "proxy_reached": True,
            }


async def test_playground_metering_and_no_content_leaks(
    fake: AiRouter,
    client: AsyncClient,
    engine: AsyncEngine,
    account_factory: AccountFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    key = await add_credential(client)
    reply = await client.post(
        "/api/playground/generate",
        json={
            "tier": "fast",
            "prompt": "invented-prompt-marker",
            "max_tokens": 32,
        },
    )
    assert reply.status_code == 200, reply.text
    data = reply.json()
    assert data == {
        "text": "invented-response-marker",
        "stop_reason": "end",
        "usage": OBSERVED.model_dump(),
        "cost_usd": "0.000000004",
        "action_id": data["action_id"],
        "call_id": data["call_id"],
    }
    costs = {
        "call_count": 1,
        "cost_usd": "0.000000004",
        "known_cost_usd": "0.000000004",
        "unknown_cost_calls": 0,
        "unsettled_calls": 0,
    }
    action = (await client.get(f"/api/me/usage/actions/{data['action_id']}")).json()
    expected_action = {
        **costs,
        "id": data["action_id"],
        "project_id": None,
        "type": "playground",
        "status": "succeeded",
        "created_at": action["created_at"],
        "finished_at": action["finished_at"],
    }
    assert (await client.get("/api/me/usage/actions")).json() == [expected_action]
    assert action["created_at"].endswith("Z") and action["finished_at"].endswith("Z")
    (call,) = action["calls"]
    assert action == {
        **expected_action,
        "calls": [
            {
                "id": data["call_id"],
                "action_id": data["action_id"],
                "project_id": None,
                "provider": "anthropic",
                "model": "sample",
                "credential_id": str(key),
                "credential_label": "anthropic",
                "role": None,
                "streamed": False,
                "attempt": 1,
                "status": "ok",
                "error_class": None,
                "latency_ms": call["latency_ms"],
                "provider_request_id": None,
                "created_at": call["created_at"],
                "token_reasoning": 1,
                "cost_usd": "0.000000004",
                "usage_reported": True,
                "usage": call["usage"],
            }
        ],
    }
    lines = {line["unit"]: line for line in call["usage"]}
    assert lines["token_in"] == {
        "unit": "token_in",
        "quantity": 1,
        "unit_price_per_million": "0.0005",
        "cost_usd": "0.000000001",
    }
    assert lines["token_out"] == {
        "unit": "token_out",
        "quantity": 2,
        "unit_price_per_million": "0.00125",
        "cost_usd": "0.000000003",
    }
    assert set(lines) == {"token_in", "token_out"}
    month = utc_now().strftime("%Y-%m")
    summary = (
        await client.get("/api/me/usage/summary", params={"month": month})
    ).json()
    assert summary == {
        "month": month,
        "known_cost_usd": "0.000000004",
        "unknown_cost_calls": 0,
        "unsettled_calls": 0,
        "credentials": [{**costs, "credential_id": str(key), "label": "anthropic"}],
        "models": [{**costs, "provider": "anthropic", "model": "sample"}],
    }
    async with engine.connect() as connection:
        stored = repr(
            [
                (await connection.execute(select(table))).all()
                for table in Base.metadata.sorted_tables
            ]
        )
    for needle in (
        "invented-prompt-marker",
        "invented-response-marker",
        "invented-api-key",
    ):
        assert needle not in stored
        assert needle not in caplog.text


def test_decimal_and_utc_boundaries() -> None:
    assert line_cost(123, "0.123456") == 15185
    assert line_cost(1, "0.00049") == 0
    assert line_cost(1, "0.0005") == 1
    assert line_cost(1, None) is None
    first = datetime(2026, 12, 1, tzinfo=UTC)
    assert month_bounds(first) == (first, datetime(2027, 1, 1, tzinfo=UTC))
    assert month_bounds(first - timedelta(microseconds=1))[1] == first


@pytest.mark.parametrize(
    ("failure", "tries"),
    [
        (RateLimited, 2),
        (ProviderUnavailable, 2),
        (Timeout, 2),
        (AuthFailed, 2),
        (AccessDenied, 2),
        (InvalidRequest, 1),
        (ContentRefused, 1),
    ],
)
async def test_failover_by_error_class(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
    failure: type,
    tries: int,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    first = await add_credential(client)
    await add_credential(client, "openai")
    fake.adapters = {
        "anthropic": FakeAdapter(error=failure),
        "openai": FakeAdapter("recovered", OBSERVED),
    }
    reply = await client.post(
        "/api/playground/generate",
        json={
            "tier": "fast",
            "prompt": "Sample",
            "max_tokens": 16,
        },
    )
    assert reply.status_code == (200 if tries == 2 else 422)
    if tries == 2:
        assert reply.json()["text"] == "recovered"
    page = (await client.get("/api/me/usage/actions")).json()
    assert page[0]["status"] == ("succeeded" if tries == 2 else "failed")
    detail = (await client.get(f"/api/me/usage/actions/{page[0]['id']}")).json()
    attempts = detail["calls"]
    assert [attempt["attempt"] for attempt in attempts] == list(range(1, tries + 1))
    assert attempts[0]["error_class"] == failure.__name__
    assert attempts[0]["status"] == "error"
    if tries == 2:
        assert attempts[1]["status"] == "ok"
    async with fake.meter.read() as session:
        assert (await CredentialRepository(session, user.id).get(first)).status == (
            "invalid" if failure is AuthFailed else "active"
        )


async def test_usage_detail_orders_tied_attempts(
    fake: AiRouter, client: AsyncClient, account_factory: AccountFactory
) -> None:
    user = await account_factory()
    await login(client, user.email)
    credential_id = await add_credential(client)
    recorded_at = datetime(2026, 1, 1, tzinfo=UTC)
    later = recorded_at + timedelta(seconds=1)
    async with fake.meter.write.begin() as session:
        action = await actions(session, user.id).create(
            type="playground",
            status="succeeded",
            created_at=recorded_at,
            finished_at=later,
        )
        # Reverse UUID order within each timestamp. The later call starts at attempt 1.
        for at, identifier, number, status, error in (
            (recorded_at, 2, 1, "error", "RateLimited"),
            (recorded_at, 1, 2, "ok", None),
            (later, 4, 1, "error", "RateLimited"),
            (later, 3, 2, "ok", None),
        ):
            await calls(session, user.id).create(
                id=UUID(int=identifier),
                action_id=action.id,
                attempt=number,
                provider="anthropic",
                model="sample",
                credential_id=credential_id,
                streamed=False,
                status=status,
                error_class=error,
                latency_ms=0,
                usage_reported=False,
                usage_complete=False,
                created_at=at,
            )
    detail = await client.get(f"/api/me/usage/actions/{action.id}")
    assert detail.status_code == 200, detail.text
    assert [
        (datetime.fromisoformat(row["created_at"]), row["attempt"], row["status"])
        for row in detail.json()["calls"]
    ] == [
        (recorded_at, 1, "error"),
        (recorded_at, 2, "ok"),
        (later, 1, "error"),
        (later, 2, "ok"),
    ]


@pytest.mark.parametrize("after_delta", [False, True])
async def test_sse_failover_only_before_delta(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
    after_delta: bool,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    await add_credential(client)
    await add_credential(client, "openai")
    fake.adapters = {
        "anthropic": FakeAdapter(
            "first", OBSERVED, error=Timeout, fail_after_delta=after_delta
        ),
        "openai": FakeAdapter("second", OBSERVED),
    }
    response = await client.post(
        "/api/playground/generate",
        json={
            "tier": "fast",
            "prompt": "Sample",
            "max_tokens": 16,
            "stream": True,
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: delta" in response.text
    assert ("event: error" in response.text) is after_delta
    assert ("event: done" in response.text) is not after_delta
    assert ("first" in response.text) is after_delta
    assert ("second" in response.text) is not after_delta
    if after_delta:
        assert "ai.timeout" in response.text
    else:
        done = [
            event
            for event in response.text.split("\n\n")
            if event.startswith("event: done")
        ][0]
        result = json.loads(done.split("\ndata: ")[1])
        assert "text" not in result and result["usage"] == OBSERVED.model_dump()
    page = (await client.get("/api/me/usage/actions")).json()
    assert page[0]["call_count"] == (1 if after_delta else 2)


async def test_closed_stream_records_aborted_and_observed_usage(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    await add_credential(client)
    async with fake.meter.open_action(user.id, "playground") as action:
        ctx = CallContext(user.id, action.id)
        async with aclosing(
            fake.stream_text(ctx, Capability.TEXT, "fast", SAMPLE)
        ) as stream:
            assert isinstance(await anext(stream), TextDelta)
    async with fake.meter.read() as session:
        recorded = await load_usage(session, user.id)
        assert [(item.call.status, item.total) for item in recorded] == [("aborted", 4)]


async def test_unknown_usage_and_cap_boundary(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    key = await add_credential(client, cap="0.000000004")
    body = {"tier": "fast", "prompt": "Sample", "max_tokens": 16}
    fake.adapters = {"anthropic": FakeAdapter()}
    unknown = await client.post("/api/playground/generate", json=body)
    assert unknown.json()["usage"] is None and unknown.json()["cost_usd"] is None
    fake.adapters = {"anthropic": FakeAdapter(usage=OBSERVED)}
    # This known line reaches the cap even though the call has an unpriced line.
    fake.meter.prices = {"anthropic": {"sample": {"token_in": "0.004"}}}
    partial = await client.post("/api/playground/generate", json=body)
    assert partial.json()["usage"] is not None and partial.json()["cost_usd"] is None
    assert (await client.get("/api/me/credentials")).json()[0]["cap_unreliable"] is True
    fake.meter.prices = {
        "anthropic": {"sample": {"token_in": "0.0005", "token_out": "0.00125"}}
    }
    blocked = await client.post("/api/playground/generate", json=body)
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "ai.no_usable_credentials"
    assert blocked.json()["error"]["params"]["over_cap"] == 1
    assert (await client.get("/api/me/credentials")).json()[0]["cap_unreliable"] is True
    renamed = await client.patch(
        f"/api/me/credentials/{key}", json={"label": "Renamed sample credential"}
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["cap_unreliable"] is True
    report = await client.get(
        "/api/me/usage/summary", params={"month": utc_now().strftime("%Y-%m")}
    )
    assert report.status_code == 200, report.text
    assert report.json()["known_cost_usd"] == "0.000000004"
    assert report.json()["unknown_cost_calls"] == 2
    async with fake.meter.read() as session:
        records = await load_usage(session, user.id, ModelCall.credential_id == key)
        assert [item.total for item in records] == [None, None]
        assert records[0].lines == []
        assert any(line.cost_nusd is None for line in records[1].lines)


async def test_context_required_and_stale_action_sweep(
    fake: AiRouter,
    settings: Settings,
    account_factory: AccountFactory,
) -> None:
    with pytest.raises(TypeError, match="call context"):
        await fake.generate_text(None, Capability.TEXT, "fast", SAMPLE)
    user = await account_factory()
    async with fake.meter.write.begin() as session:
        repo = actions(session, user.id)
        stale = await repo.create(
            type="playground",
            status="running",
            created_at=utc_now() - timedelta(hours=3),
        )
        fresh = await repo.create(type="playground", status="running")
        other = await repo.create(type="assist.free_question", status="running")
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with fake.meter.read() as session:
            repo = actions(session, user.id)
            finished = await repo.get(stale.id)
            assert finished.status == "interrupted" and finished.finished_at is not None
            finished = await repo.get(fresh.id)
            assert finished.status == "interrupted" and finished.finished_at is not None
            assert (await repo.get(other.id)).status == "running"


async def test_cap_uses_utc_completion_month(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = await account_factory()
    await login(client, owner.email)
    credential_id = await add_credential(client, cap="0.000000004")
    cutoff = datetime(2026, 12, 1, tzinfo=UTC)
    local = datetime(2026, 12, 1, 8, tzinfo=timezone(timedelta(hours=8)))
    monkeypatch.setattr("app.ai.own_keys.utc_now", lambda: local)
    monkeypatch.setattr("app.ai.metering.utc_now", lambda: cutoff)
    async with fake.meter.write.begin() as session:
        row = await actions(session, owner.id).create(
            type="playground", status="succeeded"
        )
        previous = await calls(session, owner.id).create(
            action_id=row.id,
            attempt=1,
            provider="anthropic",
            model="sample",
            credential_id=credential_id,
            streamed=False,
            status="ok",
            latency_ms=1,
            usage_reported=True,
            usage_complete=True,
            created_at=cutoff - timedelta(microseconds=1),
        )
        await usage(session, owner.id).create(
            call_id=previous.id,
            unit="token_in",
            quantity=1,
            unit_price_per_million="0.004",
            cost_nusd=4,
        )
    body = {"tier": "fast", "prompt": "Sample", "max_tokens": 16}
    assert (await client.post("/api/playground/generate", json=body)).status_code == 200
    blocked = await client.post("/api/playground/generate", json=body)
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "ai.no_usable_credentials"
    summary = await client.get("/api/me/usage/summary", params={"month": "2026-12"})
    assert summary.json()["credentials"] == [
        {
            "credential_id": str(credential_id),
            "label": "anthropic",
            "call_count": 1,
            "cost_usd": "0.000000004",
            "known_cost_usd": "0.000000004",
            "unknown_cost_calls": 0,
            "unsettled_calls": 0,
        }
    ]


def test_candidate_precedence_and_status() -> None:
    catalogue = Catalogue.model_validate(
        {
            "tiers": {
                "text.fast": [
                    {"provider": "anthropic", "model": "base"},
                    {"provider": "openai", "model": "other"},
                ]
            },
            "roles": {
                "review.logic": {"text.fast": [{"provider": "openai", "model": "role"}]}
            },
        }
    )

    def row(provider: str, priority: int, **extra: object) -> Credential:
        return Credential(id=uuid4(), provider=provider, priority=priority, **extra)

    default = row("anthropic", 0, status="active")
    first = row("openai", 2, status="active", tier_models={"text.fast": "role"})
    second = row("openai", 9, status="active")
    excluded = [
        row("openai", -1, status="disabled"),
        row("openai", -1, status="invalid"),
        row("openai", -1, status="active", revoked_at=utc_now()),
    ]
    result, reasons = resolve(
        catalogue, [second, default, first, *excluded], "text.fast", "review.logic"
    )
    assert [(pair.credential_id, pair.model) for pair in result] == [
        (first.id, "role"),
        (second.id, "role"),
        (default.id, "base"),
        (first.id, "other"),
        (second.id, "other"),
    ]
    assert reasons == {excluded[0].id: "disabled", excluded[1].id: "invalid"}
    with pytest.raises(AppError, match="ai.no_usable_credentials"):
        resolve(catalogue, excluded, "text.fast", None)
    with pytest.raises(AppError, match="ai.no_credential_for_tier"):
        resolve(catalogue, excluded[2:], "text.fast", None)


async def test_sqlite_immediate_writer_serializes_before_read(
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite-specific transaction start")
    user = await account_factory()
    writer = make_session_factory(engine, immediate=True)
    async with writer.begin() as session:
        row = await actions(session, user.id).create(
            type="playground", status="running"
        )
    first_read = asyncio.Event()
    contender_started = asyncio.Event()
    let_first_write = asyncio.Event()

    async def write_first() -> None:
        async with writer.begin() as session:
            repo = actions(session, user.id)
            await repo.get(row.id)
            first_read.set()
            await let_first_write.wait()
            await repo.update(row.id, status="failed")

    async def write_second() -> None:
        await first_read.wait()
        async with writer.begin() as session:
            repo = actions(session, user.id)
            contender_started.set()
            current = await repo.get(row.id)
            assert current.status == "failed"
            await repo.update(row.id, status="succeeded")

    async with active_timeout(5), asyncio.TaskGroup() as group:
        group.create_task(write_first())
        group.create_task(write_second())
        await contender_started.wait()
        await asyncio.sleep(0.05)
        let_first_write.set()
    async with writer() as session:
        assert (await actions(session, user.id).get(row.id)).status == "succeeded"


async def test_mixed_action_and_month_show_known_cost(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 12, 15, tzinfo=UTC)
    monkeypatch.setattr("app.ai.metering.utc_now", lambda: now)
    user = await account_factory()
    await login(client, user.email)
    first = await add_credential(client)
    await add_credential(client, "openai")
    fake.adapters = {
        "anthropic": FakeAdapter(error=RateLimited),
        "openai": FakeAdapter("Invented recovery", OBSERVED),
    }
    body = {"prompt": "Invented test prompt", "max_tokens": 32}
    result = await client.post(
        "/api/playground/generate", json={"tier": "fast", **body}
    )
    assert result.status_code == 200, result.text
    action_id = result.json()["action_id"]
    page = (await client.get("/api/me/usage/actions")).json()
    (item,) = page
    detail = (await client.get(f"/api/me/usage/actions/{action_id}")).json()

    expected = {
        "call_count": 2,
        "cost_usd": None,
        "known_cost_usd": "0.000000004",
        "unknown_cost_calls": 1,
    }
    for report in (item, detail):
        assert {key: report[key] for key in expected} == expected

    fake.adapters = {"anthropic": FakeAdapter("Invented answer", OBSERVED)}
    second = await client.post(
        "/api/playground/generate",
        json={"credential_id": str(first), "model": "sample", **body},
    )
    assert second.status_code == 200, second.text
    summary = (
        await client.get("/api/me/usage/summary", params={"month": "2026-12"})
    ).json()
    credential = next(
        row for row in summary["credentials"] if row["credential_id"] == str(first)
    )
    model = next(row for row in summary["models"] if row["provider"] == "anthropic")
    for group in (credential, model):
        assert {key: group[key] for key in expected} == expected


@pytest.mark.parametrize("explicit", [False, True])
async def test_nonstreaming_playground_releases_connection_before_call(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
    explicit: bool,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    credential_id = await add_credential(client)
    engine = fake.meter.read.kw["bind"]
    assert isinstance(engine, AsyncEngine)
    pool = engine.pool
    assert isinstance(pool, QueuePool)

    class PoolCheckingAdapter(FakeAdapter):
        async def generate_text(
            self, request: TextRequest, credential: ProviderCredential
        ) -> TextResult:
            assert pool.checkedout() == 0
            return await super().generate_text(request, credential)

    fake.adapters = {"anthropic": PoolCheckingAdapter("Invented answer", OBSERVED)}
    selection = (
        {"credential_id": str(credential_id), "model": "sample"}
        if explicit
        else {"tier": "fast"}
    )
    response = await client.post(
        "/api/playground/generate",
        json={**selection, "prompt": "Invented test prompt", "max_tokens": 32},
    )
    assert response.status_code == 200, response.text
    assert response.json()["text"] == "Invented answer"


@pytest.mark.parametrize(
    ("statuses", "explicit", "expected"),
    [
        (("disabled",), False, (1, 0, 0)),
        (("invalid",), False, (0, 1, 0)),
        (("over_cap",), False, (0, 0, 1)),
        (("disabled", "invalid", "over_cap"), False, (1, 1, 1)),
        (("disabled",), True, (1, 0, 0)),
        (("invalid",), True, (0, 1, 0)),
    ],
    ids=[
        "disabled",
        "invalid",
        "over-cap",
        "mixed",
        "explicit-disabled",
        "explicit-invalid",
    ],
)
async def test_no_usable_credential_reasons(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
    statuses: tuple[str, ...],
    explicit: bool,
    expected: tuple[int, ...],
) -> None:
    user = await account_factory()
    await login(client, user.email)
    for index, status in enumerate(statuses):
        reply = await client.post(
            "/api/me/credentials",
            json={
                "provider": "anthropic",
                "label": f"sample-{index}",
                "key": "invented-api-key",
                "tier_models": {"text.fast": "sample"},
                "monthly_cap_usd": "0" if status == "over_cap" else None,
            },
        )
        assert reply.status_code == 201
        identifier = UUID(reply.json()["id"])
        if status != "over_cap":
            async with fake.meter.write.begin() as session:
                await CredentialRepository(session, user.id).update(
                    identifier, status=status
                )
    selection = (
        {"credential_id": str(identifier), "model": "sample"}
        if explicit
        else {"tier": "fast"}
    )
    body = {**selection, "prompt": "Sample", "max_tokens": 16}
    response = await client.post("/api/playground/generate", json=body)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "ai.no_usable_credentials"
    assert error["message"] == (
        "No usable credential is available. Check credential status, monthly caps,"
        " and whether the stored keys can be read."
    )
    assert error["params"] == dict(
        zip(
            ("disabled", "invalid", "over_cap", "unreadable"),
            (*expected, 0),
            strict=True,
        )
    )

    streamed = await client.post(
        "/api/playground/generate", json={**body, "stream": True}
    )
    assert streamed.status_code == 200
    event, data = streamed.text.strip().splitlines()
    assert event == "event: error"
    assert json.loads(data.removeprefix("data: "))["error"] == error


@pytest.mark.parametrize(("stream", "locale"), [(False, "en"), (True, "zh-CN")])
async def test_skip_unreadable_credential(
    app: FastAPI,
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
    caplog: pytest.LogCaptureFixture,
    stream: bool,
    locale: str,
) -> None:
    user = await account_factory(locale=locale)
    await login(client, user.email)
    path = "/api/me/credentials"
    first = await add_credential(client)
    new_keyring = master_keyring(generate_master_key())
    app.state.keyring = fake.own_keys.keyring = new_keyring
    fake.adapters = {
        "anthropic": FakeAdapter(error=InvalidRequest),
        "openai": FakeAdapter("fallback", OBSERVED),
    }
    body = {"tier": "fast", "prompt": "Sample", "max_tokens": 16, "stream": stream}
    response = await client.post("/api/playground/generate", json=body)
    if stream:
        assert response.status_code == 200
        assert response.text.startswith("event: error")
        error = json.loads(response.text.strip().splitlines()[1].removeprefix("data: "))
    else:
        assert response.status_code == 422
        error = response.json()
    assert error["error"]["code"] == "ai.no_usable_credentials"
    assert error["error"]["message"] == (
        "没有可用的凭据。请检查凭据状态、月度额度以及已保存的密钥能否读取。"
        if stream
        else "No usable credential is available. Check credential status, monthly caps,"
        " and whether the stored keys can be read."
    )
    assert error["error"]["params"] == {
        "disabled": 0,
        "invalid": 0,
        "over_cap": 0,
        "unreadable": 1,
    }
    assert (await client.get("/api/me/usage/actions")).json()[0]["call_count"] == 0

    second = await add_credential(client, "openai")
    listed = await client.get(path)
    assert {item["id"]: item["unreadable"] for item in listed.json()} == {
        str(first): True,
        str(second): False,
    }
    renamed = await client.patch(f"{path}/{first}", json={"label": "Unreadable sample"})
    assert renamed.status_code == 200
    assert renamed.json()["unreadable"] is True
    assert renamed.json()["priced"] == {"text.fast": True, "text.strong": False}
    recovered = await client.post("/api/playground/generate", json=body)
    assert recovered.status_code == 200
    if stream:
        assert "event: done" in recovered.text
    else:
        assert recovered.json()["text"] == "fallback"
    async with fake.meter.read() as session:
        attempts = await load_usage(session, user.id)
        assert [(row.call.credential_id, row.call.attempt) for row in attempts] == [
            (second, 1)
        ]

    key = "invented-new-key-marker"
    replacement = await client.patch(f"{path}/{first}", json={"key": key})
    assert replacement.status_code == 200
    assert replacement.json()["unreadable"] is False
    assert replacement.json()["priced"] == renamed.json()["priced"]
    repaired = await client.get(path)
    assert all(not item["unreadable"] for item in repaired.json())
    assert [
        (record.levelname, record.getMessage())
        for record in caplog.records
        if record.name == "app.ai.router"
    ] == [("WARNING", f"Skipping unreadable credential {first}")] * 2
    for secret in ("invented-api-key", key):
        for output in (response, listed, renamed, recovered, replacement, repaired):
            assert secret not in output.text
        assert secret not in caplog.text


@pytest.mark.parametrize("stream", [False, True])
async def test_skipping_unreadable_key_does_not_retry_unknown_outcome(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
    stream: bool,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    unreadable = await add_credential(client)
    first_readable = await add_credential(client, "openai")
    response = await client.post(
        "/api/me/credentials",
        json={
            "provider": "anthropic",
            "label": "Last",
            "key": "invented-last-marker",
            "tier_models": {"text.fast": "sample"},
            "priority": 10,
        },
    )
    assert response.status_code == 201
    async with fake.meter.write.begin() as session:
        await CredentialRepository(session, user.id).update(
            unreadable, encrypted_key=b"unreadable"
        )
    fake.adapters = {
        "openai": FakeAdapter(error=OutcomeUnknown),
        "anthropic": FakeAdapter(error=InvalidRequest),
    }
    response = await client.post(
        "/api/playground/generate",
        json={"tier": "fast", "prompt": "Sample", "max_tokens": 16, "stream": stream},
    )
    assert "ai.outcome_unknown" in response.text
    async with fake.meter.read() as session:
        attempts = await load_usage(session, user.id)
        assert [(row.call.credential_id, row.call.error_class) for row in attempts] == [
            (first_readable, "OutcomeUnknown")
        ]


@pytest.mark.parametrize("stream", [False, True])
async def test_auth_failure_for_old_key_does_not_invalidate_replacement(
    fake: AiRouter,
    client: AsyncClient,
    account_factory: AccountFactory,
    stream: bool,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    credential_id = await add_credential(client)
    path = f"/api/me/credentials/{credential_id}"
    new_key = "invented-new-marker"

    class RejectOldKey(FakeAdapter):
        async def reject_if_old(self, credential: ProviderCredential) -> None:
            if credential.key != new_key:
                reply = await client.patch(path, json={"key": new_key})
                assert reply.status_code == 200
                raise AuthFailed()

        async def generate_text(
            self, request: TextRequest, credential: ProviderCredential
        ) -> TextResult:
            await self.reject_if_old(credential)
            return await super().generate_text(request, credential)

        async def stream_text(
            self, request: TextRequest, credential: ProviderCredential
        ) -> AsyncGenerator[TextDelta | TextResult, None]:
            await self.reject_if_old(credential)
            async with aclosing(super().stream_text(request, credential)) as events:
                async for event in events:
                    yield event

    fake.adapters = {"anthropic": RejectOldKey()}
    body = {
        "credential_id": str(credential_id),
        "model": "sample",
        "prompt": "Sample",
        "max_tokens": 16,
        "stream": stream,
    }
    response = await client.post("/api/playground/generate", json=body)
    if stream:
        assert response.status_code == 200
        event, data = response.text.strip().splitlines()
        assert event == "event: error"
        error = json.loads(data.removeprefix("data: "))["error"]
    else:
        assert response.status_code == 502
        error = response.json()["error"]
    assert error["params"] == {"errors": ["AuthFailed"]}
    recovered = await client.post("/api/playground/generate", json=body)
    assert recovered.status_code == 200
    if stream:
        assert "event: done" in recovered.text
