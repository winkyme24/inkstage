from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import AppendOnlyMixin
from app.core.ownership import OwnedMixin
from app.db.base import Base
from app.db.types import UTCDateTime


class Action(OwnedMixin, Base):
    __tablename__ = "actions"
    __table_args__ = (
        UniqueConstraint("id", "owner_id", name="uq_actions_id_owner_id"),
        Index(
            "uq_actions_id_owner_project", "id", "owner_id", "project_id", unique=True
        ),
        ForeignKeyConstraint(
            ["project_id", "owner_id"], ["projects.id", "projects.owner_id"]
        ),
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'interrupted')", name="status"
        ),
    )

    project_id: Mapped[UUID | None]
    type: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    payer: Mapped[str] = mapped_column(Text, server_default="own_keys")
    payer_error: Mapped[bool] = mapped_column(server_default=false())
    ceiling_nusd: Mapped[int | None] = mapped_column(BigInteger())
    planned_input_sizes: Mapped[list[int] | None] = mapped_column(
        JSON(none_as_null=True)
    )


class ModelCall(AppendOnlyMixin, OwnedMixin, Base):
    __tablename__ = "model_calls"
    __table_args__ = (
        UniqueConstraint("id", "owner_id", name="uq_model_calls_id_owner_id"),
        Index("ix_model_calls_owner_id_action_id", "owner_id", "action_id"),
        Index(
            "uq_model_calls_id_owner_project",
            "id",
            "owner_id",
            "project_id",
            unique=True,
        ),
        ForeignKeyConstraint(
            ["action_id", "owner_id"], ["actions.id", "actions.owner_id"]
        ),
        ForeignKeyConstraint(
            ["project_id", "owner_id"], ["projects.id", "projects.owner_id"]
        ),
        ForeignKeyConstraint(
            ["credential_id", "owner_id"], ["credentials.id", "credentials.owner_id"]
        ),
        CheckConstraint("status IN ('ok', 'error', 'aborted')", name="status"),
        CheckConstraint(
            "(credential_id IS NULL) <> (credential_ref IS NULL)",
            name="credential_source",
        ),
    )

    action_id: Mapped[UUID]
    project_id: Mapped[UUID | None]
    attempt: Mapped[int]
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(Text)
    credential_id: Mapped[UUID | None]
    credential_ref: Mapped[str | None] = mapped_column(String(64))
    role: Mapped[str | None] = mapped_column(Text)
    streamed: Mapped[bool]
    status: Mapped[str] = mapped_column(String(16))
    error_class: Mapped[str | None] = mapped_column(String(64))
    latency_ms: Mapped[int]
    provider_request_id: Mapped[str | None] = mapped_column(String(255))
    usage_reported: Mapped[bool]
    usage_complete: Mapped[bool]
    token_reasoning: Mapped[int | None] = mapped_column(BigInteger())
    ceiling_nusd: Mapped[int | None] = mapped_column(BigInteger())
    over_ceiling: Mapped[bool] = mapped_column(server_default=false())
    may_have_been_billed: Mapped[bool] = mapped_column(server_default=true())
    missing_usage_units: Mapped[int | None]


class ModelCallPending(OwnedMixin, Base):
    __tablename__ = "model_call_pending"
    __table_args__ = (
        UniqueConstraint("id", "owner_id", name="uq_model_call_pending_id_owner_id"),
        Index("ix_model_call_pending_owner_action", "owner_id", "action_id"),
        ForeignKeyConstraint(
            ["action_id", "owner_id"], ["actions.id", "actions.owner_id"]
        ),
        ForeignKeyConstraint(
            ["project_id", "owner_id"], ["projects.id", "projects.owner_id"]
        ),
        ForeignKeyConstraint(
            ["credential_id", "owner_id"], ["credentials.id", "credentials.owner_id"]
        ),
        CheckConstraint(
            "(credential_id IS NULL) <> (credential_ref IS NULL)",
            name="credential_source",
        ),
    )

    action_id: Mapped[UUID]
    project_id: Mapped[UUID | None]
    attempt: Mapped[int]
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(Text)
    credential_id: Mapped[UUID | None]
    credential_ref: Mapped[str | None] = mapped_column(String(64))
    role: Mapped[str | None] = mapped_column(Text)
    streamed: Mapped[bool]
    ceiling_nusd: Mapped[int | None] = mapped_column(BigInteger())


class UsageEvent(AppendOnlyMixin, OwnedMixin, Base):
    __tablename__ = "usage_events"
    __table_args__ = (
        UniqueConstraint("id", "owner_id", name="uq_usage_events_id_owner_id"),
        Index("ix_usage_events_owner_id_call_id", "owner_id", "call_id"),
        ForeignKeyConstraint(
            ["call_id", "owner_id"], ["model_calls.id", "model_calls.owner_id"]
        ),
        CheckConstraint("quantity > 0", name="quantity"),
        CheckConstraint(
            "unit IN ('token_in', 'token_cache_write',"
            " 'token_cache_read', 'token_out')",
            name="unit",
        ),
        UniqueConstraint("call_id", "unit"),
    )

    call_id: Mapped[UUID]
    unit: Mapped[str] = mapped_column(String(24))
    quantity: Mapped[int] = mapped_column(BigInteger())
    unit_price_per_million: Mapped[str | None] = mapped_column(String(80))
    cost_nusd: Mapped[int | None] = mapped_column(BigInteger())
