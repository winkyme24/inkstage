import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import iter_route_contexts
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Column, Integer, Table
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket

from app import main
from app.ai.metering import Metering
from app.ai.payer import Payers
from app.cli import main as cli
from app.core.config import Settings
from app.db.base import Base
from app.extensions import EXTENSION_API, Core, Extension, loader
from app.services.manuscript_import.worker import ReaderProcesses
from app.services.runner import Runner
from tests.extension_sample import (
    SampleExtension,
    SampleIdentity,
    SampleIdentityExtension,
)


class TestEntryPoint:
    __test__ = False

    def __init__(self, load: Callable[[], object]) -> None:
        self.load = load


def install(monkeypatch: pytest.MonkeyPatch, *extensions: Extension) -> None:
    entries = tuple(TestEntryPoint(lambda item=item: item) for item in extensions)
    monkeypatch.setattr(loader, "entry_points", lambda **_: entries)


def test_migration_cli_uses_loader_validation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(SampleExtension, "interrupt_project")
    install(replace_extension_entry_points, SampleExtension())
    assert cli(["migrate"]) == 1
    assert "Extension sample validation failed: interrupt_project must be callable" in (
        capsys.readouterr().err
    )


@pytest.mark.parametrize(
    ("attribute", "value", "error"),
    [
        ("name", "../sample", "name must match"),
        ("api", EXTENSION_API - 1, "incompatible API version"),
        ("identity", None, "identity must be callable"),
        ("identity", object, "identity.current_user must be callable"),
        (
            "audit_actions",
            lambda: frozenset({"x.other.account.created"}),
            "audit actions must use their extension's",
        ),
        (
            "audit_actions",
            lambda: frozenset({"x.sample." + "a" * 64}),
            "audit actions must use their extension's",
        ),
        ("migrations", lambda: Path("migrations"), "Alembic directory"),
        ("stores_project_data", None, "must be a boolean"),
        ("interrupt_project", None, "interrupt_project must be callable"),
        (
            "messages",
            lambda: {"en": {"sample": "Sample"}, "zh-CN": {"sample": "示例"}},
            "message codes must use the extension's prefix",
        ),
        (
            "messages",
            lambda: {"en": {"x.sample.sample": "Sample"}, "zh-CN": {}},
            "same keys in en and zh-CN",
        ),
    ],
)
async def test_refuses_invalid_extensions(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    attribute: str,
    value: object,
    error: str,
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> None:
    sample = SampleExtension()
    monkeypatch.setattr(sample, attribute, value)
    install(replace_extension_entry_points, sample)
    with pytest.raises(loader.ExtensionLoadError, match=error):
        async with app.router.lifespan_context(app):
            pytest.fail("Startup must fail")
    assert error in caplog.text


async def test_duplicate_name_restores_routes_and_messages(
    app: FastAPI, replace_extension_entry_points: pytest.MonkeyPatch
) -> None:
    install(replace_extension_entry_points, SampleExtension(), SampleExtension())
    original_routes = list(app.routes)
    original_messages = app.state.messages
    with pytest.raises(loader.ExtensionLoadError, match="duplicate extension name"):
        async with app.router.lifespan_context(app):
            pytest.fail("Startup must fail")
    assert app.routes == original_routes
    assert app.state.messages is original_messages
    assert app.state.extensions == ()


@pytest.mark.parametrize("names", [("a", "a_b"), ("a_b", "a")])
def test_rejects_overlapping_table_prefixes(
    replace_extension_entry_points: pytest.MonkeyPatch, names: tuple[str, str]
) -> None:
    first, second = SampleExtension(), SampleExtension()
    first.name, second.name = names
    install(replace_extension_entry_points, first, second)
    with pytest.raises(loader.ExtensionLoadError, match="table prefixes overlap"):
        loader.discover_extensions()


async def test_rejects_two_identity_providers(
    app: FastAPI, replace_extension_entry_points: pytest.MonkeyPatch
) -> None:
    first = SampleIdentityExtension(SampleIdentity())
    second = SampleIdentityExtension(SampleIdentity())
    second.name = "second"
    install(replace_extension_entry_points, first, second)
    with pytest.raises(loader.ExtensionLoadError, match="one extension may supply"):
        async with app.router.lifespan_context(app):
            pytest.fail("Startup must fail")


@pytest.mark.parametrize("path", ["/api/projects", "/api/current-user"])
def test_identity_cannot_mount_outside_its_routes(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> None:
    identity = SampleIdentity()
    router = APIRouter()

    @router.get(path)
    async def endpoint() -> None:
        pass

    monkeypatch.setattr(identity, "routers", lambda: [router])
    install(replace_extension_entry_points, SampleIdentityExtension(identity))
    with pytest.raises(loader.ExtensionLoadError, match="API prefix"):
        loader.discover_extensions()


@pytest.mark.parametrize(
    "kind", ["traversal", "relative", "parameter", "mount", "socket", "frontend"]
)
async def test_checks_effective_registered_routes(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    tmp_path: Path,
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> None:
    router = APIRouter()

    async def endpoint() -> Response:
        return Response()

    async def socket(websocket: WebSocket) -> None:
        await websocket.close()

    if kind == "mount":
        nested = APIRouter()
        nested.mount("/", StaticFiles())
        router.include_router(nested, prefix="/nested")
    elif kind == "socket":
        router.add_api_websocket_route("/{target:path}", socket)
    elif kind == "frontend":
        router.frontend("/nested", directory=tmp_path)
    else:
        router.add_api_route("/", endpoint)
        # FastAPI compiles the actual route again with the inclusion prefix.
        router.routes[0].path = {
            "traversal": "/../../health",
            "relative": "outside",
            "parameter": "{target:path}",
        }[kind]
    sample = SampleExtension()
    monkeypatch.setattr(sample, "routers", lambda: [router])
    install(replace_extension_entry_points, sample)
    with pytest.raises(loader.ExtensionLoadError, match="only FastAPI HTTP|API prefix"):
        async with app.router.lifespan_context(app):
            pytest.fail("Startup must fail")


async def test_refuses_tables_mapped_during_discovery(
    app: FastAPI, replace_extension_entry_points: pytest.MonkeyPatch
) -> None:
    def load() -> Extension:
        Table("sample_record", Base.metadata, Column("id", Integer, primary_key=True))
        return SampleExtension()

    replace_extension_entry_points.setattr(
        loader, "entry_points", lambda **_: (TestEntryPoint(load),)
    )
    try:
        with pytest.raises(loader.ExtensionLoadError, match="tables must use"):
            async with app.router.lifespan_context(app):
                pytest.fail("Startup must fail")
    finally:
        Base.metadata.remove(Base.metadata.tables["sample_record"])


async def test_rechecks_routes_after_startup(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> None:
    sample = SampleExtension()
    router = APIRouter()

    async def startup(core: Core) -> None:
        router.mount("/late", StaticFiles())

    monkeypatch.setattr(sample, "routers", lambda: [router])
    monkeypatch.setattr(sample, "startup", startup)
    install(replace_extension_entry_points, sample)
    with pytest.raises(loader.ExtensionLoadError, match="startup failed: only FastAPI"):
        async with app.router.lifespan_context(app):
            pytest.fail("Startup must fail")


@pytest.mark.parametrize(
    "phase", ["discovery", "entry-point loading", "validation", "startup"]
)
async def test_failure_is_sanitized_and_core_resources_close_in_order(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    phase: str,
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> None:
    calls = []
    original_dispose = AsyncEngine.dispose

    async def recover(*args: object, payers: Payers) -> None:
        calls.append("recovery")

    async def readers_close(self: ReaderProcesses) -> None:
        calls.append("readers")

    async def runner_shutdown(self: Runner) -> None:
        calls.append("runner")

    async def meter_drain(self: Metering) -> None:
        calls.append("meter")

    async def dispose(self: AsyncEngine) -> None:
        calls.append("engine")
        await original_dispose(self)

    def fail() -> Extension:
        raise RuntimeError("invented private marker")

    async def startup(core: Core) -> None:
        assert core.session_factory is app.state.session_factory
        assert core.write_session_factory is app.state.write_session_factory
        assert core.ai is app.state.ai
        assert core.runner is app.state.runner
        assert core.settings is app.state.settings
        calls.append("extension")
        fail()

    monkeypatch.setattr(main, "interrupt_stale_actions", recover)
    monkeypatch.setattr(ReaderProcesses, "close", readers_close)
    monkeypatch.setattr(Runner, "shutdown", runner_shutdown)
    monkeypatch.setattr(Metering, "drain", meter_drain)
    monkeypatch.setattr(AsyncEngine, "dispose", dispose)

    sample = SampleExtension()
    install(replace_extension_entry_points, sample)
    if phase == "discovery":
        replace_extension_entry_points.setattr(
            loader, "entry_points", lambda **_: fail()
        )
    elif phase == "entry-point loading":
        replace_extension_entry_points.setattr(
            loader, "entry_points", lambda **_: (TestEntryPoint(fail),)
        )
    elif phase == "validation":
        monkeypatch.setattr(sample, "messages", fail)
    else:
        monkeypatch.setattr(sample, "startup", startup)
    with pytest.raises(
        loader.ExtensionLoadError, match=f"{phase} failed: RuntimeError"
    ):
        async with app.router.lifespan_context(app):
            pytest.fail("Startup must fail")
    assert calls == [
        *(["recovery", "extension"] if phase == "startup" else []),
        "readers",
        "runner",
        "meter",
        "engine",
    ]
    assert f"{phase} failed: RuntimeError" in caplog.text
    assert "invented private marker" not in caplog.text


async def test_registration_is_lifespan_local_and_preserves_web_fallback(
    settings: Settings,
    replace_extension_entry_points: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    install(replace_extension_entry_points)
    (tmp_path / "index.html").write_text("Sample app", encoding="utf-8")
    app = main.create_app(settings.model_copy(update={"web_dir": tmp_path}))
    original = list(app.routes)
    sample = SampleExtension()
    path = "/api/x/sample/api/auth/me"
    assert path not in app.openapi()["paths"]
    async with app.router.lifespan_context(app):
        assert app.routes == original
    install(replace_extension_entry_points, sample)

    for _ in range(2):
        async with app.router.lifespan_context(app):
            assert path in app.openapi()["paths"]
            assert cli(["openapi"]) == 0
            exported = json.loads(capsys.readouterr().out)["paths"]
            assert {"/api/features", "/api/extensions"} <= exported.keys()
            assert path not in exported
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://127.0.0.1:8000",
                headers={"Origin": "http://127.0.0.1:8000"},
            ) as client:
                assert (await client.get("/sample-page")).text == "Sample app"
                assert (await client.get("/api/health")).status_code == 200
                assert (await client.post(path)).status_code == 401
        assert app.routes == original
        assert path not in app.openapi()["paths"]


def test_core_routes_have_no_extension_dependencies(settings: Settings) -> None:
    app = main.create_app(settings, extensions=())
    for route in iter_route_contexts(app.routes):
        if route.path in {"/api/extensions", "/api/features"}:
            continue
        pending = [route.dependant]
        while pending:
            dependency = pending.pop()
            assert not getattr(dependency.call, "__module__", "").startswith(
                "app.extensions"
            )
            pending.extend(dependency.dependencies)
