from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    Table,
    insert,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.ownership import unscoped
from app.db.base import NAMING_CONVENTION, RecordMixin
from app.db.session import WriteSession, make_session_factory
from app.db.types import Nusd, UTCDateTime


class SampleBase(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Sample(RecordMixin, SampleBase):
    __tablename__ = "test_skeleton_sample"
    payload: Mapped[dict[str, object]] = mapped_column(JSON)
    cost_nusd: Mapped[int] = mapped_column(Nusd)


@pytest.fixture
async def sample_table(engine: AsyncEngine) -> AsyncIterator[None]:
    async with engine.begin() as connection:
        await connection.run_sync(SampleBase.metadata.create_all)
    try:
        yield
    finally:
        async with engine.begin() as connection:
            await connection.run_sync(SampleBase.metadata.drop_all)


async def test_types_roundtrip(engine: AsyncEngine, sample_table: None) -> None:
    instant = datetime(2026, 1, 2, 3, 4, 5, 123456, tzinfo=timezone(timedelta(hours=8)))
    factory = make_session_factory(engine)
    async with factory.begin() as session:
        row = Sample(
            created_at=instant,
            payload={"sample": "invented"},
            cost_nusd=9_007_199_254_740_993,
        )
        session.add(row)
        await session.flush()
        identifier = row.id
        assert isinstance(identifier, UUID)
    async with factory() as session:
        with unscoped("Read the test-only type fixture"):
            restored = await session.get(Sample, identifier)
        assert restored is not None
        assert restored.created_at == instant.astimezone(UTC)
        assert restored.created_at.tzinfo is UTC
        assert restored.payload == {"sample": "invented"}
        assert restored.cost_nusd == 9_007_199_254_740_993


async def test_default_timestamp(engine: AsyncEngine, sample_table: None) -> None:
    factory = make_session_factory(engine)
    async with factory.begin() as session:
        row = Sample(payload={}, cost_nusd=0)
        session.add(row)
        await session.flush()
        assert row.created_at.tzinfo is UTC


async def test_naive_timestamp_rejected(
    engine: AsyncEngine, sample_table: None
) -> None:
    factory = make_session_factory(engine)
    with pytest.raises(StatementError):
        async with factory.begin() as session:
            session.add(
                Sample(created_at=datetime(2026, 1, 1), payload={}, cost_nusd=0)
            )


async def test_sqlite_pragmas(engine: AsyncEngine) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite-specific connection pragmas")
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    Table("test_skeleton_parent", metadata, Column("id", Integer, primary_key=True))
    child = Table(
        "test_skeleton_child",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("parent_id", ForeignKey("test_skeleton_parent.id")),
    )
    async with engine.begin() as connection:
        assert (await connection.scalar(text("PRAGMA foreign_keys"))) == 1
        assert (await connection.scalar(text("PRAGMA journal_mode"))) == "wal"
        await connection.run_sync(metadata.create_all)
    try:
        with pytest.raises(IntegrityError):
            async with engine.begin() as connection:
                await connection.execute(insert(child).values(id=1, parent_id=999))
    finally:
        async with engine.begin() as connection:
            await connection.run_sync(metadata.drop_all)


@pytest.mark.usefixtures("replace_extension_entry_points")
async def test_session_commit_and_rollback(
    app: FastAPI, client: AsyncClient, engine: AsyncEngine, sample_table: None
) -> None:
    from app.core.errors import AppError

    @app.post("/test-transaction/{fail}")
    async def transact(fail: bool, session: WriteSession) -> dict[str, str]:
        session.add(Sample(payload={"sample": "transaction"}, cost_nusd=1))
        await session.flush()
        if fail:
            raise AppError("not_found", 404)
        return {"status": "ok"}

    assert (await client.post("/test-transaction/false")).status_code == 200
    assert (await client.post("/test-transaction/true")).status_code == 404
    async with make_session_factory(engine)() as session:
        with unscoped("Read the test-only transaction fixture"):
            rows = list((await session.scalars(select(Sample))).all())
    assert len(rows) == 1


@pytest.mark.usefixtures("replace_extension_entry_points")
async def test_commit_failure_returns_error(
    app: FastAPI, client: AsyncClient, engine: AsyncEngine, sample_table: None
) -> None:
    @app.post("/test-commit-failure")
    async def transact(session: WriteSession) -> dict[str, str]:
        # The missing non-null payload fails at the final commit/flush.
        session.add(Sample(cost_nusd=1))
        return {"status": "ok"}

    response = await client.post("/test-commit-failure")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    async with make_session_factory(engine)() as session:
        with unscoped("Read the test-only transaction fixture"):
            assert list((await session.scalars(select(Sample))).all()) == []


def test_utc_type_none(engine: AsyncEngine) -> None:
    column_type = UTCDateTime()
    assert column_type.process_bind_param(None, engine.dialect) is None
    assert column_type.process_result_value(None, engine.dialect) is None
