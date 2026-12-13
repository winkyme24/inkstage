import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import (
    AbstractAsyncContextManager,
    AsyncExitStack,
    asynccontextmanager,
    contextmanager,
)
from contextvars import ContextVar
from typing import Annotated, Any, Protocol, cast

from fastapi import Depends, Request
from sqlalchemy import Connection, event
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import ConnectionPoolEntry

from app.core.errors import AppError

SQLITE_BUSY_MS = 5_000
SQLITE_REQUEST_SECONDS = 20
_writer_task: ContextVar[asyncio.Task[Any] | None] = ContextVar(
    "writer_task", default=None
)


class WriteSessions(Protocol):
    def begin(self) -> AbstractAsyncContextManager[AsyncSession]: ...


class SQLiteConnection(Protocol):
    isolation_level: str | None


def sqlite_pragmas(connection: DBAPIConnection, record: ConnectionPoolEntry) -> None:
    # Explicit BEGIN keeps SAVEPOINT account creation inside the audit transaction.
    cast(SQLiteConnection, connection).isolation_level = None
    cursor = connection.cursor()
    try:
        cursor.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_MS}")
        record.info["sqlite_busy_ms"] = SQLITE_BUSY_MS
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode")
        if cursor.fetchone() != ("wal",):
            cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=FULL")
    finally:
        cursor.close()


def sqlite_begin(connection: Connection) -> None:
    options = connection.get_execution_options()
    deadline = options.get("sqlite_write_deadline")
    busy_ms = (
        SQLITE_BUSY_MS
        if deadline is None
        else max(0, int((deadline - asyncio.get_running_loop().time()) * 1_000))
    )
    if busy_ms != connection.info.get("sqlite_busy_ms", SQLITE_BUSY_MS):
        connection.exec_driver_sql(f"PRAGMA busy_timeout={busy_ms:d}")
        connection.info["sqlite_busy_ms"] = busy_ms
    read_only = options.get("sqlite_read_only", False)
    if read_only != connection.info.get("sqlite_read_only", False):
        connection.exec_driver_sql(f"PRAGMA query_only={int(read_only)}")
        connection.info["sqlite_read_only"] = read_only
    if options.get("sqlite_immediate"):
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    else:
        connection.exec_driver_sql("BEGIN")


def sqlite_lock_error(context: ExceptionContext) -> AppError | None:
    error = context.original_exception
    if isinstance(error, sqlite3.OperationalError):
        # Extended codes such as SQLITE_BUSY_SNAPSHOT share the primary code.
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF
        if code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
            return AppError("database_busy", 503)
    return None


def make_engine(url: str) -> AsyncEngine:
    engine = create_async_engine(url, hide_parameters=True)
    if engine.dialect.name == "sqlite":
        # The driver logs bound parameter values at DEBUG, bypassing hide_parameters.
        driver_log = logging.getLogger("aiosqlite")
        driver_log.setLevel(max(driver_log.level, logging.INFO))
        event.listen(engine.sync_engine, "connect", sqlite_pragmas)
        event.listen(engine.sync_engine, "begin", sqlite_begin)
        event.listen(engine.sync_engine, "handle_error", sqlite_lock_error, retval=True)
    return engine


def make_session_factory(
    engine: AsyncEngine,
    *,
    immediate: bool = False,
    read_only: bool = False,
) -> async_sessionmaker[AsyncSession]:
    if engine.dialect.name == "sqlite" and (immediate or read_only):
        engine = engine.execution_options(
            sqlite_immediate=immediate, sqlite_read_only=read_only
        )
    if engine.dialect.name == "postgresql" and read_only:
        engine = engine.execution_options(postgresql_readonly=True)
    return async_sessionmaker(engine, expire_on_commit=False)


@contextmanager
def _write_scope() -> Iterator[None]:
    task = asyncio.current_task()
    if task is not None and _writer_task.get() is task:
        raise RuntimeError("A write session is already open in this task")
    token = _writer_task.set(task)
    try:
        yield
    finally:
        _writer_task.reset(token)


class PostgreSQLWriteSessions:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    @property
    def kw(self) -> dict[str, Any]:
        return self._factory.kw

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[AsyncSession]:
        with _write_scope():
            async with self._factory.begin() as session:
                yield session


class SQLiteWriteSessions:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory
        self._turn = asyncio.Lock()

    @property
    def kw(self) -> dict[str, Any]:
        return self._factory.kw

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[AsyncSession]:
        async with self._begin(
            asyncio.get_running_loop().time() + SQLITE_REQUEST_SECONDS
        ) as session:
            yield session

    @asynccontextmanager
    async def _begin(self, deadline: float | None) -> AsyncIterator[AsyncSession]:
        with _write_scope():
            async with self._acquire(deadline) as session:
                yield session

    @asynccontextmanager
    async def _acquire(self, deadline: float | None) -> AsyncIterator[AsyncSession]:
        # Queue before checking out a connection so waiting writers leave room
        # for WAL readers. SQLite still arbitrates with writers in other processes.
        loop = asyncio.get_running_loop()
        try:
            async with asyncio.timeout_at(deadline):
                await self._turn.acquire()
        except TimeoutError:
            raise AppError("database_busy", 503) from None
        try:
            lock_deadline = loop.time() + SQLITE_BUSY_MS / 1_000
            if deadline is not None:
                lock_deadline = min(lock_deadline, deadline)
            async with self._factory.begin() as session:
                try:
                    async with asyncio.timeout_at(lock_deadline):
                        await session.connection(
                            execution_options={"sqlite_write_deadline": lock_deadline}
                        )
                except (TimeoutError, PoolTimeout):
                    raise AppError("database_busy", 503) from None
                yield session
        finally:
            self._turn.release()


class SQLiteCompletionSessions:
    def __init__(self, writer: SQLiteWriteSessions) -> None:
        self.writer = writer

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[AsyncSession]:
        # Retry only acquiring a transaction. Never repeat a body or a commit.
        async with AsyncExitStack() as stack:
            while True:
                try:
                    session = await stack.enter_async_context(self.writer._begin(None))
                except AppError as exc:
                    if exc.code != "database_busy":
                        raise
                    await asyncio.sleep(0.05)
                else:
                    break
            yield session


def completion_sessions(writer: WriteSessions) -> WriteSessions:
    if isinstance(writer, SQLiteWriteSessions):
        return SQLiteCompletionSessions(writer)
    return writer


def make_write_session_factory(engine: AsyncEngine) -> WriteSessions:
    if engine.dialect.name == "sqlite":
        return SQLiteWriteSessions(make_session_factory(engine, immediate=True))
    return PostgreSQLWriteSessions(make_session_factory(engine))


async def require_durable_commit(session: AsyncSession) -> None:
    if session.get_bind().dialect.name == "postgresql":
        # Acknowledging the dispatch must wait for this database's local WAL.
        await (await session.connection()).exec_driver_sql(
            "SET LOCAL synchronous_commit = local"
        )


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise


# Finish the transaction before sending a successful response to the caller.
SessionDependency = Annotated[AsyncSession, Depends(get_session, scope="function")]


async def begin_read_snapshot(session: AsyncSession) -> None:
    if session.get_bind().dialect.name == "postgresql":
        # The authentication read may already have opened a transaction.
        await session.commit()
        await session.connection(
            execution_options={"isolation_level": "REPEATABLE READ"}
        )


@asynccontextmanager
async def write_session(request: Request) -> AsyncIterator[AsyncSession]:
    if getattr(request.state, "write_session_open", False):
        raise RuntimeError("A write session is already open in this request")
    factory: WriteSessions = request.app.state.write_session_factory
    request.state.write_session_open = True
    try:
        async with factory.begin() as session:
            yield session
    finally:
        request.state.write_session_open = False


async def get_write_session(
    request: Request, session: SessionDependency
) -> AsyncIterator[AsyncSession]:
    await session.commit()
    async with write_session(request) as writer:
        yield writer


WriteSession = Annotated[AsyncSession, Depends(get_write_session, scope="function")]
