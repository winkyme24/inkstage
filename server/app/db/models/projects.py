from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ownership import OwnedMixin, ProjectChildMixin
from app.db.base import Base, utc_now
from app.db.types import UTCDateTime


class Project(OwnedMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("id", "owner_id", name="uq_projects_id_owner_id"),
    )

    settings: Mapped[dict[str, object]] = mapped_column(
        JSON(none_as_null=True), server_default=text("'{}'"), nullable=False
    )
    writing: Mapped[dict[str, object]] = mapped_column(
        JSON(none_as_null=True), server_default=text("'{}'"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200))
    writing_language: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


def project_child_constraints(
    table_name: str,
) -> tuple[UniqueConstraint, ForeignKeyConstraint]:
    return (
        UniqueConstraint("id", "owner_id", name=f"uq_{table_name}_id_owner_id"),
        ForeignKeyConstraint(
            ("project_id", "owner_id"), ("projects.id", "projects.owner_id")
        ),
    )


class ProjectRule(ProjectChildMixin, Base):
    __tablename__ = "project_rules"
    __table_args__ = (
        *project_child_constraints(__tablename__),
        CheckConstraint("length(text) BETWEEN 1 AND 500", name="text_length"),
        Index(
            "ix_project_rules_owner_project_created",
            "owner_id",
            "project_id",
            "created_at",
            "id",
        ),
    )

    text: Mapped[str] = mapped_column(String(500))
    applies_to: Mapped[str | None] = mapped_column(String(16))
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
