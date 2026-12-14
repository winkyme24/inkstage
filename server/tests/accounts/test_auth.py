import asyncio
import json
from datetime import timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.identity.routes import COOKIE_NAME
from app.core.permissions import Role
from app.core.security import token_digest
from app.db.base import utc_now
from app.db.models.accounts import LoginSession, Status, User
from app.db.session import make_session_factory
from app.services.accounts import reset_password, set_role, set_status
from tests.async_wait import active_timeout

from .conftest import SAMPLE_PASSWORD, AccountFactory


async def login(
    client: AsyncClient, email: str, password: str = SAMPLE_PASSWORD
) -> None:
    response = await client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text


async def test_auth_rejects_unpaired_surrogates(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    user = await account_factory()
    await login(client, user.email)
    malformed = "Invented\ud800sample"
    for path, body in (
        ("/api/auth/login", {"email": user.email, "password": malformed}),
        (
            "/api/auth/password",
            {"current_password": malformed, "new_password": SAMPLE_PASSWORD},
        ),
        (
            "/api/auth/password",
            {"current_password": SAMPLE_PASSWORD, "new_password": malformed},
        ),
    ):
        response = await client.post(
            path, content=json.dumps(body), headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_failed"


@pytest.mark.parametrize("change", [False, True])
async def test_auth_refuses_password_changed_during_verification(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
    change: bool,
) -> None:
    user = await account_factory()
    if change:
        await login(client, user.email)
    passwords = app.state.passwords
    verify = passwords.verify
    replacement = await passwords.hash("Invented replacement password")

    async def verify_then_replace(hashed: str, password: str) -> bool:
        valid = await verify(hashed, password)
        assert valid
        async with app.state.write_session_factory.begin() as writer:
            current = await writer.get(User, user.id)
            assert current is not None
            current.password_hash = replacement
        return valid

    monkeypatch.setattr(passwords, "verify", verify_then_replace)
    if change:
        response = await client.post(
            "/api/auth/password",
            json={
                "current_password": SAMPLE_PASSWORD,
                "new_password": "Invented changed password",
            },
        )
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "auth.current_password_incorrect"
    else:
        response = await client.post(
            "/api/auth/login", json={"email": user.email, "password": SAMPLE_PASSWORD}
        )
        assert response.status_code == 401, response.text
        assert response.json()["error"]["code"] == "auth.invalid_credentials"
    async with app.state.session_factory() as session:
        current = await session.get(User, user.id)
        assert current is not None and current.password_hash == replacement


async def test_login_cookie_me_and_profile(
    client: AsyncClient, account_factory: AccountFactory, engine: AsyncEngine
) -> None:
    user = await account_factory(email="sample@example.test")
    response = await client.post(
        "/api/auth/login",
        json={
            "email": "SAMPLE@EXAMPLE.TEST",
            "password": SAMPLE_PASSWORD,
        },
    )
    assert response.status_code == 200
    header = response.headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=lax" in header
    assert "max-age=2592000" in header
    token = client.cookies[COOKIE_NAME]
    assert len(token) == 43
    async with make_session_factory(engine)() as session:
        row = await session.scalar(select(LoginSession))
        assert row.token_hash == token_digest(token)
        assert row.token_hash != token
    profile = (await client.get("/api/auth/me")).json()
    assert set(profile) == {
        "id",
        "email",
        "display_name",
        "role",
        "locale",
        "must_change_password",
    }
    assert profile["id"] == str(user.id)
    updated = await client.patch(
        "/api/me", json={"display_name": "New sample", "locale": "zh-CN"}
    )
    assert updated.json()["display_name"] == "New sample"
    assert updated.json()["locale"] == "zh-CN"
    forbidden = await client.patch("/api/me", json={"role": "admin"})
    assert forbidden.status_code == 422
    assert forbidden.json()["error"]["message"] == "请求无效。"


async def test_identical_login_errors(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    await account_factory(email="active@example.test")
    await account_factory(email="disabled@example.test", status=Status.DISABLED)
    bodies = []
    for email, password in [
        ("missing@example.test", SAMPLE_PASSWORD),
        ("active@example.test", "wrong"),
        ("disabled@example.test", SAMPLE_PASSWORD),
    ]:
        response = await client.post(
            "/api/auth/login", json={"email": email, "password": password}
        )
        assert response.status_code == 401
        bodies.append(response.json())
        assert "set-cookie" not in response.headers
    assert bodies[0] == bodies[1] == bodies[2]
    assert bodies[0]["error"]["code"] == "auth.invalid_credentials"


async def test_secure_cookie_by_default(
    app: FastAPI, client: AsyncClient, account_factory: AccountFactory
) -> None:
    user = await account_factory()
    app.state.settings.cookie_secure = True
    response = await client.post(
        "/api/auth/login",
        json={
            "email": user.email,
            "password": SAMPLE_PASSWORD,
        },
    )
    assert "; Secure" in response.headers["set-cookie"]


@pytest.mark.parametrize(
    "path", ["/api/auth/me", "/api/me", "/api/auth/password", "/api/auth/logout"]
)
async def test_auth_required(client: AsyncClient, path: str) -> None:
    method = (
        "GET"
        if path.endswith("/me") and "/auth/" in path
        else ("PATCH" if path == "/api/me" else "POST")
    )
    response = await client.request(method, path, json={})
    assert response.status_code == 401


async def test_logout_revokes_only_current(
    client: AsyncClient, account_factory: AccountFactory, engine: AsyncEngine
) -> None:
    user = await account_factory()
    await login(client, user.email)
    first = client.cookies[COOKIE_NAME]
    await login(client, user.email)
    second = client.cookies[COOKIE_NAME]
    assert first != second
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert COOKIE_NAME not in client.cookies
    client.cookies.set(COOKIE_NAME, second)
    assert (await client.get("/api/auth/me")).status_code == 401
    client.cookies.set(COOKIE_NAME, first)
    assert (await client.get("/api/auth/me")).status_code == 200
    async with make_session_factory(engine)() as session:
        assert len(list((await session.scalars(select(LoginSession))).all())) == 1


async def test_password_change_keeps_current(
    client: AsyncClient, account_factory: AccountFactory, engine: AsyncEngine
) -> None:
    user = await account_factory(must_change=True)
    await login(client, user.email)
    first = client.cookies[COOKIE_NAME]
    client.cookies.clear()
    await login(client, user.email)
    second = client.cookies[COOKIE_NAME]
    bad = await client.post(
        "/api/auth/password",
        json={
            "current_password": "wrong",
            "new_password": "changed-sample-123",
        },
    )
    assert bad.status_code == 403
    assert bad.json()["error"]["code"] == "auth.current_password_incorrect"
    short = await client.post(
        "/api/auth/password",
        json={
            "current_password": SAMPLE_PASSWORD,
            "new_password": "short",
        },
    )
    assert short.status_code == 422
    response = await client.post(
        "/api/auth/password",
        json={
            "current_password": SAMPLE_PASSWORD,
            "new_password": "changed-sample-123",
        },
    )
    assert response.status_code == 204
    assert (await client.get("/api/auth/me")).json()["must_change_password"] is False
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, first)
    assert (await client.get("/api/auth/me")).status_code == 401
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, second)
    assert (await client.get("/api/auth/me")).status_code == 200
    async with make_session_factory(engine)() as session:
        persisted = await session.get(User, user.id)
        assert not persisted.must_change_password


async def test_expired_or_malformed_session(
    client: AsyncClient, account_factory: AccountFactory, engine: AsyncEngine
) -> None:
    user = await account_factory()
    await login(client, user.email)
    async with make_session_factory(engine).begin() as session:
        row = await session.scalar(select(LoginSession))
        row.expires_at = utc_now() - timedelta(seconds=1)
    assert (await client.get("/api/auth/me")).status_code == 401
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, "invalid-token")
    assert (await client.get("/api/auth/me")).status_code == 401


@pytest.mark.parametrize("action", ["reset", "disable", "role"])
async def test_management_revokes_all_sessions(
    action: str,
    client: AsyncClient,
    app: FastAPI,
    account_factory: AccountFactory,
    engine: AsyncEngine,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    async with make_session_factory(engine).begin() as session:
        target = await session.get(User, user.id)
        if action == "reset":
            await reset_password(
                session, app.state.passwords, target, "reset-sample-123"
            )
        elif action == "disable":
            await set_status(session, target, Status.DISABLED)
        else:
            await set_role(session, target, Role.OPERATOR)
    assert (await client.get("/api/auth/me")).status_code == 401
    async with make_session_factory(engine)() as session:
        assert list((await session.scalars(select(LoginSession))).all()) == []


async def test_disabled_user_even_if_session_still_exists(
    client: AsyncClient, account_factory: AccountFactory, engine: AsyncEngine
) -> None:
    user = await account_factory()
    await login(client, user.email)
    async with make_session_factory(engine).begin() as session:
        target = await session.get(User, user.id)
        target.status = Status.DISABLED
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_origin_and_password_gate(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    user = await account_factory(must_change=True)
    response = await client.post(
        "/api/auth/login",
        headers={"Origin": "https://untrusted.test"},
        json={"email": user.email, "password": SAMPLE_PASSWORD},
    )
    assert response.status_code == 403
    await login(client, user.email)
    assert (await client.get("/api/auth/me")).status_code == 200
    for method, path in [
        ("GET", "/api/health"),
        ("GET", "/docs"),
        ("GET", "/redoc"),
        ("GET", "/openapi.json"),
        ("PATCH", "/api/me"),
        ("POST", "/api/auth/login"),
    ]:
        denied = await client.request(method, path, json={})
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "auth.password_change_required"
    assert (
        await client.post(
            "/api/auth/logout", headers={"Origin": "http://127.0.0.1:8000"}
        )
    ).status_code == 204


async def test_locale_prefers_account(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    user = await account_factory(locale="zh-CN")
    await login(client, user.email)
    response = await client.post(
        "/api/auth/password",
        headers={"Accept-Language": "en"},
        json={
            "current_password": "wrong",
            "new_password": "changed-sample-123",
        },
    )
    assert response.json()["error"]["message"] == "当前密码不正确。"


async def test_login_lockout_and_release(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(app.state.login_throttle, "clock", lambda: clock[0])
    user = await account_factory()
    for _ in range(app.state.settings.login_max_failures):
        response = await client.post(
            "/api/auth/login", json={"email": user.email, "password": "wrong"}
        )
        assert response.status_code == 401
    blocked = await client.post(
        "/api/auth/login",
        json={"email": user.email.upper(), "password": SAMPLE_PASSWORD},
    )
    assert blocked.status_code == 401
    clock[0] += 901
    await login(client, user.email)


async def test_password_failures_share_login_limit(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    verify = app.state.passwords.verify
    calls = 0

    async def count_verifications(hashed: str, password: str) -> bool:
        nonlocal calls
        calls += 1
        return await verify(hashed, password)

    monkeypatch.setattr(app.state.passwords, "verify", count_verifications)
    maximum = app.state.settings.login_max_failures
    for _ in range(maximum - 1):
        response = await client.post(
            "/api/auth/password",
            json={
                "current_password": "wrong",
                "new_password": "changed-sample-123",
            },
        )
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "auth.current_password_incorrect"

    data = {"email": user.email.upper(), "password": "wrong"}
    assert (await client.post("/api/auth/login", json=data)).status_code == 401
    data["password"] = SAMPLE_PASSWORD
    assert (await client.post("/api/auth/login", json=data)).status_code == 401
    blocked = await client.post(
        "/api/auth/password",
        json={
            "current_password": SAMPLE_PASSWORD,
            "new_password": "changed-sample-123",
        },
    )
    assert blocked.status_code == 403
    assert calls == maximum
    assert (await client.get("/api/auth/me")).status_code == 200


async def test_different_emails_verify_concurrently(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = await account_factory(), await account_factory()
    entered = asyncio.Event()
    hashes: set[str] = set()

    async def verify(hashed: str, password: str) -> bool:
        hashes.add(hashed)
        if len(hashes) == 2:
            entered.set()
        await entered.wait()
        return False

    monkeypatch.setattr(app.state.passwords, "verify", verify)
    async with active_timeout(5):
        await asyncio.gather(
            *(
                client.post(
                    "/api/auth/login",
                    json={
                        "email": user.email,
                        "password": "wrong",
                    },
                )
                for user in (first, second)
            )
        )
    assert hashes == {first.password_hash, second.password_hash}


async def test_simultaneous_sign_ins_create_independent_sessions(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await account_factory()
    verify = app.state.passwords.verify
    both_verifying = asyncio.Barrier(2)

    async def verify_together(hashed: str, password: str) -> bool:
        valid = await verify(hashed, password)
        # Both requests must have read the account before either can write.
        await both_verifying.wait()
        return valid

    monkeypatch.setattr(app.state.passwords, "verify", verify_together)
    data = {"email": user.email, "password": SAMPLE_PASSWORD}
    async with active_timeout(15):
        first, second = await asyncio.gather(
            client.post("/api/auth/login", json=data),
            client.post("/api/auth/login", json=data),
        )

    assert [first.status_code, second.status_code] == [200, 200]
    first_token = first.cookies[COOKIE_NAME]
    second_token = second.cookies[COOKIE_NAME]
    assert first_token != second_token
    first_cookie = {"Cookie": f"{COOKIE_NAME}={first_token}"}
    second_cookie = {"Cookie": f"{COOKIE_NAME}={second_token}"}
    path = "/api/auth/me"
    assert (await client.get(path, headers=first_cookie)).json()["id"] == str(user.id)
    assert (await client.get(path, headers=second_cookie)).json()["id"] == str(user.id)
    assert (
        await client.post("/api/auth/logout", headers=first_cookie)
    ).status_code == 204
    assert (await client.get(path, headers=first_cookie)).status_code == 401
    assert (await client.get(path, headers=second_cookie)).status_code == 200


async def test_same_email_concurrent_attempts_stop_at_cap(
    app: FastAPI,
    client: AsyncClient,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await account_factory()
    maximum = app.state.settings.login_max_failures
    at_cap = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def verify(hashed: str, password: str) -> bool:
        nonlocal calls
        calls += 1
        if calls == maximum:
            at_cap.set()
        await release.wait()
        return False

    monkeypatch.setattr(app.state.passwords, "verify", verify)
    data = {"email": user.email, "password": "wrong"}
    async with asyncio.TaskGroup() as group:
        attempts = [
            group.create_task(client.post("/api/auth/login", json=data))
            for _ in range(maximum)
        ]
        try:
            async with active_timeout(5):
                await at_cap.wait()
                refused = await asyncio.gather(
                    *(client.post("/api/auth/login", json=data) for _ in range(2))
                )
                assert all(response.status_code == 401 for response in refused)
                assert calls == maximum
        finally:
            release.set()
    assert all(attempt.result().status_code == 401 for attempt in attempts)
