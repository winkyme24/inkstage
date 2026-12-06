from collections.abc import AsyncIterator
from typing import NoReturn
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.exc import OperationalError

from app.core.errors import AppError
from app.db.session import get_session


async def test_health(client: AsyncClient) -> None:
    response = await client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


async def test_health_database_failure(app: FastAPI, client: AsyncClient) -> None:
    session = AsyncMock()
    session.execute.side_effect = OperationalError(
        "sensitive query", {}, Exception("secret connection details")
    )

    async def broken_session() -> AsyncIterator[AsyncMock]:
        yield session

    app.dependency_overrides[get_session] = broken_session
    response = await client.get("/api/health")
    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "database_unavailable",
            "message": "The database is unavailable.",
            "params": {},
        }
    }
    assert "secret" not in response.text


@pytest.mark.parametrize(
    ("locale", "message"),
    [
        ("en", "The requested resource was not found."),
        ("zh-CN", "未找到请求的资源。"),
        ("zh-TW", "未找到请求的资源。"),
        ("zh", "未找到请求的资源。"),
    ],
)
async def test_app_error_locale(
    app: FastAPI, client: AsyncClient, locale: str, message: str
) -> None:
    @app.get("/test-error")
    async def fail() -> NoReturn:
        raise AppError("not_found", 404, {"record_id": 123})

    response = await client.get("/test-error", headers={"Accept-Language": locale})
    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": message,
            "params": {"record_id": 123},
        }
    }


async def test_validation_redacts_input(app: FastAPI, client: AsyncClient) -> None:
    @app.get("/test-validation")
    async def validate(count: int) -> dict[str, int]:
        return {"count": count}

    response = await client.get("/test-validation?count=private-manuscript")
    assert response.status_code == 422
    assert response.json() == {
        "error": {
            "code": "validation_failed",
            "message": "The request is invalid.",
            "params": {"errors": [{"field": "query.count", "type": "int_parsing"}]},
        }
    }
    assert "private-manuscript" not in response.text


async def test_unhandled_redacts_content(
    app: FastAPI, client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    @app.get("/test-crash")
    async def crash() -> NoReturn:
        raise RuntimeError("private-manuscript")

    response = await client.get("/test-crash")
    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "internal_error",
            "message": "An internal error occurred.",
            "params": {},
        }
    }
    assert "private-manuscript" not in caplog.text


@pytest.mark.parametrize(
    ("method", "path", "status", "code"),
    [
        ("get", "/missing", 404, "not_found"),
        ("post", "/api/health", 405, "method_not_allowed"),
    ],
)
async def test_framework_errors(
    client: AsyncClient, method: str, path: str, status: int, code: str
) -> None:
    response = await client.request(method, path)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["params"] == {}


async def test_openapi(client: AsyncClient) -> None:
    assert (await client.get("/docs")).status_code == 200
    schema = (await client.get("/openapi.json")).json()
    assert "/api/health" in schema["paths"]
