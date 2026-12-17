from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.models.audit import AuditLog

ACTIONS = frozenset(
    {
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
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=safe_details(details),
        )
        session.add(entry)
        return entry


def record(
    session: AsyncSession,
    actor_id: UUID | None,
    action: str,
    target_type: str,
    target_id: UUID | None,
    details: dict[str, object],
) -> AuditLog:
    if action not in ACTIONS or target_type not in {"user", "credential"}:
        raise ValueError("Unknown audit action or target type")
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=safe_details(details),
    )
    session.add(entry)
    return entry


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


def _read_details(details: dict[str, object]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in details.items():
        if key == "fields" and isinstance(value, list):
            result[key] = [
                field for field in value if isinstance(field, str) and field in FIELDS
            ]
        elif key.endswith("_id") and isinstance(value, str):
            try:
                UUID(value)
            except ValueError:
                continue
            result[key] = value
    return result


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
            _read_details(row.details),
        )
        for row in await list_entries(session, limit, before)
    ]
