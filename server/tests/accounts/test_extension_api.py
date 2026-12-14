from importlib.metadata import EntryPoint
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine

from app.extensions import Core, FeatureState, Trial, loader
from tests.extension_sample import (
    SampleExtension,
    SampleIdentity,
    SampleIdentityExtension,
)
from tests.test_extension_loader import install

from .conftest import AccountFactory
from .test_auth import login

SAMPLE_PATH = "/api/x/sample/api/auth/me"


@pytest.fixture
def installed_sample(replace_extension_entry_points: pytest.MonkeyPatch) -> None:
    def discover(*, group: str) -> tuple[EntryPoint, ...]:
        assert group == "inkstage.extensions"
        return (EntryPoint("sample", "tests.extension_sample:SampleExtension", group),)

    replace_extension_entry_points.setattr(loader, "entry_points", discover)


@pytest.mark.usefixtures("replace_extension_entry_points")
async def test_surface_without_extensions(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    for path in ("/api/extensions", "/api/features"):
        assert (await client.get(path)).status_code == 401
    await login(client, (await account_factory()).email)
    assert [
        item
        for item in (await client.get("/api/extensions")).json()
        if item["name"] != "test_identity"
    ] == []
    assert (await client.get("/api/features")).json() == {}
    assert (await client.post(SAMPLE_PATH)).status_code == 404


async def test_alternate_identity_serves_core_routes(
    app: FastAPI,
    account_factory: AccountFactory,
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> None:
    user = await account_factory(locale="zh-CN")
    other = await account_factory()
    identity = SampleIdentity(user)
    install(replace_extension_entry_points, SampleIdentityExtension(identity))
    assert "/api/local/session" in app.openapi()["paths"]

    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client:
            assert (await client.get("/api/projects")).status_code == 401
            signed_in = {"x-test-session": "sample", "Accept-Language": "en"}
            before = identity.lookups
            cross_site = await client.get(
                "/api/current-user",
                headers={**signed_in, "Sec-Fetch-Site": "cross-site"},
            )
            assert cross_site.status_code == 403
            assert identity.lookups == before
            assert (await client.get("/api/current-user")).status_code == 401
            profile = await client.get("/api/current-user", headers=signed_in)
            assert profile.json() == {
                "id": str(user.id),
                "display_name": user.display_name,
                "locale": "zh-CN",
                "password_change_required": False,
                "first_run": False,
                "start_password_set": False,
            }
            before = identity.lookups
            assert (
                await client.get("/api/projects", headers=signed_in)
            ).status_code == 200
            assert identity.lookups == before + 1
            created = await client.post(
                "/api/projects",
                headers=signed_in,
                json={"name": "Sample project", "writing_language": "en"},
            )
            assert created.status_code == 201
            path = f"/api/projects/{created.json()['id']}"
            assert (await client.get(path, headers=signed_in)).status_code == 200
            identity.user = other
            assert (await client.get(path, headers=signed_in)).status_code == 404
            identity.user = user

            response = await client.post(
                SAMPLE_PATH, headers=signed_in, params={"outcome": "message"}
            )
            assert response.json()["error"]["message"] == "示例消息。"
            response = await client.post(
                SAMPLE_PATH, headers={**signed_in, "Origin": "http://other.test"}
            )
            assert response.json()["error"]["code"] == "auth.origin_not_allowed"
            response = await client.post(
                SAMPLE_PATH, headers={"x-test-session": "blocked"}
            )
            assert response.json()["error"]["code"] == "auth.password_change_required"

            for method, path in (
                ("POST", "/api/setup"),
                ("PATCH", "/api/me"),
                ("POST", "/api/auth/login"),
                ("GET", "/api/auth/me"),
                ("POST", "/api/auth/logout"),
                ("POST", "/api/auth/password"),
                ("POST", "/api/local/session"),
            ):
                assert path not in app.openapi()["paths"]
                assert (await client.request(method, path)).status_code == 404
            assert (await client.post("/api/auth/sample-session")).status_code == 200

    assert "/api/local/session" in app.openapi()["paths"]
    assert "/api/auth/sample-session" not in app.openapi()["paths"]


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
    response = await client.post(
        SAMPLE_PATH, headers={"Origin": "http://127.0.0.1:8000"}
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert [
        item
        for item in (await client.get("/api/extensions")).json()
        if item["name"] != "test_identity"
    ] == [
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
    replace_extension_entry_points: pytest.MonkeyPatch,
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

    replace_extension_entry_points.setattr(
        loader, "entry_points", lambda **_: [Entry(Broken), Entry(Healthy)]
    )
    user = await account_factory()
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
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
