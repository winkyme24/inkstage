import asyncio
import json
import logging
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.identity.routes import COOKIE_NAME
from app.core.permissions import Role
from app.db.models.accounts import LoginSession, Status, User
from app.db.models.audit import AuditLog
from app.db.session import make_session_factory
from app.main import create_app
from tests.accounts.conftest import SAMPLE_PASSWORD, AccountFactory
from tests.accounts.test_auth import login
from tests.async_wait import wait_with_active_timeout

SETUP_TOKEN = "invented-current-start-token-for-tests"
BODY = {
    "token": SETUP_TOKEN,
    "email": "  Sample-Admin@Example.Test ",
    "password": SAMPLE_PASSWORD,
    "display_name": "Sample Admin",
    "locale": "zh-CN",
}


@pytest.fixture
def enabled_setup(settings: Settings) -> None:
    settings.setup_token = SETUP_TOKEN


@pytest.mark.parametrize("field", ["password", "token", "display_name"])
async def test_setup_rejects_unpaired_surrogates(
    enabled_setup: None, client: AsyncClient, field: str
) -> None:
    response = await client.post(
        "/api/setup",
        content=json.dumps({**BODY, field: "Invented\udfffSample"}),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"


async def test_setup_creates_admin_audits_and_signs_in(
    enabled_setup: None,
    client: AsyncClient,
    engine: AsyncEngine,
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    assert (await client.get("/api/meta")).json()["network_password"] is False

    created = await client.post(
        "/api/setup", json=BODY, headers={"Origin": "http://127.0.0.1:8000"}
    )
    assert created.status_code == 201, created.text
    assert created.json() == {
        "id": created.json()["id"],
        "email": "sample-admin@example.test",
        "display_name": "Sample Admin",
        "role": "admin",
        "locale": "zh-CN",
        "must_change_password": False,
    }
    cookie = created.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE_NAME}=")
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
    assert (await client.get("/api/auth/me")).json() == created.json()
    assert (await client.get("/api/meta")).json()["network_password"] is False
    repeated = await client.post("/api/setup", json=BODY)
    assert repeated.status_code == 404
    assert repeated.json()["error"]["code"] == "not_found"

    async with make_session_factory(engine)() as session:
        user = (await session.scalars(select(User))).one()
        assert user.status == Status.ACTIVE
        audit = (await session.scalars(select(AuditLog))).one()
        assert audit.actor_id is None
        assert audit.actor_role == "system"
        assert audit.action == "user.created"
        assert audit.target_type == "user"
        assert audit.target_id == user.id
        assert audit.details == {
            "fields": ["email", "role", "display_name", "must_change_password"]
        }
        assert (await session.scalars(select(LoginSession))).one().user_id == user.id
    assert (await client.post("/api/auth/logout")).status_code == 204
    await login(client, user.email)
    for secret in (SETUP_TOKEN, SAMPLE_PASSWORD):
        assert secret not in created.text + repeated.text + caplog.text + str(
            audit.details
        )
        assert secret not in repr(settings) + settings.model_dump_json()


async def test_setup_requires_configured_token(
    client: AsyncClient, settings: Settings
) -> None:
    settings.setup_token = None
    assert (await client.get("/api/meta")).json()["network_password"] is False
    response = await client.post("/api/setup", json={})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_metadata_does_not_reveal_setup_token_configuration(
    client: AsyncClient, settings: Settings
) -> None:
    settings.setup_token = None
    without_token = await client.get("/api/meta")
    settings.setup_token = SETUP_TOKEN
    with_token = await client.get("/api/meta")
    assert without_token.status_code == with_token.status_code == 200
    assert without_token.json() == with_token.json()
    assert with_token.json()["network_password"] is False


@pytest.mark.parametrize("status", [Status.ACTIVE, Status.DISABLED])
async def test_setup_unavailable_with_only_a_user(
    status: Status,
    enabled_setup: None,
    account_factory: AccountFactory,
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await account_factory(Role.USER, status=status, must_change=True)
    if status == Status.ACTIVE:
        await login(client, user.email)
    assert (await client.get("/api/meta")).json()["network_password"] is False
    writer = Mock()
    monkeypatch.setattr(app.state, "write_session_factory", writer)
    response = await client.post("/api/setup", json=BODY)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    writer.begin.assert_not_called()


@pytest.mark.parametrize(
    ("token", "status", "code"),
    [
        ("invented-wrong-token", 403, "setup.token_expired"),
        ("令牌", 403, "setup.token_expired"),
        (None, 422, "validation_failed"),
        ("", 422, "validation_failed"),
    ],
)
async def test_rejected_tokens_are_safe_and_never_hash(
    token: str | None,
    status: int,
    code: str,
    enabled_setup: None,
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    hash_password = AsyncMock(side_effect=AssertionError("unexpected password hash"))
    monkeypatch.setattr(app.state.passwords, "hash", hash_password)
    writer = Mock()
    monkeypatch.setattr(app.state, "write_session_factory", writer)
    body = BODY.copy()
    if token is None:
        body.pop("token")
    else:
        body["token"] = token
    rejected = await client.post("/api/setup", json=body)
    assert rejected.status_code == status
    assert rejected.json()["error"]["code"] == code
    hash_password.assert_not_awaited()
    writer.begin.assert_not_called()
    assert (await client.get("/api/meta")).json()["network_password"] is False
    for secret in (token, SETUP_TOKEN, SAMPLE_PASSWORD):
        if secret:
            assert secret not in rejected.text + caplog.text


async def test_setup_refuses_token_from_earlier_start(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous_token = "invented-previous-start-token-for-tests"
    monkeypatch.setenv("INKSTAGE_SETUP_TOKEN", previous_token)
    previous = create_app(
        settings.model_copy(
            update={"setup_token": Settings(_env_file=None).setup_token}
        )
    )
    async with previous.router.lifespan_context(previous):
        assert previous.state.settings.setup_token == previous_token
    monkeypatch.setenv("INKSTAGE_SETUP_TOKEN", SETUP_TOKEN)
    restarted = create_app(
        settings.model_copy(
            update={"setup_token": Settings(_env_file=None).setup_token}
        )
    )
    async with (
        restarted.router.lifespan_context(restarted),
        AsyncClient(
            transport=ASGITransport(app=restarted),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client,
    ):
        old = await client.post(
            "/api/setup",
            json=BODY | {"token": previous_token},
            headers={"Accept-Language": "zh-CN"},
        )
        assert old.status_code == 403
        assert old.json()["error"]["code"] == "setup.token_expired"
        assert "此设置链接对本次启动无效。" in old.json()["error"]["message"]
        old_in_english = await client.post(
            "/api/setup",
            json=BODY | {"token": previous_token},
            headers={"Accept-Language": "en"},
        )
        assert old_in_english.status_code == 403
        assert (
            "This setup link does not work for the current start."
            in (old_in_english.json()["error"]["message"])
        )
        assert (await client.post("/api/setup", json=BODY)).status_code == 201


@pytest.mark.parametrize("password", ["x" * 9, "x" * 1025, "sample\x00pass"])
async def test_setup_applies_cli_password_validation(
    password: str, enabled_setup: None, client: AsyncClient
) -> None:
    response = await client.post("/api/setup", json=BODY | {"password": password})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_failed"
    assert error["params"]["errors"][0]["field"] == "body.password"
    assert (await client.get("/api/meta")).json()["network_password"] is False


@pytest.mark.parametrize("public_url", [None, "https://inkstage.example"])
async def test_setup_checks_origin(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, public_url: str | None
) -> None:
    origin = public_url or "http://127.0.0.1:8000"
    monkeypatch.delenv("INKSTAGE_PUBLIC_URL", raising=False)
    if public_url:
        monkeypatch.setenv("INKSTAGE_PUBLIC_URL", public_url)
    monkeypatch.delenv("INKSTAGE_ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("INKSTAGE_COOKIE_SECURE", raising=False)
    configured = Settings(
        _env_file=None,
        setup_token=SETUP_TOKEN,
        **settings.model_dump(
            exclude={"public_url", "allowed_origins", "cookie_secure"}
        ),
    )
    configured.local_network = public_url is not None
    app = create_app(configured)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url=origin) as client,
    ):
        denied = await client.post(
            "/api/setup", json=BODY, headers={"Origin": "https://elsewhere.example"}
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "auth.origin_not_allowed"
        same_origin = await client.post(
            "/api/setup", json=BODY, headers={"Origin": origin}
        )
        if public_url is None:
            assert same_origin.status_code == 403
            assert same_origin.json()["error"]["code"] == "auth.origin_not_allowed"
            assert (await client.get("/api/meta")).json()["network_password"] is False
        else:
            assert same_origin.status_code == 201
            assert "; Secure" in same_origin.headers["set-cookie"]


async def test_concurrent_setup_creates_one_admin_audit_and_session(
    enabled_setup: None,
    client: AsyncClient,
    engine: AsyncEngine,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if engine.dialect.name == "postgresql":
        # Force both writers past the existence checks before either can insert.
        at_hash = asyncio.Barrier(2)
        original_hash = app.state.passwords.hash

        async def hash_after_both_checks(password: str) -> str:
            await wait_with_active_timeout(at_hash.wait(), 10)
            return await original_hash(password)

        monkeypatch.setattr(app.state.passwords, "hash", hash_after_both_checks)

    client.cookies.set(COOKIE_NAME, "a" * 43)
    results = await asyncio.gather(
        client.post("/api/setup", json=BODY),
        client.post("/api/setup", json=BODY | {"email": "second@example.test"}),
    )
    assert sorted(response.status_code for response in results) == [201, 404]
    rejected = next(response for response in results if response.status_code == 404)
    assert rejected.json()["error"]["code"] == "not_found"
    assert "set-cookie" not in rejected.headers
    async with make_session_factory(engine)() as session:
        assert (await session.scalars(select(User))).one().role == Role.ADMIN
        assert (await session.scalars(select(AuditLog))).one().action == "user.created"
        (await session.scalars(select(LoginSession))).one()
