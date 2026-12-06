from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ownership import ProjectChildMixin
from app.db.base import Base, utc_now
from app.db.models.projects import project_child_constraints
from app.db.types import UTCDateTime


class Idea(ProjectChildMixin, Base):
    __tablename__ = "ideas"
    __table_args__ = (
        *project_child_constraints("ideas"),
        Index("ix_ideas_project_created", "project_id", "created_at", "id"),
        CheckConstraint("status IN ('loose', 'discarded')", name="status"),
        CheckConstraint("length(text) BETWEEN 1 AND 4000", name="text_length"),
    )

    text: Mapped[str] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(JSON(none_as_null=True))
    status: Mapped[str] = mapped_column(String(16), server_default="loose")
    verification: Mapped[dict[str, object] | None] = mapped_column(
        JSON(none_as_null=True)
    )
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
