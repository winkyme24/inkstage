import asyncio
from pathlib import Path
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Cookies
from pydantic import HttpUrl
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.identity import local
from app.core.permissions import Role
from app.db.models import AuditLog, LoginSession, User
from app.db.session import make_session_factory, make_write_session_factory
from app.main import create_app
from tests.conftest import migrate

from .conftest import SAMPLE_PASSWORD, AccountFactory

ORIGIN = "http://127.0.0.1:8000"
KEY = local.SESSION_KEY_HEADER


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings, extensions=())


async def exchange(client: AsyncClient, app: FastAPI) -> str:
    token = app.state.identity.issue_handoff()
    result = await client.post("/api/local/session", json={"token": token})
    assert result.status_code == 200, result.text
    key = result.json()["session_key"]
    assert isinstance(key, str)
    assert "HttpOnly" in result.headers["set-cookie"]
    assert "SameSite=strict" in result.headers["set-cookie"]
    client.headers[KEY] = key
    return key


async def test_cookie_and_key_gate_requests_and_downloads(
    client: AsyncClient, app: FastAPI, engine: AsyncEngine
) -> None:
    assert (await client.get("/api/projects")).status_code == 401
    assert (await client.post("/api/auth/login", json={})).status_code == 404
    key = await exchange(client, app)
    projects = await client.post(
        "/api/projects", json={"name": "Sample", "writing_language": "en"}
    )
    assert projects.status_code == 201
    export = f"/api/projects/{projects.json()['id']}/export"
    assert (await client.get(export, params={"format": "bundle"})).status_code == 403
    ticket = await client.post(export + "/ticket", json={"query": "format=bundle"})
    assert ticket.status_code == 201
    without_key = {
        name: value for name, value in client.headers.items() if name != KEY.lower()
    }
    cookie = dict(client.cookies)
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url=ORIGIN,
        headers=without_key,
        cookies=cookie,
    ) as same_site:
        origin = {"Sec-Fetch-Site": "same-site"}
        refused = await same_site.get("/api/projects", headers=origin)
        assert refused.status_code == 401
        assert "access-control-allow-origin" not in refused.headers
        assert (
            await same_site.post(export + "/ticket", json={"query": "format=bundle"})
        ).status_code == 401
        value = ticket.json()["ticket"]
        assert (
            await same_site.get("/api/projects", params={"ticket": value})
        ).status_code == 401
        params = {"ticket": value, "format": "bundle"}
        assert (await same_site.get(export, params=params)).status_code == 200
        assert (await same_site.get(export, params=params)).status_code == 401
    client.cookies.clear()
    assert (await client.get("/api/projects")).status_code == 401
    async with make_session_factory(engine)() as session:
        login = (await session.scalars(select(LoginSession))).one()
        assert login.token_hash not in cookie.values()
        assert login.key_hash != key and login.key_hash is not None


async def test_origin_replay_expiry_and_instance_binding(
    client: AsyncClient,
    app: FastAPI,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 100
    monkeypatch.setattr(local, "monotonic", lambda: now)
    identity = app.state.identity
    token = identity.issue_handoff()
    alien = local.LocalOwner(settings).issue_handoff()
    assert (
        await client.post("/api/local/session", json={"token": alien})
    ).status_code == 401
    denied = await client.post(
        "/api/local/session", json={"token": token}, headers={"Origin": ORIGIN + "1"}
    )
    assert denied.status_code == 403
    good = await client.post("/api/local/session", json={"token": token})
    assert good.status_code == 200
    assert (
        await client.post("/api/local/session", json={"token": token})
    ).status_code == 401
    expired = identity.issue_handoff()
    now += 121
    assert (
        await client.post("/api/local/session", json={"token": expired})
    ).status_code == 401


async def test_lock_retires_the_session_and_allows_password_unlock(
    client: AsyncClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 100
    monkeypatch.setattr(local, "monotonic", lambda: now)
    old_key = await exchange(client, app)
    assert (await client.delete("/api/local/session")).status_code == 422
    assert (await client.get("/api/current-user")).status_code == 200
    assert (
        await client.put("/api/local/password", json={"new_password": SAMPLE_PASSWORD})
    ).status_code == 200
    old_cookie = client.cookies.get(app.state.identity.cookie_name)
    assert old_cookie
    assert (
        await client.delete("/api/local/session", headers={KEY: ""})
    ).status_code == 401
    assert (
        await client.delete("/api/local/session", headers={"Origin": "null"})
    ).status_code == 403
    locked = await client.delete("/api/local/session")
    assert locked.status_code == 200
    assert locked.headers["cache-control"] == "no-store"
    challenge = locked.json()["challenge"]
    assert (
        await client.get(
            "/api/current-user",
            headers={
                KEY: old_key,
                "Cookie": f"{app.state.identity.cookie_name}={old_cookie}",
            },
        )
    ).status_code == 401
    now += 121
    assert (
        await client.post(
            "/api/local/session/password", json={"password": SAMPLE_PASSWORD}
        )
    ).status_code == 401
    unlock = {"challenge": challenge, "password": SAMPLE_PASSWORD}
    assert (
        await client.post(
            "/api/local/session/password", json=unlock, headers={"Origin": "null"}
        )
    ).status_code == 403
    opened = await client.post("/api/local/session/password", json=unlock)
    assert opened.status_code == 200
    assert (
        await client.post("/api/local/session/password", json=unlock)
    ).status_code == 401
    client.headers[KEY] = opened.json()["session_key"]
    assert (await client.get("/api/current-user")).status_code == 200


@pytest.mark.parametrize("many, pending", [(False, False), (True, False), (True, True)])
async def test_existing_administrator_becomes_owner(
    many: bool,
    pending: bool,
    app: FastAPI,
    account_factory: AccountFactory,
    engine: AsyncEngine,
) -> None:
    owner = await account_factory(Role.ADMIN, must_change=pending)
    if many:
        await account_factory()
    async with app.router.lifespan_context(app):
        identity = app.state.identity
        assert identity.hidden_accounts == int(many)
        token = identity.issue_handoff()
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
        ) as browser:
            start = await browser.post("/api/local/session", json={"token": token})
            assert start.status_code == 200
            assert "set-cookie" not in start.headers
            assert start.json()["show_adopted_password"] is True
            unlock = {
                "challenge": start.json()["challenge"],
                "password": SAMPLE_PASSWORD,
            }
            denied = await browser.post(
                "/api/local/session/password", headers={"Origin": "null"}, json=unlock
            )
            assert denied.status_code == 403
            opened = await browser.post("/api/local/session/password", json=unlock)
            assert opened.status_code == 200
            browser.headers[KEY] = opened.json()["session_key"]
            profile = (await browser.get("/api/current-user")).json()
            assert UUID(profile["id"]) == owner.id
            assert profile["password_change_required"] == pending
            later = await browser.post(
                "/api/local/session", json={"token": identity.issue_handoff()}
            )
            assert later.json()["show_adopted_password"] is False
            response = await browser.get("/api/projects")
            assert response.status_code == (403 if pending else 200)
            if pending:
                changed = await browser.put(
                    "/api/local/password",
                    json={
                        "current_password": SAMPLE_PASSWORD,
                        "new_password": "invented-new-password",
                    },
                )
                assert changed.status_code == 200
                assert (await browser.get("/api/projects")).status_code == 200
    async with make_session_factory(engine)() as session:
        assert len((await session.scalars(select(User))).all()) == (2 if many else 1)


async def test_password_actions_revoke_other_sessions_and_audit(
    client: AsyncClient, app: FastAPI, engine: AsyncEngine
) -> None:
    await exchange(client, app)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as other:
        await exchange(other, app)
        response = await client.put(
            "/api/local/password", json={"new_password": SAMPLE_PASSWORD}
        )
        assert response.status_code == 200, response.text
        assert (await other.get("/api/projects")).status_code == 401
        identity = app.state.identity
        start = await other.post(
            "/api/local/session", json={"token": identity.issue_handoff()}
        )
        challenge = start.json()["challenge"]
        for _ in range(5):
            result = await other.post(
                "/api/local/session/password",
                json={"challenge": challenge, "password": "wrong"},
            )
            assert result.status_code == 401
        limited = await other.post(
            "/api/local/session/password",
            json={"challenge": challenge, "password": SAMPLE_PASSWORD},
        )
        assert limited.status_code == 429
        app.state.login_throttle.attempts.clear()
        removed = await client.put(
            "/api/local/password", json={"current_password": SAMPLE_PASSWORD}
        )
        assert removed.status_code == 200
        assert await exchange(other, app)
    async with make_session_factory(engine)() as session:
        entries = (
            await session.scalars(select(AuditLog).order_by(AuditLog.created_at))
        ).all()
        assert [row.action for row in entries] == [
            "local.password_set",
            "local.password_removed",
        ]
        assert all(row.actor_id == app.state.identity.owner_id for row in entries)


@pytest.mark.parametrize("with_url", [False, True])
async def test_network_requires_url_and_password(
    settings: Settings, engine: AsyncEngine, with_url: bool
) -> None:
    settings.local_network = True
    if with_url:
        settings.public_url = HttpUrl("https://inkstage.example")
    identity = local.LocalOwner(settings)
    reason = "network_password" if with_url else "network_public_url"
    with pytest.raises(local.LocalStartupError, match=reason):
        await identity.initialize(make_write_session_factory(engine))


async def test_password_protects_network_listener_and_start_is_audited(
    settings: Settings, engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    owner = await account_factory(Role.ADMIN)
    settings.local_network = True
    settings.public_url = HttpUrl("https://inkstage.example")
    settings.allowed_origins = ("https://inkstage.example",)
    settings.cookie_secure = True
    app = create_app(settings, extensions=())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="https://inkstage.example",
            headers={"Origin": "https://inkstage.example"},
        ) as browser,
    ):
        response = await browser.post(
            "/api/local/session/password", json={"password": SAMPLE_PASSWORD}
        )
        assert response.status_code == 200
        browser.headers[KEY] = response.json()["session_key"]
        profile = await browser.get("/api/current-user")
        assert profile.json()["id"] == str(owner.id)
        attempted = await browser.put(
            "/api/local/password", json={"current_password": SAMPLE_PASSWORD}
        )
        assert attempted.status_code == 422
    async with app.router.lifespan_context(app):
        pass
    async with make_session_factory(engine)() as session:
        entries = (await session.scalars(select(AuditLog))).all()
        assert [entry.action for entry in entries] == ["local.network_enabled"]


async def test_concurrent_owner_creation_and_distinct_installation_cookies(
    settings: Settings, engine: AsyncEngine, tmp_path: Path
) -> None:
    first, second = local.LocalOwner(settings), local.LocalOwner(settings)
    await asyncio.gather(
        first.initialize(make_write_session_factory(engine)),
        second.initialize(make_write_session_factory(engine)),
    )
    assert first.owner_id == second.owner_id
    assert first.cookie_name == second.cookie_name
    other_directory = settings.model_copy(update={"data_dir": tmp_path / "other"})
    other = local.LocalOwner(other_directory)
    await other.initialize(make_write_session_factory(engine))
    assert other.cookie_name != first.cookie_name


async def test_browser_keeps_two_local_installations_separate(
    client: AsyncClient, app: FastAPI, settings: Settings, tmp_path: Path
) -> None:
    data = tmp_path / "second"
    data.mkdir()
    db = f"sqlite+aiosqlite:///{(data / 'inkstage.db').as_posix()}"
    await asyncio.to_thread(migrate, db, data, upgrade=True)
    origin = "http://127.0.0.1:8001"
    second = create_app(
        settings.model_copy(
            update={
                "data_dir": data,
                "database_url": db,
                "public_url": HttpUrl(origin),
                "allowed_origins": (origin,),
            }
        ),
        extensions=(),
    )
    first_key = await exchange(client, app)
    async with (
        second.router.lifespan_context(second),
        AsyncClient(
            transport=ASGITransport(app=second),
            base_url=origin,
            headers={"Origin": origin},
            cookies=dict(client.cookies),
        ) as browser,
    ):
        assert (
            await browser.get("/api/current-user", headers={KEY: first_key})
        ).status_code == 401
        second_key = await exchange(browser, second)
        assert len(browser.cookies) == 2
        client.cookies.update(dict(browser.cookies))
        assert (await client.get("/api/current-user")).status_code == 200
        assert (
            await client.get("/api/current-user", headers={KEY: second_key})
        ).status_code == 401
        assert (await browser.get("/api/current-user")).status_code == 200


async def test_reopening_on_a_new_port_requires_a_new_session(
    settings: Settings, engine: AsyncEngine
) -> None:
    origins = (ORIGIN, "http://127.0.0.1:8001")
    cookies = Cookies()
    previous_key: str | None = None
    for origin in origins:
        app = create_app(
            settings.model_copy(
                update={"public_url": HttpUrl(origin), "allowed_origins": (origin,)}
            ),
            extensions=(),
        )
        async with (
            app.router.lifespan_context(app),
            AsyncClient(
                transport=ASGITransport(app=app),
                base_url=origin,
                headers={"Origin": origin},
                cookies=cookies,
            ) as browser,
        ):
            if previous_key is not None:
                assert (
                    await browser.get("/api/current-user", headers={KEY: previous_key})
                ).status_code == 401
            previous_key = await exchange(browser, app)
            assert (await browser.get("/api/current-user")).status_code == 200
            assert len(browser.cookies) == 1
            cookies = browser.cookies
