from collections.abc import Mapping, Sequence
from datetime import timedelta
from pathlib import Path
from secrets import token_urlsafe
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.payer import Payer
from app.core.app_error import AppError
from app.core.auth import CurrentUser
from app.core.identity import Identity, create_session, revoke_session
from app.core.security import token_digest
from app.db.base import utc_now
from app.db.models import LoginSession, User
from app.db.session import WriteSession
from app.extensions import (
    EXTENSION_API,
    Allowed,
    Core,
    FeatureState,
    Locked,
    feature_locked,
)


class SampleExtension:
    name = "sample"
    version = "1.0"
    api = EXTENSION_API
    stores_project_data = False

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        # Use the local path of a password-change exemption to check that the
        # full registered path is used when the request guard runs.
        @router.post("/api/auth/me")
        async def sample_route(outcome: str = Query(default="ok")) -> dict[str, bool]:
            if outcome == "locked":
                feature_locked(f"{self.name}.sample", "unavailable")
            if outcome == "message":
                raise AppError(f"x.{self.name}.sample", 400)
            return {"ok": True}

        return [router]

    def messages(self) -> Mapping[str, Mapping[str, str]]:
        return {
            "en": {f"x.{self.name}.sample": "Sample message."},
            "zh-CN": {f"x.{self.name}.sample": "示例消息。"},
        }

    def audit_actions(self) -> frozenset[str]:
        return frozenset()

    def features(self) -> frozenset[str]:
        return frozenset({"sample"})

    async def feature_states(self, user: UUID) -> Mapping[str, FeatureState]:
        return {"sample": Allowed()}

    def migrations(self) -> Path | None:
        return None

    def identity(self) -> Identity | None:
        return None

    def payers(self) -> Sequence[Payer]:
        return ()

    async def startup(self, core: Core) -> None:
        pass

    async def interrupt_project(
        self, session: AsyncSession, owner: UUID, project_id: UUID
    ) -> Sequence[UUID]:
        return ()


class SampleIdentity:
    def __init__(self, user: User | None = None) -> None:
        self.user = user
        self.lookups = 0

    async def current_user(self, request: Request) -> User | None:
        self.lookups += 1
        if request.headers.get("x-test-session") == "sample":
            return self.user
        return None

    async def check_request(self, request: Request, user: User | None) -> None:
        if request.headers.get("x-test-session") == "blocked":
            raise AppError("auth.password_change_required", 403)

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        @router.post("/api/auth/sample-session")
        async def start() -> dict[str, bool]:
            return {"ok": True}

        return [router]


class SampleIdentityExtension(SampleExtension):
    def __init__(self, identity: SampleIdentity) -> None:
        self._identity = identity

    def identity(self) -> Identity:
        return self._identity


class SampleSignIn(BaseModel):
    account: Literal["first", "second"]


class SampleSignInIdentity:
    path = "/api/auth/sample-session"
    cookie = "inkstage-sample"

    def __init__(self, first: UUID, second: UUID) -> None:
        self.accounts = {"first": first, "second": second}
        self.pending = {first}

    async def current_user(self, request: Request) -> User | None:
        token = request.cookies.get(self.cookie)
        key = request.headers.get("X-Inkstage-Session-Key")
        if not token or not key:
            return None
        session: AsyncSession = request.state.read_session
        row = (
            await session.execute(
                select(LoginSession.id, User)
                .join(User, User.id == LoginSession.user_id)
                .where(
                    LoginSession.token_hash == token_digest(token),
                    LoginSession.key_hash == token_digest(key),
                    LoginSession.expires_at > utc_now(),
                )
            )
        ).one_or_none()
        if row is None:
            return None
        login_id, user = row
        request.state.login_session_id = login_id
        request.state.core_login_session_id = login_id
        request.state.password_change_required = user.id in self.pending
        return user

    async def check_request(self, request: Request, user: User | None) -> None:
        if (
            user is not None
            and user.id in self.pending
            and request.url.path not in {self.path, "/api/meta", "/api/current-user"}
        ):
            raise AppError("auth.password_change_required", 403)

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        @router.post(self.path)
        async def start(
            data: SampleSignIn, response: Response, session: WriteSession
        ) -> dict[str, str]:
            cookie, key = token_urlsafe(32), token_urlsafe(32)
            await create_session(
                session,
                self.accounts[data.account],
                token_hash=token_digest(cookie),
                key_hash=token_digest(key),
                expires_at=utc_now() + timedelta(hours=1),
            )
            response.set_cookie(self.cookie, cookie, httponly=True, samesite="strict")
            return {"session_key": key}

        @router.patch(self.path, status_code=204)
        async def complete(user: CurrentUser) -> None:
            self.pending.discard(user.id)

        @router.delete(self.path, status_code=204)
        async def end(
            request: Request,
            response: Response,
            user: CurrentUser,
            session: WriteSession,
        ) -> None:
            await revoke_session(session, user.id, request.state.login_session_id)
            response.delete_cookie(self.cookie)

        return [router]


class SampleSignInExtension(SampleExtension):
    def __init__(self, first: UUID, second: UUID, payer: Payer) -> None:
        self.sign_in = SampleSignInIdentity(first, second)
        self.payer = payer

    def identity(self) -> Identity:
        return self.sign_in

    def features(self) -> frozenset[str]:
        return frozenset({"read"})

    async def feature_states(self, user: UUID) -> Mapping[str, FeatureState]:
        state = (
            Allowed()
            if user == self.sign_in.accounts["first"]
            else Locked(reason="unavailable")
        )
        return {"read": state}

    def payers(self) -> Sequence[Payer]:
        return (self.payer,)
