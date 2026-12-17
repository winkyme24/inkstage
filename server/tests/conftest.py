import asyncio
from collections.abc import AsyncIterator, Callable, Iterator
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Column, MetaData, Table
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import instrumentation
from sqlalchemy.schema import DropTable
from starlette.types import Receive, Scope, Send

from app.core.config import SERVER_DIR, Settings
from app.core.crypto import generate_master_key
from app.core.request_protections import SAFE_METHODS, RequestProtections
from app.db import session as sessions
from app.db.base import Base
from app.db.migrations.append_only import function_name
from app.db.migrations.runner import Migration, migration_plan
from app.db.session import make_engine
from app.extensions import loader
from app.extensions.loader import discover_extensions
from app.main import create_app
from tests.isolation import registry

# Download tickets are consumed in memory and do not need an exception here.
_SAFE_WRITE_EXCEPTIONS: frozenset[tuple[str, str]] = frozenset()


@pytest.fixture
def replace_extension_entry_points() -> Iterator[pytest.MonkeyPatch]:
    metadata = Base.metadata
    tables = {
        table for table in metadata.tables.values() if table.name.startswith("x_")
    }
    managers = Base.registry._managers
    with pytest.MonkeyPatch.context() as patch:
        if tables:
            # Keep the original Table and mapper objects for the cached modules.
            # Give temporary mappings their own metadata bookkeeping.
            Base.registry.configure()
            patch.setattr(metadata, "tables", type(metadata.tables)(metadata.tables))
            patch.setattr(metadata, "_schemas", metadata._schemas.copy())
            patch.setattr(metadata, "_fk_memos", metadata._fk_memos.copy())
            for key, foreign_keys in metadata._fk_memos.items():
                metadata._fk_memos[key] = foreign_keys.copy()
            patch.setattr(Base.registry, "_managers", managers.copy())
            for mapper in Base.registry.mappers:
                if mapper.local_table in tables:
                    del Base.registry._managers[
                        instrumentation.manager_of_class(mapper.class_)
                    ]
            for table in tables:
                metadata.remove(table)
        patch.setattr(loader, "entry_points", lambda **_: ())
        patch.setattr(registry, "entry_points", lambda **_: ())
        yield patch


@pytest.fixture(autouse=True)
def guard_safe_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    active: ContextVar[list[str] | None] = ContextVar("safe_http_request", default=None)
    serve = RequestProtections.__call__
    write_scope = sessions._write_scope

    async def guarded_request(
        self: RequestProtections, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http" or scope["method"] not in SAFE_METHODS:
            await serve(self, scope, receive, send)
            return
        name = (scope["method"], scope["path"])
        violations: list[str] = []
        token = active.set(violations if name not in _SAFE_WRITE_EXCEPTIONS else None)
        try:
            await serve(self, scope, receive, send)
        finally:
            active.reset(token)
            # Report the violation even if middleware turned the error into a response.
            assert not violations, f"{name[0]} {name[1]} opened a write session"

    def guarded_write() -> object:
        violations = active.get()
        if violations is not None:
            violations.append("write session")
            raise AssertionError(
                "Write sessions are forbidden during safe HTTP requests"
            )
        return write_scope()

    monkeypatch.setattr(RequestProtections, "__call__", guarded_request)
    monkeypatch.setattr(sessions, "_write_scope", guarded_write)


@pytest.fixture
def increasing_created_at(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[Column[datetime]], None]:
    def set_default(column: Column[datetime]) -> None:
        start = datetime(2026, 1, 1, tzinfo=UTC)
        seconds = count()
        # SQLAlchemy passes its execution context to callable defaults.
        monkeypatch.setattr(
            column.default, "arg", lambda _: start + timedelta(seconds=next(seconds))
        )

    return set_default


def migrate(database_url: str, data_dir: Path, *, upgrade: bool) -> None:
    config = Config(str(SERVER_DIR / "alembic.ini"))
    with pytest.MonkeyPatch.context() as env:
        env.setenv("INKSTAGE_DATABASE_URL", database_url)
        env.setenv("INKSTAGE_DATA_DIR", str(data_dir))
        if upgrade:
            command.upgrade(config, "head")
        else:
            command.downgrade(config, "base")


async def remove_extension_schema(url: str, migrations: tuple[Migration, ...]) -> None:
    engine = make_engine(url)
    try:
        async with engine.begin() as connection:
            for table in reversed(Base.metadata.sorted_tables):
                if table.name.startswith("x_"):
                    await connection.execute(DropTable(table, if_exists=True))
                    if engine.dialect.name == "postgresql":
                        function = function_name(table.name)
                        await connection.exec_driver_sql(
                            f"DROP FUNCTION IF EXISTS {function}()"
                        )
            for item in migrations:
                version = Table(item.version_table, MetaData())
                await connection.execute(DropTable(version, if_exists=True))
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def migrated_account_db(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Path | None]:
    directory = tmp_path_factory.mktemp("account-db")
    test_url = Settings().test_database_url
    template = None if test_url else directory / "template.db"
    url = test_url or f"sqlite+aiosqlite:///{(directory / 'template.db').as_posix()}"
    migrate(url, directory, upgrade=True)
    installed = discover_extensions()
    migrations = (
        migration_plan(Settings(database_url=url, data_dir=directory), installed)[1:]
        if installed
        else ()
    )
    try:
        for item in migrations:
            item.upgrade()
        yield template
    finally:
        if test_url:
            if migrations:
                asyncio.run(remove_extension_schema(test_url, migrations))
            migrate(test_url, directory, upgrade=False)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    test_database_url = Settings().test_database_url
    return Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        public_url=None,
        web_dir=None,
        database_url=test_database_url
        or f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
        default_locale="en",
        supported_locales=("en", "zh-CN"),
        cookie_secure=False,
        argon2_time_cost=1,
        argon2_memory_cost=8,
        argon2_parallelism=1,
        allowed_origins=("http://127.0.0.1:8000",),
        master_keys=generate_master_key(),
    )


@pytest.fixture
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    instance = make_engine(settings.database_url)
    yield instance
    await instance.dispose()


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as instance:
            yield instance
