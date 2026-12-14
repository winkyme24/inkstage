import asyncio
from time import monotonic

import pytest
from alembic import command
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.ai.metering import Attempt, create_action
from app.ai.router import AiRouter
from app.ai.types import CallContext, ProviderCredential
from app.core.config import Settings
from app.db.migrations.runner import migration_plan
from app.db.models import Action, ModelCall, ModelCallPending, UsageEvent
from tests.accounts.conftest import AccountFactory
from tests.isolation.test_ai_metering import OBSERVED, add_credential
from tests.test_identities import login


@pytest.mark.usefixtures("core_migration_db")
async def test_payer_migration_preserves_ledger(
    app: FastAPI,
    client: AsyncClient,
    settings: Settings,
    account_factory: AccountFactory,
    engine: AsyncEngine,
) -> None:
    ai: AiRouter = app.state.ai
    owner = await account_factory()
    await login(client, owner.email)
    key = await add_credential(client)
    ai.meter.prices = {
        "anthropic": {"sample": {"token_in": "0.001", "token_out": "0.002"}}
    }
    async with ai.meter.write.begin() as session:
        action = await create_action(
            session, owner.id, "playground", payers=ai.meter.payers
        )
    ctx = CallContext(owner.id, action.id)
    finished = Attempt(
        ctx,
        1,
        key,
        "anthropic",
        ProviderCredential("sample", "test", usage=OBSERVED),
        False,
        monotonic(),
        encrypted_key=None,
        status="ok",
    )
    pending = Attempt(
        ctx,
        2,
        key,
        "anthropic",
        ProviderCredential("sample", "test"),
        False,
        monotonic(),
        encrypted_key=None,
    )
    await ai.meter.dispatch(finished, None, None)
    await ai.meter.record(finished)
    await ai.meter.dispatch(pending, None, None)
    database: AsyncEngine = ai.meter.read.kw["bind"]
    await database.dispose()
    await engine.dispose()
    config = migration_plan(settings, ())[0].config
    usage = UsageEvent.__table__
    call = ModelCall.__table__
    queued = ModelCallPending.__table__
    try:
        await asyncio.to_thread(command.downgrade, config, "0024")
        async with engine.connect() as connection:
            old_call = (
                await connection.execute(
                    select(call.c.id, call.c.credential_id, call.c.created_at)
                )
            ).one()
            old_pending = (
                await connection.execute(
                    select(queued.c.id, queued.c.credential_id, queued.c.created_at)
                )
            ).one()
            old_lines = (
                await connection.execute(select(usage).order_by(usage.c.id))
            ).all()
            assert old_call.id == finished.id and old_pending.id == pending.id
            assert len(old_lines) == 2
    finally:
        await engine.dispose()
        await asyncio.to_thread(command.upgrade, config, "head")
    await asyncio.to_thread(command.check, config)
    async with engine.connect() as connection:
        assert (
            await connection.execute(
                select(
                    call.c.id,
                    call.c.credential_id,
                    call.c.created_at,
                    call.c.credential_ref,
                )
            )
        ).one() == (*old_call, None)
        assert (
            await connection.execute(
                select(
                    queued.c.id,
                    queued.c.credential_id,
                    queued.c.created_at,
                    queued.c.credential_ref,
                )
            )
        ).one() == (*old_pending, None)
        assert (
            await connection.execute(select(usage).order_by(usage.c.id))
        ).all() == old_lines
        assert (
            await connection.execute(select(Action.payer, Action.payer_error))
        ).one() == ("own_keys", False)
    for table in (call, usage):
        with pytest.raises(DBAPIError, match="append-only"):
            async with engine.begin() as connection:
                await connection.execute(
                    update(table).values(created_at=table.c.created_at)
                )
        with pytest.raises(DBAPIError, match="append-only"):
            async with engine.begin() as connection:
                if engine.dialect.name == "sqlite":
                    await connection.exec_driver_sql(
                        f"INSERT OR REPLACE INTO {table.name} "
                        f"SELECT * FROM {table.name}"
                    )
                else:
                    await connection.exec_driver_sql(f"TRUNCATE {table.name} CASCADE")
    for values in ({"credential_id": None}, {"credential_ref": "both"}):
        with pytest.raises(IntegrityError, match="credential_source"):
            async with engine.begin() as connection:
                await connection.execute(update(queued).values(**values))

    # The old pending attempt can still become one final immutable record.
    assert (await ai.meter.record(pending))[0] == pending.id
    async with engine.connect() as connection:
        assert (await connection.execute(select(queued.c.id))).all() == []
