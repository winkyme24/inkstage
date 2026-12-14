from collections.abc import Mapping, Sequence
from datetime import timedelta
from hmac import compare_digest, digest
from pathlib import Path
from secrets import token_bytes, token_urlsafe
from uuid import UUID

from fastapi import APIRouter, Request, Response
from httpx import AsyncClient
from httpx import Response as HttpResponse
from pydantic import BaseModel, SecretStr
from sqlalchemy import JSON, ForeignKey, ForeignKeyConstraint, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.ai.payer import Payer
from app.core.audit import ExtensionAudit
from app.core.auth import CurrentUser
from app.core.errors import AppError
from app.core.identity import Identity, create_session, create_user, lock_user
from app.core.ownership import ProjectChildMixin
from app.core.security import token_digest
from app.db.base import Base, utc_now
from app.db.models.accounts import LoginSession, Status, User
from app.db.models.projects import project_child_constraints
from app.db.session import SessionDependency, WriteSession
from app.extensions import EXTENSION_API, Core, FeatureState
from app.services.projects import project_children
from tests.isolation.registry import IsolationContribution, Resource, UndoJsonColumn

COLLECTION = "/projects/{project_id}/records"
ITEM = COLLECTION + "/{identifier}"
PREFIX = "/api/x/suite_sample"
SIGN_IN = "/api/auth/suite-sample/session"
COOKIE = "inkstage_suite_sample"
KEY_COOKIE = "inkstage_suite_sample_key"
SIGNED_IN = "x.suite_sample.session.created"
_FIXTURE_SECRET = token_bytes(32)


class SampleRecord(ProjectChildMixin, Base):
    __tablename__ = "x_suite_sample_records"
    __table_args__ = (
        *project_child_constraints(__tablename__),
        ForeignKeyConstraint(
            ("scene_version_id", "owner_id"),
            ("scene_versions.id", "scene_versions.owner_id"),
        ),
    )

    scene_version_id: Mapped[UUID | None]
    snapshot: Mapped[dict[str, bool]] = mapped_column(JSON, server_default=text("'{}'"))


class SampleAccount(Base):
    __tablename__ = "x_suite_sample_accounts"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    proof_hash: Mapped[str] = mapped_column()
    management: Mapped[bool] = mapped_column()


class SignIn(BaseModel):
    user_id: UUID
    proof: SecretStr


class SampleIdentity:
    audit: ExtensionAudit

    async def current_user(self, request: Request) -> User | None:
        token, key = request.cookies.get(COOKIE), request.cookies.get(KEY_COOKIE)
        if not token or not key:
            return None
        session: AsyncSession = request.state.read_session
        row = (
            await session.execute(
                select(User, LoginSession.id)
                .join(LoginSession, LoginSession.user_id == User.id)
                .join(SampleAccount, SampleAccount.user_id == User.id)
                .where(
                    LoginSession.token_hash == token_digest(token),
                    LoginSession.key_hash == token_digest(key),
                    LoginSession.expires_at > utc_now(),
                    User.status == Status.ACTIVE,
                )
            )
        ).one_or_none()
        if row is None:
            return None
        user, login_id = row
        request.state.login_session_id = login_id
        request.state.core_login_session_id = login_id
        return user

    async def check_request(self, request: Request, user: User | None) -> None:
        pass

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        @router.post(SIGN_IN)
        async def sign_in(
            data: SignIn, response: Response, session: WriteSession
        ) -> dict[str, bool]:
            # The fixture accounts are only provisioned by the test contribution.
            account = await session.get(SampleAccount, data.user_id)
            if account is None or not compare_digest(
                account.proof_hash, token_digest(data.proof.get_secret_value())
            ):
                raise AppError("auth.invalid_credentials", 401)
            await lock_user(session, account.user_id)
            token, key = token_urlsafe(32), token_urlsafe(32)
            login = await create_session(
                session,
                account.user_id,
                token_hash=token_digest(token),
                key_hash=token_digest(key),
                expires_at=utc_now() + timedelta(hours=1),
            )
            self.audit.record(
                session,
                actor_id=account.user_id,
                action=SIGNED_IN,
                target_type="session",
                target_id=login.id,
                details={},
            )
            for name, value in ((COOKIE, token), (KEY_COOKIE, key)):
                response.set_cookie(name, value, httponly=True, samesite="strict")
            return {"management": account.management}

        return [router]


def _proof(user_id: UUID) -> str:
    return digest(_FIXTURE_SECRET, user_id.bytes, "sha256").hex()


class SampleIdentityFixture:
    async def create_account(
        self, session: AsyncSession, *, management: bool, locale: str
    ) -> User:
        user = await create_user(session, display_name="Invented sample", locale=locale)
        session.add(
            SampleAccount(
                user_id=user.id,
                proof_hash=token_digest(_proof(user.id)),
                management=management,
            )
        )
        return user

    async def sign_in(self, client: AsyncClient, user_id: UUID) -> HttpResponse:
        return await client.post(
            SIGN_IN, json={"user_id": str(user_id), "proof": _proof(user_id)}
        )


class SampleExtension:
    name = "suite_sample"
    version = "1.0.0"
    api = EXTENSION_API
    stores_project_data = True

    def __init__(self) -> None:
        self.provider = SampleIdentity()

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        @router.get("/ping")
        async def ping() -> dict[str, bool]:
            return {"ok": True}

        @router.get(COLLECTION)
        async def list_records(
            project_id: UUID, user: CurrentUser, session: SessionDependency
        ) -> list[dict[str, UUID]]:
            rows = await project_children(
                session, user.id, project_id, SampleRecord, true()
            )
            return [{"id": row.id} for row in await rows.list()]

        @router.get(ITEM)
        async def read_record(
            project_id: UUID,
            identifier: UUID,
            user: CurrentUser,
            session: SessionDependency,
        ) -> dict[str, UUID]:
            rows = await project_children(
                session, user.id, project_id, SampleRecord, true()
            )
            return {"id": (await rows.get(identifier)).id}

        @router.post(COLLECTION, status_code=201)
        async def create_record(
            project_id: UUID, user: CurrentUser, session: WriteSession
        ) -> dict[str, UUID]:
            rows = await project_children(
                session, user.id, project_id, SampleRecord, true(), for_update=True
            )
            return {"id": (await rows.create(snapshot={"created": True})).id}

        return [router]

    def features(self) -> frozenset[str]:
        return frozenset()

    async def feature_states(self, user: UUID) -> Mapping[str, FeatureState]:
        return {}

    def messages(self) -> Mapping[str, Mapping[str, str]]:
        return {"en": {}, "zh-CN": {}}

    def audit_actions(self) -> frozenset[str]:
        return frozenset({SIGNED_IN})

    def migrations(self) -> Path:
        return Path(__file__).with_name("migrations")

    def identity(self) -> Identity:
        return self.provider

    def payers(self) -> Sequence[Payer]:
        return ()

    async def startup(self, core: Core) -> None:
        self.provider.audit = core.audit

    async def interrupt_project(
        self, session: AsyncSession, owner: UUID, project_id: UUID
    ) -> Sequence[UUID]:
        return ()


def isolation() -> IsolationContribution:
    from tests.isolation.test_isolation import create_project

    return IsolationContribution(
        resources={
            SampleRecord: Resource(
                PREFIX + COLLECTION,
                PREFIX + ITEM,
                {},
                {},
                item_methods=("GET",),
                parent=create_project,
            ),
        },
        route_allow_list={
            (
                "GET",
                "/api/x/suite_sample/ping",
            ): "Constant response without owned data.",
            (
                "POST",
                SIGN_IN,
            ): "Authenticates a sample account and returns its own management flag.",
        },
        undo_json_columns={
            (SampleRecord.__tablename__, "snapshot"): UndoJsonColumn(
                "snapshot",
                "Stores only boolean flags copied when the record was created.",
            )
        },
        account_tables={
            "x_suite_sample_accounts": "Sign-in proofs and management status only."
        },
        identity=SampleIdentityFixture(),
    )
