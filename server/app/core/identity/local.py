from dataclasses import dataclass
from datetime import timedelta
from hmac import compare_digest
from ipaddress import IPv6Address, ip_address
from secrets import token_urlsafe
from time import monotonic
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, BeforeValidator, Field, SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette._utils import get_route_path

from app.core import audit
from app.core.auth import CurrentUser
from app.core.config import Locale, Settings
from app.core.download_tickets import DownloadTickets
from app.core.errors import AppError
from app.core.permissions import Role
from app.core.security import LoginThrottle, Passwords, token_digest
from app.core.user_text import reject_controls
from app.db.base import utc_now
from app.db.models.accounts import LoginSession, Status, User
from app.db.session import SessionDependency, WriteSession, WriteSessions, write_session

SESSION_KEY_HEADER = "X-Inkstage-Session-Key"
_HANDOFF_TTL = 30
_PASSWORD_STEP_TTL = 120
_MAX_HANDOFFS = 16
_PASSWORD_SCOPE = "start-password"
_NETWORK_PASSWORD_CEILING = 100
router = APIRouter(prefix="/api/local")


class LocalStartupError(RuntimeError):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class Handoff:
    digest: str
    expires: float
    password_step: bool
    locked: bool


class LocalOwner:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.owner_id: UUID | None = None
        self.cookie_name: str | None = None
        self.hidden_accounts = 0
        self.handoffs: list[Handoff] = []
        self.network_throttle = LoginThrottle(_NETWORK_PASSWORD_CEILING)

    async def initialize(self, writer: WriteSessions) -> None:
        if self.settings.local_network and not self.settings.public_url:
            raise LocalStartupError("network_public_url")
        async with writer.begin() as session:
            owner = await prepare_owner(session, self.settings.default_locale)
            if self.settings.local_network and not owner.password_hash:
                raise LocalStartupError("network_password")
            if self.settings.local_network and not owner.local_network_enabled:
                audit.record(
                    session, owner.id, "local.network_enabled", "user", owner.id, {}
                )
            owner.local_network_enabled = self.settings.local_network
            self.hidden_accounts = (
                await session.scalar(
                    select(func.count(User.id)).where(User.id != owner.id)
                )
                or 0
            )
            self.owner_id = owner.id
            self.cookie_name = _cookie_name(owner, self.settings)

    def issue_handoff(
        self, *, password_step: bool = False, locked: bool = False
    ) -> str:
        now = monotonic()
        self.handoffs = [entry for entry in self.handoffs if entry.expires > now]
        pool = [entry for entry in self.handoffs if entry.locked == locked]
        if len(pool) >= _MAX_HANDOFFS:
            self.handoffs.remove(pool[0])
        lifetime = (
            timedelta(days=self.settings.session_ttl_days).total_seconds()
            if locked
            else (_PASSWORD_STEP_TTL if password_step else _HANDOFF_TTL)
        )
        token = token_urlsafe(32)
        self.handoffs.append(
            Handoff(token_digest(token), now + lifetime, password_step, locked)
        )
        return token

    def find_handoff(self, token: str, *, password_step: bool) -> Handoff:
        digest = token_digest(token)
        now = monotonic()
        for entry in self.handoffs:
            if (
                compare_digest(entry.digest, digest)
                and entry.expires > now
                and entry.password_step == password_step
            ):
                return entry
        raise AppError("auth.local_token_invalid", 401)

    def session_key_digest(self, key: str) -> str:
        # A service that takes the old port can read that origin's storage.
        return token_digest(
            f"{self.settings.public_origin}\n{self.settings.local_network}\n{key}"
        )

    async def current_user(self, request: Request) -> User | None:
        if self.cookie_name is None:
            return None
        cookie = request.cookies.get(self.cookie_name)
        keys = request.headers.getlist(SESSION_KEY_HEADER)
        if not cookie or len(cookie) != 43 or len(keys) > 1:
            return None
        ticket_present = hasattr(request.state, "download_ticket")
        if not keys and not ticket_present:
            return None
        if keys and len(keys[0]) != 43:
            return None
        session: AsyncSession = request.state.read_session
        row = (
            await session.execute(
                select(LoginSession, User)
                .join(User, LoginSession.user_id == User.id)
                .where(
                    LoginSession.token_hash == token_digest(cookie),
                    LoginSession.expires_at > utc_now(),
                    LoginSession.key_hash.is_not(None),
                    User.id == self.owner_id,
                )
            )
        ).one_or_none()
        if row is None:
            return None
        login, user = row
        tickets: DownloadTickets = request.app.state.download_tickets
        if keys:
            if not compare_digest(
                login.key_hash or "", self.session_key_digest(keys[0])
            ):
                return None
        elif not tickets.matches(request, login.id):
            return None
        request.state.login_session_id = login.id
        request.state.password_change_required = user.must_change_password
        request.state.start_password_set = bool(user.password_hash)
        request.state.first_run = not user.local_onboarded
        return user

    async def check_request(self, request: Request, user: User | None) -> None:
        if (
            user is not None
            and user.must_change_password
            and get_route_path(request.scope)
            not in {
                "/api/meta",
                "/api/current-user",
                "/api/local/settings",
                "/api/local/password",
                "/api/local/session",
                "/api/local/session/password",
            }
        ):
            raise AppError("auth.password_change_required", 403)

    def routers(self) -> list[APIRouter]:
        return [router]


def _cookie_name(owner: User, settings: Settings) -> str:
    # A restored copy beside another installation needs a separate cookie.
    namespace = token_digest(f"{owner.local_installation_id}:{settings.data_dir}")
    return f"inkstage_{namespace[:24]}"


async def prepare_owner(
    session: AsyncSession, locale: str, *, create: bool = True
) -> User:
    owner = await session.scalar(
        select(User).where(User.local_installation_id.is_not(None)).with_for_update()
    )
    if owner is None:
        # The legacy administrator is the only account we may adopt.
        original_admin = select(User).where(User.role == Role.ADMIN).with_for_update()
        owner = await session.scalar(original_admin)
        if owner is None:
            if not create:
                raise LocalStartupError("local_owner_missing")
            if await session.scalar(select(User.id).limit(1)) is not None:
                # A concurrent start may just have committed the owner.
                owner = await session.scalar(original_admin)
                if owner is None:
                    raise LocalStartupError("local_owner_missing")
            else:
                try:
                    async with session.begin_nested():
                        owner = User(
                            email=f"{uuid4().hex}@inkstage.invalid",
                            password_hash="",
                            display_name="",
                            role=Role.ADMIN,
                            status=Status.ACTIVE,
                            locale=locale,
                            local_onboarded=False,
                        )
                        session.add(owner)
                        await session.flush()
                except IntegrityError:
                    # The single-admin index arbitrates concurrent PostgreSQL starts.
                    owner = (await session.scalars(original_admin)).one()
        if owner.local_installation_id is None:
            owner.local_show_adopted_password = bool(owner.password_hash)
            owner.local_installation_id = token_urlsafe(32)
    return owner


class ExchangeInput(BaseModel):
    token: str = Field(
        min_length=43, max_length=43, pattern="^[a-zA-Z0-9_-]+$", repr=False
    )


class UnlockInput(BaseModel):
    challenge: str | None = Field(
        default=None,
        min_length=43,
        max_length=43,
        pattern="^[a-zA-Z0-9_-]+$",
        repr=False,
    )
    password: Annotated[
        SecretStr, BeforeValidator(reject_controls), Field(max_length=1024)
    ]


class SessionOutput(BaseModel):
    session_key: str | None = None
    challenge: str | None = None
    password_change_required: bool = False
    show_adopted_password: bool = False


class LockOutput(BaseModel):
    challenge: str | None = None


class LocalSettings(BaseModel):
    password_set: bool
    password_change_required: bool
    network_enabled: bool


class PasswordChange(BaseModel):
    current_password: (
        Annotated[SecretStr, BeforeValidator(reject_controls), Field(max_length=1024)]
        | None
    ) = None
    new_password: (
        Annotated[
            SecretStr,
            BeforeValidator(reject_controls),
            Field(min_length=10, max_length=1024),
        ]
        | None
    ) = None


class LocaleChange(BaseModel):
    locale: Locale


async def _locked_owner(identity: LocalOwner, session: AsyncSession) -> User:
    owner = await session.scalar(
        select(User).where(User.id == identity.owner_id).with_for_update()
    )
    if owner is None:
        raise AppError("auth.authentication_required", 401)
    return owner


def _start_session(
    identity: LocalOwner, session: AsyncSession, owner: User, response: Response
) -> SessionOutput:
    assert identity.cookie_name is not None
    token, key = token_urlsafe(32), token_urlsafe(32)
    ttl = identity.settings.session_ttl_days * 24 * 60 * 60
    session.add(
        LoginSession(
            user_id=owner.id,
            token_hash=token_digest(token),
            key_hash=identity.session_key_digest(key),
            expires_at=utc_now() + timedelta(seconds=ttl),
        )
    )
    response.set_cookie(
        identity.cookie_name,
        token,
        max_age=ttl,
        httponly=True,
        secure=identity.settings.cookie_secure,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return SessionOutput(
        session_key=key, password_change_required=owner.must_change_password
    )


@router.post("/session")
async def exchange(
    request: Request,
    response: Response,
    data: ExchangeInput,
    session: SessionDependency,
) -> SessionOutput:
    identity: LocalOwner = request.app.state.identity
    if identity.settings.local_network:
        raise AppError("auth.local_token_invalid", 401)
    handoff = identity.find_handoff(data.token, password_step=False)
    response.headers["Cache-Control"] = "no-store"
    if getattr(request.state, "login_session_id", None) is not None:
        identity.handoffs.remove(handoff)
        return SessionOutput()
    await session.commit()
    async with write_session(request) as writer:
        owner = await _locked_owner(identity, writer)
        handoff = identity.find_handoff(data.token, password_step=False)
        identity.handoffs.remove(handoff)
        if owner.password_hash:
            return SessionOutput(
                challenge=identity.issue_handoff(password_step=True),
                show_adopted_password=owner.local_show_adopted_password,
            )
        return _start_session(identity, writer, owner, response)


def _source_address(request: Request) -> str:
    try:
        address = ip_address(request.client.host if request.client else "")
    except ValueError:
        return "unknown"
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return str(address)


def _throttled(throttle: LoginThrottle, key: str) -> AppError:
    return AppError(
        "auth.local_password_throttled",
        429,
        headers={"Retry-After": str(throttle.retry_after(key))},
    )


async def _verify_password(request: Request, password_hash: str, password: str) -> None:
    identity: LocalOwner = request.app.state.identity
    throttle: LoginThrottle = request.app.state.login_throttle
    passwords: Passwords = request.app.state.passwords
    key = (
        _source_address(request) if identity.settings.local_network else _PASSWORD_SCOPE
    )
    reservation = await throttle.reserve(key)
    if reservation is None:
        raise _throttled(throttle, key)
    global_throttle = identity.network_throttle
    global_reservation = None
    if identity.settings.local_network:
        global_reservation = await global_throttle.reserve(_PASSWORD_SCOPE)
        if global_reservation is None:
            error = _throttled(global_throttle, _PASSWORD_SCOPE)
            await throttle.release(key, reservation)
            raise error
    if (
        not await passwords.verify(password_hash or passwords.dummy_hash, password)
        or not password_hash
    ):
        raise AppError("auth.local_password_incorrect", 401)
    await throttle.clear(key, reservation)
    if global_reservation is not None:
        await global_throttle.release(_PASSWORD_SCOPE, global_reservation)


@router.post("/session/password")
async def unlock(
    request: Request, response: Response, data: UnlockInput, session: SessionDependency
) -> SessionOutput:
    identity: LocalOwner = request.app.state.identity
    if not identity.settings.local_network:
        identity.find_handoff(data.challenge or "", password_step=True)
    password_hash = await session.scalar(
        select(User.password_hash).where(User.id == identity.owner_id)
    )
    await session.commit()
    await _verify_password(
        request, password_hash or "", data.password.get_secret_value()
    )
    async with write_session(request) as writer:
        owner = await _locked_owner(identity, writer)
        if owner.password_hash != password_hash:
            raise AppError("auth.local_password_incorrect", 401)
        if not identity.settings.local_network:
            handoff = identity.find_handoff(data.challenge or "", password_step=True)
            identity.handoffs.remove(handoff)
        owner.local_show_adopted_password = False
        return _start_session(identity, writer, owner, response)


def _settings(user: User) -> LocalSettings:
    return LocalSettings(
        password_set=bool(user.password_hash),
        password_change_required=user.must_change_password,
        network_enabled=user.local_network_enabled,
    )


@router.get("/settings")
async def local_settings(user: CurrentUser, response: Response) -> LocalSettings:
    response.headers["Cache-Control"] = "no-store"
    return _settings(user)


async def _active_session(request: Request, session: AsyncSession) -> UUID:
    session_id: UUID = request.state.login_session_id
    if not await session.scalar(
        select(LoginSession.id).where(
            LoginSession.id == session_id, LoginSession.expires_at > utc_now()
        )
    ):
        raise AppError("auth.authentication_required", 401)
    return session_id


@router.put("/settings/locale", status_code=204)
async def change_locale(
    request: Request, data: LocaleChange, user: CurrentUser, session: WriteSession
) -> None:
    identity: LocalOwner = request.app.state.identity
    owner = await _locked_owner(identity, session)
    await _active_session(request, session)
    if data.locale not in identity.settings.supported_locales:
        raise AppError("validation_failed", 422)
    owner.locale = data.locale


@router.post("/setup-complete", status_code=204)
async def complete_setup(
    request: Request, user: CurrentUser, session: WriteSession
) -> None:
    identity: LocalOwner = request.app.state.identity
    owner = await _locked_owner(identity, session)
    await _active_session(request, session)
    owner.local_onboarded = True


@router.delete("/session")
async def close_session(
    request: Request,
    response: Response,
    user: CurrentUser,
    session: WriteSession,
    lock: bool = True,
) -> LockOutput:
    identity: LocalOwner = request.app.state.identity
    assert identity.cookie_name is not None
    owner = await _locked_owner(identity, session)
    if lock and not owner.password_hash:
        raise AppError("auth.local_password_required", 422)
    session_id = await _active_session(request, session)
    await session.execute(
        delete(LoginSession).where(
            LoginSession.id == session_id,
            LoginSession.user_id == user.id,
        )
    )
    response.delete_cookie(
        identity.cookie_name,
        httponly=True,
        secure=identity.settings.cookie_secure,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return LockOutput(
        challenge=(
            None
            if not lock or identity.settings.local_network
            else identity.issue_handoff(password_step=True, locked=True)
        )
    )


@router.put("/password")
async def change_password(
    request: Request,
    data: PasswordChange,
    user: CurrentUser,
    session: SessionDependency,
) -> LocalSettings:
    identity: LocalOwner = request.app.state.identity
    old_hash = user.password_hash
    forced = user.must_change_password
    await session.commit()
    if old_hash:
        current = (
            data.current_password.get_secret_value() if data.current_password else ""
        )
        await _verify_password(request, old_hash, current)
    if data.new_password is None:
        if identity.settings.local_network or forced:
            raise AppError("auth.local_password_required", 422)
        action = "local.password_removed"
        password_hash = ""
    else:
        password = data.new_password.get_secret_value()
        if forced and await request.app.state.passwords.verify(old_hash, password):
            raise AppError("auth.local_password_reuse", 422)
        action = "local.password_changed" if old_hash else "local.password_set"
        password_hash = await request.app.state.passwords.hash(password)
    async with write_session(request) as writer:
        owner = await _locked_owner(identity, writer)
        session_id = await _active_session(request, writer)
        if owner.password_hash != old_hash or owner.must_change_password != forced:
            raise AppError("auth.local_password_incorrect", 401)
        if old_hash or password_hash:
            await save_password(
                writer, owner, password_hash, action, keep_session_id=session_id
            )
            identity.handoffs.clear()
    return _settings(owner)


async def save_password(
    session: AsyncSession,
    owner: User,
    password_hash: str,
    action: str,
    *,
    keep_session_id: UUID | None = None,
) -> None:
    owner.password_hash = password_hash
    owner.must_change_password = False
    owner.local_show_adopted_password = False
    sessions = delete(LoginSession).where(LoginSession.user_id == owner.id)
    if keep_session_id is not None:
        sessions = sessions.where(LoginSession.id != keep_session_id)
    await session.execute(sessions)
    audit.record(session, owner.id, action, "user", owner.id, {})
