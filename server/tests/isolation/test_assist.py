import asyncio
import gc
import inspect
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, MockTransport, Request, Response
from sqlalchemy import event, insert, select
from sqlalchemy import text as sql_text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import QueuePool

from app.ai.catalogue import Candidate, Catalogue
from app.ai.errors import OutcomeUnknown
from app.ai.metering import actions, calls
from app.ai.providers.fake import FakeAdapter
from app.ai.router import AiRouter
from app.ai.types import ProviderCredential, TextRequest, TextResult, Usage
from app.core.errors import AppError
from app.core.permissions import Role
from app.db.base import utc_now
from app.db.models import AssistAdoption, AssistItem, AssistRun, OutlineNode
from app.services.assist.context import Anchor
from app.services.assist.runs import (
    AssistService,
    RunCreate,
    create_run,
    interrupt_stale_runs,
    project_runs,
    run_items,
)
from app.services.assist.tools import TOOLS
from app.services.credentials import CredentialRepository
from app.services.projects import project_writer
from app.services.scene_context_data import SCENE_RUN_TOOLS
from tests.accounts.conftest import AccountFactory
from tests.test_identities import login

PREFIX = "/api/projects/{project_id}/assist/runs"
ADOPTIONS = "/api/projects/{project_id}/assist/adoptions"
ASSIST_REGISTRY = {AssistRun, AssistItem, AssistAdoption}
ASSIST_ROUTES = {
    ("GET", "/api/assist/tools"),
    ("POST", PREFIX),
    ("POST", PREFIX + "/screenplay-preview"),
    ("GET", PREFIX),
    ("GET", PREFIX + "/{run_id}"),
    ("DELETE", PREFIX + "/{run_id}"),
    ("POST", PREFIX + "/{run_id}/cancel"),
    ("PATCH", PREFIX + "/{run_id}/items/{item_id}"),
    ("POST", PREFIX + "/{run_id}/items/{item_id}/adopt"),
    ("GET", ADOPTIONS),
    ("GET", ADOPTIONS + "/{adoption_id}"),
    ("POST", ADOPTIONS + "/{adoption_id}/undo"),
}
ANSWER = {"kind": "answer", "content": {"text": "Invented assist answer"}}
BODY = {"tool": "free_question", "input": {"question": "Invented assist question"}}
USAGE = Usage(token_in=1, token_out=1)


class Script(FakeAdapter):
    supports_json_schema = True

    def __init__(self, app: FastAPI) -> None:
        self.response = json.dumps({"items": [ANSWER]})
        self.check_pool = False
        self.app = app
        self.request: TextRequest | None = None
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.failure: Exception | None = None
        self.truncated = False

    async def generate_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        engine = self.app.state.session_factory.kw["bind"]
        if (
            self.check_pool
            and not self.started.is_set()
            and isinstance(engine.pool, QueuePool)
        ):
            assert engine.pool.checkedout() == 0
        self.request = request
        self.started.set()
        await self.release.wait()
        if self.failure:
            raise self.failure
        unstructured = request.model_copy(update={"json_schema": None})
        result = await FakeAdapter(self.response, USAGE).generate_text(
            unstructured, credential
        )
        return (
            result.model_copy(update={"stop_reason": "max_tokens"})
            if self.truncated
            else result
        )


async def project(client: AsyncClient) -> UUID:
    response = await client.post(
        "/api/projects", json={"name": "Sample project", "writing_language": "zh-Hans"}
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


@pytest.fixture
async def configured(
    app: FastAPI, client: AsyncClient, account_factory: AccountFactory
) -> tuple[UUID, UUID, Script, AiRouter]:
    author = await account_factory()
    await login(client, author.email)
    project_id = await project(client)
    reply = await client.post(
        "/api/me/credentials",
        json={
            "provider": "anthropic",
            "label": "Sample",
            "key": "invented-key",
            "tier_models": {"text.strong": "sample", "text.fast": "sample"},
        },
    )
    assert reply.status_code == 201, reply.text
    ai: AiRouter = app.state.ai
    fake = Script(app)
    ai.adapters = {"anthropic": fake}
    ai.meter.prices = {
        "anthropic": {"sample": {"token_in": "0.001", "token_out": "0.001"}}
    }
    return author.id, project_id, fake, ai


async def enqueue(client: AsyncClient, project_id: UUID, **values: object) -> dict:
    reply = await client.post(
        PREFIX.format(project_id=project_id), json={**BODY, **values}
    )
    assert reply.status_code == 202, reply.text
    run = reply.json()
    assert run["status"] == "queued"
    return run


@dataclass
class _PollBudget:
    sleep_lag: float = 0.0

    async def expire(self, cancellation: asyncio.Timeout, seconds: float) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        while (remaining := deadline - loop.time()) > 0:
            started = loop.time()
            interval = min(remaining, 0.1)
            await asyncio.sleep(interval)
            lag = max(0.0, loop.time() - started - interval)
            self.sleep_lag += lag
            deadline += lag
        # Only arm cancellation after a heartbeat can account for any loop pause.
        cancellation.reschedule(loop.time())


@asynccontextmanager
async def run_poll_deadline(seconds: float = 60) -> AsyncIterator[None]:
    budget = _PollBudget()
    try:
        async with asyncio.timeout(None) as timeout:
            timer = asyncio.create_task(budget.expire(timeout, seconds))
            try:
                yield
            finally:
                timer.cancel()
                await asyncio.gather(timer, return_exceptions=True)
    except TimeoutError as exc:
        exc.add_note(f"Excluded event loop sleep lag: {budget.sleep_lag:.3f}s")
        raise
    finally:
        if budget.sleep_lag >= 0.1:
            logging.getLogger(__name__).warning(
                "Run poll excluded %.3fs of event loop sleep lag", budget.sleep_lag
            )


async def terminal(client: AsyncClient, path: str, *, seconds: float = 60) -> dict:
    loop = asyncio.get_running_loop()
    last_reply_at = loop.time()
    polls = 0
    last_status = None
    try:
        async with run_poll_deadline(seconds):
            while True:
                reply = await client.get(path)
                assert reply.status_code == 200, reply.text
                data = reply.json()
                last_reply_at = loop.time()
                polls += 1
                last_status = data["status"]
                if last_status not in {"queued", "running"}:
                    return data
                await asyncio.sleep(0.01)
    except TimeoutError as exc:
        exc.add_note(
            f"Completed polls: {polls}, last state: {last_status}, "
            f"seconds since last response: {loop.time() - last_reply_at:.3f}"
        )
        exc.add_note(await run_timeout_details(client, path))
        raise


async def test_poll_budget_excludes_sleep_lag(caplog: pytest.LogCaptureFixture) -> None:
    replied = False

    async def respond(request: Request) -> Response:
        nonlocal replied
        if not replied:
            await asyncio.sleep(0)
            # Simulate the runner suspending the whole event loop.
            time.sleep(0.35)  # noqa: ASYNC251
            replied = True
            return Response(200, json={"status": "running"})
        return Response(200, json={"status": "succeeded"})

    async with AsyncClient(transport=MockTransport(respond)) as client:
        result = await terminal(client, "http://test/run", seconds=0.2)
    assert result["status"] == "succeeded"
    assert "event loop sleep lag" in caplog.text


async def test_poll_budget_times_out_while_waiting_for_a_reply() -> None:
    async with asyncio.timeout(2):
        with pytest.raises(TimeoutError, match="Excluded event loop sleep lag"):
            async with run_poll_deadline(0.05):
                await asyncio.Event().wait()


def task_frames(task: asyncio.Task) -> list[str]:
    frames = task.get_stack()
    current = task.get_coro()
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if inspect.iscoroutine(current):
            frame, current = current.cr_frame, current.cr_await
        elif inspect.isasyncgen(current):
            frame, current = current.ag_frame, current.ag_await
        elif inspect.isgenerator(current):
            frame, current = current.gi_frame, current.gi_yieldfrom
        elif type(current).__name__ in {
            "async_generator_asend",
            "async_generator_athrow",
        }:
            # CPython's iterator wrappers expose the generator through GC only.
            current = next(filter(inspect.isasyncgen, gc.get_referents(current)), None)
            continue
        else:
            break
        if frame is not None and frame not in frames:
            frames.append(frame)
    return [
        f"{Path(frame.f_code.co_filename).name}:{frame.f_lineno}" for frame in frames
    ]


async def test_timeout_frames_include_the_suspended_stream():
    entered = asyncio.Event()
    release = asyncio.Event()

    async def stream():
        entered.set()
        await release.wait()
        yield None

    async def consume():
        async for _ in stream():
            pass

    task = asyncio.create_task(consume())
    try:
        await entered.wait()
        assert (
            sum(frame.startswith("test_assist.py:") for frame in task_frames(task)) == 2
        )
    finally:
        release.set()
        await task


async def run_timeout_details(client: AsyncClient, path: str) -> str:
    app = client._transport.app
    run_id = UUID(path.rsplit("/", 1)[-1])
    task = app.state.runner._tasks.get(run_id)
    stack = task_frames(task) if task is not None else []
    metering = [
        task_frames(other)
        for other in asyncio.all_tasks()
        if getattr(other.get_coro(), "__qualname__", None) == "Metering.record"
    ]
    engine = app.state.session_factory.kw["bind"]
    task_state = "absent" if task is None else f"active, cancelling={task.cancelling()}"
    details = (
        f"Run {run_id} task {task_state}, stack: {stack}\n"
        f"Metering task stacks: {metering}\n"
        f"Connection pool: {engine.pool.status()}"
    )
    if engine.dialect.name != "postgresql":
        return details
    try:
        async with asyncio.timeout(3), engine.connect() as connection:
            rows = await connection.execute(
                sql_text(
                    """SELECT activity.pid, activity.state, activity.wait_event_type,
                              activity.wait_event, locks.mode, locks.granted,
                              locks.relation::regclass::text AS relation,
                              pg_blocking_pids(activity.pid) AS blockers,
                              clock_timestamp() - activity.state_change AS state_age,
                              clock_timestamp() - activity.xact_start AS transaction_age
                       FROM pg_stat_activity AS activity
                       LEFT JOIN pg_locks AS locks ON locks.pid = activity.pid
                       WHERE activity.datname = current_database()
                         AND activity.pid <> pg_backend_pid()
                         AND (activity.state = 'active' OR
                              activity.state LIKE 'idle in transaction%')
                       ORDER BY activity.pid, locks.granted, locks.mode"""
                )
            )
            states = rows.all()
        latest = app.state.runner._tasks.get(run_id)
        after_snapshot = task_frames(latest) if latest is not None else []
        return (
            f"{details}\nPostgreSQL active or idle in transaction: {states}\n"
            f"Run stack after PostgreSQL snapshot: {after_snapshot}"
        )
    except (TimeoutError, SQLAlchemyError) as exc:
        return (
            f"{details}\nPostgreSQL lock diagnostics unavailable: {type(exc).__name__}"
        )


async def test_finish_waits_for_project_before_locking_run(app, configured):
    owner, project_id, _, ai = configured
    engine = app.state.write_session_factory.kw["bind"]
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL row locking")
    async with ai.meter.write.begin() as session:
        run = await create_run(
            session, owner, project_id, RunCreate.model_validate(BODY)
        )
        run_id = run.id

    finishing = asyncio.Event()

    def observe(_conn, _cursor, statement, _params, _context, _executemany):
        if "FOR UPDATE" in statement and "FROM projects" in statement:
            finishing.set()

    service = AssistService(ai, app.state.runner)
    async with asyncio.TaskGroup() as tasks:
        async with project_writer(ai.meter.write, owner, project_id) as (session, _):
            event.listen(engine.sync_engine, "before_cursor_execute", observe)
            try:
                task = tasks.create_task(
                    service.finish(owner, project_id, run_id, "failed")
                )
                async with asyncio.timeout(10):
                    await finishing.wait()
                assert not task.done()
                # The held project transaction can still lock its run immediately.
                async with asyncio.timeout(3):
                    locked = await project_runs(session, owner, project_id).get(
                        run_id, for_update=True
                    )
                assert locked.status == "queued"
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", observe)

    async with ai.meter.read() as session:
        finished = await project_runs(session, owner, project_id).get(run_id)
        assert finished.status == "failed"


async def test_assist_rejects_surrogate_in_free_input_key(
    client: AsyncClient, configured: tuple[UUID, UUID, Script, AiRouter]
) -> None:
    _, project_id, _, _ = configured
    response = await client.post(
        PREFIX.format(project_id=project_id),
        content=json.dumps({**BODY, "input": {"invented\ud800key": "Sample"}}),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_failed"
    assert "invented" not in response.text


def option(title: str) -> dict:
    return {
        "kind": "option",
        "content": {
            "title": title,
            "flavour": "surprise" if title == "Third" else "expected",
            "nodes": [
                {
                    "title": "Sample proposal",
                    "body": None,
                    "purpose": None,
                    "state": "rough",
                    "entity_names": ["Sample Alias", "Unmatched"],
                }
            ],
            "holds_because": "Established cause",
            "draws_on": [],
            "does": ["Creates a choice"],
            "sets_up": [],
            "costs": "A missed opportunity",
            "conflicts_with": [],
        },
    }


@pytest.mark.parametrize("want_options", [False, True])
async def test_free_question_and_erasure(
    configured: tuple[UUID, UUID, Script, AiRouter],
    client: AsyncClient,
    caplog: pytest.LogCaptureFixture,
    engine: AsyncEngine,
    want_options: bool,
) -> None:
    _, project_id, fake, ai = configured
    caplog.set_level("DEBUG")
    outline = f"/api/projects/{project_id}/outline/nodes"
    nodes = []
    for index in range(2):
        reply = await client.post(
            outline, json={"title": f"Invented outline marker {index}"}
        )
        assert reply.status_code == 201
        nodes.append(reply.json())
    fake.supports_json_schema = want_options
    if want_options:
        ai.catalogue = ai.catalogue.model_copy(
            update={"output_limits": {"anthropic": {"sample": 32_000}}}
        )
        fake.response = (
            "Here is the JSON:\n```json\n"
            + json.dumps(
                {"items": [ANSWER, option("First"), option("Second"), option("Third")]}
            )
            + "\n```"
        )
        reply = await client.post(
            f"/api/projects/{project_id}/entities",
            json={
                "kind": "character",
                "name": "Sample name",
                "aliases": ["Sample Alias"],
            },
        )
        assert reply.status_code == 201
        card_id = reply.json()["id"]
    run = await enqueue(
        client,
        project_id,
        input={**BODY["input"], "want_options": want_options},
        anchor={"node_id": nodes[0]["id"]} if want_options else {},
    )
    path = f"{PREFIX.format(project_id=project_id)}/{run['id']}"
    data = await terminal(client, path)
    assert data["status"] == "succeeded" and not data["partial"], data
    assert data["items"][0]["content"] == ANSWER["content"]
    assert data["cost_usd"] == data["known_cost_usd"] == "0.000000002"
    assert data["unknown_cost_calls"] == 0
    assert data["manifest"]["nodes"] == {node["id"]: 1 for node in nodes}
    versions = {"_frame": "3", "free_question": "2"}
    if want_options:
        versions["_options"] = "1"
    assert data["manifest"]["prompts"] == versions
    assert data["manifest"]["steps"][0]["model"] == "sample"
    assert fake.request is not None
    assert (fake.request.json_schema is not None) is want_options
    system = fake.request.system_block()
    assert system is not None and system.cache
    assert fake.request.max_tokens == (12000 if want_options else 8192)
    assert [message.cache for message in fake.request.messages] == [
        False,
        True,
        True,
        True,
        False,
        False,
    ]
    assert "zh-Hans" in fake.request.messages[0].content
    if want_options:
        assert [item["content"]["title"] for item in data["items"][1:]] == [
            "First",
            "Second",
            "Third",
        ]
        node = data["items"][1]["content"]["nodes"][0]
        assert node["entity_ids"] == [card_id] and node["entity_names"] == ["Unmatched"]
    else:
        assert len(data["items"]) == 1
        assert data["manifest"]["surroundings"] == []

    item_id = data["items"][0]["id"]
    item_path = f"{path}/items/{item_id}"
    assert (await client.patch(item_path, json={"state": "fixed"})).status_code == 422
    assert (await client.patch(item_path, json={"note": "x" * 501})).status_code == 422
    patch = await client.patch(
        item_path, json={"state": "dismissed", "note": "Invented note"}
    )
    assert patch.status_code == 200 and patch.json()["state"] == "dismissed"

    async with engine.begin() as session:
        await session.execute(
            OutlineNode.__table__.update()
            .where(OutlineNode.__table__.c.id == UUID(nodes[0]["id"]))
            .values(origin_item_id=UUID(item_id))
        )
    assert (await client.delete(path)).status_code == 204
    assert (await client.get(path)).status_code == 404
    assert (await client.get(PREFIX.format(project_id=project_id))).json() == []
    action = (await client.get(f"/api/me/usage/actions/{data['action_id']}")).json()
    assert action["cost_usd"] == "0.000000002"

    async with engine.connect() as session:
        run_table, item_table = AssistRun.__table__, AssistItem.__table__
        stored = (
            await session.execute(
                select(run_table).where(run_table.c.id == UUID(run["id"]))
            )
        ).one()
        assert (
            stored.erased_at and stored.anchor == stored.input == stored.manifest == {}
        )
        items = (
            await session.execute(
                select(item_table).where(item_table.c.run_id == stored.id)
            )
        ).all()
        assert all(item.content == {} and item.note is None for item in items)
        node_table = OutlineNode.__table__
        assert await session.scalar(
            select(node_table.c.origin_item_id).where(
                node_table.c.id == UUID(nodes[0]["id"])
            )
        ) == UUID(item_id)
    for text in (
        "Invented outline marker",
        "Invented assist question",
        "Invented assist answer",
        "Invented note",
    ):
        assert text not in caplog.text


@pytest.mark.parametrize(
    ("output", "status", "partial", "code"),
    [
        (
            {"items": [ANSWER, {"kind": "answer", "content": {"text": ""}}]},
            "succeeded",
            True,
            None,
        ),
        (
            {"items": [{"kind": "answer", "content": {"text": ""}}]},
            "failed",
            False,
            "assist.unparseable_output",
        ),
        (None, "failed", False, "ai.outcome_unknown"),
    ],
)
async def test_background_output_status(
    configured: tuple[UUID, UUID, Script, AiRouter],
    client: AsyncClient,
    output: dict | None,
    status: str,
    partial: bool,
    code: str | None,
) -> None:
    _, project_id, fake, _ = configured
    if output is None:
        fake.failure = OutcomeUnknown()
    else:
        fake.response = json.dumps(output)
    run = await enqueue(client, project_id)
    data = await terminal(client, f"{PREFIX.format(project_id=project_id)}/{run['id']}")
    assert (data["status"], data["partial"], data["error_code"]) == (
        status,
        partial,
        code,
    )
    assert len(data["manifest"]["steps"]) == 1


async def test_cancel_and_limit_between_projects(
    configured: tuple[UUID, UUID, Script, AiRouter], client: AsyncClient
) -> None:
    owner, first, fake, ai = configured
    second = await project(client)
    fake.check_pool = True
    fake.release.clear()
    first_run = await enqueue(client, first)
    await asyncio.wait_for(fake.started.wait(), timeout=10)
    path = f"{PREFIX.format(project_id=first)}/{first_run['id']}"
    running = (await client.get(path)).json()
    assert (running["status"], running["step"]) == ("running", "generate")
    [entry] = (await client.get(PREFIX.format(project_id=first))).json()
    for report in (running, entry):
        assert report["known_cost_usd"] == "0"
        assert (report["unknown_cost_calls"], report["unsettled_calls"]) == (0, 1)
    second_run = await enqueue(client, second)
    limited = await client.post(PREFIX.format(project_id=second), json=BODY)
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "assist.too_many_runs"

    cancelled = await client.post(path + "/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    settled = (await client.get(path)).json()
    assert (settled["unknown_cost_calls"], settled["unsettled_calls"]) == (1, 0)
    async with ai.meter.read() as session:
        action_id = UUID(first_run["action_id"])
        assert (await actions(session, owner).get(action_id)).status == "interrupted"
        attempt = await calls(session, owner).list(limit=None)
        in_flight = [row for row in attempt if row.action_id == action_id]
        assert len(in_flight) == 1 and in_flight[0].status == "aborted"
    assert (
        await client.delete(f"{PREFIX.format(project_id=second)}/{second_run['id']}")
    ).status_code == 204


async def test_open_action_cancellation(
    configured: tuple[UUID, UUID, Script, AiRouter],
) -> None:
    owner, _, _, ai = configured
    entered: asyncio.Future[UUID] = asyncio.get_running_loop().create_future()

    async def work() -> None:
        async with ai.meter.open_action(owner, "playground") as action:
            entered.set_result(action.id)
            await asyncio.Future()

    task = asyncio.create_task(work())
    action_id = await entered
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with ai.meter.read() as session:
        assert (await actions(session, owner).get(action_id)).status == "interrupted"


async def test_restart_interrupts_queued_and_running(
    configured: tuple[UUID, UUID, Script, AiRouter],
) -> None:
    owner, project_id, _, ai = configured
    async with ai.meter.write.begin() as session:
        repo = project_runs(session, owner, project_id)
        identifiers = []
        for status in ("queued", "running"):
            action = await actions(session, owner).create(
                project_id=project_id, type="assist.free_question", status="running"
            )
            row = await repo.create(
                project_id=project_id,
                tool="free_question",
                status=status,
                anchor={},
                input={},
                options={},
                manifest={},
                action_id=action.id,
            )
            identifiers.append(row.id)
    async with ai.meter.write.begin() as session:
        await interrupt_stale_runs(session)
        repo = project_runs(session, owner, project_id)
        for identifier in identifiers:
            run = await repo.get(identifier)
            assert run.status == "interrupted" and run.finished_at is not None
            assert (
                await actions(session, owner).get(run.action_id)
            ).status == "interrupted"


@pytest.mark.parametrize("role", [Role.USER, Role.ADMIN])
async def test_assist_route_isolation(
    configured: tuple[UUID, UUID, Script, AiRouter],
    client: AsyncClient,
    account_factory: AccountFactory,
    role: Role,
) -> None:
    _, first, _, _ = configured
    run = await enqueue(client, first)
    own = PREFIX.format(project_id=first)
    owner_run = await terminal(client, f"{own}/{run['id']}")
    item = owner_run["items"][0]["id"]
    other = await account_factory(role)
    client.cookies.clear()
    await login(client, other.email)
    other_project = await project(client)
    other_path = PREFIX.format(project_id=other_project)
    assert (await client.get(other_path)).json() == []
    assert (await client.get(own)).status_code == 404
    assert (await client.post(own, json=BODY)).status_code == 404
    for base in (own, other_path):
        path = f"{base}/{run['id']}"
        for method, url, payload in (
            ("GET", path, None),
            ("POST", path + "/cancel", None),
            ("DELETE", path, None),
            ("PATCH", f"{path}/items/{item}", {"note": "Attempt"}),
        ):
            assert (await client.request(method, url, json=payload)).status_code == 404
    own_run = await enqueue(client, other_project)
    assert (
        await client.patch(
            f"{other_path}/{own_run['id']}/items/{item}", json={"note": "Attempt"}
        )
    ).status_code == 404


async def test_assist_composite_foreign_keys(
    configured: tuple[UUID, UUID, Script, AiRouter],
    client: AsyncClient,
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    owner, project_id, _, ai = configured
    run = await enqueue(client, project_id)
    data = await terminal(client, f"{PREFIX.format(project_id=project_id)}/{run['id']}")
    same_owner_project = await project(client)
    other = await account_factory()
    client.cookies.clear()
    await login(client, other.email)
    other_project = await project(client)
    items = AssistItem.__table__
    nodes = OutlineNode.__table__
    async with ai.meter.read() as session:
        stored = await project_runs(session, owner, project_id).get(UUID(run["id"]))
        assert len(await run_items(session, stored).list()) == 1
    with pytest.raises(IntegrityError):
        async with engine.begin() as connection:
            await connection.execute(
                insert(items).values(
                    owner_id=other.id,
                    project_id=other_project,
                    run_id=UUID(run["id"]),
                    kind="answer",
                    position=1,
                    content={},
                    updated_at=utc_now(),
                )
            )
    with pytest.raises(IntegrityError):
        async with engine.begin() as connection:
            await connection.execute(
                insert(nodes).values(
                    owner_id=owner,
                    project_id=same_owner_project,
                    origin_item_id=UUID(data["items"][0]["id"]),
                    title="Sample",
                    entity_ids=[],
                )
            )


def test_mixed_anchor_shape_is_rejected() -> None:
    with pytest.raises(AppError, match="validation_failed"):
        Anchor.model_validate({"node_id": str(uuid4()), "parent_id": None})


async def test_output_truncation(configured, client):
    _, project_id, fake, _ = configured
    fake.response = "{"
    fake.truncated = True
    run = await enqueue(client, project_id)
    assert run["error_code"] is None and run["error_message"] is None
    listing = PREFIX.format(project_id=project_id)
    path = f"{listing}/{run['id']}"
    detail = await terminal(client, path)
    assert detail["status"] == "failed"
    assert detail["error_code"] == "assist.output_truncated"
    messages = fake.app.state.messages
    assert detail["error_message"] == messages["en"][detail["error_code"]]
    assert (
        await client.put("/api/local/settings/locale", json={"locale": "zh-CN"})
    ).status_code == 204
    headers = {"Accept-Language": "en"}
    translated = {**detail, "error_message": messages["zh-CN"][detail["error_code"]]}
    assert (await client.get(path, headers=headers)).json() == translated
    del translated["items"]
    del translated["writing"]
    assert translated["unsettled_calls"] == 0
    assert (await client.get(listing, headers=headers)).json() == [
        {**translated, "anchor_title": None}
    ]
    for field in (
        "cost_usd",
        "known_cost_usd",
        "unknown_cost_calls",
        "unsettled_calls",
    ):
        del translated[field]
    assert (await client.post(f"{path}/cancel", headers=headers)).json() == translated


async def test_run_history_costs_and_live_anchor_titles(
    configured: tuple[UUID, UUID, Script, AiRouter],
    client: AsyncClient,
    account_factory: AccountFactory,
) -> None:
    owner, project_id, _, ai = configured
    outline = f"/api/projects/{project_id}/outline/nodes"
    listing = PREFIX.format(project_id=project_id)

    async def add_node(path: str, title: str) -> dict:
        response = await client.post(path, json={"title": title})
        assert response.status_code == 201, response.text
        return response.json()

    first = await add_node(outline, "First sample node")
    second = await add_node(outline, "Second sample node")

    async def start(anchor: dict) -> dict:
        run = await enqueue(client, project_id, anchor=anchor)
        detail = await terminal(client, f"{listing}/{run['id']}")
        assert detail["status"] == "succeeded"
        return detail

    node = await start({"node_id": first["id"]})
    ai.meter.prices = {"anthropic": {"sample": {"token_in": "0.001"}}}
    span = await start(
        {"parent_id": None, "after_id": first["id"], "before_id": second["id"]}
    )
    ai.meter.prices = {"anthropic": {"sample": {"token_in": "0", "token_out": "0"}}}
    whole = await start({})
    changed = await client.patch(
        f"{outline}/{first['id']}",
        json={"title": "Renamed sample node", "revision": first["revision"]},
    )
    assert changed.status_code == 200, changed.text

    async def history() -> dict[str, dict]:
        response = await client.get(listing)
        assert response.status_code == 200, response.text
        return {row["id"]: row for row in response.json()}

    rows = await history()
    for detail, title, cost, known, unknown in (
        (node, "Renamed sample node", "0.000000002", "0.000000002", 0),
        (span, None, None, "0.000000001", 1),
        (whole, None, "0", "0", 0),
    ):
        row = rows[detail["id"]]
        assert row["anchor_title"] == title
        assert (row["cost_usd"], row["known_cost_usd"], row["unknown_cost_calls"]) == (
            cost,
            known,
            unknown,
        )
        for field in ("cost_usd", "known_cost_usd", "unknown_cost_calls"):
            assert row[field] == detail[field]

    deleted = await client.delete(
        f"{outline}/{first['id']}", params={"revision": changed.json()["revision"]}
    )
    assert deleted.status_code == 204
    assert (await history())[node["id"]]["anchor_title"] is None

    sibling_project = await project(client)
    sibling = await add_node(
        f"/api/projects/{sibling_project}/outline/nodes", "Sample from another project"
    )
    other = await account_factory(Role.ADMIN)
    original_cookies = dict(client.cookies)
    client.cookies.clear()
    await login(client, other.email)
    foreign_project = await project(client)
    foreign = await add_node(
        f"/api/projects/{foreign_project}/outline/nodes", "Sample from another account"
    )
    assert (await client.get(listing)).status_code == 404
    client.cookies.clear()
    client.cookies.update(original_cookies)
    async with ai.meter.write.begin() as session:
        repository = project_runs(session, owner, project_id)
        for run, target in ((whole, sibling), (span, foreign)):
            await repository.update(UUID(run["id"]), anchor={"node_id": target["id"]})
    rows = await history()
    assert rows[whole["id"]]["anchor_title"] is None
    assert rows[span["id"]]["anchor_title"] is None

    assert (await client.delete(f"{listing}/{node['id']}")).status_code == 204
    assert node["id"] not in await history()
    report = await client.get(
        "/api/me/usage/summary", params={"month": utc_now().strftime("%Y-%m")}
    )
    assert report.status_code == 200, report.text
    assert report.json()["known_cost_usd"] == "0.000000003"
    assert report.json()["unknown_cost_calls"] == 1
    assert report.json()["credentials"][0]["call_count"] == 3


async def test_tool_readiness_is_scoped_and_uses_router_rules(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    path = "/api/assist/tools"
    assert (await client.get(path)).status_code == 401
    owner = await account_factory()
    await login(client, owner.email)
    ai: AiRouter = app.state.ai
    ai.catalogue = Catalogue(
        tiers={"text.fast": (), "text.strong": ()},
        roles={
            "review.logic": {
                "text.strong": (Candidate(provider="anthropic", model="sample"),)
            }
        },
    )
    fake = Script(app)
    ai.adapters = {"anthropic": fake}

    async def check(ready: set[str]) -> None:
        response = await client.get(path)
        assert response.status_code == 200
        assert response.json() == [
            {
                "tool": code,
                "anchors": sorted(tool.anchors),
                "tier": tool.tier,
                "ready": code in ready,
            }
            for code, tool in TOOLS.items()
        ] + [
            {
                "tool": code,
                "anchors": ["scene"],
                "tier": tier,
                "ready": code in ready,
            }
            for code, (tier, _) in SCENE_RUN_TOOLS.items()
        ]

    await check(set())
    response = await client.post(
        "/api/me/credentials",
        json={
            "provider": "anthropic",
            "label": "Sample",
            "key": "invented-key",
            "tier_models": {"text.fast": "sample"},
        },
    )
    assert response.status_code == 201
    identifier = UUID(response.json()["id"])
    expected = {"import_outline", "stress_test", "scene_approaches"}
    await check(expected)
    async with ai.meter.write.begin() as session:
        repo = CredentialRepository(session, owner.id)
        await repo.update(identifier, monthly_cap_nusd=0)
    await check(set())
    async with ai.meter.write.begin() as session:
        repo = CredentialRepository(session, owner.id)
        await repo.update(identifier, monthly_cap_nusd=None, status="disabled")
    await check(set())
    async with ai.meter.write.begin() as session:
        repo = CredentialRepository(session, owner.id)
        await repo.update(identifier, status="active", encrypted_key=b"unreadable")
    with caplog.at_level("WARNING", logger="app.ai.router"):
        await check(set())
        await check(set())
    assert not any(record.name == "app.ai.router" for record in caplog.records)
    reply = await client.patch(
        f"/api/me/credentials/{identifier}", json={"key": "replacement-sample"}
    )
    assert reply.status_code == 200
    await check(expected)

    other = await account_factory(Role.ADMIN)
    client.cookies.clear()
    await login(client, other.email)
    await check(set())
    assert not fake.started.is_set()
    async with ai.meter.read() as session:
        assert await actions(session, owner.id).list() == []


async def test_shutdown_interrupts_run_and_action(configured, client):
    owner, project_id, fake, ai = configured
    fake.release.clear()
    run = await enqueue(client, project_id)
    async with asyncio.timeout(10):
        await fake.started.wait()
    await fake.app.state.runner.shutdown()
    detail = await terminal(
        client, f"{PREFIX.format(project_id=project_id)}/{run['id']}"
    )
    assert detail["status"] == "interrupted"
    async with ai.meter.read() as session:
        assert (
            await actions(session, owner).get(UUID(run["action_id"]))
        ).status == "interrupted"
