from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import AppendOnlyMixin
from app.db.base import Base, RecordMixin


class AuditLog(AppendOnlyMixin, RecordMixin, Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        CheckConstraint(
            "actor_role IN ('admin', 'super_admin', 'operator', 'system')",
            name="actor_role",
        ),
    )
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    actor_role: Mapped[str] = mapped_column(String(11))
    action: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[UUID | None]
    details: Mapped[dict[str, object]] = mapped_column(JSON)
