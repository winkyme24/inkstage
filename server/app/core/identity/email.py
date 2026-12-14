from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette._utils import get_route_path

from app.core.errors import AppError
from app.core.identity import routes, setup
from app.core.security import token_digest
from app.db.base import utc_now
from app.db.models.accounts import LoginSession, Status, User


class EmailIdentity:
    async def current_user(self, request: Request) -> User | None:
        token = request.cookies.get(routes.COOKIE_NAME)
        if not token or len(token) != 43:
            return None
        session: AsyncSession = request.state.read_session
        row = (
            await session.execute(
                select(LoginSession, User)
                .join(User, LoginSession.user_id == User.id)
                .where(
                    LoginSession.token_hash == token_digest(token),
                    LoginSession.key_hash.is_(None),
                    LoginSession.expires_at > utc_now(),
                    User.status == Status.ACTIVE,
                )
            )
        ).first()
        if row is None:
            return None
        login_session, user = row
        request.state.login_session = login_session
        request.state.login_session_id = login_session.id
        return user

    async def check_request(self, request: Request, user: User | None) -> None:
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

    def routers(self) -> list[APIRouter]:
        return [setup.router, routes.router]
