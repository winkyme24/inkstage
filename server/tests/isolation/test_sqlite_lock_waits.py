import asyncio
import sqlite3
from collections import Counter
from time import perf_counter
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import event, update
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.ext.asyncio import AsyncEngine

from app.ai.types import ProviderCredential, TextRequest, TextResult
from app.core.errors import AppError
from app.db import session as database
from app.db.models import User
from app.db.session import SessionDependency, make_session_factory
from app.services.projects import project_repository
from tests.accounts.conftest import SAMPLE_PASSWORD, AccountFactory
from tests.isolation.test_adoption import item_path, make_node, proposal
from tests.isolation.test_assist import ADOPTIONS, BODY, PREFIX
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_bundles import IMPORT, empty_bundle
from tests.isolation.test_restore_records import Configured


async def test_forty_writers_share_one_sqlite_file(
    app: FastAPI,
    client: AsyncClient,
    configured: Configured,
    account_factory: AccountFactory,
) -> None:
    engine = app.state.session_factory.kw["bind"]
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite write contention")
    owner, project, _, _ = configured
    base = f"/api/projects/{project}"
    run_path = PREFIX.format(project_id=project)
    sign_in_users = [await account_factory() for _ in range(5)]
    errors: Counter[str] = Counter()

    def observe_error(context: ExceptionContext) -> None:
        name = getattr(context.original_exception, "sqlite_errorname", None)
        if name:
            errors[name] += 1

    async def post(
        path: str, body: dict, status: int, lookup: str
    ) -> tuple[Response, int, str]:
        return await client.post(path, json=body), status, lookup

    async def sign_in(email: str) -> Response:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as separate:
            response = await separate.post(
                "/api/auth/login", json={"email": email, "password": SAMPLE_PASSWORD}
            )
            if response.is_success:
                assert (await separate.get("/api/auth/me")).status_code == 200
            return response

    bundle = empty_bundle()
    bundle["ideas"] = [
        {"id": str(uuid4()), "text": f"Imported sample {i}"} for i in range(100)
    ]
    event.listen(engine.sync_engine, "handle_error", observe_error)
    try:
        started = perf_counter()
        async with asyncio.TaskGroup() as tasks:
            async with app.state.write_session_factory.begin() as blocker:
                previous = (await project_repository(blocker, owner).get(project)).name
                await project_repository(blocker, owner).update(
                    project, name="Held edit"
                )
                writes = []
                for n in range(5):
                    title = f"Sample {n}"
                    for path, body, status, lookup in (
                        (
                            "/api/projects",
                            {"name": title, "writing_language": "en"},
                            201,
                            "/api/projects",
                        ),
                        (f"{base}/ideas", {"text": title}, 201, f"{base}/ideas"),
                        (
                            f"{base}/entities",
                            {"kind": "character", "name": title},
                            201,
                            f"{base}/entities",
                        ),
                        (
                            f"{base}/outline/nodes",
                            {"title": title},
                            201,
                            f"{base}/outline/nodes",
                        ),
                        (f"{base}/scenes", {"title": title}, 201, f"{base}/scenes"),
                        (IMPORT, bundle, 201, "/api/projects"),
                    ):
                        writes.append(
                            tasks.create_task(post(path, body, status, lookup))
                        )
                    if n == 0:
                        writes.append(
                            tasks.create_task(post(run_path, BODY, 202, run_path))
                        )
                    else:
                        rules = f"{base}/rules"
                        writes.append(
                            tasks.create_task(post(rules, {"text": title}, 201, rules))
                        )
                logins = [
                    tasks.create_task(sign_in(user.email)) for user in sign_in_users
                ]
                # Read committed state while the write lock is still held.
                current = await client.get(base)
                assert current.status_code == 200 and current.json()["name"] == previous
        responses = [task.result()[0] for task in writes] + [
            task.result() for task in logins
        ]
        print(
            f"40 writers in {perf_counter() - started:.3f}s: "
            f"{dict(Counter(response.status_code for response in responses))}; "
            f"SQLite errors: {dict(errors)}"
        )
    finally:
        event.remove(engine.sync_engine, "handle_error", observe_error)

    seen: set[UUID] = set()
    for task in writes:
        response, expected, lookup = task.result()
        assert response.status_code == expected, response.text
        data = response.json()
        identifier = UUID(data.get("id", data.get("project_id")))
        assert identifier not in seen
        seen.add(identifier)
        if lookup == f"{base}/rules":
            listed = await client.get(lookup)
            assert data["id"] in {rule["id"] for rule in listed.json()}
        else:
            assert (await client.get(f"{lookup}/{identifier}")).status_code == 200
        if "project_id" in data and "counts" in data:
            ideas = await client.get(
                f"{lookup}/{identifier}/ideas", params={"limit": 100}
            )
            assert ideas.status_code == 200 and len(ideas.json()) == 100
    assert [task.result().status_code for task in logins] == [200] * 5


@pytest.mark.parametrize("external_writer", [False, True])
async def test_lock_wait_expires_with_localized_error_and_clean_retry(
    app: FastAPI,
    client: AsyncClient,
    configured: Configured,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    external_writer: bool,
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite write contention")
    owner, project, _, _ = configured
    assert (await client.patch("/api/me", json={"locale": "zh-CN"})).status_code == 200
    monkeypatch.setattr(database, "SQLITE_BUSY_MS", 80)
    factory = (
        make_session_factory(engine, immediate=True)
        if external_writer
        else app.state.write_session_factory
    )
    path = f"/api/projects/{project}/ideas"
    idea = {"text": "Retry sample"}
    async with factory.begin() as holder:
        await project_repository(holder, owner).update(project, name="Held edit")
        response = await client.post(path, json=idea)
        assert response.status_code == 503
        assert response.json() == {
            "error": {
                "code": "database_busy",
                "message": app.state.messages["zh-CN"]["database_busy"],
                "params": {},
            }
        }
        assert (await client.get(path)).json() == []
    saved = await client.post(path, json=idea)
    assert saved.status_code == 201
    assert [row["id"] for row in (await client.get(path)).json()] == [
        saved.json()["id"]
    ]


async def test_sqlite_rejects_a_route_writing_with_the_read_dependency(
    app: FastAPI, client: AsyncClient, configured: Configured, engine: AsyncEngine
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite read-only transaction")
    owner, _, _, _ = configured
    original = (await client.get("/api/auth/me")).json()["display_name"]

    @app.post("/api/test/read-session-write")
    async def invalid_write(session: SessionDependency) -> None:
        record = await session.get(User, owner)
        assert record is not None
        await session.execute(
            update(User).where(User.id == owner).values(display_name="Accidental write")
        )

    errors = []
    app_engine = app.state.session_factory.kw["bind"]

    def observe_error(context: ExceptionContext) -> None:
        errors.append(getattr(context.original_exception, "sqlite_errorcode", 0))

    event.listen(app_engine.sync_engine, "handle_error", observe_error)
    try:
        assert (await client.post("/api/test/read-session-write")).status_code == 500
    finally:
        event.remove(app_engine.sync_engine, "handle_error", observe_error)
    assert len(errors) == 1 and errors[0] & 0xFF == sqlite3.SQLITE_READONLY
    assert (await client.get("/api/auth/me")).json()["display_name"] == original


async def test_deferred_snapshot_cannot_upgrade_after_another_commit(
    configured: Configured, engine: AsyncEngine
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite snapshot upgrade")
    owner, project, _, _ = configured
    deferred = make_session_factory(engine)
    errors = []

    def observe_error(context: ExceptionContext) -> None:
        errors.append(getattr(context.original_exception, "sqlite_errorcode", 0))

    event.listen(engine.sync_engine, "handle_error", observe_error)
    try:
        async with deferred() as reader:
            repository = project_repository(reader, owner)
            await repository.get(project)
            async with make_session_factory(engine, immediate=True).begin() as writer:
                await project_repository(writer, owner).update(project, name="Winner")
            with pytest.raises(AppError, match="database_busy"):
                await repository.update(project, name="Stale edit")
        assert errors == [sqlite3.SQLITE_BUSY_SNAPSHOT]
    finally:
        event.remove(engine.sync_engine, "handle_error", observe_error)


async def test_metering_waits_for_write_lock_without_repeating_provider(
    app: FastAPI,
    client: AsyncClient,
    configured: Configured,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite metering lock wait")
    owner, project, provider, _ = configured
    original = provider.generate_text
    provider.release.clear()
    calls = 0

    async def count_call(
        request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        nonlocal calls
        calls += 1
        return await original(request, credential)

    monkeypatch.setattr(provider, "generate_text", count_call)
    waiting = asyncio.Event()
    writer_engine = app.state.write_session_factory.kw["bind"]

    def observe_begin(*args: object) -> None:
        if args[2] == "BEGIN IMMEDIATE":
            waiting.set()

    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        pending = tasks.create_task(
            client.post(
                "/api/playground/generate",
                json={
                    "tier": "fast",
                    "prompt": "Invented test prompt",
                    "max_tokens": 32,
                },
            )
        )
        await provider.started.wait()
        async with make_session_factory(engine, immediate=True).begin() as holder:
            await project_repository(holder, owner).update(project, name="Held edit")
            event.listen(
                writer_engine.sync_engine, "before_cursor_execute", observe_begin
            )
            try:
                provider.release.set()
                await waiting.wait()
                assert not pending.done()
            finally:
                event.remove(
                    writer_engine.sync_engine, "before_cursor_execute", observe_begin
                )
    assert pending.result().status_code == 200
    assert calls == 1
    action_id = pending.result().json()["action_id"]
    report = await client.get(f"/api/me/usage/actions/{action_id}")
    assert report.json()["call_count"] == 1


async def test_adoption_preview_reads_while_a_writer_holds_the_project(
    client: AsyncClient, configured: Configured, engine: AsyncEngine
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite WAL preview")
    owner, project, _, _ = configured
    anchor = await make_node(client, project, "Sample anchor")
    run_path, items = await proposal(client, configured, {"node_id": anchor})
    adopted = await client.post(
        item_path(run_path, items[1]),
        json={"nodes": [{"title": "Sample adopted node"}]},
    )
    assert adopted.status_code == 201
    identifier = adopted.json()["adoption"]["id"]
    path = f"{ADOPTIONS.format(project_id=project)}/{identifier}"
    async with make_session_factory(engine, immediate=True).begin() as writer:
        await project_repository(writer, owner).update(project, name="Held edit")
        response = await client.get(path)
        assert response.status_code == 200
        assert response.json()["preview"] is not None
