from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core import audit
from app.core.errors import AppError
from app.core.permissions import Role, require
from app.core.security import Passwords
from app.db.models.accounts import Status, User
from app.db.models.audit import AuditLog
from app.db.session import make_session_factory
from app.services.accounts import create_account, set_role, set_status

from .conftest import AccountFactory
from .test_auth import login


@pytest.mark.parametrize("role", list(Role))
async def test_permission_dependency(
    role: Role, app: FastAPI, client: AsyncClient, account_factory: AccountFactory
) -> None:
    @app.get("/test-permission", dependencies=[Depends(require("manage_operators"))])
    async def permitted() -> dict[str, str]:
        return {"status": "ok"}

    user = await account_factory(role)
    await login(client, user.email)
    response = await client.get("/test-permission")
    assert response.status_code == (
        200 if role in {Role.ADMIN, Role.SUPER_ADMIN} else 403
    )


async def test_cannot_change_self_or_admin(
    engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    admin = await account_factory(Role.ADMIN)
    operator = await account_factory(Role.OPERATOR)
    async with make_session_factory(engine).begin() as session:
        for actor, target in [(operator, operator), (None, admin), (operator, admin)]:
            with pytest.raises(AppError):
                await set_role(session, target, Role.USER, actor)
            with pytest.raises(AppError):
                await set_status(session, target, Status.DISABLED, actor)
        with pytest.raises(AppError):
            await set_role(session, operator, Role.ADMIN)


async def test_admin_unique_at_service_and_database(
    engine: AsyncEngine, passwords: Passwords, account_factory: AccountFactory
) -> None:
    await account_factory(Role.ADMIN)
    async with make_session_factory(engine).begin() as session:
        with pytest.raises(AppError, match="accounts.admin_exists"):
            await create_account(
                session,
                passwords,
                "second@example.test",
                "invented-pass-456",
                Role.ADMIN,
                admin=True,
            )
    with pytest.raises(IntegrityError):
        await account_factory(Role.ADMIN)


@pytest.mark.parametrize("operation", ["update", "delete"])
async def test_audit_orm_guard(
    operation: str, engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    actor = await account_factory(Role.ADMIN)
    async with make_session_factory(engine).begin() as session:
        entry = audit.record(session, actor, "user.created", "user", actor.id, {})
        await session.flush()
        identifier = entry.id
    with pytest.raises(ValueError, match="append-only"):
        async with make_session_factory(engine).begin() as session:
            saved = await session.get(AuditLog, identifier)
            if operation == "update":
                saved.action = "user.disabled"
            else:
                await session.delete(saved)


COPY_AUDIT_ROW = """
    INTO audit_log (id, created_at, actor_id, actor_role, action,
                    target_type, target_id, details)
    SELECT id, created_at, actor_id, actor_role, 'user.disabled',
           target_type, target_id, details
    FROM audit_log
"""


@pytest.mark.parametrize(
    ("statement", "dialect"),
    [
        ("UPDATE audit_log SET action = 'user.disabled'", None),
        ("DELETE FROM audit_log", None),
        ("INSERT OR REPLACE " + COPY_AUDIT_ROW, "sqlite"),
        ("REPLACE " + COPY_AUDIT_ROW, "sqlite"),
        (
            "INSERT "
            + COPY_AUDIT_ROW
            + "ON CONFLICT (id) DO UPDATE SET action = excluded.action",
            "postgresql",
        ),
    ],
)
async def test_audit_raw_sql_guard(
    statement: str,
    dialect: str | None,
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    if dialect is not None and engine.dialect.name != dialect:
        pytest.skip(f"{dialect}-specific statement")
    actor = await account_factory(Role.ADMIN)
    async with make_session_factory(engine).begin() as session:
        audit.record(session, actor, "user.created", "user", actor.id, {})
    with pytest.raises(DBAPIError, match="Audit entries are append-only"):
        async with engine.begin() as connection:
            await connection.execute(text(statement))
    async with make_session_factory(engine)() as session:
        assert (await session.scalars(select(AuditLog.action))).all() == [
            "user.created"
        ]


async def test_postgres_truncate_guard(
    engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL-specific TRUNCATE")
    actor = await account_factory(Role.ADMIN)
    async with make_session_factory(engine).begin() as session:
        audit.record(session, actor, "user.created", "user", actor.id, {})
    with pytest.raises(DBAPIError):
        async with engine.begin() as connection:
            await connection.execute(text("TRUNCATE audit_log"))


async def test_visibility_uses_recorded_role(
    engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    users = {role: await account_factory(role) for role in Role}
    async with make_session_factory(engine).begin() as session:
        for role in (Role.ADMIN, Role.SUPER_ADMIN, Role.OPERATOR):
            audit.record(session, users[role], "user.created", "user", uuid4(), {})
        audit.record(session, None, "user.created", "user", uuid4(), {})
    async with make_session_factory(engine).begin() as session:
        operator = await session.get(User, users[Role.OPERATOR].id)
        operator.role = Role.SUPER_ADMIN
    expected = {
        Role.ADMIN: {"admin", "super_admin", "operator", "system"},
        Role.SUPER_ADMIN: {"operator"},
        Role.OPERATOR: set(),
        Role.USER: set(),
    }
    async with make_session_factory(engine)() as session:
        for role, viewer in users.items():
            entries = (
                await session.scalars(select(AuditLog).where(audit.visible_to(viewer)))
            ).all()
            assert {entry.actor_role for entry in entries} == expected[role]


async def test_audit_and_action_rollback_together(
    engine: AsyncEngine, passwords: Passwords
) -> None:
    with pytest.raises(RuntimeError):
        async with make_session_factory(engine).begin() as session:
            await create_account(
                session,
                passwords,
                "rollback@example.test",
                "invented-pass-123",
                Role.USER,
            )
            await session.flush()
            raise RuntimeError("invented failure")
    async with make_session_factory(engine)() as session:
        assert list((await session.scalars(select(User))).all()) == []
        assert list((await session.scalars(select(AuditLog))).all()) == []


@pytest.mark.parametrize(
    "details",
    [
        {"password": "invented-pass"},
        {"fields": ["invented-content"]},
        {"user_id": "not-a-uuid"},
    ],
)
async def test_audit_rejects_content(
    engine: AsyncEngine, details: dict[str, object]
) -> None:
    async with make_session_factory(engine).begin() as session:
        with pytest.raises(ValueError):
            audit.record(session, None, "user.created", "user", uuid4(), details)
