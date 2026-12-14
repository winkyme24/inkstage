from typing import Annotated

from fastapi import Depends, Request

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
    identity: Identity = request.app.state.identity
    await identity.check_request(request, user)


async def get_current_user(
    user: Annotated[User | None, Depends(load_identity)],
) -> User:
    if user is None:
        raise AppError("auth.authentication_required", 401)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
