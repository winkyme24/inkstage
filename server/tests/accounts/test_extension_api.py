from importlib.metadata import EntryPoint
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine

from app.extensions import Core, FeatureState, Trial, loader
from tests.extension_sample import SampleExtension

from .conftest import AccountFactory
from .test_auth import login

SAMPLE_PATH = "/api/x/sample/api/auth/me"


@pytest.fixture
def installed_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    def discover(*, group: str) -> tuple[EntryPoint, ...]:
        assert group == "inkstage.extensions"
        return (EntryPoint("sample", "tests.extension_sample:SampleExtension", group),)

    monkeypatch.setattr(loader, "entry_points", discover)


async def test_surface_without_extensions(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    for path in ("/api/extensions", "/api/features"):
        assert (await client.get(path)).status_code == 401
    await login(client, (await account_factory()).email)
    assert (await client.get("/api/extensions")).json() == []
    assert (await client.get("/api/features")).json() == {}
    assert (await client.post(SAMPLE_PATH)).status_code == 404


@pytest.mark.usefixtures("installed_sample")
async def test_sample_uses_application_request_checks(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    assert (await client.post(SAMPLE_PATH)).status_code == 401
    await login(client, (await account_factory(must_change=True)).email)
    response = await client.post(SAMPLE_PATH)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "auth.password_change_required"
    client.cookies.clear()
    await login(client, (await account_factory()).email)
    response = await client.post(SAMPLE_PATH, headers={"Origin": "https://other.test"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "auth.origin_not_allowed"
    response = await client.post(SAMPLE_PATH, headers={"Origin": "http://test"})
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert (await client.get("/api/extensions")).json() == [
        {"name": "sample", "features": ["sample.sample"], "stores_project_data": False}
    ]
    assert (await client.get("/api/features")).json() == {
        "sample.sample": {"state": "allowed"}
    }
    schema = (await client.get("/openapi.json")).json()
    assert SAMPLE_PATH in schema["paths"]
    assert "ExtensionInfo" in schema["components"]["schemas"]
    assert {"Allowed", "Trial", "Locked"} <= schema["components"]["schemas"].keys()


@pytest.mark.usefixtures("installed_sample")
@pytest.mark.parametrize(
    ("locale", "locked", "message"),
    [
        ("en", "This feature is unavailable.", "Sample message."),
        ("zh-CN", "此功能当前不可用。", "示例消息。"),
    ],
)
async def test_extension_error_envelopes(
    client: AsyncClient,
    account_factory: AccountFactory,
    locale: str,
    locked: str,
    message: str,
) -> None:
    await login(client, (await account_factory(locale=locale)).email)
    response = await client.post(SAMPLE_PATH, params={"outcome": "locked"})
    assert response.status_code == 403
    assert response.json() == {
        "error": {
            "code": "feature.locked",
            "message": locked,
            "params": {"feature": "sample.sample", "reason": "unavailable"},
        }
    }
    response = await client.post(SAMPLE_PATH, params={"outcome": "message"})
    assert response.status_code == 400
    assert response.json() == {
        "error": {"code": "x.sample.sample", "message": message, "params": {}}
    }


async def test_feature_failure_isolated_and_auth_connection_released(
    app: FastAPI,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    connections = set()
    observed_users = []

    def checkout(connection, record, proxy) -> None:
        connections.add(connection)

    def checkin(connection, record) -> None:
        connections.remove(connection)

    class Broken(SampleExtension):
        async def startup(self, core: Core) -> None:
            async with core.session_factory() as session:
                engine = session.bind
            assert isinstance(engine, AsyncEngine)
            event.listen(engine.sync_engine, "checkout", checkout)
            event.listen(engine.sync_engine, "checkin", checkin)

        async def feature_states(self, user: UUID) -> dict[str, FeatureState]:
            assert not connections
            observed_users.append(user)
            raise RuntimeError("invented private marker")

    class Healthy(SampleExtension):
        name = "healthy"

        async def feature_states(self, user: UUID) -> dict[str, FeatureState]:
            assert not connections
            observed_users.append(user)
            return {"sample": Trial(remaining=1, limits={"example": [True, None]})}

    class Entry:
        def __init__(self, extension: type[SampleExtension]) -> None:
            self.extension = extension

        def load(self) -> type[SampleExtension]:
            return self.extension

    monkeypatch.setattr(
        loader, "entry_points", lambda **_: [Entry(Broken), Entry(Healthy)]
    )
    user = await account_factory()
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            await login(client, user.email)
            response = await client.get("/api/features")
    assert response.status_code == 200
    assert response.json() == {
        "sample.sample": {"state": "locked", "reason": "unavailable"},
        "healthy.sample": {
            "state": "trial",
            "remaining": 1,
            "limits": {"example": [True, None]},
        },
    }
    assert observed_users == [user.id, user.id]
    assert "Extension sample feature_states failed (class=RuntimeError)" in caplog.text
    assert "invented private marker" not in caplog.text
