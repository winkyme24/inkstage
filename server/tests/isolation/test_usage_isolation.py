from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.ai.metering import Attempt, actions, calls, pending_calls, usage
from app.ai.providers.fake import FakeAdapter
from app.ai.types import ProviderCredential, TextDelta, TextRequest, TextResult, Usage
from app.core.ownership import OwnedMixin, unscoped
from app.core.permissions import Role
from app.db.base import utc_now
from app.db.models import Action, ModelCall, UsageEvent
from app.db.session import make_session_factory
from app.main import create_app
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login

from .test_ai_metering import add_credential


@dataclass(frozen=True)
class UsageResource:
    factory: Callable[
        [AsyncClient, AccountFactory], Awaitable[tuple[UUID, UUID, UUID, UUID]]
    ]
    extract: Callable[[dict], list[str]]
    route: str = "/api/me/usage/actions"


@pytest.fixture
def fake_usage(app: FastAPI, client: AsyncClient) -> None:
    api = app.state.ai
    api.adapters = {"anthropic": FakeAdapter("Sample", Usage(token_in=3, token_out=5))}
    api.meter.prices = {"anthropic": {"sample": {"token_in": "1", "token_out": "2"}}}


async def example(
    client: AsyncClient,
    account_factory: AccountFactory,
) -> tuple[UUID, UUID, UUID, UUID]:
    owner = await account_factory()
    await login(client, owner.email)
    credential_id = await add_credential(client)
    result = await client.post(
        "/api/playground/generate",
        json={
            "credential_id": str(credential_id),
            "model": "sample",
            "prompt": "Sample input",
            "max_tokens": 32,
        },
    )
    assert result.status_code == 200, result.text
    return (
        owner.id,
        credential_id,
        UUID(result.json()["action_id"]),
        UUID(result.json()["call_id"]),
    )


METERING_REGISTRY: dict[type[OwnedMixin], UsageResource] = {
    Action: UsageResource(example, lambda action: [action["id"]]),
    ModelCall: UsageResource(
        example, lambda action: [call["id"] for call in action["calls"]]
    ),
    UsageEvent: UsageResource(
        example,
        lambda action: [
            line["unit"] for call in action["calls"] for line in call["usage"]
        ],
    ),
}


METERING_ROUTES = {
    ("POST", "/api/playground/generate"),
    ("GET", "/api/me/usage/actions"),
    ("GET", "/api/me/usage/actions/{identifier}"),
    ("GET", "/api/me/usage/summary"),
}


@pytest.mark.parametrize("streamed", [False, True])
async def test_playground_attempt_is_committed_before_provider_and_settled_once(
    app: FastAPI, client: AsyncClient, account_factory: AccountFactory, streamed: bool
) -> None:
    owner = await account_factory()
    await login(client, owner.email)
    credential_id = await add_credential(client, cap="1")
    observed: list[UUID] = []

    class ObserveDispatch(FakeAdapter):
        async def observe(self) -> None:
            async with app.state.session_factory() as session:
                [attempt] = await pending_calls(session, owner.id).list(limit=None)
                assert attempt.credential_id == credential_id
                assert attempt.streamed is streamed
                assert await calls(session, owner.id).list(limit=None) == []
                observed.append(attempt.id)
            [key] = (await client.get("/api/me/credentials")).json()
            assert key["unsettled_calls"] == 1 and key["cap_unreliable"] is False

        async def generate_text(
            self, request: TextRequest, credential: ProviderCredential
        ) -> TextResult:
            await self.observe()
            return await super().generate_text(request, credential)

        async def stream_text(
            self, request: TextRequest, credential: ProviderCredential
        ) -> AsyncGenerator[TextDelta | TextResult, None]:
            await self.observe()
            async for chunk in super().stream_text(request, credential):
                yield chunk

    app.state.ai.adapters = {
        "anthropic": ObserveDispatch(usage=Usage(token_in=3, token_out=5))
    }
    response = await client.post(
        "/api/playground/generate",
        json={
            "credential_id": str(credential_id),
            "model": "sample",
            "prompt": "Sample",
            "max_tokens": 12,
            "stream": streamed,
        },
    )
    assert response.status_code == 200, response.text
    async with app.state.session_factory() as session:
        [finished] = await calls(session, owner.id).list(limit=None)
        assert observed == [finished.id] and finished.status == "ok"
        assert await pending_calls(session, owner.id).list(limit=None) == []
        events = await usage(session, owner.id).list(limit=None)
        assert {event.unit: event.quantity for event in events} == {
            "token_in": 3,
            "token_out": 5,
        }
    [key] = (await client.get("/api/me/credentials")).json()
    assert key["unsettled_calls"] == 0


async def test_startup_settles_only_unfinished_attempts_and_never_replays(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    fake_usage: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, credential, complete_action, complete_call = await example(
        client, account_factory
    )
    stranger = await account_factory()
    meter = app.state.ai.meter
    async with meter.write.begin() as session:
        # The provider usage committed, but the process died before closing the action.
        await actions(session, owner).update(
            complete_action, status="running", finished_at=None
        )
        run = await actions(session, owner).create(type="playground", status="running")
        attempt = await pending_calls(session, owner).create(
            action_id=run.id,
            attempt=1,
            provider="anthropic",
            model="sample",
            credential_id=credential,
            streamed=False,
        )
        assert await pending_calls(session, stranger.id).list(limit=None) == []
    page = (await client.get(f"/api/me/usage/actions/{run.id}")).json()
    assert page["call_count"] == page["unsettled_calls"] == 1
    assert page["unknown_cost_calls"] == 0 and page["cost_usd"] is None
    [open_call] = page["calls"]
    assert (open_call["id"], open_call["status"]) == (str(attempt.id), "pending")
    assert (
        open_call["provider"],
        open_call["model"],
        open_call["credential_label"],
    ) == (
        "anthropic",
        "sample",
        "anthropic",
    )
    [active, _] = (await client.get("/api/me/usage/actions")).json()
    assert active["id"] == str(run.id)
    assert (active["unknown_cost_calls"], active["unsettled_calls"]) == (0, 1)
    summary = "/api/me/usage/summary"
    month = {"month": utc_now().strftime("%Y-%m")}
    monthly = (await client.get(summary, params=month)).json()
    for total in (monthly, *monthly["credentials"], *monthly["models"]):
        assert total["known_cost_usd"] == "0.000013"
        assert (total["unknown_cost_calls"], total["unsettled_calls"]) == (0, 1)
    with monkeypatch.context() as clock:
        clock.setattr(
            "app.api.credentials.utc_now", lambda: utc_now() + timedelta(days=32)
        )
        [key] = (await client.get("/api/me/credentials")).json()
        assert key["unsettled_calls"] == 1

    for _ in range(2):
        restarted = create_app(app.state.settings)
        async with restarted.router.lifespan_context(restarted):
            async with restarted.state.session_factory() as session:
                [recovered] = await calls(session, owner).list(
                    limit=None, extra=(ModelCall.action_id == run.id,)
                )
                assert recovered.id == attempt.id
                assert recovered.status == "aborted" and not recovered.usage_reported
                assert (
                    await usage(session, owner).list(
                        limit=None, extra=(UsageEvent.call_id == recovered.id,)
                    )
                    == []
                )
                assert await pending_calls(session, owner).list(limit=None) == []
                assert (
                    await actions(session, owner).get(run.id)
                ).status == "interrupted"
                assert (await calls(session, owner).get(complete_call)).status == "ok"
                assert (
                    await actions(session, owner).get(complete_action)
                ).status == "interrupted"
    monthly = (await client.get(summary, params=month)).json()
    for total in (monthly, *monthly["credentials"], *monthly["models"]):
        assert total["known_cost_usd"] == "0.000013"
        assert (total["unknown_cost_calls"], total["unsettled_calls"]) == (1, 0)


async def test_failed_settlement_becomes_unknown_without_restart(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    fake_usage: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = await account_factory()
    await login(client, owner.email)
    credential = await add_credential(client, cap="1")
    ai = app.state.ai
    attempts: list[Attempt] = []

    async def lose_connection(attempt: Attempt) -> None:
        assert attempt.credential.usage is not None
        attempts.append(attempt)
        raise DBAPIError(None, None, ConnectionError(), connection_invalidated=True)

    body = {
        "credential_id": str(credential),
        "model": "sample",
        "prompt": "Invented text",
        "max_tokens": 32,
    }
    with monkeypatch.context() as failure:
        failure.setattr(ai.meter, "record", lose_connection)
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url=str(client.base_url),
            headers={"Origin": client.headers["origin"]},
            cookies=client.cookies,
        ) as interrupted:
            assert (
                await interrupted.post("/api/playground/generate", json=body)
            ).status_code == 500

    [abandoned] = attempts
    attempt_id = abandoned.id
    [row] = (await client.get("/api/me/usage/actions")).json()
    assert row["status"] == "failed"
    detail = (await client.get(f"/api/me/usage/actions/{row['id']}")).json()
    [call] = detail["calls"]
    assert (call["id"], call["status"], call["usage"]) == (
        str(attempt_id),
        "aborted",
        [],
    )
    monthly = (
        await client.get(
            "/api/me/usage/summary", params={"month": utc_now().strftime("%Y-%m")}
        )
    ).json()
    for report in (row, detail, monthly, *monthly["credentials"], *monthly["models"]):
        assert (
            report["known_cost_usd"],
            report["unknown_cost_calls"],
            report["unsettled_calls"],
        ) == ("0", 1, 0)
    [key] = (await client.get("/api/me/credentials")).json()
    assert (key["cap_unreliable"], key["unsettled_calls"]) == (True, 0)
    async with ai.meter.read() as session:
        assert await pending_calls(session, owner.id).list(limit=None) == []

    assert await ai.meter.record(abandoned) == (attempt_id, None)
    assert (await client.post("/api/playground/generate", json=body)).status_code == 200
    async with ai.meter.read() as session:
        recorded = await calls(session, owner.id).list(limit=None)
        assert [
            (attempt.id, attempt.status)
            for attempt in recorded
            if attempt.id == attempt_id
        ] == [(attempt_id, "aborted")]
        assert len(recorded) == 2


async def test_usage_action_pages_start_with_the_newest_actions(
    engine: AsyncEngine,
    client: AsyncClient,
    account_factory: AccountFactory,
) -> None:
    owner = await account_factory()
    await login(client, owner.email)
    start = utc_now()
    async with make_session_factory(engine).begin() as session:
        repository = actions(session, owner.id)
        # Include equal timestamps across a page boundary and UUIDs that do
        # not sort in the same order as creation time.
        for minute, identifier in (
            (0, 32),
            (2, 10),
            (1, 99),
            (2, 20),
            (0, 40),
            (2, 30),
        ):
            await repository.create(
                id=UUID(int=identifier),
                created_at=start + timedelta(minutes=minute),
                type="playground",
                status="succeeded",
            )

    for offset, expected in ((0, [30, 20]), (2, [10, 99]), (4, [40, 32]), (6, [])):
        page = await client.get(
            "/api/me/usage/actions", params={"offset": offset, "limit": 2}
        )
        assert page.status_code == 200
        assert [row["id"] for row in page.json()] == [
            str(UUID(int=identifier)) for identifier in expected
        ]


@pytest.mark.parametrize(
    "resource",
    METERING_REGISTRY.values(),
    ids=[model.__name__ for model in METERING_REGISTRY],
)
@pytest.mark.parametrize("other_role", [Role.USER, Role.ADMIN])
async def test_usage_routes_do_not_expose_another_owner(
    resource: UsageResource,
    other_role: Role,
    client: AsyncClient,
    account_factory: AccountFactory,
    fake_usage: None,
) -> None:
    _, credential_id, action_id, _ = await resource.factory(client, account_factory)
    path = f"{resource.route}/{action_id}"
    assert resource.extract((await client.get(path)).json())
    assert (await client.get(resource.route)).json()[0]["id"] == str(action_id)
    month = utc_now().strftime("%Y-%m")
    summary = "/api/me/usage/summary"
    assert (await client.get(summary, params={"month": month})).json()["models"]

    other = await account_factory(other_role)
    client.cookies.clear()
    await login(client, other.email)
    assert (await client.get(path)).status_code == 404
    assert (await client.get(resource.route)).json() == []
    assert (await client.get(summary, params={"month": month})).json() == {
        "month": month,
        "known_cost_usd": "0",
        "unknown_cost_calls": 0,
        "unsettled_calls": 0,
        "credentials": [],
        "models": [],
    }
    for streamed in (True, False):
        response = await client.post(
            "/api/playground/generate",
            json={
                "credential_id": str(credential_id),
                "model": "sample",
                "prompt": "Unauthorized example",
                "max_tokens": 16,
                "stream": streamed,
            },
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("model", [ModelCall, UsageEvent])
async def test_metering_database_triggers_reject_mutation(
    engine: AsyncEngine,
    client: AsyncClient,
    account_factory: AccountFactory,
    fake_usage: None,
    model: type[ModelCall] | type[UsageEvent],
) -> None:
    await example(client, account_factory)
    table = model.__table__
    cols = ", ".join(column.name for column in table.columns)
    target = table.name
    field = "status" if model is ModelCall else "quantity"
    sample = "'error'" if model is ModelCall else "99"
    names = ", ".join(
        sample if col.name == field else col.name for col in table.columns
    )
    insert = f" INTO {target} ({cols}) SELECT {names} FROM {target}"
    statements = [f"UPDATE {target} SET {field} = {sample}", f"DELETE FROM {target}"]
    if engine.dialect.name == "sqlite":
        statements += ["INSERT OR REPLACE" + insert, "REPLACE" + insert]
    else:
        statements += [
            f"TRUNCATE {target} CASCADE",
            "INSERT"
            + insert
            + f" ON CONFLICT (id) DO UPDATE SET {field} = excluded.{field}",
        ]
    if model is UsageEvent:
        new_id = uuid4()
        is_sqlite = engine.dialect.name == "sqlite"
        id_sql = f"'{new_id.hex}'" if is_sqlite else f"CAST('{new_id}' AS UUID)"
        replacement = ", ".join(
            id_sql if col.name == "id" else "99" if col.name == "quantity" else col.name
            for col in table.columns
        )
        # Select a single line so the only conflict is the existing alternate key.
        alternate_insert = (
            f" INTO {target} ({cols}) SELECT {replacement} FROM {target} LIMIT 1"
        )
        if is_sqlite:
            statements += [
                "INSERT OR REPLACE" + alternate_insert,
                "REPLACE" + alternate_insert,
            ]
        else:
            statements.append(
                "INSERT" + alternate_insert + " ON CONFLICT (call_id, unit) "
                "DO UPDATE SET quantity = excluded.quantity"
            )
    read = text(f"SELECT * FROM {target} ORDER BY id")
    async with engine.connect() as connection:
        before = (await connection.execute(read)).all()
    assert before
    for statement in statements:
        with pytest.raises(DBAPIError, match=f"{target} rows are append-only"):
            async with engine.begin() as connection:
                await connection.execute(text(statement))
        async with engine.connect() as connection:
            assert (await connection.execute(read)).all() == before


@pytest.mark.parametrize("operation", ["update", "delete"])
@pytest.mark.parametrize("model", [ModelCall, UsageEvent])
async def test_metering_orm_flush_is_append_only(
    engine: AsyncEngine,
    client: AsyncClient,
    account_factory: AccountFactory,
    fake_usage: None,
    model: type[ModelCall] | type[UsageEvent],
    operation: str,
) -> None:
    owner, _, _, _ = await example(client, account_factory)
    async with make_session_factory(engine)() as session:
        row: ModelCall | UsageEvent
        if model is ModelCall:
            row = (await calls(session, owner).list())[0]
        else:
            row = (await usage(session, owner).list())[0]
        with unscoped("test that append-only rejects ORM writes even in trusted scope"):
            if operation == "delete":
                await session.delete(row)
            elif isinstance(row, ModelCall):
                row.status = "error"
            else:
                row.quantity = 99
            with pytest.raises(ValueError, match="Rows are append-only"):
                await session.flush()


async def test_database_rejects_cross_owner_usage_reference(
    engine: AsyncEngine,
    client: AsyncClient,
    account_factory: AccountFactory,
    fake_usage: None,
) -> None:
    _, _, _, call_id = await example(client, account_factory)
    other = await account_factory()
    with pytest.raises(IntegrityError):
        async with make_session_factory(engine).begin() as session:
            await usage(session, other.id).create(
                call_id=call_id, unit="token_in", quantity=1
            )
