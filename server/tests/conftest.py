from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.crypto import generate_master_key
from app.db.session import make_engine
from app.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    test_database_url = Settings().test_database_url
    return Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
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
