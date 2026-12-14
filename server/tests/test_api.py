import json
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from httpx import AsyncClient
from pydantic import HttpUrl
from sqlalchemy.exc import OperationalError

from app.cli import main
from app.core.config import Settings
from app.core.errors import AppError
from app.db.session import get_session
from app.main import create_app
from app.services.assist.tools import TOOLS
from app.services.scene_context_data import SCENE_RUN_TOOLS

pytestmark = pytest.mark.usefixtures("replace_extension_entry_points")


async def test_health(client: AsyncClient) -> None:
    response = await client.get("/api/health")
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.json() == {"status": "ok", "database": "ok"}


@pytest.mark.parametrize("matches", [False, True])
async def test_public_url_configuration_warnings(
    settings: Settings, caplog: pytest.LogCaptureFixture, matches: bool
) -> None:
    settings.public_url = HttpUrl("https://inkstage.example")
    settings.allowed_origins = ("https://inkstage.example",) if matches else ()
    settings.cookie_secure = matches
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        pass
    messages = [
        record.message for record in caplog.records if record.name == "app.main"
    ]
    assert (
        any("INKSTAGE_ALLOWED_ORIGINS" in message for message in messages)
        is not matches
    )
    assert (
        any("INKSTAGE_COOKIE_SECURE" in message for message in messages) is not matches
    )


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
    assert response.headers["x-content-type-options"] == "nosniff"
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
    async def fail() -> None:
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


async def test_validation_response_replaces_surrogates_in_field_names(
    app: FastAPI, client: AsyncClient
) -> None:
    @app.get("/test-malformed-location")
    async def invalid() -> None:
        # Some validators reject malformed keys before returning a field location.
        raise RequestValidationError(
            [{"loc": ("body", "field\ud800"), "type": "extra_forbidden"}]
        )

    response = await client.get("/test-malformed-location")
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_failed"
    assert error["params"]["errors"] == [
        {"field": "body.field?", "type": "extra_forbidden"}
    ]


async def test_unhandled_redacts_content(
    app: FastAPI, client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    @app.get("/test-crash")
    async def crash() -> None:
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


async def test_unhandled_logs_only_class_and_route_template(
    app: FastAPI, client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    @app.post("/test-log/{identifier}")
    async def crash(identifier: str) -> None:
        raise RuntimeError("exception-secret-marker")

    response = await client.post(
        "/test-log/path-secret-marker?search=query-secret-marker",
        content="body-secret-marker",
    )
    assert response.status_code == 500
    assert response.json()["error"] == {
        "code": "internal_error",
        "message": "An internal error occurred.",
        "params": {},
    }
    records = [record for record in caplog.records if record.name == "app.core.errors"]
    assert len(records) == 1
    message = records[0].getMessage()
    assert "RuntimeError" in message
    assert "/test-log/{identifier}" in message
    assert records[0].exc_info is None
    for secret in ("exception-secret", "path-secret", "query-secret", "body-secret"):
        assert secret not in message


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


async def test_openapi_cli_exports_named_api_types(
    client: AsyncClient, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["openapi"]) == 0
    schema = json.loads(capsys.readouterr().out)
    live = (await client.get("/openapi.json")).json()
    assert {"/api/extensions", "/api/features"} <= schema["paths"].keys()
    assert all(not path.startswith("/api/x/") for path in schema["paths"])
    assert schema["paths"] == {
        path: operation
        for path, operation in live["paths"].items()
        if not path.startswith("/api/x/")
    }
    assert all(
        live["components"]["schemas"][name] == component
        for name, component in schema["components"]["schemas"].items()
    )
    components = schema["components"]["schemas"]
    assert set(components["ToolCode"]["enum"]) == set(TOOLS) | set(SCENE_RUN_TOOLS)
    assert components["ContextPreview"]["properties"]["pricing_status"]["$ref"] == (
        "#/components/schemas/ScenePricingStatus"
    )
    assert {"position", "total", "text"} == set(
        components["SceneWriteProgress"]["required"]
    )
    assert set(components["ResolvedProposal"]["required"]) >= {
        "entity_ids",
        "entity_names",
    }
    assert (
        components["FindingContent"]["properties"]["node_ids"].get("minItems", 0) == 0
    )
    assert components["FigureContent"]["properties"]["cards"]["items"]["$ref"] == (
        "#/components/schemas/EntitySnapshot"
    )
    assert {
        "Answer",
        "OptionContent",
        "JustifyContent",
        "GapReading",
        "FigureContent",
        "FindingContent",
        "FleshOutContent",
        "Ordering",
        "ImportedOutlineContent",
        "SceneApproach",
        "SceneWriteRemarks",
    } <= components.keys()
    project = "/api/projects/{project_id}"
    for path, parameter, model in [
        (f"{project}/export", "format", "ExportFormat"),
        (f"{project}/export", "scope", "ExportScope"),
        (f"{project}/ideas", "status", "StatusFilter"),
    ]:
        parameters = schema["paths"][path]["get"]["parameters"]
        field = next(entry for entry in parameters if entry["name"] == parameter)
        assert field["schema"]["$ref"] == f"#/components/schemas/{model}"
