"""Identity provider interface and shared account services."""

from datetime import datetime
from typing import Protocol
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_error import AppError
from app.db.models.accounts import LoginSession, Status, User

SUPPORTED_LOCALES = frozenset({"en", "zh-CN"})


class Identity(Protocol):
    """The caller sets request.state.read_session before current_user.

    current_user must not write. An identity providing browser downloads also
    sets request.state.login_session_id to the authenticated cookie's session UUID,
    and sets request.state.core_login_session_id when using core sessions.
    """

    async def current_user(self, request: Request) -> User | None: ...
    async def check_request(self, request: Request, user: User | None) -> None: ...
    def routers(self) -> list[APIRouter]: ...


async def create_user(session: AsyncSession, *, display_name: str, locale: str) -> User:
    if locale not in SUPPORTED_LOCALES:
        raise ValueError("Unsupported locale")
    user = User(
        id=uuid4(),
        password_hash="",
        display_name=display_name,
        status=Status.ACTIVE,
        locale=locale,
        onboarded=False,
    )
    session.add(user)
    await session.flush()
    return user


async def lock_user(session: AsyncSession, user_id: UUID) -> User:
    user = await session.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None:
        raise AppError("not_found", 404)
    return user


async def set_user_enabled(
    session: AsyncSession, user_id: UUID, *, enabled: bool
) -> None:
    user = await lock_user(session, user_id)
    user.status = Status.ACTIVE if enabled else Status.DISABLED
    if not enabled:
        await revoke_sessions(session, user_id)


async def create_session(
    session: AsyncSession,
    user_id: UUID,
    *,
    token_hash: str,
    key_hash: str,
    expires_at: datetime,
) -> LoginSession:
    user = await session.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None or user.status != Status.ACTIVE:
        raise AppError("auth.authentication_required", 401)
    return await _store_session(
        session,
        user_id,
        token_hash=token_hash,
        key_hash=key_hash,
        expires_at=expires_at,
    )


async def _store_session(
    session: AsyncSession,
    user_id: UUID,
    *,
    token_hash: str,
    key_hash: str,
    expires_at: datetime,
) -> LoginSession:
    if not (0 < len(token_hash) <= 64 and 0 < len(key_hash) <= 64):
        raise ValueError("Session token and key hashes must contain 1 to 64 characters")
    login = LoginSession(
        user_id=user_id,
        token_hash=token_hash,
        key_hash=key_hash,
        expires_at=expires_at,
    )
    session.add(login)
    await session.flush()
    return login


async def revoke_sessions(
    session: AsyncSession, user_id: UUID, except_id: UUID | None = None
) -> None:
    query = delete(LoginSession).where(LoginSession.user_id == user_id)
    if except_id is not None:
        query = query.where(LoginSession.id != except_id)
    await session.execute(query)


async def revoke_session(
    session: AsyncSession, user_id: UUID, session_id: UUID
) -> None:
    await session.execute(
        delete(LoginSession).where(
            LoginSession.id == session_id, LoginSession.user_id == user_id
        )
    )
