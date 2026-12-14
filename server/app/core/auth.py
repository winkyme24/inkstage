from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings
from app.core.errors import AppError
from app.core.identity import Identity
from app.db.models.accounts import User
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
    settings: Settings = request.app.state.settings
    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and (
        origin is not None and origin not in settings.allowed_origins
    ):
        raise AppError("auth.origin_not_allowed", 403)
    identity: Identity = request.app.state.identity
    await identity.check_request(request, user)


async def get_current_user(
    user: Annotated[User | None, Depends(load_identity)],
) -> User:
    if user is None:
        raise AppError("auth.authentication_required", 401)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
