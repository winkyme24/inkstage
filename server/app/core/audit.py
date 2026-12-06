from uuid import UUID

from sqlalchemy import and_, event, false, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import AppError
from app.core.permissions import Account, Role
from app.db.models.audit import AuditLog

ACTIONS = frozenset(
    {
        "user.created",
        "user.disabled",
        "user.enabled",
        "user.role_changed",
        "user.password_reset",
        "audit.listed",
        "credentials.master_keys_rotated",
    }
)
FIELDS = frozenset(
    {
        "email",
        "display_name",
        "role",
        "status",
        "locale",
        "password_hash",
        "must_change_password",
        "created_by_id",
        "encrypted_key",
    }
)


def safe_details(details: dict[str, object]) -> dict[str, object]:
    for key, value in details.items():
        if key == "fields":
            if not isinstance(value, list) or not all(
                isinstance(field, str) and field in FIELDS for field in value
            ):
                raise ValueError("Audit details may contain known field names only")
        elif key.endswith("_id") and isinstance(value, str):
            UUID(value)
        else:
            raise ValueError("Audit details may contain ids and field names only")
    return details


def record(
    session: AsyncSession,
    actor: Account | None,
    action: str,
    target_type: str,
    target_id: UUID | None,
    details: dict[str, object],
) -> AuditLog:
    if action not in ACTIONS or target_type not in {"user", "audit_log", "credential"}:
        raise ValueError("Unknown audit action or target type")
    if actor is not None and actor.role == Role.USER:
        raise ValueError("Ordinary users cannot perform management actions")
    entry = AuditLog(
        actor_id=actor.id if actor is not None else None,
        actor_role=actor.role.value if actor is not None else "system",
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=safe_details(details),
    )
    session.add(entry)
    return entry


def visible_to(viewer: Account) -> ColumnElement[bool]:
    if viewer.role == Role.ADMIN:
        return true()
    if viewer.role == Role.SUPER_ADMIN:
        return AuditLog.actor_role == Role.OPERATOR.value
    return false()


@event.listens_for(Session, "before_flush")
def reject_audit_mutation(
    session: Session, flush_context: object, instances: object
) -> None:
    for item in session.dirty | session.deleted:
        if isinstance(item, AuditLog):
            raise ValueError("Audit entries are append-only")


async def list_entries(
    session: AsyncSession, limit: int, before: UUID | None
) -> list[AuditLog]:
    query = select(AuditLog)
    if before is not None:
        cursor = await session.get(AuditLog, before)
        if cursor is None:
            raise AppError("not_found", 404)
        query = query.where(
            or_(
                AuditLog.created_at < cursor.created_at,
                and_(AuditLog.created_at == cursor.created_at, AuditLog.id < cursor.id),
            )
        )
    return list(
        (
            await session.scalars(
                query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(
                    limit
                )
            )
        ).all()
    )
