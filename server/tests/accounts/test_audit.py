from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core import audit
from app.core.identity.local import save_password
from app.core.security import Passwords
from app.db.models.accounts import User
from app.db.models.audit import AuditLog
from app.db.session import make_session_factory

from .conftest import AccountFactory


@pytest.mark.parametrize("operation", ["update", "delete"])
async def test_audit_orm_guard(
    operation: str, engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    actor = await account_factory(local_owner=True)
    async with make_session_factory(engine).begin() as session:
        entry = audit.record(
            session, actor.id, "local.password_set", "user", actor.id, {}
        )
        await session.flush()
        identifier = entry.id
    with pytest.raises(ValueError, match="append-only"):
        async with make_session_factory(engine).begin() as session:
            saved = await session.get(AuditLog, identifier)
            assert saved is not None
            if operation == "update":
                saved.action = "local.password_removed"
            else:
                await session.delete(saved)


COPY_AUDIT_ROW = """
    INTO audit_log (id, created_at, actor_id, action,
                    target_type, target_id, details)
    SELECT id, created_at, actor_id, 'local.password_removed',
           target_type, target_id, details
    FROM audit_log
"""


@pytest.mark.parametrize(
    ("statement", "dialect"),
    [
        ("UPDATE audit_log SET action = 'local.password_removed'", None),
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
    actor = await account_factory(local_owner=True)
    async with make_session_factory(engine).begin() as session:
        audit.record(session, actor.id, "local.password_set", "user", actor.id, {})
    with pytest.raises(DBAPIError, match="Audit entries are append-only"):
        async with engine.begin() as connection:
            await connection.execute(text(statement))
    async with make_session_factory(engine)() as session:
        assert (await session.scalars(select(AuditLog.action))).all() == [
            "local.password_set"
        ]


async def test_postgres_truncate_guard(
    engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL-specific TRUNCATE")
    actor = await account_factory(local_owner=True)
    async with make_session_factory(engine).begin() as session:
        audit.record(session, actor.id, "local.password_set", "user", actor.id, {})
    with pytest.raises(DBAPIError):
        async with engine.begin() as connection:
            await connection.execute(text("TRUNCATE audit_log"))


@pytest.mark.parametrize(
    "action",
    [
        "local.password_set",
        "local.password_changed",
        "local.password_removed",
        "local.password_reset",
    ],
)
async def test_audit_and_password_action_rollback_together(
    action: str,
    engine: AsyncEngine,
    passwords: Passwords,
    account_factory: AccountFactory,
) -> None:
    owner = await account_factory(local_owner=True, password=None)
    new_hash = await passwords.hash("invented-pass-123")
    with pytest.raises(RuntimeError):
        async with make_session_factory(engine).begin() as session:
            saved = await session.get(User, owner.id)
            assert saved is not None
            await save_password(session, saved, new_hash, action)
            await session.flush()
            raise RuntimeError("invented failure")
    async with make_session_factory(engine)() as session:
        saved = await session.get(User, owner.id)
        assert saved is not None and saved.password_hash == ""
        assert list((await session.scalars(select(AuditLog))).all()) == []


@pytest.mark.parametrize(
    "details",
    [
        {"password": "invented-pass"},
        {"fields": ["invented-content"]},
        {"fields": ["role"]},
        {"user_id": "not-a-uuid"},
    ],
)
async def test_audit_rejects_content_and_removed_fields(
    engine: AsyncEngine, details: dict[str, object]
) -> None:
    async with make_session_factory(engine).begin() as session:
        with pytest.raises(ValueError):
            audit.record(session, None, "local.password_set", "user", uuid4(), details)


@pytest.mark.parametrize(
    "action",
    [
        "user.created",
        "user.disabled",
        "user.enabled",
        "user.role_changed",
        "user.password_reset",
        "audit.listed",
    ],
)
async def test_audit_rejects_removed_account_actions(
    engine: AsyncEngine, action: str
) -> None:
    async with make_session_factory(engine).begin() as session:
        with pytest.raises(ValueError):
            audit.record(session, None, action, "user", uuid4(), {})
