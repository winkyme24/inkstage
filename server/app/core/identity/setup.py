from secrets import compare_digest
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Locale, Settings
from app.core.errors import AppError
from app.core.identity.routes import LoginInput, Password, UserOutput, start_session
from app.core.permissions import Role
from app.core.security import Passwords
from app.core.user_text import UserText
from app.db.session import SessionDependency, write_session
from app.services.accounts import accounts_exist, create_account

router = APIRouter()


class SetupInput(LoginInput):
    password: Password = Field(repr=False)
    token: UserText = Field(min_length=1, repr=False)
    display_name: Annotated[UserText, Field(max_length=120)]
    locale: Locale


async def require_setup_available(request: Request) -> None:
    settings: Settings = request.app.state.settings
    if not settings.setup_token:
        raise AppError("not_found", 404)
    factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with factory() as session:
        if await accounts_exist(session):
            raise AppError("not_found", 404)


@router.post(
    "/api/setup", status_code=201, dependencies=[Depends(require_setup_available)]
)
async def setup(
    data: SetupInput,
    request: Request,
    response: Response,
    reader: SessionDependency,
) -> UserOutput:
    settings: Settings = request.app.state.settings
    passwords: Passwords = request.app.state.passwords
    assert settings.setup_token
    if not compare_digest(data.token.encode(), settings.setup_token.encode()):
        raise AppError("setup.token_expired", 403)
    if data.locale not in settings.supported_locales:
        raise AppError("validation_failed", 422)
    # The identity dependency may have looked up a stale browser cookie.
    await reader.commit()
    async with write_session(request) as session:
        # Recheck after SQLite takes its write lock. A setup may have just completed.
        if await accounts_exist(session):
            raise AppError("not_found", 404)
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
