from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ownership import ProjectChildMixin
from app.db.base import Base
from app.db.models.projects import project_child_constraints
from app.db.types import UTCDateTime

ACTIVE = ("queued", "running")


class ReviewRun(ProjectChildMixin, Base):
    __tablename__ = "review_runs"
    __table_args__ = (
        *project_child_constraints(__tablename__),
        UniqueConstraint("id", "owner_id", "project_id"),
        ForeignKeyConstraint(
            ("scene_id", "owner_id", "project_id"),
            ("scenes.id", "scenes.owner_id", "scenes.project_id"),
        ),
        ForeignKeyConstraint(
            ("version_id", "scene_id", "owner_id", "project_id"),
            (
                "scene_versions.id",
                "scene_versions.scene_id",
                "scene_versions.owner_id",
                "scene_versions.project_id",
            ),
        ),
        ForeignKeyConstraint(
            ("action_id", "owner_id", "project_id"),
            ("actions.id", "actions.owner_id", "actions.project_id"),
        ),
        Index("ix_review_runs_project_scene", "owner_id", "project_id", "scene_id"),
        Index(
            "uq_review_runs_active_scene",
            "scene_id",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    scene_id: Mapped[UUID]
    version_id: Mapped[UUID]
    action_id: Mapped[UUID | None]
    payer: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    step: Mapped[str | None] = mapped_column(String(16))
    outcome: Mapped[str | None] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(100))
    options: Mapped[dict[str, object]] = mapped_column(JSON)
    independence: Mapped[str] = mapped_column(String(24))
    prompt_versions: Mapped[dict[str, int]] = mapped_column(JSON)
    manifest: Mapped[dict[str, object]] = mapped_column(JSON)
    counts: Mapped[dict[str, object]] = mapped_column(JSON)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    erased_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class ReviewFinding(ProjectChildMixin, Base):
    __tablename__ = "review_findings"
    __table_args__ = (
        *project_child_constraints(__tablename__),
        ForeignKeyConstraint(
            ("run_id", "owner_id", "project_id"),
            (
                "review_runs.id",
                "review_runs.owner_id",
                "review_runs.project_id",
            ),
        ),
        UniqueConstraint("run_id", "position"),
    )

    run_id: Mapped[UUID]
    position: Mapped[int]
    reviewer: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16))
    severity: Mapped[str] = mapped_column(String(16))
    agreement: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16))
    paragraph: Mapped[int]
    start: Mapped[int]
    end: Mapped[int]
    utf16_start: Mapped[int]
    utf16_end: Mapped[int]
    ambiguous: Mapped[bool]
    quote: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    basis: Mapped[str | None] = mapped_column(Text)
    refs: Mapped[list[dict[str, object]]] = mapped_column(JSON)
