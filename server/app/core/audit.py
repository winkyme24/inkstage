from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, false, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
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
        "local.password_set",
        "local.password_changed",
        "local.password_removed",
        "local.password_reset",
        "local.network_enabled",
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
EXTENSION_DETAIL_KEYS = frozenset(
    {"fields", "actor_id", "target_id", "user_id", "session_id"}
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
    # Keep the validated list independent of the caller's mutable input.
    return {
        key: value.copy() if isinstance(value, list) else value
        for key, value in details.items()
    }


@dataclass(frozen=True)
class ExtensionAudit:
    actions: frozenset[str] = frozenset()

    def record(
        self,
        session: AsyncSession,
        *,
        actor_id: UUID,
        action: str,
        target_type: str,
        target_id: UUID,
        details: dict[str, object],
    ) -> AuditLog:
        if action not in self.actions or target_type not in {"user", "session"}:
            raise ValueError("Unknown extension audit action or target type")
        if not isinstance(actor_id, UUID) or not isinstance(target_id, UUID):
            raise ValueError("Extension audit entries require actor and target ids")
        if details.keys() - EXTENSION_DETAIL_KEYS:
            raise ValueError("Unknown extension audit detail key")
        entry = AuditLog(
            actor_id=actor_id,
            actor_role="system",  # Legacy storage placeholder until P5.
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=safe_details(details),
        )
        session.add(entry)
        return entry


def record(
    session: AsyncSession,
    actor: Account | UUID | None,
    action: str,
    target_type: str,
    target_id: UUID | None,
    details: dict[str, object],
) -> AuditLog:
    if action not in ACTIONS or target_type not in {"user", "audit_log", "credential"}:
        raise ValueError("Unknown audit action or target type")
    if actor is not None and not isinstance(actor, UUID) and actor.role == Role.USER:
        raise ValueError("Ordinary users cannot perform management actions")
    entry = AuditLog(
        actor_id=actor
        if isinstance(actor, UUID)
        else actor.id
        if actor is not None
        else None,
        actor_role=actor.role.value
        if actor is not None and not isinstance(actor, UUID)
        else "system",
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


@dataclass(frozen=True)
class AuditEntry:
    id: UUID
    created_at: datetime
    actor_id: UUID | None
    action: str
    target_type: str
    target_id: UUID | None
    details: dict[str, object]


async def read_entries(
    session: AsyncSession, *, limit: int = 50, before: UUID | None = None
) -> list[AuditEntry]:
    """Read audit metadata after the caller has authorized access."""
    if not 1 <= limit <= 100:
        raise ValueError("Audit page size must be between 1 and 100")
    return [
        AuditEntry(
            row.id,
            row.created_at,
            row.actor_id,
            row.action,
            row.target_type,
            row.target_id,
            safe_details(row.details),
        )
        for row in await list_entries(session, limit, before)
    ]
