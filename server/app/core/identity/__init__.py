from typing import Protocol

from fastapi import APIRouter, Request

from app.db.models.accounts import User


class Identity(Protocol):
    """The caller sets request.state.read_session before current_user.

    current_user must not write. An identity providing browser downloads also
    sets request.state.login_session_id to the authenticated cookie's session UUID.
    """

    async def current_user(self, request: Request) -> User | None: ...
    async def check_request(self, request: Request, user: User | None) -> None: ...
    def routers(self) -> list[APIRouter]: ...
