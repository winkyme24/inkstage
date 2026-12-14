import ast
import asyncio
import json
import sqlite3
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter, sleep
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import event, update
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.ext.asyncio import AsyncEngine

from app.ai.types import ProviderCredential, TextDelta, TextRequest, TextResult
from app.core.config import SERVER_DIR
from app.core.errors import AppError
from app.db import session as database
from app.db.models import User
from app.db.session import SessionDependency, make_session_factory, write_session
from app.services.projects import project_repository
from tests.accounts.conftest import AccountFactory
from tests.async_wait import active_timeout
from tests.isolation.test_adoption import item_path, make_node, proposal
from tests.isolation.test_assist import ADOPTIONS, BODY, PREFIX, enqueue, terminal
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_bundles import IMPORT, empty_bundle
from tests.isolation.test_restore_records import Configured


def session_factory_calls(source: str) -> list[int]:
    forbidden = {
        "make_session_factory",
        "make_write_session_factory",
        "make_engine",
        "async_sessionmaker",
        "sessionmaker",
        "AsyncSession",
        "Session",
        "create_async_engine",
        "create_engine",
    }
    tree = ast.parse(source)
    aliases = {
        imported.asname or imported.name: imported.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for imported in node.names
    }
    calls = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "kw":
            # Access to a factory's configuration can expose its unguarded bind.
            calls.append(node.lineno)
        if not isinstance(node, ast.Call):
            continue
        target = node.func
        if (
            isinstance(target, ast.Name)
            and aliases.get(target.id, target.id) in forbidden
        ) or (isinstance(target, ast.Attribute) and target.attr in forbidden):
            calls.append(node.lineno)
    return sorted(set(calls))


def test_routes_and_services_use_the_app_session_factories() -> None:
    root = SERVER_DIR / "app"
    offenders = [
        f"{path.relative_to(root).as_posix()}:{line}"
        for package in ("api", "services")
        for path in (root / package).rglob("*.py")
        for line in session_factory_calls(path.read_text(encoding="utf-8"))
    ]
    assert not offenders


def test_session_factory_guard_finds_aliased_and_qualified_calls() -> None:
    assert session_factory_calls(
        "from app.db.session import make_session_factory as build\n"
        "from sqlalchemy.ext import asyncio as db\n"
        "factory = build(engine)\n"
        "other = db.async_sessionmaker(engine)\n"
        "settings = request.app.state.session_factory.kw\n"
        "engine = settings['bind']\n"
    ) == [3, 4, 5]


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
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as separate:
            response = await separate.post(
                "/api/local/test-session", json={"email": email}
            )
            if response.is_success:
                assert (await separate.get("/api/current-user")).status_code == 200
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
    assert (
        await client.put("/api/local/settings/locale", json={"locale": "zh-CN"})
    ).status_code == 204
    monkeypatch.setattr(database, "SQLITE_BUSY_MS", 80)
    monkeypatch.setattr(database, "SQLITE_REQUEST_SECONDS", 0.25)
    factory = (
        make_session_factory(engine, immediate=True)
        if external_writer
        else app.state.write_session_factory
    )
    path = f"/api/projects/{project}/ideas"
    idea = {"text": "Retry sample"}
    async with factory.begin() as holder:
        await project_repository(holder, owner).update(project, name="Held edit")
        response = await asyncio.create_task(client.post(path, json=idea))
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


async def test_queue_time_does_not_spend_the_sqlite_lock_budget(
    app: FastAPI,
    client: AsyncClient,
    configured: Configured,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if app.state.session_factory.kw["bind"].dialect.name != "sqlite":
        pytest.skip("SQLite write queue")
    owner, project, _, _ = configured
    monkeypatch.setattr(database, "SQLITE_BUSY_MS", 80)
    monkeypatch.setattr(database, "SQLITE_REQUEST_SECONDS", 2)
    async with asyncio.TaskGroup() as tasks:
        async with app.state.write_session_factory.begin() as writer:
            await project_repository(writer, owner).update(project, name="Queued edit")
            request = tasks.create_task(
                client.post(
                    f"/api/projects/{project}/ideas", json={"text": "Queued sample"}
                )
            )
            await asyncio.sleep(0.25)
            assert not request.done()
    assert request.result().status_code == 201


async def test_uncontended_writer_survives_a_pause_during_begin(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite write wait")
    writer = database.make_write_session_factory(engine)
    async with writer.begin():
        pass
    monkeypatch.setattr(database, "SQLITE_BUSY_MS", 250)
    pauses: list[float] = []
    driver_errors: list[str] = []

    def pause(_connection, _cursor, statement, *_args) -> None:
        if statement == "BEGIN IMMEDIATE":
            started = perf_counter()
            sleep(0.55)
            pauses.append(perf_counter() - started)

    def observe_error(context: ExceptionContext) -> None:
        driver_errors.append(type(context.original_exception).__name__)

    event.listen(engine.sync_engine, "before_cursor_execute", pause)
    event.listen(engine.sync_engine, "handle_error", observe_error)
    try:
        async with writer.begin():
            pass
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", pause)
        event.remove(engine.sync_engine, "handle_error", observe_error)
    assert len(pauses) == 1 and pauses[0] > 0.25
    assert driver_errors == []


async def test_queued_writer_survives_an_event_loop_pause(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite write queue")
    writer = database.make_write_session_factory(engine)
    monkeypatch.setattr(database, "SQLITE_REQUEST_SECONDS", 0.25)
    waiting = asyncio.Event()

    async def write() -> None:
        waiting.set()
        async with writer.begin():
            pass

    async with asyncio.TaskGroup() as tasks:
        async with writer.begin():
            queued = tasks.create_task(write())
            await waiting.wait()
            asyncio.get_running_loop().call_soon(sleep, 0.55)
            await asyncio.sleep(0)
            assert not queued.done()


async def test_route_cannot_write_with_the_read_dependency(
    app: FastAPI, client: AsyncClient, configured: Configured, engine: AsyncEngine
) -> None:
    owner, _, _, _ = configured
    original = (await client.get("/api/current-user")).json()["display_name"]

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
        error = context.original_exception
        errors.append(
            getattr(error, "sqlite_errorcode", 0) & 0xFF
            if engine.dialect.name == "sqlite"
            else getattr(error, "sqlstate", None)
        )

    event.listen(app_engine.sync_engine, "handle_error", observe_error)
    try:
        assert (await client.post("/api/test/read-session-write")).status_code == 500
    finally:
        event.remove(app_engine.sync_engine, "handle_error", observe_error)
    assert errors == [
        sqlite3.SQLITE_READONLY if engine.dialect.name == "sqlite" else "25006"
    ]
    assert (await client.get("/api/current-user")).json()["display_name"] == original


async def test_nested_request_and_factory_writes_fail_without_waiting(
    app: FastAPI,
    client: AsyncClient,
) -> None:
    request = Request({"type": "http", "app": app})
    writer = app.state.write_session_factory
    async with active_timeout(2), write_session(request):
        with pytest.raises(RuntimeError, match="already open in this request"):
            async with write_session(request):
                pytest.fail("nested request write opened")
        with pytest.raises(RuntimeError, match="already open in this task"):
            async with writer.begin():
                pytest.fail("nested factory write opened")
    async with write_session(request):
        pass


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


@pytest.mark.parametrize("stream", [False, True])
async def test_metering_waits_for_write_lock_without_repeating_provider(
    app: FastAPI,
    client: AsyncClient,
    configured: Configured,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    stream: bool,
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite metering lock wait")
    owner, project, provider, _ = configured
    monkeypatch.setattr(database, "SQLITE_BUSY_MS", 80)
    original = provider.generate_text
    provider.release.clear()
    calls = 0

    async def count_call(
        request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        nonlocal calls
        calls += 1
        return await original(request, credential)

    async def stream_call(
        request: TextRequest, credential: ProviderCredential
    ) -> AsyncIterator[TextDelta | TextResult]:
        result = await count_call(request, credential)
        yield TextDelta(text=result.text)
        yield result

    monkeypatch.setattr(provider, "generate_text", count_call)
    monkeypatch.setattr(provider, "stream_text", stream_call)
    waiting = asyncio.Event()
    writer_engine = app.state.write_session_factory.kw["bind"]

    def observe_begin(*args: object) -> None:
        if args[2] == "BEGIN IMMEDIATE":
            waiting.set()

    async with active_timeout(10), asyncio.TaskGroup() as tasks:
        pending = tasks.create_task(
            client.post(
                "/api/playground/generate",
                json={
                    "tier": "fast",
                    "prompt": "Invented test prompt",
                    "max_tokens": 32,
                    "stream": stream,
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
                await asyncio.sleep(0.25)
                assert not pending.done()
            finally:
                event.remove(
                    writer_engine.sync_engine, "before_cursor_execute", observe_begin
                )
    assert pending.result().status_code == 200
    assert calls == 1
    if stream:
        events = pending.result().text.strip().split("\n\n")
        assert [event.splitlines()[0] for event in events] == [
            "event: delta",
            "event: done",
        ]
        action_id = json.loads(events[-1].splitlines()[1].removeprefix("data: "))[
            "action_id"
        ]
    else:
        action_id = pending.result().json()["action_id"]
    report = await client.get(f"/api/me/usage/actions/{action_id}")
    assert report.json()["call_count"] == 1


async def test_paid_run_is_saved_during_orderly_shutdown(
    app: FastAPI,
    client: AsyncClient,
    configured: Configured,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite completion writes")
    owner, project, provider, ai = configured
    provider.release.clear()
    monkeypatch.setattr(database, "SQLITE_BUSY_MS", 80)
    waiting = asyncio.Event()
    deadlines: list[float | None] = []
    begin = ai.meter.write._begin

    @asynccontextmanager
    async def observe_deadline(budget: database._SQLiteWaitBudget):
        deadlines.append(budget.deadline)
        async with begin(budget) as session:
            yield session

    monkeypatch.setattr(ai.meter.write, "_begin", observe_deadline)
    calls = 0
    original = provider.generate_text

    async def count_call(
        request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        nonlocal calls
        calls += 1
        return await original(request, credential)

    monkeypatch.setattr(provider, "generate_text", count_call)
    writer_engine = app.state.write_session_factory.kw["bind"]

    def observe_begin(*args: object) -> None:
        if args[2] == "BEGIN IMMEDIATE":
            waiting.set()

    run = await enqueue(client, project)
    path = f"{PREFIX.format(project_id=project)}/{run['id']}"
    async with active_timeout(10), asyncio.TaskGroup() as tasks:
        await provider.started.wait()
        async with make_session_factory(engine, immediate=True).begin() as holder:
            await project_repository(holder, owner).update(project, name="Held edit")
            event.listen(
                writer_engine.sync_engine, "before_cursor_execute", observe_begin
            )
            try:
                provider.release.set()
                await waiting.wait()
                shutdown = tasks.create_task(app.state.runner.shutdown())
                await asyncio.sleep(0.3)
                assert not shutdown.done()
                while_waiting = (await client.get(path)).json()
                assert while_waiting["status"] == "running"
                assert while_waiting["unknown_cost_calls"] == 0
                assert while_waiting["unsettled_calls"] == 1
            finally:
                event.remove(
                    writer_engine.sync_engine, "before_cursor_execute", observe_begin
                )
    result = await terminal(client, path)
    assert result["status"] == "succeeded", result
    assert result["items"][0]["content"]["text"] == "Invented assist answer"
    assert result["known_cost_usd"] == "0.000000002"
    assert result["unknown_cost_calls"] == 0
    assert result["unsettled_calls"] == 0
    assert calls == 1
    assert deadlines.count(None) > 1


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
