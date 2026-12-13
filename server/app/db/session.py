import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Protocol, cast

from fastapi import Depends, Request
from sqlalchemy import Connection, event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import ConnectionPoolEntry


class SQLiteConnection(Protocol):
    isolation_level: str | None


def sqlite_pragmas(connection: DBAPIConnection, record: ConnectionPoolEntry) -> None:
    # Explicit BEGIN keeps SAVEPOINT account creation inside the audit transaction.
    cast(SQLiteConnection, connection).isolation_level = None
    cursor = connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
    finally:
        cursor.close()


def sqlite_begin(connection: Connection) -> None:
    if connection.get_execution_options().get("sqlite_immediate"):
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    else:
        connection.exec_driver_sql("BEGIN")


def make_engine(url: str) -> AsyncEngine:
    engine = create_async_engine(url, hide_parameters=True)
    if engine.dialect.name == "sqlite":
        # The driver logs bound parameter values at DEBUG, bypassing hide_parameters.
        driver_log = logging.getLogger("aiosqlite")
        driver_log.setLevel(max(driver_log.level, logging.INFO))
        event.listen(engine.sync_engine, "connect", sqlite_pragmas)
        event.listen(engine.sync_engine, "begin", sqlite_begin)
    return engine


def make_session_factory(
    engine: AsyncEngine,
    *,
    immediate: bool = False,
) -> async_sessionmaker[AsyncSession]:
    # Only short write units opt in. Never hold this lock during a provider call.
    if immediate and engine.dialect.name == "sqlite":
        engine = engine.execution_options(sqlite_immediate=True)
    return async_sessionmaker(engine, expire_on_commit=False)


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
    factory: async_sessionmaker[AsyncSession] = request.app.state.write_session_factory
    async with factory.begin() as session:
        yield session


async def get_write_session(
    request: Request, session: SessionDependency
) -> AsyncIterator[AsyncSession]:
    await session.commit()
    async with write_session(request) as writer:
        yield writer


WriteSession = Annotated[AsyncSession, Depends(get_write_session, scope="function")]
