import asyncio
from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import Column, event
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.ownership import unscoped
from app.db.models import Project
from app.db.session import make_session_factory
from app.services.projects import project_repository
from tests.accounts.conftest import AccountFactory
from tests.async_wait import active_timeout
from tests.test_identities import login

from .test_isolation import create_project


async def test_rename_waits_for_the_current_writer(
    app: FastAPI, client: AsyncClient, account_factory: AccountFactory
) -> None:
    owner = await account_factory()
    await login(client, owner.email)
    project_id = await create_project(client)
    path = f"/api/projects/{project_id}"
    writer = app.state.write_session_factory
    engine = writer.kw["bind"]
    started = asyncio.Event()

    def observe_write(*args: object) -> None:
        statement = str(args[2]).upper()
        if statement.startswith("BEGIN IMMEDIATE") or (
            engine.dialect.name == "postgresql"
            and statement.startswith("UPDATE PROJECTS")
        ):
            started.set()

    async with active_timeout(10), asyncio.TaskGroup() as tasks:
        # Use an independent writer to exercise SQLite's own lock wait as well
        # as PostgreSQL's row lock.
        async with make_session_factory(engine, immediate=True).begin() as blocker:
            await project_repository(blocker, owner.id).update(
                project_id, name="First edit"
            )
            event.listen(engine.sync_engine, "before_cursor_execute", observe_write)
            try:
                rename = tasks.create_task(
                    client.patch(path, json={"name": "Second edit"})
                )
                await started.wait()
                assert not rename.done()
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", observe_write)
    assert rename.result().status_code == 200, rename.result().text
    assert (await client.get(path)).json()["name"] == "Second edit"


async def test_project_crud_and_pagination(
    client: AsyncClient,
    engine: AsyncEngine,
    account_factory: AccountFactory,
    increasing_created_at: Callable[[Column[datetime]], None],
) -> None:
    increasing_created_at(Project.__table__.c.created_at)
    user = await account_factory()
    await login(client, user.email)
    ids = [str(await create_project(client)) for _ in range(3)]
    first = await client.get("/api/projects", params={"limit": 2})
    second = await client.get("/api/projects", params={"limit": 2, "offset": 2})
    assert [item["id"] for item in first.json() + second.json()] == ids
    recent = await client.get(
        "/api/projects", params={"limit": 2, "newest_first": True}
    )
    assert [item["id"] for item in recent.json()] == ids[:0:-1]

    path = f"/api/projects/{ids[0]}"
    initial = (await client.get(path)).json()
    assert initial["writing_language"] == "zh-Hans"
    changed = await client.patch(
        path, json={"name": "New name", "writing_language": "en-US"}
    )
    assert changed.status_code == 200
    assert changed.json()["name"] == "New name"
    assert changed.json()["writing_language"] == "en-US"
    assert changed.json()["updated_at"] > initial["updated_at"]
    assert (
        await client.patch(path, json={"writing_language": "en_US"})
    ).status_code == 422
    assert (await client.patch(path, json={"name": None})).status_code == 422
    assert (await client.delete(path)).status_code == 204
    assert (await client.get(path)).status_code == 404
    assert (await client.patch(path, json={"name": "Deleted"})).status_code == 404
    assert [item["id"] for item in (await client.get("/api/projects")).json()] == ids[
        1:
    ]
    with unscoped("verify retained project tombstone"):
        async with make_session_factory(engine)() as session:
            row = await session.get(Project, UUID(ids[0]))
            assert row is not None and row.deleted_at is not None


async def test_project_name_control_characters(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    user = await account_factory()
    await login(client, user.email)
    for char in ("\x00", "\x0b", "\x1f"):
        rejected = await client.post(
            "/api/projects",
            json={"name": f"Sample{char}name", "writing_language": "en"},
        )
        assert rejected.status_code == 422
        assert rejected.json()["error"]["code"] == "validation_failed"
    accepted = await client.post(
        "/api/projects", json={"name": "Sample\tname\n\r", "writing_language": "en"}
    )
    assert accepted.status_code == 201
