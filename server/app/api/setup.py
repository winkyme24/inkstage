from collections.abc import AsyncIterator
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.auth import LoginInput, Password, UserOutput, start_session
from app.core.config import Settings
from app.core.errors import AppError
from app.core.permissions import Role
from app.core.security import Passwords
from app.core.user_text import UserText
from app.services.accounts import accounts_exist, create_account

router = APIRouter()


class SetupInput(LoginInput):
    password: Password = Field(repr=False)
    token: str = Field(min_length=1, repr=False)
    display_name: Annotated[UserText, Field(max_length=120)]
    locale: Literal["en", "zh-CN"]


async def setup_session(request: Request) -> AsyncIterator[AsyncSession]:
    settings: Settings = request.app.state.settings
    if not settings.setup_token:
        raise AppError("not_found", 404)
    factory: async_sessionmaker[AsyncSession] = request.app.state.write_session_factory
    # SQLite serializes this check and write with BEGIN IMMEDIATE.
    async with factory.begin() as session:
        if await accounts_exist(session):
            raise AppError("not_found", 404)
        yield session


@router.post("/api/setup", status_code=201)
async def setup(
    data: SetupInput,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(setup_session, scope="function")],
) -> UserOutput:
    settings: Settings = request.app.state.settings
    passwords: Passwords = request.app.state.passwords
    assert settings.setup_token
    if not compare_digest(
        data.token.encode(errors="surrogatepass"), settings.setup_token.encode()
    ):
        raise AppError("setup.token_expired", 403)
    if data.locale not in settings.supported_locales:
        raise AppError("validation_failed", 422)
    try:
        user = await create_account(
            session,
            passwords,
            data.email,
            data.password,
            Role.ADMIN,
            data.display_name,
            admin=True,
            locale=data.locale,
        )
    except AppError as exc:
        # On PostgreSQL, another request can win after our initial check.
        if exc.status == 409 and await accounts_exist(session):
            raise AppError("not_found", 404) from None
        raise
    start_session(session, response, settings, user)
    return UserOutput.model_validate(user)
