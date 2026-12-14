from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from starlette._utils import get_route_path

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import token_digest
from app.db.base import utc_now
from app.db.models.accounts import LoginSession, Status, User
from app.db.session import SessionDependency

COOKIE_NAME = "inkstage_session"


async def load_identity(request: Request, session: SessionDependency) -> User | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    if len(token) != 43:
        return None
    row = (
        await session.execute(
            select(LoginSession, User)
            .join(User, LoginSession.user_id == User.id)
            .where(
                LoginSession.token_hash == token_digest(token),
                LoginSession.expires_at > utc_now(),
                User.status == Status.ACTIVE,
            )
        )
    ).first()
    if row is None:
        return None
    login_session, user = row
    request.state.login_session = login_session
    request.state.locale = user.locale
    return user


async def enforce_request(
    request: Request, user: Annotated[User | None, Depends(load_identity)]
) -> None:
    settings: Settings = request.app.state.settings
    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and (
        origin is not None and origin not in settings.allowed_origins
    ):
        raise AppError("auth.origin_not_allowed", 403)
    # An included router's local path can omit its registered prefix.
    path = get_route_path(request.scope)
    if (
        user is not None
        and user.must_change_password
        and path
        not in {
            "/api/auth/me",
            "/api/auth/password",
            "/api/auth/logout",
            "/api/meta",
            "/api/setup",
        }
    ):
        raise AppError("auth.password_change_required", 403)


async def get_current_user(
    user: Annotated[User | None, Depends(load_identity)],
) -> User:
    if user is None:
        raise AppError("auth.authentication_required", 401)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
