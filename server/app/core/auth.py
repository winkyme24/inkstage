from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Locale, Settings
from app.core.errors import AppError
from app.core.identity import Identity
from app.db.base import utc_now
from app.db.models.accounts import LoginSession, User
from app.db.session import SessionDependency


async def load_identity(request: Request, session: SessionDependency) -> User | None:
    # Share the route's read session so its existing transaction boundaries apply.
    request.state.read_session = session
    identity: Identity = request.app.state.identity
    user = await identity.current_user(request)
    if user is not None:
        request.state.locale = user.locale
    return user


async def enforce_request(
    request: Request, user: Annotated[User | None, Depends(load_identity)]
) -> None:
    identity: Identity = request.app.state.identity
    await identity.check_request(request, user)


async def get_current_user(
    user: Annotated[User | None, Depends(load_identity)],
) -> User:
    if user is None:
        raise AppError("auth.authentication_required", 401)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


class LocaleChange(BaseModel):
    locale: Locale


async def _current_user_for_update(
    request: Request, session: AsyncSession, user: User
) -> User:
    locked = await session.scalar(
        select(User).where(User.id == user.id).with_for_update()
    )
    if locked is None:
        raise AppError("auth.authentication_required", 401)

    # The session may have been revoked while this write waited for the user row.
    login_id: UUID | None = getattr(request.state, "core_login_session_id", None)
    if login_id is not None and not await session.scalar(
        select(LoginSession.id).where(
            LoginSession.id == login_id,
            LoginSession.user_id == locked.id,
            LoginSession.expires_at > utc_now(),
        )
    ):
        raise AppError("auth.authentication_required", 401)
    return locked


async def set_locale(
    request: Request, session: AsyncSession, user: User, locale: Locale
) -> None:
    current = await _current_user_for_update(request, session, user)
    settings: Settings = request.app.state.settings
    if locale not in settings.supported_locales:
        raise AppError("validation_failed", 422)
    current.locale = locale


async def mark_onboarded(request: Request, session: AsyncSession, user: User) -> None:
    current = await _current_user_for_update(request, session, user)
    current.onboarded = True
