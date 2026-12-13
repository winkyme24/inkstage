from uuid import UUID

from sqlalchemy import delete, exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.errors import AppError
from app.core.permissions import (
    Account,
    Role,
    check_admin_creation,
    check_grant,
    check_mutable,
    password_reset_requires_change,
)
from app.core.security import Passwords
from app.db.models.accounts import LoginSession, Status, User


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def accounts_exist(session: AsyncSession) -> bool:
    return bool(await session.scalar(select(exists().select_from(User))))


async def find_user(session: AsyncSession, email: str) -> User:
    user = await session.scalar(
        select(User).where(User.email == normalize_email(email))
    )
    if user is None:
        raise AppError("not_found", 404)
    return user


async def create_account(
    session: AsyncSession,
    passwords: Passwords,
    email: str,
    password: str,
    role: Role,
    display_name: str = "",
    *,
    admin: bool = False,
    actor: Account | None = None,
    locale: str = "en",
) -> User:
    if admin:
        check_admin_creation(actor, role)
        if await session.scalar(select(User.id).where(User.role == Role.ADMIN)):
            raise AppError("accounts.admin_exists", 409)
    else:
        check_grant(actor, role)
    if await session.scalar(
        select(User.id).where(User.email == normalize_email(email))
    ):
        raise AppError("accounts.email_exists", 409)
    user = User(
        email=normalize_email(email),
        password_hash=await passwords.hash(password),
        display_name=display_name,
        role=role,
        status=Status.ACTIVE,
        locale=locale,
        must_change_password=not admin,
        created_by_id=actor.id if actor else None,
    )
    try:
        async with session.begin_nested():
            session.add(user)
            await session.flush()
    except IntegrityError:
        # The unique constraints remain authoritative under concurrent CLI processes.
        raise AppError("accounts.account_conflict", 409) from None
    audit.record(
        session,
        actor,
        "user.created",
        "user",
        user.id,
        {"fields": ["email", "role", "display_name", "must_change_password"]},
    )
    return user


async def revoke_sessions(
    session: AsyncSession, user_id: UUID, except_id: UUID | None = None
) -> None:
    query = delete(LoginSession).where(LoginSession.user_id == user_id)
    if except_id is not None:
        query = query.where(LoginSession.id != except_id)
    await session.execute(query)


async def set_role(
    session: AsyncSession, target: User, role: Role, actor: Account | None = None
) -> None:
    check_mutable(actor, target)
    check_grant(actor, role)
    target.role = role
    await revoke_sessions(session, target.id)
    audit.record(
        session, actor, "user.role_changed", "user", target.id, {"fields": ["role"]}
    )


async def set_status(
    session: AsyncSession, target: User, status: Status, actor: Account | None = None
) -> None:
    check_mutable(actor, target)
    target.status = status
    if status == Status.DISABLED:
        await revoke_sessions(session, target.id)
    action = "user.disabled" if status == Status.DISABLED else "user.enabled"
    audit.record(session, actor, action, "user", target.id, {"fields": ["status"]})


async def reset_password(
    session: AsyncSession, passwords: Passwords, target: User, password: str
) -> None:
    target.password_hash = await passwords.hash(password)
    target.must_change_password = password_reset_requires_change(target)
    await revoke_sessions(session, target.id)
    audit.record(
        session,
        None,
        "user.password_reset",
        "user",
        target.id,
        {"fields": ["password_hash", "must_change_password"]},
    )
