import asyncio
from collections.abc import AsyncIterator
from dataclasses import asdict
from datetime import timedelta
from time import monotonic
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import MetaData, Table
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import instrumentation
from sqlalchemy.schema import DropTable

from app.ai.catalogue import Catalogue
from app.ai.errors import OutcomeUnknown
from app.ai.estimate import Estimate
from app.ai.metering import (
    Attempt,
    actions,
    calls,
    create_action,
    finish_action,
    pending_calls,
)
from app.ai.payer import ActionOutcome, CallRecord, Slot, Unavailable
from app.ai.providers.fake import FakeAdapter
from app.ai.router import AiRouter
from app.ai.types import (
    CallContext,
    Message,
    ProviderCredential,
    TextRequest,
    TextResult,
)
from app.core.config import Settings
from app.core.permissions import Role
from app.db.base import Base, utc_now
from app.db.migrations.runner import migration_plan
from app.db.models import Action
from app.extensions.loader import discover_extensions
from app.main import create_app
from app.services.assist import runs as assist_runs
from tests.accounts.conftest import AccountFactory
from tests.async_wait import wait_with_active_timeout
from tests.isolation import registry
from tests.isolation.registry import IsolationContribution, Resource
from tests.isolation.test_ai_metering import OBSERVED, add_credential
from tests.isolation.test_extension_data import (
    assert_cross_owner_isolation,
    assert_extension_guards,
    assert_model_coverage,
    assert_owned_keys,
    assert_route_coverage,
)
from tests.isolation.test_isolation import create_project
from tests.isolation.test_scene_api import make_scene
from tests.payer_sample import LEDGER, SAMPLE_KEY, PayerSample, map_ledger
from tests.test_extension_loader import TestEntryPoint, install
from tests.test_identities import login

BODY = {"tier": "fast", "prompt": "invented-request-marker", "max_tokens": 32}
ANSWER = "invented-response-marker"
LIST = "/api/x/payer_sample" + LEDGER
RESOURCE = Resource(LIST, LIST + "/{identifier}", {}, {}, item_methods=("GET",))


@pytest.fixture
async def sample(
    engine: AsyncEngine,
    settings: Settings,
    account_db: None,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[PayerSample]:
    model = map_ledger()
    extension = PayerSample(model)
    install(monkeypatch, extension)
    contribution = IsolationContribution({model: RESOURCE}, {})
    entries = (TestEntryPoint(lambda: contribution),)
    monkeypatch.setattr(registry, "entry_points", lambda **_: entries)
    migration = migration_plan(settings, discover_extensions())[1]
    await asyncio.to_thread(migration.upgrade)
    try:
        yield extension
    finally:
        async with engine.begin() as connection:
            await connection.execute(DropTable(model.__table__, if_exists=True))
            await connection.execute(
                DropTable(Table(migration.version_table, MetaData()), if_exists=True)
            )
        Base.metadata.remove(model.__table__)
        manager = instrumentation.manager_of_class(model)
        Base.registry._dispose_manager_and_mapper(manager)
        Base.registry._managers.pop(manager)


@pytest.fixture
def app(settings: Settings, sample: PayerSample) -> FastAPI:
    return create_app(settings)


async def test_payer_ledger_isolation(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    engine: AsyncEngine,
) -> None:
    assert_model_coverage()
    assert_owned_keys()
    assert_route_coverage(app)
    await assert_extension_guards(engine)
    await assert_cross_owner_isolation(RESOURCE, Role.USER, client, account_factory)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("hook_failure", [None, "settled_db", "close"])
async def test_payer_dispatch_and_savepoint(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    sample: PayerSample,
    caplog: pytest.LogCaptureFixture,
    hook_failure: str | None,
    stream: bool,
) -> None:
    payer = sample.payer
    if hook_failure:
        payer.fail.add(hook_failure)
    ai: AiRouter = app.state.ai
    user = await account_factory()
    await login(client, user.email)
    assert (await client.get("/api/payers")).json() == [
        {"id": "own_keys", "unit": "usd", "reserves": False},
        {"id": payer.id, "unit": payer.unit, "reserves": False},
    ]
    ai.adapters = {"anthropic": FakeAdapter(ANSWER, OBSERVED)}
    ai.meter.prices = {
        "anthropic": {"sample": {"token_in": "0.001", "token_out": "0.002"}}
    }
    response = await client.post(
        "/api/playground/generate", json={**BODY, "payer": payer.id, "stream": stream}
    )
    assert response.status_code == 200
    assert ANSWER in response.text
    assert SAMPLE_KEY not in response.text + caplog.text
    async with ai.meter.read() as session:
        [action] = await actions(session, user.id).list()
        [call] = await calls(session, user.id).list()
        [ledger] = await payer.rows(session, user.id).list()
        assert not await pending_calls(session, user.id).list()
        assert (action.payer, action.status, action.payer_error) == (
            payer.id,
            "succeeded",
            hook_failure is not None,
        )
        assert (call.credential_id, call.credential_ref) == (None, "sample-slot")
        assert (ledger.status, ledger.attempts) == (
            "open" if hook_failure == "close" else "succeeded",
            0 if hook_failure == "settled_db" else 1,
        )
    record, outcome = payer.observed
    assert isinstance(record, CallRecord)
    assert asdict(record) == {
        "id": call.id,
        "attempt": 1,
        "provider": "anthropic",
        "model": "sample",
        "ref": "sample-slot",
        "role": None,
        "status": "ok",
        "error_class": None,
        "usage": {
            "token_in": 1,
            "token_out": 2,
            "token_cache_read": 0,
            "token_cache_write": 0,
        },
        "cost_nusd": 5,
        "may_have_been_billed": True,
        "ceiling_nusd": None,
        "over_ceiling": False,
        "known_cost_nusd": 5,
    }
    assert outcome == ActionOutcome("succeeded", 5, 0)
    detail = await client.get(f"/api/me/usage/actions/{action.id}")
    assert detail.status_code == 200
    assert SAMPLE_KEY not in detail.text
    summary = await client.get(f"/api/me/usage/summary?month={utc_now():%Y-%m}")
    assert summary.status_code == 200
    assert summary.json()["credentials"] == []


async def test_payer_refusal_named_credential_and_no_fallback(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    sample: PayerSample,
) -> None:
    payer = sample.payer
    ai: AiRouter = app.state.ai
    user = await account_factory()
    await login(client, user.email)
    key = await add_credential(client)
    ai.adapters = {"anthropic": FakeAdapter(ANSWER, OBSERVED)}
    payer.disabled_for = user.id
    assert (await client.get("/api/payers")).json() == [
        {"id": "own_keys", "unit": "usd", "reserves": False}
    ]
    for requested in (payer.id, "x.missing.account"):
        unavailable = await client.post(
            "/api/playground/generate", json={**BODY, "payer": requested}
        )
        assert unavailable.json()["error"]["code"] == "ai.payer_unavailable"
    payer.disabled_for = None
    payer.refuse = True
    refused = await client.post(
        "/api/playground/generate", json={**BODY, "payer": payer.id}
    )
    assert refused.json()["error"]["code"] == "x.payer_sample.refused"
    named = await client.post(
        "/api/playground/generate",
        json={
            "payer": payer.id,
            "credential_id": str(key),
            "model": "sample",
            "prompt": BODY["prompt"],
            "max_tokens": BODY["max_tokens"],
        },
    )
    assert named.json()["error"]["code"] == "ai.payer_named_credential"
    async with ai.meter.read() as session:
        assert not await actions(session, user.id).list()
        assert not await payer.rows(session, user.id).list()
        assert not await calls(session, user.id).list()

    payer.refuse = False

    class FailingAdapter(FakeAdapter):
        async def generate_text(
            self, request: TextRequest, credential: ProviderCredential
        ) -> TextResult:
            assert credential.key == SAMPLE_KEY
            raise OutcomeUnknown()

    ai.adapters = {"anthropic": FailingAdapter(ANSWER, OBSERVED)}
    failed = await client.post(
        "/api/playground/generate", json={**BODY, "payer": payer.id}
    )
    assert failed.status_code == 502
    record, outcome = payer.observed
    assert isinstance(record, CallRecord) and record.error_class == "OutcomeUnknown"
    assert outcome == ActionOutcome("failed", 0, 1)


async def test_payer_credential_availability_is_per_model(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    sample: PayerSample,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ai: AiRouter = app.state.ai
    ai.catalogue = Catalogue.model_validate(
        {"tiers": {"text.fast": [{"provider": "anthropic", "model": "second"}]}}
    )
    ai.adapters = {"anthropic": FakeAdapter(ANSWER, OBSERVED)}
    payer = sample.payer
    requested: list[str] = []

    async def credential(
        user: UUID, slot: Slot, model: str
    ) -> ProviderCredential | Unavailable:
        requested.append(model)
        if model == "sample":
            return "unreadable"
        return ProviderCredential(model, SAMPLE_KEY)

    monkeypatch.setattr(payer, "credential", credential)
    await login(client, (await account_factory()).email)
    response = await client.post(
        "/api/playground/generate", json={**BODY, "payer": payer.id}
    )
    assert response.status_code == 200
    assert requested == ["sample", "second"]
    call, _ = payer.observed
    assert isinstance(call, CallRecord)
    assert (call.ref, call.model, call.attempt) == ("sample-slot", "second", 1)


async def test_payer_slots_failure_is_sanitized(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    sample: PayerSample,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ai: AiRouter = app.state.ai
    payer = sample.payer
    slots = AsyncMock(side_effect=RuntimeError(SAMPLE_KEY))
    monkeypatch.setattr(payer, "slots", slots)
    user = await account_factory()
    await login(client, user.email)
    await add_credential(client)
    ai.adapters = {"anthropic": FakeAdapter(ANSWER, OBSERVED)}

    response = await client.post(
        "/api/playground/generate", json={**BODY, "payer": payer.id}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "ai.payer_unavailable"
    slots.assert_awaited_once()
    assert "Payer slots failed (class=RuntimeError)" in caplog.text
    assert SAMPLE_KEY not in response.text + caplog.text
    async with ai.meter.read() as session:
        assert not await calls(session, user.id).list()
    assert not payer.observed


@pytest.mark.parametrize("pending", [False, True])
async def test_restart_settles_and_closes_before_extension_startup(
    app: FastAPI,
    account_factory: AccountFactory,
    sample: PayerSample,
    pending: bool,
) -> None:
    user = await account_factory()
    async with app.router.lifespan_context(app):
        ai: AiRouter = app.state.ai
        async with ai.meter.write.begin() as session:
            action = await create_action(
                session,
                user.id,
                "sample",
                payers=ai.meter.payers,
                requested=sample.payer.id,
            )
            await actions(session, user.id).update(
                action.id, created_at=utc_now() - timedelta(days=1)
            )
        if pending:
            attempt = Attempt(
                CallContext(user.id, action.id),
                1,
                None,
                "anthropic",
                ProviderCredential("sample", SAMPLE_KEY),
                False,
                monotonic(),
                encrypted_key=None,
                credential_ref="sample-slot",
            )
            await ai.meter.dispatch(attempt, None, None)
            await FakeAdapter(ANSWER, OBSERVED).generate_text(
                TextRequest(
                    messages=[Message(role="user", content="Sample")], max_tokens=32
                ),
                attempt.credential,
            )
    assert not sample.payer.observed
    for _ in range(2):
        async with app.router.lifespan_context(app):
            ai = app.state.ai
            async with ai.meter.read() as session:
                row = await actions(session, user.id).get(action.id)
                assert (row.status, row.payer_error) == ("interrupted", False)
                assert not await pending_calls(session, user.id).list()
            assert sample.recovered_at_startup == sample.payer.observed
            assert len(sample.payer.observed) == (2 if pending else 1)
            if pending:
                record = sample.payer.observed[0]
                assert isinstance(record, CallRecord) and record.status == "aborted"
            assert sample.payer.observed[-1] == ActionOutcome(
                "interrupted", 0, int(pending)
            )


async def test_cancel_after_action_insert_closes_reservation(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    sample: PayerSample,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await account_factory()
    ai: AiRouter = app.state.ai
    inserted = asyncio.Event()
    release = asyncio.Event()
    insert_action = ai.meter._insert_action

    async def delayed_return(
        user: UUID,
        kind: str,
        project_id: UUID | None,
        payer: str | None,
        estimate: Estimate | None,
    ) -> Action:
        action = await insert_action(user, kind, project_id, payer, estimate)
        inserted.set()
        await release.wait()
        return action

    async def open_action() -> None:
        async with ai.meter.open_action(user.id, "sample", payer=sample.payer.id):
            pytest.fail("Cancelled action must never start")

    monkeypatch.setattr(ai.meter, "_insert_action", delayed_return)
    task = asyncio.create_task(open_action())
    try:
        await wait_with_active_timeout(inserted.wait(), 5)
        task.cancel()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert sample.payer.observed == [ActionOutcome("interrupted", 0, 0)]


@pytest.mark.parametrize(
    "ending",
    [
        "cancel",
        "delete",
        "delete_after_response",
        "delete_after_record",
        "erase_scene",
        "shutdown",
        "spawn_failed",
    ],
)
async def test_run_endings(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    sample: PayerSample,
    monkeypatch: pytest.MonkeyPatch,
    ending: str,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    project = await create_project(client)
    ai: AiRouter = app.state.ai
    started = asyncio.Event()
    release_record = asyncio.Event()
    finish = AsyncMock(wraps=finish_action)
    if ending == "delete_after_record":
        monkeypatch.setattr(assist_runs, "finish_action", finish)

    class BlockingAdapter(FakeAdapter):
        async def generate_text(
            self, request: TextRequest, credential: ProviderCredential
        ) -> TextResult:
            started.set()
            await asyncio.Future()
            raise AssertionError("Only cancellation should end this provider call")

    ai.adapters = {"anthropic": BlockingAdapter(ANSWER, OBSERVED)}
    recorded_response = ending in ("delete_after_response", "delete_after_record")
    if recorded_response:
        ai.adapters = {"anthropic": FakeAdapter(ANSWER, OBSERVED)}
        ai.meter.prices = {
            "anthropic": {"sample": {"token_in": "0.001", "token_out": "0.002"}}
        }
        save_attempt = ai.meter.record

        async def delayed_record(attempt: Attempt) -> tuple[UUID, int | None]:
            if ending == "delete_after_record":
                result = await save_attempt(attempt)
                started.set()
                await release_record.wait()
                return result
            started.set()
            await release_record.wait()
            return await save_attempt(attempt)

        monkeypatch.setattr(ai.meter, "record", delayed_record)
    if ending == "spawn_failed":

        def fail_spawn(*args: object) -> None:
            raise RuntimeError("Invented spawn failure")

        monkeypatch.setattr(app.state.runner, "spawn", fail_spawn)
    path = f"/api/projects/{project}/assist/runs"
    body: dict[str, object] = {
        "tool": "free_question",
        "input": {"question": "What is next?"},
        "payer": sample.payer.id,
    }
    scene = None
    if ending == "erase_scene":
        scene = await make_scene(client, project)
        body.update(tool="scene_approaches", anchor={"scene_id": scene["id"]}, input={})
    created = await client.post(path, json=body)
    if ending == "spawn_failed":
        assert created.status_code == 500
        assert created.json()["error"]["code"] == "internal_error"
    else:
        assert created.status_code == 202, created.text
        run_id = UUID(created.json()["id"])
        try:
            await wait_with_active_timeout(started.wait(), 5)
            async with ai.meter.read() as session:
                pending = await pending_calls(session, user.id).list()
                if ending == "delete_after_record":
                    assert not pending
                else:
                    [attempt] = pending
                    assert (
                        attempt.credential_id is None
                        and attempt.credential_ref == "sample-slot"
                    )
            if ending == "cancel":
                assert (await client.post(f"{path}/{run_id}/cancel")).status_code == 200
            elif scene is not None:
                scene_url = f"/api/projects/{project}/scenes/{scene['id']}"
                revision = scene["revision"]
                assert (
                    await client.delete(scene_url, params={"revision": revision})
                ).status_code == 200
                assert (
                    await client.post(
                        f"{scene_url}/erase", json={"revision": revision + 1}
                    )
                ).status_code == 204
                [aborted, closed] = sample.payer.observed
                assert isinstance(aborted, CallRecord) and aborted.status == "aborted"
                assert closed == ActionOutcome("interrupted", 0, 1)
            elif ending.startswith("delete"):
                assert (
                    await client.delete(f"/api/projects/{project}")
                ).status_code == 204
                if ending == "delete_after_record":
                    assert sample.payer.observed[-1] == ActionOutcome(
                        "interrupted", 5, 0
                    )
        finally:
            release_record.set()
        await app.state.runner.shutdown()
    async with ai.meter.completion.begin() as session:
        [action] = await actions(session, user.id).list()
        assert not await pending_calls(session, user.id).list()
        if ending == "delete_after_record":
            assert [call.args[2] for call in finish.await_args_list] == [action.id] * 2
        expected = "failed" if ending == "spawn_failed" else "interrupted"
        assert (action.status, action.payer_error) == (expected, False)
        # A late or repeated cleanup must leave the original outcome intact.
        await finish_action(
            session,
            user.id,
            action.id,
            "failed",
            finished_at=utc_now(),
            payers=ai.meter.payers,
        )
    if ending != "spawn_failed":
        record = sample.payer.observed[0]
        assert isinstance(record, CallRecord)
        assert record.status == ("ok" if recorded_response else "aborted")
    assert sample.payer.observed[-1] == ActionOutcome(
        expected,
        5 if recorded_response else 0,
        int(not recorded_response and ending != "spawn_failed"),
    )
    assert len(sample.payer.observed) == (1 if ending == "spawn_failed" else 2)
