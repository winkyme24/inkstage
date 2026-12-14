from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, Enum, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.permissions import Role
from app.db.base import Base, RecordMixin
from app.db.types import UTCDateTime


class Status(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class User(RecordMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        Index(
            "uq_users_single_admin",
            "role",
            unique=True,
            sqlite_where=text("role = 'admin'"),
            postgresql_where=text("role = 'admin'"),
        ),
    )
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(512))
    display_name: Mapped[str] = mapped_column(String(120), default="")
    role: Mapped[Role] = mapped_column(
        Enum(
            Role,
            values_callable=lambda items: [item.value for item in items],
            native_enum=False,
            create_constraint=True,
            name="user_role",
        )
    )
    status: Mapped[Status] = mapped_column(
        Enum(
            Status,
            values_callable=lambda items: [item.value for item in items],
            native_enum=False,
            create_constraint=True,
            name="user_status",
        ),
        default=Status.ACTIVE,
    )
    locale: Mapped[str] = mapped_column(String(16), default="en")
    must_change_password: Mapped[bool] = mapped_column(default=False)
    created_by_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    local_installation_id: Mapped[str | None] = mapped_column(String(43))
    local_show_adopted_password: Mapped[bool] = mapped_column(
        default=False, server_default=text("false")
    )
    onboarded: Mapped[bool] = mapped_column(
        "local_onboarded", default=True, server_default=text("true")
    )
    local_network_enabled: Mapped[bool] = mapped_column(
        default=False, server_default=text("false")
    )


class LoginSession(RecordMixin, Base):
    __tablename__ = "sessions"
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    key_hash: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
