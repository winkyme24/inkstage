from collections.abc import Callable, Mapping
from datetime import timedelta
from importlib import import_module
from secrets import token_urlsafe
from uuid import UUID

import pytest
from fastapi import APIRouter, Request, Response
from httpx import AsyncClient, QueryParams
from httpx import Response as HttpResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.config import Locale
from app.core.errors import AppError
from app.core.identity import Identity
from app.core.security import token_digest
from app.db.base import utc_now
from app.db.models import LoginSession, User
from app.db.session import WriteSession
from app.extensions import FeatureState
from app.extensions.loader import LoadedExtension, discover_extensions
from tests.extension_sample import SampleExtension

_COOKIE = "inkstage_test_session"


class _SessionInput(BaseModel):
    email: str


class _LocaleInput(BaseModel):
    locale: Locale


class IsolationIdentity:
    async def current_user(self, request: Request) -> User | None:
        token = request.cookies.get(_COOKIE)
        if token is None:
            return None
        session: AsyncSession = request.state.read_session
        row = (
            await session.execute(
                select(LoginSession.id, User)
                .join(User, User.id == LoginSession.user_id)
                .where(LoginSession.token_hash == token_digest(token))
            )
        ).one_or_none()
        if row is None:
            return None
        request.state.login_session_id = row[0]
        return row[1]

    async def check_request(self, request: Request, user: User | None) -> None:
        pass

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        @router.post("/api/local/test-session")
        async def create(
            payload: _SessionInput, response: Response, writer: WriteSession
        ) -> dict[str, str]:
            user = await writer.scalar(select(User).where(User.email == payload.email))
            if user is None:
                raise AppError("auth.authentication_required", 401)
            token = token_urlsafe(32)
            writer.add(
                LoginSession(
                    user_id=user.id,
                    token_hash=token_digest(token),
                    expires_at=utc_now() + timedelta(hours=1),
                )
            )
            response.set_cookie(_COOKIE, token, httponly=True, samesite="strict")
            return {"id": str(user.id)}

        @router.put("/api/local/settings/locale", status_code=204)
        async def change_locale(
            payload: _LocaleInput, user: CurrentUser, writer: WriteSession
        ) -> None:
            row = await writer.get(User, user.id)
            assert row is not None
            row.locale = payload.locale

        return [router]


class _IdentityExtension(SampleExtension):
    name = "test_identity"

    def __init__(self, identity: Identity) -> None:
        self.provider = identity

    def routers(self) -> list[APIRouter]:
        return []

    def features(self) -> frozenset[str]:
        return frozenset()

    def messages(self) -> Mapping[str, Mapping[str, str]]:
        return {"en": {}, "zh-CN": {}}

    async def feature_states(self, user: UUID) -> Mapping[str, FeatureState]:
        return {}

    def identity(self) -> Identity:
        return self.provider


def with_identity(
    discovered: tuple[LoadedExtension, ...], identity: Identity
) -> tuple[LoadedExtension, ...]:
    if any(item.identity is not None for item in discovered):
        return discovered
    extension = _IdentityExtension(identity)
    return (
        *discovered,
        LoadedExtension(
            extension,
            extension.name,
            extension.version,
            frozenset(),
            False,
            None,
            (),
            extension.messages(),
            identity,
            tuple(identity.routers()),
        ),
    )


def install_identity(
    monkeypatch: pytest.MonkeyPatch, identity_factory: Callable[[], Identity]
) -> None:
    def discover() -> tuple[LoadedExtension, ...]:
        return with_identity(discover_extensions(), identity_factory())

    monkeypatch.setattr(import_module("app.main"), "discover_extensions", discover)


async def login(client: AsyncClient, email: str) -> HttpResponse:
    result = await client.post("/api/local/test-session", json={"email": email})
    assert result.status_code == 200, result.text
    return result


async def download(
    client: AsyncClient, path: str, params: dict | None = None
) -> HttpResponse:
    path, _, query = path.partition("?")
    export_query = QueryParams(query).merge(params or {})
    proof = await client.post(path + "/ticket", json={"query": str(export_query)})
    if proof.status_code == 201:
        export_query = export_query.add("ticket", proof.json()["ticket"])
    return await client.get(path, params=export_query)
