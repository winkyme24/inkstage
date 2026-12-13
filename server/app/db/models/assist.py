from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ownership import ProjectChildMixin
from app.db.base import Base, utc_now
from app.db.models.projects import project_child_constraints
from app.db.types import UTCDateTime


class AssistRun(ProjectChildMixin, Base):
    __tablename__ = "assist_runs"
    __table_args__ = (
        *project_child_constraints(__tablename__),
        UniqueConstraint(
            "id", "owner_id", "project_id", name="uq_assist_runs_id_owner_project"
        ),
        UniqueConstraint("action_id", name="uq_assist_runs_action_id"),
        ForeignKeyConstraint(
            ("action_id", "owner_id"), ("actions.id", "actions.owner_id")
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', "
            "'interrupted', 'cancelled')",
            name="status",
        ),
        Index("ix_assist_runs_owner_status", "owner_id", "status"),
        Index("ix_assist_runs_project_created", "project_id", "created_at", "id"),
    )

    tool: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    step: Mapped[str | None] = mapped_column(String(32))
    anchor: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    session_id: Mapped[UUID | None]
    input: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    options: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    manifest: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    independence: Mapped[str | None] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(100))
    partial: Mapped[bool] = mapped_column(server_default=false())
    action_id: Mapped[UUID]
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    erased_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class AssistItem(ProjectChildMixin, Base):
    __tablename__ = "assist_items"
    __table_args__ = (
        *project_child_constraints(__tablename__),
        UniqueConstraint(
            "id", "owner_id", "project_id", name="uq_assist_items_id_owner_project"
        ),
        ForeignKeyConstraint(
            ("run_id", "owner_id", "project_id"),
            ("assist_runs.id", "assist_runs.owner_id", "assist_runs.project_id"),
        ),
        CheckConstraint(
            "kind IN ('option', 'finding', 'question', 'proposal', "
            "'verdict', 'answer')",
            name="kind",
        ),
        CheckConstraint(
            "state IN ('open', 'picked', 'dismissed', 'ignored', 'fixed', 'answered')",
            name="state",
        ),
        CheckConstraint("length(note) <= 500", name="note_length"),
        Index("ix_assist_items_run_position", "run_id", "position"),
    )

    run_id: Mapped[UUID]
    position: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    content: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    agreement: Mapped[str | None] = mapped_column(String(32))
    unanchored: Mapped[bool] = mapped_column(server_default=false())
    verification: Mapped[dict[str, object] | None] = mapped_column(
        JSON(none_as_null=True)
    )
    state: Mapped[str] = mapped_column(String(16), server_default="open")
    note: Mapped[str | None] = mapped_column(String(500))
    finding_gap_created: Mapped[bool] = mapped_column(server_default=false())
    finding_rule_created: Mapped[bool] = mapped_column(server_default=false())
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class AssistAdoption(ProjectChildMixin, Base):
    __tablename__ = "assist_adoptions"
    __table_args__ = (
        *project_child_constraints(__tablename__),
        ForeignKeyConstraint(
            ("item_id", "owner_id", "project_id"),
            ("assist_items.id", "assist_items.owner_id", "assist_items.project_id"),
        ),
        Index("ix_assist_adoptions_item_id", "item_id"),
        Index("ix_assist_adoptions_project_created", "project_id", "created_at", "id"),
        Index(
            "uq_assist_adoptions_active_item",
            "item_id",
            unique=True,
            sqlite_where=text("undone_at IS NULL"),
            postgresql_where=text("undone_at IS NULL"),
        ),
    )

    item_id: Mapped[UUID]
    tool: Mapped[str] = mapped_column(String(32))
    effects: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    undone_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    undo_report: Mapped[dict[str, object] | None] = mapped_column(
        JSON(none_as_null=True)
    )
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
