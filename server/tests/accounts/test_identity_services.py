from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.audit import ExtensionAudit, read_entries
from app.core.config import Settings
from app.core.errors import AppError
from app.core.identity import (
    create_session,
    create_user,
    lock_user,
    revoke_session,
    revoke_sessions,
    set_user_enabled,
)
from app.core.identity.local import LocalStartupError, prepare_owner
from app.core.security import token_digest
from app.db.base import utc_now
from app.db.models.accounts import LoginSession, Status, User
from app.db.session import make_session_factory, make_write_session_factory
from app.main import create_app
from tests.extension_sample import SampleIdentity, SampleIdentityExtension
from tests.test_extension_loader import install

pytestmark = pytest.mark.usefixtures("replace_extension_entry_points")


async def issue(session: AsyncSession, user_id: UUID, token: str) -> LoginSession:
    return await create_session(
        session,
        user_id,
        token_hash=token_digest(token),
        key_hash=token_digest("sample session key"),
        expires_at=utc_now() + timedelta(hours=1),
    )


async def test_manage_sessions_and_rollback_a_disable(engine: AsyncEngine) -> None:
    writer = make_write_session_factory(engine)
    async with writer.begin() as session:
        user = await create_user(session, display_name="Sample author", locale="zh-CN")
        other = await create_user(session, display_name="Other author", locale="en")
        assert user.id != other.id and user.locale == "zh-CN"
        first = await issue(session, user.id, "first")
        kept = await issue(session, user.id, "kept")
        third = await issue(session, user.id, "third")
        foreign = await issue(session, other.id, "foreign")

    async with writer.begin() as session:
        assert (await lock_user(session, user.id)).status == Status.ACTIVE
        await revoke_session(session, user.id, first.id)
        await revoke_session(session, user.id, foreign.id)
        assert set(await session.scalars(select(LoginSession.id))) == {
            kept.id,
            third.id,
            foreign.id,
        }
        await revoke_sessions(session, user.id, except_id=kept.id)
        assert set(await session.scalars(select(LoginSession.id))) == {
            kept.id,
            foreign.id,
        }
        await set_user_enabled(session, user.id, enabled=False)
        assert set(await session.scalars(select(LoginSession.id))) == {foreign.id}
        with pytest.raises(AppError, match="auth.authentication_required"):
            await issue(session, user.id, "blocked")
        await session.rollback()

    async with writer.begin() as session:
        assert (await lock_user(session, user.id)).status == Status.ACTIVE
        assert set(await session.scalars(select(LoginSession.id))) == {
            first.id,
            kept.id,
            third.id,
            foreign.id,
        }
        await set_user_enabled(session, user.id, enabled=False)

    async with writer.begin() as session:
        assert (await lock_user(session, user.id)).status == Status.DISABLED
        assert set(await session.scalars(select(LoginSession.id))) == {foreign.id}
        await set_user_enabled(session, user.id, enabled=True)
        assert set(await session.scalars(select(LoginSession.id))) == {foreign.id}
        assert (await lock_user(session, user.id)).status == Status.ACTIVE
        with pytest.raises(AppError, match="not_found"):
            await lock_user(session, uuid4())


async def test_service_user_is_excluded_from_shipped_identities(
    engine: AsyncEngine, client: AsyncClient
) -> None:
    async with make_write_session_factory(engine).begin() as session:
        user = await create_user(session, display_name="Sample author", locale="en")
        token = "a" * 43
        await issue(session, user.id, token)
        with pytest.raises(LocalStartupError, match="local_owner_missing"):
            await prepare_owner(session, "en")
        assert user.local_installation_id is None
    response = await client.post("/api/auth/login", json={})
    assert response.status_code == 404
    client.cookies.set("inkstage_session", token)
    assert (await client.get("/api/current-user")).status_code == 401


async def test_create_user_validates_locale(engine: AsyncEngine) -> None:
    async with make_write_session_factory(engine).begin() as session:
        with pytest.raises(ValueError, match="locale"):
            await create_user(session, display_name="Sample author", locale="fr")


async def test_set_user_enabled_and_create_session_serialize_without_prelock(
    engine: AsyncEngine,
) -> None:
    writer = make_write_session_factory(engine)
    async with writer.begin() as session:
        user = await create_user(session, display_name="Sample author", locale="en")
    async with writer.begin() as session:
        await set_user_enabled(session, user.id, enabled=False)
        with pytest.raises(AppError, match="auth.authentication_required"):
            await issue(session, user.id, "after-disable")
    async with writer.begin() as session:
        with pytest.raises(AppError, match="not_found"):
            await set_user_enabled(session, uuid4(), enabled=False)


async def test_current_user_writes_require_core_login_session_id(
    engine: AsyncEngine,
    settings: Settings,
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> None:
    async with make_write_session_factory(engine).begin() as session:
        user = await create_user(session, display_name="Sample author", locale="en")
    identity = SampleIdentity(user)
    install(replace_extension_entry_points, SampleIdentityExtension(identity))
    app: FastAPI = create_app(settings)
    origin = "http://127.0.0.1:8000"
    headers = {"Origin": origin, "x-test-session": "sample"}
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app), base_url=origin, headers=headers
        ) as client,
    ):
        assert (await client.get("/api/current-user")).status_code == 200
        locale_res = await client.put(
            "/api/current-user/locale", json={"locale": "zh-CN"}
        )
        assert locale_res.status_code == 401
        assert locale_res.json()["error"]["code"] == "auth.authentication_required"
        setup_res = await client.post("/api/current-user/setup-complete")
        assert setup_res.status_code == 401
        assert setup_res.json()["error"]["code"] == "auth.authentication_required"


async def test_extension_audit_paginates_metadata_inside_caller_transactions(
    engine: AsyncEngine,
) -> None:
    audit = ExtensionAudit(frozenset({"x.sample.account.enabled"}))
    action = "x.sample.account.enabled"
    writer = make_write_session_factory(engine)
    async with writer.begin() as session:
        user = await create_user(session, display_name="Sample author", locale="en")
        for bad_action, details in [
            ("x.other.account.enabled", {}),
            (action, {"fields": ["Invented content"]}),
            (action, {"text": "Invented content"}),
            (action, {"other_id": "Invented content"}),
            (action, {"invented_content_id": str(user.id)}),
        ]:
            with pytest.raises(ValueError):
                audit.record(
                    session,
                    actor_id=user.id,
                    action=bad_action,
                    target_type="user",
                    target_id=user.id,
                    details=details,
                )
        for _ in range(2):
            audit.record(
                session,
                actor_id=user.id,
                action=action,
                target_type="user",
                target_id=user.id,
                details={"fields": ["status"], "user_id": str(user.id)},
            )

    async with writer.begin() as session:
        audit.record(
            session,
            actor_id=user.id,
            action=action,
            target_type="user",
            target_id=user.id,
            details={},
        )
        await session.rollback()

    async with make_session_factory(engine)() as session:
        assert await session.get(User, user.id) is not None
        newest, older = await read_entries(session)
        assert await read_entries(session, limit=1) == [newest]
        assert await read_entries(session, before=newest.id) == [older]
        assert await read_entries(session, before=older.id) == []
        assert newest.actor_id == newest.target_id == user.id
        assert newest.action == action
        assert newest.details == {"fields": ["status"], "user_id": str(user.id)}
        assert not hasattr(newest, "actor_role")
