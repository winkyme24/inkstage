import secrets
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.config import Locale, Settings
from app.core.errors import AppError
from app.core.permissions import Role
from app.core.security import LoginThrottle, Passwords, token_digest
from app.core.user_text import UserText, reject_controls
from app.db.base import utc_now
from app.db.models.accounts import LoginSession, Status, User
from app.db.session import SessionDependency, WriteSession, write_session
from app.services.accounts import normalize_email
from app.services.identity import revoke_sessions

router = APIRouter()
COOKIE_NAME = "inkstage_session"
Email = Annotated[
    UserText, Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
]
Password = Annotated[UserText, Field(min_length=10, max_length=1024)]


class LoginInput(BaseModel):
    email: Email
    password: Annotated[UserText, Field(max_length=1024)]

    @field_validator("email", mode="before")
    @classmethod
    def normalize(cls, value: object, info: ValidationInfo) -> object:
        reject_controls(value, info)
        return normalize_email(value) if isinstance(value, str) else value


class PasswordInput(BaseModel):
    current_password: Annotated[UserText, Field(max_length=1024)]
    new_password: Password


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: Annotated[UserText, Field(max_length=120)] | None = None
    locale: Locale | None = None


class UserOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    display_name: str
    role: Role
    locale: Locale
    must_change_password: bool


@router.post("/api/auth/login")
async def login(
    data: LoginInput,
    request: Request,
    response: Response,
    session: SessionDependency,
) -> UserOutput:
    passwords: Passwords = request.app.state.passwords
    throttle: LoginThrottle = request.app.state.login_throttle
    settings: Settings = request.app.state.settings
    reservation = await throttle.reserve(data.email)
    if reservation is None:
        raise AppError("auth.invalid_credentials", 401)
    user = await session.scalar(select(User).where(User.email == data.email))
    await session.commit()
    valid = await passwords.verify(
        user.password_hash if user is not None else passwords.dummy_hash,
        data.password,
    )
    if user is None or not valid or user.status != Status.ACTIVE:
        raise AppError("auth.invalid_credentials", 401)
    await throttle.clear(data.email, reservation)
    async with write_session(request) as writer:
        current = await writer.get(User, user.id, with_for_update=True)
        if (
            current is None
            or current.status != Status.ACTIVE
            or current.password_hash != user.password_hash
        ):
            raise AppError("auth.invalid_credentials", 401)
        start_session(writer, response, settings, current)
        return UserOutput.model_validate(current)


def start_session(
    session: AsyncSession, response: Response, settings: Settings, user: User
) -> None:
    token = secrets.token_urlsafe(32)
    ttl = settings.session_ttl_days * 24 * 60 * 60
    session.add(
        LoginSession(
            user_id=user.id,
            token_hash=token_digest(token),
            expires_at=utc_now() + timedelta(seconds=ttl),
        )
    )
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=ttl,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.get("/api/auth/me")
async def me(user: CurrentUser) -> UserOutput:
    return UserOutput.model_validate(user)


@router.post("/api/auth/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    user: CurrentUser,
    session: WriteSession,
) -> None:
    current: LoginSession = request.state.login_session
    await session.execute(delete(LoginSession).where(LoginSession.id == current.id))
    settings: Settings = request.app.state.settings
    response.delete_cookie(
        COOKIE_NAME,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )


@router.post("/api/auth/password", status_code=204)
async def change_password(
    data: PasswordInput,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> None:
    passwords: Passwords = request.app.state.passwords
    throttle: LoginThrottle = request.app.state.login_throttle
    await session.commit()
    reservation = await throttle.reserve(user.email)
    if reservation is None or not await passwords.verify(
        user.password_hash, data.current_password
    ):
        raise AppError("auth.current_password_incorrect", 403)
    await throttle.clear(user.email, reservation)
    new_hash = await passwords.hash(data.new_password)
    login_session: LoginSession = request.state.login_session
    async with write_session(request) as writer:
        current = await writer.get(User, user.id, with_for_update=True)
        if (
            current is None
            or current.status != Status.ACTIVE
            or current.password_hash != user.password_hash
        ):
            raise AppError("auth.current_password_incorrect", 403)
        current.password_hash = new_hash
        current.must_change_password = False
        await revoke_sessions(writer, user.id, except_id=login_session.id)


@router.patch("/api/me")
async def update_profile(
    data: ProfileInput,
    request: Request,
    user: CurrentUser,
    session: WriteSession,
) -> UserOutput:
    settings: Settings = request.app.state.settings
    current = await session.get(User, user.id, with_for_update=True)
    if current is None or current.status != Status.ACTIVE:
        raise AppError("auth.authentication_required", 401)
    if data.locale is not None:
        if data.locale not in settings.supported_locales:
            raise AppError("validation_failed", 422)
        current.locale = data.locale
        request.state.locale = data.locale
    if data.display_name is not None:
        current.display_name = data.display_name
    return UserOutput.model_validate(current)
