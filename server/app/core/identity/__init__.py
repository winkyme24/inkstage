from typing import Protocol

from fastapi import APIRouter, Request

from app.db.models.accounts import User


class Identity(Protocol):
    async def current_user(self, request: Request) -> User | None: ...
    async def check_request(self, request: Request, user: User | None) -> None: ...
    def routers(self) -> list[APIRouter]: ...
