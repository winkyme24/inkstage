from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Column
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import SERVER_DIR, Settings
from app.core.crypto import generate_master_key
from app.db.session import make_engine
from app.main import create_app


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


@pytest.fixture(scope="session")
def migrated_account_db(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Path | None]:
    directory = tmp_path_factory.mktemp("account-db")
    test_url = Settings().test_database_url
    template = None if test_url else directory / "template.db"
    url = test_url or f"sqlite+aiosqlite:///{(directory / 'template.db').as_posix()}"
    migrate(url, directory, upgrade=True)
    try:
        yield template
    finally:
        if test_url:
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
        allowed_origins=("http://test",),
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
            base_url="http://test",
        ) as instance:
            yield instance
